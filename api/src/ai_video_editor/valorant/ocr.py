"""Round score and the owner's K/D/A, read off the source frames with tesseract.

Same approach as `league/ocr.py` and `candidates/cv_kda.py`: the tesseract binary
through subprocess, best effort, and nothing is returned when it is missing.
Frames are decoded straight from the recording, before any crop or mask.

Tesseract reads lone digits badly, so many samples go on one grid sheet and each
word is mapped back to its cell. A value is kept only when tesseract is
confident, it is seen more than once (over time, or in a second rendering), and
it fits the match so far (scores and K/D/A never go down). Anything else is left
out, never filled in. Only the digit boxes reach tesseract and no frame is kept.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from PIL import Image

from ..candidates.cv_kda import _ffmpeg_available, _tesseract_available
from ..config import settings
from .models import Kda, KdaRead, Score, ScoreRead

_log = logging.getLogger(__name__)

OCR_VERSION = 1  # bump when a change here alters what is read
REF_W, REF_H = 1280, 720  # the calibration frame; every source is scaled to it
MIN_CONF = 60.0
WINDOW_S = 4  # score samples are medians over this many one-second frames
MIN_SIGHTINGS = 3  # windows that must agree on a score
MIN_ROUND_S = 20  # a score shown for less than this is a misread
MAX_SCORE = 40
MAX_STEP = 3  # most rounds that may be skipped between two accepted scores
FINAL_SEARCH_S = 25
ROW_H = 22  # height of the outlined Tab row
TAB_ROW_INSET = 4  # from the row's top line to the digit boxes

Pair = tuple[int, int]
Triple = tuple[int, int, int]
Box = tuple[int, int, int, int]
# (cells, style) -> one (value, confidence) or None per cell
Reader = Callable[[list[np.ndarray], str], list[tuple[int, float] | None]]

REGIONS = (
    "ocr_score_ally",
    "ocr_score_enemy",
    "ocr_final_ally",
    "ocr_final_enemy",
    "ocr_tab_rows",
    "ocr_tab_kills",
    "ocr_tab_deaths",
    "ocr_tab_assists",
)


@dataclass
class HudRead:
    """What the HUD showed. `scores` holds each accepted score once, at the
    second it first appeared; `final` is the score that ended the match."""

    scores: list[ScoreRead] = field(default_factory=list)
    final: ScoreRead | None = None
    end_s: float | None = None  # last second the HUD score was seen
    kda: list[KdaRead] = field(default_factory=list)


def boxes() -> dict[str, Box]:
    from ..profiles import load_profile

    # Only filled with the measured boxes when VALORANT_CALIBRATED_PROFILE_ENABLED.
    regions = load_profile("valorant").regions
    if not all(name in regions for name in REGIONS):
        return {}
    out = {}
    for name in REGIONS:
        r = regions[name]
        out[name] = (round(r.x * REF_W), round(r.y * REF_H), round(r.w * REF_W), round(r.h * REF_H))
    return out


def _union(bx: dict[str, Box]) -> Box:
    x0 = min(b[0] for b in bx.values()) // 2 * 2
    y0 = min(b[1] for b in bx.values()) // 2 * 2
    x1 = max(b[0] + b[2] for b in bx.values())
    y1 = max(b[1] + b[3] for b in bx.values())
    return x0, y0, (x1 - x0 + 1) // 2 * 2, (y1 - y0 + 1) // 2 * 2


def _frames(video_path: str, area: Box) -> Iterator[np.ndarray]:
    """One RGB frame per second of `area`, in 1280x720 coordinates."""
    x, y, w, h = area
    vf = f"fps=1,scale={REF_W}:{REF_H},format=rgb24,crop={w}:{h}:{x}:{y}"
    cmd = [settings.ffmpeg_path, "-v", "error", "-i", str(video_path), "-an", "-vf", vf]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    size = w * h * 3
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while len(buf := proc.stdout.read(size)) == size:
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


# ---------- image preparation ----------


def _slide(a: np.ndarray, k: int, axis: int, fn) -> np.ndarray:
    pad = [(0, 0), (0, 0)]
    pad[axis] = (k // 2, k // 2)
    return fn(sliding_window_view(np.pad(a, pad, mode="edge"), k, axis=axis), axis=-1)


def strokes(crop: np.ndarray, k: int = 9, *, square: bool = False) -> np.ndarray:
    """Bright thin strokes over any background (a white top-hat)."""
    m = crop.min(axis=2).astype(np.float32)
    axes = (0, 1) if square else (1,)
    bg = m
    for ax in axes:
        bg = _slide(bg, k, ax, np.min)
    for ax in axes:
        bg = _slide(bg, k, ax, np.max)
    return np.clip(m - bg, 0, None)


def find_own_row(area: np.ndarray) -> int | None:
    """Top line of the owner's outlined Tab row inside `area`, or None."""
    s = area.astype(np.int16)
    g = s[..., 1]
    frac = ((g[3:-3] - np.maximum(g[:-6], g[6:])) > 20).mean(axis=1)
    best, top = 0.0, None
    cols = np.arange(s.shape[1])

    def pale(y: int) -> bool:
        line = s[y - 1 : y + 2]
        r, gr, b = np.median(line[line[..., 1].argmax(axis=0), cols], axis=0)
        return gr > 140 and r > 110 and r > b - 10

    for y in np.where(frac > 0.5)[0]:
        for dy in (ROW_H - 1, ROW_H, ROW_H + 1):
            if (
                y + dy < len(frac)
                and frac[y + dy] > 0.5
                and frac[y] + frac[y + dy] > best
                and pale(y + 3)
                and pale(y + dy + 3)
            ):
                best, top = frac[y] + frac[y + dy], int(y) + 3
    return top


