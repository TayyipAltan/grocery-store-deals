# Extraction Run Artifacts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn `src/extraction/run.py` from a single-image scratch script into a reproducible batch run that writes a self-describing JSON record per image, saves a cropped image per product with the crop path stored *on that product's JSON entry*, and appends one summary line per run to `runs/extraction/index.jsonl`.

**Architecture:** Every execution gets a `run_id` and its own immutable directory under `runs/extraction/<run_id>/` holding `manifest.json`, `extractions/<image_id>.json`, `crops/<image_id>/<product_id>.jpg` and `overlays/<image_id>.jpg`. Product↔crop matching is solved by construction, not by a join: each product in the JSON carries a `product_id` and a `crop_path` relative to the run directory, so the dashboard reads one JSON file and already has the image path for every product. A `promoted.json` pointer names the one run the dashboard serves, keeping experiment artifacts (many, disposable) separate from serving artifacts (one current version). No MLflow — `index.jsonl` read with `pd.read_json(lines=True)` gives the run comparison table.

**Tech Stack:** Python 3.12, pydantic v2, Pillow, matplotlib, google-genai, pytest.

**Out of scope:** the eval matcher (`src/eval/compare.py`) and the Streamlit dashboard itself. This plan produces the artifacts both will consume.

---

## File Structure

| File | Responsibility |
|---|---|
| `src/extraction/paths.py` | **Create.** Single source of truth for the run directory layout. Nothing else builds paths by hand. |
| `src/extraction/records.py` | **Create.** Pydantic models for what lands on disk: `ProductRecord`, `ExtractionRecord`, `RunManifest`, plus `build_record`. |
| `src/extraction/store.py` | **Create.** All disk I/O: write records, save crops, append the index, promote a run, read a run back. |
| `src/extraction/viz.py` | **Modify.** Add clamped integer `pixel_bbox`; make `crop_product` use it; add headless `save_overlay`. |
| `src/extraction/helper_functions.py` | **Modify.** Add `load_prompt_meta` returning the template text plus its sha256. |
| `src/extraction/client.py` | **Modify.** Move the 503 retry loop out of `run.py` into `generate_with_retry`. |
| `src/extraction/run.py` | **Rewrite.** Batch loop over images, wiring the above together, with an argparse entrypoint. |
| `tests/` | **Create.** pytest suite for the pure logic (paths, bbox clamping, record building, store round-trip). No network. |
| `.gitignore` | **Modify.** Ignore `runs/`. |

`data/` is already gitignored in full; `runs/` currently is not, and the existing `runs/detect`, `runs/segment` directories are ultralytics output — that is why our artifacts go under `runs/extraction/` rather than `runs/`.

---

### Task 1: Test scaffolding and gitignore

**Files:**
- Modify: `.gitignore`
- Modify: `requirements.txt`
- Create: `tests/conftest.py`
- Create: `pytest.ini`

The existing modules use flat imports (`from schemas import Product`), which only resolve when `src/extraction` is on `sys.path`. `conftest.py` adds it so tests can import them without restructuring the package.

- [ ] **Step 1: Add `runs/` to `.gitignore`**

Append to the end of `.gitignore`:

```gitignore
# Extraction + ultralytics run artifacts
runs/
```

- [ ] **Step 2: Add pytest to requirements**

Append to the end of `requirements.txt`:

```
pytest
```

- [ ] **Step 3: Install it**

Run: `python -m pip install pytest`
Expected: `Successfully installed pytest-...`

- [ ] **Step 4: Create `pytest.ini`**

```ini
[pytest]
testpaths = tests
```

- [ ] **Step 5: Create `tests/conftest.py`**

```python
import sys
from pathlib import Path

# The extraction modules use flat imports (`from schemas import Product`), so the
# package directory itself has to be importable.
EXTRACTION_DIR = Path(__file__).parents[1] / "src" / "extraction"
sys.path.insert(0, str(EXTRACTION_DIR))
```

- [ ] **Step 6: Verify pytest collects an empty suite**

Run: `python -m pytest -q`
Expected: `no tests ran` (exit code 5), not an import or config error.

- [ ] **Step 7: Commit**

```bash
git add .gitignore requirements.txt pytest.ini tests/conftest.py
git commit -m "chore: add pytest scaffolding and ignore runs/" -m "Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 2: `paths.py` — the run directory layout

**Files:**
- Create: `src/extraction/paths.py`
- Test: `tests/test_paths.py`

`runs_dir()` reads the `GROCERY_RUNS_DIR` environment variable so tests can redirect all writes into `tmp_path` without touching the real repo.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_paths.py`:

