import json
import pytest
from werkzeug.security import generate_password_hash

import web.app as app_module

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def reset_security_state():
    app_module.login_protector.reset()
    app_module.rate_limiter.reset()
    yield
    app_module.login_protector.reset()
    app_module.rate_limiter.reset()


def test_login_bruteforce_lockout_and_blocks_even_valid_password(client):
    """Brute-force 5 percobaan gagal mengunci IP/akun dengan HTTP 429 + Retry-After."""
    for i in range(app_module.login_protector.max_attempts - 1):
        resp = client.post(
            "/login",
            data={"username": "admin", "password": f"wrong-{i}"},
            follow_redirects=False,
        )
        assert resp.status_code == 200
        assert b"Username atau password salah" in resp.data

    # Percobaan ke-5 memicu lockout HTTP 429
    resp_lock = client.post(
        "/login",
        data={"username": "admin", "password": "wrong-final"},
        follow_redirects=False,
    )
    assert resp_lock.status_code == 429
    assert int(resp_lock.headers.get("Retry-After", "0")) > 0
    assert b"dikunci sementara" in resp_lock.data

    # Bahkan kredensial valid pun ditolak selama masa lockout
    resp_valid_while_locked = client.post(
        "/login",
        data={"username": app_module.ADMIN_USERNAME, "password": app_module.ADMIN_PASSWORD},
        follow_redirects=False,
    )
    assert resp_valid_while_locked.status_code == 429
    with client.session_transaction() as sess:
        assert not sess.get("logged_in")


def test_login_xff_spoofing_cannot_bypass_lockout(client):
    """Header X-Forwarded-For palsu tidak dapat mem-bypass lockout IP saat TRUSTED_PROXY_COUNT=0."""
    for i in range(app_module.login_protector.max_attempts):
        client.post(
            "/login",
            data={"username": "admin", "password": "bad"},
            headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
        )

    resp_spoofed = client.post(
        "/login",
        data={"username": app_module.ADMIN_USERNAME, "password": app_module.ADMIN_PASSWORD},
        headers={"X-Forwarded-For": "198.51.100.250"},
    )
    assert resp_spoofed.status_code == 429


def test_login_distributed_bruteforce_across_trusted_proxy_ips(client, monkeypatch):
    """Serangan distributed brute-force dari IP berbeda terhadap akun yang sama tetap terkunci."""
    monkeypatch.setitem(app_module.app.config, "TRUSTED_PROXY_COUNT", 1)
    max_acc = app_module.login_protector.account_max_attempts

    for i in range(max_acc - 1):
        resp = client.post(
            "/login",
            data={"username": "admin", "password": "wrong"},
            headers={"X-Forwarded-For": f"198.51.100.{i + 1}"},
        )
        assert resp.status_code == 200

    resp_lock = client.post(
        "/login",
        data={"username": "admin", "password": "wrong"},
        headers={"X-Forwarded-For": "198.51.100.200"},
    )
    assert resp_lock.status_code == 429


def test_login_success_resets_failures_and_prevents_session_fixation(client):
    """Login sukses me-reset counter gagal dan menghapus key session lama (anti session fixation)."""
    with client.session_transaction() as sess:
        sess["attacker_preseeded_key"] = "evil"

    for _ in range(app_module.login_protector.max_attempts - 1):
        r_fail = client.post("/login", data={"username": "admin", "password": "wrong"})
        assert r_fail.status_code == 200

    r_ok = client.post(
        "/login",
        data={"username": app_module.ADMIN_USERNAME, "password": app_module.ADMIN_PASSWORD},
        follow_redirects=False,
    )
    assert r_ok.status_code == 302
    assert "/dataset" in r_ok.headers["Location"]

    with client.session_transaction() as sess:
        assert sess.get("logged_in") is True
        assert "attacker_preseeded_key" not in sess
        assert isinstance(sess.get("_csrf_token"), str)


