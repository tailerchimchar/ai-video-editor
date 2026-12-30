"""Cut 1 v10 (from v9): no Nexus vine boom, FAAAH instead of the death-2 vine boom (started 0.15 s early so its onset lands where the boom onset was), dog opacity 55%. Wet slaps not added (source not downloadable). v9 was: segment 4 extended 333.0 -> 339.5 so the Lucian death shows, his swear uncensored. v8 was: caption "all good, all good, he flashed", side-eye dog + vine boom right after the caption, music -0.45 dB, game +1.6 dB, ka-ching only on kills 1-5. v7 was:: more of his kills, Coconut Mall loud as the ambiance, game bed ~10 dB softer, shallow ducks,
death-2 caption word-timed by the repo's ASS caption code (PRs 53-55, CAPTION_ASS_ENABLED) from a transcript of a:2.
FILE times of the Yunara VOD. Mic = a:2 (also carries his clicks), game = a:1, never a:0.
Video+mix -> v6tmp/v7/base_v7.mp4 (filter script filter_v7.txt), then the music bed (video stream copied)."""
import sys, os, json, re, subprocess
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common7 as C
SRC = "/workspace/shorts-1207/src/League of Legends_11-27-2026_17-6-30-0.mp4"
OUT = os.path.dirname(HERE)
SLUG = "died-at-level-1-story-arc"
TAG = "v10"
S = lambda *a, **k: C.seg(SRC, *a, **k)
OOF = "cleared/uncleared/myinstants-roblox-oof-trim.wav"
KACHING = "cleared/uncleared/kaching.wav"
BOOM = "cleared/uncleared/myinstants-vine-boom.wav"
FAAAH = "cleared/uncleared/myinstants-faaah.wav"
WOW = "cleared/uncleared/hype/anime-wow-trim.wav"
FLASH_T = 1048.33   # Flash goes on cooldown on the HUD at 1048.40
KC = -2
SEGS = [
  # 1 FULL level-1 fight: enemies show at 33, engage at 34; death 1 at 53.13 (behind early)
  S(31.5, 54.1, game=0, mic=0, sfx=[(OOF, 53.2, -4)]),
  # 2 kill 1: Lucian 160.95 (the catch-up starts)
  S(152.5, 162.5, game=0, mic=0, sfx=[(KACHING, 161.0, KC)]),
  # 3 NEW kill 2: 194.57, the follow-up chase in his jungle (3.6s lead-in)
  S(191.0, 196.0, game=0, mic=0, sfx=[(KACHING, 194.6, KC)]),
  # 4 NEW kill 3: 331.31, bot-lane 2v2 he starts (fight from ~326)
  S(326.5, 339.5, game=0, mic=0, sfx=[(KACHING, 331.35, KC)]),   # v9: +6.5 s so the Lucian death (Lulu kill, his assist, 338.20) and its "Enemy slain" banner are visible, ~1.3 s beat after
  # 5 kills 4+5: mid game double 957.59 / 958.56, ka-ching on both
  S(952.0, 959.7, game=0, mic=0, sfx=[(KACHING, 957.62, KC), (KACHING, 958.58, KC)]),
  # 6 death 2 (987.58), one continuous segment; vine boom; his line word-timed by the ASS caption (post-concat burn-in)
  S(984.5, 992.05, game=0, mic=0, duck=[(983.6, 987.8)], sfx=[(FAAAH, 987.47, -8), (BOOM, 991.76, -8)]),   # v8: 2nd boom at cut 59.06, when the caption ends and the dog pops in (4.1 s after the death boom)   # ends before the in-game scoreboard flicker at ~992.1-992.4
  # 7 kills 6+7: the reaction-time Flash (anime wow), ka-ching on 1052.68
  S(1044.0, 1053.5, game=0, mic=0, sfx=[(WOW, FLASH_T, -6)]),   # v8: no ka-ching on kills 6-12
  # 8 "chunked": starts before the big hit at 1200.5
  S(1198.5, 1205.0, game=0, mic=0),   # v9: bleep + mic mute on his swear (source 1203.45-1204.0) removed
  # 9 kills 8+9: Infernal dragon double 1231.64 / 1236.93 (teammate voice window kept muted as in v4)
  S(1227.0, 1237.4, game=0, mic=0, duck=[(1225.0, 1242.6)]),
  # 10 kills 10+11: double 1422.90 / 1424.20, teammate audio left in
  S(1418.3, 1425.3, game=0, mic=0),
  # 11 kill 12: 1495.74 dive
  S(1492.5, 1496.8, game=0, mic=0),
  # 12 his own call to end
  S(1501.8, 1503.6, game=0, mic=0),
  # 13 scoreboard, 14 Nexus with vine boom
  S(1540.4, 1542.6, layout="full", F=0.66, game=0, mic=0, duck=[(1528.0, 1545.0)]),
  S(1542.6, 1544.4, game=0, mic=0, duck=[(1528.0, 1545.0)]),   # v10: Nexus vine boom removed
]
DEATH2_SEG = 5
CAPTION_JSON = os.path.join(HERE, "v6tmp", TAG, "caption_v10.json")   # written by make_caption_ass.py (repo caption code)
MUSIC = "/workspace/next-video/sfx-cleared/uncleared/music/coconut-mall.wav"
MSTART = 0.45
MUS_GAIN = float(os.environ.get("MUS_GAIN", "-5.45"))   # v7 -5 dB, ~5% lower
GAME_TARGET = -34.9  # v7 -36.5, ~20% louder (+1.6 dB)   # v6b: -22; after the final gains the game bed lands ~10 dB under v6b
MIC_TARGET = -18.0
TARGET_BASE = -15.0
TARGET = float(os.environ.get("V7_TARGET", "-14.2"))   # pre-limiter target for the music stage
SPEECH_DB = -38.0     # 200 ms mic RMS above this = his speech window
UNDER_DB = 9.0        # music sits this far under his mic in speech windows (target 6-10)
MAX_DUCK_DB = 10.0     # never duck deeper than this (v6: sidechain ratio 6, 20-30 dB under loud lines)
DIP = 0.75            # v6: 0.5 under each SFX

