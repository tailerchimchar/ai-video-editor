"""ONE-OFF (2026-12-02), kept for reference until the polish MCP tool exists (see Jira).
Polish v2 of narrated.mp4 (owner notes 2026-12-02): captions bottom + white, Cull icon pop
+ ka-ching (no shop zoom), flash zoom 5 s, side-eye at 10:26.8, LP thermometer on the end card,
voice-forward audio. Pass 1 audio -> m4a; pass 2 caption layer (qtrle) + zoom; pass 3 one overlay, CFR 30."""
import json, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

N = Path(r"C:\Users\taile\Videos\ai_video_editor_output\story\_joined\joined_2026-11-26_xayah-kaisa-yunara\narration")
SRC = N / "narrated.mp4"; OUT = N / "narrated_polished.mp4"
W = Path(sys.argv[1]); W.mkdir(parents=True, exist_ok=True)
SFX = Path(r"C:\Users\taile\Videos\ai_video_editor_output\sfx")
IMPACT = r"C:\Windows\Fonts\impact.ttf"; EMOJI = r"C:\Windows\Fonts\seguiemj.ttf"
DUR = 743.872
CAP_Y = 830          # caption line: just above the ability bar
GOLD = "#FFD84A"

def run(*a): subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)

words = [w for r in json.load(open(N / "transcript.json")) for w in r["words"]]
def span(a, b): return [w for w in words if a - 0.01 <= w["s"] <= b + 0.01]
FIX = {"coal": "Cull", "coal.": "Cull.", "me": "Nami", "greeting": "greeding", "cord.": "ward.",
       "Sunzu": "Sun Tzu", "he": "you", "has": "have"}
CAPTIONS = [(317.31, 319.59, False), (587.93, 600.07, False), (644.39, 649.79, True),
            (651.43, 656.99, True), (704.95, 709.37, True)]

