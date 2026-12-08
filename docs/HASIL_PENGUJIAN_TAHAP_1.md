# Dokumentasi Hasil Pengujian Tahap 1 — HoaxCheckML

**Jenis Pengujian:** Unit Testing & Integration / Route API Testing (`pytest`)  
**Tanggal Eksekusi:** 7 Desember 2026  
**Branch / Commit Acuan:** `main` (`23a00b9`)  
**Status Keseluruhan:** **LULUS (`37 passed, 0 failed` dalam 1.59 detik)**

---

## 1. Tujuan & Ruang Lingkup Pengujian

Pengujian Tahap 1 memverifikasi fungsi inti Python (*unit testing*), alur autentikasi, manajemen dataset, training model terisolasi, layanan API publik, serta manajemen konten CMS & notifikasi pada aplikasi **HoaxCheckML** tanpa mengubah data produksi (`web/uploads/`, `web/models/`, `web/cms_data.json`, maupun layanan eksternal).

### Batasan & Isolasi (*Mocking / Fixture*)
- **Upload & Model:** Pengujian upload, hapus, scraping, dan training menggunakan direktori sementara (`tmp_path`) sehingga file dataset dan model produksi tetap aman.
- **Layanan Eksternal:** Panggilan ke **Supabase**, **Google Fact Check API**, dan **RSS Portal** dimock agar pengujian bersifat deterministik, cepat, dan tidak bergantung pada koneksi internet.

---

## 2. Lingkungan Pengujian

| Komponen | Nilai |
| :--- | :--- |
| **OS** | Windows (`win32`) |
| **Python** | `3.10.6` |
| **Framework Uji** | `pytest 9.2.0` (`anyio-4.16.0`) |
| **Perintah Eksekusi** | `python -m pytest -v` |
| **Direktori Test** | `tests/` (`conftest.py`, `test_ml_detector.py`, `test_auth_and_dataset.py`, `test_scraper_train_api.py`, `test_cms.py`) |

---

## 3. Ringkasan Hasil Eksekusi per Modul

| File Test | Modul yang Diuji | Jumlah Kasus | Lulus | Gagal |
| :--- | :--- | :---: | :---: | :---: |
| `tests/test_ml_detector.py` | Preprocessing, ML Detector, Artefak Model | 6 | 6 | 0 |
| `tests/test_auth_and_dataset.py` | Autentikasi Admin & Manajemen Dataset | 13 | 13 | 0 |
| `tests/test_scraper_train_api.py` | RSS Scraper, Training, Halaman Publik & API | 13 | 13 | 0 |
| `tests/test_cms.py` | CMS Tips, Notifikasi & Mobile Content API | 5 | 5 | 0 |
| **Total** | | **37** | **37** | **0** |

---

## 4. Rincian Hasil Uji (*Test Case Matrix*)

### A. Preprocessing & ML Engine (`tests/test_ml_detector.py`)

| ID Kasus | Nama Fungsi Test | Skenario Uji | Hasil |
| :--- | :--- | :--- | :---: |
| TC-ML-01 | `test_clean_text_basic_and_slang` | Hapus tag `[HOAKS]`, URL, tanda baca, dan normalisasi slang (`wa` → `whatsapp`, `bansos` → `bantuan sosial`) | **PASSED** |
| TC-ML-02 | `test_clean_text_empty_and_none` | Input kosong `""` dan `None` mengembalikan `""` tanpa error | **PASSED** |
| TC-ML-03 | `test_detector_predict_hoax_patterns` | Prediksi teks indikasi hoaks mengembalikan `status="success"`, `label`, `confidence`, dan `patterns` | **PASSED** |
| TC-ML-04 | `test_detector_predict_empty` | Prediksi teks kosong mengembalikan `status="error"` | **PASSED** |
| TC-ML-05 | `test_detector_simulate_pipeline` | Simulasi pipeline mengembalikan `step_cleaning`, `tokens`, dan `decision` | **PASSED** |
| TC-ML-06 | `test_model_artifacts_and_metadata_valid` | Model aktif termuat (`vocab_size > 0`) dan `web/models/model_metadata.json` valid | **PASSED** |

### B. Autentikasi & Manajemen Dataset (`tests/test_auth_and_dataset.py`)

