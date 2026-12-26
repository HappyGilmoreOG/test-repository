"""USERS AND SIGN-IN, shared by the plant and corporate apps.

Roles:
  operator   - view dashboards and reports
  supervisor - view dashboards and reports
  admin      - everything above, plus configuration and user management

In plain English:
  Passwords are never stored, only a salted hash of them (hash_password / verify_password).
  Signing in creates a random session token kept in a browser cookie for SESSION_HOURS.
  current_user() and admin_user() are the checks every web address uses (see plant_app.py).

Common changes:
  - Stay signed in longer/shorter: SESSION_HOURS below.
  - Give supervisors extra rights: see the note in plant_app.py.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .db import Database

ROLES = ("operator", "supervisor", "admin")
SESSION_COOKIE = "plantmon_session"
SESSION_HOURS = 12
_ITER = 200_000


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, it, salt, dk = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(got.hex(), dk)
    except Exception:
        return False


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class UserIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.@-]+$")
    password: Optional[str] = Field(None, min_length=8, max_length=200)
    role: str = Field(..., pattern="^(operator|supervisor|admin)$")
    display_name: str = ""


class LoginIn(BaseModel):
    username: str
    password: str


class PasswordIn(BaseModel):
    old_password: str
    new_password: str = Field(..., min_length=8, max_length=200)


class Auth:
    def __init__(self, db: Database, secure_cookies: bool = False):
        self.db = db
        self.secure_cookies = secure_cookies

    def ensure_admin(self, password: Optional[str]) -> Optional[str]:
        """Create the first admin on an empty database. Returns the password if generated."""
        if self.db.one("SELECT 1 AS x FROM users LIMIT 1"):
            return None
        generated = None
        if not password:
            password = generated = secrets.token_urlsafe(12)
        self.create_user("admin", password, "admin", "Administrator")
        return generated

    def create_user(self, username: str, password: str, role: str, display_name: str = "") -> None:
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO users(username,pw_hash,role,display_name,created_ts) VALUES (?,?,?,?,?)",
                (username, hash_password(password), role, display_name, time.time()),
            )

    def login(self, username: str, password: str) -> Optional[str]:
        u = self.db.one("SELECT * FROM users WHERE username=?", (username,))
        if not u or not verify_password(password, u["pw_hash"]):
            return None
        token = secrets.token_urlsafe(32)
        with self.db.connect() as c:
            c.execute("DELETE FROM sessions WHERE expires_ts < ?", (time.time(),))
            c.execute(
                "INSERT INTO sessions(token_hash,username,expires_ts) VALUES (?,?,?)",
                (sha(token), username, time.time() + SESSION_HOURS * 3600),
            )
        return token

    def user_for(self, token: Optional[str]) -> Optional[dict]:
        if not token:
            return None
        return self.db.one(
            """SELECT u.username, u.role, u.display_name FROM sessions s JOIN users u USING(username)
               WHERE s.token_hash=? AND s.expires_ts > ?""",
            (sha(token), time.time()),
        )

    def audit(self, user: dict, action: str, detail: str = "") -> None:
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO audit_log(ts,username,action,detail) VALUES (?,?,?,?)",
                (time.time(), user["username"], action, detail[:2000]),
            )

    # ---------------------------------------------------------------- deps
    def current_user(self, request: Request) -> dict:
        u = self.user_for(request.cookies.get(SESSION_COOKIE))
        if not u:
            raise HTTPException(401, "Not signed in")
        return u

    def admin_user(self, request: Request) -> dict:
        u = self.current_user(request)
        if u["role"] != "admin":
            raise HTTPException(403, "Admins only")
        return u

    # ---------------------------------------------------------------- routes
    def router(self) -> APIRouter:
        r = APIRouter(prefix="/api")
        viewer = Depends(self.current_user)
        admin = Depends(self.admin_user)

        @r.post("/login")
        def login(body: LoginIn, response: Response):
            token = self.login(body.username, body.password)
            if not token:
                time.sleep(0.5)
                raise HTTPException(401, "Wrong username or password")
            response.set_cookie(
                SESSION_COOKIE, token, httponly=True, samesite="strict",
                secure=self.secure_cookies, max_age=SESSION_HOURS * 3600,
            )
            return self.user_for(token)

        @r.post("/logout")
        def logout(request: Request, response: Response):
            tok = request.cookies.get(SESSION_COOKIE)
            if tok:
                with self.db.connect() as c:
                    c.execute("DELETE FROM sessions WHERE token_hash=?", (sha(tok),))
            response.delete_cookie(SESSION_COOKIE)
            return {"ok": True}

        @r.get("/me")
        def me(user: dict = viewer):
            return user

        @r.post("/me/password")
        def change_password(body: PasswordIn, user: dict = viewer):
            u = self.db.one("SELECT pw_hash FROM users WHERE username=?", (user["username"],))
            if not verify_password(body.old_password, u["pw_hash"]):
                raise HTTPException(400, "Current password is wrong")
            with self.db.connect() as c:
                c.execute("UPDATE users SET pw_hash=? WHERE username=?", (hash_password(body.new_password), user["username"]))
            self.audit(user, "change_password")
            return {"ok": True}

        @r.get("/users")
        def list_users(user: dict = admin):
            return self.db.query("SELECT username, role, display_name, created_ts FROM users ORDER BY username")

        @r.post("/users")
        def upsert_user(body: UserIn, user: dict = admin):
            exists = self.db.one("SELECT role FROM users WHERE username=?", (body.username,))
            if exists:
                if exists["role"] == "admin" and body.role != "admin" and self._admins() <= 1:
                    raise HTTPException(400, "Cannot demote the last admin")
                with self.db.connect() as c:
                    c.execute("UPDATE users SET role=?, display_name=? WHERE username=?",
                              (body.role, body.display_name, body.username))
                    if body.password:
                        c.execute("UPDATE users SET pw_hash=? WHERE username=?",
                                  (hash_password(body.password), body.username))
                        c.execute("DELETE FROM sessions WHERE username=?", (body.username,))
                self.audit(user, "update_user", f"{body.username} role={body.role}")
            else:
                if not body.password:
                    raise HTTPException(400, "A password is required for a new user")
                self.create_user(body.username, body.password, body.role, body.display_name)
                self.audit(user, "create_user", f"{body.username} role={body.role}")
            return {"ok": True}

        @r.delete("/users/{username}")
        def delete_user(username: str, user: dict = admin):
            u = self.db.one("SELECT role FROM users WHERE username=?", (username,))
            if not u:
                raise HTTPException(404, "No such user")
            if u["role"] == "admin" and self._admins() <= 1:
                raise HTTPException(400, "Cannot delete the last admin")
            with self.db.connect() as c:
                c.execute("DELETE FROM users WHERE username=?", (username,))
            self.audit(user, "delete_user", username)
            return {"ok": True}

        @r.get("/audit")
        def audit_log(user: dict = admin):
            return self.db.query("SELECT * FROM audit_log ORDER BY ts DESC LIMIT 500")

        return r

    def _admins(self) -> int:
        return self.db.one("SELECT COUNT(*) AS n FROM users WHERE role='admin'")["n"]
