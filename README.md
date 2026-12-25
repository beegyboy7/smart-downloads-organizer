# Smart Downloads Organizer

A lightweight Python utility for keeping your Downloads folder clean, finding duplicate files, and tracking large files. Built entirely with the Python 3 standard library — no third-party dependencies required.

## Features

- **Automatic sorting by category** — organizes files into folders (`Изображения` / Images, `Видео` / Video, `Аудио` / Audio, `Документы` / Documents, `Архивы` / Archives, `Установщики` / Installers, `Код_и_данные` / Code & Data, `Шрифты` / Fonts, `Другое` / Other).
- **Safe by default** — skips incomplete downloads (`.crdownload`, `.part`, `.tmp`, `.opdownload`, `.download`) and system files, and never overwrites existing files on name collisions (`file (1).ext`).
- **Undo support** — saves a `.last_sort_log.json` journal so you can revert the last sort and clean up any empty folders with one click.
- **Duplicate finder** — matches files by size first, then by `SHA-256` hash. Copies can be safely moved to `_Дубликаты` instead of being deleted.
- **Large file scanner** — lists the largest files in the folder with a configurable threshold in MB.
- **Background auto-sorting** — periodically checks the folder and sorts newly completed downloads automatically.
- **Dual interface** — desktop GUI (`tkinter`) and full CLI support.

## Running from Source

Requires Python 3.10+.

```bash
# GUI mode (default)
python smart_downloads_organizer.py

# Interactive CLI menu
python smart_downloads_organizer.py --cli

# Useful CLI flags
python smart_downloads_organizer.py --dry-run
python smart_downloads_organizer.py --apply
python smart_downloads_organizer.py --undo
python smart_downloads_organizer.py --duplicates
python smart_downloads_organizer.py --move-duplicates
python smart_downloads_organizer.py --large-mb 200
python smart_downloads_organizer.py --watch 10
```

## Building a Windows `.exe`

```powershell
pip install pyinstaller
pyinstaller --onefile --windowed --clean --name "SmartDownloadsOrganizer" smart_downloads_organizer.py
```

The standalone executable will be generated at `dist\SmartDownloadsOrganizer.exe`.
