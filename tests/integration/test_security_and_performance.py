import concurrent.futures
import io
import json
import os
import statistics
import time
import pytest
import web.app as app_module

pytestmark = pytest.mark.integration

PROTECTED_GET_ROUTES = [
    "/dataset",
    "/scraper",
    "/train",
    "/preview/komdigi_hoaks.csv",
    "/download/komdigi_hoaks.csv",
    "/mobile-content",
]

PROTECTED_POST_ROUTES = [
    "/upload",
    "/scrape",
    "/predict",
    "/delete/komdigi_hoaks.csv",
    "/mobile-content/config/save",
    "/mobile-content/sync-now",
    "/mobile-content/tips/save",
    "/mobile-content/tips/delete/1",
    "/mobile-content/tips/toggle/1",
    "/mobile-content/guide/save-content",
    "/mobile-content/guide/save-principle",
    "/mobile-content/guide/delete-principle/1",
    "/mobile-content/about/save",
    "/mobile-content/notifications/save",
    "/mobile-content/notifications/delete/1",
    "/mobile-content/notifications/toggle/1",
]


def test_sec_protected_get_routes_redirect_to_login(client):
    """TC-INT-04: Semua 6 route GET admin wajib redirect ke /login saat belum login."""
    for route in PROTECTED_GET_ROUTES:
        resp = client.get(route, follow_redirects=False)
        assert resp.status_code == 302, f"Route {route} tidak redirect"
        assert "/login" in resp.headers["Location"]


def test_sec_protected_post_routes_redirect_to_login(client):
    """TC-INT-05: Semua 16 route POST admin wajib redirect ke /login saat belum login."""
    for route in PROTECTED_POST_ROUTES:
        resp = client.post(route, data={}, follow_redirects=False)
        assert resp.status_code == 302, f"Route {route} tidak redirect"
        assert "/login" in resp.headers["Location"]


