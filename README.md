# Blogger Archiver

A small personal tool for archiving a creator's posts from X (Twitter):
fetch the full timeline, index every post in SQLite, and download the
original media files (full-size photos and highest-bitrate videos).

Built for personal archiving and offline backup of creators you follow.

## Features

- **Incremental indexing** — posts are stored in SQLite by tweet ID;
  already-indexed posts are skipped, so re-runs only fetch what's new.
- **Original media** — photo URLs are rewritten to `name=orig` for
  full resolution; videos use the highest available bitrate variant.
- **Retweet aware** — self-retweets are recorded with the original
  author and original post ID, and media is taken from the original post.
- **Resumable downloads** — media downloads track per-file status in
  the database, so an interrupted run picks up where it left off.

## How it works

```
run_fetch.py   CLI entry point (fetch / download / both)
fetcher.py     timeline fetching via twscrape, media extraction
downloader.py  media downloading with status tracking
db.py          SQLite schema and helpers
```

## Usage

Requires Python 3.10+ and a logged-in X session for
[twscrape](https://github.com/vladkens/twscrape) (see its docs for
account setup — credentials are read from twscrape's own account pool,
never hard-coded here).

```bash
pip install twscrape
python run_fetch.py someuser                 # fetch + download everything
python run_fetch.py someuser --fetch-only    # index only
python run_fetch.py someuser --download-only --newest 3
python run_fetch.py someuser --limit 50      # cap fetched posts
```

Downloaded media lands in `downloads/<username>/`, the index in
`data/archive.db`.

## Roadmap

- Upload archived posts to a private Telegram supergroup (one topic
  per creator), then delete local media and keep only the index.
- Scheduled incremental checks for new posts.
- Support for additional platforms.

## License

MIT
