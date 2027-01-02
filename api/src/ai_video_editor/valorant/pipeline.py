"""The Valorant Short pipeline, in order:

events -> rounds -> free ranker -> Jev -> clip-analyzer trims -> render -> montage critic.

The first three steps are `understand.understand_game`. Each AI step runs only
behind its own flag and is never fatal. Every outside call can be injected.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from ..config import settings
from .ai_cache import AiCache, fingerprint, load_cache, round_key, save_cache
from .models import Round, Storyboard, Verdict, Window
from .plays import play_text, rank_plays
from .questions import QUESTIONS, judge_rounds, other_voice_ranges, rerank
from .understand import StoryboardError, save_storyboard, understand_game

_log = logging.getLogger(__name__)

SHORTLIST = 8  # rounds Jev is asked about
MIN_LEAD_S = 2.0  # a trim keeps at least this much before the first event
MIN_TAIL_S = 1.5


@dataclass
class PipelineResult:
    board: Storyboard
    picks: list[Round]
    output: Path | None = None
    critique: Path | None = None
    steps: list[str] = field(default_factory=list)
    extra_outputs: list[Path] = field(default_factory=list)


def load_segments(asset_id: str) -> list[dict]:
    """Both transcript tracks of the asset; [] when there are none."""
    try:
        conn = sqlite3.connect(settings.database_path)
        try:
            rows = conn.execute(
                "SELECT start_seconds, end_seconds, text, speaker FROM transcripts "
                "WHERE video_id = ? ORDER BY start_seconds",
                (asset_id,),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    keys = ("start_seconds", "end_seconds", "text", "speaker")
    return [dict(zip(keys, row, strict=True)) for row in rows]


def anchors(r: Round) -> list[float]:
    """The Outplayed kill, clutch and objective times inside the play window."""
    w, o = r.window, r.outcome
    marks = [k.t_s for k in r.kills] + [o.clutch_s, o.objective_s]
    return sorted({m for m in marks if m is not None and w.start_s <= m <= w.end_s}) or [w.payoff_s]


def trim_window(w: Window, marks: list[float], conf, start: float, *, cap: float) -> Window:
    """The confirmed window, or `w` unchanged when the model saw no fight.
    `cap` is the latest allowed end."""
    if conf is None or conf.engage_s is None:
        return w
    first, last = min(marks), max(marks)
    opened = start + (conf.approach_s if conf.approach_s is not None else conf.engage_s)
    new_start = max(0.0, start, min(opened - settings.play_confirm_lead_s, first - MIN_LEAD_S))
    new_end = w.end_s
    if conf.outcome_s is not None:
        new_end = max(start + conf.outcome_s + MIN_TAIL_S, last + MIN_TAIL_S)
    return Window(
        start_s=round(new_start, 2),
        payoff_s=w.payoff_s,
        end_s=round(min(new_end, cap), 2),
        source="vlm",
    )


def _budget_key(asset_id: str) -> tuple[str, float]:
    from ..anthropic_surface import spent_usd
    from ..league.understand import SPEND_PREFIX, spend_key

    key = spend_key(asset_id)
    return key, spent_usd(key, feature_prefix=SPEND_PREFIX)


def _check_budget(asset_id: str) -> str:
    """The trims' ledger key and allowance, for the other paid steps."""
    from ..anthropic_surface import check_budget
    from ..league.understand import BUDGET_CAP_NAME

    key, spent = _budget_key(asset_id)
    check_budget(
        key, cap_usd=spent + settings.game_understanding_budget_usd, cap_name=BUDGET_CAP_NAME
    )
    return key


def _record_decision(key: str, backend: str, model: str, usage) -> None:
    from ..anthropic_surface import record_spend
    from ..league.understand import SPEND_PREFIX

    price = (settings.typesafe_usd_per_mtok_in, 0.0) if backend == "jev" else None
    record_spend(key, f"{SPEND_PREFIX}{backend}", model, usage, price=price)


