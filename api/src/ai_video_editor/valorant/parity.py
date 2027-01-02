"""Flagged end-to-end parity: one command renders a montage, a story and a funny Short.

VALORANT_PARITY_ENABLED, off by default. Everything here is local and free.
"""

from __future__ import annotations

import io
import json
import logging
import math
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from itertools import pairwise
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from ..config import settings
from .audio import Sfx
from .models import Round, Storyboard, Window
from .understand import StoryboardError

_log = logging.getLogger(__name__)

LEAD_S = 3.0
MIN_LEAD_S = 2.0
MAX_LEAD_S = 4.0
TAIL_S = 1.5
CLUSTER_GAP_S = 18.0
MAX_PLAY_S = 24.0
MONTAGE_MIN_S = 60.0
MONTAGE_MAX_S = 90.0
MONTAGE_TARGET_S = 84.0
MAX_KACHING = 3
SFX_GAP_S = 3.0
KNIFE_CONF = 80.0


# ---------- frames and OCR ----------


def _box(name: str) -> tuple[int, int, int, int] | None:
    from ..profiles import load_profile

    r = load_profile("valorant").calibrated_regions.get(name)
    if r is None:
        return None
    x, y = round(r.x * 1280), round(r.y * 720)
    return x, y, round(r.w * 1280), round(r.h * 720)


def frames(video: str, region: str, start: float, duration: float, fps: int = 5):
    """(recording seconds, image) crops of one calibrated region."""
    box = _box(region)
    if box is None or duration <= 0:
        return []
    x, y, w, h = box
    start = max(0.0, start)
    vf = f"fps={fps},scale=1280:720,crop={w}:{h}:{x}:{y},format=rgb24"
    cmd = [
        settings.ffmpeg_path, "-v", "error", "-ss", f"{start:.3f}", "-i", video,
        "-t", f"{duration:.3f}", "-an", "-vf", vf,
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]  # fmt: skip
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if p.returncode != 0:
        return []
    size = w * h * 3
    return [
        (
            round(start + i / fps, 3),
            Image.frombytes("RGB", (w, h), p.stdout[i * size : (i + 1) * size]),
        )
        for i in range(len(p.stdout) // size)
    ]


def _ocr(im: Image.Image, psm: int = 7) -> list[tuple[str, float]]:
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    try:
        p = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", str(psm), "tsv"],
            input=buf.getvalue(),
            capture_output=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for line in p.stdout.decode("utf-8", "replace").splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) >= 12 and cols[11].strip():
            try:
                out.append((cols[11].strip(), float(cols[10])))
            except ValueError:
                continue
    return out


def melee_in(im: Image.Image) -> bool:
    g = ImageOps.grayscale(im)
    g = g.resize((g.width * 6, g.height * 6), Image.Resampling.LANCZOS)
    g = ImageOps.expand(ImageOps.invert(g), 20, 255)
    words = _ocr(g, 7)
    return len(words) == 1 and words[0][0] == "MELEE" and words[0][1] >= KNIFE_CONF


def detect_knives(
    board: Storyboard, video: str, reader: Callable[[str, float], int] | None = None
) -> list[float]:
    """Mark kills whose weapon HUD shows MELEE confidently in at least two
    frames around the kill. Uncertain reads change nothing."""
    if reader is None:
        if _box("weapon_melee") is None or not shutil.which("tesseract"):
            _log.warning("knife detection skipped: calibrated region or tesseract missing")
            return []

        def reader(v: str, t: float) -> int:
            shots = frames(v, "weapon_melee", t - 0.4, 0.8, fps=5)
            seen = 0
            for _, im in shots:
                if melee_in(im):
                    seen += 1
                    if seen >= 2:
                        break
            return seen

    found = []
    for r in board.rounds:
        for k in r.kills:
            if k.knife or reader(video, k.t_s) >= 2:
                k.knife = True
                r.outcome.knife = True
                found.append(k.t_s)
    return found


def _victory_words(im: Image.Image) -> bool:
    g = ImageOps.invert(ImageOps.grayscale(im))
    return any(
        re.sub(r"[^A-Z]", "", w.upper()) in ("VICTORY", "DEFEAT") and c >= 50 for w, c in _ocr(g, 6)
    )


def _banner_share(im: Image.Image) -> float:
    f = np.asarray(im.convert("RGB")).astype(int)
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    win = (g > 200) & (b > 170) & (r < 180) & (g > r + 50)
    lose = (r > 200) & (g < 130) & (b < 150)
    return float((win | lose).mean())


def victory_cap(board: Storyboard, video: str) -> float | None:
    """The latest end allowed: 1.3 s after the VICTORY / DEFEAT banner
    appears. None when the match has no end event."""
    end_event = next((e.t_s for e in board.events if e.type in ("victory", "defeat")), None)
    if end_event is None:
        return None
    shots = frames(video, "match_banner", max(0.0, end_event - 0.5), 6.5, fps=10)
    confirmed = None
    for i in range(0, len(shots), 5):
        if _victory_words(shots[i][1]):
            confirmed = i
            break
    if confirmed is None:
        # Without a picture of the banner, stop at the recorder's end event.
        _log.warning("victory frame not read; stopping at the recorded end of the match")
        return round(min(board.duration_s, end_event), 2)
    first = confirmed
    while first > 0 and _banner_share(shots[first - 1][1]) >= 0.1:
        first -= 1
    limit = shots[first][0] + 1.3
    return round(min(board.duration_s, limit), 2)