| ID Kasus | Nama Fungsi Test | Skenario Uji | Hasil |
| :--- | :--- | :--- | :---: |
| TC-AUTH-01 | `test_login_valid_credentials` | Login kredensial admin valid redirect ke `/dataset` dengan session aktif | **PASSED** |
| TC-AUTH-02 | `test_login_invalid_credentials` | Login password salah menampilkan pesan error dan menolak sesi | **PASSED** |
| TC-AUTH-03 | `test_logout_clears_session` | Logout membersihkan session dan redirect ke `/login` | **PASSED** |
| TC-AUTH-04a | `test_protected_routes_require_login[/dataset]` | Akses `/dataset` tanpa login redirect ke `/login` | **PASSED** |
| TC-AUTH-04b | `test_protected_routes_require_login[/scraper]` | Akses `/scraper` tanpa login redirect ke `/login` | **PASSED** |
| TC-AUTH-04c | `test_protected_routes_require_login[/train]` | Akses `/train` tanpa login redirect ke `/login` | **PASSED** |
| TC-AUTH-04d | `test_protected_routes_require_login[/mobile-content]` | Akses `/mobile-content` tanpa login redirect ke `/login` | **PASSED** |
| TC-DATA-01 | `test_dataset_view_authenticated` | Halaman `/dataset` menampilkan daftar file upload setelah login | **PASSED** |
| TC-DATA-02 | `test_upload_valid_csv` | Upload file `.csv` valid tersimpan di folder upload | **PASSED** |
| TC-DATA-03 | `test_upload_invalid_extension` | Upload ekstensi tidak didukung (`.txt`) ditolak | **PASSED** |
| TC-DATA-04 | `test_upload_empty_filename` | Upload tanpa nama file ditolak dengan pesan error | **PASSED** |
| TC-DATA-05 | `test_preview_csv_file` | Pratinjau `/preview/<filename>` menampilkan data CSV | **PASSED** |
| TC-DATA-06 | `test_delete_csv_file` | `POST /delete/<filename>` menghapus file target | **PASSED** |

### C. Scraper, Training, Halaman Publik & API (`tests/test_scraper_train_api.py`)

| ID Kasus | Nama Fungsi Test | Skenario Uji | Hasil |
| :--- | :--- | :--- | :---: |
| TC-SCRAPE-01 | `test_scrape_success_mocked` | Scraping RSS (mocked) menyimpan CSV baru dan menggabungkan ke `berita_valid_terbaru.csv` | **PASSED** |
| TC-SCRAPE-02 | `test_scrape_empty_result` | Hasil scraping kosong menampilkan flash error di `/scraper` | **PASSED** |
| TC-TRAIN-01 | `test_train_model_isolated` | Training Bernoulli NB menghasilkan `model_bernoulli.pkl`, `tfidf_vectorizer.pkl`, dan `model_metadata.json` | **PASSED** |
| TC-TRAIN-02 | `test_train_missing_selection` | Submit training tanpa memilih file dataset menampilkan peringatan | **PASSED** |
| TC-TRAIN-03 | `test_train_nonexistent_file` | Submit training dengan file yang tidak ada menampilkan error | **PASSED** |
| TC-TRAIN-04 | `test_admin_predict_empty_text` | Form `/predict` dengan teks kosong menampilkan peringatan | **PASSED** |
| TC-PUB-01a | `test_public_pages_accessible[/login]` | Halaman `/login` mengembalikan HTTP `200` | **PASSED** |
| TC-PUB-01b | `test_public_pages_accessible[/detector]` | Halaman `/detector` mengembalikan HTTP `200` | **PASSED** |
| TC-PUB-01c | `test_public_pages_accessible[/pipeline]` | Halaman `/pipeline` mengembalikan HTTP `200` | **PASSED** |
| TC-PUB-01d | `test_public_pages_accessible[/benchmark]` | Halaman `/benchmark` mengembalikan HTTP `200` | **PASSED** |
| TC-API-01 | `test_api_predict_valid` | `POST /api/predict` dengan JSON valid mengembalikan HTTP `200`, `status="success"`, `label`, `confidence` | **PASSED** |
| TC-API-02 | `test_api_predict_empty` | `POST /api/predict` dengan teks kosong mengembalikan HTTP `400` dan `status="error"` | **PASSED** |
| TC-API-03 | `test_api_pipeline_simulate` | `POST /api/pipeline/simulate` mengembalikan HTTP `200` dan daftar `tokens` | **PASSED** |

