# -*- coding: utf-8 -*-
"""
Gom toan bo code du an thanh cac file .txt, moi file <= 39 MB (an toan duoi muc 40 MB)
De gui cho AI agent kiem tra / sua loi.

Cach dung:
  1. Copy file nay vao thu muc DoAnTotNghiep (cung cap voi backend, frontend,...)
  2. Mo PowerShell / CMD tai thu muc do va chay:
        python pack_project.py
     hoac chi dinh thu muc khac:
        python pack_project.py "D:\\DATN_1150080056_NguyenTranMinhKhang_K11-DH-TNMT\\DoAnTotNghiep"
  3. Ket qua nam trong thu muc _packed_txt : project_part_001.txt, project_part_002.txt, ...

Luu y bao mat:
  - File .env bi BO QUA co chu dich (chua mat khau / API key). Chi gom .env.example
  - File nhi phan (anh, pdf, zip, shapefile, tif...) bi bo qua, chi ghi ten vao _packed_txt/_skipped.txt
"""
import os
import sys
from pathlib import Path

MAX_BYTES = 24 * 1024 * 1024  # 39 MB, de duong duoi 40 MB

EXCLUDE_DIRS = {
    ".git", ".pytest_cache", "__pycache__", "node_modules", ".venv", "venv",
    "env", ".idea", ".vscode", "dist", "build", "_export", "_packed_txt",
    "data_backup_20261123", ".mypy_cache", ".ruff_cache",
}
EXCLUDE_FILES = {".env"}  # chua secret, KHONG gui cho agent
BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svgz",
    ".pdf", ".zip", ".rar", ".7z", ".tar", ".gz",
    ".exe", ".dll", ".so", ".pyc", ".pyo", ".class", ".o",
    ".shp", ".shx", ".dbf", ".prj", ".tif", ".tiff", ".geojson.gz",
    ".mp4", ".mp3", ".wav", ".mov", ".db", ".sqlite", ".sqlite3",
    ".woff", ".woff2", ".ttf", ".eot", ".map",
    ".xlsx", ".xls", ".docx", ".pptx", ".bin", ".dat", ".lock",
}

def is_text_file(path: Path) -> bool:
    if path.suffix.lower() in BINARY_EXTS:
        return False
    if path.name in EXCLUDE_FILES:
        return False
    return True

def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent
    out_dir = root / "_packed_txt"
    out_dir.mkdir(exist_ok=True)

    files = []
    skipped = []
    for dirpath, dirnames, filenames in os.walk(root):
        # loai thu muc khong can + khong di vao thu muc output
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS and Path(dirpath, d) != out_dir]
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if p.resolve() == Path(__file__).resolve():
                continue
            if not is_text_file(p):
                skipped.append(str(p.relative_to(root)))
                continue
            files.append(p)
    files.sort()

    part_no = 1
    current_size = 0
    out = None

    def open_new_part():
        nonlocal part_no, current_size, out
        if out:
            out.close()
        path = out_dir / f"project_part_{part_no:03d}.txt"
        out = open(path, "w", encoding="utf-8", newline="\n")
        current_size = 0
        print(f"-> Dang tao {path.name}")
        part_no += 1
        return out

    out = open_new_part()
    total_files = 0
    for p in files:
        rel = p.relative_to(root).as_posix()
        try:
            text = p.read_text(encoding="utf-8", errors="strict")
        except Exception:
            try:
                text = p.read_text(encoding="utf-8-sig", errors="replace")
            except Exception as e:
                skipped.append(f"{rel}  (khong doc duoc: {e})")
                continue

        block = f"\n\n{'='*80}\nFILE: {rel}\n{'='*80}\n" + text
        data_size = len(block.encode("utf-8"))

        # File don le lon hon ca 1 part -> cat nho theo doan
        if data_size > MAX_BYTES:
            for i in range(0, len(block), MAX_BYTES // 2):
                chunk = block[i:i + MAX_BYTES // 2]
                chunk_size = len(chunk.encode("utf-8"))
                if current_size + chunk_size > MAX_BYTES:
                    out = open_new_part()
                out.write(chunk)
                current_size += chunk_size
            total_files += 1
            continue

        if current_size + data_size > MAX_BYTES:
            out = open_new_part()
        out.write(block)
        current_size += data_size
        total_files += 1

    if out:
        out.close()

    (out_dir / "_skipped.txt").write_text(
        "CAC FILE BI BO QUA (nhi phan / .env / khong doc duoc):\n" + "\n".join(skipped),
        encoding="utf-8",
    )
    print(f"\nXONG! Da gom {total_files} file thanh {part_no-1} file txt trong: {out_dir}")
    print(f"Moi file <= 39 MB. File bi bo qua xem: {out_dir / '_skipped.txt'}")
    print("Gui lan luot tung project_part_*.txt cho agent, kem loi nhan loi ban gap.")

if __name__ == "__main__":
    main()
