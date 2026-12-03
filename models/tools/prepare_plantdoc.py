#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Download PlantDoc object-detection dataset and convert CSV boxes to YOLO format.
Only standard library + Pillow are required. Does not train a model.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import shutil
import sys
import urllib.request
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple
from urllib.parse import unquote

REPO_ZIP_URL = (
    "https://github.com/pratikkayal/"
    "PlantDoc-Object-Detection-Dataset/archive/refs/heads/master.zip"
)
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
DEFAULT_OUTPUT = Path("datasets/plant_disease_plantdoc")


def say(message: str) -> None:
    print(f"[AgriVision Dataset] {message}")


def download_archive(destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.stat().st_size > 1024:
        say(f"Archive already exists: {destination}")
        return

    request = urllib.request.Request(
        REPO_ZIP_URL,
        headers={"User-Agent": "AgriVision-AI-Dataset-Preparer/1.0"},
    )
    say("Downloading PlantDoc object-detection source from GitHub...")
    temp_path = destination.with_suffix(destination.suffix + ".part")
    try:
        with urllib.request.urlopen(request, timeout=60) as response, temp_path.open("wb") as target:
            total = response.headers.get("Content-Length")
            total_bytes = int(total) if total and total.isdigit() else None
            received = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                target.write(chunk)
                received += len(chunk)
                if total_bytes:
                    percent = (received / total_bytes) * 100
                    print(f"\r  Downloaded {received/1024/1024:.1f} MB ({percent:.1f}%)", end="", flush=True)
                else:
                    print(f"\r  Downloaded {received/1024/1024:.1f} MB", end="", flush=True)
        print()
        if temp_path.stat().st_size < 1024:
            raise RuntimeError("Downloaded archive is unexpectedly small.")
        temp_path.replace(destination)
    except Exception:
        if temp_path.exists():
            temp_path.unlink()
        raise


def safe_extract(zip_path: Path, extract_to: Path, max_uncompressed_bytes: int = 5_000_000_000) -> None:
    extract_to.mkdir(parents=True, exist_ok=True)
    if any(extract_to.iterdir()):
        say(f"Using existing extracted source: {extract_to}")
        return

    say("Extracting source archive...")
    total_size = 0
    with zipfile.ZipFile(zip_path) as archive:
        members = archive.infolist()
        for member in members:
            total_size += member.file_size
            if total_size > max_uncompressed_bytes:
                raise RuntimeError("Archive expands beyond the 5 GB safety limit.")
            target = (extract_to / member.filename).resolve()
            root = extract_to.resolve()
            if target != root and root not in target.parents:
                raise RuntimeError(f"Unsafe ZIP path detected: {member.filename}")
            # Extract only regular files/directories; skip symbolic links.
            unix_mode = (member.external_attr >> 16) & 0xFFFF
            if (unix_mode & 0o170000) == 0o120000:
                continue
            archive.extract(member, extract_to)
    say("Extraction completed.")


def find_source_root(extract_to: Path) -> Path:
    for candidate in [extract_to, *extract_to.iterdir()]:
        if candidate.is_dir():
            train_csv = candidate / "train_labels.csv"
            test_csv = candidate / "test_labels.csv"
            if train_csv.exists() and test_csv.exists():
                return candidate
    # Search one more directory level without unrestricted recursion.
    for train_csv in extract_to.glob("*/train_labels.csv"):
        candidate = train_csv.parent
        if (candidate / "test_labels.csv").exists():
            return candidate
    raise FileNotFoundError(
        "Could not find train_labels.csv and test_labels.csv in the extracted dataset. "
        "Check whether the source repository structure has changed."
    )


def find_image_dirs(source_root: Path) -> Tuple[Path, Path]:
    dirs = [p for p in source_root.iterdir() if p.is_dir()]
    by_name = {p.name.casefold(): p for p in dirs}
    train_dir = by_name.get("train")
    test_dir = by_name.get("test")
    if not train_dir or not test_dir:
        raise FileNotFoundError("Expected TRAIN and TEST image folders beside the CSV files.")
    return train_dir, test_dir


def index_images(folder: Path) -> Dict[str, Path]:
    result: Dict[str, Path] = {}
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS:
            result.setdefault(path.name.casefold(), path)
            result.setdefault(unquote(path.name).casefold(), path)
    return result


def read_rows(csv_path: Path) -> List[dict]:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"filename", "width", "height", "class", "xmin", "ymin", "xmax", "ymax"}
        actual = {str(name).strip().lstrip("#").casefold() for name in (reader.fieldnames or [])}
        missing = required - actual
        if missing:
            raise ValueError(f"{csv_path.name}: missing required columns: {sorted(missing)}")
        rows = []
        for raw in reader:
            cleaned = {}
            for key, value in raw.items():
                norm = str(key or "").strip().lstrip("#").casefold()
                cleaned[norm] = (value or "").strip()
            rows.append(cleaned)
    return rows


