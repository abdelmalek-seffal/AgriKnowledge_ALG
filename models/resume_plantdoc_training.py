import argparse
import os
import shutil
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RUN_DIR = BASE / "runs" / "detect" / "plantdoc-30-continuation"
WEIGHTS_DIR = RUN_DIR / "weights"
LAST_CHECKPOINT = WEIGHTS_DIR / "last.pt"
SAFE_CHECKPOINT = WEIGHTS_DIR / "last.safe.pt"
DATA_YAML = BASE / "datasets" / "plant_disease_plantdoc" / "data.yaml"


def atomic_copy(source: Path, destination: Path) -> None:
    temporary = destination.with_name(destination.name + ".tmp")
    shutil.copy2(source, temporary)
    os.replace(temporary, destination)


def load_checkpoint():
    from ultralytics import YOLO

    errors = []
    for checkpoint in (LAST_CHECKPOINT, SAFE_CHECKPOINT):
        if not checkpoint.is_file():
            continue
        try:
            return YOLO(str(checkpoint)), checkpoint
        except Exception as exc:
            errors.append(f"{checkpoint}: {exc}")
            print(f"Could not load checkpoint {checkpoint}: {exc}", file=sys.stderr)

    if errors:
        raise RuntimeError("No usable training checkpoint was found:\n" + "\n".join(errors))
    raise FileNotFoundError(
        f"No checkpoint found. Expected {LAST_CHECKPOINT} or {SAFE_CHECKPOINT}."
    )


def save_recovery_checkpoint(trainer) -> None:
    source = Path(trainer.last)
    if not source.is_file():
        raise FileNotFoundError(f"Ultralytics did not create its checkpoint: {source}")
    atomic_copy(source, SAFE_CHECKPOINT)
    print(f"Recovery checkpoint saved: {SAFE_CHECKPOINT}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Resume saved PlantDoc YOLO training.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Load and verify the saved checkpoint without starting training.",
    )
    args = parser.parse_args()

    if not DATA_YAML.is_file():
        raise FileNotFoundError(f"PlantDoc config not found: {DATA_YAML}")

    model, checkpoint = load_checkpoint()
    print(f"Using checkpoint: {checkpoint}", flush=True)

    if args.check:
        print("Checkpoint loaded successfully; training was not started.")
        return 0

    WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)
    if checkpoint == LAST_CHECKPOINT:
        atomic_copy(LAST_CHECKPOINT, SAFE_CHECKPOINT)

    model.add_callback("on_model_save", save_recovery_checkpoint)
    model.train(resume=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
