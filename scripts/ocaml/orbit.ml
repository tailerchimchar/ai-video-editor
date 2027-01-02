(* orbit.ml - Simple two-body orbital simulation
 *
 * Outputs trajectory data in JSON format for Manim to animate.
 * Build: ocamlfind ocamlopt -package yojson -linkpkg orbit.ml -o orbit
 * Run: ./orbit > simulations/earth_orbit.json
 *
 * This is a minimal example to demonstrate the simulation data format.
 * The owner wants to learn OCaml by writing physics simulations.
 *)

let pi = 4.0 *. atan 1.0

(* Gravitational constant * solar mass, in AU^3/year^2 *)
let gm_sun = 4.0 *. pi *. pi  (* ~39.478 *)

(* Simulation parameters *)
let dt = 0.001          (* time step in years *)
let total_time = 1.0    (* simulate 1 year *)

(* 2D vector operations *)
type vec2 = { x: float; y: float }

let vec_add a b = { x = a.x +. b.x; y = a.y +. b.y }
let vec_sub a b = { x = a.x -. b.x; y = a.y -. b.y }
let vec_scale s v = { x = s *. v.x; y = s *. v.y }
let vec_mag v = sqrt (v.x *. v.x +. v.y *. v.y)

(* Body state *)
type body = {
  id: string;
  mass: float;
  color: string;
  mutable pos: vec2;
  mutable vel: vec2;
}

(* Gravitational acceleration from body b onto point at position p *)
let gravity gm b p =
  let r = vec_sub b.pos p in
  let dist = vec_mag r in
  if dist < 1e-10 then { x = 0.0; y = 0.0 }
  else
    let a_mag = gm /. (dist *. dist) in
    vec_scale (a_mag /. dist) r

(* Velocity Verlet integration step *)
let step bodies dt =
  (* For simplicity, Sun is fixed at origin *)
  let sun = List.hd bodies in
  let earth = List.nth bodies 1 in

  (* Compute acceleration *)
  let a = gravity gm_sun sun earth.pos in

  (* Update velocity (half step) *)
  earth.vel <- vec_add earth.vel (vec_scale (dt /. 2.0) a);

  (* Update position *)
  earth.pos <- vec_add earth.pos (vec_scale dt earth.vel);

  (* Update velocity (second half step) *)
  let a' = gravity gm_sun sun earth.pos in
  earth.vel <- vec_add earth.vel (vec_scale (dt /. 2.0) a')

(* Format a position as JSON array *)
let pos_to_json p =
  Printf.sprintf "[%.6f, %.6f, 0]" p.x p.y

(* Generate frame JSON *)
let frame_to_json t bodies =
  let positions = List.map (fun b ->
    Printf.sprintf "\"%s\": %s" b.id (pos_to_json b.pos)
  ) bodies |> String.concat ", " in
  Printf.sprintf "    {\"t\": %.4f, \"positions\": {%s}}" t positions

(* Main simulation *)
let () =
  (* Initialize bodies *)
  let sun = {
    id = "sun";
    mass = 1.0;
    color = "#FDB813";
    pos = { x = 0.0; y = 0.0 };
    vel = { x = 0.0; y = 0.0 };
  } in
  let earth = {
    id = "earth";
    mass = 3.003e-6;
    color = "#6B93D6";
    pos = { x = 1.0; y = 0.0 };  (* 1 AU from Sun *)
    vel = { x = 0.0; y = 2.0 *. pi };  (* Circular orbit velocity *)
  } in
  let bodies = [sun; earth] in

  (* Output JSON header *)
  print_endline "{";
  print_endline "  \"meta\": {";
  print_endline "    \"simulation\": \"two_body_orbit\",";
  Printf.printf "    \"dt\": %.4f,\n" dt;
  print_endline "    \"units\": {\"length\": \"AU\", \"time\": \"year\", \"mass\": \"solar_mass\"},";
  print_endline "    \"description\": \"Earth-Sun orbit over 1 year\"";
  print_endline "  },";
  print_endline "  \"bodies\": [";
  print_endline "    {\"id\": \"sun\", \"mass\": 1.0, \"color\": \"#FDB813\"},";
  print_endline "    {\"id\": \"earth\", \"mass\": 3.003e-6, \"color\": \"#6B93D6\"}";
  print_endline "  ],";
  print_endline "  \"frames\": [";

  (* Run simulation and output frames *)
  let n_steps = int_of_float (total_time /. dt) in
  let output_every = max 1 (n_steps / 100) in  (* Output ~100 frames *)
  for i = 0 to n_steps do
    let t = float_of_int i *. dt in
    if i mod output_every = 0 then begin
      let comma = if i = 0 then "" else "," in
      print_endline (comma ^ frame_to_json t bodies)
    end;
    if i < n_steps then step bodies dt
  done;

  print_endline "  ]";
  print_endline "}"
