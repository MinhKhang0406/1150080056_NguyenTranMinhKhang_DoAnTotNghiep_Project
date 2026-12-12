"""run_all.py — lập kế hoạch bước chạy, bỏ qua khi "không có gì mới", thử lại, dừng khi lỗi, che bí mật. Không cần GEE/CSDL."""
import json
import os
import sys

import pytest

import run_all as ra


# ------------------------------------------------------------------------------------------------ plan_stages
def test_plan_update_mac_dinh():
    ids, skipped = ra.plan_stages("update")
    assert ids == ["04g", "22", "10", "10b", "23", "09", "16", "24"] and skipped == {}
    assert ids.index("22") < ids.index("10")        # đối chiếu dự báo CŨ trước khi sinh dự báo mới
    assert ids.index("10b") < ids.index("23") < ids.index("24")


def test_plan_offline_va_no_db():
    ids, skipped = ra.plan_stages("update", offline=True, no_db=True)
    assert ids == ["22", "10b", "23"]
    assert skipped["04g"].startswith("--offline") and skipped["10"].startswith("--offline") and skipped["24"] == "--no_db"
    assert "22" in ids                                # 22 chạy được không cần GEE (với --no_fetch)


def test_plan_with_urban_chen_dung_cho():
    ids, _ = ra.plan_stages("update", with_urban=True)
    assert ids.index("17") == ids.index("10b") + 1 and ids.index("21") == ids.index("16") + 1


def test_plan_only_skip_from_to():
    assert ra.plan_stages("update", only=["23", "22"])[0] == ["22", "23"]                      # đúng thứ tự của chế độ, không theo thứ tự gõ
    assert ra.plan_stages("update", only=["10b", "05"])[0] == ["05", "10b"]                    # có bước ngoài chế độ -> theo thứ tự đầy đủ
    assert ra.plan_stages("update", skip=["10"])[1] == {"10": "--skip"}
    assert ra.plan_stages("update", from_id="10b", to_id="23")[0] == ["10b", "23"]
    full, _ = ra.plan_stages("full")
    assert full[0] == "04g" and full[-1] == "24" and full.index("10") < full.index("22")       # full: lưới phải có trước khi kiểm chứng
    assert ra.plan_stages("exports")[0] == ["09", "16", "21", "24"]


@pytest.mark.parametrize("kw", [dict(only=["99"]), dict(skip=["zz"]), dict(from_id="05"), dict(to_id="05")])
def test_plan_bao_loi_id_la_hoac_ngoai_che_do(kw):
    with pytest.raises(ValueError):
        ra.plan_stages("update", **kw)


def test_moi_buoc_trong_thu_tu_deu_co_dinh_nghia_va_script_ton_tai():
    for mode, ids in ra.ORDER.items():
        for i in ids:
            assert i in ra.STAGES, f"{mode}: thiếu định nghĩa bước {i}"
    for i in set(ra.STAGES):
        assert (ra.SCRIPTS_DIR / ra.STAGES[i].script).exists(), f"bước {i}: không thấy {ra.STAGES[i].script}"
    assert set(ra.EXPORT_IDS) <= set(ra.STAGES)


# ------------------------------------------------------------------------------------------------ đọc cache / dấu vân tay
def _dates_csv(path, rows):
    import csv
    with open(path / ra.LST_DATES_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "t_utc_ms", "n_valid", "n_frame", "status", "msg"])
        w.writerows(rows)


def test_latest_valid_date(tmp_path):
    assert ra.latest_valid_date(tmp_path) is None
    _dates_csv(tmp_path, [("2026-10-01", 0, 50, 100, "ok", ""), ("2026-10-09", 0, 5, 100, "ok", ""),      # độ phủ 5% < 10%
                          ("2026-10-17", 0, 60, 100, "error", "x"), ("2026-10-25", 0, 10, 100, "ok", "")])  # đúng ngưỡng 10% -> hợp lệ
    assert ra.latest_valid_date(tmp_path, 0.10) == "2026-10-25"
    assert ra.latest_valid_date(tmp_path, 0.50) == "2026-10-01"


def test_grid_delta_ts(tmp_path):
    p = tmp_path / "forecast_grid_2026-10-25.csv"
    p.write_text("point_id,delta_t,x\n1,1,a\n2,8.0,b\n3,8,c\n", encoding="utf-8")
    assert ra.grid_delta_ts(p) == {1.0, 8.0}
    assert ra.grid_delta_ts(tmp_path / "khong_co.csv") == set()


