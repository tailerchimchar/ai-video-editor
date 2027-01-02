"""Manim scenes for the event horizon explainer Short.

These scenes render at 1080x1920 (9:16 vertical) for YouTube Shorts/TikTok.
Frame coordinates: x ∈ [-7.1, 7.1], y ∈ [-12.6, 12.6].

Layout rules:
- Equation scenes put visuals above y=-4; their captions sit near the bottom,
  above the platform UI
- Keep middle ~15% of height free for captions (y ∈ [-1.9, 1.9])
- Keep bottom area clear for platform UI (y < -10)
- Key visuals should be in the upper half (y > 0)
"""

import numpy as np
from manim import *

# Configure for vertical Short (set by pipeline, but good defaults)
config.pixel_width = 1080
config.pixel_height = 1920
config.frame_rate = 30

# Color palette
BG = "#04050c"
ORANGE = "#ff9a3c"
GOLD = "#ffd27a"
CYAN = "#5fd8ff"
PINK = "#ff4f8b"
GREEN = "#7dffb0"
MUTED = "#b9c6e0"
FONT = "Montserrat"

# Black hole parameters
BH_CENTER = np.array([0.0, 4.3, 0.0])
SCHWARZSCHILD_R = 1.75


def glow_ring(radius, color, center, layers=14, width=0.55, max_opacity=0.16, base_width=3):
    """Create a glowing ring effect around a circle."""
    g = VGroup()
    for i in range(layers):
        f = i / (layers - 1)
        g.add(
            Circle(
                radius=radius + width * f * 0.5,
                color=color,
                stroke_width=base_width + 26 * f,
                stroke_opacity=max_opacity * (1 - f) ** 1.6,
            )
        )
    g.add(Circle(radius=radius, color=color, stroke_width=base_width))
    g.move_to(center)
    return g


def disk_half(rs, upper, center, n=30):
    """Create half of an accretion disk."""
    g = VGroup()
    a0, b0 = rs * 2.35, rs * 0.66
    for i in range(n):
        f = i / (n - 1)
        aa = a0 * (1 - 0.48 * f)
        bb = b0 * (1 - 0.48 * f)
        col = interpolate_color(
            ManimColor("#ffe2a0" if f < 0.3 else GOLD), ManimColor("#b8320a"), f
        )
        arc = Arc(radius=1, start_angle=0 if upper else PI, angle=PI, arc_center=ORIGIN)
        arc.stretch(aa, 0).stretch(bb, 1)
        arc.set_stroke(col, width=7 - 4.5 * f, opacity=0.95 - 0.55 * f)
        arc.move_to(center)
        g.add(arc)
    return g


def make_black_hole(center=BH_CENTER, rs=SCHWARZSCHILD_R):
    """Create a complete black hole visualization."""
    back = disk_half(rs, True, center)
    glow = glow_ring(
        rs * 1.07, ORANGE, center, layers=18, width=0.9, max_opacity=0.14, base_width=2
    )
    hole = Circle(radius=rs, color=BLACK, fill_color=BLACK, fill_opacity=1, stroke_width=0).move_to(
        center
    )
    photon = Circle(
        radius=rs * 1.035, color="#fff1cf", stroke_width=3.5, stroke_opacity=0.95
    ).move_to(center)
    lens = Arc(
        radius=rs * 1.22,
        start_angle=0.10 * PI,
        angle=0.80 * PI,
        arc_center=center,
        color="#ffd98a",
        stroke_width=6,
        stroke_opacity=0.9,
    )
    lens2 = Arc(
        radius=rs * 1.34,
        start_angle=0.18 * PI,
        angle=0.64 * PI,
        arc_center=center,
        color=ORANGE,
        stroke_width=4,
        stroke_opacity=0.55,
    )
    front = disk_half(rs, False, center)
    return VGroup(back, glow, hole, photon, lens, lens2, front)


