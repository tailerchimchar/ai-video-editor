# Story polish (typed ops) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `scripts/polish_narrated_xky.py` with `story-polish`: a typed op list rendered onto a narrated export by the same code from the CLI, an API job and an MCP tool, and publish the result with `finished-publish --polished`.

**Architecture:** A `story/polish/` package: `ops.py` (pydantic op models + plan file), `overlays.py` (PIL images per op → timed `Item`s), `layer.py` (items → deduplicated full-frame RGBA states → ffconcat → qtrle layer, plus zoom clips overlaid onto it), `audio.py` (original audio + SFX cues + limiter, never loudnorm/afftdn), `render.py` (orchestration with an injectable ffmpeg runner), `cli.py`. The route and MCP tool wrap `render.polish`. Audio ops that need stems (`game_level`, `duck`) are reserved names, refused with a clear message until Phase 1 lands stems.

**Tech Stack:** Python 3.12, pydantic v2, Pillow 10 (already in the venv via fastembed; add it to `dependencies`), ffmpeg (concat demuxer, qtrle, overlay, adelay/amix/alimiter), FastAPI job pattern from `routers/story.py`, FastMCP tool pattern from `mcp/.../server.py`.

**Spec:** `docs/specs/spec-every-stage-travels.md`, section "The polish becomes a tool (D5)" and the vault rules in `knowledge/series/Narration.md` "After the narrated export".

## Global Constraints

- Code on a branch `feat/story-polish` off `master`; never merge without the owner's word.
- Vault values (owner 2026-12-02): captions white Impact, one word at a time, baseline `CAP_Y = 830`; labels gold `#FFD84A` at `y = 140`; zoom hold 5 s, crop `1370:771:215:215` then scale to 1920x1080; item pop = icon only, top centre `y = 110`, 150 px icon on a 166 px gold card, label under it, ka-ching at 0.7; side-eye emoji U+1F612 at 620 px, alpha ramp `[.10,.2,.3,.38]` in over 0.45 s, hold, `[.3,.2,.1]` out over 0.6 s; quote attribution revealed after the last word, `(probably)` 2 s later; LP thermometer right column (`TX=1450, TOP=360, BOT=930, TW=50`), 12 fill steps of 0.1 s.
- Audio: original track + cues + `alimiter=limit=0.95`. **No `loudnorm`, no `afftdn`, no EQ** (owner 2026-12-02: balance is fixed at the source).
- Video: `settings.ffmpeg_video_codec` + `ffmpeg_video_codec_opts`, `-fps_mode cfr -r 30 -pix_fmt yuv420p -movflags +faststart` (mixing video and audio filters in one graph froze the intro on the laptop; keep three passes).
- Fonts machine-local: Impact `C:/Windows/Fonts/impact.ttf`, emoji `settings.caption_emoji_font_path`.
- Transcript shape: `narration/transcript.json` = list of `{take, s, e, text, words:[{w, s, e}]}` in timeline seconds.
- Outputs land in `<work_dir>/narration/`: `polished.mp4`, `ops.json` (the plan as rendered). Work files in `<work_dir>/narration/polish_work/`.
- Tests: `cd api && .venv/Scripts/python.exe -m pytest -q --deselect tests/test_notify.py --deselect tests/test_caption_video.py`; lint `.venv/Scripts/python.exe -m ruff check . && ... format --check .`. MCP: `cd mcp && uv run pytest -q`.
- On this PC tonight the owner is done gaming (his word); still one ffmpeg at a time.

## Review Focus

1. A `caption_words` window that contains no transcript words (wrong seconds) must fail the plan load with the window named, not render nothing silently. → Task 2 test `test_caption_window_without_words_is_an_error`.
2. Two items visible at the same instant (label over caption) must both appear in one state, not the later one replacing the earlier. → Task 3 test `test_overlapping_items_share_a_state`.
3. An `item_pop` for an item name not in the Data Dragon cache must fail at plan load, not mid-render after 20 minutes. → Task 2 test `test_unknown_item_is_an_error`.
4. `sfx_at` for a sound whose file is missing (gong not pulled yet) must fail at plan load with the expected path. → Task 4 test `test_missing_sfx_file_is_an_error`.
5. A `zoom_hold` whose `until_s` runs past the video duration must be clamped, and the final overlay must keep the full duration (`eof_action=pass`). → Task 3 test `test_zoom_clamped_to_duration`.

