import io
import json
import os
import pytest
import web.ml_detector as ml_detector_module
from web.ml_detector import clean_text, detector_engine, MODEL_DIR

pytestmark = pytest.mark.unit


def test_unit_clean_text_removes_leakage_urls_html():
    """TC-UNIT-01: Hapus tag kebocoran [HOAKS], URL, HTML, dan tanda baca."""
    raw = "[HOAKS] Cek <b>link</b> https://bit.ly/123 !!!"
    cleaned = clean_text(raw)
    assert "[hoaks]" not in cleaned
    assert "<b>" not in cleaned
    assert "https" not in cleaned
    assert "!" not in cleaned
    assert "cek" in cleaned
    assert "tautan" in cleaned


def test_unit_clean_text_slang_normalization():
    """TC-UNIT-02: Normalisasi kamus slang bahasa Indonesia."""
    raw = "yg tdk dgn wa bansos link krn"
    cleaned = clean_text(raw)
    assert cleaned == "yang tidak dengan whatsapp bantuan sosial tautan karena"


def test_unit_clean_text_empty_and_non_string():
    """TC-UNIT-03: Penanganan input kosong, spasi, dan tipe non-string."""
    for bad in ["", "   ", None, 12345, ["a"]]:
        assert clean_text(bad) == ""


def test_unit_clean_text_parentheses_leakage():
    """TC-UNIT-04: Hapus tag variasi kurung biasa (DISINFORMASI) dan (KLARIFIKASI)."""
    raw = "(DISINFORMASI) Berita uji (KLARIFIKASI) resmi"
    cleaned = clean_text(raw)
    assert "disinformasi" not in cleaned
    assert "klarifikasi" not in cleaned
    assert cleaned == "berita uji resmi"


def test_unit_pattern_forward_chain():
    """TC-UNIT-05: Deteksi pola Ajakan Teruskan Pesan (Forward Chain)."""
    patterns, suspicious = detector_engine.extract_linguistic_patterns(
        "Mohon sebarkan informasi ini ke grup wa keluarga."
    )
    assert "Ajakan Teruskan Pesan (Forward Chain)" in patterns
    assert suspicious is True


def test_unit_pattern_false_urgency():
    """TC-UNIT-06: Deteksi pola Urgensi Palsu (False Urgency)."""
    patterns, suspicious = detector_engine.extract_linguistic_patterns(
        "Klik segera sebelum dihapus, kuota terbatas hari ini juga!"
    )
    assert "Pola Urgensi Palsu (False Urgency)" in patterns
    assert suspicious is True


def test_unit_pattern_phishing_and_punctuation():
    """TC-UNIT-07: Deteksi Domain Phishing dan Tanda Baca Emosional Berlebih."""
    patterns, suspicious = detector_engine.extract_linguistic_patterns(
        "Klaim hadiah via bit.ly/hadiah sekarang juga!!!"
    )
    assert "Domain Tautan Tidak Resmi / Phishing" in patterns
    assert "Tanda Baca Emosional Berlebih" in patterns
    assert suspicious is True


def test_unit_pattern_institution_differentiation():
    """TC-UNIT-08: Diferensiasi Pencatutan Lembaga Resmi vs Atribusi Formal."""
    p_hoax, s_hoax = detector_engine.extract_linguistic_patterns(
        "Kementerian bagi bansos via bit.ly"
    )
    p_valid, s_valid = detector_engine.extract_linguistic_patterns(
        "Kementerian Keuangan rilis siaran pers resmi."
    )
    assert "Pencatutan Nama Lembaga Resmi" in p_hoax
    assert s_hoax is True
    assert "Atribusi Sumber & Lembaga Formal" in p_valid
    assert s_valid is False


def test_unit_pattern_neutral_text():
    """TC-UNIT-09: Teks netral tanpa pola manipulatif maupun kata kunci instansi."""
    patterns, suspicious = detector_engine.extract_linguistic_patterns(
        "Cuaca di kota Bandung pada sore hari ini tampak cerah."
    )
    assert patterns == []
    assert suspicious is False


def test_unit_predict_hoax_with_safeguard(offline_fact_check):
    """TC-UNIT-10: Prediksi teks indikasi hoaks dengan safeguard phishing."""
    sample = "Sebarkan segera ke grup WA sebelum dihapus! Bansos cair hari ini juga melalui bit.ly/cair-bansos"
    res = detector_engine.predict(sample, model_name="bernoulli")
    assert res["status"] == "success"
    assert res["label"] == "HOAKS"
    assert res["confidence"] >= 70.0
    assert res["prob_hoax"] >= 85.0
    assert len(res["patterns"]) > 0


def test_unit_predict_formal_news_structure(offline_fact_check):
    """TC-UNIT-11: Prediksi teks berita formal menghasilkan struktur lengkap dan probabilitas konsisten."""
    sample = "Kementerian Keuangan memastikan penyaluran anggaran APBN melalui Himbara dan Antara News."
    res = detector_engine.predict(sample, model_name="bernoulli")
    assert res["status"] == "success"
    assert res["label"] in ["HOAKS", "VALID"]
    assert round(res["prob_hoax"] + res["prob_valid"], 1) == 100.0
    assert "recommendation_title" in res
    assert "recommendation_text" in res


def test_unit_predict_invalid_inputs():
    """TC-UNIT-12: Validasi input kosong, spasi, dan non-string pada predict()."""
    for bad in ["", "   ", None, 123]:
        res = detector_engine.predict(bad, model_name="bernoulli")
        assert res["status"] == "error"
        assert "error" in res


