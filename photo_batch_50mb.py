from pathlib import Path, PurePosixPath
import csv
import hashlib
import io
import re
import zipfile

try:
    from PIL import Image, ImageOps
except ImportError:
    raise SystemExit("First 'pip install pillow' run pannitu indha script-ah run pannunga.")

# ==================== SETTINGS ====================
# Folder path illa direct .zip file path rendula edhuvanalum kudukalam
INPUT_PATH = r"D:\photo_batch_50mb\2022_pg completed.zip"
OUTPUT_FOLDER = r"D:\photo_batch_50mb\output_2022_pg"

MAX_MB = 48                 # Strictly 50 MB-kulla irukka safe margin
KEEP_BATCH_FOLDERS = True   # True -> folders/ + zips/ rendum create aagum | False -> zips/ mattum
DEDUP_GLOBAL = False        # False -> ore year group kulla duplicate skip | True -> ella year serthu skip
# ==================================================

MAX_BYTES = MAX_MB * 1_000_000
ZIP_BASE_OVERHEAD = 4096
MAX_ENTRIES_PER_ZIP = 60_000
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
JUNK_FILES = {"thumbs.db", ".ds_store", "desktop.ini"}
YEAR_RE = re.compile(r"(?<!\d)(19[89]\d|20[0-3]\d)(?!\d)")
INVALID_WIN_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


def sanitize_segment(name: str) -> str:
    cleaned = INVALID_WIN_CHARS.sub("_", name).strip().rstrip(".")
    return cleaned if cleaned and cleaned not in {".", ".."} else "file"


def is_junk_entry(parts: list[str]) -> bool:
    if any(p.lower() == "__macosx" for p in parts):
        return True
    fname = parts[-1].lower()
    return fname in JUNK_FILES or fname.startswith("._")


def find_year(parts: list[str]) -> str | None:
    for part in parts:
        match = YEAR_RE.search(part)
        if match:
            return match.group(1)
    return None


def make_unique_arcname(arcname: str, used_names: set[str]) -> str:
    p = PurePosixPath(arcname)
    candidate = p.as_posix()
    stem = p.stem
    suffix = p.suffix
    parent = p.parent
    counter = 1
    while candidate.lower() in used_names:
        new_name = f"{stem}_{counter}{suffix}"
        candidate = (parent / new_name).as_posix() if str(parent) != "." else new_name
        counter += 1
    used_names.add(candidate.lower())
    return candidate


def fix_exif_rotation(raw_bytes: bytes) -> tuple[bytes, bool, str | None]:
    """
    Valid image-ah nu check pannum.
    EXIF Orientation thappa irundha (2..8) mattum nera rotate panni save pannum.
    Already correct-ah irundha original bytes-ah touch pannaama appadiye tharum.
    """
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            try:
                orientation = img.getexif().get(274, 1)
            except Exception:
                orientation = 1

            if orientation not in (2, 3, 4, 5, 6, 7, 8):
                return raw_bytes, False, None

            icc = img.info.get("icc_profile")
            try:
                fixed = ImageOps.exif_transpose(img)
                buf = io.BytesIO()

                if fmt in ("JPEG", "MPO"):
                    if fixed.mode in ("RGBA", "LA", "P"):
                        rgba = fixed.convert("RGBA")
                        bg = Image.new("RGB", rgba.size, (255, 255, 255))
                        bg.paste(rgba, mask=rgba.split()[-1])
                        fixed = bg
                    elif fixed.mode not in ("RGB", "L"):
                        fixed = fixed.convert("RGB")
                    save_kwargs = {
                        "format": "JPEG",
                        "quality": 95,
                        "subsampling": 0,
                        "optimize": True,
                    }
                    if icc:
                        save_kwargs["icc_profile"] = icc
                    fixed.save(buf, **save_kwargs)
                elif fmt == "PNG":
                    fixed.save(buf, format="PNG", optimize=True)
                elif fmt == "WEBP":
                    fixed.save(buf, format="WEBP", quality=95)
                elif fmt in ("TIFF", "BMP"):
                    fixed.save(buf, format=fmt)
                else:
                    return raw_bytes, False, None

                return buf.getvalue(), True, None
            except Exception as exc:
                # Rotate save fail aana valid photo-va drop pannama original-ah vechikkum
                return raw_bytes, False, f"ROTATE_FALLBACK: {exc}"
    except Exception as exc:
        return b"", False, f"CORRUPT: {exc}"


