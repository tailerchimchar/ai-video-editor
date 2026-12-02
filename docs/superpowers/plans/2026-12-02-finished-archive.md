# Finished-video archive and per-game catalog — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `finished-publish <stem>` archives a narrated export to the Supabase `finished` bucket and writes a manifest to the data repo; `story-push` also carries the per-game catalog (digest, Riot summary, highlight list, month pool index, narration session) so a future montage can find every game and moment without the laptop; `finished-list` proves it.

**Architecture:** Pure planning + thin I/O shells, as in `story/data_sync.py`: `push_plan` grows new `Copy` entries built by small pure builders (`catalog.py`); `storage.py` gains the `finished` bucket next to `outplayed`; a new `story/finished.py` holds the manifest builder and the two CLIs, reusing `DataRepo` for git and `storage` for S3. No route, no MCP tool.

**Tech Stack:** FastAPI project (`api/`, pydantic v2, boto3, `uv run pytest`), git via argv lists.

**Spec:** `docs/specs/spec-finished-archive.md` (decisions F1–F10)

## Global Constraints

- Branch `feat/finished-archive` off `master`, built on the laptop (code work and tests do not run on the PC while the owner may be gaming). Never commit to master; docs in the same commit as the code they describe.
- Never read `api/.env`. Tests never touch the network: fake the S3 client and the `DataRepo` (`FakeRepo` in `tests/test_story_data_sync.py`).
- Asset ids never enter the data repo (D3); puuid, Riot ID and other players never leave `riot/` (D8, F6); no file with speech travels (transcripts, panel expert JSON, `plays/*.prose.json`, take media).
- Nothing deletes anything on Drive or in Supabase except the explicit replace of the same stem after confirmation (F1, F7).
- Lint/tests: `cd api && uv run ruff check . && uv run ruff format --check . && uv run pytest -q`.

## Review Focus

1. The allowlist test must still assert "only these paths": add every new excluded neighbour to the fixture (Task 2 `test_push_plan_round_is_exactly_the_allowlist`).
2. `match.json` in the repo must never contain `puuid`, `riotId`, `summonerName` or a second participant (Task 2 `test_match_summary_has_no_identity_fields`).
3. `finished-publish` must refuse an export older than the session save (Task 3 `test_publish_refuses_stale_export`).
4. Replacing an existing `finished/<stem>` must subtract the replaced bytes from the budget projection (Task 1 `test_finished_budget_subtracts_replaced`).
5. `--drive` lists older copies and never calls delete (Task 3 `test_drive_lists_older_copies_without_deleting`).

---

### Task 1: `finished` bucket in `storage.py`

**Files:**
- Modify: `api/src/ai_video_editor/config.py` (add `storage_finished_bucket: str = "finished"` next to line 518)
- Modify: `api/src/ai_video_editor/storage.py` (`managed_buckets()` gains it; add `finished_key(stem, name) -> str`, `finished_meta_key(stem)`; add `ensure_bucket(s3, bucket)` that creates a private bucket when `head_bucket` 404s)
- Test: `api/tests/test_storage.py`

- [ ] **Step 1: Failing tests**

```python
def test_finished_keys():
    assert storage.finished_key("joined_x", "joined_x.mp4") == "joined_x/joined_x.mp4"
    assert storage.finished_meta_key("joined_x") == "joined_x/joined_x.meta.json"

def test_managed_buckets_include_finished():
    assert "finished" in storage.managed_buckets()

def test_finished_budget_subtracts_replaced():
    assert storage.projected_total(stored_bytes=10, replaced_bytes=4, upload_bytes=5) == 11

def test_ensure_bucket_creates_private_bucket_once(fake_s3):  # fake with head_bucket raising 404 once
    storage.ensure_bucket(fake_s3, "finished")
    assert fake_s3.created == [("finished", False)]
```

