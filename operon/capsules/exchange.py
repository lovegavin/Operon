"""The .opcapsule exchange container defined in docs/protocol/capsule.md."""

import base64
import hashlib
import io
import stat
import struct
import zipfile
import zlib


PLAN = "plan.json"
NAME = "capsule.opcapsule"
MEDIA_TYPE = "application/vnd.operon.capsule"
PREFIX = f"data:{MEDIA_TYPE};base64,"
MAX_PLAN = 8 * 1024 * 1024
MAX_ARCHIVE = 9 * 1024 * 1024
MAX_ENCODED = 4 * ((MAX_ARCHIVE + 2) // 3)


def read_stream(stream) -> bytes | str:
    """Bound stdin by its representation before parsing or decoding the document."""
    head = stream.read(len(PREFIX))
    prefix = head.encode("utf-8") if isinstance(head, str) else head
    binary = prefix.startswith(b"PK")
    limit = MAX_ARCHIVE if binary else MAX_PLAN
    if prefix == PREFIX.encode("ascii"):
        limit = len(PREFIX) + MAX_ENCODED
    raw = head + stream.read(limit + 1 - len(head))
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    if len(data) > limit:
        raise ValueError("Capsule exceeds the size limit")
    return data if binary else data.decode("utf-8")


def pack(plan: bytes) -> bytes:
    if not 0 < len(plan) <= MAX_PLAN:
        raise ValueError("Invalid plan length")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        # No host timestamps, local paths or platform-specific permissions.
        info = zipfile.ZipInfo(PLAN, (1980, 1, 1, 0, 0, 0))
        info.create_system = 3
        info.external_attr = (stat.S_IFREG | 0o600) << 16
        archive.writestr(info, plan, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return buffer.getvalue()


def _local_sizes(extra, size, length):
    # A streaming writer may reserve ZIP64 fields even for a small plan.
    sizes = None
    pos = 0
    while pos < len(extra):
        tag, width = struct.unpack_from("<HH", extra, pos)
        pos += 4
        if pos + width > len(extra):
            raise ValueError("Truncated ZIP member extra field")
        if tag == 1:
            if sizes is not None or width != 16 or size != 0xffffffff or length != 0xffffffff:
                raise ValueError("Invalid local ZIP64 lengths")
            sizes = struct.unpack_from("<QQ", extra, pos)
        pos += width
    if sizes is None:
        if 0xffffffff in (size, length):
            raise ValueError("Missing local ZIP64 lengths")
        return size, length, False
    return sizes[1], sizes[0], True


def _payload(data, entry, directory):
    # Check the local record against the central directory. A ZipExtFile alone
    # can silently truncate the stream to a falsely declared uncompressed size.
    header = struct.unpack_from("<4s5H3I2H", data)
    signature, _, flags, method, _, _, crc, size, length, name_len, extra_len = header
    if (signature != b"PK\x03\x04" or entry.header_offset or entry.orig_filename != PLAN
            or data[30:30 + name_len] != PLAN.encode() or flags != entry.flag_bits
            or flags & ~0x80e or method != entry.compress_type
            or entry.external_attr & 0x10 or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)
            or not 0 < entry.file_size <= MAX_PLAN):
        raise ValueError("Invalid plan member")
    start = 30 + name_len + extra_len
    end = start + entry.compress_size
    if end > directory:
        raise ValueError("Overlapping ZIP members")
    size, length, wide = _local_sizes(data[30 + name_len:start], size, length)
    expected = (entry.CRC, entry.compress_size, entry.file_size)
    if flags & 8:
        if any(value not in (0, actual) for value, actual in zip((crc, size, length), expected)):
            raise ValueError("Inconsistent local ZIP header")
        descriptor = struct.pack("<IQQ" if wide else "<III", *expected)
        if data[end:directory] not in (descriptor, b"PK\x07\x08" + descriptor):
            raise ValueError("Invalid ZIP data descriptor")
    elif end != directory or (crc, size, length) != expected:
        raise ValueError("Inconsistent ZIP member")
    body = data[start:end]
    if method == zipfile.ZIP_DEFLATED:
        inflater = zlib.decompressobj(-zlib.MAX_WBITS)
        body = inflater.decompress(body, entry.file_size + 1)
        if not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
            raise ValueError("Invalid or oversized compressed plan")
    elif method != zipfile.ZIP_STORED:
        raise ValueError("Unsupported capsule compression")
    if len(body) != entry.file_size or zlib.crc32(body) != entry.CRC:
        raise ValueError("Invalid plan size or CRC")
    return body


def _directory(data, end):
    _, disk, start_disk, local, total, size, offset, comment = struct.unpack_from("<4s4H2IH", data, end)
    if disk or start_disk or end + 22 + comment != len(data):
        raise ValueError("Invalid capsule directory")
    if offset + size != end:
        # Single-disk ZIP64 has a 56-byte end record and a 20-byte locator.
        if end < 76:
            raise ValueError("Missing ZIP64 directory")
        tag, volume, position, disks = struct.unpack_from("<4sIQI", data, end - 20)
        if tag != b"PK\x06\x07" or volume or position != end - 76 or disks != 1:
            raise ValueError("Invalid ZIP64 locator")
        tag, length, _, _, volume, first, count, entries, span, start = struct.unpack_from(
            "<4sQ2H2I4Q", data, position)
        if (tag != b"PK\x06\x06" or length != 44 or volume or first or count != 1 or entries != 1
                or local not in (1, 0xffff) or total not in (1, 0xffff)
                or size not in (span, 0xffffffff) or offset not in (start, 0xffffffff)
                or start + span != position):
            raise ValueError("Invalid ZIP64 directory")
        offset, size = start, span
    elif local != 1 or total != 1:
        raise ValueError("Expected one plan.json")
    if size < 46 or data[offset:offset + 4] != b"PK\x01\x02":
        raise ValueError("Invalid capsule directory")
    return offset, size


def unpack(data: bytes) -> bytes:
    """Read one bounded plan in memory. The receiving root must verify the plan separately."""
    if not 22 <= len(data) <= MAX_ARCHIVE:
        raise ValueError("Invalid capsule length")
    try:
        # Bound the directory before ZipFile allocates one ZipInfo per member.
        end = data.rfind(b"PK\x05\x06", max(0, len(data) - 22 - 65535))
        if end < 0:
            raise ValueError("Missing capsule directory")
        offset, size = _directory(data, end)
        name_len, extra_len, comment_len, volume = struct.unpack_from("<4H", data, offset + 28)
        if (volume or name_len != len(PLAN) or size != 46 + name_len + extra_len + comment_len
                or data[offset + 46:offset + 46 + name_len] != PLAN.encode()):
            raise ValueError("Expected one plan.json")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entry, = archive.infolist()
            if offset != archive.start_dir:
                raise ValueError("Invalid capsule directory")
            return _payload(data, entry, offset)
    except (OSError, EOFError, zipfile.BadZipFile, NotImplementedError, struct.error, zlib.error) as exc:
        raise ValueError("Invalid capsule archive") from exc


def attachment(plan: bytes) -> dict:
    data = pack(plan)
    return dict(media_type=MEDIA_TYPE, encoding="base64", bytes=len(data),
                content=base64.b64encode(data).decode("ascii"), sha256=hashlib.sha256(data).hexdigest())


def decode(encoded: str) -> bytes:
    if not isinstance(encoded, str) or len(encoded) > MAX_ENCODED:
        raise ValueError("Invalid capsule encoding")
    data = base64.b64decode(encoded, validate=True)
    if base64.b64encode(data).decode("ascii") != encoded:
        raise ValueError("Invalid capsule encoding")
    return data
