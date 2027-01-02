---
tags: [quantum-noodle, visual, render]
status: proposed
created: 2027-01-02
author: agent
---
# Visual style and CPU render budgets

Rendering runs on one of the three machines (laptop, PC, or Grok bot computer).
Defaults must stay CPU-friendly since not all machines have a GPU.

## Manim (Community Edition)

- Use for equations, graphs, coordinate systems, 2D animations.
- Render at 1080x1920 (9:16) directly when possible, or 1920x1080 then crop.
- Default quality: `-ql` (480p) for iteration, `-qm` (720p) or `-qh` (1080p)
  for final.
- Keep scenes short (under 15 s each). Manim re-renders the whole scene on
  every change; long scenes waste cycles.
- Avoid heavy `Create` or `Write` animations with many LaTeX glyphs in one
  frame — they spike memory. Prefer `FadeIn`/`FadeOut` or staged reveals.
- Target render time: under 30 s per 10-second scene on 8 cores.

## Blender (bpy scripted)

- Use for simple 3D: orbits, gravitational lensing, wave propagation,
  neural-net diagrams.
- Render engine: **Cycles (CPU)** with low sample counts (64-128) and
  denoiser enabled, or **Eevee** for faster but less accurate lighting.
- Resolution: 1080x1920. Frame rate: 30 fps.
- Keep geometry simple. A black-hole accretion disk can be a textured
  torus; don't simulate millions of particles.
- Target render time: under 2 minutes per 5-second clip on 8 cores.

## Combined workflow

1. Manim scene exports as `.mp4`.
2. Blender scenes export as `.mp4`.
3. The explainer pipeline concats, adds captions, music bed, loudness
   normalization via the existing shared engine.

## Benchmarking

Run `uv run explainer-short --benchmark` on a sample script to measure
render time. Results are written to `benchmark.txt` in the output directory.

## Related

- [[Shorts-first format]]
- [[Simulation data format]]
