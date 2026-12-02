import argparse
import csv
import hashlib
import json
import logging
import mimetypes
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dateutil.parser import isoparse
from google.auth.exceptions import TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

BASE = Path(__file__).resolve().parent
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v"}

def load_config():
    return json.loads((BASE / "config.json").read_text(encoding="utf-8"))

def setup_logging():
    log_dir = BASE / "logs"
    log_dir.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "scheduler.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

def connect_db(path):
    db = sqlite3.connect(path)
    db.execute("""
        CREATE TABLE IF NOT EXISTS uploads (
            file_hash TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            video_id TEXT NOT NULL,
            publish_at TEXT NOT NULL,
            uploaded_at TEXT NOT NULL
        )
    """)
    db.commit()
    return db

def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def load_metadata(csv_path):
    data = {}
    if not csv_path.exists():
        return data
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            filename = (row.get("filename") or "").strip()
            if filename:
                data[filename.lower()] = row
    return data

def get_credentials(config):
    token_path = BASE / config["token_file"]
    client_path = BASE / config["oauth_client_file"]
    if not client_path.exists():
        raise FileNotFoundError(
            f"Missing {client_path.name}. Download OAuth Desktop credentials "
            "from Google Cloud and save them in the project folder."
        )
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        for attempt in range(3):
            try:
                creds.refresh(Request())
                break
            except TransportError:
                if attempt == 2:
                    raise
                delay = 2 ** (attempt + 1)
                logging.warning(
                    "Temporary network error while refreshing credentials; "
                    "retrying in %d seconds (%d/3).",
                    delay,
                    attempt + 1,
                )
                time.sleep(delay)
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(str(client_path), SCOPES)
        creds = flow.run_local_server(port=0, prompt="consent")
        token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds

def parse_publish_time(value):
    dt = isoparse(value)
    if dt.tzinfo is None:
        raise ValueError("first_publish_at must include a UTC offset, e.g. +05:30.")
    return dt

def main():
    parser = argparse.ArgumentParser(description="Bulk upload and schedule YouTube videos.")
    parser.add_argument("--dry-run", action="store_true", help="Show schedule without uploading.")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of new videos (0 = all).")
    args = parser.parse_args()

    config = load_config()
    setup_logging()

    videos_dir = BASE / config["videos_folder"]
    videos_dir.mkdir(exist_ok=True)
    csv_path = BASE / config["metadata_csv"]
    db_path = BASE / config["database"]
    interval = int(config["interval_hours"])
    if interval < 1:
        raise ValueError("interval_hours must be at least 1.")

    first_time = parse_publish_time(config["first_publish_at"])

    metadata = load_metadata(csv_path)
    videos = sorted(
        p for p in videos_dir.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    )
    if not videos:
        logging.info("No video files found in %s", videos_dir)
        return

    db = connect_db(db_path)
    pending = []
    for path in videos:
        file_hash = sha256_file(path)
        exists = db.execute(
            "SELECT video_id FROM uploads WHERE file_hash=?", (file_hash,)
        ).fetchone()
        if not exists:
            pending.append((path, file_hash))

    # Resume safely: append new videos after the latest scheduled item already in SQLite.
    latest = db.execute("SELECT MAX(publish_at) FROM uploads").fetchone()[0]
    if latest:
        latest_dt = isoparse(latest)
        first_time = latest_dt + timedelta(hours=interval)
    else:
        if first_time <= datetime.now(timezone.utc):
            raise ValueError("first_publish_at must be in the future. Update config.json.")

    # Keep each execution to a conservative batch size; rerun on the next day for remaining files.
    configured_limit = int(config.get("upload_batch_limit", 100))
    if configured_limit > 0:
        pending = pending[:configured_limit]
    if args.limit > 0:
        pending = pending[:args.limit]
    if not pending:
        logging.info("No new videos to upload.")
        db.close()
        return

    schedule = []
    for index, (path, file_hash) in enumerate(pending):
        publish_at = first_time + timedelta(hours=interval * index)
        schedule.append((path, file_hash, publish_at))

    logging.info("%d new video(s) in this batch.", len(schedule))
    for index, (path, _, publish_at) in enumerate(schedule, start=1):
        logging.info("%02d. %s -> %s", index, path.name, publish_at.isoformat())

    if args.dry_run:
        logging.info("Dry run complete. Nothing was uploaded.")
        db.close()
        return

    service = build("youtube", "v3", credentials=get_credentials(config))
    for index, (path, file_hash, publish_at) in enumerate(schedule, start=1):
        row = metadata.get(path.name.lower(), {})
        title = (row.get("title") or path.stem).strip()[:100]
        description = (row.get("description") or config["default_description"]).strip()
        raw_tags = row.get("tags")
        if raw_tags and raw_tags.strip():
            tags = [tag.strip() for tag in raw_tags.replace(";", ",").split(",") if tag.strip()]
        else:
            tags = config.get("default_tags", [])

        body = {
            "snippet": {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": str(config.get("category_id", "22")),
            },
            "status": {
                "privacyStatus": "private",
                "publishAt": publish_at.isoformat(timespec="seconds"),
            },
        }

        mime_type = mimetypes.guess_type(path.name)[0] or "video/mp4"
        media = MediaFileUpload(
            str(path), mimetype=mime_type, chunksize=8 * 1024 * 1024, resumable=True
        )

        logging.info("Uploading %d/%d: %s", index, len(schedule), path.name)
        try:
            request = service.videos().insert(
                part="snippet,status", body=body, media_body=media
            )
            response = None
            while response is None:
                status, response = request.next_chunk()
                if status:
                    logging.info("Upload progress: %.1f%%", status.progress() * 100)

            video_id = response["id"]
            db.execute(
                """INSERT OR IGNORE INTO uploads
                   (file_hash, filename, video_id, publish_at, uploaded_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    file_hash, path.name, video_id, publish_at.isoformat(),
                    datetime.now(timezone.utc).isoformat()
                ),
            )
            db.commit()
            logging.info(
                "Scheduled successfully: https://www.youtube.com/watch?v=%s at %s",
                video_id, publish_at.isoformat()
            )
        except HttpError as exc:
            logging.exception("YouTube API error for %s: %s", path.name, exc)
            logging.error("Stopping batch to avoid unexpected schedule gaps.")
            break
        except Exception:
            logging.exception("Upload failed for %s. Stopping batch.", path.name)
            break

    db.close()
    logging.info("Batch finished. Check logs/scheduler.log and YouTube Studio > Content.")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.exception("Fatal error: %s", exc)
        sys.exit(1)
