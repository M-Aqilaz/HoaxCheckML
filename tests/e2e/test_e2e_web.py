import pytest

pytestmark = pytest.mark.e2e


def _login_admin(page, base_url):
    page.goto(f"{base_url}/login", wait_until="domcontentloaded")
    page.fill('input[name="username"]', "admin")
    page.fill('input[name="password"]', "admin")
    page.click('button[type="submit"]')
    page.wait_for_url("**/dataset")


def test_e2e_detector_render_and_empty_validation(live_server, browser_context):
    """TC-E2E-01: Render halaman Detektor Hoaks di Chromium & validasi dialog input kosong."""
    browser_context.clear_cookies()
    page = browser_context.new_page()
    js_errors = []
    page.on("pageerror", lambda err: js_errors.append(str(err)))
    page.on(
        "console",
        lambda msg: js_errors.append(msg.text)
        if msg.type == "error" and not msg.location.get("url", "").endswith("/favicon.ico")
        else None,
    )

    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))

    try:
        resp = page.goto(f"{live_server}/detector", wait_until="domcontentloaded")
        assert resp.status == 200
        assert "HoaxCheck" in page.title()
        assert page.locator("#emptyResultBox").is_visible()

        page.click("#btnSubmit")
        page.wait_for_timeout(300)
        assert any("Silakan masukkan teks berita" in msg for msg in dialogs)
        assert js_errors == [], f"JS errors found: {js_errors}"
    finally:
        page.close()


def test_e2e_detector_samples_and_reset(live_server, browser_context):
    """TC-E2E-02: Alur uji Quick Sample Hoaks, Quick Sample Valid, dan tombol Reset di browser."""
    page = browser_context.new_page()
    js_errors = []
    page.on("pageerror", lambda err: js_errors.append(str(err)))

    try:
        page.goto(f"{live_server}/detector", wait_until="domcontentloaded")

        # 1. Klik sample hoaks
        page.click('button:has-text("Contoh Hoaks WhatsApp")')
        page.wait_for_selector("#activeResultBox", state="visible", timeout=10000)
        assert "TERINDIKASI HOAKS" in page.inner_text("#statusTitle")
        assert "%" in page.inner_text("#confidenceValue")
        assert page.locator("#tagContainer .linguistic-tag").count() > 0

        # 2. Klik sample valid
        page.click('button:has-text("Contoh Berita Valid Antara")')
        page.wait_for_timeout(500)
        assert page.locator("#activeResultBox").is_visible()
        assert "%" in page.inner_text("#confidenceValue")

        # 3. Reset
        page.click('button:has-text("Reset")')
        assert page.locator("#emptyResultBox").is_visible()
        assert not page.locator("#activeResultBox").is_visible()
        assert page.input_value("#newsTextInput") == ""
        assert js_errors == []
    finally:
        page.close()


def test_e2e_pipeline_simulator_and_confusion_matrix(live_server, browser_context):
    """TC-E2E-03: Render grafik /pipeline, simulasi 6 tahap NLP & ganti Confusion Matrix model."""
    page = browser_context.new_page()
    js_errors = []
    page.on("pageerror", lambda err: js_errors.append(str(err)))
    page.on(
        "console",
        lambda msg: js_errors.append(msg.text)
        if msg.type == "error" and not msg.location.get("url", "").endswith("/favicon.ico")
        else None,
    )

    try:
        resp = page.goto(f"{live_server}/pipeline", wait_until="domcontentloaded")
        assert resp.status == 200
        page.wait_for_timeout(400)

        assert page.locator("#allModelsComparisonChart").is_visible()
        box = page.locator("#allModelsComparisonChart").bounding_box()
        assert box is not None and box["width"] > 100 and box["height"] > 50

        # Jalankan simulasi pipeline
        page.click("#btnRunPipeline")
        page.wait_for_selector("#pipelineOutputContainer", state="visible", timeout=10000)
        decision = page.inner_text("#decisionLabel").strip()
        assert decision in ("HOAKS", "VALID")

        # Ganti model Confusion Matrix
        page.click('#modelSelectPills button[onclick*="SVM_Cosine"]')
        assert "SVM Kernel Linear" in page.inner_text("#activeModelTitle")
        assert "89.00%" in page.inner_text("#metricAcc")
        assert js_errors == [], f"JS errors on /pipeline: {js_errors}"
    finally:
        page.close()