```python
import re

import paths


def test_runs_dir_honours_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("GROCERY_RUNS_DIR", str(tmp_path))
    assert paths.runs_dir() == tmp_path


def test_new_run_id_encodes_timestamp_prompt_and_model():
    run_id = paths.new_run_id(prompt_version="v2", model="gemini-3.6-flash")
    assert re.fullmatch(r"\d{8}T\d{6}Z_v2_gemini-3\.6-flash", run_id)


def test_new_run_id_sanitises_slashes_in_model_name():
    run_id = paths.new_run_id(prompt_version="v2", model="models/gemini-3.6-flash")
    assert "/" not in run_id
    assert run_id.endswith("_models-gemini-3.6-flash")


def test_artifact_paths_are_nested_under_the_run_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GROCERY_RUNS_DIR", str(tmp_path))
    run_id = "20260905T120000Z_v2_flash"

    assert paths.run_dir(run_id) == tmp_path / run_id
    assert paths.manifest_path(run_id) == tmp_path / run_id / "manifest.json"
    assert paths.extraction_path(run_id, "a1") == tmp_path / run_id / "extractions" / "a1.json"
    assert paths.crop_path(run_id, "a1", "a1_p00") == tmp_path / run_id / "crops" / "a1" / "a1_p00.jpg"
    assert paths.overlay_path(run_id, "a1") == tmp_path / run_id / "overlays" / "a1.jpg"
    assert paths.index_path() == tmp_path / "index.jsonl"
    assert paths.promoted_path() == tmp_path / "promoted.json"


def test_image_id_is_the_filename_stem():
    assert paths.image_id("data/test/a1_story_27062026.jpg") == "a1_story_27062026"


def test_relative_to_run_uses_posix_separators(tmp_path, monkeypatch):
    monkeypatch.setenv("GROCERY_RUNS_DIR", str(tmp_path))
    run_id = "20260905T120000Z_v2_flash"

    relative = paths.relative_to_run(paths.crop_path(run_id, "a1", "a1_p00"), run_id)

    assert relative == "crops/a1/a1_p00.jpg"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_paths.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'paths'`

- [ ] **Step 3: Write the implementation**

Create `src/extraction/paths.py`:

```python
import os

from datetime import datetime, timezone
from pathlib import Path

ROOT_PATH = Path(__file__).parents[2]
DATA_DIR = ROOT_PATH / "data"

RUNS_DIR_ENV_VAR = "GROCERY_RUNS_DIR"


def runs_dir() -> Path:
    """Root of all extraction run artifacts.

    Overridable via GROCERY_RUNS_DIR so tests can write to a temp directory.
    `runs/detect` and `runs/segment` belong to ultralytics, hence the subdirectory.
    """
    override = os.environ.get(RUNS_DIR_ENV_VAR)
    if override:
        return Path(override)
    return ROOT_PATH / "runs" / "extraction"


def new_run_id(prompt_version: str, model: str) -> str:
    """Sortable, self-describing run id: <utc timestamp>_<prompt version>_<model>."""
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_paths.py -q`
Expected: PASS, 6 passed

- [ ] **Step 5: Commit**

```bash
git add src/extraction/paths.py tests/test_paths.py
git commit -m "feat: add run artifact path layout" -m "Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 3: Clamped pixel bounding boxes and headless overlays

**Files:**
- Modify: `src/extraction/viz.py`
- Test: `tests/test_viz.py`

Gemini bboxes are model output: they can exceed the 0–1000 range, come back reversed, or be zero-area. `PIL.Image.crop` silently pads out-of-bounds regions with black instead of failing, so clamping has to happen before cropping. `pixel_bbox` returns `None` for a box that cannot produce a real crop, and the caller skips that product rather than writing a 0-byte or black image.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_viz.py`:

```python
from PIL import Image

import viz
from schemas import Product


def test_pixel_bbox_converts_from_the_0_1000_scale():
    # Gemini order is [ymin, xmin, ymax, xmax].
    assert viz.pixel_bbox([100, 200, 500, 600], img_width=1000, img_height=2000) == (200, 200, 600, 1000)


def test_pixel_bbox_clamps_to_the_image():
    assert viz.pixel_bbox([-50, -50, 1200, 1200], img_width=100, img_height=100) == (0, 0, 100, 100)


def test_pixel_bbox_normalises_reversed_coordinates():
    assert viz.pixel_bbox([500, 600, 100, 200], img_width=1000, img_height=1000) == (200, 100, 600, 500)


def test_pixel_bbox_returns_none_for_a_zero_area_box():
    assert viz.pixel_bbox([500, 500, 500, 500], img_width=1000, img_height=1000) is None


def test_crop_product_crops_within_the_image_bounds():
    img = Image.new("RGB", (1000, 1000), "white")
    product = Product(is_product_photo=True, bounding_box=[0, 0, 500, 250])

    crop = viz.crop_product(img, product)

    assert crop.size == (250, 500)


def test_crop_product_rejects_a_product_without_a_usable_box():
    img = Image.new("RGB", (1000, 1000), "white")
    product = Product(is_product_photo=True, bounding_box=None)

    try:
        viz.crop_product(img, product)
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_save_overlay_writes_a_readable_image(tmp_path):
    img = Image.new("RGB", (400, 400), "white")
    products = [
        Product(
            is_product_photo=True,
            bounding_box=[100, 100, 300, 300],
            product_name="Kipfilet",
            price="5.49",
        )
    ]
    out = tmp_path / "nested" / "overlay.jpg"

    viz.save_overlay(img, products, out)

    assert out.exists()
    with Image.open(out) as written:
        assert written.size[0] > 0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_viz.py -q`
Expected: FAIL — `AttributeError: module 'viz' has no attribute 'pixel_bbox'`

- [ ] **Step 3: Rewrite `src/extraction/viz.py`**

Replace the whole file with:

