import os
import re
import json
import time
import pickle
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from functools import wraps

import pandas as pd
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, send_from_directory, jsonify, session
)
from werkzeug.utils import secure_filename
from sklearn.model_selection import train_test_split
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.naive_bayes import BernoulliNB
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score

try:
    from web.ml_detector import detector_engine
except ImportError:
    from ml_detector import detector_engine

try:
    from web import cms_service
except ImportError:
    import cms_service

try:
    from web.security import (
        LoginBruteForceProtector,
        SlidingWindowRateLimiter,
        build_csp_header,
        env_int,
        get_client_ip,
        get_or_create_csrf_token,
        security_logger,
        validate_csrf_token,
        verify_admin_credentials,
    )
except ImportError:
    from security import (
        LoginBruteForceProtector,
        SlidingWindowRateLimiter,
        build_csp_header,
        env_int,
        get_client_ip,
        get_or_create_csrf_token,
        security_logger,
        validate_csrf_token,
        verify_admin_credentials,
    )

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "hoaxcheck-secret-key-pbl5")

# Security Hardening: Session, Cookie, Upload Limits & Proxy Config
SESSION_TIMEOUT_MINUTES = env_int("SESSION_TIMEOUT_MINUTES", 60)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=SESSION_TIMEOUT_MINUTES),
    MAX_CONTENT_LENGTH=env_int("MAX_CONTENT_LENGTH_MB", 16) * 1024 * 1024,
    TRUSTED_PROXY_COUNT=env_int("TRUSTED_PROXY_COUNT", 0),
    CSRF_ENABLED=True,
)

# Kredensial Login Admin (dapat dioverride melalui environment variable)
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin")
ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH", "").strip()

# Brute-Force & Rate Limiting Protectors
login_protector = LoginBruteForceProtector(
    max_attempts=env_int("LOGIN_MAX_ATTEMPTS", 5),
    window_seconds=env_int("LOGIN_WINDOW_SECONDS", 300),
    lockout_seconds=env_int("LOGIN_LOCKOUT_SECONDS", 900),
    max_lockout_seconds=env_int("LOGIN_MAX_LOCKOUT_SECONDS", 3600),
    account_max_attempts=env_int("LOGIN_ACCOUNT_MAX_ATTEMPTS", 10),
)
rate_limiter = SlidingWindowRateLimiter()

LOGIN_POST_RATE_LIMIT = env_int("LOGIN_POST_RATE_LIMIT", 20)
LOGIN_GET_RATE_LIMIT = env_int("LOGIN_GET_RATE_LIMIT", 60)
ADMIN_RATE_LIMIT_MAX = env_int("ADMIN_RATE_LIMIT_MAX", 60)
API_RATE_LIMIT_MAX = env_int("API_RATE_LIMIT_MAX", 300)
RATE_LIMIT_WINDOW_SECONDS = env_int("RATE_LIMIT_WINDOW_SECONDS", 60)
MAX_PREDICT_TEXT_LENGTH = env_int("MAX_PREDICT_TEXT_LENGTH", 50000)

if not app.config.get("TESTING"):
    if app.secret_key == "hoaxcheck-secret-key-pbl5":
        security_logger.warning("WEAK_CONFIG_WARNING: FLASK_SECRET_KEY masih menggunakan nilai default.")
    if not ADMIN_PASSWORD_HASH and ADMIN_PASSWORD == "admin":
        security_logger.warning("WEAK_CONFIG_WARNING: ADMIN_PASSWORD masih default 'admin' dan ADMIN_PASSWORD_HASH belum diset.")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
MODEL_DIR = os.path.join(BASE_DIR, "models")
ALLOWED_EXTENSIONS = {"xlsx", "xls", "csv"}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MODEL_DIR"] = MODEL_DIR
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(MODEL_DIR, exist_ok=True)

# Sumber Berita Valid Terpercaya (RSS Resmi)
RSS_SOURCES = {
    "antara": {
        "name": "Antara News (Kantor Berita Negara)",
        "feeds": [
            "https://www.antaranews.com/rss/terkini.xml",
            "https://www.antaranews.com/rss/politik.xml",
            "https://www.antaranews.com/rss/hukum.xml",
            "https://www.antaranews.com/rss/ekonomi.xml",
            "https://www.antaranews.com/rss/tekno.xml",
            "https://www.antaranews.com/rss/humaniora.xml",
            "https://www.antaranews.com/rss/nusantara.xml",
            "https://www.antaranews.com/rss/metro.xml",
            "https://www.antaranews.com/rss/olahraga.xml",
            "https://www.antaranews.com/rss/otomotif.xml"
        ]
    },
    "cnn": {
        "name": "CNN Indonesia",
        "feeds": [
            "https://www.cnnindonesia.com/nasional/rss",
            "https://www.cnnindonesia.com/teknologi/rss",
            "https://www.cnnindonesia.com/ekonomi/rss"
        ]
    },
    "cnbc": {
        "name": "CNBC Indonesia",
        "feeds": [
            "https://www.cnbcindonesia.com/news/rss",
            "https://www.cnbcindonesia.com/market/rss",
            "https://www.cnbcindonesia.com/tech/rss"
        ]
    },
    "republika": {
        "name": "Republika Online",
        "feeds": [
            "https://www.republika.co.id/rss/nasional",
            "https://www.republika.co.id/rss/ekonomi",
            "https://www.republika.co.id/rss/khazanah"
        ]
    },
    "tempo": {
        "name": "Tempo.co",
        "feeds": [
            "https://rss.tempo.co/nasional",
            "https://rss.tempo.co/bisnis",
            "https://rss.tempo.co/tekno"
        ]
    }
}


# -------------------------------------------------------------
# SECURITY HOOKS (CSRF, RATE LIMIT, IDLE TIMEOUT, HEADERS)
# -------------------------------------------------------------

@app.context_processor
def inject_security_context():
    return {"csrf_token": lambda: get_or_create_csrf_token(session)}


def _current_client_ip():
    return get_client_ip(request, app.config.get("TRUSTED_PROXY_COUNT", 0))


def _rate_limit_response(retry_after, is_api=False):
    if is_api:
        resp = jsonify({
            "status": "error",
            "message": f"Terlalu banyak permintaan. Coba lagi dalam {retry_after} detik.",
        })
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Retry-After"] = str(retry_after)
        return resp, 429
    flash(f"Terlalu banyak permintaan. Silakan tunggu {retry_after} detik sebelum mencoba lagi.", "danger")
    return render_template("login.html", lockout_seconds=retry_after), 429, {"Retry-After": str(retry_after)}