def test_buoc_10_bo_qua_khi_da_co_luoi_du_delta_t(tmp_path):
    _dates_csv(tmp_path, [("2026-10-25", 0, 50, 100, "ok", "")])
    ctx = ra.Ctx(data_dir=tmp_path, delta_t="1,8")
    assert ra.STAGES["10"].precondition(ctx) is None                       # chưa có lưới -> chạy
    (tmp_path / "forecast_grid_2026-10-25.csv").write_text("point_id,delta_t\n1,1\n2,8\n", encoding="utf-8")
    assert "đã có" in ra.STAGES["10"].precondition(ctx)                    # đủ δt -> bỏ qua
    assert ra.STAGES["10"].precondition(ra.Ctx(data_dir=tmp_path, delta_t="1,8,16")) is None    # thêm δt mới -> phải chạy lại
    assert ra.STAGES["10"].precondition(ra.Ctx(data_dir=tmp_path, delta_t="1,8", force=True)) is None


def test_fingerprint_doi_khi_du_lieu_doi_va_bo_qua_meta_co_dau_thoi_gian(tmp_path):
    (tmp_path / "forecast_grid_v2_2026-10-25.csv").write_text("a\n1\n", encoding="utf-8")
    (tmp_path / "verification_summary.csv").write_text("x\n1\n", encoding="utf-8")
    f1 = ra.data_fingerprint(tmp_path)
    assert f1 == ra.data_fingerprint(tmp_path)                             # ổn định
    (tmp_path / "verification_meta.json").write_text('{"created": "2026-11-01T00:00:00Z"}', encoding="utf-8")
    (tmp_path / "shap_meta.json").write_text('{"created": "2026-11-01T00:00:00Z"}', encoding="utf-8")
    assert ra.data_fingerprint(tmp_path) == f1                             # file meta có dấu thời gian không làm đổi vân tay
    (tmp_path / "verification_summary.csv").write_text("x\n2\n", encoding="utf-8")
    assert ra.data_fingerprint(tmp_path) != f1
    (tmp_path / "shap").mkdir()
    f2 = ra.data_fingerprint(tmp_path)
    (tmp_path / "shap" / "forecast_shap_2026-10-25.csv.gz").write_bytes(b"123")
    assert ra.data_fingerprint(tmp_path) != f2


# ------------------------------------------------------------------------------------------------ bí mật + lệnh
def test_che_bi_mat():
    url = "postgresql://postgres:s3cr3tPW@db.example.com:5432/postgres"
    sec = ra.secrets_from_url(url)
    assert url in sec and "s3cr3tPW" in sec
    line = f"connecting {url} (pw s3cr3tPW)"
    assert "s3cr3tPW" not in ra.redact(line, sec) and ra.redact(line, sec).count("***") == 2
    assert ra.secrets_from_url(None) == [] and ra.redact("x", []) == "x"


def test_lenh_khong_chua_chuoi_ket_noi_csdl():
    ctx = ra.Ctx(project="demo-proj", delta_t="1,4")
    for i in ra.STAGES:
        cmd = " ".join(ra.build_command(ra.STAGES[i], ctx))
        assert "postgresql" not in cmd and "--db_url" not in cmd
    assert ra.build_command(ra.STAGES["10"], ctx)[3:5] == ["--project", "demo-proj"]
    assert "--no_fetch" in ra.build_command(ra.STAGES["22"], ra.Ctx(offline=True)) and "--project" not in ra.build_command(ra.STAGES["22"], ra.Ctx(offline=True))
    assert ra.build_command(ra.STAGES["09"], ra.Ctx(mode="update"))[-1] == "grid" and ra.build_command(ra.STAGES["09"], ra.Ctx(mode="full"))[-1] == "all"


# ------------------------------------------------------------------------------------------------ chạy tiến trình
def test_run_process_hang_gio_va_tail():
    code, secs, tail, timed = ra.run_process([sys.executable, "-c", "import time;print('hi',flush=True);time.sleep(30)"], ".", dict(os.environ), 1.0, [], echo=False)
    assert timed is True and secs < 10 and tail == ["hi"] and code != 0


def test_run_process_che_bi_mat_trong_log(capsys):
    code, _s, tail, _t = ra.run_process([sys.executable, "-c", "print('url=postgresql://u:topsecret@h/db')"], ".", dict(os.environ), None, ["postgresql://u:topsecret@h/db", "topsecret"])
    assert code == 0 and tail == ["url=***"] and "topsecret" not in capsys.readouterr().out