---

### Task 1: Op models and the plan file

**Files:**
- Create: `api/src/ai_video_editor/story/polish/__init__.py` (empty)
- Create: `api/src/ai_video_editor/story/polish/ops.py`
- Test: `api/tests/test_story_polish_ops.py`
- Modify: `api/pyproject.toml` (add `"pillow>=10.4"` to `dependencies`)

**Interfaces:**
- Produces:
  ```python
  class CaptionWords(BaseModel): op: Literal["caption_words"]; from_s: float; until_s: float; fixes: dict[str, str] = {}
  class Label(BaseModel): op: Literal["label"]; text: str; at_s: float; until_s: float; color: Literal["gold", "white"] = "gold"
  class ZoomHold(BaseModel): op: Literal["zoom_hold"]; at_s: float; until_s: float; crop: tuple[int, int, int, int] = (1370, 771, 215, 215)
  class ItemPop(BaseModel): op: Literal["item_pop"]; item: str; at_s: float; until_s: float | None = None; kaching: bool = True
  class Sticker(BaseModel): op: Literal["sticker"]; emoji: str = "\U0001F612"; at_s: float; until_s: float; size_px: int = 620; alpha: float = 0.38
  class Attribution(BaseModel): op: Literal["attribution"]; text: str; at_s: float; until_s: float; second_text: str | None = None; second_at_s: float | None = None; gong: bool = False
  class SfxAt(BaseModel): op: Literal["sfx_at"]; name: str; at_s: float; volume: float = 0.7
  class EndCardLp(BaseModel): op: Literal["end_card_lp"]; start: int; now: int; gm: int; chall: int; at_s: float; until_s: float | None = None
  Op = Annotated[Union[...all eight...], Field(discriminator="op")]
  RESERVED_OPS = ("game_level", "duck")   # need stems (Phase 1); refused with a message
  class PolishPlan(BaseModel): version: Literal[1] = 1; stem: str; ops: list[Op]
  def load_plan(path: Path) -> PolishPlan      # raises PolishError(str) on a reserved op, until_s <= at_s, or invalid JSON
  def save_plan(plan: PolishPlan, path: Path) -> None
  class PolishError(ValueError)
  ```
- Validators: every op with both `at_s`/`from_s` and `until_s` requires `until_s > at_s`; `ItemPop.until_s` defaults to `at_s + 3.0`; `Attribution.second_at_s` defaults to `at_s + 2.0` when `second_text` is set.

- [ ] **Step 1: Write the failing tests**

```python
def test_plan_round_trips(tmp_path):
    plan = PolishPlan(stem="joined_x", ops=[Label(text="CHEATER RECALL", at_s=354.9, until_s=358.0)])
    save_plan(plan, tmp_path / "ops.json")
    assert load_plan(tmp_path / "ops.json") == plan

def test_reserved_op_is_refused_with_phase_note(tmp_path):
    (tmp_path / "ops.json").write_text(json.dumps({"stem": "s", "ops": [{"op": "duck", "at_s": 1, "until_s": 2}]}))
    with pytest.raises(PolishError, match="duck.*stems"):
        load_plan(tmp_path / "ops.json")

def test_until_must_follow_at():
    with pytest.raises(ValidationError):
        Label(text="x", at_s=5.0, until_s=5.0)

def test_item_pop_defaults_three_seconds():
    assert ItemPop(item="Cull", at_s=360.2).until_s == 363.2
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd api && .venv/Scripts/python.exe -m pytest tests/test_story_polish_ops.py -q`
Expected: FAIL, `ModuleNotFoundError: ai_video_editor.story.polish`

- [ ] **Step 3: Implement `ops.py` per the Interfaces block; `load_plan` catches `ValidationError` and `JSONDecodeError`, re-raising `PolishError` with the file name; a reserved op name produces `PolishError(f"{name}: needs the voice/game stems from Phase 1 (spec-every-stage-travels); not available yet")`.**