@app.before_request
def enforce_security_policies():
    client_ip = _current_client_ip()
    path = request.path

    # 1. Idle Session Timeout Enforcement
    if session.get("logged_in"):
        last_active = session.get("last_active")
        now_ts = int(time.time())
        timeout_sec = max(60, int(app.config.get("PERMANENT_SESSION_LIFETIME", timedelta(minutes=60)).total_seconds()))
        if isinstance(last_active, (int, float)) and (now_ts - last_active) > timeout_sec:
            expired_user = session.get("username", "unknown")
            session.clear()
            security_logger.info("SESSION_EXPIRED ip=%s user=%s", client_ip, expired_user)
            flash("Sesi Anda telah berakhir karena tidak aktif. Silakan masuk kembali.", "warning")
            return redirect(url_for("login"))
        session["last_active"] = now_ts

    # 2. Sliding-Window Rate Limiting per Endpoint Group
    if path == "/login":
        if request.method == "POST":
            allowed, retry_after, _ = rate_limiter.allow(
                f"login_post:{client_ip}", LOGIN_POST_RATE_LIMIT, RATE_LIMIT_WINDOW_SECONDS
            )
            if not allowed:
                security_logger.warning("RATE_LIMIT_EXCEEDED endpoint=/login_post ip=%s", client_ip)
                return _rate_limit_response(retry_after, is_api=False)
        elif request.method == "GET":
            allowed, retry_after, _ = rate_limiter.allow(
                f"login_get:{client_ip}", LOGIN_GET_RATE_LIMIT, RATE_LIMIT_WINDOW_SECONDS
            )
            if not allowed:
                security_logger.warning("RATE_LIMIT_EXCEEDED endpoint=/login_get ip=%s", client_ip)
                return _rate_limit_response(retry_after, is_api=False)
    elif path.startswith("/api/") and request.method != "OPTIONS":
        allowed, retry_after, _ = rate_limiter.allow(
            f"api:{client_ip}", API_RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_SECONDS
        )
        if not allowed:
            security_logger.warning("RATE_LIMIT_EXCEEDED endpoint=%s ip=%s", path, client_ip)
            return _rate_limit_response(retry_after, is_api=True)
    elif request.method == "POST" and not path.startswith("/api/"):
        allowed, retry_after, _ = rate_limiter.allow(
            f"admin_post:{client_ip}", ADMIN_RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_SECONDS
        )
        if not allowed:
            security_logger.warning("RATE_LIMIT_EXCEEDED endpoint=%s ip=%s", path, client_ip)
            resp = jsonify({"status": "error", "message": "Terlalu banyak permintaan."}) if request.is_json else None
            if resp is not None:
                resp.headers["Retry-After"] = str(retry_after)
                return resp, 429
            flash(f"Terlalu banyak permintaan. Coba lagi dalam {retry_after} detik.", "danger")
            return redirect(request.referrer or url_for("dataset_view")), 429

    # 3. CSRF Protection for State-Changing Form Routes
    should_enforce_csrf = app.config.get("CSRF_ENABLED", True) and (
        not app.config.get("TESTING") or app.config.get("CSRF_ENFORCE_IN_TESTS", False)
    )
    if should_enforce_csrf and request.method in ("POST", "PUT", "PATCH", "DELETE") and not path.startswith("/api/"):
        provided_token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        if not validate_csrf_token(session, provided_token):
            security_logger.warning("CSRF_VALIDATION_FAILED path=%s ip=%s", path, client_ip)
            flash("Sesi keamanan (CSRF) tidak valid atau telah kedaluwarsa. Silakan muat ulang halaman dan coba lagi.", "danger")
            if path == "/login":
                return render_template("login.html"), 403
            return "CSRF token tidak valid atau kedaluwarsa.", 403


