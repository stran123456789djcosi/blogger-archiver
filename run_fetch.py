"""命令行入口：抓取博主全部帖子入库 → 下载全部待下载媒体。

用法：
  .venv/bin/python run_fetch.py someuser                  # 抓取 + 下载全部
  .venv/bin/python run_fetch.py someuser --fetch-only     # 只抓取入库
  .venv/bin/python run_fetch.py someuser --download-only --newest 3
  .venv/bin/python run_fetch.py someuser --limit 50       # 抓取时最多取 50 帖
"""
import argparse
import asyncio
import sys

import downloader
import fetcher


def fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


async def main() -> int:
    ap = argparse.ArgumentParser(description="博主帖子抓取 + 媒体下载")
    ap.add_argument("username", help="博主用户名（可带 @）")
    ap.add_argument("--fetch-only", action="store_true", help="只抓取入库，不下载")
    ap.add_argument("--download-only", action="store_true", help="只下载，不抓取")
    ap.add_argument("--limit", type=int, default=-1, help="抓取帖数上限（-1=全部）")
    ap.add_argument("--newest", type=int, default=None,
                    help="下载时只处理最新 N 帖的媒体（默认全部）")
    args = ap.parse_args()

    username = args.username.lstrip("@")

    if not args.download_only:
        fs = await fetcher.fetch_blogger(username, limit=args.limit)
        print(f"[抓取] @{fs['username']} (id={fs['user_id']})："
              f"本轮取到 {fs['seen']} 帖，新增入库 {fs['new']}，"
              f"已存在跳过 {fs['skipped_existing']}，索引共 {fs['total_in_index']} 帖")

    if not args.fetch_only:
        ds = await downloader.download_pending(blogger=username, newest_posts=args.newest)
        print(f"[下载] 新下载文件 {ds['files']} 个，失败 {ds['failed']} 个，"
              f"总大小 {fmt_size(ds['bytes'])}；"
              f"索引中已完成下载的帖子共 {ds['posts_downloaded_total']} 帖")
        for d in ds["files_detail"]:
            if "error" in d:
                print(f"  ✗ {d['file']}: {d['error']}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
