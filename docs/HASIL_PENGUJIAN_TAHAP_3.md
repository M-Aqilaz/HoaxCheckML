# Dokumentasi Hasil Pengujian Tahap 3 — HoaxCheckML

**Jenis Pengujian:** Security Testing & Performance / Load Testing (`pytest`)  
**Tanggal Eksekusi:** 7 Desember 2026  
**Target Aplikasi:** `web/app.py`, `web/ml_detector.py`, `web/templates/*.html`  
**Perintah Eksekusi:** `.\web\.venv\Scripts\python.exe -m pytest tests/test_security_and_performance.py -v -s`  
**Status Keseluruhan:** **`29 passed, 1 failed` (`4 warnings` dalam 0.86 detik)** — Performa **LULUS** di bawah SLA, sedangkan dari sisi Keamanan/Validasi Input ditemukan **1 kegagalan test (`TC-SEC-05`)** dan beberapa temuan audit konfigurasi/DOM.

---

## 1. Tujuan & Ruang Lingkup

Pengujian Tahap 3 berfokus pada aspek non-fungsional:
1. **Keamanan (Security):** proteksi seluruh endpoint admin (`GET` dan `POST`), ketahanan terhadap *Path Traversal*, kebocoran *secret key*/API key di endpoint publik, *Server-Side XSS escaping* pada Jinja2, ketahanan API terhadap input tidak valid (*malformed/non-string*), serta audit *DOM-XSS* dan konfigurasi.
2. **Performa & Beban (Performance / Load):** latensi endpoint tunggal (*SLA*), pemrosesan artikel panjang (`> 5.000` karakter), uji beban berurutan (*sequential burst 50 requests*), dan uji beban konkuren (*20 parallel requests / 10 workers*).

---

## 2. Hasil Pengujian Keamanan (*Security Testing*)

