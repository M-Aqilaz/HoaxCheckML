# Panduan Deployment VPS & CI/CD - HoaxCheckML

Dokumen ini menjelaskan alur **Continuous Integration (CI)** dan **Continuous Deployment (CD)** untuk proyek **HoaxCheckML** menggunakan **GitHub Actions**, **Gunicorn**, **Systemd**, dan **Nginx** di server VPS (Ubuntu/Debian).

---

## 🏗️ Arsitektur CI/CD & Deployment

```text
[ Developer Laptop ]
        │
        │ git push origin main
        ▼
[ GitHub Actions ]
        ├─ 1. CI (Continuous Integration)
        │     • Validasi Dependensi (pip install)
        │     • Linting & Syntax Check (flake8)
        │     • Automated Test Suite (pytest tests/ -v)
        │
        ▼ (Hanya berjalan jika tahap CI sukses)
        └─ 2. CD (Continuous Deployment)
              • Otomatis SSH ke VPS
              • git pull origin main
              • pip install -r web/requirements.txt
              • sudo systemctl restart hoaxcheck
              • Healthcheck verification
        │
        ▼
   [ VPS Server ]
   ├── Nginx (Port 80/443 Reverse Proxy)
   └── Gunicorn + Systemd (127.0.0.1:5000)
```

---

## 🚀 Langkah 1: Setup Awal di VPS (Cukup Dijalankan Sekali)

1. **Masuk ke VPS via SSH dari terminal laptop Anda:**
   ```bash
   ssh root@<IP_VPS_ANDA>
   ```

2. **Unduh dan jalankan skrip inisialisasi otomatis:**
   ```bash
   curl -sSL https://raw.githubusercontent.com/M-Aqilaz/HoaxCheckML/main/deployment/setup_vps.sh | bash
   ```
   *Atau jika clone manual:*
   ```bash
   git clone https://github.com/M-Aqilaz/HoaxCheckML.git /var/www/HoaxCheckML
   bash /var/www/HoaxCheckML/deployment/setup_vps.sh
   ```

3. **Cek akses web:**
   Buka browser dan akses `http://<IP_VPS_ANDA>`. Aplikasi HoaxCheckML sudah aktif dan berjalan.

---

## 🔑 Langkah 2: Konfigurasi GitHub Secrets untuk CD Otomatis

Agar GitHub Actions diizinkan masuk dan me-restart web di VPS Anda secara aman, siapkan SSH Key:

### A. Buat SSH Key Khusus di VPS:
Di terminal VPS Anda, jalankan:
```bash
ssh-keygen -t ed25519 -C "github-actions-hoaxcheck" -f ~/.ssh/github_deploy -N ""
cat ~/.ssh/github_deploy.pub >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

Tampilkan Private Key Anda:
```bash
cat ~/.ssh/github_deploy
```
*(Salin seluruh teks private key yang muncul, dari `-----BEGIN OPENSSH PRIVATE KEY-----` sampai baris `-----END ...`)*

### B. Masukkan ke GitHub Secrets:
1. Buka repository Anda di GitHub: **Settings** -> **Secrets and variables** -> **Actions**.
2. Klik tombol **New repository secret**, tambahkan 3 secret berikut:

| Nama Secret | Deskripsi / Nilai |
| :--- | :--- |
| `VPS_HOST` | Alamat IP Publik VPS Anda (contoh: `103.123.45.67`) |
| `VPS_USERNAME` | Username login VPS (biasanya `root` atau `ubuntu`) |
| `VPS_SSH_KEY` | Isi teks Private Key dari file `~/.ssh/github_deploy` di atas |
| `VPS_PORT` | *(Opsional)* Port SSH, default `22` jika tidak diisi |

---

## 🔄 Langkah 3: Menguji Alur Otomatis

Setiap kali Anda selesai coding di laptop:
```bash
git add .
git commit -m "feat: perbaikan fitur klasifikasi"
git push origin main
```

1. Buka tab **Actions** di GitHub repository Anda.
2. Anda akan melihat pipeline **CI/CD Pipeline - HoaxCheckML** berjalan otomatis:
   * **Stage 1 (CI):** Menguji kode & fungsionalitas ML (`pytest`).
   * **Stage 2 (CD):** Masuk ke VPS, memperbarui kode, dan me-restart server.
3. Refresh browser `http://<IP_VPS_ANDA>`, perubahan Anda sudah langsung aktif!

---

## 🛠️ Perintah Berguna di VPS

* **Cek status service Flask/Gunicorn:**
  ```bash
  sudo systemctl status hoaxcheck
  ```
* **Melihat log real-time aplikasi:**
  ```bash
  sudo journalctl -u hoaxcheck -f
  ```
* **Restart service manual:**
  ```bash
  sudo systemctl restart hoaxcheck
  ```
* **Memasang SSL/HTTPS Gratis (Let's Encrypt - Opsional jika punya domain):**
  ```bash
  sudo apt install -y certbot python3-certbot-nginx
  sudo certbot --nginx -d domainanda.com
  ```
