import json
import pandas as pd
import pytest
import web.app as app_module

pytestmark = pytest.mark.unit


def test_unit_allowed_file_extensions():
    """TC-UNIT-23: Validasi ekstensi file dataset yang diizinkan vs ditolak."""
    for ok_name in ["data.csv", "DATA.XLSX", "uji.xls"]:
        assert app_module.allowed_file(ok_name) is True
    for bad_name in ["a.txt", "run.py", "noext", "script.exe", ""]:
        assert app_module.allowed_file(bad_name) is False


def test_unit_app_clean_text():
    """TC-UNIT-24: Fungsi app.clean_text membersihkan tag, URL, HTML, angka & spasi berlebih."""
    raw = "[KLARIFIKASI] <p>Info 2026</p> https://x.id   resmi"
    assert app_module.clean_text(raw) == "info resmi"
    assert app_module.clean_text(None) == ""
    assert app_module.clean_text(999) == ""


def test_unit_extract_text_series_variants():
    """TC-UNIT-25: Ekstraksi teks dari berbagai skema kolom DataFrame dataset."""
    df_te = pd.DataFrame({"title": ["Judul"], "excerpt": ["Ringkasan"]})
    assert list(app_module.extract_text_series(df_te)) == ["judul ringkasan"]

    df_tc = pd.DataFrame({"title": ["Judul"], "content": ["Isi berita"]})
    assert list(app_module.extract_text_series(df_tc)) == ["judul isi berita"]

    df_nar = pd.DataFrame({"narasi": ["Klaim beredar"]})
    assert list(app_module.extract_text_series(df_nar)) == ["klaim beredar"]

    df_custom = pd.DataFrame({"kolom_custom": ["Teks bebas"]})
    assert list(app_module.extract_text_series(df_custom)) == ["teks bebas"]


def test_unit_get_file_info(tmp_path):
    """TC-UNIT-26: Kalkulasi metadata ukuran, jumlah baris CSV, dan label Excel."""
    csv_path = tmp_path / "sample.csv"
    csv_path.write_text("title,label\nA,valid\nB,hoax\nC,valid\n", encoding="utf-8")
    xlsx_path = tmp_path / "sample.xlsx"
    xlsx_path.write_bytes(b"PK\x03\x04dummy")

    csv_info = app_module.get_file_info(str(csv_path))
    xlsx_info = app_module.get_file_info(str(xlsx_path))

    assert csv_info["name"] == "sample.csv"
    assert csv_info["rows"] == 3
    assert csv_info["size"] >= 0
    assert xlsx_info["name"] == "sample.xlsx"
    assert xlsx_info["rows"] == "Excel"


def test_unit_parse_text_and_model_payload():
    """TC-UNIT-27: Validasi parser payload JSON/form untuk API inference."""
    flask_app = app_module.app

    with flask_app.test_request_context("/api/predict", method="POST", json={"text": "  Berita resmi  "}):
        text, model, err = app_module._parse_text_and_model_payload()
        assert text == "Berita resmi"
        assert model == "bernoulli"
        assert err is None

    with flask_app.test_request_context("/api/predict", method="POST", json={"text": "Uji", "model": "svm"}):
        text, model, err = app_module._parse_text_and_model_payload()
        assert text == "Uji"
        assert model == "svm"
        assert err is None

    for bad_payload in [{"text": 123}, {"text": ["a"]}, {"text": ""}, {"text": "   "}]:
        with flask_app.test_request_context("/api/predict", method="POST", json=bad_payload):
            text, model, err = app_module._parse_text_and_model_payload()
            assert text is None
            assert err is not None