def test_login_with_password_hash(client, monkeypatch):
    """ADMIN_PASSWORD_HASH diverifikasi aman menggunakan check_password_hash."""
    pw_hash = generate_password_hash("KuatSekali#2026")
    monkeypatch.setattr(app_module, "ADMIN_PASSWORD_HASH", pw_hash)

    r_bad = client.post("/login", data={"username": app_module.ADMIN_USERNAME, "password": app_module.ADMIN_PASSWORD})
    assert r_bad.status_code == 200
    assert b"Username atau password salah" in r_bad.data

    r_ok = client.post(
        "/login",
        data={"username": app_module.ADMIN_USERNAME, "password": "KuatSekali#2026"},
        follow_redirects=False,
    )
    assert r_ok.status_code == 302


def test_idle_session_timeout_expires_session(logged_in_client):
    """Session yang melewati batas idle timeout otomatis di-clear dan redirect ke /login."""
    with logged_in_client.session_transaction() as sess:
        sess["last_active"] = 1  # epoch lama

    resp = logged_in_client.get("/dataset", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]
    with logged_in_client.session_transaction() as sess:
        assert not sess.get("logged_in")


def test_csrf_protection_enforced_on_forms(client, monkeypatch):
    """Saat CSRF aktif, POST form tanpa token ditolak HTTP 403; dengan token valid berhasil."""
    monkeypatch.setitem(app_module.app.config, "CSRF_ENFORCE_IN_TESTS", True)

    # Tanpa token -> 403
    r_no_csrf = client.post(
        "/login",
        data={"username": app_module.ADMIN_USERNAME, "password": app_module.ADMIN_PASSWORD},
        follow_redirects=False,
    )
    assert r_no_csrf.status_code == 403

    # Ambil halaman GET /login untuk memperoleh session CSRF token
    client.get("/login")
    with client.session_transaction() as sess:
        token = sess.get("_csrf_token")
    assert token

    r_with_csrf = client.post(
        "/login",
        data={
            "username": app_module.ADMIN_USERNAME,
            "password": app_module.ADMIN_PASSWORD,
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert r_with_csrf.status_code == 302
    assert "/dataset" in r_with_csrf.headers["Location"]


def test_security_headers_and_cookie_flags(client):
    """Response memiliki HTTP security headers lengkap dan cookie session HttpOnly/SameSite."""
    r_login = client.get("/login")
    assert r_login.status_code == 200
    assert r_login.headers.get("X-Content-Type-Options") == "nosniff"
    assert r_login.headers.get("X-Frame-Options") == "DENY"
    assert r_login.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert r_login.headers.get("Cross-Origin-Opener-Policy") == "same-origin"
    assert "default-src 'self'" in r_login.headers.get("Content-Security-Policy", "")
    assert "no-store" in r_login.headers.get("Cache-Control", "")

    assert app_module.app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app_module.app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


def test_api_predict_max_text_length_and_rate_limit(client, monkeypatch, offline_fact_check):
    """API menolak teks terlalu panjang (> MAX_PREDICT_TEXT_LENGTH) dan menegakkan rate limit."""
    huge_text = "berita " * 9000  # > 50,000 chars
    r_huge = client.post(
        "/api/predict",
        data=json.dumps({"text": huge_text, "model": "bernoulli"}),
        content_type="application/json",
    )
    assert r_huge.status_code == 400
    assert r_huge.get_json()["status"] == "error"

    app_module.rate_limiter.reset()
    monkeypatch.setattr(app_module, "API_RATE_LIMIT_MAX", 3)
    for _ in range(3):
        r_ok = client.post(
            "/api/predict",
            data=json.dumps({"text": "Berita resmi pemerintah hari ini.", "model": "bernoulli"}),
            content_type="application/json",
        )
        assert r_ok.status_code == 200

    r_limited = client.post(
        "/api/predict",
        data=json.dumps({"text": "Berita resmi pemerintah hari ini.", "model": "bernoulli"}),
        content_type="application/json",
    )
    assert r_limited.status_code == 429
    assert int(r_limited.headers.get("Retry-After", "0")) > 0