# ------------------------------------------------------------------------------------------------ main() với đường ống giả
@pytest.fixture()
def fake_pipeline(tmp_path, monkeypatch):
    scripts = tmp_path / "scripts"
    data = tmp_path / "data"
    scripts.mkdir()
    data.mkdir()
    (scripts / "ok.py").write_text("print('ok')\n", encoding="utf-8")
    (scripts / "bad.py").write_text("import sys; print('boom: postgresql://u:pw123456@h/db'); sys.exit(3)\n", encoding="utf-8")
    (scripts / "flaky.py").write_text(
        "import sys, pathlib\nm = pathlib.Path(sys.argv[1])\nif m.exists():\n    print('lần 2 ổn'); sys.exit(0)\nm.write_text('x'); print('lần 1 hỏng'); sys.exit(1)\n", encoding="utf-8")
    (scripts / "export.py").write_text("import pathlib, sys\nwith open(sys.argv[1], 'a') as f: f.write('x')\n", encoding="utf-8")
    runs = tmp_path / "export_runs.txt"
    S = ra.Stage
    stages = {
        "a": S("a", "ok.py", "A", lambda c: []),
        "b": S("b", "bad.py", "B", lambda c: []),
        "c": S("c", "ok.py", "C", lambda c: []),
        "f": S("f", "flaky.py", "F", lambda c: [str(tmp_path / "flaky.marker")], needs_gee=True),
        "09": S("09", "export.py", "E", lambda c: [str(runs)], needs_db=True),
    }
    monkeypatch.setattr(ra, "SCRIPTS_DIR", scripts)
    monkeypatch.setattr(ra, "DATA_DIR", data)
    monkeypatch.setattr(ra, "STAGES", stages)
    monkeypatch.setattr(ra, "ORDER", {"update": ["a", "b", "c"], "full": ["a", "b", "c", "f", "09"], "exports": ["09"]})
    monkeypatch.setattr(ra, "EXPORT_IDS", ("09",))
    monkeypatch.delenv("LST_DB_URL", raising=False)
    return tmp_path, data, runs


def _report(data):
    return json.loads((data / ra.REPORT_FILE).read_text(encoding="utf-8"))


def test_main_dung_khi_loi_va_che_mat_khau_trong_bao_cao(fake_pipeline, monkeypatch):
    _tmp, data, _runs = fake_pipeline
    monkeypatch.setenv("LST_DB_URL", "postgresql://u:pw123456@h/db")
    rc = ra.main(["--mode", "update"])
    assert rc == 1
    rep = _report(data)
    assert [(s["id"], s["status"]) for s in rep["stages"]] == [("a", "ok"), ("b", "failed"), ("c", "not_run")]
    assert rep["ok"] is False and rep["stages"][1]["exit_code"] == 3
    assert "pw123456" not in (data / ra.REPORT_FILE).read_text(encoding="utf-8")        # mật khẩu không lọt vào báo cáo
    assert "***" in " ".join(rep["stages"][1]["tail"])


def test_main_keep_going(fake_pipeline):
    _tmp, data, _runs = fake_pipeline
    rc = ra.main(["--mode", "update", "--keep_going"])
    assert rc == 1 and [s["status"] for s in _report(data)["stages"]] == ["ok", "failed", "ok"]


def test_main_skip_va_thanh_cong(fake_pipeline):
    _tmp, data, _runs = fake_pipeline
    rc = ra.main(["--mode", "update", "--skip", "b"])
    rep = _report(data)
    assert rc == 0 and rep["ok"] is True
    assert {s["id"]: s["status"] for s in rep["stages"]} == {"a": "ok", "b": "skipped", "c": "ok"}


def test_main_thu_lai_buoc_gee(fake_pipeline):
    tmp, data, _runs = fake_pipeline
    rc = ra.main(["--mode", "full", "--only", "f", "--project", "p", "--retries", "1", "--retry_wait", "0"])
    assert rc == 0 and (tmp / "flaky.marker").exists()
    assert _report(data)["stages"][0]["status"] == "ok"
    (tmp / "flaky.marker").unlink()
    rc = ra.main(["--mode", "full", "--only", "f", "--project", "p", "--retries", "0"])      # không thử lại -> lỗi ngay lần 1
    assert rc == 1


def test_main_thieu_dieu_kien_tra_ma_2(fake_pipeline):
    assert ra.main(["--mode", "full", "--only", "f"]) == 2                  # thiếu --project cho bước cần GEE
    assert ra.main(["--mode", "exports"]) == 2                              # thiếu LST_DB_URL
    assert ra.main(["--mode", "exports", "--no_db"]) == 0                   # bỏ phần CSDL -> không còn bước nào cần chạy
    assert ra.main(["--only", "khong_co"]) == 2


