from __future__ import annotations

from dataclasses import dataclass
from collections import deque
import secrets
import threading
import time

COOKIE = "battery_cycler_session"


@dataclass
class Login:
    username: str
    role: str
    expires: float
    csrf: str


class Auth:
    def __init__(self, config):
        self.users = tuple(config["users"])
        self.span = float(config["session_hours"])*3600
        self.sessions = {}
        self.failed = {}
        self.lock = threading.RLock()

    def login(self, user, password, client):
        now = time.monotonic()
        # Bound credential lengths and rate-limit per IP and IP/account.
        user = user if isinstance(user, str) and len(user) <= 256 else ""
        password = password if isinstance(password, str) and len(password) <= 4096 else ""
        keys = (("ip", client), ("account", client, user))
        with self.lock:
            for key in list(self.failed):
                while self.failed[key] and now-self.failed[key][0] >= 60:
                    self.failed[key].popleft()
                if not self.failed[key]:
                    self.failed.pop(key, None)
            for key in keys:
                if len(self.failed.get(key, ())) >= 5:
                    return None, "Too many attempts; retry in 60 seconds", 429
            matched = None
            for u in self.users:
                # Compare using bytes to support non-ASCII credentials.
                valid_name = secrets.compare_digest(u["username"].encode(), user.encode())
                valid_password = secrets.compare_digest(u["password"].encode(), password.encode())
                if valid_name and valid_password:
                    matched = u
            if matched is None:
                for key in keys:
                    self.failed.setdefault(key, deque(maxlen=5)).append(now)
                return None, "Invalid credentials", 401
            for token in list(self.sessions):
                if self.sessions[token].expires <= now:
                    self.sessions.pop(token, None)
            token = secrets.token_urlsafe(32)
            self.sessions[token] = Login(matched["username"], matched["role"], now+self.span, secrets.token_urlsafe(24))
            return token, None, 200

    def get(self, token):
        if not token:
            return None
        with self.lock:
            auth = self.sessions.get(token)
            if auth and auth.expires > time.monotonic():
                return auth
            self.sessions.pop(token, None)
            return None

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)
