# PITBORN: first playable slice (Godot 4.3)

A portrait (9:16) one-thumb ambush game. You are an antlion larva at the
bottom of a sand pit: feel ripples, flick sand to knock ants loose, clamp
them at the bottom and drag them under, and hide when a bird comes.
Everything is drawn in code with placeholder shapes; no assets.

This folder is its own Godot project, separate from the block sandbox at the
repo root.

## Play the test build

Every push that touches `pitborn/` runs **Build PITBORN Windows exe** in the
Actions tab. Download the `PITBORN-windows` artifact, unzip it and run
`PITBORN.exe`.

## Open in Godot

Import `pitborn/project.godot` in the Godot 4.3+ Project Manager and press F5.

## Controls

| Action | Mouse / touch | Keys |
| --- | --- | --- |
| Flick sand | Swipe up, lean left or right to aim | A / D (W = auto) |
| Clamp | Press and hold on a bug in the orange strike zone | |
| Burrow drag | Keep holding, drag down, steer to the arrow's side | |
| Hunker (hide) | Double-tap or quick swipe down | Space / S |
| Restart after a run | Play again button | R / Enter |

## Rules in the slice

- 3 quick flicks overheat the mandibles: flicking locks for 1.5 s and a dust
  plume calls the bird.
- The bird pecks only if dust is up when its shadow peaks. Hunkered = safe
  (+5 biomass), idle or flicking = 1 damage, clamping = 2 damage and you drop
  the bug. 5 HP.
- Sugar Ant: 1 flick. Carpenter Ant: 2 flicks within 1 s.
- An escaped Sugar Ant returns 10 s later with 3 Carpenter Ants (once a wave).
- Waves 1 to 3. A full biomass bar pauses for a 1-of-3 perk pick.

## Files

- `scripts/game.gd`: game loop, input, larva, bird, drawing. Tuning constants at the top.
- `scripts/bug.gd`: ant movement, grip and drawing.
- `scripts/pit.gd`: pit geometry.
- `scripts/perks.gd`: the 8 perks.
- `scripts/hud.gd`: HUD, perk draft and results screen.
