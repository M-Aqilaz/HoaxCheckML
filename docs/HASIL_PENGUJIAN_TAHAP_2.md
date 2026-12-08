# Dokumentasi Hasil Pengujian Tahap 2 — HoaxCheckML

**Jenis Pengujian:** End-to-End (E2E) / UI Browser Testing (Non-Destruktif)  
**Tanggal Eksekusi:** 7 Desember 2026  
**Target Aplikasi:** `http://127.0.0.1:5055` (`web/app.py` dengan `web/.venv`)  
**Status Keseluruhan:** **LULUS DENGAN CATATAN MINOR** (seluruh alur fungsional utama berjalan; ditemukan 1 error JS non-fatal dan beberapa isu minor tampilan/encoding)

---

## 1. Tujuan & Ruang Lingkup Pengujian

Pengujian Tahap 2 memverifikasi alur interaksi pengguna secara langsung (*end-to-end*) di browser pada sisi tampilan HTML/CSS, JavaScript, navigasi, autentikasi sesi, serta integrasi antarmuka dengan API/backend secara non-destruktif (tanpa menghapus, mengunggah, melatih ulang, atau mengubah data CMS/dataset produksi).

---

## 2. Rincian Hasil Pengujian per Skenario E2E

### A. Alur Publik — Detektor Hoaks (`/detector`)

| ID Uji | Skenario | Hasil yang Diamati | Status |
| :--- | :--- | :--- | :---: |
| E2E-DET-01 | Akses halaman `/detector` | HTTP `200`, halaman `HoaxCheck — AI Fact-Checking & Live ML Inference Studio` tampil rapi tanpa JS console error. | **PASS** |
| E2E-DET-02 | Klik `Analisis & Verifikasi ML` saat input kosong | Muncul validasi: *"Silakan masukkan teks berita atau pilih salah satu contoh cepat terlebih dahulu."* | **PASS** |
| E2E-DET-03 | Uji teks indikasi hoaks (`"Sebarkan segera ke grup WA sebelum dihapus! Bansos cair hari ini juga melalui bit.ly/cair-bansos"`) | `POST /api/predict` HTTP `200`; UI menampilkan label **`TERINDIKASI HOAKS / DISINFORMASI`** (`99.8%`), 4 pola linguistik, dan kata pemicu (`#whatsapp`, `#bantuan`). | **PASS** |
| E2E-DET-04 | Uji teks berita formal (`"Kementerian Kesehatan merilis panduan vaksinasi nasional terbaru."`) | `POST /api/predict` HTTP `200`; UI terbarui (`65 Karakter \| 7 Kata`) dengan atribut `Atribusi Sumber & Lembaga Formal` (lihat catatan perilaku model di bagian 3). | **PASS** |

### B. Alur Publik — Pipeline & Benchmark (`/pipeline`, `/benchmark`)

| ID Uji | Skenario | Hasil yang Diamati | Status |
| :--- | :--- | :--- | :---: |
| E2E-PIPE-01 | Akses halaman `/pipeline` & uji simulator interaktif | HTTP `200`; statistik dataset (`16672` Hoaks, `16672` Valid, `33344` Balanced, `1500` Vocab), 5 tahap pipeline, Confusion Matrix, dan simulator (`"Berita uji coba simulasi pipeline"` → `3.44 ms`, `HOAKS 99.8%`) berjalan baik. **Catatan:** terdapat 1 error JS di console saat load halaman. | **PASS (Catatan)** |
| E2E-BENCH-01 | Akses halaman `/benchmark` | HTTP `200`; kartu model terbaik (`Bernoulli Naive Bayes (NB_Bernoulli)`, `92.33%` akurasi), 2 grafik Chart.js, dan tabel 9 model tampil tanpa error JS. **Catatan:** ada sedikit horizontal overflow pada lebar `1280px`. | **PASS (Catatan)** |

### C. Alur Autentikasi & Proteksi Akses (`/dataset`, `/login`, `/logout`)

