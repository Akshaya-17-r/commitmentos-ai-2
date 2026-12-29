"""Password hashing and session tokens."""
from __future__ import annotations

import re
import secrets
import string
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .config import get_settings

_ph = PasswordHasher()
SESSION_COOKIE = "cos_session"
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def password_problem(password: str) -> str | None:
    """Return a plain-language reason the password is too weak, or None."""
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain both letters and numbers."
    return None


def temporary_password() -> str:
    """Readable one-time password HR hands to a new employee (must be changed on first login)."""
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(10))
        if password_problem(pw) is None:
            return pw


def create_session_token(user_id: str, role: str, token_version: int, sid: str | None = None) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "role": role, "ver": token_version, "iat": now, "exp": now + timedelta(hours=s.session_hours), "sid": sid, "use": "session"}
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGORITHM)


# ---------------------------------------------------------------- Phase 17: two-step sign-in (TOTP, RFC 6238)

TWOFA_COOKIE = "cos_2fa"
TOTP_STEP = 30


def new_totp_secret() -> str:
    import base64
    import secrets
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp_at(secret: str, step: int, digits: int = 6) -> str:
    """The code an authenticator app shows for a 30-second step (HMAC-SHA1, as Google/Microsoft Authenticator use)."""
    import base64
    import hashlib
    import hmac
    import struct
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def totp_check(secret: str, code: str, last_step: int | None = None, at: float | None = None) -> int | None:
    """Accepts the current code or the one before/after (clock drift). Returns the matched step, and never the
    same step twice (a code can't be replayed). None if wrong."""
    import hmac
    import time as _time
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != 6:
        return None
    now = int((at if at is not None else _time.time()) // TOTP_STEP)
    for step in (now, now - 1, now + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(totp_at(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, account: str, issuer: str = "CommitmentOS") -> str:
    from urllib.parse import quote
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period={TOTP_STEP}"


def recovery_codes(n: int = 8) -> list[str]:
    import secrets
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return ["-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(2)) for _ in range(n)]


def create_challenge_token(user_id: str, token_version: int, jti: str) -> str:
    """Short proof that the password was right, while the second step is pending (5 minutes)."""
    s = get_settings()
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user_id, "ver": token_version, "jti": jti, "use": "2fa", "iat": now, "exp": now + timedelta(minutes=5)},
                      s.jwt_secret, algorithm=ALGORITHM)


def decode_session_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None


def normalize_phone(phone: str | None) -> str | None:
    """Keep digits only, and drop a leading 91 country code on 12-digit Indian numbers."""
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return digits or None


def fernet_key(raw: str) -> bytes:
    """TOKEN_ENCRYPTION_KEY as a Fernet key. A proper Fernet key is used as it is; any other long
    random value (such as one Render generates) is turned into one, so both kinds work."""
    import base64
    import hashlib
    from cryptography.fernet import Fernet
    raw = (raw or "").strip()
    try:
        Fernet(raw.encode())
        return raw.encode()
    except (ValueError, TypeError):
        if len(raw) < 32:
            raise ValueError("TOKEN_ENCRYPTION_KEY is missing or too short") from None
        return base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest())