def _jev_fingerprint(segments: list[dict] | None = None) -> str:
    from .. import decisions

    backend = decisions.select_backend()
    model = {"jev": settings.typesafe_model, "haiku": settings.ranker_model}.get(backend, "")
    # The whole transcript, not the slice inside a window: a saved trim moves the
    # window, and that alone must not cost another ask.
    heard = [[s.get(k) for k in ("start_seconds", "end_seconds", "text", "speaker")]
             for s in segments or []]  # fmt: skip
    return fingerprint(
        backend,
        model,
        {k: q.model_dump(mode="json") for k, q in QUESTIONS.items()},
        [settings.valorant_jev_enabled, settings.decisions_backend],
        *([heard] if heard else []),
    )


def _trim_fingerprint() -> str:
    from ..vlm.play_confirm import valorant_setup

    return fingerprint(valorant_setup(), MIN_LEAD_S, MIN_TAIL_S)


def _judge_all(cache: AiCache, rounds: list[Round], segments: list[dict], ask) -> None:
    from .. import decisions
    from ..decisions.usage import capture_usage

    fp = _jev_fingerprint(segments)
    todo = []
    for r in rounds:
        hit = cache.verdicts.get(round_key(r, fp))
        if hit is None:
            todo.append(r)
        else:
            r.verdict = hit
    if not todo:
        return
    key = _check_budget(cache.asset_id)
    with capture_usage(partial(_record_decision, key)):
        judge_rounds(todo, segments, ask or decisions.ask_many)
    # An empty verdict is the free fallback: ask again next time.
    fresh = {round_key(r, fp): r.verdict for r in todo if r.verdict not in (None, Verdict())}
    if fresh:
        cache.verdicts.update(fresh)
        save_cache(cache)


def _trim_all(
    board: Storyboard, picks: list[Round], video: str, backend, confirm, cache: AiCache
) -> None:
    from ..anthropic_surface import SpendCapError
    from .rounds import VICTORY_TRAIL_S

    victory = next((e.t_s for e in board.events if e.type == "victory"), None)
    cap = board.duration_s if victory is None else min(board.duration_s, victory + VICTORY_TRAIL_S)
    try:
        fp = _trim_fingerprint()
    except Exception as exc:
        _log.warning("valorant trims skipped: %s", exc)
        return
    todo = []
    for r in picks:
        hit = cache.trims.get(round_key(r, fp))
        if hit is None:
            todo.append(r)
        else:
            r.window = hit
    if not todo:
        return
    try:
        if confirm is None:
            from ..vlm.play_confirm import confirm_valorant_play as confirm
        if backend is None:
            from ..league.understand import default_backend

            _key, spent = _budget_key(board.asset_id)
            backend = default_backend(
                board.asset_id, cap_usd=spent + settings.game_understanding_budget_usd
            )
        for r in todo:
            marks = anchors(r)
            conf, start = confirm(video, marks, play_text(r), backend=backend)
            r.window = trim_window(r.window, marks, conf, start, cap=cap)
            # Only a real trim is final. Failures and "no fight" are asked again.
            if r.window.source == "vlm":
                cache.trims[round_key(r, fp)] = r.window
                save_cache(cache)
    except SpendCapError as exc:
        _log.warning("valorant trims stopped: %s", exc)
    except Exception as exc:
        _log.warning("valorant trims skipped: %s", exc)


