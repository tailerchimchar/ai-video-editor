---
tags: [quantum-noodle, simulation, ocaml, data]
status: proposed
created: 2027-01-02
author: agent
---
# Simulation data format

Manim can animate precomputed trajectory data (orbits, n-body, wave equation)
without running the physics itself. The owner wants to learn OCaml by writing
those simulations; this note documents the interchange format.

## File format

A simulation outputs **JSON** (or **CSV** for very large datasets) with timestamped
positions and optional velocities.

### JSON schema

```json
{
  "meta": {
    "simulation": "two_body_orbit",
    "dt": 0.01,
    "units": { "length": "AU", "time": "year", "mass": "solar_mass" },
    "description": "Earth-Sun orbit over 1 year"
  },
  "bodies": [
    { "id": "sun", "mass": 1.0, "color": "#FDB813" },
    { "id": "earth", "mass": 3.003e-6, "color": "#6B93D6" }
  ],
  "frames": [
    {
      "t": 0.0,
      "positions": { "sun": [0, 0, 0], "earth": [1, 0, 0] },
      "velocities": { "sun": [0, 0, 0], "earth": [0, 6.28, 0] }
    },
    {
      "t": 0.01,
      "positions": { "sun": [0, 0, 0], "earth": [0.9998, 0.0628, 0] },
      "velocities": { "sun": [0, 0, 0], "earth": [-0.0039, 6.28, 0] }
    }
  ]
}
```

### CSV alternative

For large simulations (>10 000 frames), use CSV:

```
t,body,x,y,z,vx,vy,vz
0.00,sun,0,0,0,0,0,0
0.00,earth,1,0,0,0,6.28,0
0.01,sun,0,0,0,0,0,0
0.01,earth,0.9998,0.0628,0,-0.0039,6.28,0
```

Metadata goes in a companion `<name>.meta.json`.

## How Manim consumes it

A beat's `visual` block can reference simulation data:

```json
{
  "type": "manim",
  "scene": "OrbitAnimation",
  "data": "simulations/earth_orbit.json"
}
```

The explainer pipeline passes the data path to the Manim scene via an environment
variable (`EXPLAINER_SIM_DATA`). The scene loads it and animates body positions
frame by frame.

## OCaml example (optional)

A minimal OCaml program that outputs the format lives in `scripts/ocaml/orbit.ml`.
Build with `ocamlfind ocamlopt -package yojson -linkpkg orbit.ml -o orbit` and
run `./orbit > simulations/earth_orbit.json`.

## Related

- [[Visual style and CPU render budgets]]
- [[Topic backlog]]