def clean_class_name(value: str) -> str:
    value = " ".join((value or "").strip().lower().replace("-", " ").replace("_", " ").split())
    return value.replace(" ", "_")


def resolve_image(image_map: Dict[str, Path], filename: str) -> Path | None:
    filename = filename.strip().replace("\\", "/")
    candidates = [Path(filename).name, unquote(Path(filename).name)]
    for name in candidates:
        found = image_map.get(name.casefold())
        if found:
            return found
    return None


def to_float(value: str, field: str, row_number: int) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Row {row_number}: invalid numeric field {field}={value!r}")
    if result != result or result in (float("inf"), float("-inf")):
        raise ValueError(f"Row {row_number}: non-finite value in {field}")
    return result


def image_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_complete_output(output_dir: Path) -> bool:
    data_yaml = output_dir / "data.yaml"
    report_file = output_dir / "dataset_report.json"
    if not data_yaml.is_file() or not report_file.is_file():
        return False
    try:
        yaml_lines = data_yaml.read_text(encoding="utf-8").splitlines()
        if not {"train: images/train", "val: images/val", "test: images/test"}.issubset(yaml_lines):
            return False
        report = json.loads(report_file.read_text(encoding="utf-8"))
        class_names = {}
        names_started = False
        for line in yaml_lines:
            if line == "names:":
                names_started = True
                continue
            if not names_started or not line.strip() or line.lstrip().startswith("#"):
                continue
            match = re.fullmatch(r"\s+(\d+):\s*(.+)", line)
            if match is None:
                return False
            class_names[int(match.group(1))] = json.loads(match.group(2))
        if not class_names or list(sorted(class_names)) != list(range(len(class_names))):
            return False
        if report.get("dataset") != "PlantDoc Object Detection":
            return False
        if report.get("classes") != [
            {"id": index, "name": class_names[index]} for index in range(len(class_names))
        ]:
            return False

        image_extensions = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
        splits = report.get("splits")
        if not isinstance(splits, dict):
            return False
        for split in ("train", "val", "test"):
            expected_images = splits.get(split, {}).get("images")
            images_dir = output_dir / "images" / split
            labels_dir = output_dir / "labels" / split
            if not isinstance(expected_images, int) or expected_images <= 0:
                return False
            image_count = sum(
                path.is_file() and path.suffix.lower() in image_extensions
                for path in images_dir.iterdir()
            )
            label_count = sum(path.is_file() and path.suffix.lower() == ".txt" for path in labels_dir.iterdir())
            if image_count != expected_images or label_count != expected_images:
                return False
        return True
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare PlantDoc object detection data for YOLO.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output dataset directory.")
    parser.add_argument("--source-dir", type=Path, default=Path("datasets/source/plantdoc"), help="Source extraction directory.")
    parser.add_argument("--archive", type=Path, default=Path("datasets/source/plantdoc_source.zip"), help="Downloaded ZIP path.")
    parser.add_argument("--val-fraction", type=float, default=0.20, help="Fraction of original TRAIN images reserved for validation.")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic train/validation split seed.")
    parser.add_argument("--no-download", action="store_true", help="Use an already extracted source directory; do not download.")
    parser.add_argument("--keep-extracted-source", action="store_true", help="Keep a source directory extracted by this run.")
    args = parser.parse_args()

    if not (0.05 <= args.val_fraction <= 0.40):
        parser.error("--val-fraction must be between 0.05 and 0.40")

    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError:
        say("Pillow is missing. Install it with: python -m pip install -r requirements-plantdoc.txt")
        return 2

    project_root = Path.cwd()
    archive_path = project_root / args.archive
    source_dir = project_root / args.source_dir
    output_dir = project_root / args.output

    source_created = False
    output_created = False
    try:
        if output_dir.exists() and any(output_dir.iterdir()):
            if is_complete_output(output_dir):
                say(f"Dataset is already prepared; skipping without overwriting: {output_dir}")
                return 0
            raise FileExistsError(
                f"Output directory is not empty: {output_dir}. "
                "Move it aside or choose another --output path to avoid overwriting data."
            )

        if not args.no_download:
            download_archive(archive_path)
            source_created = not source_dir.exists() or not any(source_dir.iterdir())
            safe_extract(archive_path, source_dir)
        source_root = find_source_root(source_dir)
        train_dir, test_dir = find_image_dirs(source_root)

        train_rows = read_rows(source_root / "train_labels.csv")
        test_rows = read_rows(source_root / "test_labels.csv")
        train_index = index_images(train_dir)
        test_index = index_images(test_dir)

        # Build a stable, shared class map from both original splits.
        class_names = sorted({
            clean_class_name(row.get("class", ""))
            for row in (train_rows + test_rows)
            if clean_class_name(row.get("class", ""))
        })
        if not class_names:
            raise RuntimeError("No class names were found in the source CSV files.")
        class_to_id = {name: index for index, name in enumerate(class_names)}

        def group_rows(rows: List[dict], image_map: Dict[str, Path], split_label: str):
            grouped = defaultdict(list)
            missing_images = []
            invalid_boxes = 0
            missing_classes = 0
            for row_number, row in enumerate(rows, start=2):
                filename = row.get("filename", "")
                image_path = resolve_image(image_map, filename)
                if image_path is None:
                    missing_images.append(filename)
                    continue
                class_name = clean_class_name(row.get("class", ""))
                if class_name not in class_to_id:
                    missing_classes += 1
                    continue
                try:
                    xmin = to_float(row.get("xmin"), "xmin", row_number)
                    ymin = to_float(row.get("ymin"), "ymin", row_number)
                    xmax = to_float(row.get("xmax"), "xmax", row_number)
                    ymax = to_float(row.get("ymax"), "ymax", row_number)
                except ValueError:
                    invalid_boxes += 1
                    continue

                try:
                    with Image.open(image_path) as im:
                        actual_w, actual_h = im.size
                except (UnidentifiedImageError, OSError):
                    invalid_boxes += 1
                    continue

                # Reject malformed/out-of-bounds boxes rather than silently altering labels.
                if (
                    actual_w <= 0 or actual_h <= 0
                    or xmin < 0 or ymin < 0
                    or xmax > actual_w or ymax > actual_h
                    or xmax <= xmin or ymax <= ymin
                ):
                    invalid_boxes += 1
                    continue

                x_center = ((xmin + xmax) / 2.0) / actual_w
                y_center = ((ymin + ymax) / 2.0) / actual_h
                box_w = (xmax - xmin) / actual_w
                box_h = (ymax - ymin) / actual_h
                grouped[image_path].append(
                    f"{class_to_id[class_name]} {x_center:.6f} {y_center:.6f} {box_w:.6f} {box_h:.6f}"
                )
            if missing_images:
                say(f"{split_label}: {len(missing_images)} CSV rows could not resolve image files.")
            if invalid_boxes:
                say(f"{split_label}: rejected {invalid_boxes} invalid boxes or unreadable images.")
            return grouped, {
                "csv_rows": len(rows),
                "unmatched_image_rows": len(missing_images),
                "invalid_or_unreadable_rows": invalid_boxes,
                "missing_class_rows": missing_classes,
            }

        train_grouped, train_row_stats = group_rows(train_rows, train_index, "TRAIN")
        test_grouped, test_row_stats = group_rows(test_rows, test_index, "TEST")

        test_images = list(test_grouped.keys())
        test_hashes = set()
        unique_test_images = []
        test_duplicates = 0
        for image_path in test_images:
            digest = image_digest(image_path)
            if digest in test_hashes:
                test_duplicates += 1
                continue
            test_hashes.add(digest)
            unique_test_images.append(image_path)
        test_images = unique_test_images


        train_hashes = set(test_hashes)
        unique_train_images = []
        train_duplicates = 0
        for image_path in train_images:
            digest = image_digest(image_path)
            if digest in train_hashes:
                train_duplicates += 1
                continue
            train_hashes.add(digest)
            unique_train_images.append(image_path)
        train_images = unique_train_images
        if train_duplicates or test_duplicates:
            say(
                f"Removed exact duplicate images to avoid split leakage: "
                f"{train_duplicates} from TRAIN/VAL candidates, {test_duplicates} from TEST."
            )

        if len(train_images) < 5:
            raise RuntimeError("Too few valid TRAIN images were found after matching CSV labels.")
        rng = random.Random(args.seed)
        rng.shuffle(train_images)
        val_count = max(1, round(len(train_images) * args.val_fraction))
        val_images = train_images[:val_count]
        final_train_images = train_images[val_count:]

        if not final_train_images or not val_images or not test_grouped:
            raise RuntimeError("A required split is empty. Review source files and annotations.")

        output_created = True
        for split in ("train", "val", "test"):
            (output_dir / "images" / split).mkdir(parents=True, exist_ok=True)
            (output_dir / "labels" / split).mkdir(parents=True, exist_ok=True)

        def export_split(split_name: str, images: List[Path], grouped: dict):
            count_boxes = 0
            for index, image_path in enumerate(images, start=1):
                safe_name = image_path.name
                destination_image = output_dir / "images" / split_name / safe_name
                destination_label = output_dir / "labels" / split_name / f"{image_path.stem}.txt"
                if destination_image.exists() or destination_label.exists():
                    raise RuntimeError(f"Duplicate filename encountered during export: {safe_name}")
                shutil.copy2(image_path, destination_image)
                lines = grouped[image_path]
                destination_label.write_text("\n".join(lines) + "\n", encoding="utf-8")
                count_boxes += len(lines)
            return len(images), count_boxes

        train_stats = export_split("train", final_train_images, train_grouped)
        val_stats = export_split("val", val_images, train_grouped)
        test_stats = export_split("test", test_images, test_grouped)

        yaml_lines = [
            "# Generated from PlantDoc Object Detection dataset",
            "# Class IDs are zero-based and match the names below.",
            "# Image paths are relative to this file.",
            "train: images/train",
            "val: images/val",
            "test: images/test",
            "",
            "names:",
        ]
        for class_id, class_name in enumerate(class_names):
            yaml_lines.append(f"  {class_id}: {json.dumps(class_name, ensure_ascii=False)}")
        (output_dir / "data.yaml").write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")

        report = {
            "dataset": "PlantDoc Object Detection",
            "source_repository": "https://github.com/pratikkayal/PlantDoc-Object-Detection-Dataset",
            "task": "object_detection",
            "format": "YOLO",
            "seed": args.seed,
            "validation_fraction_from_original_train": args.val_fraction,
            "classes": [{"id": i, "name": name} for i, name in enumerate(class_names)],
            "source_rows": {
                "train": train_row_stats,
                "test": test_row_stats,
            },
            "duplicate_images_removed": {
                "train_and_val_candidates": train_duplicates,
                "test": test_duplicates,
            },
            "splits": {
                "train": {"images": train_stats[0], "boxes": train_stats[1]},
                "val": {"images": val_stats[0], "boxes": val_stats[1]},
                "test": {"images": test_stats[0], "boxes": test_stats[1]},
            },
            "notes": [
                "Counts reflect successfully matched and validated local files, not the repository's advertised counts.",
                "Exact duplicate image content is assigned to only one split; original TEST images take priority over TRAIN/VAL.",
                "The source images were scraped from the internet; verify individual image rights before commercial use.",
                "This script prepares data only. It does not install Ultralytics, train a model, or create model weights.",
                "Open a sample of exported images and labels in an annotation viewer before training."
            ],
        }
        (output_dir / "dataset_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if source_created and not args.keep_extracted_source:
            shutil.rmtree(source_dir)
            say("Removed temporary extracted source; the downloaded archive is retained.")
        say("Dataset conversion completed.")
        say(f"Output: {output_dir}")
        say(f"Classes: {len(class_names)}")
        say(f"TRAIN: {train_stats[0]} images / {train_stats[1]} boxes")
        say(f"VAL:   {val_stats[0]} images / {val_stats[1]} boxes")
        say(f"TEST:  {test_stats[0]} images / {test_stats[1]} boxes")
        say("Next: validate the dataset visually and with the project's Dataset Quality Control step.")
        return 0

    except Exception as exc:
        if output_created and output_dir.exists():
            shutil.rmtree(output_dir)
        if source_created and not args.keep_extracted_source and source_dir.exists():
            shutil.rmtree(source_dir)
        say(f"FAILED: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
