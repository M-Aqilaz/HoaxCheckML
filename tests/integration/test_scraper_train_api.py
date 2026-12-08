import json
import pytest
import web.app as app_module

pytestmark = pytest.mark.integration


def test_scrape_success_mocked(logged_in_client, isolated_uploads, monkeypatch):
    """TC-INT-12: Scraping RSS menyimpan CSV baru dan menggabungkan ke berita_valid_terbaru.csv."""
    mock_articles = [
        {
            "id": 1,
            "source": "Antara News",
            "title": "Pemerintah Luncurkan Program Beasiswa Riset Nasional",
            "excerpt": "Program beasiswa dibuka resmi.",
            "url": "https://www.antaranews.com/berita/1",
            "published_at": "Mon, 07 Dec 2026 08:00:00 +0700",
            "label": "valid",
        }
    ]
    monkeypatch.setattr(app_module, "scrape_valid_news", lambda source_choice="all", limit=200: mock_articles)
    resp = logged_in_client.post("/scrape", data={"source": "antara", "limit": "10"}, follow_redirects=True)
    assert resp.status_code == 200
    assert b"Berhasil men-scrape 1 berita" in resp.data
    assert (isolated_uploads / "berita_valid_terbaru.csv").exists()


def test_scrape_empty_result(logged_in_client, isolated_uploads, monkeypatch):
    """TC-INT-13: Scraping yang mengembalikan kosong menampilkan flash error."""
    monkeypatch.setattr(app_module, "scrape_valid_news", lambda source_choice="all", limit=200: [])
    resp = logged_in_client.post("/scrape", data={"source": "antara", "limit": "10"}, follow_redirects=True)
    assert resp.status_code == 200
    assert b"Gagal mengambil berita dari portal yang dipilih" in resp.data


def test_train_model_isolated(logged_in_client, isolated_uploads, isolated_models):
    """TC-INT-14: Training Bernoulli NB menghasilkan model .pkl dan model_metadata.json."""
    hoax_rows = ["title,label"] + [
        f"Sebarkan segera bansos palsu cair hari ini ke grup whatsapp nomor {i},hoax"
        for i in range(15)
    ]
    valid_rows = ["title,label"] + [
        f"Kementerian Keuangan merilis laporan realisasi anggaran resmi tahun ke {i},valid"
        for i in range(15)
    ]
    (isolated_uploads / "hoax_test.csv").write_text("\n".join(hoax_rows), encoding="utf-8")
    (isolated_uploads / "valid_test.csv").write_text("\n".join(valid_rows), encoding="utf-8")

    resp = logged_in_client.post(
        "/train",
        data={"hoax_file": "hoax_test.csv", "valid_file": "valid_test.csv"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert (isolated_models / "model_bernoulli.pkl").exists()
    assert (isolated_models / "tfidf_vectorizer.pkl").exists()
    assert (isolated_models / "model_metadata.json").exists()
    meta = json.loads((isolated_models / "model_metadata.json").read_text(encoding="utf-8"))
    assert meta["total_samples"] == 30


def test_train_validation_and_admin_predict(logged_in_client, isolated_uploads):
    """TC-INT-15: Validasi form training (file kosong/hilang) dan inferensi form admin /predict."""
    r_missing = logged_in_client.post("/train", data={"hoax_file": "", "valid_file": ""}, follow_redirects=True)
    assert r_missing.status_code == 200
    assert b"Silakan pilih file Hoaks dan file Valid terlebih dahulu" in r_missing.data

    r_notfound = logged_in_client.post(
        "/train",
        data={"hoax_file": "tidak_ada.csv", "valid_file": "juga_tidak_ada.csv"},
        follow_redirects=True,
    )
    assert r_notfound.status_code == 200
    assert b"Salah satu file dataset tidak ditemukan" in r_notfound.data

    r_empty_pred = logged_in_client.post("/predict", data={"text": ""}, follow_redirects=True)
    assert r_empty_pred.status_code == 200
    assert b"Teks berita tidak boleh kosong" in r_empty_pred.data

    r_valid_pred = logged_in_client.post(
        "/predict",
        data={"text": "Sebarkan segera ke grup WA bansos palsu via bit.ly/cair"},
        follow_redirects=True,
    )
    assert r_valid_pred.status_code == 200
    assert b"Hasil Deteksi:" in r_valid_pred.data


def test_public_pages_and_root_redirects(client):
    """TC-INT-16: Halaman publik dapat diakses HTTP 200 dan root '/' mengarahkan sesuai query tab."""
    for route in ["/login", "/detector", "/pipeline", "/benchmark"]:
        resp = client.get(route)
        assert resp.status_code == 200

    assert "/dataset" in client.get("/", follow_redirects=False).headers["Location"]
    assert "/scraper" in client.get("/?tab=scraper", follow_redirects=False).headers["Location"]
    assert "/train" in client.get("/?tab=train", follow_redirects=False).headers["Location"]


def test_api_predict_valid_and_cors(client, offline_fact_check):
    """TC-INT-17: Endpoint POST /api/predict dan preflight OPTIONS mengembalikan prediksi & header CORS."""
    opt = client.options("/api/predict")
    assert opt.status_code == 200
    assert opt.headers.get("Access-Control-Allow-Origin") == "*"

    payload = {
        "text": "Pemerintah umumkan program subsidi pupuk bagi petani di Jawa Timur.",
        "model": "bernoulli",
    }
    resp = client.post("/api/predict", data=json.dumps(payload), content_type="application/json")
    assert resp.status_code == 200
    assert resp.headers.get("Access-Control-Allow-Origin") == "*"
    data = resp.get_json()
    assert data["status"] == "success"
    assert data["label"] in ["HOAKS", "VALID"]
    assert "confidence" in data


def test_api_pipeline_endpoints_and_dom_xss_guard(client):
    """TC-INT-19: Integrasi /api/pipeline/models, /api/pipeline/simulate & verifikasi escapeHtml di /pipeline."""
    r_models = client.get("/api/pipeline/models")
    assert r_models.status_code == 200
    models = r_models.get_json()
    assert len(models) == 9
    assert "NB_Bernoulli" in models

    r_opt = client.options("/api/pipeline/simulate")
    assert r_opt.status_code == 200
    assert r_opt.headers.get("Access-Control-Allow-Origin") == "*"

    payload = {"text": "Berita uji coba simulasi pipeline.", "model": "bernoulli"}
    r_sim = client.post("/api/pipeline/simulate", data=json.dumps(payload), content_type="application/json")
    assert r_sim.status_code == 200
    assert r_sim.get_json()["status"] == "success"
    assert "tokens" in r_sim.get_json()

    r_page = client.get("/pipeline")
    assert r_page.status_code == 200
    assert b"function escapeHtml" in r_page.data
    assert b"detected_urls.map(escapeHtml)" in r_page.data
