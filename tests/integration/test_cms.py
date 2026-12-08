import pytest
import web.cms_service as cms_service

pytestmark = pytest.mark.integration


def test_cms_full_routes_and_mobile_api_integration(logged_in_client, isolated_cms):
    """TC-INT-21: Integrasi seluruh route CRUD CMS (/mobile-content/*) & sinkronisasi ke /api/mobile/content."""
    # 1. Config & Sync Now
    r_cfg = logged_in_client.post(
        "/mobile-content/config/save?tab=tips",
        data={"service_role_key": "dummy-service-key"},
        follow_redirects=True,
    )
    assert r_cfg.status_code == 200
    assert cms_service.get_config()["supabase_service_role_key"] == "dummy-service-key"

    r_sync = logged_in_client.post("/mobile-content/sync-now?tab=tips", follow_redirects=True)
    assert r_sync.status_code == 200

    # 2. Tips Save, Toggle, Delete
    r_tip = logged_in_client.post(
        "/mobile-content/tips/save",
        data={
            "title": "Periksa Domain Situs",
            "description": "Pastikan berita berasal dari media terverifikasi.",
            "category": "Verifikasi",
            "icon_name": "shield",
            "order_index": "1",
            "is_active": "on",
        },
        follow_redirects=True,
    )
    assert r_tip.status_code == 200
    tips = cms_service.get_literacy_tips()
    assert len(tips) == 1
    tip_id = tips[0]["id"]

    # 3. Guide Content & Principle
    r_gc = logged_in_client.post(
        "/mobile-content/guide/save-content",
        data={
            "quote_text": "Saring sebelum sharing terupdate.",
            "checklist_title": "Checklist Cek Fakta",
            "checklist_subtitle": "3 Langkah",
            "checklist_items": "Cek sumber\nCek tanggal",
        },
        follow_redirects=True,
    )
    assert r_gc.status_code == 200

    r_gp = logged_in_client.post(
        "/mobile-content/guide/save-principle",
        data={
            "step_number": "1",
            "title": "Verifikasi Sumber Primer",
            "description": "Hubungi instansi resmi.",
            "order_index": "1",
            "sub_points_raw": "Cek situs resmi\nBandingkan media",
        },
        follow_redirects=True,
    )
    assert r_gp.status_code == 200
    principles = cms_service.get_guide_data()["principles"]
    assert len(principles) == 1
    p_id = principles[0]["id"]

    # 4. App Info
    r_about = logged_in_client.post(
        "/mobile-content/about/save",
        data={
            "tagline": "Cek Hoaks Cepat",
            "header_description": "Deskripsi pembuka.",
            "about_description": "Tentang aplikasi.",
            "disclaimer_text": "Alat bantu awal.",
            "app_version": "HoaxCheck v1.2.0",
            "pills_raw": "Cepat, Akurat",
        },
        follow_redirects=True,
    )
    assert r_about.status_code == 200

    # 5. Notifications (valid + missing title + toggle + delete)
    r_n_bad = logged_in_client.post(
        "/mobile-content/notifications/save",
        data={"title": "", "description": "Tanpa judul"},
        follow_redirects=True,
    )
    assert b"Judul dan isi pesan notifikasi wajib diisi" in r_n_bad.data

    r_n_ok = logged_in_client.post(
        "/mobile-content/notifications/save",
        data={
            "title": "Update Model Baru",
            "description": "Akurasi model ditingkatkan.",
            "tag_label": "Update",
            "time_label": "Baru saja",
            "is_unread": "on",
        },
        follow_redirects=True,
    )
    assert r_n_ok.status_code == 200
    n_id = cms_service.get_notifications()[0]["id"]
    logged_in_client.post(f"/mobile-content/notifications/toggle/{n_id}", follow_redirects=True)
    assert cms_service.get_notifications()[0]["is_unread"] is False
    logged_in_client.post(f"/mobile-content/notifications/delete/{n_id}", follow_redirects=True)
    assert cms_service.get_notifications() == []

    # 6. Verify public API reflects CMS updates
    api_resp = logged_in_client.get("/api/mobile/content")
    assert api_resp.status_code == 200
    assert api_resp.headers.get("Access-Control-Allow-Origin") == "*"
    data = api_resp.get_json()
    assert data["status"] == "success"
    assert data["literacy_tips"][0]["title"] == "Periksa Domain Situs"
    assert data["guide"]["content"]["quote_text"] == "Saring sebelum sharing terupdate."
    assert data["app_info"]["app_version"] == "HoaxCheck v1.2.0"

    # Cleanup tip & principle via route
    logged_in_client.post(f"/mobile-content/tips/toggle/{tip_id}", follow_redirects=True)
    assert cms_service.get_literacy_tips()[0]["is_active"] is False
    logged_in_client.post(f"/mobile-content/tips/delete/{tip_id}", follow_redirects=True)
    assert cms_service.get_literacy_tips() == []
    logged_in_client.post(f"/mobile-content/guide/delete-principle/{p_id}", follow_redirects=True)
    assert cms_service.get_guide_data()["principles"] == []
