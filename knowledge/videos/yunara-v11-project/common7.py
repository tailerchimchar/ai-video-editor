"""common7: copy of common6 plus an optional post-concat video filter (used for the libass caption burn-in); common6: copy of common2 for story arc v6 (caption box optional, per-version filter script name). Shared direct-ffmpeg short builder (2026-12-14 format tests). No pipeline imports, no .env.
OBS VODs: a:0 = everything (NEVER used), a:1 = game audio AND teammate voice chat (muted/ducked per window),
a:2 = Noodlz mic. Geometry: pipeline cropped_hud_9x16 look scaled x1.5 to 1080x1920 (zoom F; smaller F = tighter punch-in).
Loudness: each stream gets a fixed static gain to a target, the mix gets ONE fixed gain to TARGET_I, then alimiter (no loudnorm).
"""
import subprocess, json, os, re
from PIL import ImageFont

W, H = 1080, 1920
HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "bcb.ttf")
SFXDIR = "/workspace/editor-run2-logs/workspace/sfx"
CLEARED = "/workspace/next-video/sfx-cleared"
def sfx_path(name):
    return os.path.join(CLEARED, name[len("cleared/"):]) if name.startswith("cleared/") else os.path.join(SFXDIR, name)
TARGET_I = -14.5
LIMIT = 0.74  # about -2.6 dBFS (AAC encode adds overshoot)

def esc(t):
    return t.replace("\\", "").replace(":", "\\:").replace("'", "\u2019").replace("%", "\\%")

def fit(text, size, maxw=980):
    f = ImageFont.truetype(FONT, size)
    while size > 24 and f.getlength(text) > maxw:
        size -= 2; f = ImageFont.truetype(FONT, size)
    return size

def dt(text, y, size=56, start=None, end=None, color="white", x=None, bw=4, box=True):
    out = []
    for i, line in enumerate(text.split("|")):
        sz = fit(line, size) if x is None else size
        en = ""
        if start is not None or end is not None:
            en = f":enable='between(t,{start if start is not None else 0},{end if end is not None else 9999})'"
        xx = "(w-text_w)/2" if x is None else str(x)
        out.append(f"drawtext=fontfile='{FONT}':text='{esc(line)}':x={xx}:y={y + i * int(size * 1.3)}:"
                   f"fontsize={sz}:fontcolor={color}:borderw={bw}:bordercolor=black" + (":box=1:boxcolor=black@0.45:boxborderw=12" if box else "") + f"{en}")
    return out

def sdur(s):
    return s["dur"] if s.get("still") is not None else (s["to"] - s["ss"]) / s.get("speed", 1.0)

def layout(tag, src, lay, F, cx, scoreline, out):
    bg = (f"{src}split=3[m{tag}][b{tag}][s{tag}];"
          f"[b{tag}]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},boxblur=luma_radius=37:luma_power=2,setsar=1[bg{tag}];")
    if lay == "hud":
        cw = f"ih*9/16*{F:.4f}"
        sl_y = max(4, round(640 * (1 - 1 / F) - 82 - 4))
        g = (bg + f"[m{tag}]crop={cw}:ih:max(0\\,min(iw-{cw}\\,iw*{cx}-{cw}/2)):0,scale={W}:-2:flags=lanczos,setsar=1[f{tag}];"
             f"[bg{tag}][f{tag}]overlay=(W-w)/2:(H-h)/2[c{tag}];")
        if scoreline:
            g += (f"[s{tag}]crop=iw*0.22:ih*0.10:iw*0.78:ih*0.005,scale=480:-1:flags=lanczos,setsar=1[ss{tag}];"
                  f"[c{tag}][ss{tag}]overlay=W-w-24:{round(sl_y*1.5)}{out};")
        else:
            g += f"[s{tag}]nullsink;[c{tag}]null{out};"
    else:  # full: wide 16:9 slice over blurred fill
        fw = F
        g = (bg + f"[m{tag}]crop=iw*{fw}:ih:iw*{cx}-iw*{fw}/2:0,scale={W}:-2:flags=lanczos,setsar=1[f{tag}];"
             f"[bg{tag}][f{tag}]overlay=(W-w)/2:(H-h)/2{out};[s{tag}]nullsink;")
    return g

def pane(tag, src, out, h=960):
    return (f"{src}split=2[pa{tag}][pb{tag}];[pa{tag}]crop=iw*0.63:ih:iw*0.185:0,scale={W}:{h}:flags=lanczos,setsar=1[pc{tag}];"
            f"[pb{tag}]crop=iw*0.22:ih*0.10:iw*0.78:ih*0.005,scale=760:-1:flags=lanczos,setsar=1[ps{tag}];"
            f"[pc{tag}][ps{tag}]overlay=(W-w)/2:H-h{out};")

