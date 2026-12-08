import os
import sys
import json
import shutil
import threading
import pytest
from werkzeug.serving import make_server

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(PROJECT_ROOT, "web")

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
if WEB_DIR not in sys.path:
    sys.path.insert(0, WEB_DIR)

import web.app as app_module
import web.cms_service as cms_service
import web.ml_detector as ml_detector_module
from web.ml_detector import detector_engine


@pytest.fixture
def app():
    app_module.app.config.update({
        "TESTING": True,
        "SECRET_KEY": "test-secret-key",
    })
    yield app_module.app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def logged_in_client(client):
    with client.session_transaction() as sess:
        sess["logged_in"] = True
        sess["username"] = app_module.ADMIN_USERNAME
    return client


@pytest.fixture
def isolated_uploads(tmp_path, monkeypatch):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(app_module.app.config, "UPLOAD_FOLDER", str(upload_dir))
    return upload_dir


@pytest.fixture
def isolated_models(tmp_path, monkeypatch):
    model_dir = tmp_path / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(app_module.app.config, "MODEL_DIR", str(model_dir))
    monkeypatch.setattr(detector_engine, "reload_model", lambda: None)
    return model_dir


@pytest.fixture
def isolated_cms(tmp_path, monkeypatch):
    data_file = tmp_path / "cms_data.json"
    config_file = tmp_path / "supabase_config.json"
    initial_data = {
        "literacy_tips": [],
        "guide_principles": [],
        "guide_contents": [
            {
                "id": "guide-1",
                "quote_text": "Saring sebelum sharing.",
                "checklist_title": "Checklist Verifikasi",
                "checklist_subtitle": "5 Langkah Cepat",
                "checklist_items": ["Cek sumber", "Cek tanggal"],
            }
        ],
        "app_info": [
            {
                "id": "app-1",
                "app_name": "HoaxCheck",
                "version": "1.0.0",
                "description": "Aplikasi cek hoaks.",
            }
        ],
        "notifications": [],
    }
    data_file.write_text(json.dumps(initial_data), encoding="utf-8")
    config_file.write_text(json.dumps({
        "supabase_url": "https://example.supabase.co",
        "supabase_anon_key": "anon-test-key",
        "supabase_service_role_key": "",
    }), encoding="utf-8")

    monkeypatch.setattr(cms_service, "DATA_FILE", str(data_file))
    monkeypatch.setattr(cms_service, "CONFIG_FILE", str(config_file))
    monkeypatch.setattr(cms_service, "_call_supabase", lambda *args, **kwargs: (None, "mocked-offline"))
    return data_file


@pytest.fixture
def offline_fact_check(monkeypatch):
    monkeypatch.setattr(
        detector_engine,
        "check_google_fact_check",
        lambda text: {"status": "disabled", "claims": []},
    )


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """Live isolated Flask server on localhost for E2E browser tests without mutating production data."""
    mp = pytest.MonkeyPatch()
    base_tmp = tmp_path_factory.mktemp("e2e_env")

    upload_dir = base_tmp / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    # Seed minimal balanced datasets for UI /dataset & /train E2E
    hoax_rows = ["title,label"] + [
        f"Sebarkan segera bansos palsu cair hari ini ke grup whatsapp nomor {i},hoax"
        for i in range(12)
    ]
    valid_rows = ["title,label"] + [
        f"Kementerian Keuangan merilis laporan realisasi anggaran resmi tahun ke {i},valid"
        for i in range(12)
    ]
    (upload_dir / "e2e_hoax.csv").write_text("\n".join(hoax_rows), encoding="utf-8")
    (upload_dir / "e2e_valid.csv").write_text("\n".join(valid_rows), encoding="utf-8")

    model_dir = base_tmp / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    prod_model_dir = os.path.join(WEB_DIR, "models")
    if os.path.exists(prod_model_dir):
        for fname in os.listdir(prod_model_dir):
            src = os.path.join(prod_model_dir, fname)
            if os.path.isfile(src):
                shutil.copy2(src, model_dir / fname)

    cms_file = base_tmp / "cms_data.json"
    prod_cms = os.path.join(WEB_DIR, "cms_data.json")
    if os.path.exists(prod_cms):
        shutil.copy2(prod_cms, cms_file)
    else:
        cms_file.write_text(json.dumps({
            "literacy_tips": [],
            "guide_principles": [],
            "guide_contents": [],
            "app_info": [],
            "notifications": [],
        }), encoding="utf-8")

    supa_cfg = base_tmp / "supabase_config.json"
    supa_cfg.write_text(json.dumps({
        "supabase_url": "https://example.supabase.co",
        "supabase_anon_key": "anon-test-key",
        "supabase_service_role_key": "",
    }), encoding="utf-8")

    mp.setitem(app_module.app.config, "TESTING", False)
    mp.setitem(app_module.app.config, "UPLOAD_FOLDER", str(upload_dir))
    mp.setitem(app_module.app.config, "MODEL_DIR", str(model_dir))
    mp.setattr(ml_detector_module, "MODEL_DIR", str(model_dir))
    mp.setattr(cms_service, "DATA_FILE", str(cms_file))
    mp.setattr(cms_service, "CONFIG_FILE", str(supa_cfg))
    mp.setattr(cms_service, "_call_supabase", lambda *args, **kwargs: (None, "mocked-offline"))
    mp.setattr(detector_engine, "check_google_fact_check", lambda text: {"status": "disabled", "claims": []})

    server = make_server("127.0.0.1", 0, app_module.app, threaded=True)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        mp.undo()
        detector_engine.reload_model()


def _find_chromium_executable():
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.path.join(local_app, "ms-playwright", "chromium-1254", "chrome-win64", "chrome.exe"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


@pytest.fixture(scope="module")
def browser_context():
    from playwright.sync_api import sync_playwright

    exe = _find_chromium_executable()
    pw = sync_playwright().start()
    launch_kwargs = {"headless": True}
    if exe:
        launch_kwargs["executable_path"] = exe
    browser = pw.chromium.launch(**launch_kwargs)
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    try:
        yield context
    finally:
        context.close()
        browser.close()
        pw.stop()