- [ ] **Step 2: Run** `uv run pytest tests/test_storage.py -q` → fails on the missing names.
- [ ] **Step 3: Implement** the three helpers and the setting; keep the pure/IO split (keys pure, `ensure_bucket` IO).
- [ ] **Step 4: Run** the file green; `ruff check`.
- [ ] **Step 5: Commit** `feat(storage): finished bucket keys, budget and ensure_bucket`.

### Task 2: catalog builders and the allowlist

**Files:**
- Create: `api/src/ai_video_editor/story/catalog.py` (pure builders)
- Modify: `api/src/ai_video_editor/story/data_sync.py` (`ALLOWLIST` + 6 patterns; `push_plan` adds the catalog copies; `pull_plan` writes `joined/<stem>.session.json` only when no local session exists or `--session`)
- Test: `api/tests/test_story_catalog.py` (new), `api/tests/test_story_data_sync.py`

**Interfaces (all pure, inputs are dicts/paths, outputs JSON text):**
- `match_summary(riot_dir: Path, asset: dict) -> dict | None` — reuses `storage.vod_label(asset, riot_dir=…)["game"]` + `recorded_at`, `duration_s`; None without a cache.
- `digest_ok(data: dict) -> list[str]` — keys found at any depth from `{"transcript","text","words","paraphrase","quote"}`; push refuses the digest when non-empty.
- `highlights_index(rows: list[dict], clips_dir: Path) -> list[dict]` — from `clips` rows (`start_seconds`, `end_seconds`, `output_path`) → `{file, start_s, end_s, event, source}` (event and source parsed from the file name `NN_<event>_<m>m<s>s.mp4`, source from the sidecar `highlights.json` of the session when present).
- `pool_index_with_stems(index: list[dict], stem_of: Callable[[str], str]) -> list[dict]` — `asset_id` → `recording` stem.

- [ ] **Step 1: Failing tests** in `test_story_catalog.py`

```python
def test_match_summary_has_no_identity_fields(tmp_path):
    # riot_dir with match.json (two participants, puuids, riotIdGameName) + meta.json (owner_puuid)
    out = match_summary(riot_dir, {"id": "a1", "filename": "League of Legends_11-28-2026_18-17-9-133.mp4", "duration_seconds": 1961.1})
    assert out["champion"] == "Kalista" and out["kills"] == 19
    assert not {"puuid", "owner_puuid", "riot_id", "riotIdGameName", "summonerName", "participants"} & set(json.dumps(out))  # no identity anywhere
    assert out["recorded_at"] == "2026-11-28T18:17:09"

def test_digest_ok_finds_speech_keys_at_depth():
    assert digest_ok({"clips": [{"panel": {"transcript": "hi"}}]}) == ["clips[0].panel.transcript"]
    assert digest_ok({"clips": [{"voice": "calm", "commentary": []}]}) == []

def test_highlights_index_from_rows_and_names(tmp_path): ...
def test_pool_index_rewrites_asset_ids(): ...
```

And in `test_story_data_sync.py`: extend the `ws` fixture with `panel/<round>/digest.json`, `panel/<round>/transcript.json`, `panel/<round>/gaming-expert.json`, `riot/<asset>/match.json`, `plays/<asset>.prose.json`, `highlights/League of Legends/<session>/01_kill_1m05s.mp4`, `month_pool/2026-11/index.json`, `story/_joined/<stem>/narration/{session.json, d579.webm}`; then:

```python
def test_push_plan_round_is_exactly_the_allowlist(ws):  # existing test, extended
    dsts = {rel(c.dst) for c in push_plan("r1")}
    assert dsts == {"rounds/r1/story.json", ..., "rounds/r1/digest.json", "assets/<stem>/match.json", "assets/<stem>/highlights.json", "pool/2026-11.json"}

def test_push_plan_joined_adds_session(ws): ...  # joined/<stem>.session.json present, .webm absent
def test_push_refuses_digest_with_speech(ws): ...  # SyncError names the key path
def test_pull_session_only_when_absent_or_flag(ws): ...
```