| ID Uji | Skenario | Hasil yang Diamati | Status |
| :--- | :--- | :--- | :---: |
| E2E-AUTH-01 | Akses `/dataset` tanpa login | Otomatis redirect ke `/login` dengan alert: *"Silakan masuk terlebih dahulu untuk mengakses sistem."* | **PASS** |
| E2E-AUTH-02 | Login dengan password salah (`admin` / `salah`) | Tetap di `/login` dan menampilkan alert error: *"Username atau password salah. Silakan coba lagi."* | **PASS** |
| E2E-AUTH-03 | Login dengan kredensial valid (`admin` / `admin`) | Redirect ke `/dataset` dengan flash *"Selamat datang kembali, Admin!"* dan tabel 3 dataset (`17,881` Hoaks, `70,418` Valid, `35,762` Balanced) tampil normal. | **PASS** |
| E2E-AUTH-04 | Logout & cek akses ulang `/dataset` | Logout redirect ke `/login` dengan pesan *"Anda telah berhasil keluar (logout)."*; akses ulang `/dataset` kembali diarahkan ke `/login`. | **PASS** |

### D. Navigasi Halaman Admin Terautentikasi (`/scraper`, `/train`, `/mobile-content`)

| ID Uji | Skenario | Hasil yang Diamati | Status |
| :--- | :--- | :--- | :---: |
| E2E-ADM-01 | Akses `/scraper` | HTTP `200`, daftar 5 portal RSS (Antara News, CNN Indonesia, CNBC Indonesia, Republika Online, Tempo.co) tampil tanpa error JS. | **PASS** |
| E2E-ADM-02 | Akses `/train` | HTTP `200`, dropdown pilihan dataset dan ringkasan model aktif (`Bernoulli NB`, `97.66%` akurasi, `33344` baris) tampil tanpa error JS. | **PASS** |
| E2E-ADM-03 | Akses `/mobile-content` & seluruh tab (`tips`, `guide`, `about`, `notifications`) | Seluruh 4 panel tab CMS tampil normal (HTTP `200`, 0 error JS). **Catatan:** event `load` penuh pada `/mobile-content?tab=tips` sempat melebihi batas tunggu 10 detik akibat aset eksternal lambat, namun seluruh DOM berhasil dimuat (`domcontentloaded`). | **PASS (Catatan)** |

---

## 3. Daftar Temuan (*Defects & Observations*)

