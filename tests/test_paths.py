import re

import paths


def test_runs_dir_honours_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("GROCERY_RUNS_DIR", str(tmp_path))
    assert paths.runs_dir() == tmp_path


def test_new_run_id_format():
    run_id = paths.new_run_id(prompt_version="v2", model="gemini-3.6-flash")
    assert re.fullmatch(r"\d{8}T\d{6}Z_v2_gemini-3\.6-flash", run_id)


def test_new_run_id_clean_slashes_in_model_name():
    run_id = paths.new_run_id(prompt_version="v2", model="models/gemini-3.6-flash")
    assert "/" not in run_id
    assert run_id.endswith("_models-gemini-3.6-flash")

# Could still chamghe depending on the data enginerring 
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


def test_relative_to_run_uses_posix_separators(tmp_path, monkeypatch):
    monkeypatch.setenv("GROCERY_RUNS_DIR", str(tmp_path))
    run_id = "20260905T120000Z_v2_flash"

    relative = paths.relative_to_run(paths.crop_path(run_id, "a1", "a1_p00"), run_id)

    assert relative == "crops/a1/a1_p00.jpg"