- [ ] **Step 2: Run** → fails.
- [ ] **Step 3: Implement** `catalog.py`, grow `ALLOWLIST`, wire into `push_plan` / `pull_plan` (`pull_plan(target, *, repo=None, session=False)`), add `--session` to `story-pull`.
- [ ] **Step 4: Run** both test files green; `ruff`.
- [ ] **Step 5: Commit** `feat(data-sync): per-game catalog and narration session travel with story-push`.

### Task 3: `finished-publish` and `finished-list`

**Files:**
- Create: `api/src/ai_video_editor/story/finished.py`
- Modify: `api/pyproject.toml` (`finished-publish = "ai_video_editor.story.finished:main_publish"`, `finished-list = "ai_video_editor.story.finished:main_list"`)
- Test: `api/tests/test_story_finished.py`

**Interfaces:**
- `export_path(stem) -> Path` — `story/_joined/<stem>/narration/narrated.mp4` or `story/<round>/narration/narrated.mp4`.
- `manifest(stem, *, export: Path, join_map: JoinMap | None, recordings: list[str], sha256: str, supabase_key: str, drive: dict | None, sfx: str) -> dict` — the JSON in the spec.
- `check_fresh(export: Path, session: Path) -> None` — raises `SyncError("narrated.mp4 is older than the session: export first")` when `export.stat().st_mtime < session.stat().st_mtime`.
- `publish(stem, *, s3, repo: DataRepo, uploader=None, dry_run, replace, drive, drive_id, title, youtube, confirm: Callable[[str], bool], out)`.
- `list_finished(repo_dir) -> list[str]` — one line per manifest.

- [ ] **Step 1: Failing tests** (fake S3 with `head_object`/`upload_file`/`put_object` recorders; `FakeRepo`; fake uploader recording uploads and listing names)

```python
def test_publish_refuses_stale_export(ws): ...
def test_publish_dry_run_touches_nothing(ws): ...
def test_publish_uploads_mp4_and_meta_then_commits_manifest(ws): ...   # commit message "publish <stem> from <host>"
def test_publish_existing_stem_asks_before_replace(ws): ...            # confirm False -> nothing uploaded
def test_drive_lists_older_copies_without_deleting(ws): ...
def test_manifest_rounds_and_recordings_in_map_order(ws): ...
def test_list_prints_champions_from_match_json(ws): ...
def test_scripts_registered(): ...
```

- [ ] **Step 2: Run** → fails.
- [ ] **Step 3: Implement** `finished.py`; budget check through `storage.projected_total` with the replaced size; S3 writes only after the repo is clean and pulled; `--title/--youtube` with no upload edits the manifest only.
- [ ] **Step 4: Run** green; `ruff`.
- [ ] **Step 5: Commit** `feat(story): finished-publish archives an export to Supabase and the data repo; finished-list reads the catalog`.

### Task 4: docs

**Files:**
- Modify: `api/CLAUDE.md` (storage table row for `finished`; the catalog in the three-repos section; step 8 of the new-game flow gains `finished-publish` after the Drive step)
- Modify: `docs/specs/spec-data-sync.md` (layout block: the 6 new paths with "see spec-finished-archive.md")
- Modify: `CLAUDE.md` root Systems table (Supabase: raw VODs and finished cuts)
- Modify: `knowledge/series/Story-join.md` ("after the export: `finished-publish <stem>` on the PC")
- Modify: `../ai-video-editor-data/README.md` (folder list) — separate commit in the data repo
- Modify: `docs/specs/spec-finished-archive.md` status line → Built

- [ ] **Step 1:** write the docs; `uv run pytest -q` across `api/` once more.
- [ ] **Step 2: Commit** `docs: finished archive and catalog`.
- [ ] **Step 3:** push `feat/finished-archive`; merge only on the owner's word; then `pc-deploy` and the smoke in the spec's "First use".
