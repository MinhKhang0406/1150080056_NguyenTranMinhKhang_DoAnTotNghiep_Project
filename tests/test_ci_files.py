"""Kiểm tra các file cấu hình CI/Docker không có lỗi "ngầm" mà trình soạn thảo không báo:
  - cron trong `on.schedule` và điều kiện `if` ở từng job phải KHỚP CHÍNH XÁC từng ký tự (lệch một khoảng trắng là job không bao giờ chạy);
  - các secret/biến cần thiết có mặt; run_all.py nhận đủ các cờ mà workflow truyền;
  - mọi `COPY` trong Dockerfile trỏ tới file/thư mục có thật và không bị .dockerignore loại mất;
  - docker-compose: mọi service build trỏ tới Dockerfile có thật, Martin trỏ đúng file cấu hình.
Chỉ đọc file — không cần mạng, Docker hay GitHub."""
import fnmatch
import re
import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]          # thư mục dự án (trong repo thật là DoAnTotNghiep/)
APP_DIR = "DoAnTotNghiep"                           # tên thư mục dự án trong repo GitHub
# GitHub chỉ đọc workflow ở GỐC REPO (= thư mục cha của dự án). Chấp nhận cả khi ai đó đặt .github ngay trong thư mục dự án.
WF = next((p for p in (ROOT.parent / ".github" / "workflows", ROOT / ".github" / "workflows") if p.is_dir()), ROOT.parent / ".github" / "workflows")


def load_wf(name):
    with open(WF / name, encoding="utf-8") as f:
        d = yaml.safe_load(f)
    # PyYAML đọc khoá `on` thành True (YAML 1.1) — chuẩn hoá lại
    if True in d and "on" not in d:
        d["on"] = d.pop(True)
    return d


def test_workflows_parse_and_have_jobs():
    for name in ("weekly-update.yml", "ci.yml"):
        d = load_wf(name)
        assert d["jobs"], name
        assert "permissions" in d, f"{name}: nên khai báo permissions tối thiểu"


def test_weekly_schedule_matches_job_conditions():
    d = load_wf("weekly-update.yml")
    crons = [x["cron"] for x in d["on"]["schedule"]]
    assert len(crons) == 2 and len(set(crons)) == 2
    jobs = d["jobs"]
    for cron in crons:  # mỗi cron phải xuất hiện nguyên văn trong `if` của đúng một job
        users = [j for j, spec in jobs.items() if f"'{cron}'" in str(spec.get("if", ""))]
        assert len(users) == 1, f"cron {cron!r} khớp {users}"
    assert "workflow_dispatch" in d["on"]
    # chạy tay (không có github.event.schedule) phải đi vào job update chứ không vào keepalive
    assert "github.event_name != 'schedule'" in jobs["update"]["if"]
    assert "github.event_name == 'schedule'" in jobs["keepalive"]["if"]


def test_weekly_cron_is_weekly_and_keepalive_inside_7_days():
    d = load_wf("weekly-update.yml")
    parsed = []
    for x in d["on"]["schedule"]:
        m, h, dom, mon, dow = x["cron"].split()
        assert dom == "*" and mon == "*"
        parsed.append((int(dow), int(h), int(m)))
    days = sorted(p[0] for p in parsed)
    assert len(set(days)) == 2
    gap = (days[1] - days[0]) % 7
    assert 0 < gap < 7  # hai lần chạy mỗi tuần cách nhau < 7 ngày -> cache luôn được chạm trong hạn 7 ngày


def test_weekly_uses_secrets_and_ci_auth_hook():
    text = (WF / "weekly-update.yml").read_text(encoding="utf-8")
    for s in ("GEE_SERVICE_ACCOUNT_KEY", "GEE_PROJECT", "LST_DB_URL"):
        assert f"secrets.{s}" in text
    # phải TUYỆT ĐỐI: script con chạy từ scripts/ nên `PYTHONPATH: ci` tương đối sẽ không tìm thấy ci/sitecustomize.py
    m = re.search(r"^\s+PYTHONPATH:[ \t]*([^\n#]+)", text, re.M)
    assert m, "thiếu PYTHONPATH -> ee.Initialize không dùng service account"
    assert "github.workspace" in m.group(1) and m.group(1).strip().endswith("/ci"), m.group(1)
    assert (ROOT / "ci" / "sitecustomize.py").exists()
    # không được in/echo secret ra log
    assert not re.search(r"echo\s+.*\$\{\{\s*secrets\.", text)