- [ ] **Step 4: Run tests; add pillow to pyproject and `uv sync` is NOT needed (already installed); run ruff**

Run: `.venv/Scripts/python.exe -m pytest tests/test_story_polish_ops.py -q && .venv/Scripts/python.exe -m ruff check src/ai_video_editor/story/polish tests/test_story_polish_ops.py`
Expected: 4 passed, ruff clean

- [ ] **Step 5: Commit**

```bash
git add api/src/ai_video_editor/story/polish api/tests/test_story_polish_ops.py api/pyproject.toml
git commit -m "feat(polish): typed op models and plan file"
```

### Task 2: Overlays: op → timed images

**Files:**
- Create: `api/src/ai_video_editor/story/polish/overlays.py`
- Modify: `api/src/ai_video_editor/config.py:41-47` (add `caption_impact_font_path: str = "C:/Windows/Fonts/impact.ttf"`)
- Modify: `api/src/ai_video_editor/league/items.py` (add `icon_path`)
- Test: `api/tests/test_story_polish_overlays.py`

**Interfaces:**
- Consumes: Task 1 models.
- Produces:
  ```python
  GOLD = "#FFD84A"; CAP_Y = 830; LABEL_Y = 140; ITEM_Y = 110
  @dataclass(frozen=True)
  class Item: image: PIL.Image.Image; x: int | None; y: int; start: float; end: float   # x None = centred
  @dataclass(frozen=True)
  class Fonts: impact: str; emoji: str
  def fonts_from_settings() -> Fonts
  def load_transcript(path: Path) -> list[dict]           # the records; PolishError if missing
  def words_in(records, from_s, until_s) -> list[dict]     # words with from_s-0.01 <= s <= until_s+0.01
  def text_img(text, size, *, font: str, fill="white", stroke=9) -> Image
  def emoji_img(ch, px, *, font: str) -> Image
  def with_alpha(im, a) -> Image
  def items_for(plan: PolishPlan, records: list[dict], *, fonts: Fonts, icon_for: Callable[[str], Path], duration_s: float) -> list[Item]
  # league/items.py
  def icon_path(name: str) -> Path | None    # newest cached ddragon version; case-insensitive name match; None when absent
  ```
- Rules inside `items_for` (from the one-off script, now the only place they live):
  - `caption_words`: for word k: `end = min(words[k+1].s, s + 1.0)`, last word `e + 0.7`; text upper-cased after `fixes.get(w, w)`; size 100 stroke 9 at `CAP_Y`. Zero words → `PolishError(f"caption_words {from_s}-{until_s}: no transcript words in that window")`.
  - `label`: size 70 stroke 7, fill gold or white, at `LABEL_Y`.
  - `item_pop`: `icon_for(item)` None → `PolishError(f"item_pop: no icon for {item!r} in the ddragon cache")`; card = 166 px gold square, icon resized 150, label `item.upper()` size 56 stroke 6 under it, placed at `ITEM_Y`.
  - `sticker`: fade schedule relative to `at_s`: `(0, .10), (.15, .2), (.30, .3), (.45, alpha)` then hold to `until_s - 0.6`, then `(.3), (.2), (.1)` each 0.2 s; one Item per step; y = `(1080 - h)//2 - 60`.
  - `attribution`: `text` size 86 stroke 8 at `CAP_Y - 115` from `at_s` to `until_s`; `second_text` size 80 at `CAP_Y` from `second_at_s` to `until_s`.
  - `end_card_lp`: 12 steps from `at_s`, 0.1 s each, fill `start + (now-start)*(i+1)/12`, the last step shows NOW and runs to `until_s or duration_s`; full-frame image, `x=0, y=0`. Drawing constants per Global Constraints; marks `CHALLENGER {chall}` / `{chall-now} LP to go`, `GRANDMASTER {gm}` / `{gm-now} LP to go` (last step only), `START {start}`, `NOW {now}` / `+{now-start} LP`.
  - `zoom_hold` and `sfx_at` produce no Item (Tasks 3 and 4).