def test_e2e_benchmark_charts_and_no_overflow(live_server, browser_context):
    """TC-E2E-04: Render grafik Benchmark, tabel 9 model & verifikasi bebas horizontal overflow."""
    page = browser_context.new_page()
    js_errors = []
    page.on("pageerror", lambda err: js_errors.append(str(err)))
    page.on(
        "console",
        lambda msg: js_errors.append(msg.text)
        if msg.type == "error" and not msg.location.get("url", "").endswith("/favicon.ico")
        else None,
    )

    try:
        resp = page.goto(f"{live_server}/benchmark", wait_until="domcontentloaded")
        assert resp.status == 200
        page.wait_for_timeout(400)

        assert page.locator("#accuracyChart").is_visible()
        assert page.locator("#memoryChart").is_visible()
        assert page.locator("table tbody tr").count() == 9

        overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        assert overflow is False, "Horizontal overflow detected on /benchmark at 1280x800"
        assert js_errors == [], f"JS errors on /benchmark: {js_errors}"
    finally:
        page.close()


def test_e2e_auth_redirect_login_and_logout(live_server, browser_context):
    """TC-E2E-05: Alur proteksi redirect, login gagal, login sukses & logout di browser."""
    browser_context.clear_cookies()
    page = browser_context.new_page()
    try:
        # 1. Proteksi redirect
        page.goto(f"{live_server}/dataset", wait_until="domcontentloaded")
        assert "/login" in page.url

        # 2. Password salah
        page.fill('input[name="username"]', "admin")
        page.fill('input[name="password"]', "salah")
        page.click('button[type="submit"]')
        page.wait_for_load_state("domcontentloaded")
        assert "Username atau password salah" in page.content()

        # 3. Login valid
        _login_admin(page, live_server)
        assert "/dataset" in page.url
        assert "Kelola Dataset" in page.content()

        # 4. Logout
        page.click('a[href="/logout"]')
        page.wait_for_url("**/login")
        assert "berhasil keluar" in page.content()
    finally:
        page.close()


def test_e2e_dataset_upload_filter_preview_delete(live_server, browser_context, tmp_path):
    """TC-E2E-06: Alur upload CSV, pencarian/filter, preview tabel & hapus file di /dataset."""
    browser_context.clear_cookies()
    page = browser_context.new_page()
    page.on("dialog", lambda d: d.accept())

    csv_file = tmp_path / "e2e_berita_valid.csv"
    csv_file.write_text("title,label\nBerita Uji E2E Pertama,valid\nBerita Uji E2E Kedua,valid\n", encoding="utf-8")

    try:
        _login_admin(page, live_server)

        # 1. Upload
        page.set_input_files('input[type="file"][name="file"]', str(csv_file))
        page.click('button:has-text("Unggah")')
        page.wait_for_load_state("domcontentloaded")
        assert "e2e_berita_valid.csv" in page.content()

        # 2. Search & filter pill
        page.fill("#searchInput", "e2e_berita_valid")
        page.click('.filter-pill[data-filter="valid"]')
        visible_row = page.locator('tr.dataset-row[data-name="e2e_berita_valid.csv"]')
        assert visible_row.is_visible()

        # 3. Preview
        page.click('a[href="/preview/e2e_berita_valid.csv"]')
        page.wait_for_url("**/preview/e2e_berita_valid.csv")
        assert "Berita Uji E2E Pertama" in page.content()

        # 4. Kembali & Delete
        page.click('a[href="/dataset"]')
        page.wait_for_url("**/dataset")
        page.click('form[action="/delete/e2e_berita_valid.csv"] button[type="submit"]')
        page.wait_for_load_state("domcontentloaded")
        assert "berhasil dihapus" in page.content()
    finally:
        page.close()