class BatchWriter:
    def __init__(self, year_key: str, folders_dir: Path, zips_dir: Path, keep_folders: bool):
        self.year_key = year_key
        self.prefix = f"{year_key}_Batch" if year_key != "NO_YEAR" else "BATCH"
        self.folders_dir = folders_dir
        self.zips_dir = zips_dir
        self.keep_folders = keep_folders

        self.batch_num = 0
        self.zf: zipfile.ZipFile | None = None
        self.current_zip_path: Path | None = None
        self.current_batch_name = ""
        self.current_batch_dir: Path | None = None
        self.current_bytes = ZIP_BASE_OVERHEAD
        self.entry_count = 0
        self.used_names: set[str] = set()
        self.completed_batches: list[dict] = []

    def _close_current(self) -> None:
        if self.zf is not None:
            self.zf.close()
            self.zf = None
            size_bytes = self.current_zip_path.stat().st_size if self.current_zip_path else 0
            size_mb = size_bytes / 1_000_000
            status = "OK" if size_bytes <= 50_000_000 else "OVER_50MB"
            self.completed_batches.append({
                "batch_name": self.current_batch_name,
                "year": self.year_key if self.year_key != "NO_YEAR" else "-",
                "photo_count": self.entry_count,
                "zip_size_mb": round(size_mb, 2),
                "status": status,
            })

    def _open_next(self) -> None:
        self._close_current()
        self.batch_num += 1
        self.current_batch_name = f"{self.prefix}_{self.batch_num}"
        self.current_zip_path = self.zips_dir / f"{self.current_batch_name}.zip"
        if self.current_zip_path.exists():
            self.current_zip_path.unlink()

        self.zf = zipfile.ZipFile(
            self.current_zip_path, "w", compression=zipfile.ZIP_STORED, allowZip64=False
        )
        if self.keep_folders:
            self.current_batch_dir = self.folders_dir / self.current_batch_name
            self.current_batch_dir.mkdir(parents=True, exist_ok=True)

        self.current_bytes = ZIP_BASE_OVERHEAD
        self.entry_count = 0
        self.used_names = set()

    def add_file(self, arcname: str, data: bytes) -> bool:
        data_len = len(data)
        est_name_cost = 2 * len(arcname.encode("utf-8")) + 64
        est_entry_cost = data_len + 256 + est_name_cost

        if est_entry_cost + ZIP_BASE_OVERHEAD > MAX_BYTES:
            return False

        if (
            self.zf is None
            or self.entry_count >= MAX_ENTRIES_PER_ZIP
            or self.current_bytes + est_entry_cost > MAX_BYTES
        ):
            self._open_next()

        safe_name = make_unique_arcname(arcname, self.used_names)
        assert self.zf is not None
        self.zf.writestr(safe_name, data)

        if self.keep_folders and self.current_batch_dir is not None:
            dest = self.current_batch_dir / Path(*safe_name.split("/"))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

        self.current_bytes += data_len + 256 + 2 * len(safe_name.encode("utf-8"))
        self.entry_count += 1
        return True

    def close(self) -> None:
        self._close_current()