def text_img(text, size, fill="white", stroke=9):
    f = ImageFont.truetype(IMPACT, size)
    l, t, r, b = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox((0, 0), text, font=f, stroke_width=stroke)
    im = Image.new("RGBA", (r - l + 8, b - t + 8), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((4 - l, 4 - t), text, font=f, fill=fill, stroke_width=stroke, stroke_fill="black")
    return im

def emoji_img(ch, px):
    f = ImageFont.truetype(EMOJI, 109)
    im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((10, 10), ch, font=f, embedded_color=True)
    im = im.crop(im.getbbox())
    return im.resize((px, int(px * im.height / im.width)), Image.LANCZOS)

def with_alpha(im, a):
    im = im.copy(); im.putalpha(im.getchannel("A").point(lambda v: int(v * a))); return im

items = []   # (image, x or None=centre, y, start, end)
def add(im, y, s, e, x=None): items.append((im, x, y, s, e))

# word-by-word captions, white, bottom
for a, b, fix in CAPTIONS:
    ws = span(a, b)
    for k, w in enumerate(ws):
        t = w["w"].strip(); t = FIX.get(t, t) if fix else t
        end = min(ws[k + 1]["s"], w["s"] + 1.0) if k + 1 < len(ws) else w["e"] + 0.7
        add(text_img(t.upper(), 100), CAP_Y, w["s"], end)
add(text_img("LESSON #1", 70, fill=GOLD, stroke=7), 140, 318.91, 320.3)           # unchanged
add(text_img("— SUN TZU", 86, stroke=8), CAP_Y - 115, 709.4, 714.0)
add(text_img("(probably)", 80, stroke=8), CAP_Y, 711.4, 714.0)
# *E correction on Sett's 'W' (177.38), on the caption line
star = text_img("*E", 110, stroke=9); nerd = emoji_img("\U0001F913", 100)
combo = Image.new("RGBA", (star.width + nerd.width + 20, max(star.height, nerd.height)), (0, 0, 0, 0))
combo.alpha_composite(star, (0, 0)); combo.alpha_composite(nerd, (star.width + 20, (combo.height - nerd.height) // 2))
add(combo, CAP_Y - 10, 177.38, 180.0)
# Cull: icon only, top centre, with a ka-ching (shop opens ~365.1)
icon = Image.open(W / "cull_icon.png").convert("RGBA").resize((150, 150), Image.LANCZOS)
card = Image.new("RGBA", (166, 166), (0, 0, 0, 0)); ImageDraw.Draw(card).rectangle([0, 0, 165, 165], fill=GOLD)
card.alpha_composite(icon, (8, 8))
label = text_img("CULL", 56, stroke=6)
cull = Image.new("RGBA", (max(card.width, label.width), card.height + label.height + 6), (0, 0, 0, 0))
cull.alpha_composite(card, ((cull.width - card.width) // 2, 0)); cull.alpha_composite(label, ((cull.width - label.width) // 2, card.height + 6))
add(cull, 110, 365.1, 368.1)
# side-eye at "usually I would play that better" (626.8), translucent, fading
eye = emoji_img("\U0001F612", 620)
fade = [(626.80, .10), (626.95, .2), (627.10, .3), (627.25, .38), (629.00, .3), (629.20, .2), (629.40, .1), (629.60, None)]
for (s, a), (e, _) in zip(fade, fade[1:]):
    add(with_alpha(eye, a), (1080 - eye.height) // 2 - 60, s, e)
# LP thermometer on the end card (card shows ~736.0-743.9); right column
START, NOW, GM, CHALL = 1200, 1250, 1400, 1950
TX, TOP, BOT, TW = 1450, 360, 930, 50
def lp_y(lp): return BOT - (lp - START) / (CHALL - START) * (BOT - TOP)
def thermo(fill_lp, show_now):
    im = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([TX - 6, TOP - 6, TX + TW + 6, BOT + 36], 30, fill=(0, 0, 0, 170), outline="white", width=4)
    d.ellipse([TX - 22, BOT - 4, TX + TW + 22, BOT + 70], fill=(230, 60, 60, 255), outline="white", width=4)
    d.rounded_rectangle([TX + 8, lp_y(fill_lp), TX + TW - 8, BOT + 20], 18, fill=(230, 60, 60, 255))
    f = ImageFont.truetype(IMPACT, 40); fs = ImageFont.truetype(IMPACT, 30)
    def mark(lp, t1, t2, col):
        y = lp_y(lp); d.line([TX - 14, y, TX + TW + 14, y], fill=col, width=5)
        d.text((TX + TW + 26, y - 30), t1, font=f, fill=col, stroke_width=4, stroke_fill="black")
        if t2: d.text((TX + TW + 26, y + 12), t2, font=fs, fill="white", stroke_width=3, stroke_fill="black")
    mark(CHALL, "CHALLENGER 1950", f"{CHALL - NOW} LP to go", GOLD)
    mark(GM, "GRANDMASTER 1400", f"{GM - NOW} LP to go" if show_now else None, GOLD)
    d.text((TX + TW + 26, BOT + 20), f"START {START}", font=fs, fill="white", stroke_width=3, stroke_fill="black")
    if show_now:
        mark(NOW, f"NOW {NOW}", f"+{NOW - START} LP", "white")
    return im
steps = 12
for i in range(steps):
    s = 736.4 + i * 0.1
    add(thermo(START + (NOW - START) * (i + 1) / steps, i == steps - 1), 0, s, s + 0.1 if i < steps - 1 else DUR, x=0)

# ---- caption layer: full-frame RGBA states through the concat demuxer ----
cuts = sorted({0.0, DUR} | {round(i[3], 3) for i in items} | {round(i[4], 3) for i in items})
lines, cache = ["ffconcat version 1.0"], {}
for a, b in zip(cuts, cuts[1:]):
    if b - a < 0.001: continue
    vis = tuple(k for k, it in enumerate(items) if it[3] <= a + 1e-6 and it[4] >= b - 1e-6)
    if vis not in cache:
        canvas = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
        for k in vis:
            im, x, y, *_ = items[k]
            canvas.alpha_composite(im, ((1920 - im.width) // 2 if x is None else x, y))
        fp = W / f"v2state{len(cache):03d}.png"; canvas.save(fp); cache[vis] = fp
    lines += [f"file '{cache[vis].as_posix()}'", f"duration {b - a:.3f}"]
lines.append(f"file '{cache[vis].as_posix()}'")
(W / "v2.ffconcat").write_text("\n".join(lines) + "\n")
print(len(cache), "states")
run("-f", "concat", "-safe", "0", "-i", str(W / "v2.ffconcat"), "-vf", "fps=30,format=argb", "-t", f"{DUR}", "-c:v", "qtrle", str(W / "v2text.mov"))
# flash zoom, now 5 s (395.5-400.5)
run("-ss", "395.5", "-i", str(SRC), "-t", "5.0", "-an", "-vf", "crop=1370:771:215:215,scale=1920:1080", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(W / "v2zoom.mp4"))
run("-i", str(W / "v2text.mov"), "-itsoffset", "395.5", "-i", str(W / "v2zoom.mp4"), "-filter_complex",
    "[1:v]format=argb[z];[0:v][z]overlay=0:0:eof_action=pass:format=auto,format=argb[o]", "-map", "[o]", "-c:v", "qtrle", str(W / "v2layer.mov"))

# ---- audio: voice-forward. Cut game rumble, lift the speech band, compress so the voice sits on top ----
gong = W / "gong.wav"; kach = SFX / "kaching.wav"
run("-i", str(SRC), "-i", str(gong), "-i", str(kach), "-i", str(kach), "-filter_complex",
    "[0:a]highpass=f=120,afftdn=nf=-30:nr=8,"
    "equalizer=f=250:t=q:w=1:g=-3,equalizer=f=2800:t=q:w=1.2:g=5,equalizer=f=6000:t=q:w=1:g=2,"
    "acompressor=threshold=-24dB:ratio=3:attack=10:release=200:makeup=4dB,"
    "loudnorm=I=-14:TP=-1.5:LRA=9,aresample=48000[c];"
    "[1:a]adelay=709400|709400[g];[2:a]volume=0.7,adelay=656550|656550[k];[3:a]volume=0.7,adelay=365100|365100[k2];"
    "[c][g][k][k2]amix=inputs=4:duration=first:normalize=0,alimiter=limit=0.95[a]",
    "-map", "[a]", "-c:a", "aac", "-b:a", "192k", str(W / "v2audio.m4a"))
# ---- final: one overlay, constant 30 fps (avoids the intro freeze) ----
run("-i", str(SRC), "-i", str(W / "v2layer.mov"), "-i", str(W / "v2audio.m4a"), "-filter_complex",
    "[0:v][1:v]overlay=0:0:eof_action=pass:format=auto[v]", "-map", "[v]", "-map", "2:a", "-fps_mode", "cfr", "-r", "30",
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(OUT))
print("done", OUT)
