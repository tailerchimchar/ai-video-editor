from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode


class ValorantRankWeights(BaseModel):
    """Weights of the optional weighted Valorant ranker."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    clutch: float = Field(1.2, ge=0, le=100)
    clutch_size: float = Field(0.6, ge=0, le=100)
    single_kill: float = Field(0.2, ge=0, le=100)
    multikill: float = Field(1.0, ge=0, le=100)
    ace: float = Field(1.5, ge=0, le=100)
    knife: float = Field(1.5, ge=0, le=100)
    defuse: float = Field(1.0, ge=0, le=100)
    spike: float = Field(0.4, ge=0, le=100)
    match_point: float = Field(0.1, ge=0, le=100)
    pistol: float = Field(0.08, ge=0, le=100)
    comeback: float = Field(0.08, ge=0, le=100)
    close_game: float = Field(0.04, ge=0, le=100)
    won: float = Field(0.02, ge=0, le=100)
    uncertainty: float = Field(1.5, ge=0, le=100)
    jev_hype: float = Field(1.5, ge=0, le=100)
    jev_funny: float = Field(1.0, ge=0, le=100)

    @model_validator(mode="before")
    @classmethod
    def _ignore_intensity(cls, data):
        if isinstance(data, dict) and "intensity" in data:
            import logging

            logging.getLogger(__name__).warning(
                "VALORANT_RANK_WEIGHTS intensity is no longer used and is ignored"
            )
            data = {k: v for k, v in data.items() if k != "intensity"}
        return data

    @field_validator("*", mode="before")
    @classmethod
    def _no_bools(cls, v):
        if isinstance(v, bool):
            raise ValueError("rank weights must be numbers, not booleans")
        return v


class Settings(BaseSettings):
    outplayed_media_dir: Path
    workspace_dir: Path
    ffmpeg_path: str = "ffmpeg"
    # Owner-mic track (candidates/mic_track.py). Override = audio-stream
    # position (0:a:N) to force; min_activity = least speech-frame fraction
    # for the activity heuristic to trust a stream.
    mic_stream_override: int | None = None
    mic_min_activity: float = 0.05
    database_path: Path = Path("ai_video_editor.db")
    # The private data repo checkout (story JSON sync between machines).
    # None = beside the code checkout: <repo root>/../ai-video-editor-data.
    data_dir: Path | None = None

    # ffmpeg encoder used for compile/per-clip re-encodes. libx264 is the
    # portable CPU default (works everywhere). For NVIDIA GPUs with
    # driver >= 570, set FFMPEG_VIDEO_CODEC=h264_nvenc plus
    # FFMPEG_VIDEO_CODEC_OPTS="-preset p4 -cq 23 -rc vbr" for a ~2-3x
    # encode speedup with no quality loss.
    ffmpeg_video_codec: str = "libx264"
    ffmpeg_video_codec_opts: str = "-preset veryfast -crf 20"

    # After a zoom crop, legacy path always does scale=iw*2:ih*2. That only
    # lands on 1920x1080 when factor is 2.0 (center ROI on 1080p); other
    # factors leave oversized frames so fixed-fontsize captions look tiny.
    # When True, scale the crop to height 1080 (lanczos) instead. Skipped
    # for 9:16 / 9:16_hud — those paths already target 720x1280. Default
    # off keeps byte-for-byte legacy behavior until Noodlz opts in.
    zoom_scale_to_1080p_enabled: bool = False

    # ffmpeg's drawtext filter needs an explicit font file on Windows
    # (no fontconfig there). Arial is shipped with every Windows install
    # so it's a safe default; override if you want a different look.
    caption_font_path: str = "C:/Windows/Fonts/arial.ttf"
    # Emoji-capable font. Segoe UI Emoji ships with Windows and renders
    # emoji glyphs as monochrome outlines through drawtext (color emoji
    # requires libraqm+harfbuzz; monochrome is fine for editing use).
    # Pass `font_path=<this>` per-segment in caption calls when you want
    # emoji glyphs (💀 🎯 😎 etc).
    caption_emoji_font_path: str = "C:/Windows/Fonts/seguiemj.ttf"
    # The story polish draws word captions and labels in Impact (PIL, not
    # drawtext). Machine-local. On a machine without these Windows paths (the
    # Grok bots' Linux computer) each font falls back to `fonts.CANDIDATES`
    # (Liberation / DejaVu, Anton for Impact, Noto Color Emoji): `_local_fonts`.
    caption_impact_font_path: str = "C:/Windows/Fonts/impact.ttf"

    # --- Phase 2: AI analyzer ---
    anthropic_api_key: str = ""
    # One structured call ranks the whole candidate batch. Haiku is plenty
    # for a scoring/extraction task and ~10x cheaper than Opus — chosen as
    # the default to conserve credits (override via RANKER_MODEL).
    ranker_model: str = "claude-haiku-4-5"
    # Dollar accounting for paid model calls (USD per million tokens: in, out).
    model_prices_usd_per_mtok: dict[str, tuple[float, float]] = {
        "claude-sonnet-4-6": (3.0, 15.0),
        "claude-haiku-4-5": (1.0, 5.0),
    }
    cost_cap_per_asset_usd: float = 2.0
    # Long-form story video (story/): its own review budget outside the
    # per-asset cap (R3), game-audio level under the owner's mic, and the
    # length of each chapter title card.
    story_budget_usd: float = 5.0
    # --- Game understanding (league/plays, spec 2026-11-22) ---------------
    game_understanding_budget_usd: float = 1.5
    plays_drive_cuts: bool = False
    # D14: single labelled frames every 2 s, read by Sonnet (Haiku could not
    # place events). The kill-less sweep is off unless asked for.
    play_confirm_fps: float = 0.5
    play_confirm_model: str = "claude-sonnet-4-6"
    # Backend for the play confirmer only: "" follows VLM_BACKEND (anthropic
    # = Sonnet above); `gemini` / `openrouter` use the OpenAI-compatible
    # backend with the keys and models below.
    play_confirm_backend: str = ""
    # Seconds a model-confirmed window opens before the model's approach (AVE-52:
    # models call it ~3 s late against owner labels).
    play_confirm_lead_s: float = 3.0
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-flash-lite-latest"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    openrouter_api_key: str | None = None
    openrouter_model: str = "qwen/qwen3-vl-30b-a3b-instruct"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    play_sweep_fps: float = 0.25
    play_sweep_enabled: bool = False
    story_transition_s: float = 0.25
    story_kill_sfx: bool = True
    story_death_sfx: bool = True
    story_death_sfx_volume: float = 0.9
    # Plays story: early-game chapters (league/early_game.py) always open it;
    # late fights (game time > 20:00) start this many seconds earlier; the
    # vision check (vlm/early_confirm.py) refines the early windows.
    story_early_game: bool = True
    story_late_lead_in_s: float = 5.0
    story_early_confirm: bool = True
    # Item B-roll (story/broll.py): when the owner names an item on the mic,
    # cut the video to that purchase with the item icon + build path.
    story_broll: bool = True
    montage_jump_cut_gap_s: float = 3.0
    story_game_audio_volume: float = 0.35
    # Owner mic tracks record very quiet (~-70 dB mean vs a -24 dB game mix);
    # single-pass loudnorm per chapter brings the mic up before the mix.
    story_mic_loudnorm: bool = True
    story_card_seconds: float = 2.5
    # Digest voice paraphrase (grokbot/voice.py): one short Haiku call per
    # digest clip with transcript speech; counted in the dollar ledger.
    paraphrase_model: str = "claude-haiku-4-5"
    # Per-process ceiling on paraphrase calls (a fresh process = a fresh budget).
    paraphrase_max_calls: int = 200
    # Hard ceiling on rank() API calls per server process — refuses the
    # call past this cap so nothing can drain the Anthropic balance.
    anthropic_max_rank_calls: int = 25

    # Typed decisions (decisions/): which backend answers Format/Topic
    # and include/exclude questions. `auto` = Jev if TYPESAFE_API_KEY is
    # set, else free local rules. Haiku only when explicit.
    typesafe_api_key: str | None = None
    typesafe_model: str = "jev-latest"
    typesafe_base_url: str = "https://api.typesafe.ai"
    typesafe_timeout_seconds: float = 30.0
    # Jev requests per server process (one request per clip/state). Jev
    # bills input tokens only, so this is a runaway guard, not a budget.
    typesafe_max_calls: int = 2000
    # Grok Bot outbound events (job.done, heartbeat). Inert when the webhook
    # url or key is empty. Rate cap folds bursts so a bot is never flooded.
    grokbot_webhook_url: str = ""
    grokbot_webhook_key: str = ""
    grokbot_max_events_per_hour: int = 120
    grokbot_timeout_seconds: float = 10.0
    decisions_backend: Literal["auto", "jev", "haiku", "rules"] = "auto"
    # Own call budget (counts batch calls) so decisions can't starve the ranker.
    decisions_max_calls: int = 200
    # Items answered per Haiku call.
    decisions_batch_size: int = 40
    # A candidate is dropped before any agent/VLM call when its
    # include-probability is below this.
    prefilter_min_probability: float = 0.35

    # Grok Bot team: dedicated Google Drive folder the PC uploads to and the
    # cloud bots read. Inert until all four are set (run `drive-auth` once).
    grokbot_drive_client_id: str = ""
    grokbot_drive_client_secret: str = ""
    grokbot_drive_refresh_token: str = ""
    grokbot_drive_folder_id: str = ""
    grokbot_drive_preview_retention_days: int = Field(default=7, ge=1)
    grokbot_queue_repo_dir: Path | None = None
    grokbot_api_base_url: str = "http://127.0.0.1:8000"
    grokbot_runner_poll_seconds: int = 60
    grokbot_heartbeat_seconds: int = 300
    grokbot_queue_depth_cap: int = 10
    grokbot_execute_plans: bool = False
    grokbot_record_verdicts: bool = False

    # Riot API candidate source (League). Free dev key from
    # developer.riotgames.com. Source stays inert until all three are set.
    riot_api_key: str = ""
    riot_id: str = ""  # "gameName#tagLine"
    riot_region: str = "americas"  # regional routing: americas|asia|europe|sea
    riot_match_lookback: int = 20  # recent matches to consider for correlation
    # Constant record-start lead/lag (s). Kills map to game-clock time;
    # nudge this if clips land consistently early/late.
    riot_sync_offset_seconds: float = 0.0
    # IANA tz of the recording filenames' local timestamps (DST-aware).
    # Used to convert the filename's record-start time to UTC for
    # match correlation. e.g. America/Chicago, America/New_York.
    recording_timezone: str = "America/Chicago"
    # Exact per-recording offset (game-clock → VOD seconds), from one
    # human ground-truth point. When set, it is authoritative and the
    # unreliable audio/OCR auto-detection is bypassed entirely.
    riot_offset_override_seconds: float | None = None
    # Below this audio↔kill lock z-score, fall back to an OCR clock read.
    riot_offset_min_quality: float = 2.0
    # tesseract binary for the OCR cross-check (full path if not on PATH).
    tesseract_path: str = "tesseract"

    # Transcription (local faster-whisper — private, $0, no upload).
    # base = fast/decent; small/medium = better but slower. CPU is slow
    # on long VODs; transcribe_max_seconds guards pathological inputs.
    whisper_model: str = "base"
    # cpu is the reliable default (no CUDA libs needed). Set to "cuda"
    # only if the CUDA runtime (cublas/cudnn) is installed — "auto" will
    # try CUDA and hard-fail if those DLLs are missing.
    whisper_device: str = "cpu"  # cpu|cuda
    whisper_compute_type: str = "int8"  # int8 = CPU-friendly
    transcribe_max_seconds: float = 5400.0  # 90 min hard cap
    # Transcription backend selector -- `local_whisper` (faster-whisper
    # singleton, private, $0) or `groq` (cloud API, ~$0.02/full VOD via
    # whisper-large-v3-turbo, ~30s wall-clock). The SaaS pilot path uses
    # `groq`; desktop / local dev stays on `local_whisper`.
    transcribe_backend: str = "local_whisper"  # local_whisper | groq
    # Groq API key -- required when transcribe_backend=groq. Free-tier
    # keys work fine for the pilot volume.
    groq_api_key: str = ""
    groq_transcribe_model: str = "whisper-large-v3-turbo"
    groq_base_url: str = "https://api.groq.com/openai/v1"

    # RAG semantic search. Local ONNX embeddings (no upload). bge-small
    # is 384-dim, ~90MB, fast on CPU. Chunk transcripts in rolling
    # windows — Whisper segments alone are too short to embed well.
    embed_model: str = "BAAI/bge-small-en-v1.5"
    embed_dim: int = 384
    chunk_window_seconds: float = 25.0
    chunk_stride_seconds: float = 25.0  # set < window for overlap

    # Langfuse tracing
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"

    # Candidate generation tuning knobs
    # Files at/under this duration are treated as Outplayed event clips;
    # longer files are full session recordings (probe showed a clean
    # 39s -> 932s gap, so 120s is a safe default).
    outplayed_clip_max_seconds: float = 120.0
    analyze_max_candidates: int = 15
    analyze_peak_threshold: float = 0.6
    analyze_window_padding: float = 4.0
    analyze_score_threshold: float = 0.5

    # Highlight clip windowing. For sources with an exact moment (Riot
    # kill), the cut is anchor - pre .. anchor + post. Wider = more
    # context/lead-up; tune to taste.
    highlight_pre_seconds: float = 7.5
    highlight_post_seconds: float = 7.5
    # Ceiling on any single highlight clip's length. Anchor windowing
    # unions with the ranker's suggested window (so rampages don't get
    # chopped mid-double-kill); this cap keeps a pathological ranker
    # cluster from producing a multi-minute clip. Well past a real
    # rampage/teamfight length.
    highlight_max_seconds: float = 120.0
    # Event-driven fight windows (spec-jhin-round): when a riot candidate
    # carries fight bounds, cut the whole fight. False restores the
    # per-event anchor window everywhere.
    fight_windows_enabled: bool = True

    # Per-event-type window overrides. Different events deserve different
    # pacing: a kill needs short pre + long post (milk the celebration),
    # a teamfight needs long pre + medium post (the buildup matters), a
    # baron needs medium pre + long post (objective + flex).
    #
    # Semantics by source:
    # - riot_api / anchor sources: anchor - pre .. anchor + post
    # - audio_peak / transcript / fallback sources: the LLM ranker's
    #   suggested window is EXTENDED by (pre, post) on each side. The
    #   ranker can still tighten; this restores breathing room.
    #
    # Falls back to (highlight_pre_seconds, highlight_post_seconds) for
    # event types not listed AND for anchor sources without event_type.
    # For fallback sources without event_type, no padding is applied
    # (preserves prior behavior).
    event_window_overrides: dict[str, tuple[float, float]] = Field(
        default_factory=lambda: {
            # Riot kill anchors — short pre, long post (milk celebration)
            "kill": (3.0, 8.0),
            "ace": (5.0, 12.0),
            "pentakill": (5.0, 12.0),
            "quadrakill": (4.0, 10.0),
            "teamfight": (8.0, 6.0),
            "baron": (4.0, 10.0),
            "dragon": (3.0, 7.0),
            # CV/KDA — emitted by candidates/cv_kda.py
            "death": (4.0, 4.0),  # short context both sides, less milking
            "assist": (3.0, 6.0),  # like a kill but lighter
            # audio_peak source (loud regions). Historical `funny_audio`
            # key kept as an alias for pre-2026-07 rows still in the DB.
            "audio_peak": (3.0, 6.0),
            "funny_audio": (3.0, 6.0),
            # transcript_keyword source — emits these two categories
            "hype_callout": (3.0, 6.0),
            "funny_callout": (3.0, 6.0),
            # Generic fallback (rarely used directly — most candidates carry
            # a specific event_type from their source)
            "clip": (5.0, 8.0),
        }
    )

    # Post-rank clustering: kept rankings whose windows overlap or sit
    # within this many seconds of each other are merged into one fused
    # clip before compile. Kills the "10 clips of the same teamfight"
    # problem. Set to 0 to disable.
    cluster_gap_seconds: float = 30.0

    # Narrative compile mode — splits the reel into three sections in
    # recording order: intro (warmup/greeting) → main (best plays) →
    # outro (post-game commentary/reflection). Each section pulls from
    # clips whose suggested_start falls inside its time window; within
    # the section, the top by hype_score are taken, then sorted by time.
    #
    # Recording-end is derived from the rankings' max suggested_end_seconds
    # (proxy for total duration — works because we only need to know
    # which clips are "near the end"). Intro is anchored to t=0.
    narrative_intro_seconds: float = 600.0  # first 10 min of recording
    narrative_outro_seconds: float = 600.0  # last 10 min of recording
    narrative_intro_max_clips: int = 2
    narrative_outro_max_clips: int = 1

    # Safety guards for the audio-peak path (long recordings).
    # Skip audio analysis on recordings longer than this (seconds).
    analyze_audio_max_seconds: float = 3600.0
    # Refuse to extract a WAV unless this much free disk remains (MB),
    # on top of the estimated WAV size — prevents filling the drive.
    min_free_disk_mb: int = 1024

    # LLM ranker call bounds.
    ranker_max_retries: int = 2
    ranker_timeout_seconds: float = 120.0

    # --- VLM (vision language model) taste layer -------------------------
    # A local VLM validates each cut and the whole compilation. Loop
    # mechanics + verdict schema are game-agnostic; per-game specifics
    # live in vlm/game_hints/<game>.md. Ships Ollama-only ($0); a paid
    # backend can be added via the same VLMBackend protocol later.
    vlm_enabled: bool = True
    # Backend selection. Default is `anthropic` because on typical dev
    # hardware (< 12 GB VRAM cards, no tensor cores) local Ollama can't
    # finish a Qwen3-VL 4b call inside a workable timeout — the GTX 1660
    # stress test on 2026-07-03 hit the 120s wall on every call. Hosted
    # Claude Haiku 4.5 vision runs each call in ~2-3s at ~$0.01/call
    # and keeps the user's GPU free for gaming. Flip to `ollama` to
    # opt back into local (12 GB+ VRAM strongly recommended).
    vlm_backend: str = "anthropic"
    vlm_max_clip_iter: int = 5
    vlm_max_comp_iter: int = 3
    vlm_frame_samples_clip: int = 8
    vlm_frame_samples_comp: int = 40
    # Ollama backend
    vlm_ollama_url: str = "http://localhost:11434"
    # Ollama model ladder — tried in order until one is reachable + pulled.
    # Setting either to empty string disables that tier.
    vlm_model_primary: str = "qwen3-vl:4b"
    vlm_model_fallback: str = "qwen3-vl:2b"
    # Anthropic backend. Haiku 4.5 is the default because a
    # verdict-check-with-frames call is a "classify what you see" task,
    # not a "reason deeply about it" task — cheaper model, same job.
    # Bump to `claude-sonnet-4-6` if the verdicts drift.
    vlm_anthropic_model: str = "claude-haiku-4-5"
    # Per-clip source analyzer — watches each pre-cut Outplayed / custom
    # clip end-to-end and returns a trim recommendation (buildup_start,
    # payoff_anchor, resolution_end). See vlm/clip_analyzer.py + the
    # editing rubric in vlm/game_hints/<game>.md.
    vlm_clip_analyzer_enabled: bool = True
    vlm_clip_analyzer_frames: int = 30
    # Sidecar `<clip>.analysis.json` — skips VLM cost on repeat compiles
    # unless the rubric PROMPT_VERSION changed.
    vlm_clip_analyzer_cache_enabled: bool = True
    # Confidence floor below which we IGNORE the analyzer's window and
    # fall back to the full clip (avoids acting on unsure verdicts).
    vlm_clip_analyzer_min_confidence: float = 0.5
    # Toggle in the outplayed + custom compile flows.
    shorts_use_clip_analyzer: bool = True
    # Killfeed OCR verifier — cross-checks the VLM analyzer's detected
    # kill moments against actual killfeed rows in the source clip.
    # When a moment's payoff_anchor has no matching killfeed appearance
    # for `player_name_<game>` within tolerance, the moment gets
    # DROPPED (VLM likely hallucinated). Anchors within tolerance get
    # SNAPPED to the actual kill time.
    #
    # Backend registry lives in candidates/killfeed.py::_OCR_BACKENDS.
    # tesseract is the current default (already installed for cv_kda).
    killfeed_verifier_enabled: bool = True
    killfeed_ocr_backend: str = "tesseract"
    # Fuzzy-match threshold (0-100) for player name against OCR output.
    # 70+ tolerates OCR noise like N00dlz / Noodl2 while rejecting
    # random enemy names.
    killfeed_name_match_threshold: int = 70
    # ± seconds around a VLM-called anchor to look for a killfeed row.
    # 2.5s covers Val's killfeed appearance delay (~500ms after the
    # kill sfx) plus some slack.
    killfeed_snap_tolerance_seconds: float = 2.5
    # Per-game player-name registry. Empty string disables verification
    # for that game (compile still ships; just no OCR pass).
    player_name_valorant: str = ""
    player_name_league: str = ""
    # Bounded per-call HTTP timeout for the VLM. Anthropic replies land
    # in 2-3s typically; Ollama can take much longer. 120s is a safety
    # net that trips on both.
    vlm_call_timeout_seconds: float = 120.0

    # --- Corrections memory (vlm/corrections.py) --------------------------
    # How many recent corrections are rendered into every VLM prompt and
    # folded into `effective_prompt_version` (the sidecar cache key).
    # Default raised 10 -> 12 with the expert-panel build (it replaced the
    # hard-coded prompts._CORRECTIONS_LIMIT = 10).
    corrections_top_k: int = 12
    # Where per-game `<game>_examples.jsonl` corrections are read and
    # written. None -> `<workspace_dir>/game_hints`. The package's
    # vlm/game_hints/ is only a read-only seed when the file is absent.
    game_hints_dir: Path | None = None
    # Where the Jev audit log (jev-<date>.jsonl) is written. None ->
    # `<workspace_dir>/decisions`.
    decisions_log_dir: Path | None = None

    # --- HP-bar reader (cv/hp_bar.py), shadow mode ------------------------
    # Both False: nothing is scanned. hp_reader_shadow=True: the scan runs and
    # logs trade/escape events to <workspace_dir>/hp_shadow/<asset_id>.json but
    # creates NO candidates. hp_reader_enabled=True: scan + candidates.
    hp_reader_shadow: bool = False
    hp_reader_enabled: bool = False
    hp_reader_step_s: float = 1.5

    # --- YouTube Shorts pipeline -----------------------------------------
    # `compile_shorts` reads the highlights folder, buckets clips by
    # narrative intent, and outputs 9:16 blur-fill shorts ready for
    # posting. Rule-based + deterministic: same asset + args -> same
    # output bytes. See docs/shorts.md (queued) or the plan file for
    # the full bucket rules.
    shorts_hype_threshold: float = 0.6
    # Soft cap on rendered short duration -- ffmpeg `-t` argument.
    # 60s was tuned for hype montages but chokes story shorts (a full
    # round is 90-120s, a Spike Rush match is 5-7min). Raised to 180s.
    # Per-call override via `max_duration_seconds` on the compile MCP
    # tool when a specific short needs longer.
    shorts_max_duration_seconds: float = 180.0
    shorts_min_duration_seconds: float = 15.0
    # Empty string = no default music. If set, path is used for montage
    # mode when the caller doesn't pass its own `music_path`.
    shorts_default_music_path: str = ""
    # VO mode: source game audio is ducked to this fraction of its
    # original volume so a dubbed voice-over sits cleanly on top.
    shorts_source_duck_volume: float = 0.20
    # Montage mode: background music mixes in at this fraction under
    # full-volume source. Static amix (no sidechain in MVP).
    shorts_montage_music_volume: float = 0.40
    # Adjacency window for the greedy montage grouper. Clips within a
    # bucket whose anchor times are within this many seconds get packed
    # into the same short.
    shorts_adjacency_seconds: float = 30.0
    # Hard cap on clips per single short (safety against a giant
    # cluster producing a 3-minute "short").
    shorts_max_clips_per_short: int = 5
    # Auto-fix loop: after a short renders, run the VLM whole-comp
    # review. When it reports actionable window fixes (extend_before /
    # extend_after / trim_start / trim_end), re-cut the source with
    # the adjusted window and re-render. Bounded by
    # `shorts_max_review_iter` so a stubborn VLM can't loop forever.
    # Adds one VLM call (~$0.02) + one re-render (~30s) per iteration.
    shorts_auto_fix_enabled: bool = True
    shorts_max_review_iter: int = 2
    # Alt whole-comp critic: instead of the sparse sampled-frames
    # `validate_compilation` loop, panel-pack the entire rendered
    # montage at 1 fps and run the `watch_montage` critic (see
    # vlm/watch_montage.py). Drops clips whose panels flag as
    # scoreboard / dead_air / own_death / teammate_kill_only /
    # boring_pacing, then re-renders. Cheaper (one call, ~$0.02) and
    # sees the whole video instead of 8 spot-check frames. Currently
    # opt-in on the custom-compile path only; leaves the legacy loop
    # in place for the other compile paths.
    shorts_watch_refine_enabled: bool = False
    shorts_watch_refine_max_iter: int = 5
    # Visual layout for shorts. `cropped_hud` (default) shrinks the
    # play area less than blur-fill by cropping to pure 9:16 from the
    # center + re-composites the League killfeed and minimap in the
    # top-right and bottom-right corners. `blur_fill` keeps the full
    # 16:9 frame in a thin center strip with blurred bars top/bottom
    # (safer for non-League content but harder to see the play).
    shorts_layout: str = "cropped_hud"
    # Zoom multiplier applied to the `cropped_hud` layout's center crop.
    # 1.0 = pure 9:16 (very tight, fills the whole vertical frame).
    # 1.2 = 20% wider crop of the source → more map / gameplay visible,
    # blurred letterbox above and below the main image inside the 720x1280
    # output. Higher = wider view, larger bars.
    shorts_zoom_out: float = 1.44
    # Cross-asset "best of" montage — sweeps every session folder for
    # a game and stitches the top multikill clips into one short.
    # `max_clips` caps the montage length; default window is `week`
    # (last 7 days) but `day` / `all` are supported too.
    shorts_cross_asset_max_clips: int = 5
    shorts_cross_asset_default_window: str = "week"
    # Beat-sync + beat-flash — opt-in per compile via a param, but the
    # defaults here set the "when enabled" behavior.
    shorts_beat_sync_enabled: bool = False
    shorts_beat_sync_tolerance_seconds: float = 0.5
    shorts_beat_flash_enabled: bool = False
    # `kills` = flash on each clip's payoff moment (default, tastefully rare).
    # `downbeats` = every 4th beat (~one per bar). `beats` = every beat
    # (hyperactive; use for high-energy EDM montages only).
    shorts_beat_flash_source: str = "kills"
    shorts_beat_flash_intensity: float = 0.2
    shorts_beat_flash_duration_seconds: float = 0.10

    # Per-clip edit aspect "9:16_hud" — after the effect, run the existing
    # cropped_hud_9x16 layout (LoL / Valorant) instead of a plain center
    # crop. Default off so legacy 16:9 / 9:16 paths stay unchanged; when
    # off, requests with aspect=9:16_hud get a 400.
    hud_aspect_enabled: bool = False

    # Montage title burn-in opt-out. When False (default), the title
    # overlay is ALWAYS burned from ~0.2s to ~2.5s, matching legacy
    # behavior. When True, the per-call `burn_title` parameter is
    # honored (default True), allowing callers to skip the title.
    montage_title_optional: bool = False

    # Caption fontsize scaling. When False (default), fontsize is used
    # as-is (legacy behavior). When True, fontsize scales relative to a
    # 1080px reference height and clamps to fit inside the frame with
    # margin, mirroring how zoom_scale_to_1080p normalizes output.
    caption_fontsize_scale_enabled: bool = False

    # Word-by-word ASS captions (caption_ass.py: "pop" and "karaoke" looks)
    # and animated text cards, rendered through libass. Both default off and
    # are not read by any render path yet; later PRs gate their wiring here.
    caption_ass_enabled: bool = False
    text_cards_enabled: bool = False

    # Shorts overlays on the 9:16_hud layout (POST /edit/short_overlays, MCP
    # short_overlays_clip). KDA bar: League's score strip, live-cropped and big at the
    # top centre (replaces the small top-right scoreline). Title banner: fixed text at
    # the top for the whole Short, chosen words in an emphasis colour. Both default off.
    shorts_kda_bar_enabled: bool = False
    shorts_title_banner_enabled: bool = False
    # Where the word-timed captions of short_overlays sit: "center" (vertical centre,
    # ~50% height), "band" (the caption band), "top", or a number 0..1.
    shorts_caption_position: str = "center"
    # Seconds the title banner stays up (the Shorts preset is 4). None = the whole clip.
    shorts_title_seconds: float | None = Field(None, gt=0)
    # Font file for the title banner only. Empty = the caption font.
    shorts_title_font_path: str = ""
    # Valorant callouts: one cap per Short (3 montage, 2 otherwise) and no overlap
    # with the title, captions or each other.
    shorts_callout_polish_enabled: bool = False

    # Valorant pipeline (valorant/, docs/valorant-pipeline.md). Every flag defaults off.
    # Calibrated profile: the measured [calibrated_regions] of profiles/valorant.toml
    # replace the guessed [regions].
    valorant_calibrated_profile_enabled: bool = False
    # Round storyboard + free ranker (valorant-understand), frozen to plays/<asset>.json.
    # A cloud pull also keeps the label's events under WORKSPACE/events/.
    valorant_storyboard_enabled: bool = False
    # short_overlays on Valorant: score strip (round score + K/D/A) instead of the
    # League KDA bar, situation banners and multi-kill pops.
    valorant_overlays_enabled: bool = False
    # short_overlays on Valorant: game + mic tracks only, system track never mixed in.
    valorant_comms_safe_audio_enabled: bool = False
    # Between OCR reads the strip's K/D/A ticks with the recorder's events.
    valorant_live_kda_enabled: bool = False
    # Final segment shows the match's final score; unknown scores hide the strip.
    valorant_final_score_fix_enabled: bool = False
    # SFX one-shots, ducked under the mic, in the comms-safe Valorant mix.
    valorant_sfx_enabled: bool = False
    # One command: register, transcribe, and render montage, story and funny Shorts.
    valorant_parity_enabled: bool = False
    # SFX files for that pipeline; empty or missing = skipped with a warning.
    valorant_parity_kaching_path: str = ""  # the original ka-ching; played at 1.3x
    valorant_parity_wow_path: str = ""
    # Empty = WHISPER_MODEL, falling back to a cached model.
    valorant_parity_whisper_model: str = ""
    # Optional title templates ({kills}, {round}); empty = from the top play.
    valorant_parity_montage_title: str = ""
    valorant_parity_story_title: str = ""
    valorant_parity_funny_title: str = ""
    # AI steps of the Valorant pipeline, each off by default.
    valorant_jev_enabled: bool = False  # Jev questions per ranked round
    # Jev's price for the spend ledger (docs/specs/spec-grokbot-team.md); output is free.
    typesafe_usd_per_mtok_in: float = 0.042
    # VLM trims anchored on Outplayed kill/clutch times; also shows the shipped
    # cut examples in valorant_examples.jsonl.
    valorant_clip_trims_enabled: bool = False
    valorant_ranker_note_enabled: bool = False  # Valorant note in the Claude ranker prompt
    valorant_montage_critic_enabled: bool = False  # watch_montage after the render
    # Weighted sum instead of the strict lexicographic Valorant order.
    valorant_weighted_ranker_enabled: bool = False
    valorant_rank_weights: Annotated[ValorantRankWeights, NoDecode] = Field(
        default_factory=ValorantRankWeights
    )

    # Clip intensity scorer (intensity.py). Raw weights; the score is
    # clamped to [0, 1] so they only need to be relative to each other.
    intensity_kill_weight: float = 0.15
    intensity_multi_kill_bonus: dict[int, float] = Field(
        default_factory=lambda: {2: 0.15, 3: 0.3, 4: 0.5, 5: 0.7}
    )
    intensity_vlm_weight: float = 0.2
    intensity_voice_weight: float = 0.1
    intensity_death_penalty: float = 0.1

    # Cloud VOD backups (storage.py, routers/cloud.py): Supabase Storage via
    # its S3-compatible API. Inert until endpoint + both keys are set. Hand-
    # picked VODs go to the outplayed bucket at their relative path.
    supabase_s3_endpoint: str = ""
    supabase_s3_region: str = "us-west-2"
    supabase_s3_access_key_id: str = ""
    supabase_s3_secret_access_key: str = ""
    storage_outplayed_bucket: str = "outplayed"
    storage_workspace_bucket: str = "workspace"
    # Finished cuts (the narrated export per video), one folder per stem:
    # docs/specs/spec-finished-archive.md. Written by `finished-publish` only.
    storage_finished_bucket: str = "finished"
    # Every stage of every video (`<stem>/<stage>/...`, one version per stage)
    # and the shared assets (sfx, outro music, overlays; `manifest.json`):
    # docs/specs/spec-every-stage-travels.md. `video-push` / `assets-push`.
    storage_videos_bucket: str = "videos"
    storage_assets_bucket: str = "assets"
    # story-join, the narration export and story-polish push their stage when
    # they finish; 0 = never (a CLI's `--no-publish` skips one run).
    video_auto_publish: bool = True
    # The narration export also writes the voice / game stems and the cue sheet.
    narration_stems: bool = True
    # The export then transcribes the takes into narration/transcript.json.
    narration_auto_transcribe: bool = True
    # Self-imposed budget across the managed buckets (Pro includes 100 GB); an
    # upload that would push the total past it is refused.
    storage_max_total_gb: float = 100.0

    # --- Explainer Shorts pipeline (explainer/, knowledge/quantum-noodle/) ---
    # Scripted physics/ML explainer Shorts. Default off; set EXPLAINER_ENABLED=true.
    # Uses Kokoro/Piper for TTS, Manim for equations, Blender (stub) for 3D.
    explainer_enabled: bool = False
    # Allow placeholder output when Manim/Kokoro/Piper/Blender are missing. Default
    # off; when off, missing tools raise an error. Set via --placeholder CLI flag.
    explainer_allow_placeholder: bool = False
    # Kokoro TTS voice (default, better quality than Piper). Requires kokoro-onnx.
    # am_adam is a natural American male voice good for educational content.
    explainer_tts_voice: str = "am_adam"
    # Base directory for relative Kokoro paths. Defaults to the repository root.
    # Non-editable installs must set EXPLAINER_BASE_DIR explicitly.
    explainer_base_dir: Path = Field(
        default=Path(__file__).resolve().parents[3],
        description=(
            "Base directory for relative Kokoro model and voice paths. "
            "Defaults to the repository root for editable installs. "
            "For non-editable installs, explainer_base_dir must be set "
            "(EXPLAINER_BASE_DIR) to the directory containing the voice files."
        ),
    )
    # Path to Kokoro model .onnx file (relative paths use explainer_base_dir).
    explainer_kokoro_model_path: Path | None = Path("voices/kokoro-v1.0.onnx")
    # Path to Kokoro voices.bin file (relative paths use explainer_base_dir).
    explainer_kokoro_voices_path: Path | None = Path("voices/voices-v1.0.bin")
    # Piper TTS model (fallback if Kokoro unavailable).
    explainer_tts_model: str = "en_US-lessac-medium"
    # Path to Piper model .onnx file (overrides model name lookup).
    explainer_tts_model_path: Path | None = None
    # Channel branding (configurable; the owner hasn't picked a name yet).
    explainer_channel_name: str = "Quantum Noodle"
    # URL-safe slug for output filenames (derived from channel_name if empty).
    explainer_channel_slug: str = "quantum-noodle"
    # Directory for vault notes (absolute or relative to repo root). The pipeline
    # reads its Markdown notes and records them in the manifest.
    explainer_vault_dir: str = "knowledge/quantum-noodle"

    @model_validator(mode="after")
    def _local_fonts(self):
        """A font path that does not exist here becomes this machine's equivalent."""
        from .fonts import resolve_or_keep

        self.caption_font_path = resolve_or_keep("regular", self.caption_font_path)
        self.caption_emoji_font_path = resolve_or_keep("emoji", self.caption_emoji_font_path)
        self.caption_impact_font_path = resolve_or_keep("impact", self.caption_impact_font_path)
        return self

    @field_validator("grokbot_queue_repo_dir", mode="before")
    @classmethod
    def _blank_repo_dir_is_none(cls, v):
        # An empty env var would otherwise become Path("."), the cwd repo.
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return v

    @model_validator(mode="before")
    @classmethod
    def _rank_weights_only_when_enabled(cls, data):
        if not isinstance(data, dict) or "valorant_rank_weights" not in data:
            return data
        import json

        from pydantic import ValidationError

        raw = data["valorant_rank_weights"]
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            weights = ValorantRankWeights.model_validate(parsed)
        except (ValueError, ValidationError) as exc:
            flag = data.get("valorant_weighted_ranker_enabled", False)
            enabled = (
                flag
                if isinstance(flag, bool)
                else str(flag).strip().lower() in {"1", "true", "t", "yes", "y", "on"}
            )
            if enabled:
                raise ValueError(f"invalid VALORANT_RANK_WEIGHTS: {exc}") from exc
            import logging

            logging.getLogger(__name__).warning(
                "invalid VALORANT_RANK_WEIGHTS ignored while the weighted ranker is off; "
                "using defaults"
            )
            weights = ValorantRankWeights()
        return {**data, "valorant_rank_weights": weights}

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


settings = Settings()  # type: ignore[call-arg]
