import pytest
from web.ml_detector import clean_text, detector_engine


def test_clean_text_basic():
    raw = "[HOAKS] Beredar pesan berantai: KLIK LINK INI https://bit.ly/123 !!!"
    cleaned = clean_text(raw)
    assert "[hoaks]" not in cleaned
    assert "https" not in cleaned
    assert "!" not in cleaned
    assert "beredar pesan berantai klik link ini" in cleaned


def test_clean_text_empty():
    assert clean_text("") == ""
    assert clean_text(None) == ""


def test_detector_predict_hoax():
    sample = "Sebarkan segera ke grup WA sebelum dihapus! Bansos cair hari ini juga melalui bit.ly/cair-bansos"
    result = detector_engine.predict(sample, model_name="bernoulli")
    assert result["status"] == "success"
    assert "label" in result
    assert result["label"] in ["HOAKS", "VALID"]
    assert "confidence" in result
    assert "patterns" in result
    assert isinstance(result["patterns"], list)
    assert len(result["patterns"]) > 0


def test_detector_predict_empty():
    result = detector_engine.predict("", model_name="bernoulli")
    assert result["status"] == "error"
    assert "error" in result


def test_detector_simulate_pipeline():
    sample = "Kementerian Kesehatan merilis panduan vaksinasi nasional terbaru."
    res = detector_engine.simulate_pipeline(sample, model_name="bernoulli")
    assert res["status"] == "success"
    assert "step_cleaning" in res
    assert "tokens" in res
    assert "decision" in res