def starfield(n=170, seed=7):
    """Create a random starfield background."""
    rng = np.random.default_rng(seed)
    g = VGroup()
    for _ in range(n):
        x = rng.uniform(-7.0, 7.0)
        y = rng.uniform(-12.5, 12.5)
        g.add(
            Dot(
                [x, y, 0],
                radius=rng.uniform(0.012, 0.05),
                color=rng.choice(["#ffffff", "#cfe3ff", "#ffe9c7", "#ffffff"]),
                fill_opacity=rng.uniform(0.25, 0.95),
            )
        )
    return g


def label(text, size=40, color=WHITE, weight=BOLD):
    """Create a styled text label."""
    return Text(text, font=FONT, weight=weight, font_size=size, color=color)


def make_earth(center, r):
    """Create a simple Earth visualization."""
    center = np.array(center, dtype=float)
    base = Circle(
        radius=r,
        color="#1d5fd1",
        fill_color="#1f6fe5",
        fill_opacity=1,
        stroke_width=0,
    ).move_to(center)
    land_col = "#3fbf5a"
    specs = [
        (-0.35, 0.35, 0.42, 0.55),
        (0.25, 0.1, 0.32, 0.5),
        (-0.1, -0.45, 0.5, 0.3),
        (0.45, -0.35, 0.25, 0.22),
    ]
    blobs = VGroup()
    for dx, dy, w, h in specs:
        e = Ellipse(
            width=r * w * 2,
            height=r * h * 2,
            color=land_col,
            fill_color=land_col,
            fill_opacity=1,
            stroke_width=0,
        )
        e.move_to(center + np.array([dx * r, dy * r, 0]))
        blobs.add(Intersection(e, base, fill_color=land_col, fill_opacity=1, stroke_width=0))
    rim = Circle(radius=r, color="#8fd0ff", stroke_width=4, stroke_opacity=0.85).move_to(center)
    return VGroup(base, blobs, rim)


def make_dime(center, d):
    """Create a dime for size comparison."""
    coin = Circle(
        radius=d / 2,
        color="#e3e7ef",
        fill_color="#c4c9d4",
        fill_opacity=1,
        stroke_width=0,
    ).move_to(center)
    rim = Circle(radius=d / 2 * 0.9, color="#9aa1b0", stroke_width=3).move_to(center)
    txt = Text("10¢", font=FONT, weight=BOLD, font_size=int(d * 22), color="#6d7382")
    txt.move_to(center)
    return VGroup(coin, rim, txt)


class EarthSqueeze(Scene):
    """Beat 1: Earth squeezed into a black hole."""

    def construct(self):
        self.camera.background_color = BG
        stars = starfield()
        self.add(stars)

        earth = make_earth([0, 4.3, 0], 2.5)
        self.play(FadeIn(earth, scale=0.8), run_time=0.6)
        self.wait(0.5)

        # Squeeze arrows pushing inward
        squeeze = VGroup(
            *[
                Arrow(
                    np.array([0, 4.3, 0]) + 4.3 * np.array([np.cos(a), np.sin(a), 0]),
                    np.array([0, 4.3, 0]) + 2.9 * np.array([np.cos(a), np.sin(a), 0]),
                    buff=0,
                    color=WHITE,
                    stroke_width=8,
                    max_tip_length_to_length_ratio=0.3,
                )
                for a in np.linspace(0, TAU, 8, endpoint=False)
            ]
        )
        self.play(LaggedStart(*[GrowArrow(a) for a in squeeze], lag_ratio=0.05), run_time=0.5)
        self.play(
            earth.animate.scale(0.12),
            FadeOut(squeeze),
            run_time=1.3,
            rate_func=rush_into,
        )

        tiny_bh = make_black_hole(center=[0, 4.3, 0], rs=0.3)
        bh = make_black_hole()
        self.play(FadeOut(earth, run_time=0.2), FadeIn(tiny_bh, run_time=0.3))
        self.play(ReplacementTransform(tiny_bh, bh), run_time=0.9)
        self.wait(0.5)