def test_e2e_scraper_view_and_train_sandbox(live_server, browser_context):
    """TC-E2E-07: Navigasi /scraper (5 kanal RSS) dan uji deteksi cepat Sandbox di /train."""
    browser_context.clear_cookies()
    page = browser_context.new_page()
    try:
        _login_admin(page, live_server)

        # 1. Scraper
        page.goto(f"{live_server}/scraper", wait_until="domcontentloaded")
        content_scraper = page.content()
        for portal in ["Antara News", "CNN Indonesia", "CNBC Indonesia", "Republika Online", "Tempo.co"]:
            assert portal in content_scraper

        # 2. Train Sandbox
        page.goto(f"{live_server}/train", wait_until="domcontentloaded")
        page.click('button:has-text("+ Contoh Hoaks")')
        assert len(page.input_value("#sample-text")) > 10
        page.click('button:has-text("Uji Deteksi")')
        page.wait_for_load_state("domcontentloaded")
        assert "Hasil Deteksi:" in page.content()
    finally:
        page.close()


def test_e2e_train_model_via_ui(live_server, browser_context):
    """TC-E2E-08: Eksekusi training model dari UI /train pada workspace terisolasi."""
    browser_context.clear_cookies()
    page = browser_context.new_page()
    try:
        _login_admin(page, live_server)
        page.goto(f"{live_server}/train", wait_until="domcontentloaded")

        page.select_option('select[name="hoax_file"]', "e2e_hoax.csv")
        page.select_option('select[name="valid_file"]', "e2e_valid.csv")
        page.click('button:has-text("Mulai Training Model Sekarang")')
        page.wait_for_load_state("domcontentloaded")

        html = page.content()
        assert "berhasil dilatih" in html
        assert "24 baris" in html
    finally:
        page.close()


def test_e2e_cms_tabs_modal_api_and_delete(live_server, browser_context):
    """TC-E2E-09: Navigasi 4 tab CMS, tambah tip via Modal (Live Preview), verifikasi /api/mobile/content & hapus."""
    browser_context.clear_cookies()
    page = browser_context.new_page()
    page.on("dialog", lambda d: d.accept())
    js_errors = []
    page.on("pageerror", lambda err: js_errors.append(str(err)))

    try:
        _login_admin(page, live_server)
        page.goto(f"{live_server}/mobile-content", wait_until="domcontentloaded")

        # 1. Cek semua 4 tab
        for tab_sel, pane_sel in [
            ("#guide-tab", "#tab-guide"),
            ("#about-tab", "#tab-about"),
            ("#notifications-tab", "#tab-notifications"),
            ("#tips-tab", "#tab-tips"),
        ]:
            page.click(tab_sel)
            page.wait_for_selector(pane_sel, state="visible")

        # 2. Tambah tip lewat modal & verifikasi live preview
        page.click('button:has-text("Tambah Tips Baru")')
        page.wait_for_selector("#modalAddTip", state="visible")
        page.fill("#tipInputTitle", "Tip E2E Verifikasi")
        page.fill("#tipInputDesc", "Selalu cek sumber resmi.")
        assert page.inner_text("#previewTipTitle") == "Tip E2E Verifikasi"

        page.click('#modalAddTip button[type="submit"]')
        page.wait_for_load_state("domcontentloaded")
        assert "Tip E2E Verifikasi" in page.content()

        # 3. Verifikasi muncul di public API /api/mobile/content
        api_resp = page.request.get(f"{live_server}/api/mobile/content")
        assert api_resp.status == 200
        api_json = api_resp.json()
        assert any(t.get("title") == "Tip E2E Verifikasi" for t in api_json["literacy_tips"])

        # 4. Hapus tip uji dari kartu
        tip_card = page.locator(".card-modern", has_text="Tip E2E Verifikasi").first
        tip_card.locator('form[action^="/mobile-content/tips/delete/"] button[type="submit"]').click()
        page.wait_for_load_state("domcontentloaded")
        assert "Tips dihapus" in page.content()
        assert page.locator(".card-modern", has_text="Tip E2E Verifikasi").count() == 0
        assert js_errors == []
    finally:
        page.close()
