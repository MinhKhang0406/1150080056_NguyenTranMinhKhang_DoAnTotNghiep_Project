#!/usr/bin/env python3
"""
run_all.py — CHẠY TOÀN BỘ ĐƯỜNG ỐNG BẰNG MỘT LỆNH (tái lập kết quả + cập nhật hàng tuần)
===========================================================================================
Gọi lần lượt các script 04 … 24 đúng thứ tự, mỗi script là một tiến trình riêng (chạy từ thư mục scripts/ nên các
đường dẫn mặc định `../data` vẫn đúng). Chỉ dùng thư viện chuẩn của Python — không cần cài gói nào để CHẠY run_all.py
(các script con vẫn cần requirements của chúng).

Ba chế độ (--mode):
  update   Cập nhật hàng tuần (mặc định) — chỉ xử lý NGÀY MỚI nhờ cache của 04:
             04 (gee) → 22 kiểm chứng → 10 lưới dự báo → 10b dải bất định → 23 SHAP → 09/16/24 đẩy PostGIS
           Tự bỏ qua bước 10 nếu đã có lưới cho ngày hợp lệ mới nhất, và bỏ qua phần đẩy CSDL nếu dữ liệu không đổi
           kể từ lần đẩy thành công trước (thêm --force để ép chạy).
  full     Tái lập từ đầu: 04 (gee + ghép cặp + chia tập) → 05 → 06 → 07 → 08 → 11 → 12 → 13 → 14 → 15 → 10 → 10b
           → 17–20 → 22 → 23 → 09/16/21/24. Rất lâu (12 = Optuna): bỏ bớt bằng --skip 12,14,15.
  exports  Chỉ đẩy lại CSV hiện có vào PostGIS: 09 → 16 → 21 → 24.

Ví dụ:
    python run_all.py --list
    python run_all.py --mode update --project MY_GEE_PROJECT --dry_run     # xem sẽ chạy gì, chưa chạy
    python run_all.py --mode update --project MY_GEE_PROJECT               # LST_DB_URL lấy từ biến môi trường
    python run_all.py --mode update --offline --no_db                      # không GEE, không CSDL: 22 (cache) + 10b + 23
    python run_all.py --mode full --project MY_GEE_PROJECT --skip 12,14,15
    python run_all.py --only 22,23 --offline                               # chạy riêng vài bước
    python run_all.py --from 10 --to 24 --project MY_GEE_PROJECT           # một đoạn của đường ống

Bảo mật: chuỗi kết nối CSDL KHÔNG bao giờ đưa lên dòng lệnh — chỉ truyền cho các script con qua biến môi trường
LST_DB_URL, và bị che (***) nếu lỡ xuất hiện trong log. Project GEE lấy từ --project hoặc biến GEE_PROJECT.

Kết quả: data/run_report.json (từng bước: trạng thái, thời gian, lệnh, 25 dòng cuối nếu lỗi) và, khi chạy trên
GitHub Actions, bảng tóm tắt ở trang chạy. Mã thoát: 0 = xong; 1 = có bước lỗi; 2 = thiếu điều kiện (project, CSDL…).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

SCRIPTS_DIR = Path(__file__).resolve().parent
DATA_DIR = (SCRIPTS_DIR.parent / "data").resolve()  # các script con dùng mặc định ../data tính từ scripts/
STATE_FILE = ".run_all_state.json"
REPORT_FILE = "run_report.json"
LST_DATES_FILE = "cache_lst_dates.csv"
EXPORT_IDS = ("09", "16", "21", "24")


# --------------------------------------------------------------------------------------------- ngữ cảnh + định nghĩa bước
@dataclass
class Ctx:
    mode: str = "update"
    project: Optional[str] = None
    offline: bool = False
    delta_t: str = "1,4,8,16"
    grid_m: float = 1000.0
    date_t: Optional[str] = None
    force: bool = False
    with_urban: bool = False
    gee_workers: int = 1
    min_valid_frac: float = 0.10
    data_dir: Path = field(default_factory=lambda: DATA_DIR)


@dataclass(frozen=True)
class Stage:
    id: str
    script: str
    title: str
    build: Callable[[Ctx], list]
    needs_gee: bool = False
    gee_optional: bool = False   # có thể chạy không cần GEE ở chế độ --offline (với cờ riêng)
    needs_db: bool = False
    long: bool = False
    precondition: Optional[Callable[[Ctx], Optional[str]]] = None  # trả về lý do BỎ QUA, hoặc None = chạy


def _proj(c: Ctx) -> list:
    return ["--project", c.project] if c.project else []


# Bỏ qua bước 10 nếu đã có lưới cho ngày hợp lệ mới nhất với đủ các delta_t yêu cầu (GEE rất tốn thời gian)
def _skip_if_grid_exists(c: Ctx) -> Optional[str]:
    if c.force:
        return None
    t = c.date_t or latest_valid_date(c.data_dir, c.min_valid_frac)
    if not t:
        return None
    path = c.data_dir / f"forecast_grid_{t}.csv"
    if not path.exists():
        return None
    have = grid_delta_ts(path)
    want = {float(x) for x in c.delta_t.split(",") if x.strip()}
    if want <= have:
        return f"đã có {path.name} (δt {sorted(int(x) for x in have)}); dùng --force để dựng lại"
    return None


STAGES: dict = {s.id: s for s in [
    Stage("04g", "04_build_dataset.py", "04 · lấy LST + đặc trưng từ GEE (chỉ ngày mới, có resume)",
          lambda c: ["--stage", "gee"] + _proj(c) + ["--workers", str(c.gee_workers)], needs_gee=True),
    Stage("04p", "04_build_dataset.py", "04 · ghép cặp + chia tập (offline) + QA",
          lambda c: ["--stage", "offline"]),
    Stage("05", "05_baseline_models.py", "05 · mô hình nền (persistence, khí hậu…)", lambda c: []),
    Stage("06", "06_train_ml_models.py", "06 · huấn luyện RF/XGBoost", lambda c: [], long=True),
    Stage("07", "07_compute_suhii.py", "07 · SUHII", lambda c: []),
    Stage("08", "08_ablation_shap.py", "08 · ablation + SHAP toàn cục", lambda c: []),
    Stage("11", "11_improved_models.py", "11 · mô hình cải tiến (LightGBM/CatBoost, target anomaly)", lambda c: [], long=True),
    Stage("12", "12_tune_xgboost.py", "12 · Optuna tinh chỉnh XGBoost", lambda c: [], long=True),
    Stage("13", "13_uncertainty_delta_t.py", "13 · khoảng tin cậy + sai số theo δt", lambda c: []),
    Stage("14", "14_bootstrap_moran.py", "14 · bootstrap + Moran phần dư", lambda c: [], long=True),
    Stage("15", "15_spatial_cv.py", "15 · kiểm định chéo không gian", lambda c: [], long=True),
    Stage("10", "10_build_inference_grid.py", "10 · lưới dự báo cho ngày hợp lệ mới nhất",
          lambda c: _proj(c) + ["--delta_t", c.delta_t, "--grid_m", str(int(c.grid_m) if float(c.grid_m).is_integer() else c.grid_m)]
          + (["--date", c.date_t] if c.date_t else []),
          needs_gee=True, precondition=_skip_if_grid_exists),
    Stage("10b", "10b_add_intervals_to_grid.py", "10b · dải bất định (khoảng tin cậy) trên lưới",
          lambda c: (["--date", c.date_t] if c.date_t else [])),
    Stage("17", "17_hotspot_gi.py", "17 · điểm nóng Getis-Ord Gi*", lambda c: []),
    Stage("18", "18_suhii_trend.py", "18 · xu hướng SUHII (Mann-Kendall + Theil-Sen)", lambda c: []),
    Stage("19", "19_green_scenario.py", "19 · kịch bản phủ xanh", lambda c: []),
    Stage("20", "20_heatwave_case_study.py", "20 · case study đợt nắng nóng", lambda c: []),
    Stage("22", "22_verify_forecasts.py", "22 · vòng đối chiếu dự báo vs ảnh Landsat thật",
          lambda c: (["--no_fetch"] if c.offline else _proj(c)), gee_optional=True),
    Stage("23", "23_explain_shap.py", "23 · SHAP từng ô cho các lưới mới nhất", lambda c: ["--latest", "2"]),
    Stage("09", "09_export_to_postgis.py", "09 · đẩy PostGIS (dự báo, lưới…)",
          lambda c: ["--tables", "grid" if c.mode == "update" else "all"], needs_db=True),
    Stage("16", "16_export_to_postgis_v2.py", "16 · đẩy PostGIS (mô hình v2, lưới có dải bất định)",
          lambda c: ["--tables", "grid" if c.mode == "update" else "all"], needs_db=True),
    Stage("21", "21_export_to_postgis_urban.py", "21 · đẩy PostGIS (phân tích đô thị)", lambda c: [], needs_db=True),
    Stage("24", "24_export_to_postgis_nhom3.py", "24 · đẩy PostGIS (WebGIS: ô dự báo, kiểm chứng, SHAP)", lambda c: [], needs_db=True),
]}

ORDER = {
    # 22 đứng TRƯỚC 10: đối chiếu các dự báo CŨ với ảnh mới về trước khi sinh dự báo mới (và để lỗi GEE ở 10 không làm mất bước này)
    "update": ["04g", "22", "10", "10b", "23", "09", "16", "24"],
    "full": ["04g", "04p", "05", "06", "07", "08", "11", "12", "13", "14", "15", "10", "10b",
             "17", "18", "19", "20", "22", "23", "09", "16", "21", "24"],
    "exports": ["09", "16", "21", "24"],
}
URBAN_EXTRA = {"17": "10b", "21": "16"}  # --with_urban: chèn 17 sau 10b, 21 sau 16 (chế độ update)


# --------------------------------------------------------------------------------------------- hàm thuần (có pytest)
def plan_stages(mode: str, *, only=None, skip=None, from_id=None, to_id=None, offline=False, no_db=False, with_urban=False):
    """Trả về (danh_sách_id_sẽ_chạy, {id: lý_do_bỏ_qua}). Ném ValueError nếu id lạ."""
    if mode not in ORDER:
        raise ValueError(f"mode lạ: {mode}")
    order = list(ORDER[mode])
    if with_urban and mode == "update":
        for new, after in URBAN_EXTRA.items():
            order.insert(order.index(after) + 1, new)
    known = set(STAGES)
    for label, ids in (("--only", only), ("--skip", skip), ("--from", [from_id] if from_id else None), ("--to", [to_id] if to_id else None)):
        for i in ids or []:
            if i not in known:
                raise ValueError(f"{label}: không có bước '{i}' (có: {', '.join(STAGES)})")
    if only:
        # đúng thứ tự của chế độ đang chọn nếu mọi bước được nêu nằm trong đó; không thì theo thứ tự đầy đủ (full)
        base = order if set(only) <= set(order) else ORDER["full"]
        order = [i for i in base if i in set(only)]
    if from_id:
        if from_id not in order:
            raise ValueError(f"--from {from_id}: không nằm trong chế độ {mode} ({', '.join(order)})")
        order = order[order.index(from_id):]
    if to_id:
        if to_id not in order:
            raise ValueError(f"--to {to_id}: không nằm trong chế độ {mode} ({', '.join(order)})")
        order = order[: order.index(to_id) + 1]
    skipped = {}
    out = []
    for i in order:
        st = STAGES[i]
        if skip and i in skip:
            skipped[i] = "--skip"
        elif offline and st.needs_gee:
            skipped[i] = "--offline (cần Earth Engine)"
        elif no_db and st.needs_db:
            skipped[i] = "--no_db"
        else:
            out.append(i)
    return out, skipped


def latest_valid_date(data_dir: Path, min_valid_frac: float = 0.10) -> Optional[str]:
    """Ngày Landsat hợp lệ mới nhất trong cache của 04 (status=ok và độ phủ n_valid/n_frame >= ngưỡng)."""
    p = Path(data_dir) / LST_DATES_FILE
    if not p.exists():
        return None
    best = None
    with open(p, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                if (r.get("status") or "ok") != "ok":
                    continue
                if int(r["n_frame"]) <= 0 or int(r["n_valid"]) / int(r["n_frame"]) < min_valid_frac:
                    continue
            except (KeyError, ValueError, TypeError):
                continue
            d = r.get("date")
            if d and (best is None or d > best):
                best = d
    return best


def grid_delta_ts(path: Path) -> set:
    """Tập delta_t có trong forecast_grid_<t>.csv (đọc đúng một cột)."""
    out = set()
    try:
        with open(path, newline="", encoding="utf-8") as f:
            rd = csv.DictReader(f)
            if not rd.fieldnames or "delta_t" not in rd.fieldnames:
                return out
            for r in rd:
                try:
                    out.add(float(r["delta_t"]))
                except (TypeError, ValueError):
                    pass
    except OSError:
        pass
    return out


# (không đưa verification_meta.json / shap_meta.json vào: chúng có dấu thời gian "created" nên đổi sau MỖI lần chạy dù dữ liệu y nguyên)
FP_PATTERNS = ["cache_lst_dates.csv", "forecast_grid_v2_*.csv", "obs_grid_*.csv", "verification_*.csv",
               "verification_cells/*", "shap_summary.csv", "shap/*"]


def data_fingerprint(data_dir: Path) -> str:
    """Dấu vân tay (sha1) nội dung các file quyết định phần đẩy CSDL. Giống nhau = không có gì mới để đẩy."""
    data_dir = Path(data_dir)
    files = sorted({p for pat in FP_PATTERNS for p in data_dir.glob(pat) if p.is_file()})
    h = hashlib.sha1()
    for p in files:
        h.update(str(p.relative_to(data_dir)).replace("\\", "/").encode())
        h.update(b"\0")
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        h.update(b"\1")
    return h.hexdigest()


def redact(text: str, secrets) -> str:
    """Che chuỗi bí mật (URL CSDL, mật khẩu trong URL) khỏi log."""
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


def build_pythonpath(current: Optional[str], cwd, ci_dir, want_ci: bool) -> str:
    """PYTHONPATH cho các script con (chúng chạy từ scripts/, KHÔNG phải thư mục bạn đang đứng):
      - mục tương đối (vd `ci`) được đổi thành tuyệt đối theo `cwd` của run_all — nếu để nguyên, script con sẽ tìm `scripts/ci` và hỏng âm thầm;
      - có khoá service account (want_ci) và thư mục `ci/` tồn tại thì tự thêm vào để `ci/sitecustomize.py` được nạp, khỏi cần đặt PYTHONPATH."""
    out = []
    for item in (current or "").split(os.pathsep):
        if not item:
            continue
        p = Path(item)
        out.append(str(p if p.is_absolute() else (Path(cwd) / p).resolve()))
    ci = Path(ci_dir)
    if want_ci and (ci / "sitecustomize.py").exists() and str(ci) not in out:
        out.insert(0, str(ci))
    return os.pathsep.join(out)


def secrets_from_url(url: Optional[str]) -> list:
    if not url:
        return []
    out = [url]
    m = re.match(r"^[a-z0-9+]+://[^:/@]*:([^@]+)@", url, re.I)
    if m and len(m.group(1)) >= 3:
        out.append(m.group(1))
    return out


def build_command(stage: Stage, ctx: Ctx) -> list:
    return [sys.executable, "-u", str(SCRIPTS_DIR / stage.script)] + [str(a) for a in stage.build(ctx)]


def fmt_cmd(cmd: list) -> str:
    rel = [os.path.basename(cmd[0])] + [os.path.relpath(c, SCRIPTS_DIR) if c.endswith(".py") and os.path.isabs(c) else c for c in cmd[1:]]
    return " ".join(f'"{c}"' if " " in c else c for c in rel)


# --------------------------------------------------------------------------------------------- chạy một bước
def run_process(cmd, cwd, env, timeout_s, secrets, echo=True, tail=25):
    """Chạy cmd, in từng dòng (đã che bí mật) ra console. Trả (mã_thoát, giây, các_dòng_cuối, bị_hết_giờ)."""
    t0 = time.monotonic()
    lines = deque(maxlen=tail)
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    timed_out = {"v": False}

    def _kill():
        timed_out["v"] = True
        proc.kill()

    timer = threading.Timer(timeout_s, _kill) if timeout_s else None
    if timer:
        timer.start()
    try:
        for line in proc.stdout:
            line = redact(line.rstrip("\n"), secrets)
            lines.append(line)
            if echo:
                print(line, flush=True)
        proc.wait()
    finally:
        if timer:
            timer.cancel()
    return proc.returncode, time.monotonic() - t0, list(lines), timed_out["v"]


def _gha() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def write_report(data_dir: Path, report: dict) -> None:
    try:
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        with open(Path(data_dir) / REPORT_FILE, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    except OSError as e:
        print(f"⚠️  Không ghi được {REPORT_FILE}: {e}")


def write_step_summary(report: dict) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    icon = {"ok": "✅", "failed": "❌", "skipped": "⏭️", "not_run": "⏹️", "dry_run": "📝"}
    rows = ["| Bước | Trạng thái | Thời gian | Ghi chú |", "|---|---|---:|---|"]
    for s in report["stages"]:
        rows.append(f"| {s['title']} | {icon.get(s['status'], '')} {s['status']} | {s.get('seconds', 0):.0f}s | {s.get('reason') or ''} |")
    try:
        with open(path, "a", encoding="utf-8") as f:
            head = f"### Cập nhật dữ liệu ({report['mode']})\n\n"
            if report.get("latest_valid_date"):
                head += f"**Dữ liệu cập nhật tới ngày {report['latest_valid_date']}** (ngày Landsat hợp lệ mới nhất trong cache)\n\n"
            f.write(head + "\n".join(rows) + "\n")
    except OSError:
        pass


def load_state(data_dir: Path) -> dict:
    try:
        with open(Path(data_dir) / STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(data_dir: Path, state: dict) -> None:
    try:
        with open(Path(data_dir) / STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except OSError:
        pass


# --------------------------------------------------------------------------------------------- chương trình chính
def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=list(ORDER), default="update")
    ap.add_argument("--project", default=os.environ.get("GEE_PROJECT"), help="GEE Cloud Project ID (hoặc biến GEE_PROJECT)")
    ap.add_argument("--db_url", default=None, help="Chuỗi kết nối PostgreSQL — KHUYẾN NGHỊ dùng biến môi trường LST_DB_URL thay vì cờ này")
    ap.add_argument("--offline", action="store_true", help="Không dùng Earth Engine: bỏ 04g/10, 22 chạy với --no_fetch")
    ap.add_argument("--no_db", action="store_true", help="Không đẩy vào CSDL (bỏ 09/16/21/24)")
    ap.add_argument("--only", help="Chỉ chạy các bước này (vd 22,23)")
    ap.add_argument("--skip", help="Bỏ các bước này (vd 12,14,15)")
    ap.add_argument("--from", dest="from_id", help="Bắt đầu từ bước này")
    ap.add_argument("--to", dest="to_id", help="Dừng sau bước này")
    ap.add_argument("--delta_t", default="1,4,8,16", help="Các δt (ngày) cho lưới dự báo ở bước 10")
    ap.add_argument("--grid_m", type=float, default=1000.0, help="Khoảng cách lưới (m) ở bước 10")
    ap.add_argument("--date_t", default=None, help="Ép ngày t cho bước 10/10b (mặc định: ngày hợp lệ mới nhất)")
    ap.add_argument("--with_urban", action="store_true", help="(update) chạy thêm 17 hotspot + 21 đẩy phân tích đô thị")
    ap.add_argument("--gee_workers", type=int, default=1, help="Số luồng GEE của 04 (thử 3–4 nếu mạng ổn)")
    ap.add_argument("--min_valid_frac", type=float, default=0.10)
    ap.add_argument("--force", action="store_true", help="Không bỏ qua bước nào vì 'không có gì mới' (10, phần đẩy CSDL)")
    ap.add_argument("--keep_going", action="store_true", help="Một bước lỗi vẫn chạy tiếp các bước sau (mặc định: dừng)")
    ap.add_argument("--retries", type=int, default=1, help="Số lần thử lại thêm cho bước dùng GEE khi lỗi (mạng/quota tạm thời)")
    ap.add_argument("--retry_wait", type=float, default=60.0, help="Giây chờ giữa các lần thử lại")
    ap.add_argument("--timeout_min", type=float, default=0, help="Giới hạn thời gian MỖI bước (phút); 0 = không giới hạn")
    ap.add_argument("--dry_run", action="store_true", help="Chỉ in kế hoạch + lệnh, không chạy gì")
    ap.add_argument("--list", action="store_true", help="Liệt kê các bước và thứ tự theo từng chế độ rồi thoát")
    return ap.parse_args(argv)


def _csv_ids(s):
    return [x.strip() for x in s.split(",") if x.strip()] if s else None


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = parse_args(argv)

    if args.list:
        for m, ids in ORDER.items():
            print(f"\n[{m}]")
            for i in ids:
                s = STAGES[i]
                flags = ",".join(f for f, on in (("GEE", s.needs_gee), ("GEE tùy chọn", s.gee_optional), ("CSDL", s.needs_db), ("lâu", s.long)) if on)
                print(f"  {i:>4}  {s.title}" + (f"   [{flags}]" if flags else ""))
        print("\n  --with_urban (update): chèn thêm 17 (sau 10b) và 21 (sau 16)")
        return 0

    try:
        ids, skipped = plan_stages(args.mode, only=_csv_ids(args.only), skip=_csv_ids(args.skip), from_id=args.from_id, to_id=args.to_id,
                                   offline=args.offline, no_db=args.no_db, with_urban=args.with_urban)
    except ValueError as e:
        print(f"❌ {e}")
        return 2

    ctx = Ctx(mode=args.mode, project=args.project, offline=args.offline, delta_t=args.delta_t, grid_m=args.grid_m, date_t=args.date_t,
              force=args.force, with_urban=args.with_urban, gee_workers=args.gee_workers, min_valid_frac=args.min_valid_frac)

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    pp = build_pythonpath(env.get("PYTHONPATH"), Path.cwd(), SCRIPTS_DIR.parent / "ci", bool(env.get("GEE_SERVICE_ACCOUNT_KEY")))
    if pp:
        env["PYTHONPATH"] = pp
    if args.db_url:
        env["LST_DB_URL"] = args.db_url
    secrets = secrets_from_url(env.get("LST_DB_URL"))

    # ----- kiểm tra điều kiện TRƯỚC khi chạy bước nào (tránh chạy 2 giờ rồi mới biết thiếu project)
    problems = []
    need_gee = [i for i in ids if STAGES[i].needs_gee or (STAGES[i].gee_optional and not args.offline)]
    need_db = [i for i in ids if STAGES[i].needs_db]
    if need_gee and not args.project:
        problems.append(f"Thiếu --project / GEE_PROJECT cho các bước {need_gee} (hoặc dùng --offline).")
    if need_db and not env.get("LST_DB_URL") and not args.dry_run:
        problems.append(f"Thiếu biến môi trường LST_DB_URL cho các bước {need_db} (hoặc dùng --no_db).")
    for i in ids:
        if not (SCRIPTS_DIR / STAGES[i].script).exists():
            problems.append(f"Không thấy script {STAGES[i].script} (bước {i}).")
    if problems and not args.dry_run:
        print("❌ Chưa đủ điều kiện để chạy:\n  - " + "\n  - ".join(problems))
        return 2
    for p in problems:
        print(f"⚠️  (dry-run) {p}")

    report = {"mode": args.mode, "started": datetime.now(timezone.utc).isoformat(timespec="seconds"), "python": sys.version.split()[0],
              "dry_run": args.dry_run, "options": {k: getattr(args, k) for k in ("offline", "no_db", "force", "delta_t", "grid_m", "with_urban")},
              "stages": []}
    for i, why in skipped.items():
        report["stages"].append({"id": i, "title": STAGES[i].title, "status": "skipped", "reason": why, "seconds": 0})
    timeout_s = args.timeout_min * 60 if args.timeout_min else None

    print(f"\n=== run_all · chế độ {args.mode} · {len(ids)} bước: {' → '.join(ids)}")
    if skipped:
        print("    bỏ qua: " + ", ".join(f"{i} ({w})" for i, w in skipped.items()))
    latest = latest_valid_date(ctx.data_dir, ctx.min_valid_frac)
    print(f"    thư mục dữ liệu: {ctx.data_dir} · ngày Landsat hợp lệ mới nhất trong cache: {latest or '(chưa có cache)'}")

    state = load_state(ctx.data_dir)
    fp_before = None
    failed = False
    exports_ok = True
    exports_seen = False

    for pos, i in enumerate(ids):
        st = STAGES[i]
        rec = {"id": i, "title": st.title}
        if failed and not args.keep_going:
            rec.update(status="not_run", reason="bước trước lỗi", seconds=0)
            report["stages"].append(rec)
            continue

        # phần đẩy CSDL: bỏ qua nếu dữ liệu không đổi kể từ lần đẩy thành công trước
        if i in EXPORT_IDS and not args.force and args.mode != "exports":
            if fp_before is None:
                fp_before = data_fingerprint(ctx.data_dir)
            if state.get("export_fingerprint") == fp_before:
                rec.update(status="skipped", reason="dữ liệu không đổi kể từ lần đẩy trước (--force để ép)", seconds=0)
                report["stages"].append(rec)
                print(f"\n⏭️  {st.title}: dữ liệu không đổi → bỏ qua")
                continue

        reason = st.precondition(ctx) if st.precondition else None
        if reason:
            rec.update(status="skipped", reason=reason, seconds=0)
            report["stages"].append(rec)
            print(f"\n⏭️  {st.title}: {reason}")
            continue

        cmd = build_command(st, ctx)
        rec["cmd"] = fmt_cmd(cmd)
        if args.dry_run:
            rec.update(status="dry_run", seconds=0)
            report["stages"].append(rec)
            print(f"\n[{pos + 1}/{len(ids)}] {st.title}\n    $ {rec['cmd']}")
            continue

        if _gha():
            print(f"::group::{st.title}")
        print(f"\n[{pos + 1}/{len(ids)}] {st.title}\n    $ {rec['cmd']}", flush=True)
        attempts = 1 + (max(0, args.retries) if (st.needs_gee or (st.gee_optional and not args.offline)) else 0)
        code, secs, tail, timed_out = 0, 0.0, [], False
        for attempt in range(1, attempts + 1):
            code, secs, tail, timed_out = run_process(cmd, SCRIPTS_DIR, env, timeout_s, secrets)
            if code == 0 or timed_out or attempt == attempts:
                break
            print(f"⚠️  Bước {i} lỗi (mã {code}) — thử lại lần {attempt + 1}/{attempts} sau {args.retry_wait:.0f}s", flush=True)
            time.sleep(args.retry_wait)
        if _gha():
            print("::endgroup::")
        rec["seconds"] = round(secs, 1)
        if code == 0:
            rec["status"] = "ok"
            print(f"✅ {i} xong ({secs:.0f}s)")
        else:
            rec.update(status="failed", exit_code=code, tail=tail, reason="hết giờ" if timed_out else f"mã thoát {code}")
            failed = True
            if i in EXPORT_IDS:
                exports_ok = False
            print(f"❌ Bước {i} lỗi ({rec['reason']})" + ("" if args.keep_going else " — dừng (dùng --keep_going để chạy tiếp)"))
            if _gha():
                print(f"::error title=run_all: bước {i} lỗi::{st.title} ({rec['reason']})")
        if i in EXPORT_IDS:
            exports_seen = True
        report["stages"].append(rec)

    # ghi lại dấu vân tay chỉ khi MỌI bước đẩy CSDL đã chạy thành công trong lần này
    if exports_seen and exports_ok and not args.dry_run:
        state["export_fingerprint"] = data_fingerprint(ctx.data_dir)
        state["exports_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save_state(ctx.data_dir, state)

    report["finished"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report["latest_valid_date"] = latest_valid_date(ctx.data_dir, ctx.min_valid_frac)
    report["ok"] = not failed
    order_idx = {i: k for k, i in enumerate(ORDER[args.mode] + [x for x in STAGES if x not in ORDER[args.mode]])}
    report["stages"].sort(key=lambda r: order_idx.get(r["id"], 99))
    if not args.dry_run:
        write_report(ctx.data_dir, report)
    write_step_summary(report)

    n_ok = sum(1 for s in report["stages"] if s["status"] == "ok")
    n_skip = sum(1 for s in report["stages"] if s["status"] == "skipped")
    print(f"\n=== Kết thúc: {n_ok} bước xong, {n_skip} bỏ qua, {'CÓ LỖI' if failed else 'không lỗi'}"
          + (f" · báo cáo: {ctx.data_dir / REPORT_FILE}" if not args.dry_run else " (dry-run)"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
