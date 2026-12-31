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
MEDIA_TYPE = "application/vnd.operonsi.capsule"
PREFIX = f"data:{MEDIA_TYPE};base64,"
_CHUNK = 256 * 1024


def read_bytes(stream, *, expected=None) -> bytes:
    """Read to EOF without allocating a buffer from an advertised file size."""
    output = io.BytesIO()
    while block := stream.read(_CHUNK):
        if isinstance(block, str):
            block = block.encode("utf-8")
        output.write(block)
        if expected is not None and output.tell() > expected:
            raise ValueError("File grew while reading")
    if expected is not None and output.tell() != expected:
        raise ValueError("File length changed while reading")
    return output.getvalue()


def read_stream(stream) -> bytes | str:
    """Accept a binary .opcapsule stream or its data URI, including short reads."""
    data = read_bytes(stream)
    if data.startswith(b"PK"):
        return data
    if data.startswith(PREFIX.encode("ascii")):
        return data.decode("ascii")
    raise ValueError("Expected a .opcapsule file or its data URI")


def check_level(level: int) -> None:
    if type(level) is not int or not 0 <= level <= 9:
        raise ValueError("Compression level must be an integer from 0 to 9")


def pack(plan: bytes, compression_level: int = 6) -> bytes:
    check_level(compression_level)
    if not plan:
        raise ValueError("Invalid plan length")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        # No host timestamps, local paths or platform-specific permissions.
        info = zipfile.ZipInfo(PLAN, (1980, 1, 1, 0, 0, 0))
        info.create_system = 3
        info.external_attr = (stat.S_IFREG | 0o600) << 16
        method = zipfile.ZIP_DEFLATED if compression_level else zipfile.ZIP_STORED
        archive.writestr(info, plan, compress_type=method, compresslevel=compression_level)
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
            or entry.file_size <= 0):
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
        if (directory - end not in (len(descriptor), len(descriptor) + 4)
                or data[end:directory] not in (descriptor, b"PK\x07\x08" + descriptor)):
            raise ValueError("Invalid ZIP data descriptor")
    elif end != directory or (crc, size, length) != expected:
        raise ValueError("Inconsistent ZIP member")
    body = memoryview(data)[start:end]
    if method == zipfile.ZIP_DEFLATED:
        return _inflate(body, entry.file_size, entry.CRC)
    if method != zipfile.ZIP_STORED:
        raise ValueError("Unsupported capsule compression")
    if len(body) != entry.file_size or zlib.crc32(body) != entry.CRC:
        raise ValueError("Invalid plan size or CRC")
    return bytes(body)


def _inflate(body, length, crc):
    # ZIP64 sizes are claims. Bound each input and output operation by a fixed
    # chunk and stop as soon as the stream exceeds its declared length.
    inflater = zlib.decompressobj(-zlib.MAX_WBITS)
    output = io.BytesIO()
    checksum = 0
    for offset in range(0, len(body), _CHUNK):
        compressed = body[offset:offset + _CHUNK]
        while True:
            block = inflater.decompress(compressed, min(_CHUNK, length - output.tell() + 1))
            if inflater.unused_data or output.tell() + len(block) > length:
                raise ValueError("Invalid or oversized compressed plan")
            output.write(block)
            checksum = zlib.crc32(block, checksum)
            compressed = inflater.unconsumed_tail
            # zlib can retain pending output after consuming the final input.
            if not compressed and (inflater.eof or len(block) < _CHUNK):
                break
    if not inflater.eof or output.tell() != length or checksum != crc:
        raise ValueError("Invalid compressed plan size or CRC")
    return output.getvalue()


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
    """Read one plan in memory. The receiving root must verify the plan separately."""
    if len(data) < 22:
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


def attachment(plan: bytes, compression_level: int = 6) -> dict:
    data = pack(plan, compression_level)
    return dict(media_type=MEDIA_TYPE, encoding="base64", bytes=len(data),
                content=base64.b64encode(data).decode("ascii"), sha256=hashlib.sha256(data).hexdigest())


def decode(encoded: str) -> bytes:
    if not isinstance(encoded, str) or not encoded or len(encoded) % 4:
        raise ValueError("Invalid capsule encoding")
    output = io.BytesIO()
    for offset in range(0, len(encoded), _CHUNK):
        part = encoded[offset:offset + _CHUNK]
        if offset + len(part) < len(encoded) and "=" in part:
            raise ValueError("Invalid capsule padding")
        data = base64.b64decode(part, validate=True)
        if base64.b64encode(data).decode("ascii") != part:
            raise ValueError("Invalid capsule encoding")
        output.write(data)
    return output.getvalue()


def check_shareable(raw: bytes) -> str:
    """Verify a complete current archive without reading private bindings or running payloads."""
    from ..analysis import AnalysisError, Workspace

    try:
        plan, _, _ = Workspace._incoming_plan(raw, inspect_only=True)
    except AnalysisError as error:
        raise ValueError("Only a verified capsule without acquisition instructions may be shared") from error
    return plan["capsule_id"]