```python
from pathlib import Path
from typing import Optional

from PIL import Image
from matplotlib.patches import Rectangle
import matplotlib
import matplotlib.pyplot as plt

from schemas import Product


def denormalize_bbox(bbox, img_width, img_height):
    """Gemini bboxes are [ymin, xmin, ymax, xmax] on a 0-1000 scale."""
    ymin, xmin, ymax, xmax = bbox
    return (
        xmin / 1000 * img_width,
        ymin / 1000 * img_height,
        xmax / 1000 * img_width,
        ymax / 1000 * img_height,
    )


def pixel_bbox(bbox, img_width: int, img_height: int) -> Optional[tuple[int, int, int, int]]:
    """Integer (x0, y0, x1, y1) clamped to the image, or None if it has no area.

    Model output is not trusted: coordinates can be reversed or out of range, and
    PIL pads out-of-bounds crops with black rather than raising.
    """
    x0, y0, x1, y1 = denormalize_bbox(bbox, img_width, img_height)

    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))

    x0 = max(0, round(x0))
    y0 = max(0, round(y0))
    x1 = min(img_width, round(x1))
    y1 = min(img_height, round(y1))

    if x1 - x0 < 1 or y1 - y0 < 1:
        return None

    return (x0, y0, x1, y1)


def _product_figure(img: Image.Image, products):
    fig, ax = plt.subplots(figsize=(12, 12))
    ax.imshow(img)

    for product in products:
        if not product.is_product_photo or not product.bounding_box:
            continue
        box = pixel_bbox(product.bounding_box, img.width, img.height)
        if box is None:
            continue
        x0, y0, x1, y1 = box
        rect = Rectangle((x0, y0), x1 - x0, y1 - y0, edgecolor='red', facecolor='none', linewidth=2)
        ax.add_patch(rect)
        label = f"{product.product_name} ({product.price})"
        ax.text(x0, y0, label, color='white', fontsize=8, bbox=dict(facecolor='red', alpha=0.7, pad=1))

    ax.axis('off')
    return fig


def draw_product_cells(img: Image.Image, products):
    """Show the annotated image interactively (notebook / cell use)."""
    _product_figure(img, products)
    plt.show()


def save_overlay(img: Image.Image, products, path: Path) -> Path:
    """Write the annotated image to disk without opening a window."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    previous_backend = matplotlib.get_backend()
    matplotlib.use("Agg", force=True)
    try:
        fig = _product_figure(img, products)
        fig.savefig(path, bbox_inches="tight", dpi=150)
        plt.close(fig)
    finally:
        matplotlib.use(previous_backend, force=True)

    return path


def crop_product(img: Image.Image, product: Product) -> Image.Image:
    if not product.bounding_box:
        raise ValueError("Product does not have a bounding box.")

    box = pixel_bbox(product.bounding_box, img.width, img.height)
    if box is None:
        raise ValueError(f"Product bounding box has no area within the image: {product.bounding_box}")

    return img.crop(box)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_viz.py -q`
Expected: PASS, 7 passed

- [ ] **Step 5: Commit**

```bash
git add src/extraction/viz.py tests/test_viz.py
git commit -m "feat: clamp product bounding boxes and save overlays headlessly" -m "Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 4: `records.py` — what actually lands on disk

**Files:**
- Create: `src/extraction/records.py`
- Test: `tests/test_records.py`

This is the task that solves crop↔product matching. `Product` stays exactly as it is, because it doubles as the Gemini `response_schema` and must not gain fields the model would try to fill. `ProductRecord` subclasses it and adds the three fields that only exist on disk: `product_id`, `pixel_bbox` (so a later eval matcher can compute IoU without re-deriving it) and `crop_path`. `ExtractionRecord` subclasses `FlyerExtraction`, narrowing `products` to `list[ProductRecord]`, which inherits the existing date serializer instead of duplicating it.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_records.py`:

