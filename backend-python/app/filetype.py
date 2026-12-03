"""Content-based file type detection by magic bytes — port of `src/lib/filetype.ts`.

Never trusts the client-supplied MIME or extension. PDFs and images are matched
by signature; DOCX/XLSX must be a ZIP container that holds `[Content_Types].xml`.
"""
from __future__ import annotations


def sniff_mime(buf: bytes) -> str | None:
    """Return a trusted MIME for PDF/JPEG/PNG/WebP, else None."""
    if len(buf) >= 5 and buf[:5] == b"%PDF-":
        return "application/pdf"
    if len(buf) >= 3 and buf[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(buf) >= 8 and buf[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(buf) >= 12 and buf[:4] == b"RIFF" and buf[8:12] == b"WEBP":
        return "image/webp"
    return None


def is_zip_container(buf: bytes) -> bool:
    # ZIP local file header: 'PK\x03\x04' (also PK\x05\x06 empty, PK\x07\x08 spanned).
    if len(buf) < 4 or buf[0:2] != b"PK":
        return False
    return buf[2:4] in (b"\x03\x04", b"\x05\x06", b"\x07\x08")


def looks_like_office_openxml(buf: bytes) -> bool:
    """A real DOCX/XLSX is a ZIP whose contents include [Content_Types].xml."""
    if not is_zip_container(buf):
        return False
    # The marker appears in the central directory / local headers as plain bytes.
    return b"[Content_Types].xml" in buf[:4096] or b"[Content_Types].xml" in buf