# ---------- round boundaries and windows ----------


def _marks(r: Round) -> list[float]:
    o = r.outcome
    return sorted(
        {t for t in [*(k.t_s for k in r.kills), o.clutch_s, o.objective_s] if t is not None}
    )


def repair_rounds(board: Storyboard, cap: float | None = None) -> Storyboard:
    """Make round boundaries contiguous where they overlap.

    The OCR score changes a moment before the recorder logs the deciding kill
    and before the round banner. The earlier round is extended, into the next
    round's buy phase, to show that short tail; the next round starts where it
    ends, so no two rounds share footage."""
    rounds = board.rounds
    rounds.sort(key=lambda r: r.start_s)
    seen: set[float] = set()
    for r in rounds:
        kept = []
        for k in sorted(r.kills, key=lambda k: k.t_s):
            if k.t_s not in seen:
                seen.add(k.t_s)
                kept.append(k)
        r.kills = kept
    for r, nxt in pairwise(rounds):
        if r.end_s > nxt.start_s:
            # Split any overlap at the next round's start, or between the two.
            cut = nxt.start_s if nxt.start_s > r.start_s else (r.start_s + r.end_s) / 2
            r.end_s = cut
            nxt.start_s = cut
        marks = _marks(r)
        if board.ocr and marks:
            last = marks[-1]
            if r.end_s - 2.0 <= last <= r.end_s + 8.0:
                limit = min(r.end_s + 8.0, nxt.end_s)
                following = [t for t in _marks(nxt) if t >= last]
                if following:
                    limit = min(limit, following[0] - MAX_LEAD_S)
                wanted = min(limit, max(r.end_s + 1.0, last + TAIL_S))
                if wanted > r.end_s:
                    r.end_s = round(wanted, 2)
                    nxt.start_s = r.end_s
    if rounds and cap is not None:
        last_round = rounds[-1]
        last_round.end_s = max(last_round.start_s, cap)
    return board


@dataclass
class Cut:
    round: Round
    start: float
    end: float
    first: float
    last: float

    @property
    def length(self) -> float:
        return self.end - self.start

    def as_round(self) -> Round:
        r = self.round.model_copy(deep=True)
        payoff = min(max(self.last, self.start), self.end)
        r.window = Window(start_s=round(self.start, 2), payoff_s=payoff, end_s=round(self.end, 2))
        r.window.start_s = self.start
        r.window.end_s = self.end
        return r


def _bounds(r: Round, board: Storyboard, cap: float | None) -> tuple[float, float]:
    hi = min(r.end_s, board.duration_s)
    if cap is not None:
        hi = min(hi, cap)
    return max(0.0, r.start_s), hi


def tight_cut(r: Round, board: Storyboard, cap: float | None = None) -> Cut | None:
    """2-4 s before the first kill of the round's main fight to a short tail
    after its last kill or the round-end banner."""
    lo, hi = _bounds(r, board, cap)
    kills = [k.t_s for k in r.kills if lo <= k.t_s < hi]
    marks = kills or [t for t in _marks(r) if lo <= t < hi]
    if not marks:
        return None
    groups: list[list[float]] = [[marks[0]]]
    for t in marks[1:]:
        if t - groups[-1][-1] <= CLUSTER_GAP_S and t - groups[-1][0] <= MAX_PLAY_S - 4.5:
            groups[-1].append(t)
        else:
            groups.append([t])

    def weight(g: list[float]):
        knife = any(k.knife and k.t_s in g for k in r.kills)
        return (len(g) + (1 if knife else 0), g[-1])

    g = max(groups, key=weight)
    first, last = g[0], g[-1]
    end = last + TAIL_S
    o = r.outcome
    for extra in (o.clutch_s, o.objective_s):
        if extra is not None and last <= extra <= last + 3.0:
            end = max(end, extra + 1.0)
    final = board.rounds and r.id == board.rounds[-1].id and cap is not None
    if final and cap - last <= 7.5:
        end = cap
    start = max(lo, first - LEAD_S)
    end = min(hi, end)
    if end - start <= 0.5:
        return None
    return Cut(r, round(start, 2), round(end, 2), first, last)


def _total(cuts: list[Cut]) -> float:
    return sum(c.length for c in cuts)


def _minimum(c: Cut, board: Storyboard, cap: float | None) -> Cut:
    lo, _ = _bounds(c.round, board, cap)
    start = max(c.start, lo, min(c.first, c.first - MIN_LEAD_S))
    end = min(c.end, max(c.last + 1.0, start + 0.5))
    return Cut(c.round, round(start, 2), round(end, 2), c.first, c.last)