def test_sec_path_traversal_blocked(logged_in_client, isolated_uploads):
    """TC-INT-10: Serangan path traversal pada preview, download, delete, dan upload ditolak/diisolasi."""
    for payload in ["../../app.py", "..\\..\\app.py", "../supabase_config.json"]:
        r_prev = logged_in_client.get(f"/preview/{payload}", follow_redirects=True)
        assert b"ADMIN_PASSWORD" not in r_prev.data
        assert b"hoaxcheck-secret-key" not in r_prev.data

        r_dl = logged_in_client.get(f"/download/{payload}", follow_redirects=False)
        assert r_dl.status_code in (404, 302)

        r_del = logged_in_client.post(f"/delete/{payload}", follow_redirects=True)
        assert b"berhasil dihapus" not in r_del.data

    data = {"file": (io.BytesIO(b"title,label\nuji,valid\n"), "../../evil_traversal.csv")}
    logged_in_client.post("/upload", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert os.path.exists(os.path.join(str(isolated_uploads), "evil_traversal.csv"))
    assert not os.path.exists(os.path.join(app_module.BASE_DIR, "evil_traversal.csv"))


def test_sec_server_side_xss_escaped_in_preview_and_cms(logged_in_client, isolated_uploads, isolated_cms):
    """TC-INT-11: Payload XSS yang dirender Jinja2 di /preview dan /mobile-content ter-escape."""
    xss_payload = "<script>alert('xss')</script>"
    (isolated_uploads / "xss_test.csv").write_text(f"title,label\n\"{xss_payload}\",valid\n", encoding="utf-8")

    resp_prev = logged_in_client.get("/preview/xss_test.csv")
    assert resp_prev.status_code == 200
    assert b"<script>alert('xss')</script>" not in resp_prev.data
    assert b"&lt;script&gt;" in resp_prev.data

    logged_in_client.post(
        "/mobile-content/tips/save",
        data={"title": xss_payload, "description": "Deskripsi uji", "is_active": "on"},
        follow_redirects=True,
    )
    resp_cms = logged_in_client.get("/mobile-content?tab=tips")
    assert resp_cms.status_code == 200
    assert b"<script>alert('xss')</script>" not in resp_cms.data


def test_sec_api_malformed_and_edge_inputs(client, offline_fact_check):
    """TC-INT-18: API menangani body JSON rusak, teks kosong, model unknown, dan non-string tanpa HTTP 500."""
    resp_bad = client.post("/api/predict", data="{invalid-json", content_type="application/json")
    assert resp_bad.status_code == 400

    resp_empty = client.post("/api/predict", data=json.dumps({"text": "", "model": "bernoulli"}), content_type="application/json")
    assert resp_empty.status_code == 400
    assert resp_empty.get_json()["status"] == "error"

    resp_unknown = client.post(
        "/api/predict",
        data=json.dumps({"text": "Kementerian Kesehatan merilis panduan resmi.", "model": "model_ngawur"}),
        content_type="application/json",
    )
    assert resp_unknown.status_code == 200
    assert resp_unknown.get_json()["status"] == "success"

    for endpoint in ["/api/predict", "/api/pipeline/simulate"]:
        for bad_text in [12345, ["a", "b"], {"nested": True}]:
            resp_non_str = client.post(
                endpoint,
                data=json.dumps({"text": bad_text, "model": "bernoulli"}),
                content_type="application/json",
            )
            assert resp_non_str.status_code == 400
            assert resp_non_str.get_json()["status"] == "error"


def test_sec_no_secret_exposure_in_public_endpoints(client, isolated_cms, offline_fact_check):
    """TC-INT-20: Endpoint publik tidak membocorkan secret key Flask atau key konfigurasi sensitif."""
    endpoints = [
        ("GET", "/login", None),
        ("GET", "/detector", None),
        ("GET", "/pipeline", None),
        ("GET", "/benchmark", None),
        ("GET", "/api/mobile/content", None),
        ("GET", "/api/pipeline/models", None),
        ("POST", "/api/predict", {"text": "Cek berita resmi hari ini", "model": "bernoulli"}),
    ]
    sensitive_markers = [
        b"hoaxcheck-secret-key-pbl5",
        b"supabase_service_role_key",
        b"GOOGLE_FACT_CHECK_API_KEY",
        b"AIza",
    ]
    for method, url, payload in endpoints:
        if method == "GET":
            resp = client.get(url)
        else:
            resp = client.post(url, data=json.dumps(payload), content_type="application/json")
        assert resp.status_code == 200
        for marker in sensitive_markers:
            assert marker not in resp.data, f"Kebocoran {marker} terdeteksi pada {url}"


def test_perf_single_request_latency_sla(client, isolated_cms, offline_fact_check):
    """TC-INT-22: Latensi tunggal endpoint publik & API harus di bawah batas SLA."""
    checks = [
        ("GET", "/detector", None, 1000.0),
        ("GET", "/pipeline", None, 1000.0),
        ("GET", "/benchmark", None, 1000.0),
        ("GET", "/api/mobile/content", None, 200.0),
        ("POST", "/api/predict", {"text": "Pemerintah umumkan jadwal pencairan gaji ke-13 ASN.", "model": "bernoulli"}, 200.0),
        ("POST", "/api/pipeline/simulate", {"text": "Sebarkan info palsu ini ke grup wa sekarang!", "model": "bernoulli"}, 200.0),
    ]
    print("\n[PERF Single Request Latency]")
    for method, url, payload, sla_ms in checks:
        t0 = time.perf_counter()
        if method == "GET":
            resp = client.get(url)
        else:
            resp = client.post(url, data=json.dumps(payload), content_type="application/json")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        print(f"  {method} {url}: {elapsed_ms:.2f} ms (SLA < {sla_ms:.0f} ms) -> HTTP {resp.status_code}")
        assert resp.status_code == 200
        assert elapsed_ms < sla_ms


def test_perf_long_article_payload(client, offline_fact_check):
    """TC-INT-23: Prediksi artikel panjang (>= 5.000 karakter) tetap cepat di bawah 500 ms."""
    long_text = ("Kementerian Keuangan melaporkan realisasi APBN berjalan sesuai target kuartal ini. " * 65).strip()
    assert len(long_text) >= 5000

    t0 = time.perf_counter()
    resp = client.post(
        "/api/predict",
        data=json.dumps({"text": long_text, "model": "bernoulli"}),
        content_type="application/json",
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print(f"\n[PERF Long Payload ({len(long_text)} chars)]: {elapsed_ms:.2f} ms")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "success"
    assert elapsed_ms < 500.0


def test_perf_burst_and_concurrent_load(app, client, offline_fact_check):
    """TC-INT-24: Uji beban sequential 50 request (p95 < 100 ms) & concurrent 20 request (p95 < 300 ms)."""
    # 1. Sequential 50
    latencies = []
    payload_seq = json.dumps({
        "text": "Sebarkan segera ke grup WA! Bansos cair hari ini melalui tautan bit.ly/cair-bansos",
        "model": "bernoulli",
    })
    t_total_start = time.perf_counter()
    for _ in range(50):
        t0 = time.perf_counter()
        resp = client.post("/api/predict", data=payload_seq, content_type="application/json")
        latencies.append((time.perf_counter() - t0) * 1000.0)
        assert resp.status_code == 200

    total_sec = time.perf_counter() - t_total_start
    p95_seq = sorted(latencies)[int(0.95 * len(latencies)) - 1]
    avg_seq = statistics.mean(latencies)
    throughput = 50.0 / total_sec
    print(
        f"\n[PERF Sequential 50 reqs]: avg={avg_seq:.2f} ms, p95={p95_seq:.2f} ms, "
        f"max={max(latencies):.2f} ms, throughput={throughput:.1f} req/s"
    )
    assert p95_seq < 100.0

    # 2. Concurrent 20 (10 workers)
    payload_conc = json.dumps({
        "text": "Bank Indonesia mempertahankan suku bunga acuan untuk menjaga stabilitas rupiah.",
        "model": "bernoulli",
    })

    def worker():
        c = app.test_client()
        t0 = time.perf_counter()
        resp = c.post("/api/predict", data=payload_conc, content_type="application/json")
        return resp.status_code, (time.perf_counter() - t0) * 1000.0

    t_wall_start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda _: worker(), range(20)))
    wall_sec = time.perf_counter() - t_wall_start

    statuses = [r[0] for r in results]
    lat_conc = [r[1] for r in results]
    p95_conc = sorted(lat_conc)[int(0.95 * len(lat_conc)) - 1]
    print(
        f"[PERF Concurrent 20 reqs / 10 workers]: ok={statuses.count(200)}/20, "
        f"avg={statistics.mean(lat_conc):.2f} ms, p95={p95_conc:.2f} ms, wall={wall_sec:.2f} s"
    )
    assert all(s == 200 for s in statuses)
    assert p95_conc < 300.0
