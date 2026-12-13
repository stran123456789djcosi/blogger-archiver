"""按索引把待下载媒体拉到 downloads/<blogger>/<tweet_id>/，并更新状态。

文件名：<seq 两位>_<type>.<ext>，如 01_photo.jpg、02_video.mp4。
帖子的全部媒体下载完成（或本身无媒体）后，posts.status 置 downloaded。
"""
import asyncio
import re
from pathlib import Path
from urllib.parse import urlsplit

import db

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
# 2026-12-09 实测：本机 httpx 经出口代理请求 video.twimg.com / pbs.twimg.com
# 会被代理直接 403（httpcore.ProxyError），而 curl 同 URL 每次都 200（42MB
# 视频实测通过）；原因未完全查明（同环境、同凭证、同请求头下 curl 通、
# httpx/裸 socket 不通），故下载改走 curl 子进程，每文件一个新进程。
# 串行 + 每文件间隔 2 秒，296 个文件预计 30~60 分钟跑完。
BETWEEN_FILES_DELAY = 2.0


def _ext_of(url: str, content_type: str | None) -> str:
    path = urlsplit(url).path
    m = re.search(r"\.([A-Za-z0-9]{2,5})$", path)
    if m:
        return m.group(1).lower()
    if content_type:
        sub = content_type.split("/")[-1].split(";")[0].strip()
        if sub:
            return {"jpeg": "jpg"}.get(sub, sub)
    return "bin"


async def _download_one(url: str, dest: Path) -> int:
    """用 curl 子进程下载到 .part，成功后改名，返回字节数。失败重试 2 次。"""
    part = dest.with_suffix(dest.suffix + ".part")
    last_err = ""
    for attempt in range(3):
        if part.exists():
            part.unlink()
        proc = await asyncio.create_subprocess_exec(
            "curl", "-f", "-L", "-s", "-S",
            "--max-time", "600",
            "-A", UA["User-Agent"],
            "-o", str(part), url,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, err = await proc.communicate()
        last_err = err.decode(errors="replace").strip()[:200]
        if proc.returncode == 0 and part.exists() and part.stat().st_size > 0:
            size = part.stat().st_size
            part.replace(dest)
            return size
        await asyncio.sleep(5.0 * (attempt + 1))
    raise RuntimeError(f"下载失败 {url}: curl exit={proc.returncode} {last_err}")


async def download_pending(blogger: str | None = None,
                           newest_posts: int | None = None,
                           tweet_ids: list[str] | None = None) -> dict:
    """下载待下载媒体。

    newest_posts: 只处理最新 N 帖（按发布时间倒序）；tweet_ids: 只处理指定帖。
    返回统计 dict。
    """
    conn = db.connect()
    try:
        sql = """
            SELECT m.id AS media_id, m.tweet_id, m.seq, m.type, m.source_url,
                   p.id AS post_id, b.username AS blogger
            FROM media m
            JOIN posts p ON p.id = m.post_id
            JOIN bloggers b ON b.id = p.blogger_id
            WHERE m.status IN ('pending', 'failed')
        """
        params: list = []
        if blogger:
            sql += " AND b.username = ?"
            params.append(blogger.lstrip("@"))
        if tweet_ids:
            sql += f" AND m.tweet_id IN ({','.join('?' * len(tweet_ids))})"
            params.extend(tweet_ids)
        sql += " ORDER BY p.created_at DESC, m.seq ASC"
        rows = conn.execute(sql, params).fetchall()

        if newest_posts is not None:
            keep, seen_posts = [], set()
            for r in rows:
                if r["tweet_id"] not in seen_posts:
                    if len(seen_posts) >= newest_posts:
                        continue
                    seen_posts.add(r["tweet_id"])
                keep.append(r)
            rows = keep

        stats = {"files": 0, "bytes": 0, "failed": 0, "files_detail": []}

        async def job(row):
            dest_dir = db.DOWNLOADS_DIR / row["blogger"] / row["tweet_id"]
            dest_dir.mkdir(parents=True, exist_ok=True)
            ext = _ext_of(row["source_url"], None)
            dest = dest_dir / f"{row['seq']:02d}_{row['type']}.{ext}"
            try:
                size = await _download_one(row["source_url"], dest)
            except Exception as e:  # noqa: BLE001
                conn.execute("UPDATE media SET status='failed' WHERE id=?", (row["media_id"],))
                conn.commit()
                stats["failed"] += 1
                stats["files_detail"].append({"file": str(dest), "error": str(e)})
            else:
                conn.execute(
                    "UPDATE media SET status='downloaded', local_path=?, file_size=? WHERE id=?",
                    (str(dest.relative_to(db.ROOT)), size, row["media_id"]),
                )
                conn.commit()
                stats["files"] += 1
                stats["bytes"] += size
                stats["files_detail"].append(
                    {"file": str(dest.relative_to(db.ROOT)), "bytes": size})
            # 串行 + 间隔：避免连续请求触发 CDN 403 限流
            await asyncio.sleep(BETWEEN_FILES_DELAY)

        # 串行逐个下载（不用 gather 并发），配合间隔控制请求速率
        for r in rows:
            await job(r)

        # 帖子收尾：无待下载/失败媒体的帖子标 downloaded（含无媒体帖）
        conn.execute(
            """UPDATE posts SET status='downloaded'
               WHERE status='fetched' AND id NOT IN (
                   SELECT post_id FROM media WHERE status IN ('pending', 'failed'))"""
        )
        conn.commit()
        stats["posts_downloaded_total"] = conn.execute(
            "SELECT COUNT(*) FROM posts WHERE status='downloaded'").fetchone()[0]
        return stats
    finally:
        conn.close()
