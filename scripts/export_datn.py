# -*- coding: utf-8 -*-
"""
export_datn.py - Gom toan bo do an WebGIS thanh cac file .txt

CACH DUNG (Windows, mo CMD / PowerShell):
    cd /d "D:\\DATN_1150080056_NguyenTranMinhKhang_K11-ĐH-TNMT\\DoAnTotNghiep"
    python export_datn.py
  hoac chi dinh thu muc:
    python export_datn.py "D:\\...\\DoAnTotNghiep"

KET QUA (nam trong thu muc _export/):
    BAOCAO_tong_quan.txt      -> gui cho nguoi viet bao cao Word
    DOLOI_code_part01.txt ... -> gui Claude do loi (gui lan luot tung part)
    DATN_export.zip           -> nen tat ca cac file tren

Script tu dong BO QUA: node_modules, __pycache__, .git, data_backup_*,
file .env / .cdsapirc (chua key), package-lock.json, file nhi phan (.pkl, anh...),
va che (REDACTED) cac gia tri password/secret/token/api_key.
Noi dung thu muc data/ chi liet ke + trich dau file (khong dump het).
"""
import os
import sys
import re
import ast
import json
import zipfile
import datetime

# ----------------------------- CAU HINH --------------------------------
MAX_PART_CHARS = 180_000      # dung luong toi da moi part code (ky tu). Giam xuong neu bi qua dai
LINE_NUMBERS = True           # danh so dong de de bao loi "dong 45"
MAX_CODE_FILE_BYTES = 400_000 # file code lon hon -> bo qua
MAX_JSON_CODE_BYTES = 60_000  # json lon hon -> chi liet ke
OUT_DIRNAME = "_export"

EXCLUDE_DIRS = {
    "node_modules", "__pycache__", ".git", ".idea", ".vscode", OUT_DIRNAME,
    "dist", "build", ".pytest_cache", ".venv", "venv", ".mypy_cache", "coverage",
    ".ipynb_checkpoints",
}
CODE_EXT = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".sql", ".yml", ".yaml",
    ".html", ".css", ".scss", ".sh", ".bat", ".ps1", ".ini", ".conf", ".toml",
    ".cfg", ".txt", ".json", ".example", ".gitignore", ".dockerignore",
}
CODE_NAMES = {"dockerfile", "makefile", ".dockerignore", ".gitignore", ".env.example"}
SKIP_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"}
SENSITIVE_NAME_PARTS = (".cdsapirc", "credentials", "service_account", "id_rsa", ".pem", ".key")
BIN_EXT = {
    ".pkl", ".pickle", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".7z",
    ".rar", ".tif", ".tiff", ".npy", ".npz", ".parquet", ".h5", ".joblib", ".exe",
    ".dll", ".woff", ".woff2", ".ttf", ".eot", ".svg", ".mp4", ".docx", ".xlsx",
}

REDACT_CFG = re.compile(
    r"(?i)((?:password|passwd|secret|token|api[_-]?key|private[_-]?key|access[_-]?key)[A-Za-z0-9_]*\s*[:=]\s*)"
    r"([\"']?)([^\s\"'#,$][^\s\"'#,]*)"
)
REDACT_CODE = re.compile(
    r"(?i)((?:password|passwd|secret|token|api[_-]?key|private[_-]?key|access[_-]?key)[A-Za-z0-9_]*\s*[:=]\s*)"
    r"([\"'])([^\"'\n]{4,})\2"
)
CFG_EXT = {".yml", ".yaml", ".ini", ".conf", ".toml", ".cfg", ".json", ".example", ".sh", ".bat", ".ps1", ".txt"}


# ----------------------------- TIEN ICH --------------------------------
def find_root():
    if len(sys.argv) > 1:
        return os.path.abspath(sys.argv[1])
    here = os.path.dirname(os.path.abspath(__file__))
    cur = here
    for _ in range(4):
        if os.path.isdir(os.path.join(cur, "backend")) and os.path.isdir(os.path.join(cur, "frontend")):
            return cur
        cur = os.path.dirname(cur)
    return os.getcwd()


ROOT = find_root()
OUT = os.path.join(ROOT, OUT_DIRNAME)
NOW = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def rel(p):
    return os.path.relpath(p, ROOT).replace("\\", "/")