class EventHorizon(Scene):
    """Beat 2: Event horizon as point of no return."""

    def construct(self):
        self.camera.background_color = BG
        stars = starfield()
        self.add(stars)
        bh = make_black_hole()
        self.add(bh)

        horizon = DashedVMobject(
            Circle(radius=SCHWARZSCHILD_R, color=PINK, stroke_width=6).move_to(BH_CENTER),
            num_dashes=48,
        )
        h_label = label("EVENT HORIZON", 54, PINK).move_to([0, -2.9, 0])
        self.play(Create(horizon), FadeIn(h_label, shift=UP * 0.2), run_time=0.8)
        self.wait(0.5)

        # Bent ray passing by (escapes)
        pts = []
        b = SCHWARZSCHILD_R * 1.75
        for x in np.linspace(-6.8, 6.8, 200):
            r = np.hypot(x, b)
            y = b - 1.35 * SCHWARZSCHILD_R**2 / (r**1.3)
            pts.append(BH_CENTER + np.array([x, y, 0]))
        ray = VMobject(color=CYAN, stroke_width=8)
        ray.set_points_smoothly(pts)
        glow = ray.copy().set_stroke(CYAN, width=22, opacity=0.25)
        ray_group = VGroup(glow, ray)
        self.play(Create(ray_group), run_time=1.3, rate_func=linear)
        self.wait(0.5)

        # Falling ray (gets trapped)
        ctrl = [
            BH_CENTER + np.array([-6.8, -3.0, 0]),
            BH_CENTER + np.array([-4.2, -2.7, 0]),
            BH_CENTER + np.array([-2.6, -1.8, 0]),
            BH_CENTER + np.array([-1.75, -0.7, 0]),
            BH_CENTER + np.array([-1.35, 0.35, 0]),
            BH_CENTER + np.array([-0.7, 0.75, 0]),
            BH_CENTER + np.array([-0.15, 0.35, 0]),
        ]
        falling = VMobject(color="#fff6a8", stroke_width=8)
        falling.set_points_smoothly(ctrl)
        falling_glow = falling.copy().set_stroke("#fff6a8", width=22, opacity=0.25)
        falling_group = VGroup(falling_glow, falling)

        trapped = label("not even light gets out", 44, "#fff6a8").move_to([0, -4.3, 0])
        self.play(
            FadeOut(ray_group, run_time=0.3),
            Create(falling_group, run_time=1.6, rate_func=linear),
        )
        self.play(FadeIn(trapped, shift=UP * 0.15), run_time=0.4)
        self.wait(0.5)


class SchwarzschildEquation(Scene):
    """Beat 3: The Schwarzschild radius equation."""

    def construct(self):
        self.camera.background_color = BG
        stars = starfield()
        self.add(stars)

        # Smaller black hole in upper area
        bh = make_black_hole(center=[0, 7.6, 0], rs=SCHWARZSCHILD_R * 0.66)
        self.add(bh)

        title_eq = label("Schwarzschild radius", 60, GOLD).move_to([0, 3.3, 0])
        self.play(Write(title_eq), run_time=0.9)

        eq = MathTex(r"r_s", "=", r"\frac{2GM}{c^2}", font_size=190, color=WHITE).move_to(
            [0, -0.5, 0]
        )
        eq[0].set_color(PINK)
        self.play(Write(eq), run_time=2.2)
        self.wait(1.0)