def test_unit_predict_model_labels_and_fallback(offline_fact_check):
    """TC-UNIT-13: Pemilihan label model alternatif & fallback aman model tidak dikenal."""
    expected_labels = {
        "svm": "Support Vector Machine (Linear)",
        "multinomial": "Multinomial Naive Bayes",
        "knn": "K-Nearest Neighbors (Cosine)",
        "unknown_model": "Bernoulli Naive Bayes (NLP)",
    }
    for key, expected_label in expected_labels.items():
        res = detector_engine.predict("Pemerintah menyalurkan subsidi energi tepat sasaran.", model_name=key)
        assert res["status"] == "success"
        assert res["model_name"] == expected_label


def test_unit_simulate_pipeline_full_structure():
    """TC-UNIT-14: Simulasi pipeline 6 tahap mengembalikan struktur metrik lengkap."""
    sample = "Kementerian Kesehatan merilis panduan vaksinasi nasional terbaru."
    res = detector_engine.simulate_pipeline(sample, model_name="bernoulli")
    assert res["status"] == "success"
    assert res["decision"] in ["HOAKS", "VALID"]
    assert len(res["tokens"]) > 0
    assert round(res["prob_hoax"] + res["prob_valid"], 1) == 100.0
    for key in ["step_leakage", "step_urls", "step_cleaning", "vocab_matches", "patterns"]:
        assert key in res


def test_unit_simulate_pipeline_leakage_and_urls():
    """TC-UNIT-15: Deteksi kebocoran label & penghapusan URL HTML pada simulate_pipeline."""
    sample = "[HOAKS] Klik https://contoh.id <b>sekarang</b> info palsu"
    res = detector_engine.simulate_pipeline(sample, model_name="bernoulli")
    assert res["status"] == "success"
    assert any("HOAKS" in t.upper() for t in res["step_leakage"]["detected"])
    assert "https://contoh.id" in res["step_urls"]["detected_urls"]
    assert "<b>" in res["step_urls"]["detected_html"]
    assert "https" not in res["step_cleaning"]["cleaned_text"]


def test_unit_simulate_pipeline_invalid_inputs():
    """TC-UNIT-16: Penanganan input kosong dan non-string pada simulate_pipeline."""
    for bad in ["", "   ", None, ["a"]]:
        res = detector_engine.simulate_pipeline(bad, model_name="bernoulli")
        assert res["status"] == "error"
        assert "error" in res


def test_unit_simulate_pipeline_vocab_sorted():
    """TC-UNIT-17: Pengurutan vocab_matches berdasarkan bobot absolut terbesar."""
    res = detector_engine.simulate_pipeline(
        "Bantuan sosial pemerintah pusat resmi disalurkan ke masyarakat.",
        model_name="bernoulli",
    )
    weights = [abs(item["weight"]) for item in res["vocab_matches"]]
    assert weights == sorted(weights, reverse=True)


def test_unit_model_artifacts_and_metadata_valid():
    """TC-UNIT-18: Validasi artefak model aktif .pkl dan model_metadata.json."""
    assert detector_engine.is_trained is True
    assert detector_engine.vocab_size > 0
    meta_path = os.path.join(MODEL_DIR, "model_metadata.json")
    assert os.path.exists(meta_path)
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["algorithm"] == "Bernoulli Naive Bayes"
    assert meta["accuracy"] > 0
    assert meta["f1_score"] > 0


def test_unit_fact_check_disabled_without_key(monkeypatch):
    """TC-UNIT-19: Fact Check mengembalikan status disabled saat API key kosong."""
    monkeypatch.setattr(ml_detector_module, "GOOGLE_FACT_CHECK_API_KEY", "")
    res = detector_engine.check_google_fact_check("Klaim bantuan sosial cair besok")
    assert res == {"status": "disabled", "claims": []}


def test_unit_fact_check_skipped_short_query(monkeypatch):
    """TC-UNIT-20: Fact Check mengembalikan status skipped saat query bersih < 5 karakter."""
    monkeypatch.setattr(ml_detector_module, "GOOGLE_FACT_CHECK_API_KEY", "dummy-key")
    res = detector_engine.check_google_fact_check("abc")
    assert res == {"status": "skipped", "claims": []}


def test_unit_fact_check_found_overrides_to_hoax(monkeypatch):
    """TC-UNIT-21: Fact Check ditemukan dengan rating Salah memicu override label HOAKS pada predict()."""
    monkeypatch.setattr(ml_detector_module, "GOOGLE_FACT_CHECK_API_KEY", "dummy-key")
    payload = json.dumps({
        "claims": [{
            "text": "Klaim uji cek fakta",
            "claimReview": [{
                "textualRating": "Salah",
                "publisher": {"name": "Mafindo"},
                "url": "https://turnbackhoax.id/uji",
            }],
        }]
    }).encode("utf-8")

    class DummyResp:
        def read(self):
            return payload
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    monkeypatch.setattr(ml_detector_module.urllib.request, "urlopen", lambda *a, **kw: DummyResp())
    res = detector_engine.predict("Klaim uji cek fakta resmi.", model_name="bernoulli")
    assert res["fact_check"]["status"] == "found"
    assert res["label"] == "HOAKS"
    assert res["prob_hoax"] >= 98.0
    assert "Terverifikasi Hoaks (Google Fact Check)" in res["patterns"]


def test_unit_fact_check_network_error(monkeypatch):
    """TC-UNIT-22: Fact Check menangani exception jaringan/timeout secara aman."""
    monkeypatch.setattr(ml_detector_module, "GOOGLE_FACT_CHECK_API_KEY", "dummy-key")

    def raise_timeout(*args, **kwargs):
        raise TimeoutError("network timeout")

    monkeypatch.setattr(ml_detector_module.urllib.request, "urlopen", raise_timeout)
    res = detector_engine.check_google_fact_check("Klaim berita nasional yang cukup panjang")
    assert res == {"status": "error", "claims": []}
