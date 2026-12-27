"""Signing in: scrypt password hashes and opaque session tokens.

A token is shown to the client once and stored only as its SHA-256, like the gateway's
keys, so the sessions table can't be replayed. Sessions expire after a working day.
The standard library's scrypt is enough for two demo accounts; no new dependency.
"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy.orm import Session

from app.people.tables import Role, User, UserSession

SESSION_LIFETIME: Final = timedelta(hours=12)
# OWASP's scrypt minimum (N=2^17, r=8, p=1), about 0.1 s and 128 MB per check.
SCRYPT_N: Final = 2**17
SCRYPT_R: Final = 8
SCRYPT_P: Final = 1
SCRYPT_MAX_MEMORY: Final = 256 * 1024 * 1024
SALT_BYTES: Final = 16
TOKEN_BYTES: Final = 32


def hash_password(password: str, salt: bytes | None = None) -> str:
    """ "scrypt$<salt hex>$<hash hex>": the parameters are the constants above."""
    salt = salt or secrets.token_bytes(SALT_BYTES)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, maxmem=SCRYPT_MAX_MEMORY
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def password_matches(password: str, stored: str) -> bool:
    scheme, salt_hex, _ = stored.split("$")
    if scheme != "scrypt":
        return False
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt_hex)), stored)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(
    session: Session, username: str, display_name: str, role: Role, password: str
) -> User:
    user = User(
        username=username,
        display_name=display_name,
        role=role,
        password_hash=hash_password(password),
    )
    session.add(user)
    session.flush()
    return user


def sign_in(session: Session, username: str, password: str) -> tuple[str, datetime] | None:
    """A new session token and its expiry, or None if the name or password is wrong."""
    user = session.get(User, username)
    if user is None:
        hash_password(password)  # Same work as a real check, so timing doesn't reveal names.
        return None
    if not password_matches(password, user.password_hash):
        return None
    token = secrets.token_urlsafe(TOKEN_BYTES)
    expires_at = datetime.now(UTC) + SESSION_LIFETIME
    session.add(
        UserSession(token_sha256=token_digest(token), username=username, expires_at=expires_at)
    )
    session.flush()
    return token, expires_at


def user_for_token(session: Session, token: str) -> User | None:
    """The signed-in user, or None for an unknown or expired token."""
    signed_in = session.get(UserSession, token_digest(token))
    if signed_in is None or signed_in.expires_at <= datetime.now(UTC):
        return None
    return session.get(User, signed_in.username)


def sign_out(session: Session, token: str) -> None:
    signed_in = session.get(UserSession, token_digest(token))
    if signed_in is not None:
        session.delete(signed_in)