def vseg_split(i, s):
    d = sdur(s)
    g = pane(f"{i}t", f"[{s['vi']}:v]trim=start=0:end={d},setpts=PTS-STARTPTS,fps=30,", f"[top{i}]")
    g = g.replace(f"[{s['vi']}:v]trim", f"[{s['vi']}:v]trim", 1)
    g += f"[{s['vi2']}:v]trim=end_frame=1,tpad=stop={int(round(d*60))-1}:stop_mode=clone,fps=30,setpts=PTS-STARTPTS[bs{i}];"
    g += pane(f"{i}b", f"[bs{i}]", f"[bot{i}]")
    g += f"[top{i}][bot{i}]vstack=inputs=2[cc{i}];"
    chain = ",".join(sum((dt(*c[:5], **(c[5] if len(c) > 5 else {})) for c in s.get("caps", [])), [])) or "null"
    return g + f"[cc{i}]{chain},fps=30,format=yuv420p[v{i}];"

def vseg(i, s):
    if s.get("layout") == "split":
        return vseg_split(i, s)
    vi = s["vi"]; sp = s.get("speed", 1.0); lay = s.get("layout", "hud")
    sc = s.get("scoreline", True)
    if s.get("still") is not None:
        pre = f"[{vi}:v]trim=end_frame=1,tpad=stop={int(round(s['dur']*60))-1}:stop_mode=clone,fps=30,setpts=PTS-STARTPTS[st{i}];"
        g = pre + layout(f"{i}_0", f"[st{i}]", lay, s.get("zoom", 1.44), s.get("cx", 0.5), sc, f"[pv{i}_0]")
        pieces = 1
    else:
        pcs = s.get("pieces") or [(0, s["to"] - s["ss"], s.get("zoom", 1.44), s.get("cx", 0.5))]
        pieces = len(pcs)
        g = f"[{vi}:v]split={pieces}" + "".join(f"[r{i}_{k}]" for k in range(pieces)) + ";" if pieces > 1 else f"[{vi}:v]null[r{i}_0];"
        for k, (a, b, F, cx) in enumerate(pcs):
            g += f"[r{i}_{k}]trim=start={a}:end={b},setpts=(PTS-STARTPTS)/{sp}[t{i}_{k}];"
            g += layout(f"{i}_{k}", f"[t{i}_{k}]", lay, F, cx, sc, f"[pv{i}_{k}]")
    if pieces > 1:
        g += "".join(f"[pv{i}_{k}]" for k in range(pieces)) + f"concat=n={pieces}:v=1:a=0[cc{i}];"
    else:
        g += f"[pv{i}_0]null[cc{i}];"
    chain = [s["vf"]] if s.get("vf") else []
    chain += list(sum((dt(*c[:5], **(c[5] if len(c) > 5 else {})) for c in s.get("caps", [])), []))
    # KDA counters: kda=[(file_t, deaths, kills), ...] sorted; shown top-left, valid until the next change
    kd = s.get("kda")
    if kd:
        t0 = s["ss"]
        for n, (ft, d, k) in enumerate(kd):
            a = max(0.0, (ft - t0) / sp)
            b = ((kd[n + 1][0] - t0) / sp) if n + 1 < len(kd) else 9999
            if n == 0: a = 0.0
            chain += dt(f"DEATHS: {d}", 150, 46, round(a, 3), round(b, 3), "#ff5a5a", x=28, bw=3)
            chain += dt(f"KILLS: {k}", 150 + 62, 46, round(a, 3), round(b, 3), "#ffd54a", x=28, bw=3)
    chain = ",".join(chain) or "null"
    return g + f"[cc{i}]{chain},fps=30,format=yuv420p[v{i}];"

def win_expr(wins, edge=0.04):
    """gain expression: 1 outside windows, 0 inside, with short linear ramps"""
    if not wins: return None
    terms = [f"min(1,max(0,min((t-{a:.3f})/{edge},({b:.3f}-t)/{edge})))" for a, b in wins]
    return "1-min(1,(" + "+".join(terms) + "))"