```python
import json
from datetime import date

import records
from schemas import FlyerExtraction, Product


def _extraction():
    return FlyerExtraction(
        deal_start_date=date(2026, 6, 27),
        deal_end_date=date(2026, 6, 28),
        products=[
            Product(is_product_photo=True, bounding_box=[0, 0, 500, 500], product_name="Kipfilet", price="5.49"),
            Product(is_product_photo=False),
            Product(is_product_photo=True, bounding_box=[500, 500, 1000, 1000], product_name="Hele Kip", price="3.99"),
        ],
    )


def _build():
    return records.build_record(
        _extraction(),
        run_id="20260905T120000Z_v2_flash",
        image_id="a1_story_27062026",
        image_path="data/test/a1_story_27062026.jpg",
        image_size=(1000, 2000),
        model="gemini-3.6-flash",
        prompt_name="flyer_extraction",
        prompt_version="v2",
        prompt_sha256="abc123",
        attempts=1,
        latency_s=4.2,
        usage={"total_token_count": 900},
    )


def test_build_record_assigns_stable_positional_product_ids():
    record = _build()
    assert [p.product_id for p in record.products] == [
        "a1_story_27062026_p00",
        "a1_story_27062026_p01",
        "a1_story_27062026_p02",
    ]


def test_build_record_stores_pixel_boxes_only_for_product_photos():
    record = _build()
    assert record.products[0].pixel_bbox == [0, 0, 500, 1000]
    assert record.products[1].pixel_bbox is None
    assert record.products[2].pixel_bbox == [500, 1000, 1000, 2000]


def test_build_record_leaves_crop_paths_unset():
    record = _build()
    assert all(p.crop_path is None for p in record.products)


def test_build_record_preserves_the_extraction_payload():
    record = _build()
    assert record.deal_start_date == date(2026, 6, 27)
    assert record.products[0].product_name == "Kipfilet"
    assert record.products[0].price == "5.49"


def test_build_record_carries_the_run_metadata():
    record = _build()
    assert record.schema_version == records.SCHEMA_VERSION
    assert record.run_id == "20260905T120000Z_v2_flash"
    assert record.model == "gemini-3.6-flash"
    assert record.prompt_version == "v2"
    assert record.prompt_sha256 == "abc123"
    assert record.attempts == 1
    assert record.latency_s == 4.2
    assert record.usage == {"total_token_count": 900}


def test_record_serialises_dates_in_the_flyer_format():
    payload = json.loads(_build().model_dump_json())
    assert payload["deal_start_date"] == "27-06-2026"
    assert payload["deal_end_date"] == "28-06-2026"


def test_record_round_trips_through_json():
    record = _build()
    record.products[0].crop_path = "crops/a1_story_27062026/a1_story_27062026_p00.jpg"

    restored = records.ExtractionRecord.model_validate_json(record.model_dump_json())

    assert restored.products[0].crop_path == "crops/a1_story_27062026/a1_story_27062026_p00.jpg"
    assert restored.products[0].product_id == "a1_story_27062026_p00"


def test_manifest_index_entry_drops_the_image_list():
    manifest = records.RunManifest(
        run_id="20260905T120000Z_v2_flash",
        git_sha="deadbeef",
        model="gemini-3.6-flash",
        prompt_name="flyer_extraction",
        prompt_version="v2",
        prompt_sha256="abc123",
        n_images=2,
        n_failed=0,
        n_products=10,
        n_crops=8,
        total_tokens=1800,
        total_latency_s=9.1,
        images=["a1_story_27062026", "ist_post_24062026_1"],
    )

    entry = manifest.index_entry()

    assert "images" not in entry
    assert entry["run_id"] == "20260905T120000Z_v2_flash"
    assert entry["n_crops"] == 8
    assert isinstance(entry["created_at"], str)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_records.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'records'`

- [ ] **Step 3: Write the implementation**

Create `src/extraction/records.py`:

```python
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from schemas import FlyerExtraction, Product
from viz import pixel_bbox

SCHEMA_VERSION = 1


class ProductRecord(Product):
    """A product as stored on disk: the model's fields plus how to find its crop.

    The crop path lives on the product itself so the dashboard never has to join a
    separate mapping — read one JSON, and every product already points at its image.
    """

    product_id: str
    pixel_bbox: Optional[list[int]] = None
    crop_path: Optional[str] = None


class ExtractionRecord(FlyerExtraction):
    """One image's extraction plus everything needed to reproduce and score it."""

    schema_version: int = SCHEMA_VERSION
    run_id: str
    image_id: str
    image_path: str
    image_width: int
    image_height: int
    model: str
    prompt_name: str
    prompt_version: str
    prompt_sha256: str
    attempts: int
    latency_s: float
    usage: Optional[dict[str, Any]] = None
    products: list[ProductRecord]


class RunManifest(BaseModel):
    """Run-level summary. Also the shape of one line in index.jsonl."""

    schema_version: int = SCHEMA_VERSION
    run_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    git_sha: Optional[str] = None
    model: str
    prompt_name: str
    prompt_version: str
    prompt_sha256: str
    n_images: int
    n_failed: int
    n_products: int
    n_crops: int
    total_tokens: int
    total_latency_s: float
    images: list[str]

    def index_entry(self) -> dict[str, Any]:
        """JSON-safe summary for index.jsonl, without the per-run image list."""
        return self.model_dump(mode="json", exclude={"images"})


def build_record(
    extraction: FlyerExtraction,
    *,
    run_id: str,
    image_id: str,
    image_path: str,
    image_size: tuple[int, int],
    model: str,
    prompt_name: str,
    prompt_version: str,
    prompt_sha256: str,
    attempts: int,
    latency_s: float,
    usage: Optional[dict[str, Any]] = None,
) -> ExtractionRecord:
    """Wrap a raw extraction into the on-disk record, assigning product ids.

    Ids are positional within the image (`<image_id>_p00`). They are stable for the
    life of the record, which is what the dashboard needs; cross-run identity is the
    eval matcher's job, which is why the pixel box is stored alongside.
    """
    img_width, img_height = image_size

    product_records = []
    for index, product in enumerate(extraction.products):
        box = None
        if product.is_product_photo and product.bounding_box:
            box = pixel_bbox(product.bounding_box, img_width, img_height)

        product_records.append(
            ProductRecord(
                **product.model_dump(),
                product_id=f"{image_id}_p{index:02d}",
                pixel_bbox=list(box) if box else None,
            )
        )

    return ExtractionRecord(
        run_id=run_id,
        image_id=image_id,
        image_path=image_path,
        image_width=img_width,
        image_height=img_height,
        model=model,
        prompt_name=prompt_name,
        prompt_version=prompt_version,
        prompt_sha256=prompt_sha256,
        attempts=attempts,
        latency_s=latency_s,
        usage=usage,
        deal_start_date=extraction.deal_start_date,
        deal_end_date=extraction.deal_end_date,
        products=product_records,
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_records.py -q`
Expected: PASS, 8 passed

- [ ] **Step 5: Commit**