def montage_cuts(
    board: Storyboard,
    ranked: list[Round],
    cap: float | None = None,
    top: int | None = None,
) -> list[Cut]:
    """A 60-90 s montage in chronological play order, chosen by rank."""
    candidates: list[Cut] = []
    for r in ranked:
        c = tight_cut(r, board, cap)
        if c is None:
            continue
        inside = [k for k in r.kills if c.start <= k.t_s < c.end]
        # An isolated single kill is not montage material; a knife or a clutch is.
        if len(inside) < 2 and not (any(k.knife for k in inside) or r.outcome.clutch):
            continue
        if any(c.start < o.end and o.start < c.end for o in candidates):
            continue
        candidates.append(c)
    if top is not None:
        candidates = candidates[:top]

    # The match-winning knife or ace closes the montage; keep rank order otherwise.
    final = board.rounds[-1] if board.won and board.rounds else None
    if top is None and final is not None and (final.outcome.knife or final.outcome.ace):
        finale = next((c for c in candidates if c.round.id == final.id), None)
        if finale is not None:
            candidates = [finale, *(c for c in candidates if c is not finale)]
    chosen: list[Cut] = []
    for c in candidates:
        if _total(chosen) >= MONTAGE_TARGET_S:
            break
        if _total(chosen) + c.length <= MONTAGE_MAX_S:
            chosen.append(c)
            continue
        small = _minimum(c, board, cap)
        if _total(chosen) + small.length <= MONTAGE_MAX_S:
            chosen.append(small)
    # Still short: use more of the allowed lead-in, best rounds first.
    for i, c in enumerate(chosen):
        if _total(chosen) >= MONTAGE_MIN_S:
            break
        lo, _ = _bounds(c.round, board, cap)
        start = max(lo, min(c.start, c.first - MAX_LEAD_S))
        chosen[i] = Cut(c.round, round(start, 2), c.end, c.first, c.last)

    # Trim, then drop, the lowest-ranked rounds.
    order = {r.id: i for i, r in enumerate(ranked)}
    while _total(chosen) > MONTAGE_MAX_S + 1e-6:
        worst = max(range(len(chosen)), key=lambda i: order.get(chosen[i].round.id, 10**6))
        trimmed = _minimum(chosen[worst], board, cap)
        excess = _total(chosen) - MONTAGE_MAX_S
        if chosen[worst].length - trimmed.length > 0.01:
            cur = chosen[worst]
            # Take only what is needed: tail first, then lead-in.
            tail = min(excess, cur.end - trimmed.end)
            cur = Cut(cur.round, cur.start, round(cur.end - tail, 2), cur.first, cur.last)
            rest = _total([c for j, c in enumerate(chosen) if j != worst]) + cur.length
            if rest > MONTAGE_MAX_S:
                lead = min(rest - MONTAGE_MAX_S, trimmed.start - cur.start)
                cur.start = round(cur.start + max(0.0, lead), 2)
            if cur.length >= chosen[worst].length - 1e-6:
                chosen.pop(worst)
                continue
            chosen[worst] = cur
        else:
            chosen.pop(worst)
    if _total(chosen) < MONTAGE_MIN_S:
        _log.warning(
            "only %.1f s of montage material; the target is %.0f-%.0f s",
            _total(chosen),
            MONTAGE_MIN_S,
            MONTAGE_MAX_S,
        )
    return sorted(chosen, key=lambda c: c.start)


def _span(r: Round, board: Storyboard, cap: float | None, start: float, end: float) -> Cut:
    lo, hi = _bounds(r, board, cap)
    start, end = max(lo, start), min(hi, end)
    marks = [t for t in _marks(r) if start <= t <= end]
    first = marks[0] if marks else start
    last = marks[-1] if marks else end
    return Cut(r, round(start, 2), round(end, 2), first, last)


def story_cut(board: Storyboard, ranked: list[Round], cap: float | None) -> Cut | None:
    """The best single clutch or match-point round, 15-20 s."""
    order = {r.id: i for i, r in enumerate(ranked)}
    pool = [
        r
        for r in ranked
        if (r.outcome.clutch or r.match_point) and r.result != "lost" and _marks(r)
    ]
    if not pool:
        pool = [r for r in ranked if r.outcome.clutch or r.match_point]
    if not pool:
        return None

    def key(r: Round):
        o = r.outcome
        final = bool(board.won and board.rounds and r.id == board.rounds[-1].id)
        score = (
            2 * ((o.clutch_size or 1) if o.clutch else 0)
            + min(len(r.kills), 5)
            + (3 if o.knife or o.ace else 0)
            + (2 if r.match_point else 0)
            + (4 if final else 0)
        )
        return (-score, order[r.id])

    r = min(pool, key=key)
    base = tight_cut(r, board, cap)
    if base is None:
        return None
    lo, hi = _bounds(r, board, cap)
    end = base.end
    start = end - 18.0
    if start < lo:
        start = lo
        end = min(hi, start + 18.0)
    return _span(r, board, cap, start, end)


# ---------- owner voice ----------


@dataclass(frozen=True)
class Cue:
    pattern: re.Pattern
    caption: str
    weight: float
    funny: bool


def _cue(p: str, caption: str, weight: float, funny: bool = False) -> Cue:
    return Cue(re.compile(p, re.I), caption, weight, funny)


