import concurrent.futures
import pytest
from flask import Flask
from werkzeug.security import generate_password_hash

from web.security import (
    LoginBruteForceProtector,
    SlidingWindowRateLimiter,
    get_client_ip,
    get_or_create_csrf_token,
    validate_csrf_token,
    verify_admin_credentials,
)

pytestmark = pytest.mark.unit


def test_bruteforce_protector_lockout_and_exponential_backoff(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("web.security.time.monotonic", lambda: now[0])

    protector = LoginBruteForceProtector(
        max_attempts=3,
        window_seconds=60,
        lockout_seconds=120,
        max_lockout_seconds=480,
        account_max_attempts=10,
    )

    # First 2 failures: not locked
    locked, retry, rem = protector.record_failure("10.0.0.1", "admin")
    assert (locked, retry, rem) == (False, 0, 2)
    locked, retry, rem = protector.record_failure("10.0.0.1", "admin")
    assert (locked, retry, rem) == (False, 0, 1)

    # 3rd failure triggers 1st strike lockout (120s)
    locked, retry, rem = protector.record_failure("10.0.0.1", "admin")
    assert locked is True
    assert retry == 120
    assert rem == 0
    assert protector.is_blocked("10.0.0.1", "admin") == (True, 120)

    # Still blocked at +60s
    now[0] += 60.0
    blocked, retry = protector.is_blocked("10.0.0.1", "admin")
    assert blocked is True
    assert retry == 60

    # Expires at +121s; next 3 failures double lockout to 240s
    now[0] += 61.0
    assert protector.is_blocked("10.0.0.1", "admin") == (False, 0)
    for _ in range(2):
        locked, _, _ = protector.record_failure("10.0.0.1", "admin")
        assert locked is False
    locked, retry, _ = protector.record_failure("10.0.0.1", "admin")
    assert locked is True
    assert retry == 240


def test_bruteforce_protector_distributed_account_lockout():
    protector = LoginBruteForceProtector(
        max_attempts=5,
        window_seconds=300,
        lockout_seconds=600,
        account_max_attempts=6,
    )
    # 6 different IPs trying the same username triggers account-level lockout
    for i in range(5):
        locked, _, _ = protector.record_failure(f"192.168.1.{i + 10}", "admin")
        assert locked is False

    locked, retry, _ = protector.record_failure("192.168.1.99", "admin")
    assert locked is True
    assert retry == 600
    assert protector.is_blocked("203.0.113.50", "admin")[0] is True


def test_bruteforce_protector_success_resets_state():
    protector = LoginBruteForceProtector(max_attempts=3, window_seconds=300, lockout_seconds=600)
    protector.record_failure("10.0.0.2", "admin")
    protector.record_failure("10.0.0.2", "admin")
    protector.record_success("10.0.0.2", "admin")

    locked, _, rem = protector.record_failure("10.0.0.2", "admin")
    assert locked is False
    assert rem == 2


def test_bruteforce_protector_thread_safety():
    protector = LoginBruteForceProtector(max_attempts=20, window_seconds=60, lockout_seconds=300, account_max_attempts=50)

    def fail_once(idx):
        return protector.record_failure("10.0.0.5", "admin")

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(fail_once, range(25)))

    assert any(r[0] is True for r in results)
    assert protector.is_blocked("10.0.0.5", "admin")[0] is True


def test_sliding_window_rate_limiter(monkeypatch):
    now = [500.0]
    monkeypatch.setattr("web.security.time.monotonic", lambda: now[0])

    limiter = SlidingWindowRateLimiter()
    assert limiter.allow("k1", 2, 10) == (True, 0, 1)
    assert limiter.allow("k1", 2, 10) == (True, 0, 0)

    allowed, retry_after, remaining = limiter.allow("k1", 2, 10)
    assert allowed is False
    assert retry_after == 10
    assert remaining == 0

    now[0] += 11.0
    assert limiter.allow("k1", 2, 10)[0] is True


def test_verify_admin_credentials_plaintext_and_hash():
    assert verify_admin_credentials("admin", "secret", "admin", expected_password="secret") is True
    assert verify_admin_credentials("admin", "wrong", "admin", expected_password="secret") is False
    assert verify_admin_credentials("other", "secret", "admin", expected_password="secret") is False

    pw_hash = generate_password_hash("SuperStrong!2026")
    assert verify_admin_credentials(
        "admin", "SuperStrong!2026", "admin", expected_password="ignored", expected_password_hash=pw_hash
    ) is True
    assert verify_admin_credentials(
        "admin", "ignored", "admin", expected_password="ignored", expected_password_hash=pw_hash
    ) is False


def test_get_client_ip_anti_spoofing():
    flask_app = Flask(__name__)
    with flask_app.test_request_context(
        "/login",
        environ_base={"REMOTE_ADDR": "10.0.0.50"},
        headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.10"},
    ):
        from flask import request

        assert get_client_ip(request, trusted_proxy_count=0) == "10.0.0.50"
        assert get_client_ip(request, trusted_proxy_count=1) == "198.51.100.10"
        assert get_client_ip(request, trusted_proxy_count=2) == "1.2.3.4"


def test_csrf_token_lifecycle():
    sess = {}
    t1 = get_or_create_csrf_token(sess)
    t2 = get_or_create_csrf_token(sess)
    assert t1 == t2
    assert len(t1) >= 32
    assert validate_csrf_token(sess, t1) is True
    assert validate_csrf_token(sess, "invalid-token") is False
    assert validate_csrf_token({}, t1) is False
