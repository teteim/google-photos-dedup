# Google Photos Duplicate Cleaner (google-photos-dedup)

**English** | [한국어](README.md)

iPhone Photos has "Merge Duplicates". Google Photos doesn't.
This tool analyzes your **Google Takeout** export on your own PC, finds **photos that look the same**, and — once you pick what to delete — **moves them to the Google Photos trash automatically**.

- No API key or Google Cloud project needed.
- On Windows, everything runs by **drag-and-drop**.
- Photos never leave your PC. Deleted items stay in the Google Photos trash for **30 days** and can be restored.

> **Real-world run**: 88,617 photos analyzed → 16,004 duplicate groups → 13,219 near-identical copies selected for deletion

![Report page](docs/images/report.png)
*Report page (demo images). Similar photos are grouped; green = keep, red = delete (suggested).*

> ⚠️ The report page, console messages and `.bat` helpers are in **Korean**. The Python scripts work anywhere; see [Limitations](#limitations) for the UI-language note.

## Contents

1. [Real-world results](#real-world-results)
2. [Why does it work this way?](#why-does-it-work-this-way)
3. [How are duplicates detected?](#how-are-duplicates-detected)
4. [Usage](#usage)
5. [While it runs](#while-it-runs)
6. [Limitations](#limitations)
7. [Privacy](#privacy)

---

## Real-world results

Screens from an actual run on an 88,000-photo library (photos pixelated for privacy).

![Real result - very similar](docs/images/real_similar.png)

- **Group 1 · very similar**: the same post screenshotted twice, one minute apart. Same resolution and size, so only one is kept.
- **Group 2 · very similar**: the same moment uploaded twice under different names (`IMG_6050(1)`, `IMG_6051(1)`).

![Real result - looks identical](docs/images/real_identical.png)

- **Group 16004 · looks identical**: a single 2007 photo had piled up as **three files with different names** (`P071120026.jpg`, `20071120_053102000_iOS.jpg`, `P071120026(1).jpg`) after phone changes and different backup paths. They were still recognized as one photo, and the largest original (24 KB) was suggested as the keeper.
- **Group 16003**: a 2008 photo uploaded twice — with the camera's file name (`P080526003_001.jpg`) and an iPhone file name (`IMG_0237.JPG`).

## Why does it work this way?

Since March 2025, Google no longer lets third-party apps read your whole Google Photos library, and there has never been a delete API.
So **finding happens on your PC, and deleting happens by auto-clicking in Chrome.**

![How it works](docs/images/why_en.png)

| Step | What it does | Files |
|---|---|---|
| Find | Analyze the Takeout export, group duplicates, build a report page | `실행.bat` (run) → `find_duplicates.py` |
| Review | Choose keep/delete in the report and export a list | `report.html` |
| Delete | Open each listed photo in Chrome and click "Move to trash" | `지우기.bat` (delete) → `delete_photos.py` |

## How are duplicates detected?

With a **perceptual hash (pHash)**: each image is shrunk to 32×32 grayscale, reduced to its overall shape and turned into a **64-bit fingerprint**. Two photos are compared by counting differing bits.

![pHash comparison](docs/images/phash_en.png)

| Differing bits | Match | Label |
|---|---|---|
| 0–2 | ≈97%+ | Looks identical |
| 3–6 | ≈91%+ | Very similar |
| 7+ | — | Different photo |

- **Caught**: recompressed messenger copies, resized copies, HEIC↔JPG conversions, the same photo uploaded twice under different names
- **Not caught**: cropped versions, photos with a different composition
- **Ignored automatically**: Takeout's false duplicates — the same photo exported into both an album folder and a year folder, or an original plus its `-edited` file. These are one item in Google Photos.
- **Suggested keeper**: highest resolution, then largest file size (screenshots: highest resolution, then earliest)

## Usage

### 0. Setup

1. Install [Python](https://www.python.org/downloads/) (check **Add python.exe to PATH**)
2. Install **Chrome** (used by the delete step)
3. Download this repository into one folder
4. In [Google Takeout](https://takeout.google.com), select only **Google Photos** → **export once** → .zip
5. Extract **all zip files into the same folder**

![Extracting Takeout](docs/images/takeout_en.png)

> Disk space: a 180 GB library needs 180 GB for the zips plus 180 GB extracted. If short on space, extract and delete the zips one at a time.

### 1. Find

```bash
pip install -r requirements.txt
python find_duplicates.py "path/to/Takeout" --threshold 6
```
(On Windows: drag the `Takeout` folder onto `실행.bat`.)

![Analysis](docs/images/analyze.png)

- Tens of thousands of photos take a few hours the first time. Results are cached, so a re-run skips what's done.
- When finished, `Takeout/중복정리_결과/report.html` opens.

### 2. Review

In the report page:

- Click a photo to toggle **keep ↔ delete** (leave it if you agree with the suggestion).
- **"지울 목록 내보내기 (완전 똑같은 것만)"** = *Export delete list (identical only)* → `지울목록_확실.txt`. **Recommended first.**
- **"지울 목록 내보내기 (캡처, 거의 비슷함까지)"** = *Export screenshots, incl. very similar* → `지울목록_캡처.txt`, screenshot groups only.
  - Screenshots of the same screen often differ in tiny text (clock, battery, like counts), which flips a few fingerprint bits, so they tend to land in "very similar" rather than "looks identical".
  - Turn on **"📱 캡처 묶음만 보기"** (*show screenshot groups only*) and skim before exporting — *different* screenshots with a similar layout can be grouped too.
  - A file counts as a screenshot if its name contains screenshot/스크린샷/캡처, or it is a PNG (iPhone screenshots are `IMG_1234.PNG`).
  - For screenshot groups the **earliest** capture is suggested as the keeper instead of the largest file (clutter like a notification banner makes the file bigger).

![Why screenshots land in very similar](docs/images/shots_en.png)

![Screenshot groups only](docs/images/report_shots.png)
*Report with "📱 show screenshot groups only" turned on (demo images)*

- **"지울 목록 내보내기 (전체)"** = *Export delete list (all)* → includes "very similar" groups.
- Groups where every photo is marked "delete" are left out for safety.

### 3. Delete

```bash
python delete_photos.py 지울목록_확실.txt --limit 10
```
(On Windows: drag the list onto `지우기.bat`.)

![Deletion](docs/images/delete.png)

1. Run a **10-photo test** first. On the first run, **sign in to Google yourself** in the Chrome window that opens.
2. Check the Google Photos **trash**.
3. Run again with `--limit 0` for everything.

**Time**: about 7 seconds per photo → roughly 20 hours for 10,000 photos. Leave it running overnight.

| Option | Meaning |
|---|---|
| `--threshold 6` | How similar counts as duplicate. 2 = near-identical only, 10 = wide (catches bursts) |
| `--limit 10` | How many to delete this run. 0 = all |
| `--burst current` | Also delete burst photos (only that single frame). Default: skip |

## While it runs

**Keep on**
- Disable sleep mode — the run stops when the PC sleeps.
- Don't close the console or the automation Chrome window (minimizing is fine).

**Handled automatically**
- Each failure is retried up to 3 times after a reload.
- After 5 failures in a row it pauses 10 minutes and continues. If it still fails after two pauses it stops and saves screenshots to `실패화면/`.
- **Burst photos are skipped.** Deleting a burst shows an "all N photos / only this photo" menu, and burst frames look nearly identical, so they're easy false positives. **"All N photos" is never clicked.**

**If it stops**
- The last line says **"전부 끝났어요!"** (all done) or **"중간에 멈췄어요"** (stopped — just run again).
- Deleted and skipped photos are logged (`지운기록.txt`, `건너뜀기록.txt`), so a re-run continues where it left off.
- To stop manually: `Ctrl+C` in the console.

## Limitations

- **The delete step automates the Google Photos web UI.** It may break whenever Google changes the page, and automated use may be a gray area under Google's terms. **Use at your own risk.**
- Only the **Korean** Google Photos UI has been tested. English labels (`Move to trash`, `Only this photo`) are included but **unverified** — edit `TOOLBAR_LABELS`, `CONFIRM_LABELS` and `ONLY_THIS` in `delete_photos.py` for your language.
- Videos are only merged when byte-identical; similar videos are not detected.
- **Images with almost no detail** (black screens, plain sky) can be grouped even when different. **Review the trash within 30 days.**

![Near-blank caution](docs/images/limits_en.png)

## Privacy

All analysis happens locally; no photos are uploaded.
These files contain personal data — **never share or commit them** (already in `.gitignore`):

| File / folder | Contains |
|---|---|
| `구글포토_자동화_프로필/` | your Google login for the automation Chrome |
| `중복정리_결과/`, `지울목록*.txt` | file paths, thumbnails, Google Photos URLs |
| `지운기록.txt`, `건너뜀기록.txt`, `실패기록.txt`, `실패화면/` | Google Photos URLs, screenshots |

## License

MIT