def achain(i, s, which, gain_db=0.0):
    """one stream of one segment, exactly sdur seconds, label-less (returns a filter 'body' starting at an input pad)"""
    d = sdur(s); fa = 0.03
    silent = f"anullsrc=r=48000:cl=stereo,atrim=0:{d:.3f}"
    if s.get("still") is not None or s.get("speed", 1.0) != 1.0:
        return silent
    a0 = s.get("ass", s["ss"])
    if which == "game":
        if s.get("game") is None: return silent
        idx, vol, wins = 1, s["game"] + gain_db, s.get("duck", [])
        extra = ""
    else:
        if s.get("mic") is None: return silent
        idx, vol, wins = 2, s["mic"] + gain_db, s.get("bleep", []) + s.get("mduck", [])
        extra = ",highpass=f=90"
    rel = [(a - a0, b - a0) for a, b in wins]
    ex = win_expr(rel)
    vf = f",volume='{ex}':eval=frame" if ex else ""
    return (f"[{s['ai']}:a:{idx}]aresample=48000,aformat=channel_layouts=stereo{extra},volume={vol:.2f}dB{vf},"
            f"afade=t=in:st=0:d={fa},afade=t=out:st={d-fa:.3f}:d={fa},apad,atrim=0:{d:.3f}")

def bleep_src(s):
    d = sdur(s)
    wins = [(a - s.get("ass", s["ss"]), b - s.get("ass", s["ss"])) for a, b in s.get("bleep", [])]
    if not wins: return None
    cond = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in wins)
    return f"sine=f=1000:r=48000:d={d:.3f},aformat=channel_layouts=stereo,volume='0.8*min(1,{cond})':eval=frame"

def inputs(segs):
    args = []; n = 0
    for s in segs:
        if s.get("still") is not None:
            args += ["-ss", f"{s['still']}", "-t", "0.2", "-i", s["src"]]; s["vi"] = s["ai"] = n; n += 1
        else:
            args += ["-ss", f"{s['ss']}", "-to", f"{s['to']}", "-i", s["src"]]; s["vi"] = n; n += 1
            if s.get("ss2") is not None:
                args += ["-ss", f"{s['ss2']}", "-t", "0.2", "-i", s["src"]]; s["vi2"] = n; n += 1
            if s.get("ass") is not None:
                dd = s["to"] - s["ss"]
                args += ["-ss", f"{s['ass']}", "-to", f"{s['ass']+dd}", "-i", s["src"]]; s["ai"] = n; n += 1
            else:
                s["ai"] = s["vi"]
    return args, n

def sfx_events(segs):
    t = 0.0; ev = []
    for s in segs:
        for e in s.get("sfx", []):
            ev.append((e[0], t + e[1], e[2]) + ((e[3],) if len(e) > 3 else ()))
        t += sdur(s)
    return ev, t