DOG = "/workspace/assets/stickers/side_eye_dog.png"
DOG_T0, DOG_T1, DOG_ALPHA, DOG_W = 65.56, 66.96, 0.55, 860   # 1.4 s, 40% opacity, right after the caption ends (59.06)
DOG_Y = 1180 - 276                                          # centred on the caption band (caption centre ~1180 px)
def dog_vf(cap_vf):
    """caption (libass) then the side-eye dog sticker via the movie source, alpha DOG_ALPHA, shown DOG_T0-DOG_T1."""
    return (f"{cap_vf},format=yuv420p[capv];"
            f"movie='{DOG}',scale={DOG_W}:-2,format=rgba,colorchannelmixer=aa={DOG_ALPHA}[dog];"
            f"[capv][dog]overlay=x=(W-w)/2:y={DOG_Y}:enable='between(t,{DOG_T0},{DOG_T1})':eof_action=repeat,format=yuv420p")

def cut_start(i):
    return sum(C.sdur(s) for s in SEGS[:i])

def stems(tmp, gains):
    inp, n = C.inputs(SEGS)
    for which in ("mic", "game"):
        fc = C.audio_graph(SEGS, gains, n, which, sfx=False)
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + inp + ["-filter_complex", fc, "-map", "[o]", "-ar", "48000", "-ac", "2", os.path.join(tmp, which + ".wav")], check=True)

