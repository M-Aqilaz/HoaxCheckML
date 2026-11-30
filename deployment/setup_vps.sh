#!/usr/bin/env bash
# ==============================================================================
# Skrip Otomasi Inisialisasi VPS Ubuntu/Debian untuk HoaxCheckML
# ==============================================================================
set -e

REPO_URL="https://github.com/M-Aqilaz/HoaxCheckML.git"
TARGET_DIR="/var/www/HoaxCheckML"

echo "=== [1/6] Memperbarui Paket Sistem Linux ==="
sudo apt-get update -y
sudo apt-get install -y python3 python3-pip python3-venv git nginx curl ufw

echo "=== [2/6] Menyiapkan Direktori & Repository ==="
if [ ! -d "$TARGET_DIR" ]; then
    echo "Mengkloning repository dari $REPO_URL..."
    sudo mkdir -p /var/www
    sudo git clone "$REPO_URL" "$TARGET_DIR"
else
    echo "Direktori $TARGET_DIR sudah ada, mengambil pembaruan..."
    cd "$TARGET_DIR"
    sudo git pull origin main
fi

cd "$TARGET_DIR"

echo "=== [3/6] Membuat Virtual Environment & Menginstal Dependensi ==="
if [ ! -d "web/.venv" ]; then
    sudo python3 -m venv web/.venv
fi

sudo "$TARGET_DIR/web/.venv/bin/pip" install --upgrade pip
sudo "$TARGET_DIR/web/.venv/bin/pip" install -r "$TARGET_DIR/web/requirements.txt"
sudo "$TARGET_DIR/web/.venv/bin/pip" install gunicorn

echo "=== [4/6] Mengonfigurasi Systemd Service (hoaxcheck) ==="
sudo cp "$TARGET_DIR/deployment/hoaxcheck.service" /etc/systemd/system/hoaxcheck.service
sudo systemctl daemon-reload
sudo systemctl enable hoaxcheck
sudo systemctl restart hoaxcheck

echo "=== [5/6] Mengonfigurasi Nginx Reverse Proxy ==="
sudo cp "$TARGET_DIR/deployment/nginx.conf" /etc/nginx/sites-available/hoaxcheck
sudo rm -f /etc/nginx/sites-enabled/default
sudo ln -sf /etc/nginx/sites-available/hoaxcheck /etc/nginx/sites-enabled/hoaxcheck
sudo nginx -t
sudo systemctl restart nginx

echo "=== [6/6] Verifikasi Status Layanan ==="
if sudo systemctl is-active --quiet hoaxcheck; then
    echo "✅ Service HoaxCheckML BERHASIL AKTIF!"
else
    echo "⚠️ Peringatan: Service HoaxCheckML belum aktif. Cek log dengan: sudo journalctl -u hoaxcheck -n 30"
fi

echo "=============================================================================="
echo "🎉 Setup VPS selesai! Web Anda kini dapat diakses melalui alamat IP publik VPS."
echo "Untuk menghubungkan GitHub Actions CD, buat SSH Key di VPS dan daftarkan ke"
echo "GitHub Secrets (lihat panduan di DEPLOYMENT_GUIDE.md)."
echo "=============================================================================="
