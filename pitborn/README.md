# PITBORN (Godot 4.3)

A portrait (9:16) one-thumb ambush game. You are an antlion larva at the
bottom of a sand pit: feel ripples, flick sand to knock ants loose, clamp
them at the bottom and drag them under, and hide when a bird comes.
Everything is drawn in code; no image assets. The sky moves from midday to
night over the 8 waves.

This folder is its own Godot project, separate from the block sandbox at the
repo root.

## Play the test build

Every push that touches `pitborn/` runs **Build PITBORN** in the Actions tab.
The Windows build is the `PITBORN-windows` artifact. The Android APK is named
by its build time in Manila (for example `PITBORN_2026-12-19_2153.apk`) and is
handed over on the temporary `pitborn-apk-drop` branch instead of being kept as
an Actions artifact.

## Open in Godot

Import `pitborn/project.godot` in the Godot 4.3+ Project Manager and press F5.

## Controls

| Action | Mouse / touch | Keys |
| --- | --- | --- |
| Flick sand | Swipe up, lean left or right to aim | A / D (W = auto) |
| Clamp | Press and hold on a bug in the orange strike zone | |
| Burrow drag | Keep holding, drag down, steer to the arrow's side | |
| Hunker (hide) | Double-tap or quick swipe down | Space / S |
| Pause and settings | II button (top right) or the phone's back button | Esc / P |
| Restart after a run | Play again button | R / Enter |

## Rules

- 3 quick flicks overheat the mandibles: flicking locks for 1.5 s and a dust
  plume calls the bird.
- The bird pecks only if dust is up when its shadow peaks. Hunkered = safe
  (+5 biomass), idle or flicking = 1 damage, clamping = 2 damage and you drop
  the bug. 5 HP.
- An escaped Sugar Ant returns 10 s later with 3 Carpenter Ants (once a wave).
- 8 waves, about 5 minutes. A full biomass bar pauses for a 1-of-3 perk pick
  (11 perks).

## Prey

| Bug | Ripples | How to beat it | Reward |
| --- | --- | --- | --- |
| Sugar Ant | thin, quick | 1 flick | 10 biomass, 1 chitin |
| Carpenter Ant | thick, slow | 2 flicks within 1 s | 25 biomass, 3 chitin |
| Pill Bug | slow grey rumble | 1 flick curls it into a ball that rolls down; once clamped, tap 6 times to crack the shell, then hold and drag | 15 biomass, 6 chitin |
| Bombardier Beetle | erratic green bubbles | flick only while its tail is dark; a glowing tail sprays acid (1 damage). Eating one gives 3 strong flicks | 30 biomass, 3 chitin |
| Jumping Spider | heavy purple thuds | hops down and crouches (red eyes) for 1 s, then pounces: clamp it while it crouches, or hide to dodge and clamp it while it's dazed. Can't be hit mid-hop | 40 biomass, 4 chitin, 1 amber |

## Sound and settings

All sounds and the music loop are synthesized by `tools/gen_sfx.py` (numpy),
so there are no third-party assets. Run `python3 tools/gen_sfx.py` from this
folder to regenerate `sfx/`.

The pause menu has master, music and sound-effect volume, vibration, screen
shake, the controls help line and swipe sensitivity. Settings are saved to
`user://settings.cfg` on the device.

## Self-play checks

`-- --autoplay` plays a whole run by itself (it can't drop below 1 HP, so every
wave runs) and prints `AUTOPLAY` lines with the events it saw.
`-- --autoplay --pounce-test` lets the spiders pounce: it takes one bite, then
hides from the next. `--shots=<folder>` saves a screenshot every 1.5 s (needs
a real window, not `--headless`).

## Files

- `scripts/game.gd`: game loop, input, larva, bird, moving effects. Tuning constants at the top.
- `scripts/backdrop.gd`: the still scene (sky and day-to-night colours, hills, soil layers, roots, pebbles, the funnel). It only redraws when the time of day changes.
- `scripts/bug.gd`: every bug's numbers (the `STATS` table), movement, grip and drawing.
- `scripts/pit.gd`: pit geometry.
- `scripts/perks.gd`: the 11 perks.
- `scripts/hud.gd`: HUD, perk draft, pause menu and results screen.
- `scripts/audio.gd`: sound and music players.
- `scripts/settings.gd`: saved settings.
