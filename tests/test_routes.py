import json


def test_home_page(client):
    # Route / redirects to dataset_view or login
    response = client.get("/", follow_redirects=True)
    assert response.status_code == 200


def test_login_page(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert b"Masuk" in response.data or b"Login" in response.data or b"admin" in response.data.lower()


def test_detector_page(client):
    response = client.get("/detector")
    assert response.status_code == 200
    assert b"Deteksi" in response.data or b"detector" in response.data.lower()


def test_pipeline_page(client):
    response = client.get("/pipeline")
    assert response.status_code == 200


def test_benchmark_page(client):
    response = client.get("/benchmark")
    assert response.status_code == 200


def test_api_predict_valid(client):
    payload = {
        "text": "Pemerintah umumkan program subsidi pupuk bagi petani di Jawa Timur.",
        "model": "bernoulli"
    }
    response = client.post(
        "/api/predict",
        data=json.dumps(payload),
        content_type="application/json"
    )
    assert response.status_code == 200
    data = response.get_json()
    assert "status" in data
    assert data["status"] == "success"
    assert "label" in data


def test_api_predict_empty(client):
    payload = {"text": "", "model": "bernoulli"}
    response = client.post(
        "/api/predict",
        data=json.dumps(payload),
        content_type="application/json"
    )
    data = response.get_json()
    assert data["status"] == "error"