def main() -> None:
    input_path = Path(INPUT_PATH)
    output_dir = Path(OUTPUT_FOLDER)

    if not input_path.exists():
        print(f"Input path kidaikkala: {input_path}")
        return

    folders_dir = output_dir / "folders"
    zips_dir = output_dir / "zips"
    if (zips_dir.exists() and any(zips_dir.iterdir())) or (
        KEEP_BATCH_FOLDERS and folders_dir.exists() and any(folders_dir.iterdir())
    ):
        print("[INFO] Output folder-la already files irukku. Fresh empty OUTPUT_FOLDER use pannradhu best.\n")

    zips_dir.mkdir(parents=True, exist_ok=True)
    if KEEP_BATCH_FOLDERS:
        folders_dir.mkdir(parents=True, exist_ok=True)

    out_resolved = output_dir.resolve()
    writers: dict[str, BatchWriter] = {}
    seen_hashes: dict[str, set[str]] = {}
    skipped_log: list[tuple[str, str]] = []

    stats = {
        "packed": 0,
        "rotated": 0,
        "duplicates": 0,
        "corrupt": 0,
        "oversized": 0,
        "non_image": 0,
        "rotate_fallback": 0,
    }

    def get_writer(year_key: str) -> BatchWriter:
        if year_key not in writers:
            writers[year_key] = BatchWriter(year_key, folders_dir, zips_dir, KEEP_BATCH_FOLDERS)
        return writers[year_key]

    def process_photo(year_key: str, arcname: str, raw_bytes: bytes, source_label: str) -> None:
        dedup_key = "__GLOBAL__" if DEDUP_GLOBAL else year_key
        bucket = seen_hashes.setdefault(dedup_key, set())

        raw_hash = hashlib.md5(raw_bytes).hexdigest()
        if raw_hash in bucket:
            stats["duplicates"] += 1
            skipped_log.append(("DUPLICATE", source_label))
            return

        processed_bytes, was_rotated, err = fix_exif_rotation(raw_bytes)
        if err and err.startswith("CORRUPT:"):
            stats["corrupt"] += 1
            skipped_log.append((err, source_label))
            return
        if err and err.startswith("ROTATE_FALLBACK:"):
            stats["rotate_fallback"] += 1
            skipped_log.append((err, source_label))

        if was_rotated:
            final_hash = hashlib.md5(processed_bytes).hexdigest()
            if final_hash in bucket:
                stats["duplicates"] += 1
                skipped_log.append(("DUPLICATE_AFTER_ROTATE", source_label))
                return
            bucket.add(final_hash)

        bucket.add(raw_hash)

        writer = get_writer(year_key)
        if not writer.add_file(arcname, processed_bytes):
            stats["oversized"] += 1
            skipped_log.append((f"OVERSIZED ({len(processed_bytes)/1_000_000:.2f} MB)", source_label))
            return

        stats["packed"] += 1
        if was_rotated:
            stats["rotated"] += 1

    def process_zip(zip_path: Path, is_root_input: bool) -> None:
        zip_parent_parts = (
            [] if is_root_input else list(zip_path.relative_to(input_path).parts[:-1])
        )
        zip_stem = zip_path.stem
        input_name_parts = [] if is_root_input else [input_path.name]

        try:
            with zipfile.ZipFile(zip_path, "r") as in_zf:
                infos = sorted(in_zf.infolist(), key=lambda i: i.filename)
                for info in infos:
                    if info.is_dir():
                        continue
                    clean_parts = [
                        p for p in PurePosixPath(info.filename.replace("\\", "/")).parts
                        if p not in ("", ".", "..", "/")
                    ]
                    if not clean_parts or is_junk_entry(clean_parts):
                        stats["non_image"] += 1
                        continue
                    ext = PurePosixPath(clean_parts[-1]).suffix.lower()
                    if ext not in IMAGE_EXTS:
                        stats["non_image"] += 1
                        continue

                    internal_dirs = clean_parts[:-1]
                    year = (
                        find_year(internal_dirs)
                        or find_year(zip_parent_parts)
                        or find_year([zip_stem])
                        or find_year(input_name_parts)
                    )
                    year_key = year if year else "NO_YEAR"

                    arc_dirs = [sanitize_segment(p) for p in zip_parent_parts if p != year]
                    if internal_dirs:
                        arc_dirs.extend(sanitize_segment(p) for p in internal_dirs if p != year)
                    elif not is_root_input and zip_stem != year:
                        arc_dirs.append(sanitize_segment(zip_stem))

                    arcname = sanitize_segment(clean_parts[-1]).lower()
                    raw_bytes = in_zf.read(info)
                    process_photo(year_key, arcname, raw_bytes, f"{zip_path.name}::{info.filename}")
        except zipfile.BadZipFile as exc:
            stats["corrupt"] += 1
            skipped_log.append((f"BAD_ZIP: {exc}", str(zip_path)))

    try:
        if input_path.is_file() and input_path.suffix.lower() == ".zip":
            process_zip(input_path, is_root_input=True)
        elif input_path.is_dir():
            all_files = sorted(p for p in input_path.rglob("*") if p.is_file())
            for file_path in all_files:
                resolved = file_path.resolve()
                if resolved == out_resolved or out_resolved in resolved.parents:
                    continue

                rel = file_path.relative_to(input_path)
                rel_parts = list(rel.parts)
                if is_junk_entry(rel_parts):
                    stats["non_image"] += 1
                    continue

                if file_path.suffix.lower() == ".zip":
                    process_zip(file_path, is_root_input=False)
                    continue

                if file_path.suffix.lower() not in IMAGE_EXTS:
                    stats["non_image"] += 1
                    continue

                rel_dirs = rel_parts[:-1]
                year = find_year(rel_dirs) or find_year([input_path.name])
                year_key = year if year else "NO_YEAR"
                arc_dirs = [sanitize_segment(p) for p in rel_dirs if p != year]
                arcname = sanitize_segment(rel.name).lower()

                raw_bytes = file_path.read_bytes()
                process_photo(year_key, arcname, raw_bytes, str(rel))
        else:
            print("INPUT_PATH oru folder illa .zip file-ah irukkanum.")
            return
    finally:
        for writer in writers.values():
            writer.close()

    all_batches: list[dict] = []
    for writer in writers.values():
        all_batches.extend(writer.completed_batches)

    # Summary CSV
    summary_path = output_dir / "summary_report.csv"
    with summary_path.open("w", encoding="utf-8-sig", newline="") as f:
        csv_writer = csv.DictWriter(
            f, fieldnames=["batch_name", "year", "photo_count", "zip_size_mb", "status"]
        )
        csv_writer.writeheader()
        csv_writer.writerows(all_batches)

    # Skipped log CSV (skip aana files irundha mattum)
    if skipped_log:
        skipped_path = output_dir / "skipped_log.csv"
        with skipped_path.open("w", encoding="utf-8-sig", newline="") as f:
            csv_writer = csv.writer(f)
            csv_writer.writerow(["reason", "source_path"])
            csv_writer.writerows(skipped_log)

    print("========== SUMMARY ==========")
    print(f"Packed photos      : {stats['packed']}")
    print(f"Rotation fixed     : {stats['rotated']}")
    print(f"Duplicates skipped : {stats['duplicates']}")
    print(f"Corrupt skipped    : {stats['corrupt']}")
    print(f"Oversized (>48 MB) : {stats['oversized']}")
    print(f"Non-image/junk     : {stats['non_image']}")
    if stats["rotate_fallback"]:
        print(f"Rotate fallback    : {stats['rotate_fallback']} (original kept)")
    print(f"Total ZIP batches  : {len(all_batches)}\n")

    for b in all_batches:
        print(f"  - {b['batch_name']}.zip | {b['photo_count']} photos | {b['zip_size_mb']:.2f} MB | {b['status']}")
    print(f"\nReport saved: {summary_path}")


if __name__ == "__main__":
    main()