1. **[JS Error — Medium] Chart element tidak ditemukan pada `web/templates/pipeline.html`:**  
   Pada halaman `/pipeline`, muncul JS console error:  
   `Uncaught TypeError: Cannot read properties of null (reading 'getContext')`  
   Penyebab terverifikasi di [pipeline.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/pipeline.html#L1358): script memanggil `document.getElementById('allModelsComparisonChart').getContext('2d')`, sedangkan elemen canvas dengan ID tersebut tidak ada di markup HTML.
2. **[UI / Encoding — Low] Karakter Mojibake UTF-8:**  
   Pada `/pipeline` dan `/benchmark` terlihat karakter salah encoding (`â€”`, `â†’`, `â†‘`, `â†“`) pada teks judul/label/sidebar.
3. **[UI Layout — Low] Horizontal Overflow pada `/benchmark`:**  
   Pada viewport `1280x800`, terdapat sedikit scrollbar horizontal / potongan tepi kanan kartu metrik di halaman `/benchmark`.
4. **[Performa Muat Aset — Low] Subresource Lambat di `/mobile-content`:**  
   Pemuatan aset eksternal/CDN saat `load` penuh pada `/mobile-content?tab=tips` sempat melewati timeout 10 detik walaupun konten utama sudah tampil.
5. **[Perilaku Model ML — Observasi] Prediksi Kalimat Netral/Formal Pendek:**  
   Kalimat uji `"Kementerian Kesehatan merilis panduan vaksinasi nasional terbaru."` pada `/detector` terklasifikasi `HOAKS` (`99.8%`) meskipun sistem mencatat `"Tidak ditemukan kata pemicu ekstrim."` dan pola `Atribusi Sumber & Lembaga Formal`. Hal ini merupakan karakter bobot TF-IDF/Bernoulli NB pada kalimat pendek tanpa konteks panjang, bukan error pada UI maupun API.

---

## 4. Kesimpulan Tahap 2

Seluruh alur E2E utama (deteksi publik, simulasi pipeline, proteksi login/logout, dan navigasi halaman admin/CMS) **berfungsi dengan baik**. Disarankan memperbaiki error JS `allModelsComparisonChart` di [pipeline.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/pipeline.html#L1358) serta merapikan encoding UTF-8/overflow sebelum rilis final atau lanjut ke pengujian **Keamanan/Performa & UAT**.

---

## 5. Tindak Lanjut & Verifikasi Perbaikan Tahap 2

**Tanggal Verifikasi Ulang:** 7 Desember 2026  
**Status:** **TEMUAN UTAMA TAHAP 2 SUDAH DIPERBAIKI & TERVERIFIKASI**

*(Catatan: Daftar temuan awal pada Bagian 3 tetap dipertahankan sebagai riwayat pengujian.)*

### Perbaikan yang Diterapkan
1. **Perbaikan JS Console Error pada [pipeline.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/pipeline.html) (Selesai):**
   - Hasil inspeksi kode menunjukkan canvas `allModelsComparisonChart` sebenarnya ada pada markup HTML, sedangkan error `Cannot read properties of null (reading 'getContext')` terjadi karena skrip inisialisasi Chart.js memanggil `document.getElementById('lengthDistChart').getContext('2d')` tanpa pemeriksaan null (elemen canvas `lengthDistChart` sudah tidak ada di HTML), sehingga menghentikan eksekusi sebelum grafik `allModelsComparisonChart` dan `loadPreset('phishing')` dijalankan.
   - Ditambahkan pemeriksaan elemen (`if (lengthDistCanvas)` dan `if (allModelsCanvas)`) agar inisialisasi Chart.js aman dan seluruh grafik yang ada tergambar penuh.
2. **Perbaikan Encoding UTF-8 / Mojibake (Selesai):**
   - Karakter rusak pada [pipeline.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/pipeline.html) dan [benchmark.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/benchmark.html) diperbaiki menjadi simbol UTF-8 yang bersih (`—`, `→`, `←`, `↑`, `↓`). Pemindaian seluruh file `web/templates/*.html` menunjukkan **0** baris mojibake tersisa.
3. **Perbaikan Horizontal Overflow pada [benchmark.html](file:///d:/Kuliah/Kelas/Semester%205/Product%20Based%20Learning/HoaxCheckML/web/templates/benchmark.html) (Selesai):**
   - Dihapus tag pembuka duplikat yang belum tertutup (`<div class="d-flex ..."><div>`) di bagian header halaman sehingga struktur flex layout kembali normal.

### Hasil Verifikasi Ulang
- **Regresi Unit & API (`.\web\.venv\Scripts\python.exe -m pytest -v`):** **`37 passed, 0 failed`** (`0.72 detik`).
- **Verifikasi Browser Ulang (`1280x800` pada `http://127.0.0.1:5055`):**
  - `/pipeline`: HTTP `200`, **`0` JS console errors**, karakter `—` dan `→` bersih, canvas `#allModelsComparisonChart` ter-render normal, Preset 1 otomatis terisi di form, dan simulasi 6 tahap berjalan tanpa error.
  - `/benchmark`: HTTP `200`, **`0` JS console errors**, karakter `—`, `↑`, `↓` bersih, **tidak ada horizontal overflow** (posisi kanan terjauh elemen `1246.79px <= 1280px`, scroll horizontal tidak bergeser, dan kartu metrik tampil penuh tanpa terpotong).
- **Temuan Non-Perbaikan yang Tetap Menjadi Catatan:** Poin 4 (subresource eksternal lambat pada `/mobile-content`) dan Poin 5 (karakteristik prediksi kalimat formal pendek pada model ML) tetap dicatat sebagai observasi untuk pengembangan/tuning model berikutnya.