def _part_overlays(i: int, start: float, end: float, title, captions, style: str) -> dict:
    """The title (first part only) and the captions that fall inside one part."""
    extra: dict = {}
    if title is not None and i == 0:
        extra["title"] = title
    mine = []
    for c in captions or []:
        a = c["start_seconds"]
        if start <= a < end and c["end_seconds"] <= end:
            mine.append(c)
        elif (start <= a < end) or (a < start < c["end_seconds"]):
            # Clip a caption that crosses either edge of this part.
            from ..edits import segment_words_with_fallback

            lo = max(a, start)
            b = min(c["end_seconds"], end)
            original = segment_words_with_fallback(c)
            if c.get("words"):
                # Keep per-word emphasis and other metadata from the source.
                source = [w for w in c["words"] if (w.get("word") or "").strip()]
                original = [{**raw, **w} for raw, w in zip(source, original, strict=True)]
            words = [
                {**w, "start": max(w["start"], lo), "end": min(w["end"], b)}
                for w in original
                if w["end"] > lo and w["start"] < b
            ]
            if words:
                text = " ".join(w["word"].strip() for w in words)
                mine.append({**c, "start_seconds": lo, "end_seconds": b, "text": text,
                             "words": words})  # fmt: skip
    if mine:
        extra.update(segments=mine, caption_style=style)
    return extra


def _busy_spans(extra: dict, start: float, end: float, part: str) -> list[tuple[float, float]]:
    """Recording seconds one part's title and captions cover."""
    from ..short_overlays_wire import ass_spans, shorts_caption_vf

    busy = []
    if "title" in extra:
        shown = max(0.0, end - start)
        if settings.shorts_title_seconds is not None:
            shown = min(shown, settings.shorts_title_seconds)
        busy.append((start, start + shown))
    if "segments" in extra:
        shorts_caption_vf(
            extra["segments"], preset=extra["caption_style"], clip_start=start, out_path=part
        )
        doc = Path(part).with_suffix(".ass").read_text(encoding="utf-8")
        busy += [(start + a, start + b) for a, b in ass_spans(doc)]
    return busy


def render_montage(
    board: Storyboard,
    picks: list[Round],
    video: str,
    out: Path,
    mutes: list[tuple[float, float]],
    *,
    title=None,
    captions: list[dict] | None = None,
    caption_style: str = "pop",
    parity: dict | None = None,
) -> None:
    """One part per pick through `apply_short_overlays`, joined with hard cuts.

    `title` (a `TitleSpec`) goes on the first part; `captions` are transcript
    segments in recording seconds. With SHORTS_CALLOUT_POLISH_ENABLED the callouts
    are planned around both."""
    from .. import edits
    from ..compile import _concat
    from .render import ValorantShort, plan_segments

    overlays = settings.valorant_overlays_enabled
    plan = ValorantShort(
        board=board,
        strip=overlays,
        callouts=overlays,
        safe_audio=settings.valorant_comms_safe_audio_enabled,
        mutes=mutes,
    )
    windows = [(r.window.start_s, r.window.end_s) for r in picks]
    names = [str(out.with_name(f"{out.stem}.part{i}.mp4")) for i in range(len(picks))]
    extras = [
        _part_overlays(i, a, b, title, captions, caption_style) for i, (a, b) in enumerate(windows)
    ]
    busy: list[tuple[float, float]] = []
    if settings.shorts_callout_polish_enabled and overlays:
        for extra, (a, b), part in zip(extras, windows, names, strict=True):
            busy += _busy_spans(extra, a, b, part)
    if parity is not None:
        plan.height = 1920
        plan.fps = 30
        from .audio import check_sfx

        sfx = check_sfx(parity.get("sfx") or [])
    plans = plan_segments(plan, windows, busy=busy)
    if parity is not None:
        from dataclasses import replace

        plans = [
            replace(p, sfx=[s for s in sfx if a <= s.at_s < b])
            for p, (a, b) in zip(plans, windows, strict=True)
        ]
        for p in plans:
            parity.setdefault("callouts", []).extend(
                {"text": c.text, "start_s": c.start, "end_s": c.end} for c in (p.planned or [])
            )
        extras[0].update(parity.get("title") or {})
    parts = []
    for i, r in enumerate(picks):
        part = names[i]
        ok, err = edits.apply_short_overlays(
            video,
            part,
            start=r.window.start_s,
            end=r.window.end_s,
            game="valorant",
            valorant=plans[i],
            **extras[i],
        )
        if not ok:
            raise StoryboardError(f"render of {r.id} failed: {err}")
        parts.append(part)
    ok, err = _concat(parts, str(out))
    if not ok:
        raise StoryboardError(f"join failed: {err}")