# Captions are always these fixed paraphrases; no transcript words are drawn.
CUES = (
    _cue(r"\b(ha){2,}|\blol\b|\blmao\b|\bhysterical\b", "couldn't hold back the laughter", 5, True),
    _cue(r"\btroll(ing|ed)?\b|\bbait(ing|ed)?\b", "a masterclass in bad decisions", 5, True),
    _cue(r"\bthought (they|he|she|it|you)\b|\bmistake\b", "misread the whole situation", 4.5, True),
    _cue(r"\bmy bad\b|\bmy fault\b|\bsorry\b", "taking the blame for this one", 3.5, True),
    _cue(r"\bi should have\b|\bshit\b|\bdamn\b|\bfuck", "that plan aged terribly", 3, True),
    _cue(r"\bno([ ,!.]+no){2,}", "panic mode fully activated", 4, True),
    _cue(r"\bwhat (the|in the)\b|\bwhat\?|\bwhy\b", "completely baffled by this", 3.5, True),
    _cue(r"\b(stupid|dumb|idiot|bruh|bro)\b", "questionable brain activity detected", 3, True),
    _cue(r"\boh my (god|gosh)\b|\bwow\b|\bno way\b|\bjesus\b", "hard to believe that happened", 3),
    _cue(r"\blet'?s go+\b|\bnice+\b|\bget rekt\b", "loving how this turned out", 2.5),
    _cue(r"\bscared\b|\bhelp\b|\boh no\b", "things are looking rough", 3),
    _cue(r"\bknife\b|\bmelee\b", "pulled out the blade for this", 3),
    _cue(r"\bclutch(ed)?\b", "holding it together under pressure", 2),
)


