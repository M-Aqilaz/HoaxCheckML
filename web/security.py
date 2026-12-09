import hmac
import logging
import math
import os
import secrets
import threading
import time
from collections import deque
from werkzeug.security import check_password_hash


security_logger = logging.getLogger("hoaxcheck.security")
if not security_logger.handlers:
    _handler = logging.StreamHandler()
    _formatter = logging.Formatter(
        "[%(asctime)s] %(levelname)s %(name)s: %(message)s"
    )
    _handler.setFormatter(_formatter)
    security_logger.addHandler(_handler)
    security_logger.setLevel(logging.INFO)


def get_client_ip(request, trusted_proxy_count=0):
    """
    Resolve client IP safely.
    Ignores X-Forwarded-For unless trusted_proxy_count > 0 so attackers
    cannot spoof X-Forwarded-For headers to bypass IP rate/brute-force limits.
    """
    remote_addr = (request.remote_addr or "127.0.0.1").strip()
    if trusted_proxy_count <= 0:
        return remote_addr

    forwarded_for = request.headers.get("X-Forwarded-For", "")
    if not forwarded_for:
        return remote_addr

    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    if not hops:
        return remote_addr

    idx = max(0, len(hops) - trusted_proxy_count)
    return hops[idx]


def verify_admin_credentials(
    username,
    password,
    expected_username,
    expected_password="",
    expected_password_hash="",
):
    """
    Constant-time verification of admin username and password.
    Supports hashed passwords via ADMIN_PASSWORD_HASH (scrypt/pbkdf2)
    and falls back to hmac.compare_digest for plaintext env credentials.
    """
    if not isinstance(username, str) or not isinstance(password, str):
        return False

    user_ok = hmac.compare_digest(
        username.encode("utf-8"),
        (expected_username or "").encode("utf-8"),
    )

    if expected_password_hash:
        pass_ok = check_password_hash(expected_password_hash, password)
    else:
        pass_ok = hmac.compare_digest(
            password.encode("utf-8"),
            (expected_password or "").encode("utf-8"),
        )

    # Evaluate both before returning to avoid timing leak on username existence
    return bool(user_ok and pass_ok)


