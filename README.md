# Sandbox 3D (Godot 4)

> This repo also holds **PITBORN**, a separate Godot project in [`pitborn/`](pitborn/README.md) with its own Windows build.

A third-person block-building sandbox. Everything is built from primitive
meshes and small shaders, so there are no external assets to go missing.

## Open it

1. Install Godot 4.3 or newer (standard build, not .NET): https://godotengine.org/download
2. Unzip `godot-sandbox.zip`.
3. In the Godot Project Manager choose **Import**, pick `project.godot`
   in the unzipped folder, then **Import & Edit**.
4. Press **F5** (or the Play button) to run.

The first open takes a few seconds while Godot imports the files.

## Controls

| Action | Keyboard / mouse | Gamepad |
| --- | --- | --- |
| Move | WASD or arrow keys | Left stick |
| Look | Mouse | Right stick |
| Sprint | Shift | Left stick click |
| Jump | Space | A / Cross |
| Place block | Right click (hold to repeat) | Right trigger |
| Remove block | Left click (hold to repeat) | Left trigger |
| Pick block | 1-8 or mouse wheel | LB / RB |
| Save world | F5 | |
| Load last save | F9 | |
| Free / grab mouse | Esc (or click to grab) | |
| Hide help | H | |

The world saves to `user://sandbox_save.json` and loads automatically on the
next run. Delete that file (Project > Open User Data Folder) to get the
starter area back.

## How it's put together

- `scenes/main.tscn`: sky, sun, ground, and the nodes below.
- `scenes/player.tscn` + `scripts/player.gd`: CharacterBody3D with
  camera-relative movement, sprint, jump, and an orbit camera on a
  SpringArm3D (over the right shoulder) so it doesn't clip through walls.
- `scripts/builder.gd`: casts a ray from the screen center, shows a ghost
  block where the next block goes and a shaded box on the block you'd remove.
- `scripts/block_world.gd`: stores blocks in a dictionary keyed by grid cell,
  creates one StaticBody3D per block, and saves/loads JSON.
- `scripts/block_types.gd`: the block list (name, color, roughness, metal).
  Add new types at the end so old saves keep working.
- `scripts/hud.gd`: crosshair, hotbar, block count, messages (built in code).
- `scripts/input_defaults.gd`: re-adds the default bindings if the Input
  Map in Project Settings is ever emptied.
- `shaders/`: block edge shading and the 1 m ground grid.

## Ideas for next steps

- Chunked meshing (merge block faces per 16x16 chunk) once worlds get big;
  one node per block is fine for a few thousand blocks.
- Textured blocks via a texture atlas, grass with a different top face.
- Procedural terrain with FastNoiseLite.
- Animated character model (import a rigged glTF and swap out the capsule).
- Inventory, block breaking time, day/night cycle.