class VariableExplain(Scene):
    """Beat 4: Explain G, M, c."""

    def construct(self):
        self.camera.background_color = BG
        stars = starfield()
        self.add(stars)

        # Show equation at top
        eq = MathTex(r"r_s", "=", r"\frac{2GM}{c^2}", font_size=140, color=WHITE).move_to(
            [0, 5.5, 0]
        )
        eq[0].set_color(PINK)
        self.add(eq)

        defs = VGroup(
            MathTex(r"G", r"=\ \text{gravitational constant}", font_size=66),
            MathTex(r"M", r"=\ \text{mass}", font_size=66),
            MathTex(r"c", r"=\ \text{speed of light}", font_size=66),
        ).arrange(DOWN, aligned_edge=LEFT, buff=0.5)
        defs.move_to([0, 0.5, 0])

        for d, col in zip(defs, [CYAN, ORANGE, GOLD], strict=True):
            d[0].set_color(col)

        self.play(FadeIn(defs[0], shift=RIGHT * 0.3), run_time=0.5)
        self.wait(0.8)
        self.play(FadeIn(defs[1], shift=RIGHT * 0.3), run_time=0.45)
        self.wait(0.8)
        self.play(FadeIn(defs[2], shift=RIGHT * 0.3), run_time=0.45)
        self.wait(0.5)


class EarthRadius(Scene):
    """Beat 5: Earth's Schwarzschild radius is ~9mm."""

    def construct(self):
        self.camera.background_color = BG
        stars = starfield()
        self.add(stars)

        # Substitution
        sub = MathTex(
            r"r_s",
            "=",
            r"\frac{2G \times (5.97 \times 10^{24}\ \mathrm{kg})}{c^2}",
            font_size=88,
        ).move_to([0, 6.5, 0])
        sub[0].set_color(PINK)
        self.add(sub)

        res = MathTex(
            r"r_s",
            r"\approx",
            r"8.9\ \mathrm{mm}",
            r"\approx",
            r"9\ \mathrm{mm}",
            font_size=100,
        ).move_to([0, 4.2, 0])
        res[0].set_color(PINK)
        res[2].set_color(GOLD)
        res[4].set_color(GOLD)
        self.play(Write(res), run_time=0.9)
        self.wait(0.5)

        # Scale comparison
        comp_y = -0.6
        earth2 = make_earth([-4.0, comp_y, 0], 1.3)
        earth_lbl = label("Earth today", 36).move_to([-4.0, comp_y - 2.0, 0])
        self.play(FadeIn(earth2, scale=0.7), FadeIn(earth_lbl), run_time=0.7)
        self.wait(0.5)

        arrow = Arrow([-2.2, comp_y, 0], [-1.0, comp_y, 0], color=WHITE, buff=0, stroke_width=8)
        self.play(GrowArrow(arrow), run_time=0.4)

        # Dime comparison (17.91mm wide, Earth BH is 17.7mm)
        u = 2.0 / 17.91
        dime = make_dime([0.5, comp_y, 0], 17.91 * u)
        dime_lbl = label("a dime", 36).move_to([0.5, comp_y - 1.5, 0])

        tc = np.array([3.5, comp_y, 0])
        tiny_glow = glow_ring(
            17.74 * u / 2, ORANGE, tc, layers=8, width=0.25, max_opacity=0.2, base_width=1
        )
        tiny = Circle(
            radius=17.74 * u / 2,
            color=BLACK,
            fill_color=BLACK,
            fill_opacity=1,
            stroke_width=0,
        ).move_to(tc)
        tiny_ring = Circle(radius=17.74 * u / 2, color="#ffd27a", stroke_width=4).move_to(tc)
        tiny_lbl = label("Earth as BH", 32).move_to([3.5, comp_y - 1.5, 0])

        self.play(FadeIn(dime), FadeIn(dime_lbl), run_time=0.6)
        self.wait(0.5)
        self.play(
            FadeIn(tiny_glow),
            FadeIn(tiny),
            FadeIn(tiny_ring),
            FadeIn(tiny_lbl),
            run_time=0.6,
        )
        self.wait(0.5)