def human(n):
    n = float(n)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def mtime(p):
    return datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")


def read_text(p):
    with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def is_binary(p):
    try:
        with open(p, "rb") as f:
            return b"\0" in f.read(4096)
    except OSError:
        return True


def is_excluded_dir(parent, name):
    if name in EXCLUDE_DIRS or name.startswith("data_backup"):
        return True
    if os.path.abspath(parent) == ROOT and name == "data":
        return True  # data/ xu ly rieng
    return False


def walk_files(base):
    for dp, dns, fns in os.walk(base):
        dns[:] = sorted(d for d in dns if not is_excluded_dir(dp, d))
        for fn in sorted(fns):
            yield os.path.join(dp, fn)


def redact(text, ext):
    if ext in CFG_EXT or ext == "":
        text = REDACT_CFG.sub(lambda m: f"{m.group(1)}{m.group(2)}***REDACTED***", text)
    else:
        text = REDACT_CODE.sub(lambda m: f"{m.group(1)}{m.group(2)}***REDACTED***{m.group(2)}", text)
    return text


def classify(path):
    """-> ('code'|'doc'|'skip', ly do)"""
    name = os.path.basename(path)
    low = name.lower()
    ext = os.path.splitext(low)[1]
    size = os.path.getsize(path)
    if os.path.abspath(path) == os.path.abspath(__file__):
        return "skip", "chính script export này"
    if low.startswith(".env") and low != ".env.example":
        return "skip", "chứa bí mật (.env)"
    if any(s in low for s in SENSITIVE_NAME_PARTS):
        return "skip", "có thể chứa key/credential"
    if low in SKIP_NAMES:
        return "skip", "file lock, quá dài"
    if size == 0:
        return "skip", "file rỗng 0 KB"
    if low.startswith("readme") and ext == ".md":
        return "doc", ""
    if ext in BIN_EXT:
        return "skip", "file nhị phân/ảnh/pdf"
    if not (ext in CODE_EXT or low in CODE_NAMES):
        return "skip", "định dạng không phải mã/cấu hình"
    if size > MAX_CODE_FILE_BYTES:
        return "skip", f"quá lớn ({human(size)})"
    if ext == ".json" and size > MAX_JSON_CODE_BYTES:
        return "skip", f"json lớn ({human(size)})"
    if is_binary(path):
        return "skip", "file nhị phân"
    return "code", ""


def group_rank(rp):
    parts = rp.split("/")
    top = parts[0]
    if len(parts) == 1:
        return 0
    order = {"backend": 1, "frontend": 2, "scripts": 3, "sql": 4, "docker": 5, "tests": 6}
    r = order.get(top, 7)
    if top == "frontend" and len(parts) > 1 and parts[1] in ("bench", "test"):
        r = 6
    return r


def numbered(text):
    lines = text.splitlines()
    w = len(str(len(lines)))
    return "\n".join(f"{i:>{w}}| {ln}" for i, ln in enumerate(lines, 1)), len(lines)


def sep(title, ch="=", width=100):
    return f"{ch * width}\n{title}\n{ch * width}\n"


# ----------------------------- THU THAP FILE ---------------------------
def collect():
    code, docs, skipped = [], [], []
    for p in walk_files(ROOT):
        kind, why = classify(p)
        if kind == "code":
            code.append(p)
        elif kind == "doc":
            docs.append(p)
        else:
            skipped.append((rel(p), why))
    code.sort(key=lambda p: (group_rank(rel(p)), rel(p).lower()))
    docs.sort(key=lambda p: (rel(p).count("/"), rel(p).lower()))
    return code, docs, skipped


# ----------------------------- FILE DO LOI -----------------------------
def make_block(p):
    rp = rel(p)
    ext = os.path.splitext(p)[1].lower()
    raw = redact(read_text(p), ext)
    body, n = numbered(raw) if LINE_NUMBERS else (raw, raw.count("\n") + 1)
    head = sep(f"FILE: {rp}   ({human(os.path.getsize(p))}, {n} dòng, sửa {mtime(p)})")
    return rp, f"{head}{body}\n\n"