def test_main_dry_run_khong_chay_va_khong_ghi_bao_cao(fake_pipeline):
    _tmp, data, _runs = fake_pipeline
    assert ra.main(["--mode", "update", "--dry_run"]) == 0
    assert not (data / ra.REPORT_FILE).exists()


def test_main_day_csdl_chi_khi_du_lieu_doi(fake_pipeline, monkeypatch):
    _tmp, data, runs = fake_pipeline
    monkeypatch.setenv("LST_DB_URL", "postgresql://u:pw@h/db")
    (data / "forecast_grid_v2_2026-10-25.csv").write_text("a\n1\n", encoding="utf-8")
    assert ra.main(["--mode", "update", "--only", "09"]) == 0
    assert runs.read_text() == "x"                                          # lần 1: chạy
    assert ra.main(["--mode", "update", "--only", "09"]) == 0
    assert runs.read_text() == "x"                                          # lần 2: dữ liệu y nguyên -> BỎ QUA
    assert [s["status"] for s in _report(data)["stages"]] == ["skipped"]
    (data / "forecast_grid_v2_2026-10-25.csv").write_text("a\n2\n", encoding="utf-8")
    assert ra.main(["--mode", "update", "--only", "09"]) == 0
    assert runs.read_text() == "xx"                                         # dữ liệu đổi -> đẩy lại
    assert ra.main(["--mode", "update", "--only", "09", "--force"]) == 0
    assert runs.read_text() == "xxx"                                        # --force ép chạy
    assert ra.main(["--mode", "exports"]) == 0 and runs.read_text() == "xxxx"   # chế độ exports luôn đẩy


# ---------------------------------------------------------------------------------------------- PYTHONPATH cho script con
def test_build_pythonpath_makes_relative_entries_absolute(tmp_path):
    ci = tmp_path / "proj" / "ci"
    ci.mkdir(parents=True)
    (ci / "sitecustomize.py").write_text("# x")
    out = ra.build_pythonpath("ci", tmp_path / "proj", ci, want_ci=False)
    assert out == str(ci)  # `ci` tương đối -> tuyệt đối theo thư mục đứng của run_all, không phải scripts/
    assert all(__import__("os").path.isabs(x) for x in out.split(__import__("os").pathsep))


def test_build_pythonpath_adds_ci_only_when_service_account_present(tmp_path):
    ci = tmp_path / "ci"
    ci.mkdir()
    (ci / "sitecustomize.py").write_text("# x")
    assert ra.build_pythonpath(None, tmp_path, ci, want_ci=False) == ""
    assert ra.build_pythonpath(None, tmp_path, ci, want_ci=True) == str(ci)
    # không thêm trùng khi đã có
    assert ra.build_pythonpath(str(ci), tmp_path, ci, want_ci=True).split(__import__("os").pathsep) == [str(ci)]
    # thiếu sitecustomize.py -> không thêm (tránh trỏ vào thư mục rỗng)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert ra.build_pythonpath(None, tmp_path, empty, want_ci=True) == ""


def test_child_process_really_loads_sitecustomize_from_relative_pythonpath(tmp_path):
    """Mô phỏng đúng lỗi thật: PYTHONPATH=ci (tương đối) + tiến trình con chạy từ thư mục khác."""
    import subprocess
    import sys
    ci = tmp_path / "ci"
    ci.mkdir()
    (ci / "sitecustomize.py").write_text("import os\nos.environ['SC_LOADED'] = '1'\n")
    sub = tmp_path / "scripts"
    sub.mkdir()
    env = {k: v for k, v in __import__("os").environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = ra.build_pythonpath("ci", tmp_path, ci, want_ci=False)
    r = subprocess.run([sys.executable, "-c", "import os;print(os.environ.get('SC_LOADED'))"], cwd=sub, env=env, capture_output=True, text=True)
    assert r.stdout.strip() == "1", r.stderr
    # đối chứng: nếu để nguyên "ci" tương đối thì con KHÔNG nạp được -> đây chính là lỗi đã tránh
    env["PYTHONPATH"] = "ci"
    r = subprocess.run([sys.executable, "-c", "import os;print(os.environ.get('SC_LOADED'))"], cwd=sub, env=env, capture_output=True, text=True)
    assert r.stdout.strip() == "None"
