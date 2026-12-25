#!/usr/bin/env python3
"""
Умный разборщик папки «Загрузки» (Downloads) и поиск дубликатов.
Версия 2.0: GUI на встроенном tkinter, откат последней сортировки (Undo),
автосортировка в фоне и полная поддержка CLI.

Зависимости: только стандартная библиотека Python 3.
Запуск:
  python smart_downloads_organizer.py                  # GUI (если доступен tkinter)
  python smart_downloads_organizer.py --cli            # консольное меню
  python smart_downloads_organizer.py --dry-run        # предпросмотр
  python smart_downloads_organizer.py --apply          # сортировка
  python smart_downloads_organizer.py --undo           # откат последней сортировки
  python smart_downloads_organizer.py --duplicates     # поиск дубликатов
  python smart_downloads_organizer.py --move-duplicates
  python smart_downloads_organizer.py --large-mb 200
  python smart_downloads_organizer.py --watch 10       # автосортировка каждые 10 сек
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

LogFn = Callable[[str], None]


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


def organize_folder(
    target_dir: Path,
    apply_changes: bool = False,
    log: LogFn = print,
    quiet_if_empty: bool = False,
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
        return 0

    counts: dict[str, int] = defaultdict(int)
    for _, _, category in moves:
        counts[category] += 1

    mode_label = "СОРТИРОВКА" if apply_changes else "ПРЕДПРОСМОТР (файлы не перемещены)"
    log(f"\n=== {mode_label}: {target_dir} ===")

    recorded: list[dict[str, str]] = []
    for src, dst, category in moves:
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
        log("\nЧтобы переместить файлы, нажмите «Отсортировать» или запустите с --apply.")
    return len(recorded) if apply_changes else len(moves)


def undo_last_sort(target_dir: Path, log: LogFn = print) -> int:
    log_file = target_dir / UNDO_LOG_NAME
    if not log_file.exists():
        log("Журнал последней сортировки не найден — откатывать нечего.")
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

    for item in reversed(moves):
        src = Path(item["src"])
        dst = Path(item["dst"])
        if not dst.exists():
            log(f"[ПРОПУЩЕНО] уже отсутствует: {dst.name}")
            continue
        target_path = unique_destination(src.parent, src.name)
        try:
            shutil.move(str(dst), str(target_path))
            touched_dirs.add(dst.parent)
            restored += 1
            log(f"[ВОЗВРАЩЁН] {dst.name} -> {target_path.name}")
        except OSError as exc:
            log(f"[ОШИБКА] {dst.name}: {exc}")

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

    duplicate_groups: list[list[Path]] = []
    for files in size_groups.values():
        if len(files) < 2:
            continue
        hash_groups: dict[str, list[Path]] = defaultdict(list)
        for file_path in files:
            try:
                file_hash = sha256_file(file_path)
            except OSError:
                continue
            hash_groups[file_hash].append(file_path)
        for group in hash_groups.values():
            if len(group) > 1:
                group.sort(key=lambda p: p.stat().st_mtime)
                duplicate_groups.append(group)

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


def launch_gui(default_dir: Path) -> bool:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, scrolledtext, ttk
    except ImportError:
        return False

    root = tk.Tk()
    root.title("Умный разборщик «Загрузок»")
    root.geometry("820x560")
    root.minsize(680, 440)

    path_var = tk.StringVar(value=str(default_dir))
    min_mb_var = tk.StringVar(value="100")
    watch_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="Готов к работе")
    stop_watch_event = threading.Event()
    busy_lock = threading.Lock()

    top_frame = ttk.Frame(root, padding=10)
    top_frame.pack(fill=tk.X)

    ttk.Label(top_frame, text="Папка:").pack(side=tk.LEFT)
    path_entry = ttk.Entry(top_frame, textvariable=path_var)
    path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

    def browse() -> None:
        selected = filedialog.askdirectory(initialdir=path_var.get() or str(Path.home()))
        if selected:
            path_var.set(selected)

    ttk.Button(top_frame, text="Обзор...", command=browse).pack(side=tk.LEFT)
    ttk.Button(
        top_frame,
        text="Открыть папку",
        command=lambda: open_in_file_manager(Path(path_var.get())),
    ).pack(side=tk.LEFT, padx=(6, 0))

    actions_frame = ttk.Frame(root, padding=(10, 0, 10, 8))
    actions_frame.pack(fill=tk.X)

    log_box = scrolledtext.ScrolledText(root, wrap=tk.WORD, font=("Consolas", 10))
    log_box.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))

    def append_log(message: str) -> None:
        def _write() -> None:
            log_box.insert(tk.END, message + "\n")
            log_box.see(tk.END)

        root.after(0, _write)

    def clear_log() -> None:
        log_box.delete("1.0", tk.END)

    def run_in_thread(label: str, task: Callable[[], None]) -> None:
        if not busy_lock.acquire(blocking=False):
            messagebox.showinfo("Занято", "Дождитесь завершения текущей операции.")
            return
        status_var.set(label)

        def runner() -> None:
            try:
                task()
            except Exception as exc:  # pragma: no cover
                append_log(f"[ОШИБКА] {exc}")
            finally:
                busy_lock.release()
                root.after(0, lambda: status_var.set("Готов к работе"))

        threading.Thread(target=runner, daemon=True).start()

    def on_preview() -> None:
        clear_log()
        target = Path(path_var.get())
        run_in_thread("Предпросмотр...", lambda: organize_folder(target, False, append_log))

    def on_apply() -> None:
        target = Path(path_var.get())
        if not messagebox.askyesno("Сортировка", f"Отсортировать файлы в\n{target}?"):
            return
        clear_log()
        run_in_thread("Сортировка...", lambda: organize_folder(target, True, append_log))

    def on_undo() -> None:
        target = Path(path_var.get())
        if not messagebox.askyesno("Откат", "Вернуть файлы из последней сортировки обратно?"):
            return
        clear_log()
        run_in_thread("Откат...", lambda: undo_last_sort(target, append_log))

    def on_dups_scan() -> None:
        clear_log()
        target = Path(path_var.get())
        run_in_thread("Поиск дубликатов...", lambda: find_duplicates(target, True, False, append_log))

    def on_dups_move() -> None:
        target = Path(path_var.get())
        if not messagebox.askyesno(
            "Дубликаты",
            f"Найти дубликаты и перенести копии в папку {DUPLICATES_FOLDER}?",
        ):
            return
        clear_log()
        run_in_thread("Перенос дубликатов...", lambda: find_duplicates(target, True, True, append_log))

    def on_large() -> None:
        clear_log()
        target = Path(path_var.get())
        try:
            mb = float(min_mb_var.get().replace(",", "."))
        except ValueError:
            mb = 100.0
            min_mb_var.set("100")
        run_in_thread("Поиск крупных файлов...", lambda: find_large_files(target, mb, 40, append_log))

    def on_toggle_watch() -> None:
        if watch_var.get():
            stop_watch_event.clear()
            target = Path(path_var.get())
            append_log(f"[Автосортировка] Включена для {target} (каждые 5 сек).")

            def watcher() -> None:
                while not stop_watch_event.is_set():
                    organize_folder(target, True, append_log, quiet_if_empty=True)
                    stop_watch_event.wait(5.0)

            threading.Thread(target=watcher, daemon=True).start()
        else:
            stop_watch_event.set()
            append_log("[Автосортировка] Выключена.")

    ttk.Button(actions_frame, text="Предпросмотр", command=on_preview).pack(side=tk.LEFT)
    ttk.Button(actions_frame, text="Отсортировать", command=on_apply).pack(side=tk.LEFT, padx=4)
    ttk.Button(actions_frame, text="Откат", command=on_undo).pack(side=tk.LEFT, padx=4)
    ttk.Separator(actions_frame, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
    ttk.Button(actions_frame, text="Найти дубликаты", command=on_dups_scan).pack(side=tk.LEFT)
    ttk.Button(actions_frame, text="Убрать дубликаты", command=on_dups_move).pack(side=tk.LEFT, padx=4)

    extra_frame = ttk.Frame(root, padding=(10, 0, 10, 8))
    extra_frame.pack(fill=tk.X)
    ttk.Label(extra_frame, text="Крупные от (МБ):").pack(side=tk.LEFT)
    ttk.Entry(extra_frame, textvariable=min_mb_var, width=7).pack(side=tk.LEFT, padx=4)
    ttk.Button(extra_frame, text="Показать крупные", command=on_large).pack(side=tk.LEFT, padx=(0, 12))
    ttk.Checkbutton(
        extra_frame,
        text="Автосортировка в фоне (каждые 5 сек)",
        variable=watch_var,
        command=on_toggle_watch,
    ).pack(side=tk.LEFT)
    ttk.Button(extra_frame, text="Очистить лог", command=clear_log).pack(side=tk.RIGHT)

    status_bar = ttk.Label(root, textvariable=status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(8, 3))
    status_bar.pack(fill=tk.X, side=tk.BOTTOM)

    append_log("Готово. Выберите папку (по умолчанию «Загрузки») и нужное действие.")
    root.mainloop()
    stop_watch_event.set()
    return True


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
        description="Умный разборщик папки «Загрузки» и поиск дубликатов."
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=Path.home() / "Downloads",
        help="Путь к папке (по умолчанию: ~/Downloads)",
    )
    parser.add_argument("--cli", action="store_true", help="Запустить в консольном режиме")
    parser.add_argument("--dry-run", action="store_true", help="Предпросмотр сортировки")
    parser.add_argument("--apply", action="store_true", help="Выполнить сортировку")
    parser.add_argument("--undo", action="store_true", help="Откатить последнюю сортировку")
    parser.add_argument("--duplicates", action="store_true", help="Найти дубликаты")
    parser.add_argument(
        "--move-duplicates",
        action="store_true",
        help="Перенести дубликаты в подпапку _Дубликаты",
    )
    parser.add_argument(
        "--large-mb",
        type=float,
        default=None,
        help="Показать файлы крупнее указанного размера в МБ",
    )
    parser.add_argument(
        "--watch",
        type=int,
        default=None,
        help="Фоновая автосортировка каждые N секунд",
    )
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