- [ ] **Step 1: Write the failing tests** (fixture transcript with words at 10.0, 10.4, 11.9; fonts fixture pointing at `C:/Windows/Fonts/impact.ttf` / `seguiemj.ttf`, `pytest.skip` when either is absent)

```python
def test_caption_words_one_item_per_word_with_gap_rule(records, fonts):
    plan = PolishPlan(stem="s", ops=[CaptionWords(from_s=10.0, until_s=12.0, fixes={"coal": "Cull"})])
    items = items_for(plan, records, fonts=fonts, icon_for=lambda n: None, duration_s=100)
    assert [(i.start, round(i.end, 2)) for i in items] == [(10.0, 10.4), (10.4, 11.4), (11.9, 12.8)]
    assert all(i.y == CAP_Y and i.x is None for i in items)

def test_caption_window_without_words_is_an_error(records, fonts):
    with pytest.raises(PolishError, match="50.0-51.0: no transcript words"):
        items_for(PolishPlan(stem="s", ops=[CaptionWords(from_s=50.0, until_s=51.0)]), records, fonts=fonts, icon_for=lambda n: None, duration_s=100)

def test_unknown_item_is_an_error(records, fonts):
    with pytest.raises(PolishError, match="no icon for 'Culll'"):
        items_for(PolishPlan(stem="s", ops=[ItemPop(item="Culll", at_s=1.0)]), records, fonts=fonts, icon_for=lambda n: None, duration_s=100)

def test_sticker_fades_in_and_out(records, fonts):
    items = items_for(PolishPlan(stem="s", ops=[Sticker(at_s=20.0, until_s=23.0)]), records, fonts=fonts, icon_for=lambda n: None, duration_s=100)
    assert len(items) == 7 and items[0].start == 20.0 and items[-1].end == 23.0

def test_end_card_runs_to_duration(records, fonts):
    items = items_for(PolishPlan(stem="s", ops=[EndCardLp(start=1200, now=1250, gm=1400, chall=1950, at_s=90.0)]), records, fonts=fonts, icon_for=lambda n: None, duration_s=100.0)
    assert len(items) == 12 and items[-1].end == 100.0 and items[-1].image.size == (1920, 1080)
    assert items[-1].image.getpixel((1450 + 25, 929))[0] > 200   # red fill at the bulb

def test_icon_path_reads_newest_cached_version(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    (tmp_path / "ddragon" / "16.23.1" / "item").mkdir(parents=True)
    (tmp_path / "ddragon" / "16.23.1" / "item.json").write_text(json.dumps({"data": {"1083": {"name": "Cull", "gold": {"purchasable": True, "total": 450}}}}))
    (tmp_path / "ddragon" / "16.23.1" / "item" / "1083.png").write_bytes(b"png")
    assert icon_path("cull") == tmp_path / "ddragon" / "16.23.1" / "item" / "1083.png"
    assert icon_path("Nope") is None
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_story_polish_overlays.py -q`
Expected: FAIL, import errors

- [ ] **Step 3: Implement `overlays.py` and `items.icon_path` per the Interfaces block (icon_path uses `_cached_versions()[0]` and `_parse_catalogue` on the cached `item.json`; no network).**

- [ ] **Step 4: Run tests and ruff**

Expected: 6 passed

- [ ] **Step 5: Commit** `feat(polish): overlays from ops (captions, labels, item pop, sticker, attribution, LP card)`

### Task 3: Layer: states, ffconcat, zoom clips

**Files:**
- Create: `api/src/ai_video_editor/story/polish/layer.py`
- Test: `api/tests/test_story_polish_layer.py`