def split_big(text, limit):
    out, cur, curlen = [], [], 0
    for ln in text.splitlines(keepends=True):
        if curlen + len(ln) > limit and cur:
            out.append("".join(cur))
            cur, curlen = [], 0
        cur.append(ln)
        curlen += len(ln)
    if cur:
        out.append("".join(cur))
    return out


def build_parts(blocks):
    parts, cur, curlen = [], [], 0
    for rp, text in blocks:
        pieces = [text] if len(text) <= MAX_PART_CHARS else split_big(text, MAX_PART_CHARS)
        for i, pc in enumerate(pieces):
            if len(pieces) > 1:
                pc = f"[... {rp} - đoạn {i + 1}/{len(pieces)} ...]\n" + pc
            if cur and curlen + len(pc) > MAX_PART_CHARS:
                parts.append(cur)
                cur, curlen = [], 0
            cur.append((rp, pc))
            curlen += len(pc)
    if cur:
        parts.append(cur)
    return parts


def write_debug_parts(code_files, skipped):
    blocks = [make_block(p) for p in code_files]
    parts = build_parts(blocks)
    total = len(parts)
    file_to_parts = {}
    for i, part in enumerate(parts, 1):
        for rp, _ in part:
            file_to_parts.setdefault(rp, [])
            if i not in file_to_parts[rp]:
                file_to_parts[rp].append(i)

    idx = [sep(f"CHỈ MỤC CODE - {os.path.basename(ROOT)} - xuất lúc {NOW}"),
           f"Tổng cộng {len(code_files)} file code, chia thành {total} part.\n"
           f"Mỗi dòng code có đánh số dòng dạng 'số| nội dung'. Hãy dò lỗi theo từng part.\n\n"
           "Danh sách file -> part:\n"]
    for rp in [rel(p) for p in code_files]:
        idx.append(f"  [part {','.join(map(str, file_to_parts[rp]))}] {rp}")
    idx.append("\nFile bị BỎ QUA (không có trong các part):")
    for rp, why in skipped:
        idx.append(f"  - {rp}  ({why})")
    idx_text = "\n".join(idx) + "\n\n"

    names = []
    for i, part in enumerate(parts, 1):
        name = f"DOLOI_code_part{i:02d}.txt"
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            f.write(f"##### PHẦN {i}/{total} - CODE ĐỒ ÁN WEBGIS #####\n\n")
            if i == 1:
                f.write(idx_text)
            for _, text in part:
                f.write(text)
            if i < total:
                f.write(f"\n##### HẾT PHẦN {i}/{total} - còn tiếp phần {i + 1} #####\n")
            else:
                f.write(f"\n##### HẾT PHẦN {i}/{total} - KẾT THÚC #####\n")
        names.append(name)
    return names


# ----------------------------- FILE BAO CAO ----------------------------
def tree_lines(base, prefix="", depth=0):
    out = []
    try:
        entries = sorted(os.scandir(base), key=lambda e: (not e.is_dir(), e.name.lower()))
    except OSError:
        return out
    entries = [e for e in entries if not (e.is_dir() and e.name in EXCLUDE_DIRS - {OUT_DIRNAME})]
    entries = [e for e in entries if e.name != OUT_DIRNAME]
    for i, e in enumerate(entries):
        last = i == len(entries) - 1
        branch = "└── " if last else "├── "
        nxt = prefix + ("    " if last else "│   ")
        if e.is_dir():
            if os.path.abspath(base) == ROOT and e.name == "data":
                n = sum(len(f) for _, _, f in os.walk(e.path))
                out.append(f"{prefix}{branch}{e.name}/   [dữ liệu: {n} file - xem mục DỮ LIỆU]")
                continue
            if e.name.startswith("data_backup"):
                out.append(f"{prefix}{branch}{e.name}/   [bản sao lưu - bỏ qua]")
                continue
            out.append(f"{prefix}{branch}{e.name}/")
            out += tree_lines(e.path, nxt, depth + 1)
        else:
            out.append(f"{prefix}{branch}{e.name}   ({human(e.stat().st_size)})")
    return out


