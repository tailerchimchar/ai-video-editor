"""v12 TikTok (from v11-tiktok): the side-eye dog no longer runs into segment 7. DOG_T1 66.96 -> 65.85, so the dog's last frame is
frame 1975 (65.8333 s), the last frame of segment 6. Everything else as v11-tiktok. Two-stage build (base, then overlays + v10 audio copy).
Usage: build_v12_tiktok.py base | (no args = final render)"""
"""v11 TikTok (from v10-tiktok), Noodlz's 3 fixes:
1. side-eye dog at 75% opacity (DOG_ALPHA 0.75; v10 had 0.55) - the v10 video is rebuilt from the VOD on v10's exact
   segment timeline with build_v10/common7, so the dog is drawn once at the new opacity;
2. the small top-right scoreline that common7.layout overlays (scoreline, default on) is switched off on every segment,
   so only the big top-centre KDA bar shows;
3. centre caption "COMING DOWN" dropped (captions_v12tiktok.ass keeps "FUCK, I'M CHUNKED" and "YOU CAN PRESS YOUR END HERE").
Audio: v10's audio stream copied (-c:a copy). One full render.
Usage: build_v11_tiktok.py [test T] -> PNG still at cut time T (video only, not a full render)."""
import json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_v10 as V
C = V.C
from ai_video_editor.config import settings
from ai_video_editor.kda_bar import kda_bar_graph
from ai_video_editor.short_overlays_wire import check_short_overlays, title_banner, title_chain
from ai_video_editor.title_banner import TitleSpec

OUTDIR = V.OUT
TMP = os.path.join(HERE, "v6tmp", "v12tiktok"); os.makedirs(TMP, exist_ok=True)
V10 = os.path.join(OUTDIR, "died-at-level-1-story-arc-v10.mp4")
FINAL = os.path.join(OUTDIR, "died-at-level-1-story-arc-v12-tiktok.mp4")
W, H = 1080, 1920
DUR = 109.366667
DOG_ALPHA = 0.75

SEGS = [dict(s) for s in V.SEGS]
for s in SEGS:
    s["scoreline"] = False          # fix 2: no small top-right scoreline
V.DOG_ALPHA = DOG_ALPHA             # fix 1
V.DOG_T1 = 65.85                    # v12: dog ends on the last frame of segment 6 (frame 1975, 65.8333 s); segment 7 starts at frame 1976 (65.8667 s)
cap10 = json.load(open(V.CAPTION_JSON))
post_vf = V.dog_vf(cap10["vf"])     # v10's burned-in death-2 caption + dog (now 75%)
assert f"aa={DOG_ALPHA}" in post_vf
assert "between(t,65.56,65.85)" in post_vf

inp, n = C.inputs(SEGS)             # inputs 0..n-1: the VOD segments, as in build_v10
fc = "".join(C.vseg(i, s) for i, s in enumerate(SEGS))
fc += "".join(f"[v{i}]" for i in range(len(SEGS))) + f"concat=n={len(SEGS)}:v=1:a=0[vc0];[vc0]{post_vf}[base0];"
assert "ss0_" not in fc and "overlay=W-w-24" not in fc

# KDA bar source: the same segment inputs, assembled on the cut timeline
n = len(SEGS)
fc += f"[1:v]split={n}" + "".join(f"[k{i}]" for i in range(n)) + ";"
fc += "".join(f"[k{i}]trim=start={s['ss']}:end={s['to']},setpts=PTS-STARTPTS,fps=30[ks{i}];" for i, s in enumerate(SEGS))
fc += "".join(f"[ks{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[kdasrc];"

check_short_overlays(kda_bar=True, title=TitleSpec("x"), game="league",
                     kda_enabled=settings.shorts_kda_bar_enabled, title_enabled=settings.shorts_title_banner_enabled)
spec = TitleSpec("nerf yunara lulu? nerf ME \U0001f60e", emphasize={"yunara": "#D81B60", "ME": "gold"})
ass_vf, slot = title_banner(spec, duration=DUR, out_path=os.path.join(TMP, "tiktok.mp4"), kda_bar=True, play_w=W, play_h=H)
print("emoji slot", slot)
cap = json.load(open(os.path.join(TMP, "captions_v12tiktok.json")))
STAGE_A = fc[:fc.index("[base0];") + len("[base0];")] + "[base0]format=yuv420p[out]"
n = len(SEGS)
fc = "[0:v]null[base];"
fc += f"[1:v]split={n}" + "".join(f"[k{i}]" for i in range(n)) + ";"
fc += "".join(f"[k{i}]trim=start={s['ss']}:end={s['to']},setpts=PTS-STARTPTS,fps=30[ks{i}];" for i, s in enumerate(SEGS))
fc += "".join(f"[ks{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[kdasrc];"
fc += kda_bar_graph("kdasrc", "base", "k1", play_w=W, play_h=H) + ";"
fc += f"[k1]{cap['vf']}[c1];"
fc += f"[c1]{title_chain(ass_vf, slot, out='tfin')};[tfin]format=yuv420p[out]"
open(os.path.join(HERE, "filter_v12_tiktok.txt"), "w").write(fc)

BASE = os.path.join(TMP, "base_v12.mp4")
open(os.path.join(HERE, "filter_v12_tiktok.txt"), "w").write("# stage A (intermediate base)\n" + STAGE_A + "\n# stage B (final overlay render)\n" + fc + "\n")

if len(sys.argv) > 2 and sys.argv[1] == "test":
    t = float(sys.argv[2]); out = os.path.join(OUTDIR, "v12tiktok", f"test_{t}.png")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", BASE, "-i", V.SRC, "-filter_complex", fc.replace("[1:v]", "[1:v]"),
                    "-map", "[out]", "-ss", str(t), "-frames:v", "1", out], check=True)
    print(out)
elif len(sys.argv) > 1 and sys.argv[1] == "base":
    assert not os.path.exists(BASE), "refusing to overwrite"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-threads", "6"] + inp + ["-filter_complex", STAGE_A,
                    "-map", "[out]", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "12", "-pix_fmt", "yuv420p", "-r", "30", BASE], check=True)
    print(json.dumps(C.report(BASE)))
else:
    assert not os.path.exists(FINAL), "refusing to overwrite"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", BASE, "-i", V.SRC, "-i", V10, "-filter_complex", fc,
                    "-map", "[out]", "-map", "2:a:0", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                    "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "copy", "-movflags", "+faststart", FINAL], check=True)
    print(json.dumps(C.report(FINAL)))
