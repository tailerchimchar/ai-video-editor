# Valorant profile calibration

The `[calibrated_regions.*]` of `profiles/valorant.toml` were measured on one
recording: Lotus, 2026-12-22, 1280x720 at 60 fps, default HUD scale. Frames were
pulled with ffmpeg, boxes were measured in pixels and converted to fractions, and
each box was checked by cropping it out of the frame. No frames are committed.

| Region | Frame (file time) |
|---|---|
| `minimap`, `scoreboard`, `round_score` | 4:19.0, 50:50.0 |
| `killfeed` | 4:27.0 |
| `player_hud`, `agent_card`, `health`, `abilities`, `ult_orbs`, `ammo`, `money_display` | 4:19.0 |
| `kill_banner` | 4:19.0 |
| `spike_indicator`, `tab_overlay` | 22:50.0 |
| `spike_status`, `spike_held` | 8:27.0 |
| `round_banner` | 8:26.2 (CLUTCH), 31:53.0 (WON), 0:20.0 (BUY PHASE) |
| `match_banner` | 51:00.5 (VICTORY) |
| `ocr_score_*`, `ocr_tab_*` | 1 fps over the whole recording |
| `ocr_final_*` | 51:01.5 (VICTORY) |

The `ocr_tab_kills`, `_deaths` and `_assists` boxes sit on the first Tab row and move
down with the owner's outlined row, found inside `ocr_tab_rows`.

Limits: one map, one HUD scale, one resolution. The minimap box fits Lotus. The
recording had the FPS and shooting-error graphs on, which overlap the lower kill
feed rows. `agent_card` repeats `player_hud` because this HUD has no bottom-left
agent card.