def stats(code_files):
    by_top, by_ext = {}, {}
    for p in code_files:
        rp = rel(p)
        top = rp.split("/")[0] if "/" in rp else "(gốc)"
        ext = os.path.splitext(p)[1].lower() or os.path.basename(p)
        n = read_text(p).count("\n") + 1
        by_top.setdefault(top, [0, 0])
        by_top[top][0] += 1
        by_top[top][1] += n
        by_ext.setdefault(ext, [0, 0])
        by_ext[ext][0] += 1
        by_ext[ext][1] += n
    lines = ["Theo thư mục:"]
    for k, (f, l) in sorted(by_top.items()):
        lines.append(f"  {k:<14} {f:>4} file  {l:>7} dòng")
    lines.append("Theo loại file:")
    for k, (f, l) in sorted(by_ext.items(), key=lambda x: -x[1][1]):
        lines.append(f"  {k:<14} {f:>4} file  {l:>7} dòng")
    lines.append(f"TỔNG: {sum(v[0] for v in by_top.values())} file, {sum(v[1] for v in by_top.values())} dòng")
    return "\n".join(lines)


def package_json_info(p):
    try:
        j = json.loads(read_text(p))
    except Exception as e:
        return f"(không đọc được: {e})"
    out = [f"name: {j.get('name')}  version: {j.get('version')}  type: {j.get('type', '-')}"]
    if j.get("scripts"):
        out.append("scripts: " + "; ".join(f"{k}={v}" for k, v in j["scripts"].items()))
    for key in ("dependencies", "devDependencies"):
        if j.get(key):
            out.append(f"{key}:")
            out += [f"  - {k} {v}" for k, v in j[key].items()]
    return "\n".join(out)


def py_summary(p):
    src = read_text(p)
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return f"  !! LỖI CÚ PHÁP dòng {e.lineno}: {e.msg}", set()
    out = []
    doc = ast.get_docstring(tree)
    if doc:
        doc_lines = doc.strip().splitlines()[:25]
        out.append("  Mô tả (docstring):")
        out += [f"    {ln}" for ln in doc_lines]
    else:
        head = [ln for ln in src.splitlines()[:25] if ln.strip().startswith("#")]
        if head:
            out.append("  Mô tả (comment đầu file):")
            out += [f"    {ln.strip()}" for ln in head[:12]]
    funcs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if funcs:
        out.append("  Hàm chính:")
        for fn in funcs:
            args = ", ".join(a.arg for a in fn.args.args)
            d = (ast.get_docstring(fn) or "").strip().splitlines()
            out.append(f"    - {fn.name}({args})" + (f"  # {d[0]}" if d else ""))
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            mods.add(n.module.split(".")[0])
    return "\n".join(out) if out else "  (không có mô tả/hàm)", mods


ROUTE_RE = re.compile(r"""(?:router|app|r)\.(get|post|put|patch|delete|use)\(\s*(['"`])([^'"`]+)\2""")
SQL_RE = re.compile(r"(?i)CREATE\s+(?:UNIQUE\s+)?(?:MATERIALIZED\s+VIEW|TABLE|VIEW|INDEX|EXTENSION)\s+(?:IF NOT EXISTS\s+)?([\w\.\"]+)")


def data_inventory():
    base = os.path.join(ROOT, "data")
    if not os.path.isdir(base):
        return "(không có thư mục data/)"
    out = []
    entries = sorted(os.scandir(base), key=lambda e: (not e.is_dir(), e.name.lower()))
    files = [e for e in entries if e.is_file()]
    dirs = [e for e in entries if e.is_dir()]
    for d in dirs:
        names = sorted(os.listdir(d.path))
        out.append(f"[THƯ MỤC] data/{d.name}/  ({len(names)} mục)")
        for nm in names[:60]:
            out.append(f"    - {nm}")
        if len(names) > 60:
            out.append(f"    ... và {len(names) - 60} mục nữa")
    out.append("")
    out.append(f"[FILE] {len(files)} file trong data/ (tên | dung lượng | sửa lần cuối):")
    for e in files:
        out.append(f"  - {e.name} | {human(e.stat().st_size)} | {mtime(e.path)}")
    out.append("")
    out.append("TRÍCH NỘI DUNG CÁC FILE NHỎ:")
    for e in files:
        ext = os.path.splitext(e.name)[1].lower()
        size = e.stat().st_size
        if ext not in (".csv", ".json", ".txt", ".md"):
            continue
        out.append("")
        out.append(f"--- data/{e.name} ({human(size)}) ---")
        try:
            if ext == ".json" and size <= 8_000:
                out.append(read_text(e.path))
            elif ext in (".csv", ".txt") and size <= 8_000:
                out.append("\n".join(read_text(e.path).splitlines()[:60]))
            else:
                with open(e.path, "r", encoding="utf-8-sig", errors="replace") as f:
                    head = [next(f, "") .rstrip("\n")[:250] for _ in range(6)]
                nrows = 0
                if size <= 60_000_000:
                    with open(e.path, "rb") as f:
                        nrows = sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(1 << 20), b""))
                out.append(f"(hiển thị 6 dòng đầu; tổng ~{nrows} dòng)")
                out += [h for h in head if h]
        except Exception as ex:
            out.append(f"(không đọc được: {ex})")
    return "\n".join(out)