def critique(asset_id: str, video: Path, watch: Callable | None = None) -> Path | None:
    """The optional final check. Writes `<video>.critique.md`; never raises."""
    if not settings.valorant_montage_critic_enabled:
        return None
    try:
        from ..league.understand import SPEND_PREFIX
        from ..vlm.watch_montage import save_critique, watch_montage
        from .mask import blank_short
        from .render import ValorantShort, scoreboard_cut

        key = _check_budget(asset_id)
        overlays = settings.valorant_overlays_enabled
        cut = 0.0
        if overlays:
            probe = ValorantShort(Storyboard(asset_id=asset_id, duration_s=0), strip=True)
            cut = scoreboard_cut(probe)
        result = (watch or watch_montage)(
            video,
            spend_key=key,
            spend_feature=f"{SPEND_PREFIX}watch",
            mask=partial(blank_short, overlays=overlays, cut_top=cut),
        )
        path = video.with_suffix(".critique.md")
        save_critique(result, path)
        return path
    except Exception as exc:
        _log.warning("valorant critique skipped: %s", exc)
        return None


def run_pipeline(
    asset_id: str,
    video: str,
    *,
    top: int | None = None,
    render: bool = True,
    ask: Callable | None = None,
    backend=None,
    confirm: Callable | None = None,
    renderer: Callable | None = None,
    watch: Callable | None = None,
    segments: list[dict] | None = None,
    **understand_kw,
) -> PipelineResult:
    if settings.valorant_parity_enabled:
        from .parity import run_parity

        return run_parity(asset_id, video, top=top, render=render, **understand_kw)
    if render and not settings.valorant_comms_safe_audio_enabled:
        # Checked before any paid step: the default mix would carry the system track.
        raise StoryboardError(
            "rendering needs VALORANT_COMMS_SAFE_AUDIO_ENABLED=true (or pass --no-render)"
        )
    board = understand_game(asset_id, video, **understand_kw)
    ranked = rank_plays(board.rounds)[:SHORTLIST]
    res = PipelineResult(board, [], steps=["events", "rounds", "rank"])
    if segments is None:
        segments = load_segments(asset_id) if settings.valorant_jev_enabled else []

    cache = AiCache(asset_id=asset_id)
    if settings.valorant_jev_enabled or settings.valorant_clip_trims_enabled:
        cache = load_cache(asset_id)
    if settings.valorant_jev_enabled and ranked:
        try:
            _judge_all(cache, ranked, segments, ask)
            if settings.valorant_weighted_ranker_enabled:
                shortlisted = {id(r) for r in ranked}
                ordered = rank_plays(board.rounds, jev_shortlist=list(ranked))
                ranked = [r for r in ordered if id(r) in shortlisted]
            else:
                ranked = rerank(ranked)
            res.steps.append("jev")
        except Exception as exc:
            _log.warning("valorant jev step skipped: %s", exc)

    picks = ranked[: top or settings.shorts_max_clips_per_short]
    if settings.valorant_clip_trims_enabled and picks:
        _trim_all(board, picks, video, backend, confirm, cache)
        res.steps.append("trims")
    if len(res.steps) > 3:
        save_storyboard(board)

    res.picks = sorted(picks, key=lambda r: r.window.start_s)
    if not render or not res.picks:
        return res
    mutes = []
    for r in res.picks:
        if r.verdict is not None and r.verdict.teammate_talking:
            mutes += other_voice_ranges(segments, r.window.start_s, r.window.end_s)
    out = Path(settings.workspace_dir) / "valorant" / f"{asset_id}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    (renderer or render_montage)(board, res.picks, video, out, mutes)
    res.output = out
    res.steps.append("render")
    res.critique = critique(asset_id, out, watch)
    if res.critique is not None:
        res.steps.append("critic")
    return res