def audio_graph(segs, gains, nin, which, sfx=True, tail=""):
    """returns filter_complex ending in [o] for 'game' | 'mic' | 'mix'. In 'mix', SFX go through a sidechain compressor keyed by his mic (they duck under his lines)."""
    ev, total = sfx_events(segs)
    use_sfx = bool(sfx and which == "mix" and ev)
    fc = ""
    for i, s in enumerate(segs):
        if which in ("game", "mix"): fc += achain(i, s, "game", gains["game"]) + f"[g{i}];"
        if which in ("mic", "mix"):
            fc += achain(i, s, "mic", gains["mic"]) + f"[m{i}];"
            b = bleep_src(s) if which == "mix" else None
            if b:
                fc += b + f"[bl{i}];[m{i}][bl{i}]amix=inputs=2:duration=first:normalize=0[m{i}b];"
        mm = f"[m{i}b]" if (which == "mix" and bleep_src(s)) else f"[m{i}]"
        if which == "game": fc += f"[g{i}]anull[x{i}];"
        elif which == "mic": fc += f"[m{i}]anull[x{i}];"
        elif use_sfx: fc += f"{mm}asplit=2[mx{i}][mk{i}];[g{i}][mx{i}]amix=inputs=2:duration=first:normalize=0[x{i}];"
        else: fc += f"[g{i}]{mm}amix=inputs=2:duration=first:normalize=0[x{i}];"
    n = len(segs)
    fc += "".join(f"[x{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[ac];"
    last = "[ac]"
    if use_sfx:
        labs = []
        for k, e in enumerate(ev):
            name, t, g = e[:3]
            cut = f",atrim=0:{e[3]},afade=t=out:st={max(0.0, e[3]-0.25):.3f}:d=0.25" if len(e) > 3 else ""
            ms = max(0, int(t * 1000))
            fc += f"[{nin+k}:a]aresample=48000,aformat=channel_layouts=stereo{cut},volume={g}dB,adelay={ms}|{ms},apad,atrim=0:{total:.3f}[sx{k}];"
            labs.append(f"[sx{k}]")
        fc += "".join(f"[mk{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[key];"
        fc += ("".join(labs) + f"amix=inputs={len(labs)}:duration=longest:normalize=0,atrim=0:{total:.3f}[bus];") if len(labs) > 1 else f"{labs[0]}anull[bus];"
        fc += "[bus][key]sidechaincompress=threshold=0.015:ratio=10:attack=5:release=300:makeup=1:level_sc=1[sfxd];"
        fc += "[ac][sfxd]amix=inputs=2:duration=first:normalize=0[acm];"
        last = "[acm]"
    fc += f"{last}{tail or 'anull'}[o]"
    return fc

def sfx_inputs(segs):
    ev, _ = sfx_events(segs)
    a = []
    for e in ev: a += ["-i", sfx_path(e[0])]
    return a

def _run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode: raise SystemExit(p.stderr[-3500:])
    return p.stderr

def lufs(segs, gains, which):
    inp, n = inputs(segs)
    fc = audio_graph(segs, gains, n, which, tail="ebur128=peak=true")
    err = _run(["ffmpeg", "-hide_banner", "-nostats", "-y"] + inp + sfx_inputs(segs) + ["-filter_complex", fc, "-map", "[o]", "-f", "null", "-"])
    I = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", err)[-1]
    return -99.0 if I == "-inf" else float(I)

def build(segs, out, game_target=-26.0, mic_target=-18.0, log=print, target_i=None, music=None, script="filter_v7.txt", post_vf=None):
    ti = TARGET_I if target_i is None else target_i
    gains = {"game": 0.0, "mic": 0.0}
    gi = lufs(segs, gains, "game"); mi = lufs(segs, gains, "mic")
    gains["game"] = max(-20, min(30, game_target - gi)) if gi > -70 else 0.0
    gains["mic"] = max(-20, min(40, mic_target - mi)) if mi > -50 else 0.0  # mic essentially silent: do not amplify its noise floor
    mx = lufs(segs, gains, "mix")
    G = ti - mx
    log(f"game I={gi} gain {gains['game']:.1f} | mic I={mi} gain {gains['mic']:.1f} | mix pre I={mx} -> final gain {G:.2f} dB")
    inp, n = inputs(segs)
    fc = "".join(vseg(i, s) for i, s in enumerate(segs))
    fc += "".join(f"[v{i}]" for i in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=0" + (f"[vc0];[vc0]{post_vf}[vc];" if post_vf else "[vc];")
    fc += audio_graph(segs, gains, n, "mix", tail=f"volume={G:.3f}dB,alimiter=limit={LIMIT}:attack=3:release=40:level=false,aresample=48000")
    scr = os.path.join(HERE, script)
    open(scr, "w").write(fc)
    enc = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30",
           "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k", "-movflags", "+faststart"]
    _run(["ffmpeg", "-hide_banner", "-y", "-threads", "6"] + inp + sfx_inputs(segs) + ["-filter_complex_script", scr, "-map", "[vc]", "-map", "[o]"] + enc + [out])
    return {"gains": gains, "final_gain_db": G, "sfx": sfx_events(segs)[0]}

def report(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate,channels,sample_rate", "-of", "json", path], capture_output=True, text=True)
    j = json.loads(p.stdout)
    e = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:a", "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
    I = re.findall(r"I:\s+(-?[\d.]+) LUFS", e)[-1]; tp = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", e)[-1]
    return {"duration": float(j["format"]["duration"]), "size": int(j["format"]["size"]), "streams": [(s["codec_type"], s.get("width"), s.get("height")) for s in j["streams"]], "lufs": float(I), "true_peak_dbfs": float(tp)}

def frames(path, times, outdir, prefix="f"):
    os.makedirs(outdir, exist_ok=True); res = []
    for t in times:
        o = os.path.join(outdir, f"{prefix}_{t:05.1f}.png")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(t), "-i", path, "-frames:v", "1", "-vf", "scale=540:960", o])
        res.append(o)
    return res

def seg(src, ss, to, caps=(), zf=None, sfx=(), still=None, dur=None, F=1.44, **kw):
    """file-time authoring helper: caps=[(text,y,size,file_a,file_b[,opts])], zf=[(file_a,file_b,F)], sfx=[(name,file_t,gain)]"""
    s = dict(src=src, ss=ss, to=to, **kw)
    if still is not None:
        s.update(still=still, dur=dur, ss=still, to=still + dur); base = still
        s["sfx"] = [tuple(e) for e in sfx]  # for stills, sfx time = seconds from start
        s["caps"] = list(caps)
        s["zoom"] = F
        return s
    sp = kw.get("speed", 1.0)
    s["caps"] = [(c[0], c[1], c[2], round((c[3] - ss) / sp, 3), round((c[4] - ss) / sp, 3)) + tuple(c[5:]) for c in caps]
    if zf:
        cx = kw.get("cx", 0.5)
        s["pieces"] = [(round(a - ss, 3), round(b - ss, 3), f, cx) for a, b, f in zf]
    s["zoom"] = F
    s["sfx"] = [(e[0], round((e[1] - ss) / sp, 3)) + tuple(e[2:]) for e in sfx]
    return s