def pdf_text(p):
    try:
        from pypdf import PdfReader  # pip install pypdf (tuy chon)
        r = PdfReader(p)
        return "\n".join((pg.extract_text() or "") for pg in r.pages)
    except Exception:
        return None


def write_report(code_files, doc_files, skipped):
    L = []
    L.append(sep(f"TỔNG QUAN ĐỒ ÁN WEBGIS - phục vụ viết báo cáo Word\nThư mục gốc: {ROOT}\nXuất lúc: {NOW}"))
    L.append("File này mô tả cấu trúc, công nghệ, quy trình xử lý dữ liệu/mô hình, API, CSDL và README của đồ án.\n"
             "Dùng làm tư liệu để viết báo cáo; mã nguồn đầy đủ nằm ở các file DOLOI_code_partXX.txt.\n")

    L.append(sep("1. CẤU TRÚC THƯ MỤC", "-"))
    L.append(os.path.basename(ROOT) + "/")
    L += tree_lines(ROOT)
    L.append("")

    L.append(sep("2. THỐNG KÊ MÃ NGUỒN", "-"))
    L.append(stats(code_files))
    L.append("")

    L.append(sep("3. CÔNG NGHỆ / THƯ VIỆN", "-"))
    for sub in ("backend", "frontend"):
        pj = os.path.join(ROOT, sub, "package.json")
        if os.path.isfile(pj):
            L.append(f"[{sub}/package.json]")
            L.append(package_json_info(pj))
            L.append("")
    for nm in ("environment.yml", "requirements-dev.txt", "pytest.ini", "Makefile"):
        p = os.path.join(ROOT, nm)
        if os.path.isfile(p):
            L.append(f"[{nm}]")
            L.append(redact(read_text(p), os.path.splitext(nm)[1].lower()))
            L.append("")
    for nm in ("docker-compose.yml", "sql/martin.yaml"):
        p = os.path.join(ROOT, *nm.split("/"))
        if os.path.isfile(p):
            L.append(f"[{nm}]")
            L.append(redact(read_text(p), ".yml"))
            L.append("")

    L.append(sep("4. PIPELINE XỬ LÝ DỮ LIỆU & MÔ HÌNH (thư mục scripts/)", "-"))
    all_mods = set()
    sdir = os.path.join(ROOT, "scripts")
    if os.path.isdir(sdir):
        for fn in sorted(os.listdir(sdir)):
            if not fn.endswith(".py"):
                continue
            p = os.path.join(sdir, fn)
            summ, mods = py_summary(p)
            all_mods |= mods
            n = read_text(p).count("\n") + 1
            L.append(f"* scripts/{fn}  ({human(os.path.getsize(p))}, {n} dòng, sửa {mtime(p)})")
            L.append(summ)
            L.append("")
    std = getattr(sys, "stdlib_module_names", set())
    third = sorted(m for m in all_mods if m not in std and not m.startswith("_"))
    if third:
        L.append("Thư viện Python bên thứ ba được import trong scripts/ (tham khảo): " + ", ".join(third))
        L.append("")

    L.append(sep("5. API BACKEND (Express)", "-"))
    bdir = os.path.join(ROOT, "backend")
    if os.path.isdir(bdir):
        for fn in sorted(os.listdir(bdir)):
            if fn.endswith(".js"):
                p = os.path.join(bdir, fn)
                found = []
                for i, ln in enumerate(read_text(p).splitlines(), 1):
                    m = ROUTE_RE.search(ln)
                    if m:
                        found.append(f"    dòng {i:>4}: {m.group(1).upper():<6} {m.group(3)}")
                if found:
                    L.append(f"* backend/{fn}")
                    L += found
                    L.append("")
        oa = os.path.join(bdir, "openapi.yaml")
        if os.path.isfile(oa):
            L.append("* backend/openapi.yaml - các đường dẫn đã khai báo:")
            for ln in read_text(oa).splitlines():
                if re.match(r"^  /[^\s:]*:\s*$", ln):
                    L.append("    " + ln.strip())
            L.append("")

    L.append(sep("6. CƠ SỞ DỮ LIỆU (PostGIS / SQL)", "-"))
    for p in code_files:
        if p.lower().endswith(".sql"):
            L.append(f"* {rel(p)}")
            for i, ln in enumerate(read_text(p).splitlines(), 1):
                m = SQL_RE.search(ln)
                if m:
                    L.append(f"    dòng {i:>4}: {ln.strip()[:140]}")
            L.append("")

    L.append(sep("7. FRONTEND (thư mục frontend/src)", "-"))
    src = os.path.join(ROOT, "frontend", "src")
    if os.path.isdir(src):
        for p in walk_files(src):
            L.append(f"  {rel(p)}  ({human(os.path.getsize(p))})")
    L.append("")

    L.append(sep("8. DỮ LIỆU (thư mục data/) - danh sách & trích kết quả", "-"))
    L.append(data_inventory())
    L.append("")

    L.append(sep("9. TÀI LIỆU README (toàn văn)", "-"))
    for p in doc_files:
        L.append(sep(f"README: {rel(p)}  ({human(os.path.getsize(p))})", "~", 80))
        L.append(redact(read_text(p), ".md"))
        L.append("")
    for p in walk_files(ROOT):
        if p.lower().endswith(".pdf") and os.path.dirname(p) == ROOT:
            t = pdf_text(p)
            if t:
                L.append(sep(f"PDF: {rel(p)} (trích văn bản)", "~", 80))
                L.append(t)
            else:
                L.append(f"[PDF {rel(p)} - không trích được text (cài 'pip install pypdf' hoặc gửi kèm file PDF)]")
            L.append("")

    L.append(sep("10. FILE BỊ BỎ QUA", "-"))
    for rp, why in skipped:
        L.append(f"  - {rp}  ({why})")

    name = "BAOCAO_tong_quan.txt"
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return name