def music_ducked(tmp, fade_tail=1.8):
    """Music bed: fades + shallow dips under each SFX (DIP), then a 'just enough' duck under his mic:
    in his speech windows the music is pulled down only as far as needed to sit UNDER_DB below the mic
    (never more than MAX_DUCK_DB), with 40 ms attack / 400 ms release. Loud lines barely move it."""
    ev, total = C.sfx_events(SEGS)
    dips = []
    for e in ev:
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", C.sfx_path(e[0])], capture_output=True, text=True).stdout)
        dips.append((max(0, e[1] - 0.05), e[1] + min(d, 2.0)))
    dip = "1"
    for a, b in dips:
        dip = f"({dip})*if(between(t,{a:.3f},{b:.3f}),{DIP},1)"
    fs = total - fade_tail
    fcm = (f"[0:a]atrim=start={MSTART}:duration={total:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={MUS_GAIN}dB,"
           f"afade=t=in:st=0:d=1.0,afade=t=out:st={fs:.3f}:d={fade_tail:.3f},volume='{dip}':eval=frame,apad,atrim=0:{total:.3f}[m]")
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", MUSIC, "-filter_complex", fcm, "-map", "[m]", "-f", "f32le", "-ar", "48000", "-ac", "2", "-"], capture_output=True, check=True).stdout
    mus = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    mic = np.frombuffer(subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", os.path.join(tmp, "mic.wav"), "-f", "f32le", "-ar", "48000", "-ac", "1", "-"], capture_output=True, check=True).stdout, np.float32)
    n = min(len(mus), len(mic)); B = 480   # 10 ms
    nb = n // B
    lv = lambda x: 10 * np.log10((x[:nb * B].reshape(nb, B) ** 2).mean(1) + 1e-12)
    # 200 ms RMS windows so single clicks do not count as speech
    k = np.ones(20) / 20
    base_g = json.load(open(os.path.join(tmp, "gains.json"))).get("base_gain", 0.0)   # the mic stem gets this gain in the base mix; music does not
    mic_db = 10 * np.log10(np.convolve(10 ** (lv(mic) / 10), k, "same") + 1e-12) + base_g
    mus_db = 10 * np.log10(np.convolve(10 ** (lv(mus.mean(1)) / 10), k, "same") + 1e-12)
    speech = mic_db - base_g > SPEECH_DB
    want = np.where(speech, np.clip((mic_db - UNDER_DB) - mus_db, -MAX_DUCK_DB, 0.0), 0.0)
    g = np.zeros(nb); cur = 0.0
    att, rel = 1 - np.exp(-1 / 4.0), 1 - np.exp(-1 / 40.0)   # 40 ms / 400 ms in 10 ms steps
    for i in range(nb):
        cur += (want[i] - cur) * (att if want[i] < cur else rel); g[i] = cur
    gs = np.repeat(10 ** (g / 20), B)
    gs = np.concatenate([gs, np.full(len(mus) - len(gs), gs[-1] if len(gs) else 1.0)])
    out = (mus * gs[:, None]).astype(np.float32)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "-", os.path.join(tmp, "music_ducked.wav")], input=out.tobytes(), check=True)
    json.dump({"duck_db_min": float(g.min()), "speech_frac": float(speech.mean())}, open(os.path.join(tmp, "duck_stats.json"), "w"))
    return dips

def gains_for():
    g = {"game": 0.0, "mic": 0.0}
    gi = C.lufs(SEGS, g, "game"); mi = C.lufs(SEGS, g, "mic")
    return {"game": max(-20, min(30, GAME_TARGET - gi)), "mic": max(-20, min(40, MIC_TARGET - mi))}

def add_music(base, final, tmp):
    dips = music_ducked(tmp)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", base, "-i", os.path.join(tmp, "music_ducked.wav"), "-filter_complex",
                    "[0:a][1:a]amix=inputs=2:duration=first:normalize=0[a]", "-map", "[a]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le", os.path.join(tmp, "mix.wav")], check=True)
    e = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", os.path.join(tmp, "mix.wav"), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
    I = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", e)[-1]); G = TARGET - I
    print("mix I", I, "gain", round(G, 2), "dips", dips)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", base, "-i", os.path.join(tmp, "mix.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-af", f"volume={G:.2f}dB,aresample=192000,alimiter=limit=0.72:attack=2:release=40:level=false,aresample=48000",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k", "-movflags", "+faststart", final], check=True)
    return G

if __name__ == "__main__":
    tmp = os.path.join(HERE, "v6tmp", TAG); os.makedirs(tmp, exist_ok=True)
    base = os.path.join(tmp, f"base_{TAG}.mp4"); final = f"{OUT}/{SLUG}-{TAG}.mp4"
    gfile = os.path.join(tmp, "gains.json")
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what == "offsets":
        print(json.dumps({"death2_cut_start": cut_start(DEATH2_SEG), "death2_src_start": SEGS[DEATH2_SEG]["ss"], "total": C.sfx_events(SEGS)[1]}))
    if what == "tune":   # audio only: stems + ducked music for level checks
        g = gains_for(); json.dump(g, open(gfile, "w")); print("gains", g)
        stems(tmp, g); music_ducked(tmp)
    if what in ("build", "all"):
        cap = json.load(open(CAPTION_JSON))
        r = C.build(SEGS, base, game_target=GAME_TARGET, mic_target=MIC_TARGET, target_i=TARGET_BASE, script=f"filter_{TAG}.txt", post_vf=dog_vf(cap["vf"]))
        json.dump({**r["gains"], "base_gain": r["final_gain_db"]}, open(gfile, "w")); print(json.dumps(r))
        stems(tmp, r["gains"])
    if what in ("music", "all"):
        add_music(base, final, tmp); print(json.dumps(C.report(final)))