**Interfaces:**
- Consumes: `Item` from Task 2, `ZoomHold` from Task 1.
- Produces:
  ```python
  @dataclass(frozen=True)
  class State: path: Path; start: float; end: float
  def states_for(items: list[Item], duration_s: float, work: Path) -> list[State]
      # cut points = {0, duration} ∪ starts ∪ ends (rounded 3 dp); one PNG per distinct visible set, reused; segments < 1 ms skipped
  def write_ffconcat(states: list[State], path: Path) -> Path      # "ffconcat version 1.0", file/duration lines, last file repeated
  def layer_cmds(concat: Path, zooms: list[ZoomHold], src: Path, duration_s: float, work: Path) -> tuple[list[list[str]], Path]
      # cmd 1: concat → fps=30,format=argb → qtrle work/text.mov (-t duration)
      # per zoom i: -ss at -t (min(until, duration) - at) -an crop=w:h:x:y,scale=1920:1080 libx264 crf 16 → work/zoom{i}.mp4
      # cmd last: text.mov + each zoom with -itsoffset at_s → overlay chain eof_action=pass,format=argb → qtrle work/layer.mov
      # returns (cmds, work/layer.mov)
  ```

- [ ] **Step 1: Write the failing tests**

```python
def test_overlapping_items_share_a_state(tmp_path, red, blue):   # red/blue = 10x10 RGBA fixtures
    items = [Item(red, None, 0, 1.0, 3.0), Item(blue, 5, 0, 2.0, 4.0)]
    states = states_for(items, 5.0, tmp_path)
    assert [(s.start, s.end) for s in states] == [(0, 1.0), (1.0, 2.0), (2.0, 3.0), (3.0, 4.0), (4.0, 5.0)]
    both = Image.open(states[2].path)
    assert both.getpixel((960 - 5 + 1, 1))[0] > 200 and both.getpixel((6, 1))[2] > 200
    assert len({s.path for s in states}) == 4      # empty state reused at both ends

def test_ffconcat_repeats_last_file(tmp_path):
    ...assert text.splitlines()[0] == "ffconcat version 1.0" and text.splitlines()[-1].startswith("file ")

def test_zoom_clamped_to_duration(tmp_path):
    cmds, out = layer_cmds(tmp_path / "c.ffconcat", [ZoomHold(at_s=98.0, until_s=104.0)], Path("src.mp4"), 100.0, tmp_path)
    zoom = cmds[1]
    assert zoom[zoom.index("-t") + 1] == "2.0" and "crop=1370:771:215:215,scale=1920:1080" in zoom
    assert "eof_action=pass" in " ".join(cmds[-1]) and out.name == "layer.mov"
```

- [ ] **Step 2: Run to verify fail** · **Step 3: Implement** · **Step 4: Run, ruff** · **Step 5: Commit** `feat(polish): caption layer states, ffconcat and zoom clips`

### Task 4: Audio pass: cues on the original track

**Files:**
- Create: `api/src/ai_video_editor/story/polish/audio.py`
- Test: `api/tests/test_story_polish_audio.py`

**Interfaces:**
- Consumes: `SfxInput` from `narration/mix.py`; `ItemPop`, `Attribution`, `SfxAt` from Task 1; `sfx_library.sfx_hit_s`, `kaching_path`.
- Produces:
  ```python
  def sfx_dir() -> Path                       # settings.workspace_dir / "sfx"
  def resolve_sfx(name: str) -> tuple[Path, float]
      # kaching → kaching_path(); otherwise sfx_dir()/<name>.wav; hit_s from <name>.json["hit_s"] else sfx_hit_s(); missing file → PolishError(f"sfx_at {name!r}: {path} not found (pull it from the assets bucket)")
  def cues_for(plan: PolishPlan) -> list[SfxInput]
      # item_pop with kaching → kaching at at_s vol 0.7; attribution.gong → gong at at_s vol 1.0; sfx_at → as given
  def audio_cmd(src: Path, cues: list[SfxInput], out: Path) -> list[str]
      # [0:a] + per cue: volume=v, adelay=ms|ms (ms = max(0, round((at_s - hit_s)*1000))) → amix inputs=N+1 duration=first normalize=0, alimiter=limit=0.95 → aac 192k → out (.m4a)
  ```

- [ ] **Step 1: Write the failing tests**