```bash
git add src/extraction/records.py tests/test_records.py
git commit -m "feat: add on-disk extraction record models with per-product crop paths" -m "Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 5: Prompt hashing and the retry loop

**Files:**
- Modify: `src/extraction/helper_functions.py`
- Modify: `src/extraction/client.py`
- Test: `tests/test_helper_functions.py`

The hash is of the *raw template*, before `.format(categories=...)`, so two runs are comparable iff the template file is byte-identical. The retry loop moves out of `run.py` because the batch loop must not re-implement it per image.

- [ ] **Step 1: Write the failing test**

Create `tests/test_helper_functions.py`:

```python
import hashlib

import helper_functions


def test_load_prompt_meta_returns_the_template_and_its_sha256():
    text, sha = helper_functions.load_prompt_meta("flyer_extraction", "v2")

    assert "{categories}" in text
    assert sha == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert len(sha) == 64


def test_load_prompt_meta_text_matches_load_prompt():
    text, _ = helper_functions.load_prompt_meta("flyer_extraction", "v2")
    assert text == helper_functions.load_prompt("flyer_extraction", "v2")
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_helper_functions.py -q`
Expected: FAIL — `AttributeError: module 'helper_functions' has no attribute 'load_prompt_meta'`

- [ ] **Step 3: Add `load_prompt_meta` to `src/extraction/helper_functions.py`**

Replace the whole file with:

```python
import hashlib

from pathlib import Path

PROMPTS_DIR = Path(__file__).parents[2] / "prompts"


def load_prompt(name: str, version: str) -> str:
    prompt_path = PROMPTS_DIR / name / f'{version}.txt'
    return prompt_path.read_text(encoding='utf-8')


def load_prompt_meta(name: str, version: str) -> tuple[str, str]:
    """Return (template text, sha256 of the template).

    Hashed before formatting, so the digest identifies the prompt file itself and
    two runs are comparable only when the template is byte-identical.
    """
    text = load_prompt(name, version)
    return text, hashlib.sha256(text.encode('utf-8')).hexdigest()
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/test_helper_functions.py -q`
Expected: PASS, 2 passed

- [ ] **Step 5: Move the retry loop into `src/extraction/client.py`**

Append to `src/extraction/client.py` (and add `import time` to the imports at the top):

```python
def generate_with_retry(
    prompt: str,
    image: Image.Image,
    schema: type[BaseModel],
    max_retries: int = 10,
    sleep_s: float = 5.0,
) -> tuple[types.GenerateContentResponse, int]:
    """Generate with retries on 503, which the model returns under high demand.

    Returns (response, attempts). Any other error is raised immediately - only
    overload is worth waiting out.
    """
    for attempt in range(1, max_retries + 1):
        try:
            return generate_response(prompt, image, schema), attempt

        except errors.ServerError as e:
            if e.code != 503 or attempt == max_retries:
                raise

            print(f"Server overloaded (503), attempt {attempt}/{max_retries}, retrying in {sleep_s}s...")
            time.sleep(sleep_s)

    raise RuntimeError("unreachable: retry loop exhausted without returning or raising")
```

Also add to the imports at the top of `client.py`:

```python
import time

from google.genai import errors
```

- [ ] **Step 6: Verify the module still imports**

Run: `python -c "import sys; sys.path.insert(0, 'src/extraction'); import client; print(client.generate_with_retry)"`
Expected: `<function generate_with_retry at 0x...>`

- [ ] **Step 7: Commit**

```bash
git add src/extraction/helper_functions.py src/extraction/client.py tests/test_helper_functions.py
git commit -m "feat: hash prompt templates and move the 503 retry into the client" -m "Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 6: `store.py` — all disk I/O

**Files:**
- Create: `src/extraction/store.py`
- Test: `tests/test_store.py`

`save_crops` is where the matching is actually written: it crops each product, saves it at `crops/<image_id>/<product_id>.jpg`, and sets `crop_path` on that same product object before the record is serialized. A product whose box did not survive clamping keeps `crop_path = None`, and the dashboard renders a placeholder for it.

`load_promoted_records` is the single function the Streamlit app will call.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_store.py`:

```python
import json

import pytest
from PIL import Image

import paths
import records
import store
from schemas import FlyerExtraction, Product

RUN_ID = "20260905T120000Z_v2_flash"


