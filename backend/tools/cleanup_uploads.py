"""上传件定期清理（PRD v1.1 D2）。

删除 data/uploads 目录下超过 N 天（默认 7 天）的上传文件，
防止历史 Excel 无限累积占用磁盘。IGV 当前使用中的文件
（config.json 的 last_data_path）会被保留。

用法（由 systemd timer 每周触发）：
    python tools/cleanup_uploads.py
    python tools/cleanup_uploads.py --days 7 --dry-run

环境变量：
    CLEANUP_DAYS  保留天数，默认 7
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

# 复用 paths 定位上传目录
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.core.paths import get_uploads_dir, get_app_dir  # noqa: E402


def protected_path() -> str:
    """IGV 当前使用的数据文件，不清理。"""
    try:
        cfg = get_app_dir() / "app" / "igv" / "config.json"
        data = json.loads(cfg.read_text(encoding="utf-8"))
        return os.path.basename(data.get("last_data_path", ""))
    except Exception:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="清理过期上传件")
    ap.add_argument("--days", type=int, default=int(os.environ.get("CLEANUP_DAYS", "7")))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    upload_dir = Path(str(get_uploads_dir()))
    cutoff = time.time() - args.days * 86400
    protected = protected_path()
    removed, kept = 0, 0

    for f in upload_dir.iterdir():
        if not f.is_file():
            continue
        if protected and f.name == protected:
            kept += 1
            continue
        if f.stat().st_mtime < cutoff:
            if not args.dry_run:
                try:
                    f.unlink()
                except Exception as e:
                    print("删除失败 %s: %s" % (f.name, e))
                    continue
            print("删除: %s" % f.name)
            removed += 1
        else:
            kept += 1

    print("清理完成：删除 %d，保留 %d（阈值 %d 天）" % (removed, kept, args.days))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
