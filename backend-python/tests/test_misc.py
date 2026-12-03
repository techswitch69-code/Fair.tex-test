import re

from app.filetype import looks_like_office_openxml, sniff_mime
from app.ids import create_id, reference
from app.security.jwt import SessionPayload, sign_session, verify_session
from app.security.passwords import hash_password, verify_password


def test_ids_shape():
    assert create_id().startswith("c")
    assert re.match(r"^TX-[0-9A-F]{8}$", reference("TX"))


def test_sniff_mime_signatures():
    assert sniff_mime(b"%PDF-1.7 ...") == "application/pdf"
    assert sniff_mime(b"\xff\xd8\xff\xe0 jfif") == "image/jpeg"
    assert sniff_mime(b"\x89PNG\r\n\x1a\n....") == "image/png"
    assert sniff_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert sniff_mime(b"not a known type") is None


def test_office_zip_detection():
    fake_docx = b"PK\x03\x04" + b"\x00" * 10 + b"[Content_Types].xml" + b"\x00" * 10
    assert looks_like_office_openxml(fake_docx) is True
    assert looks_like_office_openxml(b"PK\x03\x04 plain zip no marker") is False
    assert looks_like_office_openxml(b"%PDF- not a zip") is False


def test_password_hash_roundtrip_bcrypt_cost10():
    h = hash_password("S3cret!!")
    assert h.startswith("$2b$10$") or h.startswith("$2a$10$")
    assert verify_password("S3cret!!", h) is True
    assert verify_password("wrong", h) is False


def test_jwt_roundtrip_claims():
    tok = sign_session(SessionPayload(user_id="u1", role="ADMIN", session_version=3))
    s = verify_session(tok)
    assert s is not None
    assert s.user_id == "u1"
    assert s.role == "ADMIN"
    assert s.session_version == 3
    assert verify_session("garbage.token.here") is None
