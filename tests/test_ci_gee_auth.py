"""ci/sitecustomize.py — bọc ee.Initialize để dùng service account trên CI (không cần mạng: dùng ee giả + khoá RSA dùng một lần)."""
import base64
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

SC = Path(__file__).resolve().parents[1] / "ci" / "sitecustomize.py"


def _fake_key(project="my-gee-project"):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    return {"type": "service_account", "project_id": project, "private_key_id": "abc", "private_key": pem,
            "client_email": f"ci@{project}.iam.gserviceaccount.com", "client_id": "1", "token_uri": "https://oauth2.googleapis.com/token"}


def _load(monkeypatch, env_value):
    calls = []
    fake = types.ModuleType("ee")
    fake.ServiceAccountCredentials = lambda email, key_data=None, key_file=None: ("CREDS", email, bool(key_data))
    fake.Initialize = lambda credentials="persistent", *a, **kw: calls.append((credentials, a, kw))
    monkeypatch.setitem(sys.modules, "ee", fake)
    if env_value is None:
        monkeypatch.delenv("GEE_SERVICE_ACCOUNT_KEY", raising=False)
    else:
        monkeypatch.setenv("GEE_SERVICE_ACCOUNT_KEY", env_value)
    spec = importlib.util.spec_from_file_location("sitecustomize_under_test", SC)
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    return fake, calls


def test_khong_co_bien_moi_truong_thi_khong_dong_cham(monkeypatch):
    fake, calls = _load(monkeypatch, None)
    original = fake.Initialize
    assert fake.Initialize is original
    fake.Initialize(project="x")
    assert calls == [("persistent", (), {"project": "x"})]


@pytest.mark.parametrize("encode", [False, True])
def test_dung_service_account_mac_dinh(monkeypatch, encode):
    info = _fake_key()
    raw = json.dumps(info)
    fake, calls = _load(monkeypatch, base64.b64encode(raw.encode()).decode() if encode else raw)
    fake.Initialize(project="proj-tu-script")
    cred, args, kw = calls[-1]
    assert cred[0] == "CREDS" and cred[1] == info["client_email"] and cred[2] is True      # key_data được truyền vào
    assert kw == {"project": "proj-tu-script"}                                             # project do script truyền được giữ nguyên


def test_thieu_project_thi_lay_tu_khoa(monkeypatch):
    fake, calls = _load(monkeypatch, json.dumps(_fake_key("proj-trong-khoa")))
    fake.Initialize()
    assert calls[-1][2] == {"project": "proj-trong-khoa"}


def test_credentials_tuong_minh_duoc_giu_nguyen(monkeypatch):
    fake, calls = _load(monkeypatch, json.dumps(_fake_key()))
    fake.Initialize(credentials="TU_TAY", project="p")
    assert calls[-1][0] == "TU_TAY"


def test_khoa_hong_khong_lam_sap_va_khong_lo_noi_dung(monkeypatch, capsys):
    fake, calls = _load(monkeypatch, "{không phải json: SECRET_PHRASE_123")
    err = capsys.readouterr().err
    assert "không cấu hình được" in err and "SECRET_PHRASE_123" not in err
    fake.Initialize(project="x")                                                           # vẫn gọi được hàm gốc
    assert calls[-1][0] == "persistent"


def test_khoa_that_duoc_ee_that_chap_nhan():
    """Dùng thư viện earthengine-api THẬT: ServiceAccountCredentials(key_data=...) phải dựng được thông tin đăng nhập từ khoá (không gọi mạng)."""
    ee = pytest.importorskip("ee")
    info = _fake_key()
    creds = ee.ServiceAccountCredentials(info["client_email"], key_data=json.dumps(info))
    assert creds.service_account_email == info["client_email"]
