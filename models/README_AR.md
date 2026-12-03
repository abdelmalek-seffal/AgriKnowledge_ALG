# AgriVision AI — PlantDoc Dataset Preparation

## What this package does

This utility downloads the public **PlantDoc Object Detection** repository and converts its CSV bounding-box annotations into Ultralytics YOLO format:

- Downloads the source repository ZIP.
- Finds the original `TRAIN`, `TEST`, `train_labels.csv`, and `test_labels.csv`.
- Converts pixel boxes (`xmin, ymin, xmax, ymax`) into normalized YOLO labels.
- Creates a deterministic validation split from unique valid original training images.
- Preserves the original test split.
- Removes exact duplicate image content across splits, prioritizing TEST over TRAIN/VAL.
- Writes a generated `data.yaml`, class map, and dataset report.
- Reports unmatched source rows and rejected boxes, and does not overwrite a non-empty output directory.

**It does not train a model and does not create `best.pt` or `last.pt`.**

## Run on Windows

1. Keep the provided `models/tools/prepare_plantdoc.py` and `models/requirements-plantdoc.txt` files in place.
2. Double-click the project-root `run_prepare_plantdoc.bat`. It uses the project `.venv` when available and resolves all data paths from the project root.
3. The script downloads the source archive and creates:

```text
datasets/
├── source/
│   └── plantdoc_source.zip
└── plant_disease_plantdoc/
    ├── data.yaml
    ├── dataset_report.json
    ├── images/
    │   ├── train/
    │   ├── val/
    │   └── test/
    └── labels/
        ├── train/
        ├── val/
        └── test/
```

The existing `datasets/plant-disease` starter folder is not overwritten. Re-running the batch skips a complete existing output without changing it. The extracted source is temporary and removed after successful conversion by default; the original ZIP is retained. Use `--keep-extracted-source` to keep the extracted copy.

## Requirements

- Windows 10/11
- Python 3.10 or newer
- Internet access for the initial download
- Free disk space: at least 3 GB for the downloaded archive and conversion workspace

The preparer installs only Pillow. It does not install PyTorch or Ultralytics because those are training dependencies, not data-conversion dependencies.

## Source dataset

- Repository: https://github.com/pratikkayal/PlantDoc-Object-Detection-Dataset
- Original paper: Singh et al., *PlantDoc: A Dataset for Visual Plant Disease Detection*, CoDS-COMAD 2020.
- The object-detection repository describes a 13-crop, 29-class dataset with CSV pixel bounding boxes and a CC BY 4.0 repository licence.

### Licence caution

The PlantDoc project describes its images as internet-scraped. A repository-level CC BY 4.0 notice does not necessarily resolve the copyright status of every third-party photograph. Keep attribution, check the source terms, and do not assume commercial redistribution or deployment is cleared without verifying the individual image rights and applicable licence terms.

Ultralytics itself has separate licensing terms. Check those terms independently before distributing a product or offering a hosted service.

## Important quality checks before training

- Open samples from `images/train`, `images/val`, and `images/test`.
- Visually verify the generated YOLO boxes against the images.
- Inspect `dataset_report.json` for actual matched image/box counts.
- Check whether each disease class has sufficient examples in all relevant splits.
- The dataset is not Algeria-specific and should not be treated as a validated local diagnostic model.
- Add local field images later and annotate them using the same verified class taxonomy.

## Manual command

From the project root:

```bash
python -m pip install -r models/requirements-plantdoc.txt
python models/tools/prepare_plantdoc.py
```

Optional settings:

```bash
python models/tools/prepare_plantdoc.py --val-fraction 0.20 --seed 42
```

To use a source archive that you downloaded yourself, extract it under `datasets/source/plantdoc` and run:

```bash
python models/tools/prepare_plantdoc.py --no-download
```

To choose a different output directory:

```bash
python models/tools/prepare_plantdoc.py --output datasets/plantdoc_yolo_v2
```