```python
def test_missing_sfx_file_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    with pytest.raises(PolishError, match=r"gong.*gong\.wav not found"):
        resolve_sfx("gong")

def test_cues_from_item_pop_and_gong(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "workspace_dir", tmp_path)
    (tmp_path / "sfx").mkdir(); (tmp_path / "sfx" / "gong.wav").write_bytes(b"x"); (tmp_path / "sfx" / "gong.json").write_text('{"hit_s": 0.12}')
    monkeypatch.setattr(audio, "kaching_path", lambda: tmp_path / "k.wav")
    monkeypatch.setattr(audio, "sfx_hit_s", lambda p: 0.43)
    cues = cues_for(PolishPlan(stem="s", ops=[ItemPop(item="Cull", at_s=360.2), Attribution(text="— SUN TZU", at_s=709.4, until_s=714.0, gong=True)]))
    assert [(c.at_s, c.hit_s, c.volume) for c in cues] == [(360.2, 0.43, 0.7), (709.4, 0.12, 1.0)]

def test_audio_cmd_has_limiter_and_no_loudnorm(tmp_path):
    cmd = audio_cmd(Path("n.mp4"), [SfxInput(Path("k.wav"), 10.43, 0.43, 0.7)], tmp_path / "a.m4a")
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "adelay=10000|10000" in graph and "alimiter=limit=0.95" in graph and "normalize=0" in graph
    assert "loudnorm" not in graph and "afftdn" not in graph and "equalizer" not in graph
```

- [ ] **Step 2–5:** fail → implement → pass + ruff → commit `feat(polish): sfx cues over the original track, limiter only`

### Task 5: Render orchestration and CLI

**Files:**
- Create: `api/src/ai_video_editor/story/polish/render.py`
- Create: `api/src/ai_video_editor/story/polish/cli.py`
- Modify: `api/src/ai_video_editor/story/finished.py:60` (rename `_work_dir` → public `work_dir`, keep `_work_dir = work_dir`)
- Modify: `api/pyproject.toml` `[project.scripts]` (add `story-polish = "ai_video_editor.story.polish.cli:main"`)
- Test: `api/tests/test_story_polish_render.py`, `api/tests/test_story_polish_cli.py`

**Interfaces:**
- Consumes: Tasks 1–4; `edits._run_ffmpeg` (Runner type `Callable[[list[str]], tuple[bool, str | None]]`); `narration.export.probe_frame_size`.
- Produces:
  ```python
  def probe_duration(video: Path) -> float          # ffprobe format=duration
  def polish(stem: str, plan: PolishPlan, *, ws: Path, run: Runner = _run_ffmpeg, probe: Callable[[Path], float] = probe_duration, out: Path | None = None) -> Path
      # src = work_dir(ws, stem)/narration/narrated.mp4 (PolishError if missing); transcript from .../transcript.json (only loaded when a caption op exists)
      # items → states → layer cmds → audio cmd → final: [0:v][1:v]overlay=0:0:eof_action=pass:format=auto, -map 2:a -c:a copy, codec from settings, cfr 30, yuv420p, faststart → out or .../narration/polished.mp4
      # every cmd through `run`; a (False, err) → PolishError(err); writes .../narration/ops.json via save_plan; returns out
  def main(argv: list[str] | None = None, *, out=print) -> int
      # story-polish <stem> --ops PATH [--out PATH] [--dry-run]; dry-run prints "N items, M states, K cues, zooms: ..." and renders nothing; exit 1 with the PolishError text on failure
  ```

- [ ] **Step 1: Write the failing tests** (fake runner records argv and writes empty output files; probe returns 100.0; fixture workspace with `narration/narrated.mp4` bytes and a transcript)

```python
def test_polish_runs_layer_audio_final_in_order_and_writes_ops(ws):
    calls = []
    def run(cmd): calls.append(cmd); Path(cmd[-1]).write_bytes(b"x"); return True, None
    out = polish(STEM, PLAN, ws=ws, run=run, probe=lambda p: 100.0)
    assert out == ws / "story" / "_joined" / STEM / "narration" / "polished.mp4" and out.read_bytes() == b"x"
    assert calls[0][-1].name == "text.mov" and calls[-2][-1].suffix == ".m4a" and calls[-1][-1] == out
    assert "-fps_mode" in calls[-1] and json.loads((out.parent / "ops.json").read_text())["ops"]

def test_ffmpeg_failure_is_a_polish_error(ws):
    with pytest.raises(PolishError, match="boom"):
        polish(STEM, PLAN, ws=ws, run=lambda c: (False, "boom"), probe=lambda p: 100.0)

def test_missing_export_is_an_error(ws): ...match="narrated.mp4"

def test_cli_dry_run_prints_counts(ws, capsys):
    assert main([STEM, "--ops", str(ops_path), "--dry-run"], out=lines.append) == 0
    assert lines[-1].startswith("3 items") and not (ws / ... / "polished.mp4").exists()
```

