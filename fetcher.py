"""抓取指定博主的全部帖子并写入 SQLite 索引（增量：已入库的 tweet_id 跳过）。

自转推（RT @本人）同样记录，标 is_retweet=1 并记原帖作者/原帖ID，
后续归档环节再决定取舍。媒体只记 URL（原图 / 最高码率视频），不下载。
"""
import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from twscrape import API

import db


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _orig_photo_url(url: str) -> str:
    """pbs.twimg.com 图片 URL 改成原图尺寸（name=orig）。"""
    parts = urlsplit(url)
    q = dict(parse_qsl(parts.query))
    q["name"] = "orig"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), parts.fragment))


def extract_media(tweet) -> list[dict]:
    """从一条 Tweet 整理出媒体清单：[{seq, type, url}]，URL 为原图/最高码率。"""
    # 转推时媒体在原帖上；原帖 media 为空才用外层
    src = tweet
    rt = getattr(tweet, "retweetedTweet", None)
    if rt is not None:
        m = getattr(rt, "media", None)
        if m and (m.photos or m.videos or m.animated):
            src = rt
    media = getattr(src, "media", None)
    items: list[dict] = []
    if media is None:
        return items
    seq = 0
    for p in media.photos:
        seq += 1
        items.append({"seq": seq, "type": "photo", "url": _orig_photo_url(p.url)})
    for v in media.videos:
        seq += 1
        best = max(v.variants, key=lambda x: x.bitrate or 0, default=None)
        if best is not None:
            items.append({"seq": seq, "type": "video", "url": best.url})
    for a in media.animated:
        seq += 1
        items.append({"seq": seq, "type": "animated", "url": a.videoUrl})
    return items


def tweet_to_record(tweet) -> tuple[dict, list[dict]]:
    rt = getattr(tweet, "retweetedTweet", None)
    is_rt = rt is not None
    user = tweet.user
    rec = {
        "tweet_id": str(tweet.id),
        "author": getattr(user, "username", None),
        "is_retweet": is_rt,
        "orig_author": getattr(rt.user, "username", None) if is_rt else None,
        "orig_tweet_id": str(rt.id) if is_rt else None,
        "created_at": tweet.date.astimezone(timezone.utc).isoformat(timespec="seconds")
        if getattr(tweet, "date", None) else None,
        "text": tweet.rawContent or "",
        "like_count": tweet.likeCount,
        "retweet_count": tweet.retweetCount,
        "reply_count": tweet.replyCount,
        "quote_count": getattr(tweet, "quoteCount", None),
        "view_count": getattr(tweet, "viewCount", None),
        "url": getattr(tweet, "url", None)
        or f"https://x.com/{getattr(user, 'username', 'i')}/status/{tweet.id}",
    }
    return rec, extract_media(tweet)


async def fetch_blogger(username: str, limit: int = -1) -> dict:
    """全量抓取（limit=-1 取完为止），增量入库。返回统计 dict。"""
    username = username.lstrip("@").strip()
    api = API(str(db.ACCOUNTS_DB))
    user = await api.user_by_login(username)
    if user is None:
        raise RuntimeError(f"user_by_login 返回空：{username}")

    conn = db.connect()
    try:
        now = _now()
        blogger_id = db.upsert_blogger(
            conn, username, str(user.id), getattr(user, "displayname", None), now
        )
        before = db.count_posts(conn, blogger_id)

        seen = new = skipped = 0
        async for tweet in api.user_tweets(user.id, limit=limit):
            seen += 1
            rec, media_items = tweet_to_record(tweet)
            if db.insert_post(conn, blogger_id, rec, media_items, _now()):
                new += 1
            else:
                skipped += 1
        db.touch_blogger_fetch(conn, blogger_id, _now())
        after = db.count_posts(conn, blogger_id)
    finally:
        conn.close()
    return {
        "username": username,
        "user_id": str(user.id),
        "seen": seen,
        "new": new,
        "skipped_existing": skipped,
        "total_in_index": after,
        "was_in_index": before,
    }
