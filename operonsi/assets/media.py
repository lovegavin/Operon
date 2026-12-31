"""Portable media type inference for docs/protocol/asset-library.md."""

from functools import cache
import mimetypes


@cache
def _types() -> mimetypes.MimeTypes:
    # Use the built-in mappings. Desktop file associations can label CSV as Excel.
    return mimetypes.MimeTypes()


def guess_media_type(filename: str) -> str | None:
    return _types().guess_type(filename)[0]