- [ ] **Step 2–5:** fail → implement → pass + ruff → commit `feat(polish): story-polish render + CLI`

### Task 6: Real ffmpeg end-to-end (3 s fixture)

**Files:**
- Test: `api/tests/test_story_polish_render.py` (add one `@pytest.mark.real_ffmpeg` test)

- [ ] **Step 1: Write the test:** generate a 3 s 1920x1080 colour-bars mp4 with a sine track via ffmpeg (skip when ffmpeg missing), a transcript with words at 0.5/1.0/1.5, plan = one `caption_words` + one `label` + one `zoom_hold(1.0, 2.0)`; run `polish` with the real runner; assert the output exists, `probe_duration` within 0.1 s of 3.0, frame at 1.2 s has non-grey pixels at the caption y (PIL on a `-ss 1.2 -frames:v 1` extraction).
- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_story_polish_render.py -q -m real_ffmpeg` Expected: 1 passed (about 20 s)
- [ ] **Step 3: Commit** `test(polish): real ffmpeg end to end`

### Task 7: API route and MCP tool

**Files:**
- Modify: `api/src/ai_video_editor/routers/story.py` (after `join`: `POST /story/{stem}/polish`)
- Modify: `mcp/src/ai_video_editor_mcp/server.py` (after `story_join`: `story_polish`)
- Test: `api/tests/test_story_router.py` (one test), `mcp/tests/test_server.py` (one test)

**Interfaces:**
- Route body `PolishBody(BaseModel): ops: list[dict]`; builds `PolishPlan(stem=stem, ops=ops)` (422 on `ValidationError`/`PolishError` with the message), `_insert_job("story_polish")`, runs `polish` via `asyncio.to_thread`, `finish_job(output_path=...)`; returns `RankResponse`.
- MCP: `story_polish(stem: str, ops: list[dict]) -> dict`: POST, non-200 → `{"status": "failed", "error": r.text}`, else `_wait_for_job(c, job_id, timeout_s=3600)`. Docstring lists the eight ops and their fields in one line each, and says `game_level`/`duck` wait for the stems.

- [ ] **Step 1: Tests:** router test posts a plan with a reserved op and asserts 422 with "stems" in detail; posts a valid plan with `polish` monkeypatched to a fake returning a path and asserts a `job_id` and the job's `output_path` after awaiting the tracked task. MCP test: `_patch_client` handler records the POST body and returns job then completed; assert the path `/api/v1/story/joined_x/polish` and `bodies[0]["ops"][0]["op"] == "label"`.
- [ ] **Step 2–5:** fail → implement → pass (`api` tests + `cd mcp && uv run pytest -q`) → commit `feat(polish): POST /story/{stem}/polish + story_polish MCP tool`

### Task 8: `finished-publish --polished` and docs

**Files:**
- Modify: `api/src/ai_video_editor/story/finished.py` (`publish(..., polished: bool = False)`: source = `narration/polished.mp4` when set, manifest gets `"source": "polished"|"narrated"`; `main_publish` flag `--polished`)
- Modify: `api/docs/narration.md` (new section "Polish (`story-polish`)": ops table, files, route, MCP, no loudnorm), `knowledge/series/Narration.md` ("Open gap" bullet → built, with the command), `docs/specs/spec-every-stage-travels.md` (Status line: Phase 2 built, ops `game_level`/`duck` pending stems), `api/CLAUDE.md` New game flow (polish step), `scripts/polish_narrated_xky.py` (delete; the plan and vault keep the record)
- Test: `api/tests/test_story_finished.py` (one test)

- [ ] **Step 1: Test** `test_publish_polished_uploads_polished_file_and_marks_source`: workspace with both files, `publish(..., polished=True)` → FakeS3 key holds the polished bytes, manifest `source == "polished"`; without the flag `source == "narrated"`.
- [ ] **Step 2–4:** fail → implement → pass; full suite + ruff + `cd mcp && uv run pytest -q`.
- [ ] **Step 5: Commit** `feat(finished): --polished publishes the polished export; docs for story-polish`

### Task 9: First use on this PC (not a code task; records the ruling)

- [ ] Pull the gong: `storage.download_file(client(), "workspace", "sfx/gong.wav", WORKSPACE/sfx/gong.wav)` and the json once the laptop has uploaded them (poll `storage.list_objects(..., "sfx/gong")` every 10 min; if absent by 05:00 local, render with `gong=False` and say so in the morning report).
- [ ] Write `WORKSPACE/story/_joined/joined_2026-11-26_xayah-kaisa-yunara/narration/ops.json` with the owner's approved list (2026-12-03):

```json
{"version": 1, "stem": "joined_2026-11-26_xayah-kaisa-yunara", "ops": [
 {"op": "caption_words", "from_s": 212.5, "until_s": 216.0},
 {"op": "caption_words", "from_s": 218.17, "until_s": 219.6},
 {"op": "label", "text": "MENTAL GAME #1", "at_s": 218.17, "until_s": 221.1},
 {"op": "caption_words", "from_s": 468.24, "until_s": 470.9},
 {"op": "label", "text": "MENTAL GAME #2", "at_s": 468.24, "until_s": 471.5},
 {"op": "caption_words", "from_s": 644.39, "until_s": 649.79, "fixes": {"coal": "Cull", "coal.": "Cull.", "coal,": "Cull,", "greeting": "greeding", "me": "Nami", "cord.": "ward."}},
 {"op": "caption_words", "from_s": 651.43, "until_s": 656.99, "fixes": {"coal": "Cull", "greeting": "greeding", "me": "Nami", "cord.": "ward."}},
 {"op": "caption_words", "from_s": 704.95, "until_s": 709.37, "fixes": {"Sunzu": "Sun Tzu", "he": "you", "has": "have"}},
 {"op": "attribution", "text": "— SUN TZU", "at_s": 709.4, "until_s": 714.0, "second_text": "(probably)", "second_at_s": 711.4, "gong": true},
 {"op": "label", "text": "CHEATER RECALL", "at_s": 354.85, "until_s": 358.5},
 {"op": "sticker", "at_s": 221.15, "until_s": 224.0},
 {"op": "sticker", "at_s": 323.89, "until_s": 326.9},
 {"op": "sticker", "at_s": 429.35, "until_s": 432.4},
 {"op": "item_pop", "item": "Cull", "at_s": 360.2},
 {"op": "zoom_hold", "at_s": 395.5, "until_s": 400.5},
 {"op": "end_card_lp", "start": 1200, "now": 1250, "gm": 1400, "chall": 1950, "at_s": 736.4}
]}
```
  Check the exact word windows against `transcript.json` before rendering (`--dry-run` lists counts; a window with no words fails loudly).
- [ ] `story-polish joined_2026-11-26_xayah-kaisa-yunara --ops <that file>` from the code checkout `api/` (`.venv/Scripts/python.exe -m ai_video_editor.story.polish.cli ...` until the entry point is installed), one ffmpeg at a time.
- [ ] Verify: `ebur128` on the output (whole ≈ −21 LUFS, peak ≤ −0.5 dBFS), frame grabs at 218.5 (caption + label), 360.5 (Cull card), 398 (zoom), 710 (Sun Tzu), 740 (thermometer). Save the grabs under `narration/polish_work/checks/`.
- [ ] `finished-publish joined_2026-11-26_xayah-kaisa-yunara --polished --replace --drive` is the owner's (`--replace` is blocked for the session); leave the exact command in the morning report.

## Rulings expected during execution

- `game_level` / `duck` are reserved, not built: stems come from Phase 1 on the laptop. Cost if wrong: the Editor bot's first story plan cannot change the mix until Phase 1 merges.
- Fonts stay machine-local via settings; a missing Impact raises `PolishError` naming the path.
