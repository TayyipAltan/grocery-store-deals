# TODO: account for the fact that one promotion could be pertain to multiple images
import os

from datetime import datetime, timezone
from pathlib import Path

ROOT_PATH = Path(__file__).parents[2]
DATA_DIR = ROOT_PATH / "data"

RUNS_DIR_ENV_VAR = "GROCERY_RUNS_DIR"

def runs_dir() -> Path:
    """Root of all extraction run artifacts.

    Overridable via GROCERY_RUNS_DIR so tests can write to a temp directory."""
    override = os.environ.get(RUNS_DIR_ENV_VAR)
    if override:
        return Path(override)
    return ROOT_PATH / "runs" / "extraction"


def new_run_id(prompt_version: str, model: str) -> str:
    """Creates a sortable run id: utc timestamp, prompt_version, model"""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{timestamp}_{prompt_version}_{model.replace('/', '-')}"


def run_dir(run_id: str) -> Path:
    return runs_dir() / run_id


def manifest_path(run_id: str) -> Path:
    return run_dir(run_id) / "manifest.json"


def extraction_path(run_id: str, image_id: str) -> Path:
    return run_dir(run_id) / "extractions" / f"{image_id}.json"


def crop_path(run_id: str, image_id: str, product_id: str) -> Path:
    return run_dir(run_id) / "crops" / image_id / f"{product_id}.jpg"


def overlay_path(run_id: str, image_id: str) -> Path:
    return run_dir(run_id) / "overlays" / f"{image_id}.jpg"


def index_path() -> Path:
    return runs_dir() / "index.jsonl"


def promoted_path() -> Path:
    return runs_dir() / "promoted.json"


def image_id(image_path) -> str:
    return Path(image_path).stem


def relative_to_run(path: Path, run_id: str) -> str:
    """Path relative to the run directory, posix-style, so records stay portable."""
    return path.relative_to(run_dir(run_id)).as_posix()