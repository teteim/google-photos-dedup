# Google Photos Duplicate Cleaner (google-photos-dedup)

**English** | [한국어](README.md)

iPhone Photos has a "Merge Duplicates" feature. Google Photos doesn't.
This tool analyzes your **Google Takeout** export on your own PC, finds photos that look the same, and — once you pick what to keep — **moves the duplicates to the Google Photos trash automatically**.

- No API key or Google Cloud project needed.
- On Windows, everything runs by **drag-and-drop** onto a `.bat` file.
- Your original files are never modified. Deleted items stay in the Google Photos trash for **30 days**.

> Real-world run: 88,617 photos → 16,004 duplicate groups → 13,219 near-identical copies removed

![Report page](docs/images/report.png)
*The report page groups similar photos. Green = keep, red = delete (suggested). Demo images.*

> ⚠️ The report page, console messages, and helper `.bat` files are currently in **Korean**. The Python scripts work in any locale; see the button-label note below for the delete step.

## Real-world results

Screens from an actual run on an 88,000-photo library (photos pixelated for privacy).

![Real result - very similar](docs/images/real_similar.png)

- **Group 1 · very similar**: the same post screenshotted twice, one minute apart. Same resolution and size, so only one is kept.
- **Group 2 · very similar**: the same moment uploaded twice under different file names (`IMG_6050(1)`, `IMG_6051(1)`).

![Real result - looks identical](docs/images/real_identical.png)

- **Group 16004 · looks identical**: a single photo from 2007 had piled up as **three files with different names** (`P071120026.jpg`, `20071120_053102000_iOS.jpg`, `P071120026(1).jpg`) after phone changes and different backup paths. Despite the different names they were recognized as the same photo, and the largest original (24 KB) was suggested as the keeper.
- **Group 16003**: a 2008 photo uploaded twice — once with the camera's file name (`P080526003_001.jpg`) and once with an iPhone file name (`IMG_0237.JPG`).

---

## Why does it work this way?

Since March 2025, Google no longer lets third-party apps read your whole Google Photos library, and there has never been a delete API.
So the tool works in two stages:

![How it works](docs/images/why_en.png)

| Stage | What it does | Files |
|---|---|---|
| 1. Find | Analyze the Takeout export locally, group duplicates, build an HTML report | `find_duplicates.py`, `실행.bat` (run) |
| 2. Delete | Open each selected photo's Google Photos URL in Chrome and click "Move to trash" | `delete_photos.py`, `지우기.bat` (delete) |

## How are duplicates detected?

Using a **perceptual hash (pHash)**: each image is shrunk to 32×32 grayscale, reduced to its overall shape, and turned into a **64-bit fingerprint**. Two photos are compared by counting differing bits.

![pHash comparison](docs/images/phash_en.png)

| Differing bits | Match | Label |
|---|---|---|
| 0–2 | ≈97%+ | Looks identical |
| 3–6 | ≈91%+ | Very similar |
| 7+ | — | Different photo |

- Catches recompressed messenger copies, resized copies, HEIC↔JPG conversions, etc.
- Takeout-specific **false duplicates** — the same photo exported into both an album folder and a year folder, or an original plus its `-edited` file — are a single item in Google Photos, so they are merged and ignored.
- In each group, the photo with the **highest resolution, then largest file size** is suggested as the one to keep.

## Usage

### Setup
1. Install [Python](https://www.python.org/downloads/) (check **Add python.exe to PATH**)
2. Download this repository into one folder
3. In [Google Takeout](https://takeout.google.com), select only **Google Photos** → export once → .zip
4. Extract **all zip files into the same folder** (a photo and its `.json` metadata may be split across zips)

![Extracting Takeout](docs/images/takeout_en.png)

### Step 1 — Find duplicates
```bash
pip install -r requirements.txt
python find_duplicates.py "path/to/Takeout" --threshold 6
```
(On Windows: drag the `Takeout` folder onto `실행.bat`.)

![Analysis](docs/images/analyze.png)

- Tens of thousands of photos can take a few hours on the first run. Results are cached, so re-runs resume and are fast.
- When finished, `Takeout/중복정리_결과/report.html` opens.

### Step 2 — Review
In the report page:
- Click a photo to toggle **keep ↔ delete**.
- **"지울 목록 내보내기 (완전 똑같은 것만)"** = *Export delete list (identical only)* → downloads `지울목록_확실.txt`. Recommended for the first pass.
- Groups where every photo is marked "delete" are skipped for safety.

### Step 3 — Auto-delete
```bash
python delete_photos.py 지울목록_확실.txt --limit 10
```
(On Windows: drag the list onto `지우기.bat`.)

![Deletion](docs/images/delete.png)

1. Run a **10-photo test** first. On the first run, sign in to Google in the Chrome window that opens.
2. Check your Google Photos **trash**.
3. Run again with `--limit 0` for everything. ~3–4 seconds per photo, so 10,000 photos take roughly 10–15 hours.

- Progress is logged to `지운기록.txt`; stop anytime with `Ctrl+C` and re-run to resume.
- Each failure is retried up to 3 times; after 5 failures in a row it pauses 10 minutes and continues. Screens of final failures are saved to `실패화면/`.
- **Burst photos are skipped by default.** Deleting a burst in Google Photos shows a menu ("all N photos" / "only this photo"), and burst frames look nearly identical, so they are easy false positives. Use `--burst current` to delete only that single frame. (The "all N photos" option is never clicked.)

## Limitations

- **The delete step automates the Google Photos web UI.** It may break whenever Google changes the page, and automated use may be a gray area under Google's terms. **Use at your own risk.**
- Only the **Korean** Google Photos UI has been tested. English labels (`Move to trash`) are included but **unverified** — edit `TOOLBAR_LABELS` / `CONFIRM_LABELS` in `delete_photos.py` for your language.
- **Images with almost no detail** (black screens, plain sky) and tripod burst shots may be grouped even when different. **Review the trash within 30 days.**

![Near-blank caution](docs/images/limits_en.png)
- Videos are only merged when byte-identical; similar videos are not detected.

## Privacy

All analysis happens locally; no photos leave your PC.
These files contain personal data — **never share or commit them** (already in `.gitignore`):

- `구글포토_자동화_프로필/` — the automation Chrome profile with your Google login
- `중복정리_결과/`, `지울목록*.txt`, `지운기록.txt`, `실패기록.txt` — file paths and Google Photos URLs

## License

MIT
