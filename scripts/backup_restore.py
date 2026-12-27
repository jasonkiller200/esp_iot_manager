"""
企業級備份與還原工具（支援 PostgreSQL pg_dump 與 SQLite 線上熱備份 + 韌體上傳目錄）

用法：
  python backup_restore.py backup --keep-days 14
  python backup_restore.py restore --file backups/esp_iot_backup_20261227_190000.zip
"""

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from datetime import timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from config import Config
from app.time_utils import now_taipei_naive

BACKUP_DIR = os.getenv("BACKUP_DIR", os.path.join(ROOT, "backups"))
UPLOAD_DIR = os.path.abspath(Config.UPLOAD_FOLDER)


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)


def _resolve_sqlite_path(db_uri):
    if db_uri.startswith("sqlite:////"):
        return db_uri[len("sqlite:///") :]
    if db_uri.startswith("sqlite:///"):
        rel = db_uri[len("sqlite:///") :]
        if os.path.isabs(rel):
            return rel
        candidate = os.path.join(ROOT, "instance", rel)
        return candidate if os.path.exists(candidate) else os.path.join(ROOT, rel)
    return None


def _backup_sqlite_hot(sqlite_path, dest_path):
    """使用 SQLite Online Backup API 進行熱備份，避免 WAL/並發寫入損毀。"""
    src = sqlite3.connect(sqlite_path, timeout=30)
    dst = sqlite3.connect(dest_path)
    try:
        with dst:
            src.backup(dst)
        check = dst.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError(f"SQLite backup integrity_check failed: {check}")
    finally:
        dst.close()
        src.close()


def _prune_old_backups(keep_days):
    if keep_days <= 0 or not os.path.isdir(BACKUP_DIR):
        return 0
    cutoff_ts = (now_taipei_naive() - timedelta(days=keep_days)).timestamp()
    removed = 0
    for name in os.listdir(BACKUP_DIR):
        if not name.startswith("esp_iot_backup_") or not name.endswith(".zip"):
            continue
        fp = os.path.join(BACKUP_DIR, name)
        if os.path.isfile(fp) and os.path.getmtime(fp) < cutoff_ts:
            os.remove(fp)
            removed += 1
    return removed


def backup(keep_days=14):
    ensure_dir(BACKUP_DIR)
    ts = now_taipei_naive().strftime("%Y%m%d_%H%M%S")
    out_file = os.path.join(BACKUP_DIR, f"esp_iot_backup_{ts}.zip")
    db_uri = Config.SQLALCHEMY_DATABASE_URI

    with tempfile.TemporaryDirectory() as tmpdir:
        with zipfile.ZipFile(out_file, "w", zipfile.ZIP_DEFLATED) as zf:
            if db_uri.startswith(("postgresql://", "postgresql+psycopg://", "postgres://")):
                pg_url = db_uri.replace("postgresql+psycopg://", "postgresql://")
                dump_file = os.path.join(tmpdir, "database.dump")
                subprocess.run(
                    ["pg_dump", "-Fc", "-f", dump_file, pg_url],
                    check=True,
                )
                zf.write(dump_file, arcname="db/database.dump")
            else:
                sqlite_path = _resolve_sqlite_path(db_uri)
                if sqlite_path and os.path.exists(sqlite_path):
                    hot_copy = os.path.join(tmpdir, "devices.db")
                    _backup_sqlite_hot(sqlite_path, hot_copy)
                    zf.write(hot_copy, arcname="db/devices.db")

            if os.path.isdir(UPLOAD_DIR):
                for root, _, files in os.walk(UPLOAD_DIR):
                    for fname in files:
                        fp = os.path.join(root, fname)
                        rel = os.path.relpath(fp, UPLOAD_DIR)
                        zf.write(fp, arcname=os.path.join("firmware_uploads", rel))

    pruned = _prune_old_backups(keep_days)
    print({"status": "ok", "backup_file": out_file, "pruned_old_backups": pruned})


def _safe_extract_member(zf, member_name, rel_name, dest_root):
    dest_root_real = os.path.realpath(dest_root)
    target = os.path.realpath(os.path.join(dest_root_real, rel_name))
    if not target.startswith(dest_root_real + os.sep):
        raise ValueError(f"Unsafe path in archive: {member_name}")
    ensure_dir(os.path.dirname(target))
    with zf.open(member_name) as src, open(target, "wb") as dst:
        shutil.copyfileobj(src, dst)


def restore(file_path):
    if not os.path.exists(file_path):
        raise FileNotFoundError(file_path)

    db_uri = Config.SQLALCHEMY_DATABASE_URI
    ensure_dir(UPLOAD_DIR)

    with tempfile.TemporaryDirectory() as tmpdir:
        with zipfile.ZipFile(file_path, "r") as zf:
            names = zf.namelist()

            if "db/database.dump" in names:
                if not db_uri.startswith(("postgresql://", "postgresql+psycopg://", "postgres://")):
                    raise RuntimeError("Backup contains PostgreSQL dump, but DATABASE_URL is not PostgreSQL")
                pg_url = db_uri.replace("postgresql+psycopg://", "postgresql://")
                dump_path = os.path.join(tmpdir, "database.dump")
                with zf.open("db/database.dump") as src, open(dump_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                subprocess.run(
                    ["pg_restore", "--clean", "--if-exists", "-d", pg_url, dump_path],
                    check=True,
                )
            elif "db/devices.db" in names or "instance/devices.db" in names:
                arc_name = "db/devices.db" if "db/devices.db" in names else "instance/devices.db"
                sqlite_path = _resolve_sqlite_path(db_uri)
                if not sqlite_path:
                    raise RuntimeError("Cannot resolve target SQLite path from DATABASE_URL")
                ensure_dir(os.path.dirname(sqlite_path))
                temp_db = sqlite_path + ".restore_tmp"
                with zf.open(arc_name) as src, open(temp_db, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.replace(temp_db, sqlite_path)

            for name in names:
                if not name.startswith("firmware_uploads/") or name.endswith("/"):
                    continue
                rel_name = name[len("firmware_uploads/") :]
                _safe_extract_member(zf, name, rel_name, UPLOAD_DIR)

    print({"status": "ok", "restored_from": file_path})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backup and restore utility")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_backup = sub.add_parser("backup", help="Create hot backup zip")
    p_backup.add_argument("--keep-days", type=int, default=14, help="Retention days")

    p_restore = sub.add_parser("restore", help="Restore from backup zip (stop services first)")
    p_restore.add_argument("--file", required=True, help="Backup zip file path")

    args = parser.parse_args()
    if args.cmd == "backup":
        backup(keep_days=args.keep_days)
    elif args.cmd == "restore":
        restore(args.file)
