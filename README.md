# YouTube Shorts Bulk Scheduler (Windows)

A local Python project that uploads MP4 files from `videos/` and schedules them at fixed intervals using the official YouTube Data API.

## What it does
- Reads MP4 files in `videos/` (alphabetical order).
- Uses `metadata.csv` for optional per-video titles, descriptions and tags.
- Uploads videos as **private** with a future `publishAt` time.
- Schedules each video `interval_hours` after the previous one.
- Stores successful uploads in SQLite and skips files already recorded.
- Supports a dry run before uploading.

## 1. Requirements
- Windows 10/11
- Python 3.10+
- Internet connection during upload
- A YouTube channel
- Google Cloud OAuth Desktop credentials with YouTube Data API v3 enabled

## 2. Google API setup
1. Create a project at https://console.cloud.google.com/
2. Enable **YouTube Data API v3**.
3. Configure Google Auth Platform / OAuth consent screen.
4. Create an OAuth Client ID of type **Desktop app**.
5. Download the JSON and save it in this folder as `client_secret.json`.
6. If your OAuth app is in Testing mode, add your Google account as a test user. Testing-mode refresh tokens for external apps using YouTube scopes generally expire after 7 days; configure the app's publishing status appropriately for ongoing use.

Never share `client_secret.json` or `token.json`.
Temporary network errors during token refresh get up to three attempts. If all attempts fail, the scheduler reports the error; fix the network connection and rerun it.

## 3. Install
Open PowerShell in this project folder:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks activation, use:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 4. Add videos and metadata
Copy MP4 files into `videos/`.

For a starter CSV, copy `metadata.example.csv` to `metadata.csv`, then edit it:
```csv
filename,title,description,tags
clip01.mp4,My first Short,"Description #Shorts","shorts,funny,video"
clip02.mp4,My second Short,"Another description","shorts,gaming"
```
If a video is missing from the CSV, its filename (without extension) becomes its title and default description/tags are used.

The local `metadata.csv`, videos, OAuth credentials, upload database, logs, and virtual environment are excluded from Git.

Keep titles within YouTube's title limit. Review descriptions, tags, audience settings, copyright, and synthetic-media disclosures yourself.

## 5. Configure schedule
Edit `config.json`:
- `interval_hours`: set to `5`.
- `first_publish_at`: set a future local timestamp with UTC offset.
  India example: `"2026-11-21T09:00:00+05:30"`.
- `videos_folder`: normally leave as `videos`.

The scheduler requires a future time. It will refuse to schedule a time in the past.

## 6. Test first
```powershell
python scheduler.py --dry-run
```

This does not upload anything. Check the proposed order and publication times.

## 7. Upload and schedule
```powershell
python scheduler.py
```
The first run opens a browser for Google sign-in and YouTube permission. Choose the correct channel/account. After authentication, the program uploads and schedules each queued MP4. Keep the PC awake and connected until the batch finishes.

YouTube receives each video as private with `status.publishAt`; YouTube handles publication at the scheduled time. The local computer does not need to stay on after the upload and scheduling are confirmed.

## 8. Your 200-video plan
- The project is configured for a 5-hour interval.
- It processes up to 100 videos per execution by default (`upload_batch_limit` in `config.json`).
- For 200 videos, run the first batch, then run the script again after the daily API upload allowance resets / on the next day.
- The second batch automatically schedules after the latest scheduled video recorded in SQLite. Do not delete `scheduler.db`.
- 200 videos at 5-hour intervals span 1,000 hours (41 days and 16 hours) from the first to last scheduled slot.

## 9. Run again safely
```powershell
python scheduler.py
```
Files already successfully uploaded are skipped. To schedule newly added files, update `first_publish_at` to a future time. Existing scheduled videos are not changed.

## 10. Windows Task Scheduler (optional)
For a recurring folder check:
1. Open Windows Task Scheduler → Create Basic Task.
2. Choose a daily trigger (or logon trigger).
3. Program: full path to `.venv\Scripts\python.exe`.
4. Arguments: full path to `scheduler.py`.
5. Start in: project folder.
6. Set the task to run only when network access is available and configure retry on failure.

Do not run overlapping copies of the script. For the initial bulk schedule, run it manually and inspect the dry run first.

## Notes and limitations
- YouTube Data API upload quota is separate from other API quota. Check your project's current quota in Google Cloud Console.
- Your channel may have separate daily upload limits.
- A video must be eligible for Shorts; generally vertical or square, up to 3 minutes, subject to YouTube's current Shorts rules.
- API scheduling requires the video to be private and not previously published.
- Uploading does not guarantee recommendation, views, or monetization.
- This tool does not generate thumbnails, captions, or metadata with AI.
- Avoid misleading metadata, repetitive spam, copyrighted material you do not have rights to, and automated mass posting that violates YouTube policies.


## Your selected configuration
- Bulk scheduling
- Windows laptop
- CSV metadata
- 5-hour publishing interval
- 200 source videos
- No paid hosting or subscription

The scheduler only schedules videos after upload. Your laptop must stay awake and online during upload; it can be off after YouTube confirms the scheduled videos.
