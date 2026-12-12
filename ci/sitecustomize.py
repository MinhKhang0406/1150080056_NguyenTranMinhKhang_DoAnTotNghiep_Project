"""
ci/sitecustomize.py — cho các script dùng được Earth Engine trong GitHub Actions bằng SERVICE ACCOUNT (không cần trình duyệt)
================================================================================================================================
Các script 04/10/22 gọi `ee.Initialize(project=...)` (dùng thông tin đăng nhập cá nhân đã `earthengine authenticate` trên máy bạn).
Trên máy chủ CI không có trình duyệt để đăng nhập, nên: tạo service account → đưa khoá JSON vào GitHub secret GEE_SERVICE_ACCOUNT_KEY.
Python tự nạp file tên `sitecustomize.py` nếu thư mục chứa nó nằm trong PYTHONPATH, nên chỉ cần `PYTHONPATH=ci` khi chạy run_all.py
(workflow weekly-update.yml đã đặt sẵn) — KHÔNG phải sửa script nào.

Hành vi: nếu có biến môi trường GEE_SERVICE_ACCOUNT_KEY (nội dung file JSON, hoặc JSON mã hoá base64), bọc `ee.Initialize` để mặc định
dùng service account đó (và dùng project_id trong khoá nếu script không truyền project). Gọi `ee.Initialize(credentials=...)` tường minh
thì giữ nguyên. Không có biến môi trường -> không làm gì (chạy trên máy bạn như cũ).

Bảo mật: không bao giờ in nội dung khoá; chỉ in email service account (không phải bí mật) khi nạp thành công nếu đặt GEE_CI_VERBOSE=1.
"""
import base64
import json
import os
import sys


def _load_key(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    candidates = [raw]
    try:
        candidates.append(base64.b64decode(raw, validate=True).decode("utf-8"))
    except Exception:  # noqa: BLE001 — không phải base64: bỏ qua
        pass
    for text in candidates:
        try:
            info = json.loads(text)
        except ValueError:
            continue
        if isinstance(info, dict) and info.get("client_email") and info.get("private_key"):
            return text, info
    raise ValueError("GEE_SERVICE_ACCOUNT_KEY không phải khoá JSON của service account (hoặc base64 của nó)")


def _patch():
    raw = os.environ.get("GEE_SERVICE_ACCOUNT_KEY")
    if not raw:
        return
    try:
        key_text, info = _load_key(raw)
        import ee  # chỉ nạp khi có khoá, để các tiến trình Python khác (pip...) không bị chậm

        creds = ee.ServiceAccountCredentials(info["client_email"], key_data=key_text)
        original = ee.Initialize

        def initialize(credentials="persistent", *args, **kwargs):
            if credentials == "persistent" or credentials is None:  # mặc định của ee.Initialize: dùng đăng nhập cá nhân -> thay bằng service account
                credentials = creds
                if not kwargs.get("project") and not args and info.get("project_id"):
                    kwargs["project"] = info["project_id"]
            return original(credentials, *args, **kwargs)

        ee.Initialize = initialize
        if os.environ.get("GEE_CI_VERBOSE") == "1":
            print(f"[sitecustomize] Earth Engine: dùng service account {info['client_email']}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001 — Python nuốt lỗi của sitecustomize, nên báo rõ ràng ra stderr
        print(f"[sitecustomize] ⚠️ không cấu hình được service account Earth Engine: {type(e).__name__}: {e}", file=sys.stderr)


_patch()