| ID Kasus | Fungsi Test | Skenario Uji | Hasil |
| :--- | :--- | :--- | :---: |
| TC-SEC-01a | `test_sec_protected_get_routes_redirect_to_login` | 6 route GET admin (`/dataset`, `/scraper`, `/train`, `/preview/...`, `/download/...`, `/mobile-content`) diakses tanpa login | **PASSED** (6/6 redirect ke `/login`) |
| TC-SEC-01b | `test_sec_protected_post_routes_redirect_to_login` | 16 route POST admin (`/upload`, `/scrape`, `/predict`, `/delete/...`, seluruh endpoint mutasi `/mobile-content/*`) diakses tanpa login | **PASSED** (16/16 redirect ke `/login`) |
| TC-SEC-02 | `test_sec_path_traversal_blocked` | Payload `../../app.py`, `..\..\app.py`, `../supabase_config.json` pada `/preview`, `/download`, `/delete`, dan `/upload` | **PASSED** (disanitasi `secure_filename`) |
| TC-SEC-03 | `test_sec_no_secret_exposure_in_public_endpoints` | Pemeriksaan 7 endpoint publik (`/login`, `/detector`, `/pipeline`, `/benchmark`, `/api/mobile/content`, `/api/pipeline/models`, `/api/predict`) terhadap kebocoran secret key / API key | **PASSED** |
| TC-SEC-04 | `test_sec_server_side_xss_escaped_in_preview_and_cms` | Payload `<script>alert('xss')</script>` pada `/preview` CSV dan tip CMS `/mobile-content` ter-escape oleh Jinja2 | **PASSED** |
| TC-SEC-05 | `test_sec_api_malformed_and_edge_inputs` | JSON rusak (`{invalid-json`), model tidak dikenal, dan input non-string (`{"text": 12345}`) pada `POST /api/predict` | **FAILED** *(lihat Temuan #1)* |

---

## 3. Hasil Pengujian Performa & Beban (*Performance / Load Testing*)

*(Catatan: Pengujian API dilakukan pada Flask `test_client` in-process dengan Google Fact Check API di-mock offline agar mengukur performa engine aplikasi secara deterministik.)*

| ID Kasus | Fungsi Test | Skenario & Beban | Metrik Terukur | Batas SLA | Hasil |
| :--- | :--- | :--- | :--- | :---: | :---: |
| TC-PERF-01 | `test_perf_single_request_latency_sla` | Latensi tunggal `GET /detector` | `0.58 ms` | `< 1000 ms` | **PASSED** |
| TC-PERF-01 | `test_perf_single_request_latency_sla` | Latensi tunggal `GET /pipeline` | `1.57 ms` | `< 1000 ms` | **PASSED** |
| TC-PERF-01 | `test_perf_single_request_latency_sla` | Latensi tunggal `GET /benchmark` | `0.33 ms` | `< 1000 ms` | **PASSED** |
| TC-PERF-01 | `test_perf_single_request_latency_sla` | Latensi tunggal `GET /api/mobile/content` | `4.45 ms` | `< 200 ms` | **PASSED** |
| TC-PERF-01 | `test_perf_single_request_latency_sla` | Latensi tunggal `POST /api/predict` | `2.25 ms` | `< 200 ms` | **PASSED** |
| TC-PERF-01 | `test_perf_single_request_latency_sla` | Latensi tunggal `POST /api/pipeline/simulate` | `1.30 ms` | `< 200 ms` | **PASSED** |
| TC-PERF-02 | `test_perf_long_article_payload` | Prediksi artikel panjang (`5.394` karakter) | `2.70 ms` | `< 500 ms` | **PASSED** |
| TC-PERF-03 | `test_perf_sequential_burst_50_requests` | 50 request berurutan ke `POST /api/predict` | `avg=2.03 ms`, `min=1.41 ms`, `p95=2.95 ms`, `max=3.49 ms`, **`493.4 req/s`**, `0%` error | `p95 < 100 ms` | **PASSED** |
| TC-PERF-04 | `test_perf_concurrent_20_requests` | 20 request paralel (`10` worker threads) ke `POST /api/predict` | `20/20` HTTP `200` (`0%` error), `avg=10.54 ms`, `p95=20.57 ms`, wall time `0.06 s` | `p95 < 300 ms` | **PASSED** |

---

## 4. Daftar Temuan Keamanan & Audit

1. **[FAILED / BUG — Medium] Validasi Tipe Input pada `POST /api/predict` (`TC-SEC-05`):**  
   Pada [app.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/app.py#L700), baris `text = (data.get("text") or "").strip()` tidak memeriksa apakah `text` bertipe `str`. Ketika payload JSON mengirim tipe non-string seperti `{"text": 12345}`, server mengalami crash `AttributeError: 'int' object has no attribute 'strip'` (HTTP `500`), bukan `400 Bad Request`.
2. **[Audit DOM-XSS — Medium] Refleksi URL Tanpa Escaping pada `innerHTML`:**  
   Pada [pipeline.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/pipeline.html#L1101-L1107), `d.step_urls.detected_urls` (diambil langsung dari teks input pengguna) dirender menggunakan `alertBox.innerHTML += ...` tanpa fungsi HTML escaping. Input URL yang memuat karakter HTML (misal `https://example.com/<img/src=x/onerror=...>`) berisiko memicu *DOM-based XSS*.
3. **[Audit Konfigurasi — Low/Info] Hardcoded Secret/Credential & Debug Mode:**  
   Pada [app.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/app.py#L33-L37) dan [app.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/app.py#L1156), `app.secret_key`, `ADMIN_USERNAME`/`ADMIN_PASSWORD` (`"admin"`/`"admin"`) masih tertanam langsung di kode dan `debug=True` aktif di blok `__main__`. Untuk deployment produksi, nilai ini sebaiknya dipindahkan ke `.env` dan `debug` dimatikan.
4. **[Audit Header/Form — Low/Info] CSRF Protection & CORS:**  
   Form admin belum menggunakan CSRF token eksplisit dan endpoint API (`/api/predict`, `/api/pipeline/simulate`, `/api/mobile/content`) memakai `Access-Control-Allow-Origin: *` (perlu dibatasi ke domain resmi bila hanya dipakai frontend tertentu).

---

## 5. Kesimpulan Tahap 3

- **Performa:** Sangat baik — latensi inferensi `POST /api/predict` berada di kisaran `~2 ms` (sequential) dan `p95 = 20.57 ms` pada 20 request paralel tanpa error.
- **Keamanan:** Kontrol akses `@login_required`, proteksi *path traversal*, pencegahan kebocoran key, dan *server-side escaping* Jinja2 berjalan baik; namun **perlu perbaikan segera** pada validasi tipe input `POST /api/predict` (`TC-SEC-05`) dan escaping `innerHTML` pada [pipeline.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/pipeline.html#L1101-L1107).

---

## 6. Tindak Lanjut & Verifikasi Perbaikan Tahap 3

**Tanggal Verifikasi Ulang:** 7 Desember 2026  
**Status:** **TEMUAN KEAMANAN TAHAP 3 SUDAH DIPERBAIKI & TERVERIFIKASI (`68 passed, 0 failed`)**

*(Catatan: Hasil gagal awal `TC-SEC-05` dan daftar temuan pada Bagian 4 tetap dipertahankan sebagai riwayat pengujian.)*

### Perbaikan yang Diterapkan
1. **Validasi Tipe Input API pada [app.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/app.py) & [ml_detector.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/ml_detector.py) (Selesai):**
   - Menambahkan helper `_parse_text_and_model_payload()` pada `web/app.py` untuk `/api/predict` dan `/api/pipeline/simulate` yang memvalidasi bahwa `text` bertipe `str` non-kosong dan `model` bertipe `str` (fallback `"bernoulli"`). Input non-string (`int`, `list`, `dict`) kini mengembalikan **HTTP `400`** dengan JSON `{"status": "error", ...}`, bukan `500 AttributeError`.
   - Menambahkan penjagaan `isinstance(text, str)` pada `HoaxMLDetector.predict()` dan `HoaxMLDetector.simulate_pipeline()`.
2. **Pencegahan DOM-XSS pada [pipeline.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/pipeline.html) (Selesai):**
   - Menambahkan fungsi `escapeHtml()` dan menerapkannya pada `d.step_leakage.detected`, `d.step_urls.detected_urls`, `item.word`, `p.name`, dan `p.desc` sebelum dirender ke `innerHTML`.
3. **Konfigurasi Environment Aman pada [app.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/app.py) (Selesai):**
   - `app.secret_key`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, dan mode `FLASK_DEBUG` (default `"false"`) kini dapat dikonfigurasi melalui *environment variable*.

### Hasil Verifikasi Ulang (`.\web\.venv\Scripts\python.exe -m pytest -v -s`)
- **Total Seluruh Test Suite (Tahap 1 + Tahap 3 + Regression):** **`68 passed, 0 failed`** (`7 warnings` dalam **1.59 detik**).
- `TC-SEC-05` (`/api/predict` & `/api/pipeline/simulate` dengan payload `int`, `list`, `dict`) dan `TC-SEC-06` (`escapeHtml` pada `/pipeline`) seluruhnya **PASSED**.
- **Metrik Performa Terbaru:**
  - Single request API: `/api/predict` `3.99 ms`, `/api/pipeline/simulate` `2.06 ms`, `/api/mobile/content` `3.45 ms`.
  - Long payload (`5.394` chars): `4.73 ms`.
  - Sequential `50` requests: `avg=2.72 ms`, `p95=3.47 ms`, `367.1 req/s`.
  - Concurrent `20` requests (`10` workers): `20/20` HTTP `200`, `avg=12.23 ms`, `p95=17.10 ms`, wall time `0.07 s`.

