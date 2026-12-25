# RollEase Desktop (不胶虑)

<p align="left">
  <strong>English</strong> | <a href="README_ZH.md">简体中文</a> ·
  <a href="https://ceara-bz.github.io/RollEaseDesktop/">Website</a> ·
  <a href="https://github.com/ceara-bz/RollEaseDesktop/releases/latest">Releases</a> ·
  <a href="https://ceara-bz.github.io/RollEaseDesktop/privacy.html">Privacy Policy</a>
</p>

A Windows desktop companion for analog film photographers — manage film stock, albums, EXIF/GPS metadata, contact sheets, and negative conversion alongside the **RollEase (不胶虑)** Android app.

Built with **Python 3.11 + Tkinter**, backed by a local SQLite database, with offline LAN QR sync and optional WebDAV sync.

- Website / Download: https://ceara-bz.github.io/RollEaseDesktop/
- Privacy Policy: https://ceara-bz.github.io/RollEaseDesktop/privacy.html
- Feedback (GitHub Issues): https://github.com/ceara-bz/RollEaseDesktop/issues

> This is an independent personal photography tool and is not affiliated with any camera, film, or software manufacturer. Product names are mentioned solely for compatibility purposes.

## Download

- **Latest release `v0.3.5`**: [GitHub Releases](https://github.com/ceara-bz/RollEaseDesktop/releases/latest)
  - Direct download: [RollEaseDesktop_v0.3.5_win64.exe](https://github.com/ceara-bz/RollEaseDesktop/releases/download/v0.3.5/RollEaseDesktop_v0.3.5_win64.exe)
- Standalone single-file executable — no installation required. A local `rollease_desktop.db` database is created alongside the `.exe`.
- See [CHANGELOG.md](CHANGELOG.md) for version history.

## Key Features

- **Film Stock, Camera Library & Roll Tracking**: Organize film batches, cameras, and shooting/lab status. Supports both **phone-synced rolls** and **local-only albums** (which can be linked to phone shooting logs later at any time), grouped by year with search, filters, favorites, and thumbnail previews.
- **Atomic EXIF / GPS Batch Writing**: Write per-frame GPS coordinates, camera, lens, and push/pull metadata directly into photo EXIF tags. Supports ExifTool CSV import, GPX 1.1 import/export, an interactive GPS workbench, and batch tagging with pre-write validation to prevent corruption or frame misalignment.
- **16-bit Linear Optical-Density Negative Darkroom**: Convert color negatives, black-and-white negatives, or positive scans. Supports JPG, PNG, TIFF, and major camera RAW formats (`.ORF`, `.FFF`, `.3FR`, `.DNG`, `.NEF`, `.CR2`, `.CR3`, `.ARW`, `.RAF`, `.RW2`, etc.), with film-base & neutral-gray eyedroppers, automatic frame detection, 3×3-grid aspect-ratio cropping, white sprocket preservation, presets, and non-destructive batch export (originals are never modified).
- **Contact Sheet Alignment & Export**: Automatically detect and align frames from full-page contact-sheet scans, and export contact sheets with live preview, optional filenames, portrait-to-landscape orientation options, and automatic negative inversion.
- **LAN QR Sync**: Pair with the RollEase Android app over local Wi‑Fi via QR code / PIN (two-way Sync v4 merge). Works fully offline with no account or cloud required.
- **WebDAV Sync**: Two-way sync compatible with Jianguoyun, Synology, Nextcloud, and other WebDAV servers.
- **Classic Skeuomorphic UI**: Crisp classic silver-white desktop styling with 3-step high-DPI UI scaling (Small / Medium / Large) and **English / Simplified Chinese** interface switching.

## System Requirements

| Item | Requirement |
| --- | --- |
| OS | Windows 10 / 11 (64-bit) |
| Python | 3.11+ (with tkinter, included in the official installer) |
| Dependencies | See [requirements.txt](requirements.txt) |

## Quick Start

```powershell
cd RollEaseDesktop
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

You can also double-click `启动_不胶虑桌面端.bat` on Windows to launch via `.venv` or the system Python with dependency checks.

Main third-party packages: Pillow, numpy, piexif, requests, qrcode, rawpy, tkintermapview.

> Online map tiles require an internet connection; all other core features (inventory, EXIF/GPS, darkroom, contact sheets, and LAN sync) work completely offline.

## Data & Privacy

- Database: stored locally as `rollease_desktop.db` next to the app/exe (ignored in `.gitignore`).
- Original photo folders are never overwritten; darkroom exports write into a `developed/` subfolder.
- LAN sync transfers directly peer-to-peer on your local network; WebDAV connects only to the server you configure.
- WebDAV passwords on Windows are encrypted via system DPAPI and never saved in plaintext.
- No API keys, accounts, or private data are included in this repository.

## Project Structure

```text
RollEaseDesktop/
├── app.py                     # Main Tkinter application & UI logic
├── glass_theme.py             # Classic skeuomorphic widgets & theme engine
├── i18n.py                    # Bilingual (zh-CN / en-US) strings & switcher
├── sync_store.py              # SQLite storage, Sync v4 merge, EXIF/GPS, WebDAV
├── lan_sync.py                # Local HTTP sync server (PIN-protected)
├── film_darkroom.py           # 16-bit linear negative inversion & grading engine
├── contact_sheet_matcher.py   # Full-page contact sheet auto-alignment
├── export_sheets.py           # Contact sheet renderer & exporter
├── version.py                 # Single source of truth for app version
├── requirements.txt
├── test_desktop.py            # Automated regression test suites
├── assets/classic/            # Custom UI icons (PNG)
├── assets/app.ico             # Application icon
├── docs/                      # GitHub Pages: bilingual site, download & privacy
├── .github/                   # CI workflow & Issue templates
├── CHANGELOG.md
└── 启动_不胶虑桌面端.bat      # Windows one-click launcher
```

## Testing

```powershell
.venv\Scripts\python test_desktop.py
```

Covers Sync v4 & GPS/EXIF write verification, LAN sync concurrency & PIN lock, theming, phone-record & local-folder binding, GPS workbench & GPX import, the negative darkroom engine, contact-sheet alignment & export, bilingual i18n switching, and zoom/pan UI checks.

## Building Windows EXE

```powershell
.venv\Scripts\pip install pyinstaller
.venv\Scripts\pyinstaller --noconfirm --clean --windowed --onefile ^
  --name RollEaseDesktop --icon assets\app.ico ^
  --add-data "assets;assets" --collect-all tkintermapview app.py
```

The single-file binary is output to `dist\RollEaseDesktop.exe`. Because database files and settings are persisted next to the `.exe` itself, please place it in a writable directory.

## Related Links

- Website: https://ceara-bz.github.io/RollEaseDesktop/
- Privacy Policy: https://ceara-bz.github.io/RollEaseDesktop/privacy.html
- Feedback / Issues: https://github.com/ceara-bz/RollEaseDesktop/issues
- Releases: https://github.com/ceara-bz/RollEaseDesktop/releases

## License

[MIT License](LICENSE)
