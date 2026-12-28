"""Signing in: scrypt password hashes and opaque session tokens.

A token is shown to the client once and stored only as its SHA-256, like the gateway's
keys, so the sessions table can't be replayed. Sessions expire after a working day.
The standard library's scrypt is enough for two demo accounts; no new dependency.
"""

import hashlib
import hmac
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy.orm import Session

from app.people.tables import Role, User, UserSession

SESSION_LIFETIME: Final = timedelta(hours=12)
# OWASP's scrypt setting with N=2^14, r=8, p=5: the same work as its N=2^17, p=1 minimum,
# in 16 MiB per check instead of 128 MiB. The 128 MiB setting let two sign-ins at once
# exceed the API container's 192 MiB limit (compose.yaml) and crash it, and the demo's
# sign-in page is public (D25). OpenSSL runs the p lanes one after another, so memory
# stays at 128 * r * N bytes.
SCRYPT_N: Final = 2**14
SCRYPT_R: Final = 8
SCRYPT_P: Final = 5
SCRYPT_MAX_MEMORY: Final = 32 * 1024 * 1024
# Checks run only on this pool's threads, at most this many at a time. The API idles at
# about 142 MiB of its 192 MiB (measured 2026-12-27), so two checks (32 MiB) fit. The pool,
# not a semaphore, because glibc keeps a thread's freed 16 MiB in that thread's arena:
# checks spread over FastAPI's 40 worker threads held up to 40 x 16 MiB, and ten sign-ins
# at once pushed 100 MiB into swap. A check takes about 0.1 s, so the queue is short.
PASSWORD_CHECKS_AT_ONCE: Final = 2
SALT_BYTES: Final = 16
TOKEN_BYTES: Final = 32

password_check_pool = ThreadPoolExecutor(
    max_workers=PASSWORD_CHECKS_AT_ONCE, thread_name_prefix="password-check"
)


def scrypt_digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, maxmem=SCRYPT_MAX_MEMORY
    )


def hash_password(password: str, salt: bytes | None = None) -> str:
    """ "scrypt$<salt hex>$<hash hex>": the parameters are the constants above."""
    salt = salt or secrets.token_bytes(SALT_BYTES)
    digest = password_check_pool.submit(scrypt_digest, password, salt).result()
    return f"scrypt${salt.hex()}${digest.hex()}"


def password_matches(password: str, stored: str) -> bool:
    """Whether `password` is the one `stored` (from `hash_password`) was made from."""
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
