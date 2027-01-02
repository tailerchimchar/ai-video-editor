# OCaml Physics Simulations

Optional OCaml examples for physics simulations that output trajectory data
for Manim to animate. The owner wants to learn OCaml by writing these.

## Setup

Install OCaml and the `yojson` library:

```bash
# Ubuntu/Debian
sudo apt install ocaml opam
opam init
opam install yojson

# macOS
brew install ocaml opam
opam init
opam install yojson
```

## Building

```bash
ocamlfind ocamlopt -package yojson -linkpkg orbit.ml -o orbit
```

Or without yojson (the example uses Printf for JSON):

```bash
ocamlopt orbit.ml -o orbit
```

## Running

```bash
./orbit > ../../api/src/ai_video_editor/explainer/sample_scripts/earth_orbit.json
```

## Output Format

See `knowledge/quantum-noodle/Simulation data format.md` for the JSON schema.
The Manim scene reads the data via the `EXPLAINER_SIM_DATA` environment variable.

## Simulation Ideas

- `orbit.ml` — Two-body orbital mechanics (Earth-Sun)
- `nbody.ml` — N-body gravitational simulation
- `wave.ml` — 1D wave equation (string vibration)
- `pendulum.ml` — Double pendulum (chaotic motion)
- `schrodinger.ml` — 1D Schrödinger equation (particle in a box)

These are learning exercises. For production use, consider using established
libraries like GSL bindings or writing in Python/Julia with optimized numerics.
