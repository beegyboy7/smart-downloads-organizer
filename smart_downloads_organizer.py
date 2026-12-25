#!/usr/bin/env python3
"""
Smart Downloads Organizer v3.0
Modern dark-mode desktop UI (customtkinter with styled tkinter fallback),
RU/EN language switcher, progress bar, undo support, background auto-sorting,
fast two-stage SHA-256 duplicate finder, and full CLI support.

Usage:
  python smart_downloads_organizer.py                  # GUI (default)
  python smart_downloads_organizer.py --cli            # interactive CLI menu
  python smart_downloads_organizer.py --dry-run        # preview sorting
  python smart_downloads_organizer.py --apply          # sort files
  python smart_downloads_organizer.py --undo           # undo last sort
  python smart_downloads_organizer.py --duplicates     # find duplicates
  python smart_downloads_organizer.py --move-duplicates
  python smart_downloads_organizer.py --large-mb 200
  python smart_downloads_organizer.py --watch 10
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Callable

CATEGORIES: dict[str, set[str]] = {
    "Изображения": {
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp",
        ".ico", ".heic", ".heif", ".tiff", ".tif", ".psd",
    },
    "Видео": {
        ".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv", ".m4v",
    },
    "Аудио": {
        ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".wma", ".opus",
    },
    "Документы": {
        ".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md",
        ".xls", ".xlsx", ".csv", ".ods", ".ppt", ".pptx", ".epub", ".djvu",
    },
    "Архивы": {
        ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".zst",
    },
    "Установщики": {
        ".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".appimage", ".iso", ".apk",
    },
    "Код_и_данные": {
        ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json",
        ".xml", ".sql", ".yaml", ".yml", ".toml", ".ini", ".sh", ".bat", ".ps1",
    },
    "Шрифты": {".ttf", ".otf", ".woff", ".woff2"},
}

IGNORED_EXTENSIONS = {".crdownload", ".part", ".tmp", ".opdownload", ".download"}
IGNORED_NAMES = {"desktop.ini", ".ds_store", "thumbs.db", ".last_sort_log.json"}
DUPLICATES_FOLDER = "_Дубликаты"
UNDO_LOG_NAME = ".last_sort_log.json"
CHUNK_SIZE = 65536
QUICK_HASH_BYTES = 65536

LogFn = Callable[[str], None]
ProgressFn = Callable[[float], None]

STRINGS: dict[str, dict[str, str]] = {
    "ru": {
        "title": "Smart Downloads Organizer",
        "subtitle": "Умный разборщик загрузок и поиск дубликатов",
        "folder": "Рабочая папка",
        "browse": "Обзор…",
        "open": "Открыть",
        "stat_files": "Файлов в корне",
        "stat_size": "Размер (в корне)",
        "stat_status": "Статус",
        "ready": "Готов",
        "busy": "В процессе…",
        "busy_msg": "Дождитесь завершения текущей операции.",
        "sec_sort": "Сортировка",
        "sec_clean": "Очистка и анализ",
        "preview": "Предпросмотр",
        "sort": "Отсортировать",
        "undo": "Откат (Undo)",
        "dups_scan": "Найти дубликаты",
        "dups_move": "Убрать в _Дубликаты",
        "large_from": "Крупнее (МБ):",
        "large_btn": "Крупные файлы",
        "watch": "Автосортировка в фоне (каждые 5 сек)",
        "clear": "Очистить лог",
        "confirm_sort_t": "Сортировка",
        "confirm_sort_m": "Отсортировать файлы в папке:\n{path}?",
        "confirm_undo_t": "Откат",
        "confirm_undo_m": "Вернуть файлы из последней сортировки обратно?",
        "confirm_dups_t": "Дубликаты",
        "confirm_dups_m": "Найти дубликаты и перенести копии в папку {folder}?",
        "welcome": "Готово. Выберите папку и нужное действие.",
        "watch_on": "[Автосортировка] Включена для {path} (каждые 5 сек).",
        "watch_off": "[Автосортировка] Выключена.",
    },
    "en": {
        "title": "Smart Downloads Organizer",
        "subtitle": "Smart folder sorting and duplicate finder",
        "folder": "Target folder",
        "browse": "Browse…",
        "open": "Open",
        "stat_files": "Root files",
        "stat_size": "Root size",
        "stat_status": "Status",
        "ready": "Ready",
        "busy": "Working…",
        "busy_msg": "Please wait for the current operation to finish.",
        "sec_sort": "Sorting",
        "sec_clean": "Cleanup & Analysis",
        "preview": "Preview",
        "sort": "Sort Now",
        "undo": "Undo",
        "dups_scan": "Find Duplicates",
        "dups_move": "Move to _Дубликаты",
        "large_from": "Larger than (MB):",
        "large_btn": "Large Files",
        "watch": "Background auto-sort (every 5s)",
        "clear": "Clear Log",
        "confirm_sort_t": "Sort Files",
        "confirm_sort_m": "Sort files in:\n{path}?",
        "confirm_undo_t": "Undo",
        "confirm_undo_m": "Revert files from the last sort?",
        "confirm_dups_t": "Duplicates",
        "confirm_dups_m": "Find duplicates and move copies to {folder}?",
        "welcome": "Ready. Choose a folder and an action.",
        "watch_on": "[Auto-sort] Enabled for {path} (every 5s).",
        "watch_off": "[Auto-sort] Disabled.",
    },
}


def format_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if value < 1024.0 or unit == "ТБ":
            return f"{value:.1f} {unit}" if unit != "Б" else f"{int(value)} Б"
        value /= 1024.0
    return f"{value:.1f} ТБ"


def current_binary_path() -> Path | None:
    if getattr(sys, "frozen", False):
        return Path(sys.executable)
    if "__file__" in globals():
        return Path(__file__)
    return None


def detect_category(path: Path) -> str:
    ext = path.suffix.lower()
    for category, extensions in CATEGORIES.items():
        if ext in extensions:
            return category
    return "Другое"


def is_ignorable(path: Path) -> bool:
    if not path.is_file():
        return True
    bin_path = current_binary_path()
    if bin_path is not None:
        try:
            if path.resolve() == bin_path.resolve():
                return True
        except OSError:
            pass
    name_lower = path.name.lower()
    if name_lower in IGNORED_NAMES or path.name.startswith("."):
        return True
    if path.suffix.lower() in IGNORED_EXTENSIONS:
        return True
    return False


def unique_destination(dest_dir: Path, filename: str) -> Path:
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while True:
        candidate = dest_dir / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def folder_root_stats(target_dir: Path) -> tuple[int, int]:
    if not target_dir.exists() or not target_dir.is_dir():
        return 0, 0
    count = 0
    total = 0
    for entry in target_dir.iterdir():
        if is_ignorable(entry):
            continue
        try:
            total += entry.stat().st_size
            count += 1
        except OSError:
            continue
    return count, total


def organize_folder(
    target_dir: Path,
    apply_changes: bool = False,
    log: LogFn = print,
    quiet_if_empty: bool = False,
    progress: ProgressFn | None = None,
) -> int:
    if not target_dir.exists() or not target_dir.is_dir():
        log(f"Ошибка: папка не найдена: {target_dir}")
        return 0

    moves: list[tuple[Path, Path, str]] = []
    for entry in sorted(target_dir.iterdir(), key=lambda p: p.name.lower()):
        if is_ignorable(entry):
            continue
        category = detect_category(entry)
        dest_dir = target_dir / category
        dest_path = unique_destination(dest_dir, entry.name)
        moves.append((entry, dest_path, category))

    if not moves:
        if not quiet_if_empty:
            log("В папке нет файлов для сортировки (временные и системные файлы пропущены).")
        if progress:
            progress(1.0)
        return 0

    counts: dict[str, int] = defaultdict(int)
    for _, _, category in moves:
        counts[category] += 1

    mode_label = "СОРТИРОВКА" if apply_changes else "ПРЕДПРОСМОТР (файлы не перемещены)"
    log(f"\n=== {mode_label}: {target_dir} ===")

    recorded: list[dict[str, str]] = []
    total = len(moves)
    for idx, (src, dst, category) in enumerate(moves, start=1):
        if apply_changes:
            dst.parent.mkdir(parents=True, exist_ok=True)
            final_dst = unique_destination(dst.parent, src.name)
            try:
                shutil.move(str(src), str(final_dst))
                recorded.append({"src": str(src), "dst": str(final_dst)})
                log(f"[OK] {src.name} -> {category}/{final_dst.name}")
            except OSError as exc:
                log(f"[ПРОПУЩЕНО] {src.name}: {exc}")
        else:
            log(f"[->] {src.name} -> {category}/{dst.name}")
        if progress:
            progress(idx / total)

    if apply_changes and recorded:
        log_file = target_dir / UNDO_LOG_NAME
        try:
            payload = {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "moves": recorded,
            }
            log_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            log(f"[!] Не удалось сохранить журнал отката: {exc}")

    log("\nИтого по категориям:")
    for category, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        log(f"  {category}: {count}")
    if not apply_changes:
        log("\nЧтобы переместить файлы, нажмите «Отсортировать» / «Sort Now» или запустите с --apply.")
    return len(recorded) if apply_changes else len(moves)


def undo_last_sort(
    target_dir: Path,
    log: LogFn = print,
    progress: ProgressFn | None = None,
) -> int:
    log_file = target_dir / UNDO_LOG_NAME
    if not log_file.exists():
        log("Журнал последней сортировки не найден — откатывать нечего.")
        if progress:
            progress(1.0)
        return 0

    try:
        payload = json.loads(log_file.read_text(encoding="utf-8"))
        moves = payload.get("moves", [])
    except (OSError, json.JSONDecodeError) as exc:
        log(f"Не удалось прочитать журнал отката: {exc}")
        return 0

    if not moves:
        log("Журнал отката пуст.")
        return 0

    ts = payload.get("timestamp", "неизвестно")
    log(f"\n=== ОТКАТ сортировки от {ts} ===")
    restored = 0
    touched_dirs: set[Path] = set()
    total = len(moves)

    for idx, item in enumerate(reversed(moves), start=1):
        src = Path(item["src"])
        dst = Path(item["dst"])
        if not dst.exists():
            log(f"[ПРОПУЩЕНО] уже отсутствует: {dst.name}")
        else:
            target_path = unique_destination(src.parent, src.name)
            try:
                shutil.move(str(dst), str(target_path))
                touched_dirs.add(dst.parent)
                restored += 1
                log(f"[ВОЗВРАЩЁН] {dst.name} -> {target_path.name}")
            except OSError as exc:
                log(f"[ОШИБКА] {dst.name}: {exc}")
        if progress:
            progress(idx / total)

    for folder in touched_dirs:
        try:
            if folder.exists() and folder != target_dir and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass

    try:
        log_file.unlink()
    except OSError:
        pass

    log(f"\nГотово: возвращено файлов — {restored}.")
    return restored


def quick_hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        digest.update(fh.read(QUICK_HASH_BYTES))
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def find_duplicates(
    target_dir: Path,
    recursive: bool = True,
    move_to_folder: bool = False,
    log: LogFn = print,
    progress: ProgressFn | None = None,
) -> list[list[Path]]:
    if not target_dir.exists() or not target_dir.is_dir():
        log(f"Ошибка: папка не найдена: {target_dir}")
        return []

    size_groups: dict[int, list[Path]] = defaultdict(list)
    iterator = target_dir.rglob("*") if recursive else target_dir.iterdir()
    for path in iterator:
        if is_ignorable(path):
            continue
        if DUPLICATES_FOLDER in path.relative_to(target_dir).parts:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size == 0:
            continue
        size_groups[size].append(path)

    candidates = [files for files in size_groups.values() if len(files) >= 2]
    total_files = sum(len(files) for files in candidates) or 1
    processed = 0
    duplicate_groups: list[list[Path]] = []

    for files in candidates:
        # Stage 1: fast partial hash of first 64 KB
        partial_groups: dict[str, list[Path]] = defaultdict(list)
        for file_path in files:
            try:
                partial_groups[quick_hash_file(file_path)].append(file_path)
            except OSError:
                continue
            processed += 1
            if progress:
                progress(min(0.95, processed / total_files))

        # Stage 2: full SHA-256 only for partial-hash collisions
        for pgroup in partial_groups.values():
            if len(pgroup) < 2:
                continue
            full_groups: dict[str, list[Path]] = defaultdict(list)
            for file_path in pgroup:
                try:
                    full_groups[sha256_file(file_path)].append(file_path)
                except OSError:
                    continue
            for group in full_groups.values():
                if len(group) > 1:
                    group.sort(key=lambda p: p.stat().st_mtime)
                    duplicate_groups.append(group)

    if progress:
        progress(1.0)

    if not duplicate_groups:
        log("\nДубликаты не найдены.")
        return []

    wasted_bytes = sum(p.stat().st_size for group in duplicate_groups for p in group[1:])
    log(f"\nНайдено групп дубликатов: {len(duplicate_groups)}")
    log(f"Потенциально можно освободить: {format_size(wasted_bytes)}\n")

    duplicates_dir = target_dir / DUPLICATES_FOLDER
    for idx, group in enumerate(duplicate_groups, start=1):
        size_str = format_size(group[0].stat().st_size)
        log(f"Группа {idx} ({size_str}):")
        log(f"  [оставить] {group[0].relative_to(target_dir)}")
        for dup in group[1:]:
            rel = dup.relative_to(target_dir)
            if move_to_folder:
                duplicates_dir.mkdir(parents=True, exist_ok=True)
                dest = unique_destination(duplicates_dir, dup.name)
                try:
                    shutil.move(str(dup), str(dest))
                    log(f"  [перемещён] {rel} -> {DUPLICATES_FOLDER}/{dest.name}")
                except OSError as exc:
                    log(f"  [ОШИБКА] {rel}: {exc}")
            else:
                log(f"  [дубликат] {rel}")
        log("")

    return duplicate_groups


def find_large_files(
    target_dir: Path,
    min_mb: float = 100.0,
    limit: int = 30,
    log: LogFn = print,
    progress: ProgressFn | None = None,
) -> list[tuple[int, float, Path]]:
    if not target_dir.exists() or not target_dir.is_dir():
        log(f"Ошибка: папка не найдена: {target_dir}")
        return []

    min_bytes = int(min_mb * 1024 * 1024)
    found: list[tuple[int, float, Path]] = []

    for path in target_dir.rglob("*"):
        if is_ignorable(path):
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        if st.st_size >= min_bytes:
            found.append((st.st_size, st.st_mtime, path))

    if progress:
        progress(1.0)

    if not found:
        log(f"\nФайлов крупнее {min_mb:g} МБ не найдено.")
        return []

    found.sort(key=lambda item: item[0], reverse=True)
    log(f"\nКрупные файлы (>= {min_mb:g} МБ) в {target_dir}:\n")
    for size, mtime, path in found[:limit]:
        date_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
        log(f"  {format_size(size):>10}  |  {date_str}  |  {path.relative_to(target_dir)}")

    if len(found) > limit:
        log(f"\n...и ещё {len(found) - limit} файлов.")
    return found


def open_in_file_manager(path: Path) -> None:
    if not path.exists():
        return
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def watch_folder_loop(target_dir: Path, interval: int = 10, log: LogFn = print) -> None:
    log(f"Автосортировка запущена для {target_dir} (интервал: {interval} сек). Нажмите Ctrl+C для остановки.")
    try:
        while True:
            organize_folder(target_dir, apply_changes=True, log=log, quiet_if_empty=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        log("\nАвтосортировка остановлена.")


def _launch_ctk_gui(default_dir: Path) -> bool:
    try:
        import customtkinter as ctk
        from tkinter import filedialog, messagebox
    except ImportError:
        return False

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    app = ctk.CTk()
    app.title("Smart Downloads Organizer")
    app.geometry("920x680")
    app.minsize(760, 560)
    app.configure(fg_color="#0f1117")

    lang = {"code": "ru"}
    path_var = ctk.StringVar(value=str(default_dir))
    min_mb_var = ctk.StringVar(value="100")
    watch_var = ctk.BooleanVar(value=False)
    stop_watch_event = threading.Event()
    busy_lock = threading.Lock()

    def tr(key: str) -> str:
        return STRINGS[lang["code"]][key]

    # --- Header ---
    header = ctk.CTkFrame(app, fg_color="transparent")
    header.pack(fill="x", padx=20, pady=(18, 8))

    title_box = ctk.CTkFrame(header, fg_color="transparent")
    title_box.pack(side="left", fill="x", expand=True)

    title_lbl = ctk.CTkLabel(
        title_box,
        text=tr("title"),
        font=ctk.CTkFont(size=22, weight="bold"),
        text_color="#f3f4f6",
    )
    title_lbl.pack(anchor="w")

    subtitle_lbl = ctk.CTkLabel(
        title_box,
        text=tr("subtitle"),
        font=ctk.CTkFont(size=13),
        text_color="#9ca3af",
    )
    subtitle_lbl.pack(anchor="w")

    lang_switch = ctk.CTkSegmentedButton(
        header,
        values=["RU", "EN"],
        width=96,
        selected_color="#2563eb",
        selected_hover_color="#1d4ed8",
        unselected_color="#1f2430",
        fg_color="#161922",
    )
    lang_switch.set("RU")
    lang_switch.pack(side="right", pady=6)

    # --- Folder Card ---
    folder_card = ctk.CTkFrame(app, fg_color="#161922", corner_radius=12, border_width=1, border_color="#262b38")
    folder_card.pack(fill="x", padx=20, pady=(4, 10))

    folder_lbl = ctk.CTkLabel(
        folder_card,
        text=tr("folder"),
        font=ctk.CTkFont(size=12, weight="bold"),
        text_color="#9ca3af",
    )
    folder_lbl.pack(anchor="w", padx=14, pady=(10, 2))

    folder_row = ctk.CTkFrame(folder_card, fg_color="transparent")
    folder_row.pack(fill="x", padx=14, pady=(0, 12))

    path_entry = ctk.CTkEntry(
        folder_row,
        textvariable=path_var,
        height=36,
        fg_color="#0f1117",
        border_color="#2d3345",
        text_color="#f3f4f6",
    )
    path_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

    def browse() -> None:
        selected = filedialog.askdirectory(initialdir=path_var.get() or str(Path.home()))
        if selected:
            path_var.set(selected)
            refresh_stats()

    browse_btn = ctk.CTkButton(
        folder_row, text=tr("browse"), width=100, height=36,
        fg_color="#262b38", hover_color="#343b4d", command=browse,
    )
    browse_btn.pack(side="left", padx=(0, 6))

    open_btn = ctk.CTkButton(
        folder_row, text=tr("open"), width=96, height=36,
        fg_color="#262b38", hover_color="#343b4d",
        command=lambda: open_in_file_manager(Path(path_var.get())),
    )
    open_btn.pack(side="left")

    # --- Stats Row ---
    stats_row = ctk.CTkFrame(app, fg_color="transparent")
    stats_row.pack(fill="x", padx=20, pady=(0, 10))
    stats_row.grid_columnconfigure((0, 1, 2), weight=1, uniform="stats")

    def make_stat_card(col: int, label_text: str, value_text: str) -> tuple[ctk.CTkLabel, ctk.CTkLabel]:
        card = ctk.CTkFrame(stats_row, fg_color="#161922", corner_radius=12, border_width=1, border_color="#262b38")
        card.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 6, 0 if col == 2 else 6))
        lbl = ctk.CTkLabel(card, text=label_text, font=ctk.CTkFont(size=11), text_color="#9ca3af")
        lbl.pack(anchor="w", padx=14, pady=(8, 0))
        val = ctk.CTkLabel(card, text=value_text, font=ctk.CTkFont(size=16, weight="bold"), text_color="#f3f4f6")
        val.pack(anchor="w", padx=14, pady=(0, 8))
        return lbl, val

    stat_files_lbl, stat_files_val = make_stat_card(0, tr("stat_files"), "—")
    stat_size_lbl, stat_size_val = make_stat_card(1, tr("stat_size"), "—")
    stat_status_lbl, stat_status_val = make_stat_card(2, tr("stat_status"), tr("ready"))

    def refresh_stats() -> None:
        count, total = folder_root_stats(Path(path_var.get()))
        stat_files_val.configure(text=str(count))
        stat_size_val.configure(text=format_size(total))

    # --- Actions Cards ---
    actions_row = ctk.CTkFrame(app, fg_color="transparent")
    actions_row.pack(fill="x", padx=20, pady=(0, 10))
    actions_row.grid_columnconfigure(0, weight=1)
    actions_row.grid_columnconfigure(1, weight=1)

    sort_card = ctk.CTkFrame(actions_row, fg_color="#161922", corner_radius=12, border_width=1, border_color="#262b38")
    sort_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

    sec_sort_lbl = ctk.CTkLabel(
        sort_card, text=tr("sec_sort"),
        font=ctk.CTkFont(size=12, weight="bold"), text_color="#9ca3af",
    )
    sec_sort_lbl.pack(anchor="w", padx=14, pady=(10, 8))

    sort_btns = ctk.CTkFrame(sort_card, fg_color="transparent")
    sort_btns.pack(fill="x", padx=14, pady=(0, 12))

    clean_card = ctk.CTkFrame(actions_row, fg_color="#161922", corner_radius=12, border_width=1, border_color="#262b38")
    clean_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

    sec_clean_lbl = ctk.CTkLabel(
        clean_card, text=tr("sec_clean"),
        font=ctk.CTkFont(size=12, weight="bold"), text_color="#9ca3af",
    )
    sec_clean_lbl.pack(anchor="w", padx=14, pady=(10, 8))

    clean_btns = ctk.CTkFrame(clean_card, fg_color="transparent")
    clean_btns.pack(fill="x", padx=14, pady=(0, 12))

    # --- Controls Bar (Large files + Auto-sort switch + Clear) ---
    controls = ctk.CTkFrame(app, fg_color="#161922", corner_radius=12, border_width=1, border_color="#262b38")
    controls.pack(fill="x", padx=20, pady=(0, 10))

    large_lbl = ctk.CTkLabel(controls, text=tr("large_from"), font=ctk.CTkFont(size=12), text_color="#cbd5e1")
    large_lbl.pack(side="left", padx=(14, 6), pady=10)

    large_entry = ctk.CTkEntry(
        controls, textvariable=min_mb_var, width=64, height=30,
        fg_color="#0f1117", border_color="#2d3345",
    )
    large_entry.pack(side="left", padx=(0, 8), pady=10)

    # --- Progress Bar ---
    progress_bar = ctk.CTkProgressBar(app, height=6, fg_color="#1f2430", progress_color="#38bdf8")
    progress_bar.pack(fill="x", padx=20, pady=(0, 8))
    progress_bar.set(0)

    # --- Log Console ---
    log_box = ctk.CTkTextbox(
        app,
        fg_color="#12151d",
        border_width=1,
        border_color="#262b38",
        corner_radius=12,
        font=ctk.CTkFont(family="Consolas", size=12),
        text_color="#e5e7eb",
        wrap="word",
    )
    log_box.pack(fill="both", expand=True, padx=20, pady=(0, 18))

    def append_log(message: str) -> None:
        def _write() -> None:
            log_box.insert("end", message + "\n")
            log_box.see("end")
        app.after(0, _write)

    def clear_log() -> None:
        log_box.delete("1.0", "end")

    def set_progress(val: float) -> None:
        app.after(0, lambda: progress_bar.set(max(0.0, min(1.0, val))))

    def run_in_thread(task: Callable[[], None]) -> None:
        if not busy_lock.acquire(blocking=False):
            messagebox.showinfo(tr("busy"), tr("busy_msg"))
            return
        stat_status_val.configure(text=tr("busy"), text_color="#38bdf8")
        progress_bar.set(0)

        def runner() -> None:
            try:
                task()
            except Exception as exc:  # pragma: no cover
                append_log(f"[ОШИБКА] {exc}")
            finally:
                busy_lock.release()
                app.after(0, lambda: (
                    stat_status_val.configure(text=tr("ready"), text_color="#22c55e"),
                    refresh_stats(),
                ))

        threading.Thread(target=runner, daemon=True).start()

    def on_preview() -> None:
        clear_log()
        target = Path(path_var.get())
        run_in_thread(lambda: organize_folder(target, False, append_log, progress=set_progress))

    def on_apply() -> None:
        target = Path(path_var.get())
        if not messagebox.askyesno(tr("confirm_sort_t"), tr("confirm_sort_m").format(path=target)):
            return
        clear_log()
        run_in_thread(lambda: organize_folder(target, True, append_log, progress=set_progress))

    def on_undo() -> None:
        target = Path(path_var.get())
        if not messagebox.askyesno(tr("confirm_undo_t"), tr("confirm_undo_m")):
            return
        clear_log()
        run_in_thread(lambda: undo_last_sort(target, append_log, progress=set_progress))

    def on_dups_scan() -> None:
        clear_log()
        target = Path(path_var.get())
        run_in_thread(lambda: find_duplicates(target, True, False, append_log, progress=set_progress))

    def on_dups_move() -> None:
        target = Path(path_var.get())
        if not messagebox.askyesno(tr("confirm_dups_t"), tr("confirm_dups_m").format(folder=DUPLICATES_FOLDER)):
            return
        clear_log()
        run_in_thread(lambda: find_duplicates(target, True, True, append_log, progress=set_progress))

    def on_large() -> None:
        clear_log()
        target = Path(path_var.get())
        try:
            mb = float(min_mb_var.get().replace(",", "."))
        except ValueError:
            mb = 100.0
            min_mb_var.set("100")
        run_in_thread(lambda: find_large_files(target, mb, 40, append_log, progress=set_progress))

    def on_toggle_watch() -> None:
        if watch_var.get():
            stop_watch_event.clear()
            target = Path(path_var.get())
            append_log(tr("watch_on").format(path=target))

            def watcher() -> None:
                while not stop_watch_event.is_set():
                    moved = organize_folder(target, True, append_log, quiet_if_empty=True)
                    if moved:
                        app.after(0, refresh_stats)
                    stop_watch_event.wait(5.0)

            threading.Thread(target=watcher, daemon=True).start()
        else:
            stop_watch_event.set()
            append_log(tr("watch_off"))

    preview_btn = ctk.CTkButton(
        sort_btns, text=tr("preview"), height=36,
        fg_color="#262b38", hover_color="#343b4d", command=on_preview,
    )
    preview_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

    sort_btn = ctk.CTkButton(
        sort_btns, text=tr("sort"), height=36,
        fg_color="#2563eb", hover_color="#1d4ed8", command=on_apply,
    )
    sort_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

    undo_btn = ctk.CTkButton(
        sort_btns, text=tr("undo"), height=36,
        fg_color="#374151", hover_color="#4b5563", command=on_undo,
    )
    undo_btn.pack(side="left", fill="x", expand=True)

    dups_scan_btn = ctk.CTkButton(
        clean_btns, text=tr("dups_scan"), height=36,
        fg_color="#262b38", hover_color="#343b4d", command=on_dups_scan,
    )
    dups_scan_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

    dups_move_btn = ctk.CTkButton(
        clean_btns, text=tr("dups_move"), height=36,
        fg_color="#b45309", hover_color="#92400e", command=on_dups_move,
    )
    dups_move_btn.pack(side="left", fill="x", expand=True)

    large_btn = ctk.CTkButton(
        controls, text=tr("large_btn"), height=30,
        fg_color="#262b38", hover_color="#343b4d", command=on_large,
    )
    large_btn.pack(side="left", padx=(0, 14), pady=10)

    watch_switch = ctk.CTkSwitch(
        controls, text=tr("watch"), variable=watch_var, command=on_toggle_watch,
        progress_color="#22c55e", font=ctk.CTkFont(size=12), text_color="#cbd5e1",
    )
    watch_switch.pack(side="left", pady=10)

    clear_btn = ctk.CTkButton(
        controls, text=tr("clear"), width=100, height=30,
        fg_color="#1f2430", hover_color="#2d3345", command=clear_log,
    )
    clear_btn.pack(side="right", padx=14, pady=10)

    def apply_lang(value: str) -> None:
        lang["code"] = value.lower()
        title_lbl.configure(text=tr("title"))
        subtitle_lbl.configure(text=tr("subtitle"))
        folder_lbl.configure(text=tr("folder"))
        browse_btn.configure(text=tr("browse"))
        open_btn.configure(text=tr("open"))
        stat_files_lbl.configure(text=tr("stat_files"))
        stat_size_lbl.configure(text=tr("stat_size"))
        stat_status_lbl.configure(text=tr("stat_status"))
        stat_status_val.configure(text=tr("ready"))
        sec_sort_lbl.configure(text=tr("sec_sort"))
        sec_clean_lbl.configure(text=tr("sec_clean"))
        preview_btn.configure(text=tr("preview"))
        sort_btn.configure(text=tr("sort"))
        undo_btn.configure(text=tr("undo"))
        dups_scan_btn.configure(text=tr("dups_scan"))
        dups_move_btn.configure(text=tr("dups_move"))
        large_lbl.configure(text=tr("large_from"))
        large_btn.configure(text=tr("large_btn"))
        watch_switch.configure(text=tr("watch"))
        clear_btn.configure(text=tr("clear"))

    lang_switch.configure(command=apply_lang)

    refresh_stats()
    append_log(tr("welcome"))
    app.mainloop()
    stop_watch_event.set()
    return True


def _launch_ttk_dark_gui(default_dir: Path) -> bool:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, scrolledtext, ttk
    except ImportError:
        return False

    bg = "#0f1117"
    card_bg = "#161922"
    fg = "#f3f4f6"
    muted = "#9ca3af"
    accent = "#2563eb"

    root = tk.Tk()
    root.title("Smart Downloads Organizer")
    root.geometry("880x620")
    root.minsize(720, 480)
    root.configure(bg=bg)

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("TFrame", background=bg)
    style.configure("Card.TFrame", background=card_bg)
    style.configure("TLabel", background=bg, foreground=fg, font=("Segoe UI", 10))
    style.configure("Muted.TLabel", background=bg, foreground=muted, font=("Segoe UI", 9))
    style.configure("Header.TLabel", background=bg, foreground=fg, font=("Segoe UI", 16, "bold"))
    style.configure("TButton", background="#262b38", foreground=fg, padding=(10, 6), borderwidth=0)
    style.map("TButton", background=[("active", "#343b4d")])
    style.configure("Accent.TButton", background=accent, foreground="#ffffff", padding=(12, 6), borderwidth=0)
    style.map("Accent.TButton", background=[("active", "#1d4ed8")])
    style.configure("TCheckbutton", background=bg, foreground=fg)
    style.configure("TProgressbar", troughcolor="#1f2430", background="#38bdf8", borderwidth=0)

    path_var = tk.StringVar(value=str(default_dir))
    min_mb_var = tk.StringVar(value="100")
    watch_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="Готов к работе")
    stop_watch_event = threading.Event()
    busy_lock = threading.Lock()

    header = ttk.Frame(root, padding=(16, 14, 16, 6))
    header.pack(fill=tk.X)
    ttk.Label(header, text="Smart Downloads Organizer", style="Header.TLabel").pack(anchor=tk.W)
    ttk.Label(header, text="Умный разборщик загрузок и поиск дубликатов", style="Muted.TLabel").pack(anchor=tk.W)

    top_frame = ttk.Frame(root, padding=(16, 6, 16, 8))
    top_frame.pack(fill=tk.X)
    ttk.Label(top_frame, text="Папка:").pack(side=tk.LEFT)
    tk.Entry(
        top_frame, textvariable=path_var, bg=card_bg, fg=fg,
        insertbackground=fg, relief=tk.FLAT, font=("Segoe UI", 10),
    ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8, ipady=6)

    def browse() -> None:
        selected = filedialog.askdirectory(initialdir=path_var.get() or str(Path.home()))
        if selected:
            path_var.set(selected)

    ttk.Button(top_frame, text="Обзор…", command=browse).pack(side=tk.LEFT)
    ttk.Button(
        top_frame, text="Открыть",
        command=lambda: open_in_file_manager(Path(path_var.get())),
    ).pack(side=tk.LEFT, padx=(6, 0))

    actions = ttk.Frame(root, padding=(16, 0, 16, 8))
    actions.pack(fill=tk.X)

    extra = ttk.Frame(root, padding=(16, 0, 16, 8))
    extra.pack(fill=tk.X)

    pbar = ttk.Progressbar(root, mode="determinate", maximum=100)
    pbar.pack(fill=tk.X, padx=16, pady=(0, 8))

    log_box = scrolledtext.ScrolledText(
        root, wrap=tk.WORD, font=("Consolas", 10),
        bg="#12151d", fg="#e5e7eb", insertbackground=fg, relief=tk.FLAT,
    )
    log_box.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 8))

    def append_log(message: str) -> None:
        root.after(0, lambda: (log_box.insert(tk.END, message + "\n"), log_box.see(tk.END)))

    def clear_log() -> None:
        log_box.delete("1.0", tk.END)

    def set_progress(val: float) -> None:
        root.after(0, lambda: pbar.configure(value=max(0.0, min(100.0, val * 100.0))))

    def run_in_thread(label: str, task: Callable[[], None]) -> None:
        if not busy_lock.acquire(blocking=False):
            messagebox.showinfo("Занято", "Дождитесь завершения текущей операции.")
            return
        status_var.set(label)
        pbar.configure(value=0)

        def runner() -> None:
            try:
                task()
            except Exception as exc:  # pragma: no cover
                append_log(f"[ОШИБКА] {exc}")
            finally:
                busy_lock.release()
                root.after(0, lambda: status_var.set("Готов к работе"))

        threading.Thread(target=runner, daemon=True).start()

    ttk.Button(actions, text="Предпросмотр", command=lambda: (clear_log(), run_in_thread("Предпросмотр…", lambda: organize_folder(Path(path_var.get()), False, append_log, progress=set_progress)))).pack(side=tk.LEFT)
    ttk.Button(actions, text="Отсортировать", style="Accent.TButton", command=lambda: messagebox.askyesno("Сортировка", f"Отсортировать файлы в\n{path_var.get()}?") and (clear_log(), run_in_thread("Сортировка…", lambda: organize_folder(Path(path_var.get()), True, append_log, progress=set_progress)))).pack(side=tk.LEFT, padx=6)
    ttk.Button(actions, text="Откат", command=lambda: messagebox.askyesno("Откат", "Вернуть файлы из последней сортировки?") and (clear_log(), run_in_thread("Откат…", lambda: undo_last_sort(Path(path_var.get()), append_log, progress=set_progress)))).pack(side=tk.LEFT, padx=(0, 12))
    ttk.Button(actions, text="Найти дубликаты", command=lambda: (clear_log(), run_in_thread("Поиск дубликатов…", lambda: find_duplicates(Path(path_var.get()), True, False, append_log, progress=set_progress)))).pack(side=tk.LEFT)
    ttk.Button(actions, text="Убрать дубликаты", command=lambda: messagebox.askyesno("Дубликаты", f"Перенести копии в {DUPLICATES_FOLDER}?") and (clear_log(), run_in_thread("Перенос…", lambda: find_duplicates(Path(path_var.get()), True, True, append_log, progress=set_progress)))).pack(side=tk.LEFT, padx=6)

    ttk.Label(extra, text="Крупные от (МБ):").pack(side=tk.LEFT)
    tk.Entry(extra, textvariable=min_mb_var, width=6, bg=card_bg, fg=fg, insertbackground=fg, relief=tk.FLAT).pack(side=tk.LEFT, padx=6, ipady=4)
    ttk.Button(extra, text="Показать крупные", command=lambda: (clear_log(), run_in_thread("Поиск крупных…", lambda: find_large_files(Path(path_var.get()), float(min_mb_var.get().replace(",", ".") or 100), 40, append_log, progress=set_progress)))).pack(side=tk.LEFT, padx=(0, 12))

    def on_toggle_watch() -> None:
        if watch_var.get():
            stop_watch_event.clear()
            target = Path(path_var.get())
            append_log(f"[Автосортировка] Включена для {target} (каждые 5 сек).")
            threading.Thread(
                target=lambda: [
                    (organize_folder(target, True, append_log, quiet_if_empty=True), stop_watch_event.wait(5.0))
                    for _ in iter(lambda: stop_watch_event.is_set(), True)
                ],
                daemon=True,
            ).start()
        else:
            stop_watch_event.set()
            append_log("[Автосортировка] Выключена.")

    ttk.Checkbutton(extra, text="Автосортировка (5 сек)", variable=watch_var, command=on_toggle_watch).pack(side=tk.LEFT)
    ttk.Button(extra, text="Очистить лог", command=clear_log).pack(side=tk.RIGHT)

    status_bar = ttk.Label(root, textvariable=status_var, style="Muted.TLabel", padding=(16, 4, 16, 10))
    status_bar.pack(fill=tk.X, side=tk.BOTTOM)

    append_log("Готово. Установите customtkinter для ещё более современного UI (pip install customtkinter).")
    root.mainloop()
    stop_watch_event.set()
    return True


def launch_gui(default_dir: Path) -> bool:
    if _launch_ctk_gui(default_dir):
        return True
    return _launch_ttk_dark_gui(default_dir)


def interactive_menu(target_dir: Path) -> None:
    print(f"Рабочая папка: {target_dir}")
    while True:
        print("\nВыберите действие:")
        print("  1. Предпросмотр сортировки (ничего не перемещает)")
        print("  2. Отсортировать файлы по категориям")
        print("  3. Откатить последнюю сортировку (Undo)")
        print("  4. Найти дубликаты (только показать)")
        print("  5. Найти дубликаты и перенести копии в папку _Дубликаты")
        print("  6. Показать крупные файлы (>= 100 МБ)")
        print("  7. Автосортировка в фоне (Ctrl+C для остановки)")
        print("  0. Выход")
        choice = input("\nВаш выбор: ").strip()

        if choice == "1":
            organize_folder(target_dir, apply_changes=False)
        elif choice == "2":
            confirm = input("Переместить файлы по папкам? [y/N]: ").strip().lower()
            if confirm in {"y", "yes", "д", "да"}:
                organize_folder(target_dir, apply_changes=True)
            else:
                print("Отменено.")
        elif choice == "3":
            undo_last_sort(target_dir)
        elif choice == "4":
            find_duplicates(target_dir, recursive=True, move_to_folder=False)
        elif choice == "5":
            groups = find_duplicates(target_dir, recursive=True, move_to_folder=False)
            if groups:
                confirm = input(
                    f"Перенести найденные копии в {target_dir / DUPLICATES_FOLDER}? [y/N]: "
                ).strip().lower()
                if confirm in {"y", "yes", "д", "да"}:
                    find_duplicates(target_dir, recursive=True, move_to_folder=True)
                else:
                    print("Отменено.")
        elif choice == "6":
            raw_mb = input("Минимальный размер в МБ (Enter = 100): ").strip()
            try:
                min_mb = float(raw_mb) if raw_mb else 100.0
            except ValueError:
                print("Некорректное число, использую 100 МБ.")
                min_mb = 100.0
            find_large_files(target_dir, min_mb=min_mb)
        elif choice == "7":
            watch_folder_loop(target_dir, interval=5)
        elif choice == "0":
            break
        else:
            print("Введите цифру от 0 до 7.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Smart Downloads Organizer v3.0 — sorting, duplicates, undo."
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=Path.home() / "Downloads",
        help="Target folder (default: ~/Downloads)",
    )
    parser.add_argument("--cli", action="store_true", help="Run in interactive CLI mode")
    parser.add_argument("--dry-run", action="store_true", help="Preview sorting without moving files")
    parser.add_argument("--apply", action="store_true", help="Sort files into category folders")
    parser.add_argument("--undo", action="store_true", help="Undo the last sort")
    parser.add_argument("--duplicates", action="store_true", help="Find duplicate files")
    parser.add_argument("--move-duplicates", action="store_true", help="Move duplicate copies to _Дубликаты")
    parser.add_argument("--large-mb", type=float, default=None, help="Show files larger than N MB")
    parser.add_argument("--watch", type=int, default=None, help="Background auto-sort interval in seconds")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    target_dir = args.path.expanduser()

    any_action_flag = (
        args.dry_run
        or args.apply
        or args.undo
        or args.duplicates
        or args.move_duplicates
        or args.large_mb is not None
        or args.watch is not None
    )

    if not any_action_flag:
        if not args.cli and launch_gui(target_dir):
            return
        interactive_menu(target_dir)
        return

    if args.undo:
        undo_last_sort(target_dir)
    if args.apply:
        organize_folder(target_dir, apply_changes=True)
    elif args.dry_run:
        organize_folder(target_dir, apply_changes=False)

    if args.move_duplicates:
        find_duplicates(target_dir, recursive=True, move_to_folder=True)
    elif args.duplicates:
        find_duplicates(target_dir, recursive=True, move_to_folder=False)

    if args.large_mb is not None:
        find_large_files(target_dir, min_mb=args.large_mb)

    if args.watch is not None:
        watch_folder_loop(target_dir, interval=max(2, args.watch))


if __name__ == "__main__":
    main()