# ----------------------------- MAIN ------------------------------------
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if not os.path.isdir(ROOT):
        print(f"Không thấy thư mục: {ROOT}")
        sys.exit(1)
    os.makedirs(OUT, exist_ok=True)
    for fn in os.listdir(OUT):
        if fn.startswith(("DOLOI_", "BAOCAO_")) or fn == "DATN_export.zip":
            os.remove(os.path.join(OUT, fn))

    print(f"Thư mục gốc : {ROOT}")
    code_files, doc_files, skipped = collect()
    print(f"Tìm thấy    : {len(code_files)} file code, {len(doc_files)} README, {len(skipped)} file bỏ qua")

    parts = write_debug_parts(code_files, skipped)
    report = write_report(code_files, doc_files, skipped)

    zpath = os.path.join(OUT, "DATN_export.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for fn in [report] + parts:
            z.write(os.path.join(OUT, fn), fn)

    print("\nXONG. Các file trong", OUT)
    print(f"  -> {report}   (gửi người viết báo cáo Word)")
    for fn in parts:
        print(f"  -> {fn}   ({human(os.path.getsize(os.path.join(OUT, fn)))})   (gửi Claude dò lỗi)")
    print(f"  -> DATN_export.zip   (nén tất cả)")
    print("\nLưu ý: .env và .cdsapirc đã bị bỏ qua tự động - ĐỪNG gửi 2 file này cho ai.")


if __name__ == "__main__":
    main()