### D. CMS Konten Mobile & Notifikasi (`tests/test_cms.py`)

| ID Kasus | Nama Fungsi Test | Skenario Uji | Hasil |
| :--- | :--- | :--- | :---: |
| TC-CMS-01 | `test_cms_save_tip` | Simpan tip literasi baru melalui `/mobile-content/tips/save` berhasil tersimpan | **PASSED** |
| TC-CMS-02 | `test_cms_toggle_and_delete_tip` | Toggle status aktif tip dan hapus tip berjalan sesuai harapan | **PASSED** |
| TC-CMS-03 | `test_cms_save_notification_valid` | Simpan notifikasi dengan judul dan deskripsi valid berhasil tersimpan | **PASSED** |
| TC-CMS-04 | `test_cms_save_notification_missing_title` | Simpan notifikasi tanpa judul ditolak dengan pesan wajib diisi | **PASSED** |
| TC-CMS-05 | `test_api_mobile_content` | `GET /api/mobile/content` mengembalikan HTTP `200` dan struktur `literacy_tips`, `guide`, `app_info` | **PASSED** |

---

## 5. Catatan Temuan & Peringatan Selama Pengujian

1. **Perbedaan Versi `scikit-learn` (`InconsistentVersionWarning`):**  
   Model tersimpan (`web/models/model_bernoulli.pkl` dan `tfidf_vectorizer.pkl`) dilatih menggunakan `scikit-learn 1.9.0`, sedangkan saat dijalankan di Python global (`3.10.6` dengan `scikit-learn 1.7.2`) maupun di `web/.venv` (`scikit-learn 1.9.1`) muncul `InconsistentVersionWarning` saat unpickle (3 warning). Disarankan menyamakan versi `scikit-learn` dan memasang `pytest` di `web/.venv` agar environment pengembangan dan pengujian konsisten.
2. **Temuan Kode (`UPLOAD_FOLDER` pada `web/app.py`):**  
   Pada `web/app.py`, fungsi `get_file_list()` membaca variabel global `UPLOAD_FOLDER` langsung, sedangkan route `/upload`, `/scrape`, dan `/train` memakai `app.config["UPLOAD_FOLDER"]`. Penyeragaman ke `app.config["UPLOAD_FOLDER"]` akan membuat konfigurasi direktori upload lebih konsisten.
3. **Cakupan Tahap Berikutnya:**  
   Tahap 1 belum mencakup pengujian interaksi browser nyata (JavaScript, Chart.js, modal edit/delete UI) dan integrasi langsung ke Supabase/Google Fact Check API tanpa mock. Langkah selanjutnya adalah **Pengujian E2E / UI (Selenium/Playwright/Katalon)** serta **UAT / Black-Box Testing**.

---

## 6. Tindak Lanjut & Verifikasi Perbaikan Tahap 1

**Tanggal Verifikasi Ulang:** 7 Desember 2026  
**Status:** **SELESAI DIPERBAIKI (`37 passed` pada `web/.venv`)**

1. **Konsistensi Konfigurasi Path di `web/app.py` (Selesai):**  
   Fungsi `get_file_list()`, `get_model_info()`, `train_view()`, dan `predict()` pada [app.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/app.py) telah diseragamkan agar membaca `app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER)` dan `app.config.get("MODEL_DIR", MODEL_DIR)`. Fixture `isolated_uploads` dan `isolated_models` pada [conftest.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/tests/conftest.py) disederhanakan untuk mem-patch `app.config` langsung.
2. **Instalasi `pytest` di Virtual Environment `web/.venv` (Selesai):**  
   `pytest 9.2.0` telah dipasang di `web/.venv` (`Python 3.14.4`, `scikit-learn 1.9.1`).
3. **Hasil Eksekusi Ulang (`.\web\.venv\Scripts\python.exe -m pytest -v`):**  
   - **Hasil:** **`37 passed, 0 failed`** (`6 warnings` dalam **2.85 detik**).
   - **Catatan Warning:** Terdapat 3 `InconsistentVersionWarning` minor (`scikit-learn 1.9.0` pada artefak `.pkl` vs `1.9.1` di `web/.venv`) dan 3 `DeprecationWarning` terkait `datetime.utcnow()` pada [cms_service.py](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/cms_service.py) di Python 3.14.