class LoginBruteForceProtector:
    """
    Thread-safe brute-force protector with:
    - Per-IP sliding-window failure tracking + exponential lockout
    - Per-(IP, username) tracking
    - Per-username distributed brute-force tracking across rotating IPs
    """

    def __init__(
        self,
        max_attempts=5,
        window_seconds=300,
        lockout_seconds=900,
        max_lockout_seconds=3600,
        account_max_attempts=10,
    ):
        self.max_attempts = max(1, int(max_attempts))
        self.window_seconds = max(1, int(window_seconds))
        self.lockout_seconds = max(1, int(lockout_seconds))
        self.max_lockout_seconds = max(self.lockout_seconds, int(max_lockout_seconds))
        self.account_max_attempts = max(self.max_attempts, int(account_max_attempts))

        self._lock = threading.RLock()
        self._failures = {}      # key -> deque[float]
        self._locked_until = {}  # key -> float (monotonic deadline)
        self._strikes = {}       # key -> int (consecutive lockouts)

    @staticmethod
    def _normalize_username(username):
        return (username or "").strip().lower()

    def _keys_for(self, ip, username=""):
        norm_user = self._normalize_username(username)
        keys = [(f"ip:{ip}", self.max_attempts)]
        if norm_user:
            keys.append((f"ip_user:{ip}:{norm_user}", self.max_attempts))
            keys.append((f"user:{norm_user}", self.account_max_attempts))
        return keys

    def _prune_window(self, key, now):
        dq = self._failures.get(key)
        if not dq:
            return
        cutoff = now - self.window_seconds
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if not dq:
            self._failures.pop(key, None)

    def _cleanup_expired_lockout(self, key, now):
        until = self._locked_until.get(key)
        if until is not None and now >= until:
            self._locked_until.pop(key, None)
            self._failures.pop(key, None)

    def is_blocked(self, ip, username=""):
        """Return (blocked: bool, retry_after_seconds: int)."""
        now = time.monotonic()
        max_remaining = 0.0
        with self._lock:
            for key, _ in self._keys_for(ip, username):
                self._cleanup_expired_lockout(key, now)
                until = self._locked_until.get(key)
                if until is not None and until > now:
                    max_remaining = max(max_remaining, until - now)
        if max_remaining > 0:
            return True, max(1, int(math.ceil(max_remaining)))
        return False, 0

    def record_failure(self, ip, username=""):
        """
        Record a failed login attempt.
        Returns (locked: bool, retry_after_seconds: int, attempts_remaining: int).
        """
        now = time.monotonic()
        locked_now = False
        max_retry = 0
        min_remaining = self.max_attempts

        with self._lock:
            for key, threshold in self._keys_for(ip, username):
                self._cleanup_expired_lockout(key, now)
                existing_until = self._locked_until.get(key)
                if existing_until is not None and existing_until > now:
                    locked_now = True
                    max_retry = max(max_retry, int(math.ceil(existing_until - now)))
                    min_remaining = 0
                    continue

                self._prune_window(key, now)
                dq = self._failures.setdefault(key, deque())
                dq.append(now)

                count = len(dq)
                if count >= threshold:
                    strikes = self._strikes.get(key, 0) + 1
                    self._strikes[key] = strikes
                    duration = min(
                        self.lockout_seconds * (2 ** (strikes - 1)),
                        self.max_lockout_seconds,
                    )
                    self._locked_until[key] = now + duration
                    dq.clear()
                    locked_now = True
                    max_retry = max(max_retry, int(math.ceil(duration)))
                    min_remaining = 0
                else:
                    min_remaining = min(min_remaining, threshold - count)

        return locked_now, max_retry, max(0, min_remaining)

    def record_success(self, ip, username=""):
        """Clear failure/lockout history for this IP and username after valid login."""
        norm_user = self._normalize_username(username)
        with self._lock:
            keys_to_clear = [f"ip:{ip}"]
            if norm_user:
                keys_to_clear.append(f"ip_user:{ip}:{norm_user}")
                keys_to_clear.append(f"user:{norm_user}")
            for key in keys_to_clear:
                self._failures.pop(key, None)
                self._locked_until.pop(key, None)
                self._strikes.pop(key, None)

    def reset(self):
        """Reset all tracked state (intended for tests)."""
        with self._lock:
            self._failures.clear()
            self._locked_until.clear()
            self._strikes.clear()


class SlidingWindowRateLimiter:
    """Thread-safe per-bucket sliding-window HTTP rate limiter."""

    def __init__(self):
        self._lock = threading.RLock()
        self._hits = {}  # key -> deque[float]

    def allow(self, key, max_requests, window_seconds):
        """
        Check whether a request is allowed under (max_requests, window_seconds).
        Returns (allowed: bool, retry_after_seconds: int, remaining: int).
        """
        max_requests = max(1, int(max_requests))
        window_seconds = max(1, int(window_seconds))
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            dq = self._hits.get(key)
            if dq is None:
                dq = deque()
                self._hits[key] = dq
            else:
                while dq and dq[0] <= cutoff:
                    dq.popleft()

            if len(dq) >= max_requests:
                oldest = dq[0]
                retry_after = max(1, int(math.ceil((oldest + window_seconds) - now)))
                return False, retry_after, 0

            dq.append(now)
            return True, 0, max(0, max_requests - len(dq))

    def reset(self):
        with self._lock:
            self._hits.clear()


def get_or_create_csrf_token(session_obj):
    """Return the session-bound CSRF token, generating one if absent."""
    token = session_obj.get("_csrf_token")
    if not token or not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        session_obj["_csrf_token"] = token
    return token


def validate_csrf_token(session_obj, provided_token):
    """Validate CSRF token in constant time."""
    expected = session_obj.get("_csrf_token")
    if not expected or not isinstance(expected, str):
        return False
    if not provided_token or not isinstance(provided_token, str):
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided_token.encode("utf-8"))


def build_csp_header():
    """Content-Security-Policy compatible with Bootstrap, Chart.js, Google Fonts & inline scripts."""
    return (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net data:; "
        "img-src 'self' data: https:; "
        "connect-src 'self' https://cdn.jsdelivr.net; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )


def env_int(name, default):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default