def test_weekly_cli_flags_exist_in_run_all():
    text = (WF / "weekly-update.yml").read_text(encoding="utf-8")
    helptext = subprocess.run([sys.executable, str(ROOT / "scripts" / "run_all.py"), "--help"],
                              capture_output=True, text=True, encoding="utf-8").stdout
    for flag in re.findall(r"(--[a-z_]+)", text.split("Chạy run_all.py", 1)[1].split("Lưu data/", 1)[0]):
        assert flag in helptext, f"workflow dùng {flag} nhưng run_all.py không có"


def test_cache_keys_restore_and_save_are_consistent():
    d = load_wf("weekly-update.yml")
    steps = d["jobs"]["update"]["steps"]
    restore = next(s for s in steps if str(s.get("uses", "")).startswith("actions/cache/restore"))
    save = next(s for s in steps if str(s.get("uses", "")).startswith("actions/cache/save"))
    assert restore["with"]["path"] == save["with"]["path"]
    assert "run_id" in save["with"]["key"]            # khoá duy nhất mỗi lần chạy (cache bất biến)
    assert restore["with"]["restore-keys"].strip() == "data-"  # ... và tiền tố để lấy bản gần nhất
    assert save["with"]["key"].startswith("data-")
    assert "cancelled" in str(save["if"])


def _dockerignore_patterns(path):
    if not path.exists():
        return []
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]


def _ignored(rel, patterns):
    rel = rel.replace("\\", "/")
    for p in patterns:
        p = p.rstrip("/")
        if fnmatch.fnmatch(rel, p) or rel == p or rel.startswith(p + "/"):
            return True
    return False


def _copy_sources(dockerfile):
    out = []
    for ln in dockerfile.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*COPY\s+(.*)", ln)
        if not m or "--from=" in m.group(1):
            continue
        parts = [p for p in m.group(1).split() if not p.startswith("--")]
        out += parts[:-1]  # phần tử cuối là đích
    return out


@pytest.mark.parametrize("dockerfile,context", [
    ("docker/Dockerfile.pipeline", "."),
    ("backend/Dockerfile", "backend"),
    ("frontend/Dockerfile", "frontend"),
])
def test_dockerfile_copy_sources_exist_and_not_ignored(dockerfile, context):
    ctx = ROOT / context
    patterns = _dockerignore_patterns(ctx / ".dockerignore")
    srcs = _copy_sources(ROOT / dockerfile)
    assert srcs, dockerfile
    for s in srcs:
        if s == ".":
            continue
        assert (ctx / s).exists(), f"{dockerfile}: COPY {s} — không có trong context {context}"
        assert not _ignored(s, patterns), f"{dockerfile}: COPY {s} bị .dockerignore loại mất"


def test_backend_image_has_every_local_module():
    """Backend `require('./x')` file nào thì Dockerfile phải COPY file đó (lỗi hay gặp khi thêm router mới)."""
    needed = set()
    for js in (ROOT / "backend").glob("*.js"):
        needed.add(js.name)
        for m in re.findall(r"require\('\./([A-Za-z0-9_]+)'\)", js.read_text(encoding="utf-8")):
            needed.add(m + ".js")
    needed.add("openapi.yaml")  # đọc lúc chạy bởi metaRoutes.js
    copied = set(_copy_sources(ROOT / "backend" / "Dockerfile"))
    missing = [f for f in sorted(needed) if f not in copied]
    assert not missing, f"backend/Dockerfile thiếu COPY: {missing}"