def _norm(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", s.lower()))


def _cues(segments: list[dict]) -> list[tuple[dict, Cue]]:
    out = []
    for s in segments:
        if s.get("speaker") != "owner":
            continue
        text = str(s.get("text") or "")
        hits = [c for c in CUES if c.pattern.search(text)]
        if not hits:
            continue
        c = max(hits, key=lambda c: c.weight)
        if _norm(c.caption) in _norm(text):
            continue
        out.append((s, c))
    return out


def _round_end_visual(video: str, boundary: float) -> tuple[float | None, float | None]:
    """(round-result banner, next buy phase) read from the round banner region."""
    banner = buy = None
    for t, im in frames(video, "round_banner", max(0.0, boundary - 1.0), 13.0, fps=5):
        words = {re.sub(r"[^A-Z]", "", w.upper()) for w, c in _ocr(im, 11) if c >= 40}
        if "BUY" in words or "PHASE" in words:
            buy = t
            break
        if banner is None and words & {
            "WON",
            "LOST",
            "CLUTCH",
            "ACE",
            "FLAWLESS",
            "DRAW",
            "THRIFTY",
            "VICTORY",
            "DEFEAT",
        }:
            banner = t
    return banner, buy


def _extend_for_owner(end: float, segments: list[dict]) -> float:
    """Keep going through the owner's line when it continues past the tail."""
    for s in sorted(
        (s for s in segments if s.get("speaker") == "owner"),
        key=lambda s: float(s["start_seconds"]),
    ):
        a, b = float(s["start_seconds"]), float(s["end_seconds"])
        if b > end and a <= end + 2.0:
            end = b
    return end


def _funny_moment(board: Storyboard, segments: list[dict], cap: float | None) -> Cut | None:
    """About 35 s around the strongest cluster of funny owner reactions.

    A reaction often follows the end of its round, so the window may run a few
    seconds into the next round's buy phase."""
    cues = [(s, c) for s, c in _cues(segments) if c.funny]
    limit = min(board.duration_s, cap) if cap is not None else board.duration_s
    best = None
    for s, _ in cues:
        t = float(s["start_seconds"])
        for before in (4.0, 12.0, 22.0, 30.0):
            start = max(0.0, t - before)
            end = min(limit, start + 35.0)
            start = max(0.0, min(start, end - 35.0))
            if not (start <= t < end) or end <= start:
                continue
            inside = [(q, c) for q, c in cues if start <= q["start_seconds"] < end]
            score = sum(c.weight for _, c in inside)
            score += 0.5 * len({c.caption for _, c in inside})
            # Prefer a window that also shows the play the owner reacts to.
            score += sum(0.4 for r in board.rounds for k in r.kills if start <= k.t_s < end)
            if best is None or score > best[0] + 1e-6:
                best = (score, start, end)
    if best is None:
        return None
    _, start, end = best
    if not board.rounds:
        return None
    r = max(
        board.rounds,
        key=lambda r: max(0.0, min(end, r.end_s) - max(start, r.start_s)),
    )
    marks = [t for q in board.rounds for t in _marks(q) if start <= t <= end]
    first = min(marks) if marks else start
    last = max(marks) if marks else end
    return Cut(r, round(start, 2), round(end, 2), first, last)


FUNNY_BUY_S = 30.0
FUNNY_TAIL_S = 4.0


def funny_cut(
    board: Storyboard,
    segments: list[dict],
    cap: float | None = None,
    *,
    video: str | None = None,
    original_ends: dict[str, float] | None = None,
) -> Cut | None:
    """The strongest funny moment, ending shortly after its round result or
    the owner's following line, before the next buy phase."""
    rs = board.rounds
    if not rs:
        return None
    ends = [original_ends.get(r.id, r.end_s) if original_ends else r.end_s for r in rs]
    starts = [r.start_s if k == 0 or not r.number_exact else ends[k - 1] for k, r in enumerate(rs)]
    limit = min(board.duration_s, cap) if cap is not None else board.duration_s

    # Score live play and a short tail only; buy-phase chatter counts for no round.
    live: list[tuple[dict, Cue, int]] = []
    for q, c in _cues(segments):
        t = float(q["start_seconds"])
        if not c.funny or t >= limit:
            continue
        if float(q["end_seconds"]) - t > 35.0:
            continue
        if t >= ends[-1]:
            j = len(rs) - 1
            if cap is None and t > ends[-1] + FUNNY_TAIL_S:
                continue
        else:
            matches = [k for k in range(len(rs)) if starts[k] <= t < ends[k]]
            if not matches:
                continue
            j = matches[0]
            if j > 0 and t <= ends[j - 1] + FUNNY_TAIL_S:
                j -= 1
            elif rs[j].number_exact and t < starts[j] + FUNNY_BUY_S:
                continue
        live.append((q, c, j))

    cut = _funny_moment(board, [q for q, _, _ in live], cap)
    if cut is None:
        return None

    attribution: dict[int, float] = {j: 0.0 for j in range(len(rs))}
    assigned: dict[int, list[tuple[dict, Cue]]] = {j: [] for j in range(len(rs))}
    for q, c, j in live:
        t = float(q["start_seconds"])
        # Use the selected cluster's initial window without rounding off a line.
        if cut.start - 0.01 <= t < cut.end + 0.01:
            attribution[j] += c.weight
            assigned[j].append((q, c))

    attributed = [j for j in range(len(rs)) if assigned[j]]
    if not attributed:
        return None

    def weight(i: int) -> float:
        return attribution[i]

    i = max(attributed, key=lambda j: (weight(j), -j))
    r = rs[i]

    def fallback() -> Cut | None:
        discarded = {id(q) for q, _, j in live if j == i}
        return funny_cut(
            board,
            [seg for seg in segments if id(seg) not in discarded],
            cap,
            video=video,
            original_ends=original_ends,
        )

    is_final = i == len(rs) - 1 and cap is not None
    if is_final:
        hard = cap
        end = cap
    else:
        hard = ends[i] + 7.0
        banner = None
        if video is not None:
            banner, buy = _round_end_visual(video, ends[i])
            hard = buy - 0.3 if buy is not None else ends[i] + FUNNY_TAIL_S
        hard = min(hard, board.duration_s)
        if cap is not None:
            hard = min(hard, cap)
        end = _extend_for_owner((ends[i] if banner is None else banner) + 1.5, segments)
        end = min(end, hard)

    # An early reaction far from the round end keeps its own ending.
    recent = [q for q, _ in assigned[i] if q["end_seconds"] >= ends[i] - 25.0]
    if not recent and cut.end < ends[i]:
        end = min(end, _extend_for_owner(cut.end, segments), ends[i])

    start = max(0.0, starts[i], end - 35.0)

    # Keep the strongest contiguous group of reactions that fits in the clip.
    reactions = sorted(assigned[i], key=lambda x: float(x[0]["start_seconds"]))
    reactions = [
        (q, c)
        for q, c in reactions
        if float(q["end_seconds"]) <= hard and float(q["end_seconds"]) > float(q["start_seconds"])
    ]
    if not reactions:
        return fallback()
    best_group: list[tuple[dict, Cue]] = []
    best_score = -1.0
    for n, (q, _) in enumerate(reactions):
        a = float(q["start_seconds"])
        group = [(item, c) for item, c in reactions[n:] if float(item["end_seconds"]) <= a + 35.0]
        score = sum(c.weight for _, c in group)
        if score > best_score + 1e-6:
            best_group, best_score = group, score
    if not best_group:
        return fallback()
    a = min(float(q["start_seconds"]) for q, _ in best_group)
    b = max(float(q["end_seconds"]) for q, _ in best_group)
    # Leave a little room so rounding and frame alignment keep the last line.
    padded = min(hard, b + 0.1)
    end = min(hard, max(end, padded))
    if a < start:
        start = max(0.0, a)
    if end - start > 35.0:
        # Keep the reactions; they take priority over extending to the round end.
        end = min(hard, max(padded, start + 35.0))

    def down(x: float) -> float:
        return math.floor(x * 100 + 1e-7) / 100

    def up(x: float) -> float:
        return math.ceil(x * 100 - 1e-7) / 100

    # Round outward to keep the whole reaction, without crossing the bounds.
    lower = max(0.0, min(starts[i], start))
    start = max(lower, down(start))
    end = min(up(end), hard)
    if end - start > 35.0 + 1e-9:
        # Move the start forward through any lead-in before the first reaction.
        latest = max(start, down(a))
        if latest < lower - 1e-9:
            latest = start
        start = max(start, min(latest, up(end - 35.0)))
    if end - start > 35.0 + 1e-9:
        # Trim the end padding, keeping the last reaction when it fits.
        limit = start + 35.0
        rounded = down(limit)
        if rounded >= b - 1e-9:
            end = rounded
        elif b <= limit + 1e-9:
            end = min(b, limit)
        else:
            # An exactly 35 s reaction can fall between hundredths at both ends.
            start, end = a, min(b, a + 35.0)
    marks = [t for q in rs for t in _marks(q) if start <= t <= end]
    first = min(marks) if marks else start
    last = max(marks) if marks else end
    return Cut(r, start, end, first, last)


def _placed(s: dict, c: Cue, cuts: list[Cut]) -> dict | None:
    a, b = float(s["start_seconds"]), float(s["end_seconds"])
    for i, cut in enumerate(cuts):
        if not (cut.start <= a < cut.end):
            continue
        timeline_title_end = cut.start + 4.0 if i == 0 else cut.start
        if a < timeline_title_end:
            # Keep the title clear; show the caption right after it if the line
            # is still fresh.
            if timeline_title_end - b > 1.5:
                return None
            a = timeline_title_end
        length = min(3.5, max(1.8, b - float(s["start_seconds"])))
        end = min(cut.end, a + length)
        if end - a < 0.8:
            return None
        words = c.caption.split()
        # Word timing follows the owner's speech: distribute over the spoken
        # words' timestamps when they fall inside the caption.
        src = [
            w for w in s.get("words") or [] if isinstance(w, dict) and "start" in w and "end" in w
        ]
        speech_end = min(end - 0.2, max(a + 0.6, b)) if b > a else a + 0.6
        times: list[float] = []
        if len(src) >= 2 and abs(a - float(s["start_seconds"])) < 0.01:
            pts = [min(max(float(w["start"]), a), speech_end) for w in src]
            for j in range(len(words)):
                pos = j * (len(pts) - 1) / max(1, len(words) - 1)
                lo = math.floor(pos)
                hi = min(lo + 1, len(pts) - 1)
                times.append(pts[lo] + (pts[hi] - pts[lo]) * (pos - lo))
        else:
            times = [a + (speech_end - a) * j / len(words) for j in range(len(words))]
        for j in range(1, len(times)):
            times[j] = max(times[j], times[j - 1] + 0.08)
        if times[-1] >= end - 0.1:
            times = [a + (end - 0.2 - a) * j / len(words) for j in range(len(words))]
        timed = []
        for j, w in enumerate(words):
            stop = times[j + 1] if j + 1 < len(words) else end
            timed.append({"word": w, "start": round(times[j], 2), "end": round(stop, 2)})
        return {
            "start_seconds": round(a, 2),
            "end_seconds": round(end, 2),
            "text": c.caption,
            "words": timed,
            "speaker": "owner",
        }
    return None


def key_caption(segments: list[dict], cuts: list[Cut]) -> list[dict]:
    """At most one paraphrased key line from the owner's mic."""
    best = None
    for s, c in _cues(segments):
        placed = _placed(s, c, cuts)
        if placed is not None and (best is None or c.weight > best[0]):
            best = (c.weight, placed)
    return [best[1]] if best else []


# ---------- titles and sound ----------


def title_for(kind: str, cuts: list[Cut], board: Storyboard):
    from ..title_banner import TitleSpec

    def importance(c: Cut):
        r = c.round
        return r.rank if r.rank is not None else 10**6

    top = min(cuts, key=importance).round
    o = top.outcome
    n = len(top.kills)
    final = bool(board.won and board.rounds and top.id == board.rounds[-1].id)
    if kind == "funny":
        if top.result == "won":
            text, keys = "Won the Round, Lost the Plot 😂", {"Won": "#00E5FF", "Lost": "#FF4AD8"}
        else:
            text, keys = "This Definitely Went to Plan 😂", {"Plan": "#FF4AD8"}
    elif o.knife and final:
        text, keys = "A Knife to Close the Match 🔥", {"Knife": "#FF4AD8", "Match": "#FFD84A"}
    elif o.knife:
        text, keys = "Bringing a Knife to a Gunfight 🔥", {"Knife": "#FF4AD8"}
    elif o.ace:
        text, keys = "Five Opponents, One Answer 🔥", {"Five": "#FFD84A", "One": "#00E5FF"}
    elif o.clutch:
        vs = f"1v{o.clutch_size}" if o.clutch_size else "Last One"
        text = f"{vs}: Still Standing 🔥"
        keys = {vs.split()[0]: "#00E5FF", "Standing": "#FFD84A"}
    elif n >= 3:
        text, keys = f"{n} Takedowns in One Round 🔥", {str(n): "#FFD84A", "Takedowns": "#00E5FF"}
    elif top.match_point:
        text, keys = "Everything Rode on This Round 🔥", {"Everything": "#FFD84A"}
    else:
        text, keys = "Making Every Shot Count 🔥", {"Every": "#FFD84A"}
    if kind == "montage":
        bits: list[str] = []
        rs = [c.round for c in cuts]
        multi = sum(
            len([k for k in r.kills if c.start <= k.t_s < c.end]) >= 2
            for c, r in zip(cuts, rs, strict=True)
        )
        clutches = sum(r.outcome.clutch for r in rs)
        if multi:
            n = max(
                len([k for k in r.kills if c.start <= k.t_s < c.end])
                for r, c in ((c.round, c) for c in cuts)
            )
            bits.append("Triple Kill" if n == 3 else "Multi-Kills")
        if clutches:
            bits.append(
                "Two Clutches"
                if clutches == 2
                else f"{clutches} Clutches"
                if clutches > 2
                else "One Clutch"
            )
        if any(k.knife and c.start <= k.t_s < c.end for c in cuts for k in c.round.kills):
            bits.append("a Knife Finish")
        if len(bits) >= 2:
            text = ", ".join(bits[:-1]) + " and " + bits[-1] + " 🔥"
            keys = {}
            for word, color in (
                ("Triple", "#FFD84A"),
                ("Multi-Kills", "#FFD84A"),
                ("Clutches", "#00E5FF"),
                ("Clutch", "#00E5FF"),
                ("Knife", "#FF4AD8"),
            ):
                if word in text.split():
                    keys[word] = color
    template = getattr(settings, f"valorant_parity_{kind}_title", "") or ""
    if template.strip():
        try:
            text = template.format(kills=n, round=top.number).strip()
        except (KeyError, ValueError, IndexError, AttributeError) as exc:
            raise StoryboardError(
                f"bad VALORANT_PARITY_{kind.upper()}_TITLE template; use {{kills}} or {{round}}"
            ) from exc
        words = text.split()
        keys = {words[-1]: "#FFD84A"} if words else {}
    return TitleSpec(text=text, emphasize=keys)


def title_font() -> str | None:
    if settings.shorts_title_font_path:
        p = Path(settings.shorts_title_font_path)
        if p.is_file():
            return str(p)
        _log.warning("title font not found: %s", p)
    roots = [
        Path(settings.workspace_dir) / "fonts",
        Path.home() / ".local" / "share" / "fonts",
        Path("/usr/share/fonts"),
    ]
    for root in roots:
        if root.is_dir():
            hit = next(iter(sorted(root.rglob("BarlowCondensed-ExtraBold.*"))), None)
            if hit is not None:
                return str(hit)
    _log.warning("Barlow Condensed ExtraBold not found; set SHORTS_TITLE_FONT_PATH")
    return None


@dataclass(frozen=True)
class Beat:
    kind: str  # "kaching" | "wow"
    at_s: float
    priority: int


def plan_beats(cuts: list[Cut]) -> list[Beat]:
    """One sound per beat: never two within SFX_GAP_S, at most three ka-chings."""
    pool: list[Beat] = []

    def where(t: float) -> float:
        elapsed = 0.0
        for c in cuts:
            if c.start <= t < c.end:
                return elapsed + t - c.start
            elapsed += c.length
        return t

    for c in cuts:
        r = c.round
        o = r.outcome
        inside = [k for k in r.kills if c.start <= k.t_s < c.end]
        knives = [k for k in inside if k.knife]
        if knives:
            pool.append(Beat("kaching", knives[-1].t_s, 6 + len(inside)))
        elif len(inside) >= 2:
            pool.append(Beat("kaching", inside[-1].t_s, len(inside)))
        if o.clutch:
            won = o.clutch_s if o.clutch_s is not None else inside[-1].t_s if inside else None
            if won is not None:
                at = max(c.start, max(r.start_s, won - 4.0))
                if c.start <= at < c.end:
                    pool.append(Beat("wow", at, 9))
    chosen: list[Beat] = []
    kaching = 0
    for b in sorted(pool, key=lambda b: (-b.priority, b.at_s)):
        if b.kind == "kaching" and kaching >= MAX_KACHING:
            continue
        if any(abs(where(b.at_s) - where(o.at_s)) < SFX_GAP_S for o in chosen):
            continue
        chosen.append(b)
        kaching += b.kind == "kaching"
    return sorted(chosen, key=lambda b: where(b.at_s))


def _ff(args: list[str], timeout: int = 600) -> str:
    try:
        p = subprocess.run(
            [settings.ffmpeg_path, "-hide_banner", "-nostats", "-y", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StoryboardError(f"ffmpeg failed: {exc}") from exc
    if p.returncode != 0:
        raise StoryboardError(f"ffmpeg failed: {p.stderr[-800:]}")
    return p.stderr


def prepare_sfx(tmp: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for kind, configured in (
        ("kaching", settings.valorant_parity_kaching_path),
        ("wow", settings.valorant_parity_wow_path),
    ):
        if not configured or not Path(configured).is_file():
            _log.warning("sfx %s is not configured or its file is missing; skipping", kind)
            continue
        if kind == "kaching":
            fast = tmp / "kaching-fast.wav"
            _ff(["-i", configured, "-af", "atempo=1.3", str(fast)], timeout=60)
            out[kind] = str(fast)
        else:
            out[kind] = configured
    return out


def measure_lufs(path: Path, pre: str = "") -> float:
    err = _ff(
        ["-i", str(path), "-map", "0:a:0", "-af", pre + "ebur128=peak=true", "-f", "null", "-"]
    )
    found = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", err)
    if not found or found[-1] == "-inf":
        return -70.0
    return float(found[-1])


def loudness(src: Path, out: Path, duration: float) -> float:
    """Final pass to -14 LUFS; the video is copied."""
    limited = "aresample=192000,alimiter=limit=0.75:attack=2:release=40:level=false,aresample=48000"
    compress = "acompressor=threshold=-20dB:ratio=4:attack=3:release=100:makeup=4,"
    af = "anull"
    if measure_lufs(src) > -60:
        gain = 0.0
        for _ in range(6):
            af = f"volume={gain:.2f}dB,{compress}{limited}"
            now = measure_lufs(src, af + ",")
            if abs(now + 14.0) <= 0.3:
                break
            gain = max(-40.0, min(40.0, gain + (-14.0 - now) * 1.2))
    final = src.with_name(src.stem + ".loud.mp4")
    _ff(
        [
            "-i", str(src), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
            "-af", af, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-t", f"{duration:.3f}", "-movflags", "+faststart", str(final),
        ]
    )  # fmt: skip
    final.replace(out)
    return measure_lufs(out)


# ---------- pipeline ----------


@contextmanager
def _render_flags():
    """Temporarily sets render settings; not safe to run concurrently from the server."""
    names = ("shorts_callout_polish_enabled", "shorts_title_seconds", "shorts_caption_position")
    before = {n: getattr(settings, n) for n in names}
    fields = set(settings.model_fields_set)
    try:
        settings.shorts_callout_polish_enabled = True
        settings.shorts_title_seconds = 4.0
        settings.shorts_caption_position = "center"
        yield
    finally:
        for n, v in before.items():
            setattr(settings, n, v)
        settings.__pydantic_fields_set__.clear()
        settings.__pydantic_fields_set__.update(fields)


def align_30(cut: Cut) -> Cut:
    """End on a whole output frame, never later."""
    n = math.floor(cut.length * 30 + 1e-6)
    cut.end = cut.start + max(1, n) / 30
    return cut


def run_parity(asset_id: str, video: str, *, top: int | None = None, render: bool = True, **kw):
    from ..title_banner import check_title
    from . import ingest
    from .pipeline import PipelineResult, render_montage
    from .plays import rank_plays
    from .understand import understand_game

    target = ingest.resolve_storage()
    if (
        Path(settings.workspace_dir).expanduser().resolve() != target.workspace
        or Path(settings.database_path).expanduser().resolve() != target.database
    ):
        raise StoryboardError(
            "WORKSPACE_DIR or DATABASE_PATH differs from the loaded settings; "
            "restart with both variables set to the intended storage"
        )
    if render and not settings.valorant_comms_safe_audio_enabled:
        raise StoryboardError(
            "rendering needs VALORANT_COMMS_SAFE_AUDIO_ENABLED=true (or pass --no-render)"
        )
    ingest.register_asset(asset_id, video, storage=target)
    steps = ["register"]
    done = ingest.ensure_transcript(asset_id, video, storage=target)
    steps.append("transcribe" if done else "transcript exists")
    owner = ingest.owner_segments(asset_id, storage=target)

    board = understand_game(asset_id, video, **kw).model_copy(deep=True)
    steps += ["events", "rounds"]
    knives = detect_knives(board, video)
    cap = victory_cap(board, video)
    original_ends = {r.id: r.end_s for r in board.rounds}
    repair_rounds(board, cap)
    for r in board.rounds:
        c = tight_cut(r, board, cap)
        r.window = c.as_round().window if c else None
    ranked = rank_plays(board.rounds)
    steps.append("rank")

    plan: dict[str, list[Cut]] = {"montage": montage_cuts(board, ranked, cap, top)}
    story = story_cut(board, ranked, cap)
    try:
        funny = funny_cut(
            board, owner, cap, video=video if render else None, original_ends=original_ends
        )
    except Exception:
        _log.warning("could not select the funny Short; skipping it", exc_info=True)
        funny = None
    plan["story"] = [story] if story else []
    plan["funny"] = [funny] if funny else []
    for kind, cuts in plan.items():
        plan[kind] = [align_30(c) for c in cuts]

    result = PipelineResult(board, [c.as_round() for c in plan["montage"]], steps=steps)
    folder = target.workspace / "valorant"
    folder.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "asset_id": asset_id,
        "knife_kills_s": knives,
        "victory_cap_s": cap,
        "round_boundaries": [
            {"id": r.id, "start_s": r.start_s, "end_s": r.end_s,
             "window": [r.window.start_s, r.window.end_s] if r.window else None}
            for r in board.rounds
        ],
        "renders": {},
    }  # fmt: skip
    with _render_flags(), tempfile.TemporaryDirectory(prefix="parity_") as td:
        tmp = Path(td)
        sounds = prepare_sfx(tmp) if render else {}
        font = title_font() if render else None
        for kind, cuts in plan.items():
            if not cuts:
                _log.warning("no material for the %s render; skipping", kind)
                continue
            title = title_for(kind, cuts, board)
            check_title(title)
            caps = key_caption(owner, cuts)
            beats = plan_beats(cuts)
            sfx = [
                Sfx(sounds[b.kind], b.at_s, -4.0 if b.kind == "kaching" else -5.0)
                for b in beats
                if b.kind in sounds
            ]
            out = folder / f"{asset_id}-{kind}.mp4"
            info = {
                "segments": [
                    {"round": c.round.id, "number": c.round.number, "start_s": round(c.start, 3),
                     "end_s": round(c.end, 3)}
                    for c in cuts
                ],
                "title": title.text,
                "captions": [
                    {"start_s": c["start_seconds"], "end_s": c["end_seconds"], "text": c["text"]}
                    for c in caps
                ],
                "sfx": [{"kind": b.kind, "at_s": b.at_s} for b in beats if b.kind in sounds],
                "output": str(out) if render else None,
            }  # fmt: skip
            report["renders"][kind] = info
            if not render:
                continue
            joined = folder / f"{asset_id}-{kind}.joined.mp4"
            extras = {"title_seconds": 4.0}
            if font:
                extras["title_font"] = font
            callouts: list = []
            renderer = partial(
                render_montage,
                title=title,
                captions=caps,
                caption_style="pop",
                parity={"sfx": sfx, "title": extras, "callouts": callouts},
            )
            renderer(board, [c.as_round() for c in cuts], video, joined, [])
            info["lufs"] = loudness(joined, out, _total(cuts))
            info["callouts"] = callouts
            if kind == "montage":
                result.output = out
            else:
                result.extra_outputs.append(out)
            steps.append(f"render {kind}")
    path = folder / f"{asset_id}-parity.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return result
