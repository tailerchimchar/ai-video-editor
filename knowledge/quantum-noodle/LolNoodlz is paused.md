---
tags: [quantum-noodle, meta]
status: active
created: 2027-01-02
---
# LolNoodlz is paused

As of January 2, 2027, the gaming channel (League of Legends, Valorant) is on
pause. The owner is pivoting to a faceless AI explainer channel focused on
physics and machine learning.

The gaming pipeline (VOD → candidates → rank → story → narration → polish)
remains in the codebase and can be resumed. The new explainer pipeline is
additive: it reuses the shared engine (compile, captions, loudness, concat)
but has its own entry point (`uv run explainer-short`).

## What stays

- All League and Valorant modules (`league/`, `valorant/`).
- The story and shorts pipelines.
- The narration web page.
- The Grok bot workflows.

## What's new

- `explainer/` module for scripted physics/ML Shorts.
- Manim integration for equation rendering.
- Blender stub for 3D scenes.
- Local TTS (Piper) for AI narration.
- Vault notes under `knowledge/quantum-noodle/`.

## Related

- [[Channel purpose and goals]]
- [[../../Home]] (top-level vault index)
