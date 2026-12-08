import io
import pytest
import web.app as app_module

pytestmark = pytest.mark.integration


def test_login_valid_credentials(client):
    """TC-INT-01: Login dengan kredensial admin valid berhasil masuk ke /dataset."""
    resp = client.post(
        "/login",
        data={"username": app_module.ADMIN_USERNAME, "password": app_module.ADMIN_PASSWORD},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/dataset" in resp.headers["Location"]
    with client.session_transaction() as sess:
        assert sess.get("logged_in") is True


def test_login_invalid_credentials(client):
    """TC-INT-02: Login dengan password salah ditolak."""
    resp = client.post(
        "/login",
        data={"username": "admin", "password": "wrong-password"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Username atau password salah" in resp.data
    with client.session_transaction() as sess:
        assert not sess.get("logged_in")


def test_logout_clears_session(logged_in_client):
    """TC-INT-03: Logout membersihkan session dan redirect ke /login."""
    resp = logged_in_client.get("/logout", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]
    with logged_in_client.session_transaction() as sess:
        assert not sess.get("logged_in")


def test_dataset_view_authenticated(logged_in_client, isolated_uploads):
    """TC-INT-06: Halaman /dataset dapat diakses setelah login dan menampilkan daftar file."""
    (isolated_uploads / "sample.csv").write_text("title,label\nBerita A,valid\n", encoding="utf-8")
    resp = logged_in_client.get("/dataset")
    assert resp.status_code == 200
    assert b"sample.csv" in resp.data
    assert b"Sampel Siap Latih" in resp.data


def test_upload_valid_csv(logged_in_client, isolated_uploads):
    """TC-INT-07: Upload file .csv valid tersimpan di folder uploads."""
    data = {"file": (io.BytesIO(b"title,label\nBerita Uji,valid\n"), "uji_valid.csv")}
    resp = logged_in_client.post("/upload", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200
    assert (isolated_uploads / "uji_valid.csv").exists()
    assert b"berhasil diunggah" in resp.data


def test_upload_invalid_extension_and_empty(logged_in_client, isolated_uploads):
    """TC-INT-08: Upload selain .csv/.xls/.xlsx atau nama file kosong ditolak."""
    bad_ext = {"file": (io.BytesIO(b"plain text"), "catatan.txt")}
    r1 = logged_in_client.post("/upload", data=bad_ext, content_type="multipart/form-data", follow_redirects=True)
    assert r1.status_code == 200
    assert not (isolated_uploads / "catatan.txt").exists()
    assert b"Format file tidak didukung" in r1.data

    empty_name = {"file": (io.BytesIO(b""), "")}
    r2 = logged_in_client.post("/upload", data=empty_name, content_type="multipart/form-data", follow_redirects=True)
    assert r2.status_code == 200
    assert b"Nama file kosong" in r2.data


def test_preview_download_and_delete_csv(logged_in_client, isolated_uploads):
    """TC-INT-09: Pratinjau, unduh attachment, dan hapus file dataset CSV."""
    target = isolated_uploads / "dataset_crud_uji.csv"
    target.write_text("title,label\nJudul Satu,valid\n", encoding="utf-8")

    r_prev = logged_in_client.get("/preview/dataset_crud_uji.csv")
    assert r_prev.status_code == 200
    assert b"Judul Satu" in r_prev.data

    r_dl = logged_in_client.get("/download/dataset_crud_uji.csv")
    assert r_dl.status_code == 200
    assert "attachment" in r_dl.headers.get("Content-Disposition", "")
    assert b"Judul Satu" in r_dl.data
    r_dl.close()

    r_del = logged_in_client.post("/delete/dataset_crud_uji.csv", follow_redirects=True)
    assert r_del.status_code == 200
    assert not target.exists()
    assert b"berhasil dihapus" in r_del.data