def _final_mask(crop: np.ndarray, ally: bool) -> np.ndarray | None:
    """The coloured digits beside VICTORY / DEFEAT, or None when absent."""
    r, g, b = (crop[..., i].astype(np.int16) for i in range(3))
    m = (g > 180) & (r < 130) & (b > 130) if ally else (r > 190) & (g < 120) & (b < 140)
    share = m.mean()
    if not 0.08 < share < 0.5 or m[:2].any() or m[-2:].any() or m[:, :2].any() or m[:, -2:].any():
        return None
    return m.astype(np.float32) * 255


# ---------- tesseract ----------

# style -> (gap between cells, upscale, threshold on 0-255, columns)
STYLES = {
    "score": ((80, 12), 2, 75, 8),
    "kda": ((22, 11), 4, 128, 9),
    "kda2": ((30, 13), 4, 124, 7),
    "final": ((120, 20), 1, 128, 6),
    "final2": ((140, 24), 2, 100, 5),
}


def _norm(cell: np.ndarray, style: str) -> np.ndarray:
    if style.startswith("score"):
        return np.clip(cell * 3, 0, 255)
    return np.clip(cell / max(float(cell.max()), 60.0) * 255, 0, 255)


def sheet(cells: list[np.ndarray], style: str) -> tuple[Image.Image, Callable]:
    """Black digits on white, one cell per sample, and a point -> cell lookup."""
    (gx, gy), scale, thr, cols = STYLES[style]
    h, w = cells[0].shape
    cw, ch, m = w + gx, h + gy, 10
    rows = -(-len(cells) // cols)
    a = np.zeros((rows * ch + 2 * m, cols * cw + 2 * m), np.float32)
    for i, c in enumerate(cells):
        y, x = m + (i // cols) * ch, m + (i % cols) * cw
        a[y : y + h, x : x + w] = _norm(c, style)
    img = Image.fromarray(a.astype(np.uint8))
    img = img.resize((a.shape[1] * scale, a.shape[0] * scale), Image.LANCZOS)
    img = Image.fromarray(np.where(np.asarray(img) > thr, 0, 255).astype(np.uint8))

    def at(px: float, py: float) -> int | None:
        cx, cy = px / scale - m, py / scale - m
        col, row = int(cx // cw), int(cy // ch)
        i = row * cols + col
        ok = 0 <= col < cols and 0 <= cx - col * cw <= w and 0 <= cy - row * ch <= h
        return i if ok and i < len(cells) else None

    return img, at


def parse_tsv(tsv: str, at: Callable, n: int) -> list[tuple[int, float] | None]:
    out: list[tuple[int, float] | None] = [None] * n
    seen: set[int] = set()
    for line in tsv.splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        try:
            x, y, w, h = (int(v) for v in f[6:10])
            conf = float(f[10])
        except ValueError:
            continue
        i = at(x + w / 2, y + h / 2)
        if i is None:
            continue
        word = f[11].strip()
        good = word.isascii() and word.isdigit() and len(word) <= 2
        good = good and (len(word) == 1 or word[0] != "0") and at(x, y + h / 2) == i
        out[i] = (int(word), conf) if good and i not in seen else None
        seen.add(i)
    return out


def tesseract_reader(cells: list[np.ndarray], style: str) -> list[tuple[int, float] | None]:
    out: list[tuple[int, float] | None] = []
    with tempfile.TemporaryDirectory() as tmp:
        png = str(Path(tmp) / "sheet.png")
        for i in range(0, len(cells), 120):
            part = cells[i : i + 120]
            img, at = sheet(part, style)
            img.save(png)
            cmd = [settings.tesseract_path, png, "stdout", "--psm", "6"]
            cmd += ["-c", "tessedit_char_whitelist=0123456789", "tsv"]
            try:
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=120,
                    env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                )
                out += parse_tsv(res.stdout, at, len(part))
            except (OSError, subprocess.TimeoutExpired):
                out += [None] * len(part)
    return out


def read_once(cells: list[np.ndarray], style: str, reader: Reader) -> list[int | None]:
    """One rendering; for samples that later have to agree with each other."""
    if not cells:
        return []
    return [v[0] if v and v[1] >= MIN_CONF else None for v in reader(cells, style)]


def confident(cells: list[np.ndarray], style: str, reader: Reader) -> list[int | None]:
    """Values both renderings agree on, with enough confidence."""
    if not cells:
        return []
    one, two = reader(cells, style), reader(cells, style + "2")
    return [
        a[0] if a and b and a[0] == b[0] and max(a[1], b[1]) >= MIN_CONF else None
        for a, b in zip(one, two, strict=True)
    ]


# ---------- consistency (pure) ----------


def _chain(items: list, weight: Callable, follows: Callable) -> list:
    """The heaviest run of items in which each follows the one before."""
    if not items:
        return []
    best = [float(weight(i)) for i in items]
    prev = [-1] * len(items)
    for j in range(len(items)):
        for i in range(j):
            total = best[i] + weight(items[j])
            if total > best[j] and follows(items[i], items[j]):
                best[j], prev[j] = total, i
    j = int(np.argmax(best))
    out = []
    while j >= 0:
        out.append(items[j])
        j = prev[j]
    return out[::-1]


def is_over(s: Pair) -> bool:
    """Whether this score ends a competitive match."""
    hi, lo = max(s), min(s)
    return (hi == 13 and lo <= 11) or (hi > 13 and hi - lo >= 2)


def steps_up(a: Pair, b: Pair) -> bool:
    return b[0] >= a[0] and b[1] >= a[1] and 0 < sum(b) - sum(a) <= MAX_STEP


def score_runs(samples: list[tuple[float, Pair | None]]) -> list[tuple[Pair, float, float]]:
    """(score, first seen, last seen) for each score that holds up."""
    seen: dict[Pair, list[float]] = {}
    for t, s in samples:
        if s is not None and max(s) <= MAX_SCORE:
            seen.setdefault(s, []).append(t)
    runs = []
    for s, ts in seen.items():
        # Drop strays: keep the densest cluster of sightings.
        clusters = [[ts[0]]]
        for a, b in pairwise(ts):
            if b - a > 60:
                clusters.append([])
            clusters[-1].append(b)
        c = max(clusters, key=len)
        if len(c) >= MIN_SIGHTINGS and c[-1] - c[0] + WINDOW_S >= MIN_ROUND_S:
            runs.append((s, c[0], c[-1], len(c)))
    runs.sort(key=lambda r: r[1])
    kept = _chain(runs, lambda r: r[3], lambda a, b: a[2] < b[1] and steps_up(a[0], b[0]))
    return [(s, a, b) for s, a, b, _n in kept]


def kda_chain(
    reads: list[tuple[float, Triple]], weights: list[int] | None = None
) -> list[tuple[float, Triple]]:
    """Drop reads that break the rule that K, D and A only go up. Longer
    sightings weigh more."""
    w = {r[0]: n for r, n in zip(reads, weights or [1] * len(reads), strict=True)}

    def follows(a, b):
        d = [y - x for x, y in zip(a[1], b[1], strict=True)]
        limit = 2 + (b[0] - a[0]) / 8
        return min(d) >= 0 and max(d) <= limit and d[1] <= 1 + (b[0] - a[0]) / 30

    return _chain(reads, lambda r: w[r[0]], follows)


# ---------- the pass ----------


def _dist(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(np.minimum(a, 80) - np.minimum(b, 80)).mean())


def _boundary(frames: list[np.ndarray], old: np.ndarray, new: np.ndarray, lo: int, hi: int) -> int:
    """The second in [lo, hi] that best splits old-looking from new-looking frames."""
    lo, hi = max(lo, 0), min(hi, len(frames))
    if hi - lo < 2:
        return lo
    lean = np.array([_dist(f, old) - _dist(f, new) for f in frames[lo:hi]])
    cost = np.concatenate([[0.0], np.cumsum(lean)])
    return lo + int(np.argmin(cost))


def _median(cells: list[np.ndarray]) -> np.ndarray:
    return np.median(np.stack(cells), axis=0)


def _tab_groups(hits: list[tuple[int, int, list[np.ndarray]]]) -> list[list]:
    """Consecutive sightings of the same row showing the same digits."""
    groups: list[list] = []
    for h in hits:
        g = groups[-1] if groups else None
        same = (
            g is not None
            and h[0] - g[-1][0] <= 2
            and abs(h[1] - g[-1][1]) <= 1
            and len(g) < 6
            and all(_dist(a, b) < 10 for a, b in zip(h[2], g[0][2], strict=True))
        )
        if same:
            g.append(h)
        else:
            groups.append([h])
    return groups


def read_frames(frames: Iterable[np.ndarray], bx: dict[str, Box], reader: Reader) -> HudRead:
    """Read the HUD from one frame per second covering the union of `bx`."""
    ox, oy, _w, _h = _union(bx)

    def cut(f, name, dy=0):
        x, y, w, h = bx[name]
        return f[y - oy + dy : y - oy + dy + h, x - ox : x - ox + w]

    hud: list[np.ndarray] = []
    hits: list[tuple[int, int, list[np.ndarray]]] = []
    finals: list[tuple[int, np.ndarray, np.ndarray]] = []
    first_row = bx["ocr_tab_kills"][1] - TAB_ROW_INSET
    for t, f in enumerate(frames):
        hud.append(np.concatenate([strokes(cut(f, n)) for n in REGIONS[:2]], axis=1))
        row = find_own_row(cut(f, "ocr_tab_rows"))
        if row is not None:
            dy = bx["ocr_tab_rows"][1] + row - first_row
            hits.append((t, dy, [strokes(cut(f, n, dy), square=True) for n in REGIONS[5:]]))
        a = _final_mask(cut(f, "ocr_final_ally"), True)
        e = _final_mask(cut(f, "ocr_final_enemy"), False) if a is not None else None
        if e is not None:
            finals.append((t, a, e))

    half = bx["ocr_score_ally"][2]
    starts = list(range(0, len(hud), WINDOW_S))
    meds = [_median(hud[t : t + WINDOW_S]) for t in starts]
    vals = read_once([c for m in meds for c in (m[:, :half], m[:, half:])], "score", reader)
    samples = [
        (float(t), (a, e) if a is not None and e is not None else None)
        for t, a, e in zip(starts, vals[::2], vals[1::2], strict=True)
    ]
    runs = score_runs(samples)
    looks = [_median(hud[int(a) : int(b) + WINDOW_S]) for _s, a, b in runs]
    out = HudRead()
    if runs:
        edges = [int(runs[0][1])]
        for i in range(1, len(runs)):
            lo, hi = int(runs[i - 1][2]), int(runs[i][1]) + WINDOW_S
            edges.append(_boundary(hud, looks[i - 1], looks[i], lo, hi))
        out.scores = [
            ScoreRead(t_s=t, score=Score(ally=s[0], enemy=s[1]))
            for t, (s, _a, _b) in zip(edges, runs, strict=True)
        ]
        last, end = runs[-1][0], int(runs[-1][2]) + WINDOW_S
        out.end_s = float(min(end, len(hud)))
        out.final = _final(hud, looks[-1], finals, last, int(runs[-1][2]), reader)
        if out.final is not None:
            out.end_s = out.final.t_s

    groups = _tab_groups(hits)
    cells = [_median([h[2][k] for h in g[:7]]) for g in groups for k in range(3)]
    vals = confident(cells, "kda", reader)
    full = [(g, tuple(vals[3 * i : 3 * i + 3])) for i, g in enumerate(groups)]
    full = [(g, v) for g, v in full if None not in v]
    reads = [(float(g[0][0]), v) for g, v in full]
    out.kda = [
        KdaRead(t_s=t, kda=Kda(kills=k, deaths=d, assists=a))
        for t, (k, d, a) in kda_chain(reads, [len(g) for g, _v in full])
    ]
    return out


def _final(hud, look, finals, last: Pair, since: int, reader: Reader) -> ScoreRead | None:
    """The closing score: from the VICTORY / DEFEAT screen, else from the few
    seconds the HUD still shows after the deciding round."""
    if is_over(last):
        return None
    half = look.shape[1] // 2

    def ok(a, e):
        return a is not None and e is not None and steps_up(last, (a, e)) and is_over((a, e))

    span = range(since, min(len(hud), since + FINAL_SEARCH_S))
    shown = [(t, a, e) for t, a, e in finals if since <= t <= since + FINAL_SEARCH_S]
    votes: Counter = Counter()
    if shown:
        vals = confident([c for _t, a, e in shown for c in (a, e)], "final", reader)
        votes.update((a, e) for a, e in zip(vals[::2], vals[1::2], strict=True) if ok(a, e))
    cells = [c for t in span for c in (hud[t][:, :half], hud[t][:, half:])]
    vals = read_once(cells, "score", reader)
    on_hud = [(t, (a, e)) for t, a, e in zip(span, vals[::2], vals[1::2], strict=True) if ok(a, e)]
    if not votes:
        votes.update(s for _t, s in on_hud)
        if votes and votes.most_common(1)[0][1] < 2:
            return None
    if not votes:
        return None
    s = votes.most_common(1)[0][0]
    t = next((t for t, v in on_hud if v == s), shown[0][0] if shown else since)
    return ScoreRead(t_s=t, score=Score(ally=s[0], enemy=s[1]))


def read_hud(video_path: str | None) -> HudRead | None:
    """None when there is no recording to read, the calibrated profile is off
    or a tool is missing."""
    if not video_path or not Path(video_path).is_file():
        return None
    bx = boxes()
    if not bx:
        _log.warning("valorant ocr: needs VALORANT_CALIBRATED_PROFILE_ENABLED=true, skipping")
        return None
    if not (_tesseract_available() and _ffmpeg_available()):
        _log.warning("valorant ocr: tesseract or ffmpeg not found, skipping")
        return None
    try:
        return read_frames(_frames(video_path, _union(bx)), bx, tesseract_reader)
    except (OSError, ValueError) as exc:
        _log.warning("valorant ocr failed: %s", exc)
        return None


def _cache_key(video_path: str, bx: dict[str, Box]) -> str:
    st = Path(video_path).stat()
    ident = [st.st_size, st.st_mtime_ns, sorted(bx.items()), OCR_VERSION]
    return hashlib.sha256(json.dumps(ident).encode()).hexdigest()


def _write_atomic(path: Path, text: str) -> None:
    """Replace `path` in one step, so a crash never leaves half a file."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def cached_hud(video_path: str | None, cache: Path) -> HudRead | None:
    """`read_hud`, reused from `cache` while the file, the regions and
    `OCR_VERSION` are unchanged. A pass that read no score is not kept."""
    if not video_path or not Path(video_path).is_file():
        return read_hud(video_path)
    bx = boxes()
    if not bx:
        return read_hud(video_path)
    key = _cache_key(video_path, bx)
    try:
        doc = json.loads(cache.read_text(encoding="utf-8"))
        if doc["key"] == key:
            return HudRead(
                scores=[ScoreRead(**s) for s in doc["scores"]],
                final=ScoreRead(**doc["final"]) if doc["final"] else None,
                end_s=doc["end_s"],
                kda=[KdaRead(**k) for k in doc["kda"]],
            )
    except (OSError, ValueError, KeyError, TypeError):
        pass
    hud = read_hud(video_path)
    if hud is not None and hud.scores:
        doc = {
            "key": key,
            "scores": [s.model_dump() for s in hud.scores],
            "final": hud.final.model_dump() if hud.final else None,
            "end_s": hud.end_s,
            "kda": [k.model_dump() for k in hud.kda],
        }
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            _write_atomic(cache, json.dumps(doc))
        except OSError as exc:
            _log.warning("valorant ocr cache not written: %s", exc)
    return hud
