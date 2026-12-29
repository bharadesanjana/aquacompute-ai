import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from collections import OrderedDict
from datetime import datetime, timezone
from threading import Lock
from time import monotonic, time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

COOKIE = "aqua_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
DISPLAY_NAME = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


def normalize_email(email):
    normalized = email.strip().lower()
    if not re.fullmatch(r"[^@\s]{1,64}@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}", normalized) or len(normalized) > 254:
        raise ValueError("Enter a valid email address.")
    return normalized


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[str, StringConstraints(max_length=254)]
    password: Annotated[str, StringConstraints(min_length=12, max_length=128)]

    @field_validator("email")
    @classmethod
    def email_format(cls, value):
        return normalize_email(value)


class Registration(Credentials):
    display_name: DISPLAY_NAME


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DISPLAY_NAME


def derive_password(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2, dklen=32)


def hash_password(password):
    salt = secrets.token_bytes(16)
    return f"scrypt-32768-8-3${salt.hex()}${derive_password(password, salt).hex()}"


def verify_password(password, saved):
    if saved is None:
        derive_password(password, bytes(16))
        return False
    algorithm, salt, expected = saved.split("$")
    if algorithm != "scrypt-32768-8-3":
        return False
    return hmac.compare_digest(derive_password(password, bytes.fromhex(salt)), bytes.fromhex(expected))


def token_hash(token):
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()


PUBLIC_USER = ("id", "email", "display_name", "created_at")


def public_user(user):
    return {field: user[field] for field in PUBLIC_USER}


class AuthRepository:
    def __init__(self, repository):
        self.repository = repository

    def get_user(self, email):
        with self.repository.transaction() as db:
            return db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

    def register(self, email, display_name, password_hash, session_hash, prior, now):
        with self.repository.transaction() as db:
            user = db.execute("""
                INSERT INTO users (email, display_name, password_hash, created_at)
                VALUES (?, ?, ?, ?) ON CONFLICT (email) DO NOTHING RETURNING *
            """, (email, display_name, password_hash, datetime.fromtimestamp(now, timezone.utc).isoformat())).fetchone()
            if user is not None:
                self.issue_session(db, user["id"], session_hash, now)
                if prior:
                    db.execute("DELETE FROM sessions WHERE token_hash = ?", (prior,))
            return user

    @staticmethod
    def issue_session(db, user_id, session_hash, now):
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        db.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                   (session_hash, user_id, now + SESSION_SECONDS))

    def sign_in(self, user_id, session_hash, prior, now):
        with self.repository.transaction() as db:
            self.issue_session(db, user_id, session_hash, now)
            if prior:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (prior,))

    def revoke(self, session_hash):
        if session_hash:
            with self.repository.transaction() as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (session_hash,))

    def current_user(self, session_hash, now):
        if not session_hash:
            return None
        with self.repository.transaction() as db:
            return db.execute("""
                SELECT users.id, email, display_name, created_at FROM users
                JOIN sessions ON sessions.user_id = users.id
                WHERE sessions.token_hash = ? AND sessions.expires_at > ?
            """, (session_hash, now)).fetchone()

    def update_profile(self, user_id, display_name):
        with self.repository.transaction() as db:
            return db.execute("""
                UPDATE users SET display_name = ? WHERE id = ? RETURNING id, email, display_name, created_at
            """, (display_name, user_id)).fetchone()


class LoginLimiter:
    def __init__(self):
        self.attempts = OrderedDict()
        self.lock = Lock()

    def check(self, request):
        address = request.client.host if request.client else "local"
        window = int(monotonic() // 60)
        with self.lock:
            previous, count = self.attempts.get(address, (window, 0))
            count = count if previous == window else 0
            if count >= 20:
                raise HTTPException(429, "Too many sign-in attempts. Try again in a minute.")
            self.attempts[address] = (window, count + 1)
            self.attempts.move_to_end(address)
            if len(self.attempts) > 2048:
                self.attempts.popitem(last=False)


def secure_cookie(request):
    return (request.url.scheme == "https" or os.environ.get("AQUA_SECURE_COOKIES") == "1"
            or request.url.hostname not in {"localhost", "127.0.0.1", "::1"})


def auth_routes(repository):
    accounts = AuthRepository(repository)
    limiter = LoginLimiter()
    router = APIRouter(prefix="/api/auth")

    def current_user(request: Request):
        user = accounts.current_user(token_hash(request.cookies.get(COOKIE)), int(time()))
        if user is None:
            raise HTTPException(401, "Sign in to continue.")
        return public_user(user)

    def set_session(request, response, token):
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="strict",
                            secure=secure_cookie(request), path="/")

    @router.post("/register", status_code=201)
    def register(data: Registration, request: Request, response: Response):
        limiter.check(request)
        token = secrets.token_urlsafe(32)
        user = accounts.register(
            data.email, data.display_name, hash_password(data.password), token_hash(token),
            token_hash(request.cookies.get(COOKIE)), int(time()),
        )
        if user is None:
            raise HTTPException(409, "An account with this email already exists. Sign in instead.")
        set_session(request, response, token)
        return public_user(user)

    @router.post("/login")
    def login(data: Credentials, request: Request, response: Response):
        limiter.check(request)
        user = accounts.get_user(data.email)
        if not verify_password(data.password, user["password_hash"] if user is not None else None):
            raise HTTPException(401, "Email or password is incorrect.")
        token = secrets.token_urlsafe(32)
        accounts.sign_in(user["id"], token_hash(token), token_hash(request.cookies.get(COOKIE)), int(time()))
        set_session(request, response, token)
        return public_user(user)

    @router.get("/me")
    def profile(user=Depends(current_user)):
        return user

    @router.put("/me")
    def edit_profile(data: ProfileInput, user=Depends(current_user)):
        updated = accounts.update_profile(user["id"], data.display_name)
        if updated is None:
            raise HTTPException(401, "Sign in to continue.")
        return public_user(updated)

    @router.post("/logout")
    def logout(request: Request, response: Response):
        accounts.revoke(token_hash(request.cookies.get(COOKIE)))
        response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=secure_cookie(request), path="/")
        return {"logged_out": True}

    return router, current_user
