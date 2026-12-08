import json
import pytest
import web.cms_service as cms_service

pytestmark = pytest.mark.unit


def test_unit_cms_save_and_update_tip(isolated_cms):
    """TC-UNIT-28: Insert dan Update Tips Literasi pada penyimpanan lokal terisolasi."""
    cms_service.save_tip({"title": "Cek Fakta", "description": "Verifikasi sumber", "tip_number": "Tips #1", "order_index": 1, "is_active": True})
    tips = cms_service.get_literacy_tips()
    assert len(tips) == 1
    tip_id = tips[0]["id"]

    cms_service.save_tip({"title": "Cek Fakta Terkini", "description": "Update deskripsi"}, tip_id=tip_id)
    updated_tips = cms_service.get_literacy_tips()
    assert len(updated_tips) == 1
    assert updated_tips[0]["title"] == "Cek Fakta Terkini"


def test_unit_cms_toggle_and_delete_tip(isolated_cms):
    """TC-UNIT-29: Toggle status aktif dan hapus Tips Literasi."""
    cms_service.save_tip({"title": "Tip Toggle", "description": "Uji", "is_active": True})
    tip_id = cms_service.get_literacy_tips()[0]["id"]

    new_status, _ = cms_service.toggle_tip_status(tip_id)
    assert new_status is False
    assert cms_service.get_literacy_tips()[0]["is_active"] is False

    cms_service.delete_tip(tip_id)
    assert cms_service.get_literacy_tips() == []


def test_unit_cms_save_guide_content(isolated_cms):
    """TC-UNIT-30: Simpan dan baca ulang kutipan serta checklist panduan literasi."""
    cms_service.save_guide_content(
        quote_text="Uji kutipan redaksi.",
        checklist_title="Checklist Uji",
        checklist_subtitle="Subjudul Uji",
        checklist_items=["Item 1", "Item 2", "Item 3"],
    )
    guide = cms_service.get_guide_data()
    assert guide["content"]["quote_text"] == "Uji kutipan redaksi."
    assert guide["content"]["checklist_items"] == ["Item 1", "Item 2", "Item 3"]


def test_unit_cms_guide_principle_crud(isolated_cms):
    """TC-UNIT-31: Tambah, ubah, dan hapus prinsip panduan verifikasi."""
    cms_service.save_guide_principle({
        "step_number": "1",
        "title": "Prinsip Verifikasi",
        "description": "Deskripsi awal",
        "order_index": 1,
        "sub_points": [{"icon": "check_circle", "text": "Poin A"}],
    })
    principles = cms_service.get_guide_data()["principles"]
    assert len(principles) == 1
    p_id = principles[0]["id"]

    cms_service.save_guide_principle({"title": "Prinsip Verifikasi Revisit"}, principle_id=p_id)
    assert cms_service.get_guide_data()["principles"][0]["title"] == "Prinsip Verifikasi Revisit"

    cms_service.delete_guide_principle(p_id)
    assert cms_service.get_guide_data()["principles"] == []


def test_unit_cms_save_and_get_app_info(isolated_cms):
    """TC-UNIT-32: Simpan dan baca metadata Tentang HoaxCheck (app_info)."""
    cms_service.save_app_info({
        "app_name": "HoaxCheck",
        "tagline": "Verifikasi Cerdas",
        "app_version": "HoaxCheck v2.0.0",
        "pills": ["Cepat", "Akurat"],
    })
    info = cms_service.get_app_info()
    assert info["tagline"] == "Verifikasi Cerdas"
    assert info["app_version"] == "HoaxCheck v2.0.0"


def test_unit_cms_notifications_save_and_filter(isolated_cms):
    """TC-UNIT-33: Simpan notifikasi offline (sync_pending) dan filter all/broadcast/personal."""
    cms_service.save_notification({"title": "Siaran Global", "description": "Pesan global", "is_unread": True})
    data = json.loads(isolated_cms.read_text(encoding="utf-8"))
    data["notifications"].append({
        "id": "notif-personal-1",
        "user_id": "user-123",
        "title": "Notif Personal",
        "description": "Pesan personal",
        "is_unread": True,
        "created_at": "2026-12-08T10:00:00+00:00",
    })
    isolated_cms.write_text(json.dumps(data), encoding="utf-8")

    all_n = cms_service.get_notifications("all")
    bc_n = cms_service.get_notifications("broadcast")
    ps_n = cms_service.get_notifications("personal")

    assert len(all_n) == 2
    assert len(bc_n) == 1 and bc_n[0]["title"] == "Siaran Global"
    assert bc_n[0]["sync_pending"] is True
    assert len(ps_n) == 1 and ps_n[0]["title"] == "Notif Personal"


def test_unit_cms_notifications_toggle_and_delete(isolated_cms):
    """TC-UNIT-34: Toggle status baca dan hapus notifikasi."""
    cms_service.save_notification({"title": "Uji Toggle", "description": "Isi", "is_unread": True})
    notif_id = cms_service.get_notifications("all")[0]["id"]

    new_status, _ = cms_service.toggle_notification_unread(notif_id)
    assert new_status is False
    assert cms_service.get_notifications("all")[0]["is_unread"] is False

    cms_service.delete_notification(notif_id)
    assert cms_service.get_notifications("all") == []


def test_unit_cms_check_supabase_sync_status_modes(isolated_cms, monkeypatch):
    """TC-UNIT-35: Deteksi status koneksi Supabase (service_role, rls_blocked, connected, error)."""
    # 1. Service role
    cfg = cms_service.get_config()
    cfg["supabase_service_role_key"] = "service-secret"
    cms_service.save_config(cfg)
    assert cms_service.check_supabase_sync_status()["type"] == "service_role"

    # Reset to anon mode
    cfg["supabase_service_role_key"] = ""
    cms_service.save_config(cfg)

    # 2. RLS blocked
    def mock_rls(endpoint, method="GET", payload=None):
        if method == "POST":
            return None, "HTTP 401: new row violates row-level security policy"
        return [], None

    monkeypatch.setattr(cms_service, "_call_supabase", mock_rls)
    assert cms_service.check_supabase_sync_status()["status"] == "rls_blocked"

    # 3. Connected anon
    monkeypatch.setattr(cms_service, "_call_supabase", lambda ep, method="GET", payload=None: ([], None))
    st_ok = cms_service.check_supabase_sync_status()
    assert st_ok["status"] == "connected" and st_ok["type"] == "anon"

    # 4. Connection error
    monkeypatch.setattr(cms_service, "_call_supabase", lambda ep, method="GET", payload=None: (None, "Timeout"))
    assert cms_service.check_supabase_sync_status()["status"] == "error"


def test_unit_cms_sync_all_to_supabase(isolated_cms, monkeypatch):
    """TC-UNIT-36: Sinkronisasi batch sync_all_to_supabase memperbarui flag sync_pending."""
    cms_service.save_tip({"title": "Tip Sync", "description": "Isi", "is_active": True})
    cms_service.save_notification({"title": "Notif Sync", "description": "Isi", "is_unread": True})

    monkeypatch.setattr(cms_service, "_call_supabase", lambda *args, **kwargs: ([], None))
    res = cms_service.sync_all_to_supabase()
    assert res["success"] is True
    assert res["synced_count"] >= 2
    assert res["errors"] == []
    saved = json.loads(isolated_cms.read_text(encoding="utf-8"))
    assert saved["notifications"][0]["sync_pending"] is False