class CrossingHorizon(Scene):
    """Beat 6: You wouldn't feel anything at the horizon."""

    def construct(self):
        self.camera.background_color = BG
        stars = starfield()
        self.add(stars)
        bh = make_black_hole()
        self.add(bh)

        horizon = DashedVMobject(
            Circle(radius=SCHWARZSCHILD_R, color=PINK, stroke_width=6).move_to(BH_CENTER),
            num_dashes=48,
        )
        self.add(horizon)

        traveler = Dot(color=GREEN, radius=0.17)
        traveler.move_to(BH_CENTER + np.array([-5.4, -3.6, 0]))
        t_lbl = label("you", 40, GREEN)
        t_lbl.add_updater(lambda m: m.next_to(traveler, DOWN, buff=0.2))
        self.play(FadeIn(traveler), FadeIn(t_lbl), run_time=0.3)

        cross = BH_CENTER + np.array([-SCHWARZSCHILD_R * 0.66, -SCHWARZSCHILD_R * 0.75, 0])
        self.play(
            traveler.animate.move_to(cross + np.array([-0.5, -0.6, 0])),
            run_time=1.1,
            rate_func=linear,
        )
        self.play(
            traveler.animate.move_to(BH_CENTER + np.array([-0.2, -0.15, 0])),
            run_time=1.6,
            rate_func=linear,
        )

        nothing = label("nothing to bump into", 46, GREEN).move_to([0, -3.3, 0])
        self.play(FadeIn(nothing), run_time=0.4)
        t_lbl.clear_updaters()
        self.wait(0.5)


class ObserverView(Scene):
    """Beat 7: Outside observer sees you freeze; inside, every path leads inward."""

    def construct(self):
        self.camera.background_color = BG
        stars = starfield()
        self.add(stars)
        bh = make_black_hole()
        self.add(bh)

        horizon = DashedVMobject(
            Circle(radius=SCHWARZSCHILD_R, color=PINK, stroke_width=6).move_to(BH_CENTER),
            num_dashes=48,
        )
        self.add(horizon)

        # Friend falling in from observer's view
        friend = Dot(color=GREEN, radius=0.2).move_to(BH_CENTER + np.array([5.2, -4.2, 0]))
        f_lbl = label("your friend", 38, GREEN)
        f_lbl.add_updater(lambda m: m.next_to(friend, DOWN, buff=0.2))
        view = label("seen from far away", 46, MUTED).move_to([0, -3.3, 0])
        self.play(FadeIn(friend), FadeIn(f_lbl), FadeIn(view), run_time=0.4)

        mid = BH_CENTER + np.array([3.1, -2.4, 0])
        edge = BH_CENTER + np.array([SCHWARZSCHILD_R + 0.22, -0.25, 0])
        self.play(friend.animate.move_to(mid), run_time=1.1, rate_func=linear)
        self.play(
            friend.animate.move_to(edge).set_color("#ff3b2f"),
            run_time=2.0,
            rate_func=rush_into,
        )
        self.play(friend.animate.set_opacity(0.2), f_lbl.animate.set_opacity(0.2), run_time=1.0)
        f_lbl.clear_updaters()
        self.wait(0.3)

        self.play(FadeOut(view), FadeOut(f_lbl), FadeOut(friend), run_time=0.35)

        # Inside: every path leads inward
        arrows = VGroup()
        for k in range(8):
            ang = k * TAU / 8 + PI / 8
            d = np.array([np.cos(ang), np.sin(ang), 0])
            arrows.add(
                Arrow(
                    BH_CENTER + d * (SCHWARZSCHILD_R * 0.9),
                    BH_CENTER + d * (SCHWARZSCHILD_R * 0.22),
                    buff=0,
                    color="#fff6a8",
                    stroke_width=9,
                    max_tip_length_to_length_ratio=0.35,
                )
            )
        inside = label("every path leads inward", 50, "#fff6a8").move_to([0, -3.3, 0])
        self.play(
            LaggedStart(*[GrowArrow(a) for a in arrows], lag_ratio=0.08),
            FadeIn(inside),
            run_time=1.2,
        )
        self.wait(0.8)