def test_compose_services_are_consistent():
    d = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    sv = d["services"]
    assert {"db", "backend", "frontend", "pipeline", "martin"} <= set(sv)
    assert sv["db"]["image"].startswith("postgis/postgis")
    for name in ("backend", "frontend", "pipeline"):
        b = sv[name]["build"]
        ctx = b if isinstance(b, str) else b["context"]
        df = "Dockerfile" if isinstance(b, str) else b.get("dockerfile", "Dockerfile")
        assert (ROOT / ctx / df).exists(), name
    assert sv["backend"]["depends_on"]["db"]["condition"] == "service_healthy"
    # mật khẩu không được cứng một giá trị thật: phải đi qua biến POSTGRES_PASSWORD
    assert "${POSTGRES_PASSWORD" in sv["db"]["environment"]["POSTGRES_PASSWORD"]
    assert "${POSTGRES_PASSWORD" in sv["backend"]["environment"]["LST_DB_URL"]
    # Martin: file cấu hình gắn vào có thật
    host = sv["martin"]["volumes"][0].split(":")[0]
    assert (ROOT / host).exists()


def test_martin_config_publishes_only_the_tile_function():
    cfg = yaml.safe_load((ROOT / "sql" / "martin.yaml").read_text(encoding="utf-8"))
    pg = cfg["postgres"]
    assert pg["auto_publish"] is False  # không tự phát bảng tài khoản đăng nhập ra Internet
    assert list(pg["functions"]) == ["forecast_cells_tile"]
    sql = (ROOT / "sql" / "postgis_square_grid.sql").read_text(encoding="utf-8")
    assert "forecast_cells_tile" in sql


def test_no_real_db_credentials_committed():
    """Chuỗi kết nối thật không được nằm trong file cấu hình (chỉ biến môi trường / secret / giá trị mặc định cục bộ)."""
    bad = re.compile(r"postgres(?:ql)?://[^:\s]+:(?!\$\{|\$|%|PASS|USER|123456|postgres@|change_me)[^@\s]{4,}@(?!db:|localhost|127\.0\.0\.1)")
    for p in [*WF.glob("*.yml"), ROOT / "docker-compose.yml", ROOT / ".env.example", ROOT / "sql" / "martin.yaml"]:
        assert not bad.search(p.read_text(encoding="utf-8")), p


def test_workflow_paths_point_to_real_files():
    """Mọi đường dẫn `DoAnTotNghiep/...` trong workflow phải có thật trong dự án (workflow nằm ở gốc repo nên phải có tiền tố)."""
    pat = re.compile(r"(?<![\w/.-])" + APP_DIR + r"/([A-Za-z0-9_./-]+)")
    checked = 0
    for wf in WF.glob("*.yml"):
        for m in pat.finditer(wf.read_text(encoding="utf-8")):
            rel = m.group(1).rstrip("/.")
            if rel.startswith("data") or "*" in rel or not rel:
                continue  # data/ sinh ra lúc chạy; mẫu glob
            assert (ROOT / rel).exists(), f"{wf.name}: {APP_DIR}/{rel} không có trong dự án"
            checked += 1
    assert checked >= 8


def test_every_run_step_has_correct_working_directory():
    """Lệnh npm/pytest/pip -r requirements-dev.txt phải chạy trong thư mục dự án — quên working-directory là lỗi kinh điển khi dự án nằm ở thư mục con."""
    d = load_wf("ci.yml")
    for name, job in d["jobs"].items():
        if name == "docker":
            continue  # dùng đường dẫn đầy đủ trong từng lệnh
        wd = (job.get("defaults", {}).get("run", {}) or {}).get("working-directory", "")
        assert wd.startswith(APP_DIR), f"job {name}: thiếu defaults.run.working-directory trỏ vào {APP_DIR}"
    w = load_wf("weekly-update.yml")
    run_step = next(s for s in w["jobs"]["update"]["steps"] if "run_all.py" in str(s.get("run", "")))
    assert run_step["working-directory"] == APP_DIR