@pytest.fixture
def runs_root(tmp_path, monkeypatch):
    monkeypatch.setenv("GROCERY_RUNS_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def record():
    extraction = FlyerExtraction(
        products=[
            Product(is_product_photo=True, bounding_box=[0, 0, 500, 500], product_name="Kipfilet", price="5.49"),
            Product(is_product_photo=False),
            # Zero-area box: survives into the record but cannot be cropped.
            Product(is_product_photo=True, bounding_box=[500, 500, 500, 500], product_name="Onleesbaar"),
        ],
    )
    return records.build_record(
        extraction,
        run_id=RUN_ID,
        image_id="a1",
        image_path="data/test/a1.jpg",
        image_size=(1000, 1000),
        model="gemini-3.6-flash",
        prompt_name="flyer_extraction",
        prompt_version="v2",
        prompt_sha256="abc123",
        attempts=1,
        latency_s=1.0,
    )


def test_save_crops_writes_one_file_per_croppable_product(runs_root, record):
    img = Image.new("RGB", (1000, 1000), "white")

    saved = store.save_crops(img, record)

    assert saved == 1
    assert paths.crop_path(RUN_ID, "a1", "a1_p00").exists()
    assert not paths.crop_path(RUN_ID, "a1", "a1_p02").exists()


def test_save_crops_records_the_path_on_the_matching_product(runs_root, record):
    img = Image.new("RGB", (1000, 1000), "white")

    store.save_crops(img, record)

    assert record.products[0].crop_path == "crops/a1/a1_p00.jpg"
    assert record.products[1].crop_path is None
    assert record.products[2].crop_path is None


def test_saved_crop_path_resolves_against_the_run_dir(runs_root, record):
    img = Image.new("RGB", (1000, 1000), "white")
    store.save_crops(img, record)

    resolved = paths.run_dir(RUN_ID) / record.products[0].crop_path

    with Image.open(resolved) as crop:
        assert crop.size == (500, 500)


def test_save_and_load_record_round_trip(runs_root, record):
    img = Image.new("RGB", (1000, 1000), "white")
    store.save_crops(img, record)

    store.save_record(record)
    loaded = store.load_record(RUN_ID, "a1")

    assert loaded.products[0].crop_path == "crops/a1/a1_p00.jpg"
    assert loaded.products[0].product_name == "Kipfilet"
    assert loaded.image_width == 1000


def test_save_record_writes_indented_json(runs_root, record):
    store.save_record(record)
    text = paths.extraction_path(RUN_ID, "a1").read_text(encoding="utf-8")
    assert "\n    " in text


def test_append_index_adds_one_line_per_run(runs_root):
    store.append_index({"run_id": "run-a", "n_images": 1})
    store.append_index({"run_id": "run-b", "n_images": 2})

    lines = paths.index_path().read_text(encoding="utf-8").strip().splitlines()

    assert len(lines) == 2
    assert json.loads(lines[1])["run_id"] == "run-b"


def test_promote_run_records_the_pointer(runs_root):
    store.promote_run(RUN_ID)
    assert store.load_promoted_run_id() == RUN_ID


def test_load_promoted_run_id_is_none_when_nothing_is_promoted(runs_root):
    assert store.load_promoted_run_id() is None


def test_load_promoted_records_returns_every_record_of_the_promoted_run(runs_root, record):
    img = Image.new("RGB", (1000, 1000), "white")
    store.save_crops(img, record)
    store.save_record(record)
    store.promote_run(RUN_ID)

    loaded = store.load_promoted_records()

    assert [r.image_id for r in loaded] == ["a1"]
    assert loaded[0].products[0].crop_path == "crops/a1/a1_p00.jpg"


def test_load_promoted_records_is_empty_when_nothing_is_promoted(runs_root):
    assert store.load_promoted_records() == []


def test_git_sha_is_a_string_or_none():
    sha = store.git_sha()
    assert sha is None or len(sha) == 40
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_store.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'store'`

- [ ] **Step 3: Write the implementation**

Create `src/extraction/store.py`:

```python
import json
import subprocess

from pathlib import Path
from typing import Any, Optional

from PIL import Image

import paths
from records import ExtractionRecord, RunManifest

CROP_QUALITY = 90


def git_sha() -> Optional[str]:
    """Current commit, so a run can be traced back to the code that produced it."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=paths.ROOT_PATH,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip() or None


def _write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def save_crops(img: Image.Image, record: ExtractionRecord) -> int:
    """Crop every product photo and record its path on that product.

    Mutates `record` in place: this is what ties a crop file to its JSON entry, so
    it must run before the record is serialized. Products whose box did not survive
    clamping keep crop_path = None.
    """
    saved = 0

    for product in record.products:
        if not product.is_product_photo or not product.pixel_bbox:
            continue

        crop = img.crop(tuple(product.pixel_bbox))
        path = paths.crop_path(record.run_id, record.image_id, product.product_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        crop.convert("RGB").save(path, format="JPEG", quality=CROP_QUALITY)

        product.crop_path = paths.relative_to_run(path, record.run_id)
        saved += 1

    return saved


def save_record(record: ExtractionRecord) -> Path:
    path = paths.extraction_path(record.run_id, record.image_id)
    return _write_text(path, json.dumps(json.loads(record.model_dump_json()), indent=4))


def load_record(run_id: str, image_id: str) -> ExtractionRecord:
    path = paths.extraction_path(run_id, image_id)
    return ExtractionRecord.model_validate_json(path.read_text(encoding="utf-8"))


def iter_records(run_id: str) -> list[ExtractionRecord]:
    directory = paths.run_dir(run_id) / "extractions"
    if not directory.exists():
        return []
    return [
        ExtractionRecord.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]


def save_manifest(manifest: RunManifest) -> Path:
    path = paths.manifest_path(manifest.run_id)
    return _write_text(path, json.dumps(manifest.model_dump(mode="json"), indent=4))


def append_index(entry: dict[str, Any]) -> Path:
    """One line per run - `pd.read_json(index_path(), lines=True)` is the run table."""
    path = paths.index_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
    return path


def promote_run(run_id: str) -> Path:
    """Point the dashboard at this run. Experiment runs accumulate; one is served."""
    return _write_text(paths.promoted_path(), json.dumps({"run_id": run_id}, indent=4))


def load_promoted_run_id() -> Optional[str]:
    path = paths.promoted_path()
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("run_id")


def load_promoted_records() -> list[ExtractionRecord]:
    """Everything the dashboard needs: records whose products carry their crop paths."""
    run_id = load_promoted_run_id()
    if run_id is None:
        return []
    return iter_records(run_id)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_store.py -q`
Expected: PASS, 11 passed

- [ ] **Step 5: Run the whole suite**

Run: `python -m pytest -q`
Expected: PASS, 34 passed

- [ ] **Step 6: Commit**

```bash
git add src/extraction/store.py tests/test_store.py
git commit -m "feat: add run artifact store with crop-to-product linking" -m "Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 7: Rewrite `run.py` as a batch run

**Files:**
- Modify: `src/extraction/run.py` (replace the whole file)

The current file is a `#%%` cell script pinned to one hardcoded image with the retry loop inlined and a `# TODO: Write away to correct folder`. It becomes a loop that produces a complete run directory. A per-image failure is caught and counted rather than aborting the batch — a single 400 on one flyer should not throw away the other seven images' results.

- [ ] **Step 1: Replace `src/extraction/run.py`**

```python
import argparse
import time

from pathlib import Path

from PIL import Image

import paths
import store
from client import GEMINI_MODEL, generate_with_retry
from helper_functions import load_prompt_meta
from records import RunManifest, build_record
from schemas import FlyerExtraction, ProductCategory
from viz import save_overlay

DEFAULT_IMAGE_DIR = paths.DATA_DIR / "test"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}

PROMPT_NAME = "flyer_extraction"


def find_images(image_dir: Path) -> list[Path]:
    return sorted(p for p in image_dir.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)


def extract_image(
    image_path: Path,
    *,
    run_id: str,
    prompt: str,
    prompt_version: str,
    prompt_sha256: str,
    max_retries: int,
):
    """Run one image end to end and write its record, crops and overlay."""
    image_id = paths.image_id(image_path)

    with Image.open(image_path) as img:
        img = img.convert("RGB")

        started = time.monotonic()
        response, attempts = generate_with_retry(
            prompt, img, FlyerExtraction, max_retries=max_retries
        )
        latency_s = time.monotonic() - started

        extraction: FlyerExtraction = response.parsed

        usage = None
        if response.usage_metadata is not None:
            usage = response.usage_metadata.model_dump(mode="json", exclude_none=True)

        record = build_record(
            extraction,
            run_id=run_id,
            image_id=image_id,
            image_path=str(image_path),
            image_size=img.size,
            model=GEMINI_MODEL,
            prompt_name=PROMPT_NAME,
            prompt_version=prompt_version,
            prompt_sha256=prompt_sha256,
            attempts=attempts,
            latency_s=latency_s,
            usage=usage,
        )

        n_crops = store.save_crops(img, record)
        save_overlay(img, record.products, paths.overlay_path(run_id, image_id))

    store.save_record(record)
    return record, n_crops


def run_extraction(
    image_paths: list[Path],
    prompt_version: str = "v2",
    max_retries: int = 10,
    promote: bool = False,
) -> RunManifest:
    template, prompt_sha256 = load_prompt_meta(PROMPT_NAME, prompt_version)
    prompt = template.format(
        categories=", ".join(category.value for category in ProductCategory)
    )

    run_id = paths.new_run_id(prompt_version=prompt_version, model=GEMINI_MODEL)
    print(f"run_id: {run_id}")
    print(f"output: {paths.run_dir(run_id)}")

    processed, n_failed, n_products, n_crops = [], 0, 0, 0
    total_tokens, total_latency = 0, 0.0

    for index, image_path in enumerate(image_paths, start=1):
        print(f"[{index}/{len(image_paths)}] {image_path.name}", flush=True)
        try:
            record, crops = extract_image(
                image_path,
                run_id=run_id,
                prompt=prompt,
                prompt_version=prompt_version,
                prompt_sha256=prompt_sha256,
                max_retries=max_retries,
            )
        except Exception as e:
            # One bad flyer must not discard the rest of the batch.
            n_failed += 1
            print(f"    FAILED: {type(e).__name__}: {e}")
            continue

        processed.append(record.image_id)
        n_products += len(record.products)
        n_crops += crops
        total_latency += record.latency_s
        total_tokens += (record.usage or {}).get("total_token_count") or 0
        print(f"    {len(record.products)} products, {crops} crops, {record.latency_s:.1f}s")

    manifest = RunManifest(
        run_id=run_id,
        git_sha=store.git_sha(),
        model=GEMINI_MODEL,
        prompt_name=PROMPT_NAME,
        prompt_version=prompt_version,
        prompt_sha256=prompt_sha256,
        n_images=len(processed),
        n_failed=n_failed,
        n_products=n_products,
        n_crops=n_crops,
        total_tokens=total_tokens,
        total_latency_s=round(total_latency, 2),
        images=processed,
    )

    store.save_manifest(manifest)
    store.append_index(manifest.index_entry())

    if promote:
        store.promote_run(run_id)
        print(f"promoted {run_id} for the dashboard")

    print(f"done: {len(processed)} ok, {n_failed} failed, {n_crops} crops, {total_tokens} tokens")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Run flyer extraction over a folder of images.")
    parser.add_argument("--image-dir", type=Path, default=DEFAULT_IMAGE_DIR)
    parser.add_argument("--image", type=Path, action="append", help="Run a single image (repeatable).")
    parser.add_argument("--prompt-version", default="v2")
    parser.add_argument("--max-retries", type=int, default=10)
    parser.add_argument("--promote", action="store_true", help="Point the dashboard at this run.")
    args = parser.parse_args()

    image_paths = args.image or find_images(args.image_dir)
    if not image_paths:
        parser.error(f"no images found in {args.image_dir}")

    run_extraction(
        image_paths,
        prompt_version=args.prompt_version,
        max_retries=args.max_retries,
        promote=args.promote,
    )


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Verify the CLI parses without calling the API**

Run: `python src/extraction/run.py --help`
Expected: usage text listing `--image-dir`, `--image`, `--prompt-version`, `--max-retries`, `--promote`

- [ ] **Step 3: Verify image discovery finds the test set**

Run: `python -c "import sys; sys.path.insert(0,'src/extraction'); import run; print([p.name for p in run.find_images(run.DEFAULT_IMAGE_DIR)])"`
Expected: a list of 8 filenames, the `.mp4` files in `data/raw` correctly absent since only `data/test` is scanned

- [ ] **Step 4: Commit**

```bash
git add src/extraction/run.py
git commit -m "feat: turn run.py into a reproducible batch extraction run" -m "Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>"
```

---

### Task 8: Verify against the real API and promote

**Files:** none modified — this is a live smoke test that costs Gemini calls.

- [ ] **Step 1: Run a single image**

Run: `python src/extraction/run.py --image data/test/a1_story_27062026.jpg`
Expected: a `run_id` line, then `[1/1] a1_story_27062026.jpg` followed by a `N products, M crops, Xs` line and `done: 1 ok, 0 failed, ...`

- [ ] **Step 2: Confirm the run directory layout**

Run: `find runs/extraction -type f | sort`
Expected: `runs/extraction/index.jsonl`, plus under one `<run_id>/`: `manifest.json`, `extractions/a1_story_27062026.json`, `overlays/a1_story_27062026.jpg`, and one `crops/a1_story_27062026/a1_story_27062026_pNN.jpg` per product photo

- [ ] **Step 3: Confirm every crop path in the JSON resolves to a real file**

Run:
```bash
python - <<'PY'
import sys, json
sys.path.insert(0, "src/extraction")
import paths, store

run_id = json.loads(paths.index_path().read_text().strip().splitlines()[-1])["run_id"]
for record in store.iter_records(run_id):
    linked = [p for p in record.products if p.crop_path]
    print(record.image_id, len(record.products), "products,", len(linked), "linked crops")
    for product in linked:
        resolved = paths.run_dir(run_id) / product.crop_path
        assert resolved.exists(), f"missing crop for {product.product_id}: {resolved}"
        print("   ", product.product_id, product.product_name, product.price, "->", product.crop_path)
print("all crop paths resolve")
PY
```
Expected: one line per product photo pairing a product name and price with its crop file, ending in `all crop paths resolve`

- [ ] **Step 4: Eyeball the overlay against the crops**

Open `runs/extraction/<run_id>/overlays/a1_story_27062026.jpg` and a couple of files in `crops/a1_story_27062026/`. Confirm the crop contents match the labels drawn on the overlay — if boxes are systematically offset, the bug is in `denormalize_bbox`, not in the storage layer.

- [ ] **Step 5: Run the full test set and promote it**

Run: `python src/extraction/run.py --image-dir data/test --promote`
Expected: `[1/8]` … `[8/8]`, then `promoted <run_id> for the dashboard`

- [ ] **Step 6: Confirm the dashboard entrypoint returns linked records**

Run:
```bash
python -c "import sys; sys.path.insert(0,'src/extraction'); import store; rs = store.load_promoted_records(); print(len(rs), 'records', sum(1 for r in rs for p in r.products if p.crop_path), 'linked crops')"
```
Expected: `8 records N linked crops` with N > 0

- [ ] **Step 7: Confirm the run index reads as a table**

Run:
```bash
python -c "import sys; sys.path.insert(0,'src/extraction'); import pandas as pd, paths; print(pd.read_json(paths.index_path(), lines=True)[['run_id','prompt_version','n_images','n_products','n_crops','total_tokens']])"
```
Expected: a two-row DataFrame — this is the run-comparison view that replaces MLflow

- [ ] **Step 8: Confirm nothing under `runs/` is staged**

Run: `git status --short`
Expected: no `runs/` entries

---

## What the dashboard does with this

Streamlit reads one function:

```python
for record in store.load_promoted_records():
    for product in record.products:
        if not product.is_product_photo:
            continue
        if product.crop_path:
            st.image(paths.run_dir(record.run_id) / product.crop_path)
        st.write(product.product_name, product.price, product.unit_of_measurement)
```

No join, no filename convention to parse, no lookup table to keep in sync — the crop path is a field on the product it belongs to.

## Follow-on work (not in this plan)

- `src/eval/compare.py`: match `ExtractionRecord.products` to `data/ground_truth/<image_id>.json` by IoU over `pixel_bbox` with a name-similarity fallback; emit `eval/per_product.parquet` and `eval/metrics.json` into the run directory, then merge `metrics.json` into the run's `index.jsonl` line.
- Note the ground-truth schema differs from `FlyerExtraction` — it uses `name`/`valid_from`/`valid_until` and a float `price`, versus `product_name`/`deal_start_date`/`deal_end_date` and a string `price`. Reconciling those two schemas is the matcher's first job.