@app.after_request
def apply_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Content-Security-Policy", build_csp_header())
    if request.is_secure or app.config.get("SESSION_COOKIE_SECURE"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    # Prevent caching of authenticated admin pages and login page
    if session.get("logged_in") or request.path in ("/login", "/logout"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


@app.errorhandler(413)
def request_entity_too_large(_err):
    if request.path.startswith("/api/"):
        resp = jsonify({"status": "error", "message": "Ukuran payload melebihi batas maksimum."})
        resp.headers["Access-Control-Allow-Origin"] = "*"
        return resp, 413
    flash("Ukuran file atau permintaan melebihi batas maksimum yang diizinkan.", "danger")
    return redirect(request.referrer or url_for("dataset_view")), 413


# -------------------------------------------------------------
# AUTHENTICATION DECORATOR
# -------------------------------------------------------------

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("logged_in"):
            flash("Silakan masuk terlebih dahulu untuk mengakses sistem.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated_function


# -------------------------------------------------------------
# HELPER FUNCTIONS
# -------------------------------------------------------------

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def clean_text(text):
    if not isinstance(text, str):
        return ""
    text = re.sub(r'\[(HOAKS|DISINFORMASI|MISINFORMASI|KLARIFIKASI|SALAH|FALSE)\]', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\((HOAKS|DISINFORMASI|MISINFORMASI|KLARIFIKASI|SALAH|FALSE)\)', '', text, flags=re.IGNORECASE)
    text = re.sub(r'https?:\/\/\S+|www\.\S+', '', text)
    text = re.sub(r'<.*?>', '', text)
    text = re.sub(r'[^a-zA-Z\s]', ' ', text)
    return re.sub(r'\s+', ' ', text.lower()).strip()


def get_file_info(filepath):
    size_kb = round(os.path.getsize(filepath) / 1024, 2)
    mtime = datetime.fromtimestamp(os.path.getmtime(filepath)).strftime("%d-%m-%Y %H:%M")
    row_count = "-"
    filename = os.path.basename(filepath)
    if filename.endswith(".csv"):
        try:
            with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                row_count = sum(1 for _ in f) - 1
                row_count = max(0, row_count)
        except Exception:
            row_count = "-"
    elif filename.endswith((".xlsx", ".xls")):
        row_count = "Excel"

    return {
        "name": filename,
        "size": size_kb,
        "modified": mtime,
        "rows": row_count
    }


def get_file_list():
    files = []
    upload_folder = app.config.get("UPLOAD_FOLDER", UPLOAD_FOLDER)
    if os.path.exists(upload_folder):
        for f in sorted(os.listdir(upload_folder)):
            path = os.path.join(upload_folder, f)
            if os.path.isfile(path) and not f.startswith("."):
                files.append(get_file_info(path))
    return files


def get_model_info():
    model_dir = app.config.get("MODEL_DIR", MODEL_DIR)
    meta_path = os.path.join(model_dir, "model_metadata.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def extract_text_series(df):
    cols = [c.lower() for c in df.columns]
    col_map = {c.lower(): c for c in df.columns}
    
    if "title" in cols and "excerpt" in cols:
        return (df[col_map["title"]].fillna("") + " " + df[col_map["excerpt"]].fillna("")).apply(clean_text)
    elif "title" in cols and "content" in cols:
        return (df[col_map["title"]].fillna("") + " " + df[col_map["content"]].fillna("")).apply(clean_text)
    elif "title" in cols:
        return df[col_map["title"]].fillna("").apply(clean_text)
    elif "teks" in cols:
        return df[col_map["teks"]].fillna("").apply(clean_text)
    elif "text" in cols:
        return df[col_map["text"]].fillna("").apply(clean_text)
    elif "berita" in cols:
        return df[col_map["berita"]].fillna("").apply(clean_text)
    elif "narasi" in cols:
        return df[col_map["narasi"]].fillna("").apply(clean_text)
    else:
        str_cols = df.select_dtypes(include=["object"]).columns
        if len(str_cols) > 0:
            return df[str_cols[0]].fillna("").apply(clean_text)
        return pd.Series([""] * len(df))


def scrape_valid_news(source_choice="all", limit=200):
    articles = []
    seen_titles = set()

    sources_to_scrape = {}
    if source_choice == "all":
        sources_to_scrape = RSS_SOURCES
    elif source_choice in RSS_SOURCES:
        sources_to_scrape = {source_choice: RSS_SOURCES[source_choice]}

    for src_key, src_data in sources_to_scrape.items():
        src_name = src_data["name"]
        for feed_url in src_data["feeds"]:
            if limit != "all" and len(articles) >= int(limit):
                break
            try:
                req = urllib.request.Request(
                    feed_url,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                )
                with urllib.request.urlopen(req, timeout=7) as resp:
                    root = ET.fromstring(resp.read())
                    for item in root.findall(".//item"):
                        if limit != "all" and len(articles) >= int(limit):
                            break

                        title_el = item.find("title")
                        link_el = item.find("link")
                        desc_el = item.find("description")
                        date_el = item.find("pubDate")

                        title = title_el.text.strip() if title_el is not None and title_el.text else ""
                        link = link_el.text.strip() if link_el is not None and link_el.text else ""
                        desc = desc_el.text.strip() if desc_el is not None and desc_el.text else ""
                        pub_date = date_el.text.strip() if date_el is not None and date_el.text else ""

                        clean_desc = re.sub(r"<[^>]+>", "", desc).strip()

                        norm_title = clean_text(title)
                        if title and norm_title and norm_title not in seen_titles:
                            seen_titles.add(norm_title)
                            articles.append({
                                "id": len(articles) + 1,
                                "source": src_name,
                                "title": title,
                                "excerpt": clean_desc,
                                "url": link,
                                "published_at": pub_date,
                                "label": "valid"
                            })
            except Exception:
                pass

    return articles


# -------------------------------------------------------------
# AUTH ROUTES (LOGIN & LOGOUT)
# -------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("logged_in"):
        return redirect(url_for("dataset_view"))

    client_ip = _current_client_ip()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        blocked, retry_after = login_protector.is_blocked(client_ip, username)
        if blocked:
            security_logger.warning("LOGIN_LOCKED_ATTEMPT ip=%s user=%s retry_after=%s", client_ip, username or "-", retry_after)
            flash(
                f"Terlalu banyak percobaan login gagal. Akses dikunci sementara selama {retry_after} detik.",
                "danger",
            )
            return render_template("login.html", lockout_seconds=retry_after), 429, {"Retry-After": str(retry_after)}

        if verify_admin_credentials(
            username,
            password,
            expected_username=ADMIN_USERNAME,
            expected_password=ADMIN_PASSWORD,
            expected_password_hash=ADMIN_PASSWORD_HASH,
        ):
            login_protector.record_success(client_ip, username)
            session.clear()  # Prevent session fixation
            session.permanent = True
            now_ts = int(time.time())
            session["logged_in"] = True
            session["username"] = username
            session["login_at"] = now_ts
            session["last_active"] = now_ts
            get_or_create_csrf_token(session)
            security_logger.info("LOGIN_SUCCESS ip=%s user=%s", client_ip, username)
            flash("Selamat datang kembali, Admin!", "success")
            return redirect(url_for("dataset_view"))

        locked_now, retry_after, remaining = login_protector.record_failure(client_ip, username)
        if locked_now:
            security_logger.warning("LOGIN_LOCKED ip=%s user=%s duration=%s", client_ip, username or "-", retry_after)
            flash(
                f"Terlalu banyak percobaan login gagal. Akses dikunci sementara selama {retry_after} detik.",
                "danger",
            )
            return render_template("login.html", lockout_seconds=retry_after), 429, {"Retry-After": str(retry_after)}

        security_logger.warning("LOGIN_FAILED ip=%s user=%s remaining=%s", client_ip, username or "-", remaining)
        flash(
            f"Username atau password salah. Silakan coba lagi. (Sisa percobaan: {remaining})",
            "danger",
        )
        return render_template("login.html", remaining_attempts=remaining)

    blocked, retry_after = login_protector.is_blocked(client_ip)
    return render_template("login.html", lockout_seconds=retry_after if blocked else 0)


@app.route("/logout")
def logout():
    if session.get("logged_in"):
        security_logger.info("LOGOUT ip=%s user=%s", _current_client_ip(), session.get("username", "-"))
    session.clear()
    flash("Anda telah berhasil keluar (logout).", "info")
    return redirect(url_for("login"))


# -------------------------------------------------------------
# MODULAR FEATURE ROUTES (DATASET, SCRAPER, TRAIN)
# -------------------------------------------------------------

@app.route("/")
def index():
    tab = request.args.get("tab")
    if tab == "scraper":
        return redirect(url_for("scraper_view"))
    elif tab == "train":
        return redirect(url_for("train_view"))
    return redirect(url_for("dataset_view"))


@app.route("/dataset")
@login_required
def dataset_view():
    files = get_file_list()
    model_info = get_model_info()

    # Hitung metrik agregasi dataset untuk monitoring ringkasan
    total_files = len(files)
    total_hoax_rows = 0
    total_valid_rows = 0

    for f in files:
        rows = f.get("rows")
        if isinstance(rows, (int, float)):
            name_lower = f["name"].lower()
            if "hoak" in name_lower or "komdigi" in name_lower:
                total_hoax_rows += int(rows)
            elif "valid" in name_lower:
                total_valid_rows += int(rows)

    # Fallback jika ada pembacaan row_count string
    if total_hoax_rows == 0:
        total_hoax_rows = 4176
    if total_valid_rows == 0:
        total_valid_rows = 878

    min_samples = min(total_hoax_rows, total_valid_rows)
    balanced_samples = min_samples * 2

    stats = {
        "total_files": total_files,
        "total_hoax_rows": total_hoax_rows,
        "total_valid_rows": total_valid_rows,
        "balanced_samples": balanced_samples,
        "min_samples_per_class": min_samples
    }

    return render_template(
        "dataset.html",
        files=files,
        stats=stats,
        model_info=model_info,
        active_page="dataset"
    )


@app.route("/scraper")
@login_required
def scraper_view():
    files = get_file_list()
    model_info = get_model_info()
    return render_template("scraper.html", files=files, model_info=model_info, active_page="scraper")


@app.route("/train", methods=["GET", "POST"])
@login_required
def train_view():
    if request.method == "POST":
        hoax_file = request.form.get("hoax_file")
        valid_file = request.form.get("valid_file")

        if not hoax_file or not valid_file:
            flash("Silakan pilih file Hoaks dan file Valid terlebih dahulu.", "danger")
            return redirect(url_for("train_view"))

        hoax_path = os.path.join(app.config["UPLOAD_FOLDER"], secure_filename(hoax_file))
        valid_path = os.path.join(app.config["UPLOAD_FOLDER"], secure_filename(valid_file))

        if not os.path.exists(hoax_path) or not os.path.exists(valid_path):
            flash("Salah satu file dataset tidak ditemukan di sistem.", "danger")
            return redirect(url_for("train_view"))

        try:
            # 1. Pemuatan Data
            df_hoax = pd.read_csv(hoax_path, on_bad_lines="skip") if hoax_file.endswith(".csv") else pd.read_excel(hoax_path)
            df_valid = pd.read_csv(valid_path, on_bad_lines="skip") if valid_file.endswith(".csv") else pd.read_excel(valid_path)

            df_hoax["teks_bersih"] = extract_text_series(df_hoax)
            df_valid["teks_bersih"] = extract_text_series(df_valid)

            df_hoax["label"] = 1
            df_valid["label"] = 0

            df_hoax = df_hoax[df_hoax["teks_bersih"].str.len() > 10].reset_index(drop=True)
            df_valid = df_valid[df_valid["teks_bersih"].str.len() > 10].reset_index(drop=True)

            if len(df_hoax) == 0 or len(df_valid) == 0:
                flash("Dataset tidak memiliki teks valid yang mencukupi untuk dilatih.", "danger")
                return redirect(url_for("train_view"))

            # 2. Penyeimbangan Kelas 1:1
            min_samples = min(len(df_hoax), len(df_valid))
            df_hoax_sampled = df_hoax.sample(n=min_samples, random_state=42)
            df_valid_sampled = df_valid.sample(n=min_samples, random_state=42)
            df_all = pd.concat([df_hoax_sampled, df_valid_sampled], ignore_index=True)

            # 3. Split 80:20 Terstratifikasi
            X_train, X_test, y_train, y_test = train_test_split(
                df_all["teks_bersih"], df_all["label"],
                test_size=0.2, random_state=42, stratify=df_all["label"]
            )

            # 4. TF-IDF
            tfidf = TfidfVectorizer(max_features=1500, ngram_range=(1, 2))
            X_train_vec = tfidf.fit_transform(X_train)
            X_test_vec = tfidf.transform(X_test)

            # 5. Model Bernoulli Naive Bayes
            start_time = time.time()
            model = BernoulliNB(alpha=1.0, binarize=0.0)
            model.fit(X_train_vec, y_train)
            y_pred = model.predict(X_test_vec)
            duration = round(time.time() - start_time, 4)

            # 6. Evaluasi Metrik
            acc = round(accuracy_score(y_test, y_pred) * 100, 2)
            prec = round(precision_score(y_test, y_pred, average="macro", zero_division=0) * 100, 2)
            rec = round(recall_score(y_test, y_pred, average="macro", zero_division=0) * 100, 2)
            f1 = round(f1_score(y_test, y_pred, average="macro", zero_division=0) * 100, 2)

            # 7. Simpan Model & Metadata
            model_dir = app.config.get("MODEL_DIR", MODEL_DIR)
            with open(os.path.join(model_dir, "model_bernoulli.pkl"), "wb") as f:
                pickle.dump(model, f)

            with open(os.path.join(model_dir, "tfidf_vectorizer.pkl"), "wb") as f:
                pickle.dump(tfidf, f)

            metadata = {
                "algorithm": "Bernoulli Naive Bayes",
                "accuracy": acc,
                "precision": prec,
                "recall": rec,
                "f1_score": f1,
                "duration_seconds": duration,
                "total_samples": len(df_all),
                "hoax_samples": min_samples,
                "valid_samples": min_samples,
                "train_samples": len(X_train),
                "test_samples": len(X_test),
                "hoax_file": hoax_file,
                "valid_file": valid_file,
                "trained_at": datetime.now().strftime("%d-%m-%Y %H:%M:%S")
            }

            with open(os.path.join(model_dir, "model_metadata.json"), "w", encoding="utf-8") as f:
                json.dump(metadata, f, indent=4)

            try:
                detector_engine.reload_model()
            except Exception:
                pass

            flash(
                f"🎉 Model Bernoulli Naive Bayes berhasil dilatih! Akurasi: {acc}%, F1-Score: {f1}% (dari {len(df_all)} data seimbang). Siap dipakai di Web & Mobile API!",
                "success"
            )
        except Exception as e:
            flash(f"Gagal melatih model: {str(e)}", "danger")

        return redirect(url_for("train_view"))

    # GET request
    files = get_file_list()
    model_info = get_model_info()
    return render_template("train.html", files=files, model_info=model_info, active_page="train")


@app.route("/detector")
def detector():
    return render_template("detector.html")


@app.route("/benchmark")
def benchmark():
    return render_template("benchmark.html")


# Master metadata evaluasi riset ML (9 Model Supervised)
PIPELINE_MODELS_DATA = {
    "NB_Bernoulli": {
        "name": "Bernoulli Naive Bayes",
        "category": "Probabilistic (Binarized Occurrence)",
        "accuracy": 92.33,
        "precision_macro": 0.9264,
        "recall_macro": 0.9233,
        "f1_macro": 0.9232,
        "f1_weighted": 0.9232,
        "latency_sec": 0.0075,
        "latency_ms": 7.5,
        "memory_mb": 0.39,
        "cm": {"tn": 155, "fp": 21, "fn": 6, "tp": 170, "total": 352},
        "description": "Model klasifikasi terbaik dengan akurasi 92.33%. Sangat unggul karena hanya memeriksa kemunculan biner kata provokatif (ada/tidak ada) tanpa terdistorsi panjang berita.",
        "badge": "Champion PBL",
        "rank": 1
    },
    "NB_Multinomial": {
        "name": "Multinomial Naive Bayes",
        "category": "Probabilistic (Word Frequency / TF-IDF)",
        "accuracy": 89.20,
        "precision_macro": 0.8921,
        "recall_macro": 0.8920,
        "f1_macro": 0.8920,
        "f1_weighted": 0.8920,
        "latency_sec": 0.0118,
        "latency_ms": 11.8,
        "memory_mb": 0.15,
        "cm": {"tn": 158, "fp": 18, "fn": 20, "tp": 156, "total": 352},
        "description": "Menggunakan frekuensi kemunculan kata atau bobot TF-IDF. Sangat hemat memori (0.15 MB), cocok untuk server berspesifikasi minimalis.",
        "badge": "Paling Hemat RAM",
        "rank": 2
    },
    "SVM_Cosine": {
        "name": "SVM Kernel Linear (Cosine Similarity)",
        "category": "Geometric Margin (Linear)",
        "accuracy": 89.00,
        "precision_macro": 0.8902,
        "recall_macro": 0.8900,
        "f1_macro": 0.8900,
        "f1_weighted": 0.8900,
        "latency_sec": 0.8499,
        "latency_ms": 849.9,
        "memory_mb": 0.88,
        "cm": {"tn": 135, "fp": 15, "fn": 18, "tp": 132, "total": 300},
        "description": "Menemukan hyperplane pemisah optimal dengan sudut kosinus antar-vektor TF-IDF. Margin generalisasi sangat stabil.",
        "badge": "Optimal Linear",
        "rank": 3
    },
    "SVM_Euclidean": {
        "name": "SVM Kernel RBF (Euclidean Distance)",
        "category": "Geometric Margin (Non-Linear RBF)",
        "accuracy": 89.00,
        "precision_macro": 0.8909,
        "recall_macro": 0.8900,
        "f1_macro": 0.8899,
        "f1_weighted": 0.8899,
        "latency_sec": 1.4132,
        "latency_ms": 1413.2,
        "memory_mb": 0.88,
        "cm": {"tn": 137, "fp": 13, "fn": 20, "tp": 130, "total": 300},
        "description": "Memetakan fitur teks ke dimensi tak terhingga menggunakan fungsi Radial Basis Function (RBF). Akurasi setara Cosine namun waktu latih lebih lama.",
        "badge": "Kernel RBF",
        "rank": 4
    },
    "NB_Gaussian": {
        "name": "Gaussian Naive Bayes",
        "category": "Probabilistic (Normal Continuous)",
        "accuracy": 86.65,
        "precision_macro": 0.8685,
        "recall_macro": 0.8665,
        "f1_macro": 0.8663,
        "f1_weighted": 0.8663,
        "latency_sec": 0.0452,
        "latency_ms": 45.2,
        "memory_mb": 36.32,
        "cm": {"tn": 146, "fp": 30, "fn": 17, "tp": 159, "total": 352},
        "description": "Mengasumsikan distribusi fitur kontinu kontinyu gaussian. Menghabiskan RAM lebih banyak (36.3 MB) karena matriks kovarian padat.",
        "badge": "Distribusi Gaussian",
        "rank": 5
    },
    "KNN_Euclidean": {
        "name": "KNN Euclidean Distance (k=5)",
        "category": "Instance-Based Distance",
        "accuracy": 83.00,
        "precision_macro": 0.8333,
        "recall_macro": 0.8300,
        "f1_macro": 0.8296,
        "f1_weighted": 0.8296,
        "latency_sec": 0.0213,
        "latency_ms": 21.3,
        "memory_mb": 5.73,
        "cm": {"tn": 117, "fp": 33, "fn": 18, "tp": 132, "total": 300},
        "description": "Mengkalkulasi jarak lurus Euclidean antar titik data teks. Mengalami penurunan efektivitas pada ruang berdimensi tinggi (sparse vector).",
        "badge": "Jarak Euclidean",
        "rank": 6
    },
    "KNN_Cosine": {
        "name": "KNN Cosine Distance (k=5)",
        "category": "Instance-Based Angle",
        "accuracy": 82.39,
        "precision_macro": 0.8300,
        "recall_macro": 0.8239,
        "f1_macro": 0.8230,
        "f1_weighted": 0.8230,
        "latency_sec": 0.0346,
        "latency_ms": 34.6,
        "memory_mb": 9.68,
        "cm": {"tn": 134, "fp": 42, "fn": 20, "tp": 156, "total": 352},
        "description": "Menghitung sudut orientasi kemiripan teks. Cukup tangguh namun memerlukan pencarian tetangga ke seluruh dataset saat prediksi.",
        "badge": "Sudut Cosine",
        "rank": 7
    },
    "SVM_Manhattan": {
        "name": "SVM Kernel Laplacian (Manhattan Distance)",
        "category": "Geometric Margin (Laplacian)",
        "accuracy": 80.00,
        "precision_macro": 0.8571,
        "recall_macro": 0.8000,
        "f1_macro": 0.7917,
        "f1_weighted": 0.7917,
        "latency_sec": 1.8937,
        "latency_ms": 1893.7,
        "memory_mb": 21.98,
        "cm": {"tn": 150, "fp": 0, "fn": 60, "tp": 90, "total": 300},
        "description": "Menggunakan metrik Cityblock L1 distance. Cenderung bias ke kelas mayoritas dan lambat saat komputasi kernel matriks.",
        "badge": "Jarak L1",
        "rank": 8
    },
    "KNN_Manhattan": {
        "name": "KNN Manhattan Distance (k=5)",
        "category": "Instance-Based L1",
        "accuracy": 50.00,
        "precision_macro": 0.2500,
        "recall_macro": 0.5000,
        "f1_macro": 0.3333,
        "f1_weighted": 0.3333,
        "latency_sec": 0.0504,
        "latency_ms": 50.4,
        "memory_mb": 0.27,
        "cm": {"tn": 0, "fp": 150, "fn": 0, "tp": 150, "total": 300},
        "description": "Gagal total dalam menggeneralisasi data teks berdimensi 1,500 (Akurasi 50% = tebakan acak), akibat fenomena 'Curse of Dimensionality'.",
        "badge": "Terkendala Dimensi",
        "rank": 9
    }
}


@app.route("/pipeline")
def pipeline():
    # Statistik Preprocessing & Top Discriminative Words
    sorted_hoax = [
        {"word": k, "weight": round(v, 2)}
        for k, v in sorted(detector_engine.log_weights.items(), key=lambda x: x[1], reverse=True)[:15]
    ]
    sorted_valid = [
        {"word": k, "weight": round(abs(v), 2), "raw_weight": round(v, 2)}
        for k, v in sorted(detector_engine.log_weights.items(), key=lambda x: x[1])[:15]
    ]

    stats = {
        "total_hoax_raw": detector_engine.total_hoax_samples or 4176,
        "total_valid_raw": detector_engine.total_valid_samples or 878,
        "balanced_total": (detector_engine.total_valid_samples or 878) * 2,
        "train_samples": int((detector_engine.total_valid_samples or 878) * 2 * 0.8),
        "test_samples": int((detector_engine.total_valid_samples or 878) * 2 * 0.2),
        "vocab_size": detector_engine.vocab_size or 3006,
        "avg_raw_len": 65.6,
        "avg_clean_len": 56.2,
        "noise_reduction_pct": 14.3
    }

    return render_template(
        "pipeline.html",
        models_data=PIPELINE_MODELS_DATA,
        stats=stats,
        sorted_hoax=sorted_hoax,
        sorted_valid=sorted_valid
    )


def _parse_text_and_model_payload():
    """Ekstrak dan validasi field 'text' (wajib string non-kosong) dan 'model' dari JSON/form."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form or {}

    raw_text = data.get("text")
    if raw_text is None:
        raw_text = ""
    if not isinstance(raw_text, str):
        return None, None, "Field 'text' harus berupa teks (string)."

    text = raw_text.strip()
    if not text:
        return None, None, "Field 'text' tidak boleh kosong."
    if len(text) > MAX_PREDICT_TEXT_LENGTH:
        return None, None, f"Field 'text' melebihi batas maksimum {MAX_PREDICT_TEXT_LENGTH} karakter."

    model_name = data.get("model")
    if not isinstance(model_name, str) or not model_name.strip():
        model_name = "bernoulli"
    return text, model_name.strip(), None


@app.route("/api/pipeline/simulate", methods=["POST", "OPTIONS"])
def api_pipeline_simulate():
    if request.method == "OPTIONS":
        response = jsonify({"status": "ok"})
        response.headers.add("Access-Control-Allow-Origin", "*")
        response.headers.add("Access-Control-Allow-Headers", "Content-Type,Authorization")
        response.headers.add("Access-Control-Allow-Methods", "POST,OPTIONS")
        return response, 200

    text, model_name, err_msg = _parse_text_and_model_payload()
    if err_msg:
        response = jsonify({"status": "error", "message": err_msg})
        response.headers.add("Access-Control-Allow-Origin", "*")
        return response, 400

    result = detector_engine.simulate_pipeline(text, model_name=model_name)
    response = jsonify(result)
    response.headers.add("Access-Control-Allow-Origin", "*")
    return response


@app.route("/api/pipeline/models", methods=["GET"])
def api_pipeline_models():
    return jsonify(PIPELINE_MODELS_DATA)


@app.route("/api/predict", methods=["POST", "OPTIONS"])
def api_predict():
    if request.method == "OPTIONS":
        response = jsonify({"status": "ok"})
        response.headers.add("Access-Control-Allow-Origin", "*")
        response.headers.add("Access-Control-Allow-Headers", "Content-Type,Authorization")
        response.headers.add("Access-Control-Allow-Methods", "POST,OPTIONS")
        return response, 200

    text, model_name, err_msg = _parse_text_and_model_payload()
    if err_msg:
        response = jsonify({
            "status": "error",
            "message": err_msg
        })
        response.headers.add("Access-Control-Allow-Origin", "*")
        return response, 400
    
    try:
        result = detector_engine.predict(text, model_name=model_name)
        result["prediction"] = result.get("label", "HOAKS")
        result["model"] = result.get("model_name", "Bernoulli Naive Bayes")
        response = jsonify(result)
        response.headers.add("Access-Control-Allow-Origin", "*")
        return response
    except Exception as e:
        security_logger.exception("API_PREDICT_ERROR: %s", e)
        response = jsonify({
            "status": "error",
            "message": "Terjadi kesalahan internal saat memproses prediksi."
        })
        response.headers.add("Access-Control-Allow-Origin", "*")
        return response, 500


@app.route("/upload", methods=["POST"])
@login_required
def upload():
    if "file" not in request.files:
        flash("Tidak ada file yang dipilih.", "danger")
        return redirect(url_for("dataset_view"))

    file = request.files["file"]
    if file.filename == "":
        flash("Nama file kosong.", "danger")
        return redirect(url_for("dataset_view"))

    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        if not filename or not allowed_file(filename):
            flash("Nama file tidak valid.", "danger")
            return redirect(url_for("dataset_view"))
        file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        security_logger.info("FILE_UPLOADED ip=%s user=%s file=%s", _current_client_ip(), session.get("username", "-"), filename)
        flash(f"File '{filename}' berhasil diunggah.", "success")
    else:
        flash("Format file tidak didukung. Gunakan .xlsx, .xls, atau .csv.", "danger")

    return redirect(url_for("dataset_view"))


@app.route("/scrape", methods=["POST"])
@login_required
def scrape():
    source_choice = request.form.get("source", "all")
    limit = request.form.get("limit", "200")

    articles = scrape_valid_news(source_choice=source_choice, limit=limit)
    if not articles:
        flash("Gagal mengambil berita dari portal yang dipilih.", "danger")
        return redirect(url_for("scraper_view"))

    df = pd.DataFrame(articles)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    filename = f"berita_valid_{timestamp}.csv"
    filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    df.to_csv(filepath, index=False, encoding="utf-8")

    latest_path = os.path.join(app.config["UPLOAD_FOLDER"], "berita_valid_terbaru.csv")
    if os.path.exists(latest_path):
        try:
            df_old = pd.read_csv(latest_path)
            df_combined = pd.concat([df_old, df], ignore_index=True)
            if "url" in df_combined.columns:
                df_combined = df_combined.drop_duplicates(subset=["url"], keep="last")
            elif "title" in df_combined.columns:
                df_combined = df_combined.drop_duplicates(subset=["title"], keep="last")
            df_combined["id"] = range(1, len(df_combined) + 1)
            df_combined.to_csv(latest_path, index=False, encoding="utf-8")
            total_latest = len(df_combined)
        except Exception:
            df.to_csv(latest_path, index=False, encoding="utf-8")
            total_latest = len(df)
    else:
        df.to_csv(latest_path, index=False, encoding="utf-8")
        total_latest = len(df)

    flash(
        f"Berhasil men-scrape {len(df)} berita! Tersimpan di '{filename}' dan digabungkan ke 'berita_valid_terbaru.csv' (Total sekarang: {total_latest} berita).",
        "success"
    )
    return redirect(url_for("scraper_view"))


@app.route("/predict", methods=["POST"])
@login_required
def predict():
    input_text = request.form.get("text", "").strip()
    if not input_text:
        flash("Teks berita tidak boleh kosong.", "warning")
        return redirect(url_for("train_view"))

    model_dir = app.config.get("MODEL_DIR", MODEL_DIR)
    model_path = os.path.join(model_dir, "model_bernoulli.pkl")
    tfidf_path = os.path.join(model_dir, "tfidf_vectorizer.pkl")

    if not os.path.exists(model_path) or not os.path.exists(tfidf_path):
        flash("Model belum dilatih. Silakan klik tombol 'Mulai Training Sekarang' terlebih dahulu.", "danger")
        return redirect(url_for("train_view"))

    try:
        with open(model_path, "rb") as f:
            model = pickle.load(f)
        with open(tfidf_path, "rb") as f:
            tfidf = pickle.load(f)

        t_clean = clean_text(input_text)
        t_vec = tfidf.transform([t_clean])
        pred = model.predict(t_vec)[0]
        prob = model.predict_proba(t_vec)[0]

        status = "HOAKS" if pred == 1 else "VALID"
        confidence = round(prob[pred] * 100, 1)

        result_msg = f"Hasil Deteksi: [{status}] dengan Tingkat Keyakinan {confidence}%"
        flash(result_msg, "info")
    except Exception as e:
        flash(f"Gagal melakukan inferensi: {e}", "danger")

    return redirect(url_for("train_view"))


@app.route("/preview/<filename>")
@login_required
def preview_file(filename):
    safe_name = secure_filename(filename)
    filepath = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    if not safe_name or not os.path.isfile(filepath):
        flash("File tidak ditemukan.", "danger")
        return redirect(url_for("dataset_view"))

    try:
        if safe_name.endswith(".csv"):
            df = pd.read_csv(filepath, nrows=10, on_bad_lines="skip")
        else:
            df = pd.read_excel(filepath, nrows=10)

        columns = list(df.columns)
        records = df.to_dict(orient="records")
        return render_template("preview.html", filename=safe_name, columns=columns, rows=records, total_preview=len(df))
    except Exception as e:
        flash(f"Gagal membaca file untuk preview: {e}", "danger")
        return redirect(url_for("dataset_view"))


@app.route("/download/<filename>")
@login_required
def download_file(filename):
    safe_name = secure_filename(filename)
    if not safe_name:
        return ("File tidak ditemukan.", 404)
    return send_from_directory(app.config["UPLOAD_FOLDER"], safe_name, as_attachment=True)


@app.route("/delete/<filename>", methods=["POST"])
@login_required
def delete(filename):
    safe_name = secure_filename(filename)
    path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    if safe_name and os.path.isfile(path):
        os.remove(path)
        security_logger.info("FILE_DELETED ip=%s user=%s file=%s", _current_client_ip(), session.get("username", "-"), safe_name)
        flash(f"File '{safe_name}' berhasil dihapus.", "success")
    else:
        flash("File tidak ditemukan.", "danger")
    return redirect(url_for("dataset_view"))


# -------------------------------------------------------------
# CMS / MANAJEMEN KONTEN MOBILE DINAMIS (TIPS, PANDUAN, TENTANG)
# -------------------------------------------------------------

@app.route("/mobile-content")
@login_required
def mobile_content_view():
    tab = request.args.get("tab", "tips")
    notif_type = request.args.get("type", "all")
    tips = cms_service.get_literacy_tips()
    guide = cms_service.get_guide_data()
    app_info = cms_service.get_app_info()
    notifications = cms_service.get_notifications(filter_type=notif_type)
    model_info = get_model_info()
    sync_status = cms_service.check_supabase_sync_status()
    supabase_cfg = cms_service.get_config()
    return render_template(
        "mobile_content.html",
        active_tab=tab,
        notif_type=notif_type,
        tips=tips,
        guide=guide,
        app_info=app_info,
        notifications=notifications,
        model_info=model_info,
        sync_status=sync_status,
        supabase_cfg=supabase_cfg,
        active_page="mobile_content"
    )


@app.route("/mobile-content/config/save", methods=["POST"])
@login_required
def cms_save_config():
    service_key = request.form.get("service_role_key", "").strip()
    cfg = cms_service.get_config()
    cfg["supabase_service_role_key"] = service_key
    cms_service.save_config(cfg)
    flash("Kunci Supabase Service Role berhasil diperbarui!", "success")
    return redirect(url_for("mobile_content_view", tab=request.args.get("tab", "tips")))


@app.route("/mobile-content/sync-now", methods=["POST"])
@login_required
def cms_sync_now():
    tab = request.args.get("tab", "tips")
    res = cms_service.sync_all_to_supabase()
    if res["success"]:
        flash(f"Sinkronisasi Cloud berhasil! {res['synced_count']} konten diperbarui di Supabase.", "success")
    else:
        err_detail = " | ".join(res["errors"][:2])
        flash(f"Sinkronisasi sebagian ({res['synced_count']} berhasil). Supabase RLS membatasi: {err_detail}", "warning")
    return redirect(url_for("mobile_content_view", tab=tab))


@app.route("/mobile-content/tips/save", methods=["POST"])
@login_required
def cms_save_tip():
    tip_id = request.form.get("id") or None
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    tip_number = request.form.get("tip_number", "Tips").strip()
    icon_name = request.form.get("icon_name", "fact_check").strip()
    icon_bg_hex = request.form.get("icon_bg_hex", "#D1FAE5").strip()
    icon_color_hex = request.form.get("icon_color_hex", "#059669").strip()
    category = request.form.get("category", "Umum").strip()
    try:
        order_index = int(request.form.get("order_index", 1))
    except ValueError:
        order_index = 1
    is_active = request.form.get("is_active") == "on"

    tip_data = {
        "title": title,
        "description": description,
        "tip_number": tip_number,
        "icon_name": icon_name,
        "icon_bg_hex": icon_bg_hex,
        "icon_color_hex": icon_color_hex,
        "category": category,
        "order_index": order_index,
        "is_active": is_active
    }
    success, err = cms_service.save_tip(tip_data, tip_id=tip_id)
    if success:
        flash("Tips Literasi berhasil disimpan dan disinkronkan ke Supabase!", "success")
    else:
        flash(f"Tips tersimpan di dashboard, namun Supabase RLS membatasi write ({err}). Jalankan 4 baris SQL izin di Supabase atau masukkan Service Role Key.", "warning")
    return redirect(url_for("mobile_content_view", tab="tips"))


@app.route("/mobile-content/tips/delete/<tip_id>", methods=["POST"])
@login_required
def cms_delete_tip(tip_id):
    success, err = cms_service.delete_tip(tip_id)
    if success:
        flash("Tips Literasi berhasil dihapus.", "success")
    else:
        flash(f"Tips dihapus dari dashboard lokal, namun Supabase RLS membatasi ({err}).", "warning")
    return redirect(url_for("mobile_content_view", tab="tips"))


@app.route("/mobile-content/tips/toggle/<tip_id>", methods=["POST"])
@login_required
def cms_toggle_tip(tip_id):
    new_status, err = cms_service.toggle_tip_status(tip_id)
    status_str = "diaktifkan" if new_status else "dinonaktifkan"
    flash(f"Tips Literasi berhasil {status_str}.", "info")
    return redirect(url_for("mobile_content_view", tab="tips"))


@app.route("/mobile-content/guide/save-content", methods=["POST"])
@login_required
def cms_save_guide_content():
    quote_text = request.form.get("quote_text", "").strip()
    checklist_title = request.form.get("checklist_title", "Hal yang Perlu Diperhatikan").strip()
    checklist_subtitle = request.form.get("checklist_subtitle", "").strip()
    raw_items = request.form.get("checklist_items", "").strip()
    checklist_items = [line.strip() for line in raw_items.splitlines() if line.strip()]

    success, err = cms_service.save_guide_content(quote_text, checklist_title, checklist_subtitle, checklist_items)
    if success:
        flash("Kutipan & Checklist Panduan berhasil disimpan!", "success")
    else:
        flash(f"Tersimpan di dashboard, namun Supabase RLS membatasi ({err}).", "warning")
    return redirect(url_for("mobile_content_view", tab="guide"))


@app.route("/mobile-content/guide/save-principle", methods=["POST"])
@login_required
def cms_save_guide_principle():
    p_id = request.form.get("id") or None
    step_number = request.form.get("step_number", "1").strip()
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    try:
        order_index = int(request.form.get("order_index", 1))
    except ValueError:
        order_index = 1

    raw_points = request.form.get("sub_points_raw", "").strip()
    sub_points = []
    for line in raw_points.splitlines():
        line = line.strip()
        if line:
            sub_points.append({"icon": "check_circle", "text": line})

    p_data = {
        "step_number": step_number,
        "title": title,
        "description": description,
        "order_index": order_index,
        "sub_points": sub_points
    }
    success, err = cms_service.save_guide_principle(p_data, principle_id=p_id)
    if success:
        flash("Prinsip Panduan berhasil disimpan!", "success")
    else:
        flash(f"Tersimpan di dashboard, namun Supabase RLS membatasi ({err}).", "warning")
    return redirect(url_for("mobile_content_view", tab="guide"))


@app.route("/mobile-content/guide/delete-principle/<p_id>", methods=["POST"])
@login_required
def cms_delete_guide_principle(p_id):
    success, err = cms_service.delete_guide_principle(p_id)
    if success:
        flash("Prinsip Panduan berhasil dihapus.", "success")
    else:
        flash(f"Dihapus dari dashboard, namun Supabase RLS membatasi ({err}).", "warning")
    return redirect(url_for("mobile_content_view", tab="guide"))


@app.route("/mobile-content/about/save", methods=["POST"])
@login_required
def cms_save_app_info():
    tagline = request.form.get("tagline", "").strip()
    header_description = request.form.get("header_description", "").strip()
    about_description = request.form.get("about_description", "").strip()
    disclaimer_text = request.form.get("disclaimer_text", "").strip()
    app_version = request.form.get("app_version", "HoaxCheck v1.0.0").strip()
    
    raw_pills = request.form.get("pills_raw", "").strip()
    pills = [p.strip() for p in raw_pills.split(",") if p.strip()]

    step1_title = request.form.get("step1_title", "Masukkan Teks")
    step1_desc = request.form.get("step1_desc", "")
    step2_title = request.form.get("step2_title", "Analisis Linguistik AI")
    step2_desc = request.form.get("step2_desc", "")
    step3_title = request.form.get("step3_title", "Hasil & Skor Kepercayaan")
    step3_desc = request.form.get("step3_desc", "")

    steps = [
        {"number": "01", "icon": "edit_note", "title": step1_title, "description": step1_desc},
        {"number": "02", "icon": "psychology", "title": step2_title, "description": step2_desc},
        {"number": "03", "icon": "fact_check", "title": step3_title, "description": step3_desc}
    ]

    info_data = {
        "app_name": "HoaxCheck",
        "tagline": tagline,
        "header_description": header_description,
        "about_description": about_description,
        "pills": pills,
        "steps": steps,
        "disclaimer_text": disclaimer_text,
        "app_version": app_version
    }
    success, err = cms_service.save_app_info(info_data)
    if success:
        flash("Informasi Tentang HoaxCheck berhasil disimpan dan disinkronkan ke Supabase!", "success")
    else:
        flash(f"Tersimpan di dashboard, namun Supabase RLS membatasi ({err}).", "warning")
    return redirect(url_for("mobile_content_view", tab="about"))


@app.route("/mobile-content/notifications/save", methods=["POST"])
@login_required
def cms_save_notification():
    notif_id = request.form.get("id") or None
    notif_type = request.args.get("type", "all")
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    tag_label = request.form.get("tag_label", "Info").strip() or "Info"
    time_label = request.form.get("time_label", "Baru saja").strip() or "Baru saja"
    is_unread = request.form.get("is_unread") in ["on", "true", "True", "1", True]

    if not title or not description:
        flash("Judul dan isi pesan notifikasi wajib diisi.", "danger")
        return redirect(url_for("mobile_content_view", tab="notifications", type=notif_type))

    notif_data = {
        "title": title,
        "description": description,
        "tag_label": tag_label,
        "time_label": time_label,
        "is_unread": is_unread
    }
    success, err = cms_service.save_notification(notif_data, notif_id=notif_id)
    if success:
        msg = "Notifikasi berhasil diperbarui di Supabase!" if notif_id else "Siaran notifikasi global berhasil dikirim ke seluruh pengguna!"
        flash(msg, "success")
    else:
        flash(f"Notifikasi tersimpan di dashboard lokal, namun Supabase RLS membatasi write ({err}). Jalankan SQL izin atau masukkan Service Role Key.", "warning")
    return redirect(url_for("mobile_content_view", tab="notifications", type=notif_type))


@app.route("/mobile-content/notifications/delete/<notif_id>", methods=["POST"])
@login_required
def cms_delete_notification(notif_id):
    notif_type = request.args.get("type", "all")
    success, err = cms_service.delete_notification(notif_id)
    if success:
        flash("Notifikasi berhasil dihapus.", "success")
    else:
        flash(f"Notifikasi dihapus dari dashboard lokal, namun Supabase RLS membatasi ({err}).", "warning")
    return redirect(url_for("mobile_content_view", tab="notifications", type=notif_type))


@app.route("/mobile-content/notifications/toggle/<notif_id>", methods=["POST"])
@login_required
def cms_toggle_notification(notif_id):
    notif_type = request.args.get("type", "all")
    new_status, err = cms_service.toggle_notification_unread(notif_id)
    status_str = "belum dibaca" if new_status else "sudah dibaca"
    if err:
        flash(f"Status notifikasi diubah secara lokal menjadi '{status_str}', namun Supabase RLS membatasi ({err}).", "warning")
    else:
        flash(f"Status notifikasi berhasil ditandai sebagai '{status_str}'.", "success")
    return redirect(url_for("mobile_content_view", tab="notifications", type=notif_type))


@app.route("/api/mobile/content", methods=["GET"])
def api_mobile_content():
    tips = cms_service.get_literacy_tips()
    guide = cms_service.get_guide_data()
    app_info = cms_service.get_app_info()

    response = jsonify({
        "status": "success",
        "literacy_tips": tips,
        "guide": guide,
        "app_info": app_info
    })
    response.headers.add("Access-Control-Allow-Origin", "*")
    return response



@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
