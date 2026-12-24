extends Node2D
## PITBORN: one pit, the larva's four actions, five prey types
## (two ants, Pill Bug, Bombardier Beetle, Jumping Spider), the bird hazard,
## eight waves and the perk draft.
## Everything is drawn with primitives in _draw(), no assets needed.

const Pit = preload("res://scripts/pit.gd")
const Bug = preload("res://scripts/bug.gd")
const Perks = preload("res://scripts/perks.gd")
const Hud = preload("res://scripts/hud.gd")
const Audio = preload("res://scripts/audio.gd")
const Settings = preload("res://scripts/settings.gd")
const Backdrop = preload("res://scripts/backdrop.gd")

# --- Tuning -------------------------------------------------------------
const MAX_HP := 5
const HEAT_CAP := 3.0
const HEAT_DRAIN := 1.25
const OVERHEAT_LOCK := 1.5
const HUNKER_TIME := 1.5
const HUNKER_COOLDOWN := 0.5
const HOLD_TIME := 0.18
const HOLD_SLOP := 30.0
const SNAP_COOLDOWN := 0.4
const SWIPE_DIST := 50.0
const SWIPE_TIME := 0.4
const DOUBLE_TAP := 0.32
const FLICK_TRAVEL := 0.22
const DUST_FLICK := 2.2
const DUST_PLUME := 3.5
const DUST_DRAG := 1.2
const BIRD_WARN := 1.6
const BIRD_COOLDOWN := 6.0
const ALARM_DELAY := 10.0
## Pill Bug: taps needed to crack its shell once clamped (3 with Molten Grit).
const CRACK_TAPS := 6
const CRACK_TAPS_MOLTEN := 3
## How fast a curled Pill Bug wriggles free while you tap.
const CRACK_BREAK_RATE := 0.3
## Bombardier Beetle: strong flicks (2 grip each) you get from eating one.
const ACID_FLICKS := 3
const DRAG_STEER_BONUS := 1.8
const DRAG_STEER_WRONG := 0.25
const DRAG_BREAK_RATE := 0.5
const SURVIVAL_BONUS := 5
const BAR_GOALS := [40, 80, 120, 160, 200, 240, 280, 320, 360, 400, 440]

const WAVES := [
	{"sugar": 5, "gap": 2.6,
		"tip": "Feel the ripples. Swipe up to flick sand at an ant on the slope. When it slides to the bottom, press and hold to clamp, then drag down and steer to the arrow's side."},
	{"sugar": 5, "pill": 2, "gap": 2.6,
		"tip": "Pill Bugs rumble in slowly. One flick curls them into a ball that rolls down to you. Clamp it, then tap fast to crack the shell before you drag."},
	{"sugar": 5, "carpenter": 2, "pill": 1, "birds": 1, "gap": 2.3,
		"tip": "Carpenter Ants need 2 quick flicks. A bird pecks only if dust is up: stop flicking or double-tap to hide."},
	{"sugar": 4, "carpenter": 2, "beetle": 2, "birds": 1, "gap": 2.3,
		"tip": "Bombardier Beetles turn their glowing tail toward you. Flick them only while the tail is dark, or they spray acid. Eating one gives you 3 strong flicks."},
	{"sugar": 5, "carpenter": 3, "pill": 2, "beetle": 1, "birds": 2, "gap": 2.1,
		"tip": "A scout that escapes comes back with 3 soldiers."},
	{"sugar": 4, "carpenter": 2, "pill": 1, "spider": 2, "birds": 2, "gap": 2.3,
		"tip": "Jumping Spiders hop in with heavy thuds and crouch at the bottom, eyes red, before they pounce. Clamp them while they crouch, or double-tap to hide."},
	{"sugar": 5, "carpenter": 3, "beetle": 2, "spider": 1, "birds": 2, "gap": 2.0,
		"tip": "Everything at once. Watch the beetles' tails and the spiders' eyes."},
	{"sugar": 6, "carpenter": 4, "pill": 2, "beetle": 2, "spider": 2, "birds": 3, "gap": 1.8,
		"tip": "Last wave. Survive it to clear the pit."},
]

enum Phase { BANNER, PLAY, DRAFT, OVER, PAUSED }

# --- Run state ----------------------------------------------------------
var phase: int = Phase.BANNER
var banner_timer: float = 0.0
var wave_index: int = 0
var wave_time: float = 0.0
var spawn_queue: Array = []
var alarms: Array = []
var alarm_used: bool = false
var bugs: Array = []
var max_hp: int = MAX_HP
var hp: int = MAX_HP
var heat: float = 0.0
var overheat_timer: float = 0.0
var hunker_timer: float = 0.0
var hunker_cooldown: float = 0.0
var hunker_amount: float = 0.0
var snap_timer: float = 0.0
var mandible_open: float = 1.0
var flick_count: int = 0
var pending_hits: Array = []
var bar_value: float = 0.0
var bar_goal_index: int = 0
var chitin: int = 0
var amber: int = 0
var acid_charge: int = 0
var damage_taken: int = 0
var eaten_count: int = 0
var escaped_count: int = 0
var perks_taken: Array = []
var time: float = 0.0

# --- Effects ------------------------------------------------------------
var dust: Array = []
var ripples: Array = []
var grains: Array = []
var popups: Array = []
var bird: Dictionary = {}
var bird_cooldown: float = 0.0
var shake: float = 0.0
var antenna_glow: float = 0.0
var damage_flash: float = 0.0
var tufts: Array = []
var clouds: Array = []
var trickles: Array = []
var trickle_timer: float = 0.0
var bursts: Array = []
var gulp_t: float = 0.0
var pit_poly: PackedVector2Array
var backdrop
## 0 = midday, 1 = night: the sky moves toward day_target as the waves go on.
var day_now: float = 0.0
var day_target: float = 0.0

# --- Clamp and drag -----------------------------------------------------
var clamped = null
var drag_progress: float = 0.0
var drag_break: float = 0.0
var drag_side: int = 1
var drag_flip_timer: float = 0.0
var drag_dust_timer: float = 0.0
## Pill Bug shell taps while clamped.
var crack_hits: int = 0
var crack_needed: int = CRACK_TAPS
## True once the finger holding a clamp is down; lifting it then lets go.
var clamp_hold: bool = false

# --- Pointer ------------------------------------------------------------
var pointer_down: bool = false
var press_pos: Vector2 = Vector2.ZERO
var cur_pos: Vector2 = Vector2.ZERO
var press_time: float = 0.0
var gesture_used: bool = false
var last_tap_time: float = -10.0

var hud
var audio
var settings
var paused_from: int = Phase.PLAY
## CI smoke test: run with `-- --autoplay` and the larva plays itself.
var autoplay: bool = false
var auto_timer: float = 0.0
var auto_paused: bool = false
var auto_tap_timer: float = 0.0
## Counts of rare events in the self-play run, printed at the end.
var auto_events: Dictionary = {}
## With `--pounce-test` the self-play lets spiders pounce: it takes one bite, then hides from the next.
var auto_pounce_test: bool = false
## With `--shots=<folder>` (needs a real window) the game saves a screenshot every few seconds.
var shots_dir: String = ""
var shot_timer: float = 2.0


func _ready() -> void:
	randomize()
	autoplay = OS.get_cmdline_user_args().has("--autoplay")
	auto_pounce_test = OS.get_cmdline_user_args().has("--pounce-test")
	for a in OS.get_cmdline_user_args():
		if a.begins_with("--shots="):
			shots_dir = a.substr(8)
	pit_poly = Pit.pit_polygon()
	backdrop = Backdrop.new()
	add_child(backdrop)
	_make_decor()
	settings = Settings.new()
	settings.load_settings()
	audio = Audio.new()
	add_child(audio)
	hud = Hud.new()
	hud.settings = settings
	hud.audio = audio
	add_child(hud)
	hud.perk_chosen.connect(_on_perk_chosen)
	hud.restart_pressed.connect(_on_restart)
	hud.pause_pressed.connect(_pause)
	hud.resume_pressed.connect(_resume)
	hud.settings_changed.connect(_apply_settings)
	_apply_settings()
	audio.start_music()
	_start_wave(0)


func _apply_settings() -> void:
	audio.apply_volumes(settings.master, settings.music, settings.sfx)
	hud.set_help_visible(settings.show_help)


func _pause() -> void:
	if phase != Phase.PLAY and phase != Phase.BANNER:
		return
	paused_from = phase
	phase = Phase.PAUSED
	pointer_down = false
	if clamped != null:
		_release_clamp("Let go")
	hud.show_pause()


func _resume() -> void:
	if phase != Phase.PAUSED:
		return
	settings.save_settings()
	hud.hide_pause()
	pointer_down = false
	gesture_used = true
	phase = paused_from


func _notification(what: int) -> void:
	# Pause when the phone's back button is pressed or the app goes to the background.
	if hud == null or settings == null:
		return
	if what == NOTIFICATION_WM_GO_BACK_REQUEST:
		if phase == Phase.PAUSED:
			_resume()
		else:
			_pause()
	elif what == NOTIFICATION_APPLICATION_PAUSED or what == NOTIFICATION_APPLICATION_FOCUS_OUT:
		if not autoplay:
			_pause()


func _make_decor() -> void:
	var tx := -10.0
	while tx < Pit.W + 10.0:
		if tx < Pit.RIM_L.x - 4.0 or tx > Pit.RIM_R.x + 4.0:
			var shade: float = randf()
			tufts.append({"x": tx, "h": randf_range(9.0, 26.0), "lean": randf_range(-4.0, 4.0),
				"c": Color(0.26, 0.45, 0.16).lerp(Color(0.5, 0.68, 0.28), shade), "ph": randf() * TAU,
				"flower": randf() < 0.07})
		tx += randf_range(4.0, 9.0)
	for i in 4:
		clouds.append({"x": randf_range(0.0, Pit.W), "y": randf_range(70.0, 300.0), "s": randf_range(0.7, 1.4), "v": randf_range(6.0, 14.0)})


# ======================================================================
# Waves
# ======================================================================

func _start_wave(i: int) -> void:
	wave_index = i
	phase = Phase.BANNER
	if autoplay:
		print("AUTOPLAY wave %d start, hp %d, eaten %d, escaped %d, perks %s" % [i + 1, hp, eaten_count, escaped_count, str(perks_taken)])
	var w: Dictionary = WAVES[i]
	day_target = 0.95 * float(i) / float(maxi(WAVES.size() - 1, 1))
	banner_timer = 4.5 if i == 0 else 3.5
	hud.show_banner("Wave %d" % (i + 1), String(w["tip"]))
	spawn_queue.clear()
	alarms.clear()
	alarm_used = false
	wave_time = 0.0
	var kinds: Array = []
	var keys := {"sugar": Bug.Kind.SUGAR, "carpenter": Bug.Kind.CARPENTER, "pill": Bug.Kind.PILL,
		"beetle": Bug.Kind.BEETLE, "spider": Bug.Kind.SPIDER}
	for key in keys:
		for n in int(w.get(key, 0)):
			kinds.append(keys[key])
	kinds.shuffle()
	if i == 0 and kinds.size() > 0:
		kinds[0] = Bug.Kind.SUGAR
	var at: float = 1.0
	for k in kinds:
		spawn_queue.append({"at": at, "kind": k, "side": -1 if randf() < 0.5 else 1, "bird": false, "alarm": false})
		at += float(w["gap"]) * randf_range(0.8, 1.25)
	for n in int(w.get("birds", 0)):
		spawn_queue.append({"at": randf_range(6.0, maxf(at, 8.0)), "bird": true})
	_sort_queue()


func _sort_queue() -> void:
	spawn_queue.sort_custom(func(a, b) -> bool: return float(a["at"]) < float(b["at"]))


func _wave_done() -> bool:
	return spawn_queue.is_empty() and alarms.is_empty() and bugs.is_empty() and bird.is_empty() and clamped == null


func _finish(won: bool) -> void:
	phase = Phase.OVER
	if clamped != null:
		clamped = null
	var names: Array = []
	for id in perks_taken:
		names.append(Perks.perk_name(String(id)))
	var perk_text := "none"
	if names.size() > 0:
		perk_text = ", ".join(PackedStringArray(names))
	var body := "Bugs eaten: %d\nEscaped: %d\nChitin: %d    Amber: %d\nWaves cleared: %d of %d\nPerks: %s" % [
		eaten_count, escaped_count, chitin, amber, wave_index + (1 if won else 0), WAVES.size(), perk_text]
	hud.show_results("Pit cleared!" if won else "The larva fell", body)
	audio.play("win" if won else "lose", 0.0)
	if autoplay:
		print("AUTOPLAY finished, won=%s, damage taken %d, run time %d s, events %s\n%s" % [str(won), damage_taken, int(time), str(auto_events), body])
	_vibrate(120)


func _on_restart() -> void:
	settings.save_settings()
	get_tree().reload_current_scene()


# ======================================================================
# Main loop
# ======================================================================

func _process(delta: float) -> void:
	delta = minf(delta, 0.05)
	time += delta
	match phase:
		Phase.BANNER:
			banner_timer -= delta
			if banner_timer <= 0.0:
				hud.hide_banner()
				phase = Phase.PLAY
				audio.play("wave_start", 0.0)
		Phase.PLAY:
			_update_play(delta)
		_:
			pass
	if phase != Phase.DRAFT and phase != Phase.PAUSED:
		_update_fx(delta)
	if absf(day_now - day_target) > 0.0005:
		day_now = move_toward(day_now, day_target, delta * 0.08)
		backdrop.set_day(day_now)
	if shake > 0.1 and settings.screen_shake:
		position = Vector2(randf_range(-shake, shake), randf_range(-shake, shake))
	else:
		position = Vector2.ZERO
	var goal: float = float(BAR_GOALS[mini(bar_goal_index, BAR_GOALS.size() - 1)])
	if shots_dir != "":
		shot_timer -= delta
		if shot_timer <= 0.0:
			shot_timer = 1.5
			var img: Image = get_viewport().get_texture().get_image()
			img.save_png("%s/shot_%04d.png" % [shots_dir, int(time * 10.0)])
	hud.update_stats(hp, max_hp, wave_index + 1, WAVES.size(), chitin, amber, bar_value, goal)
	queue_redraw()


func _update_play(delta: float) -> void:
	wave_time += delta
	if autoplay:
		_autoplay(delta)

	# spawns
	while not spawn_queue.is_empty() and float(spawn_queue[0]["at"]) <= wave_time:
		var s: Dictionary = spawn_queue.pop_front()
		if s["bird"]:
			if bird.is_empty():
				_start_bird()
			else:
				s["at"] = wave_time + 3.0
				spawn_queue.append(s)
				_sort_queue()
				break
		else:
			var b = Bug.new(int(s["kind"]), int(s["side"]))
			b.is_alarm = bool(s["alarm"])
			bugs.append(b)

	# escape alarm: the scout comes back with 3 soldiers
	for i in range(alarms.size() - 1, -1, -1):
		alarms[i]["t"] = float(alarms[i]["t"]) - delta
		if float(alarms[i]["t"]) <= 0.0:
			var side: int = int(alarms[i]["side"])
			spawn_queue.append({"at": wave_time, "kind": Bug.Kind.SUGAR, "side": side, "bird": false, "alarm": true})
			for k in 3:
				spawn_queue.append({"at": wave_time + 1.2 * (k + 1), "kind": Bug.Kind.CARPENTER, "side": side, "bird": false, "alarm": true})
			_sort_queue()
			alarms.remove_at(i)
			_popup(Vector2(360, Pit.SURFACE_Y - 60), "Soldiers incoming!", Color(1.0, 0.5, 0.4))

	# larva timers
	if overheat_timer > 0.0:
		overheat_timer -= delta
		if overheat_timer <= 0.0:
			heat = 1.0
	else:
		heat = maxf(0.0, heat - HEAT_DRAIN * delta)
	if hunker_timer > 0.0:
		hunker_timer -= delta
		if hunker_timer <= 0.0:
			hunker_cooldown = HUNKER_COOLDOWN
	else:
		hunker_cooldown = maxf(0.0, hunker_cooldown - delta)
	snap_timer = maxf(0.0, snap_timer - delta)
	bird_cooldown = maxf(0.0, bird_cooldown - delta)

	# hold to clamp
	if pointer_down and not gesture_used and clamped == null:
		if time - press_time >= HOLD_TIME and press_pos.distance_to(cur_pos) < HOLD_SLOP:
			gesture_used = true
			_try_clamp()

	# flick hits land after the sand travels
	for i in range(pending_hits.size() - 1, -1, -1):
		var h: Dictionary = pending_hits[i]
		if float(h["at"]) <= time:
			pending_hits.remove_at(i)
			_resolve_flick(h)

	# bugs
	var slide_mult: float = 1.25 if _has("glass") else 1.0
	var quick: bool = _has("quicksand")
	for b in bugs:
		if b.state == Bug.State.CLAMPED:
			b.anim += delta
			continue
		var was_sliding: bool = b.state == Bug.State.SLIDE
		var prev_state: int = b.state
		b.update(delta, slide_mult, quick)
		if was_sliding and b.state == Bug.State.DAZED:
			_vibrate(20)
		if b.kind == Bug.Kind.SPIDER:
			if b.thud:
				_spawn_ripple(b)
			if b.state == Bug.State.CROUCH and prev_state != Bug.State.CROUCH:
				audio.play("spider_warn", 0.05)
				_vibrate(40)
				_popup(b.position() + Vector2(0, -50), "Crouching!", Color(1.0, 0.4, 0.4))
			if b.pounce_ready:
				b.pounce_ready = false
				_spider_pounce(b)
		elif b.state == Bug.State.APPROACH:
			b.step_timer -= delta
			if b.step_timer <= 0.0:
				b.step_timer = b.ripple_interval()
				_spawn_ripple(b)
		if b.escaped and not b.escape_counted:
			b.escape_counted = true
			escaped_count += 1
			_popup(Pit.rim(b.side) + Vector2(0, -40), "Escaped", Color(1.0, 0.6, 0.5))
			audio.play("escape", 0.05)
			if b.kind == Bug.Kind.SUGAR and not b.is_alarm and not alarm_used:
				alarm_used = true
				alarms.append({"t": ALARM_DELAY, "side": b.side})
				_popup(Vector2(360, Pit.SURFACE_Y - 100), "A scout got away...", Color(1.0, 0.7, 0.5))
	bugs = bugs.filter(func(x) -> bool: return x.state != Bug.State.GONE)

	if clamped != null:
		_update_drag(delta)

	_update_bird(delta)

	if phase == Phase.PLAY and _wave_done():
		if wave_index + 1 < WAVES.size():
			audio.play("wave_clear", 0.0)
			_start_wave(wave_index + 1)
		else:
			_finish(true)


func _update_fx(delta: float) -> void:
	shake = maxf(0.0, shake - 40.0 * delta)
	gulp_t = maxf(0.0, gulp_t - delta)
	for cl in clouds:
		cl["x"] = float(cl["x"]) + float(cl["v"]) * delta
		if float(cl["x"]) > Pit.W + 160.0:
			cl["x"] = -160.0
			cl["y"] = randf_range(70.0, 300.0)
	for i in range(bursts.size() - 1, -1, -1):
		bursts[i]["life"] = float(bursts[i]["life"]) - delta
		if float(bursts[i]["life"]) <= 0.0:
			bursts.remove_at(i)
	# loose sand trickles down the slopes now and then, and behind sliding bugs
	trickle_timer -= delta
	if trickle_timer <= 0.0:
		trickle_timer = randf_range(0.12, 0.35)
		trickles.append({"side": -1 if randf() < 0.5 else 1, "t": randf_range(0.0, 0.3), "v": randf_range(0.25, 0.5), "o": randf_range(-2.0, 2.0)})
	for b in bugs:
		if b.state == Bug.State.SLIDE and randf() < 0.5:
			trickles.append({"side": b.side, "t": b.t, "v": randf_range(0.6, 1.0), "o": randf_range(-3.0, 3.0)})
	for i in range(trickles.size() - 1, -1, -1):
		trickles[i]["t"] = float(trickles[i]["t"]) + float(trickles[i]["v"]) * delta
		trickles[i]["v"] = float(trickles[i]["v"]) + 0.4 * delta
		if float(trickles[i]["t"]) >= 0.97:
			trickles.remove_at(i)
	antenna_glow = maxf(0.0, antenna_glow - 2.5 * delta)
	damage_flash = maxf(0.0, damage_flash - delta)
	var target_hunker: float = 1.0 if hunker_timer > 0.0 else 0.0
	hunker_amount = move_toward(hunker_amount, target_hunker, delta * 7.0)
	var target_open: float = 0.15 if (snap_timer > 0.0 or clamped != null) else 1.0
	mandible_open = move_toward(mandible_open, target_open, delta * (14.0 if target_open < mandible_open else 4.0))

	var antenna: Vector2 = _antenna_point()
	for i in range(ripples.size() - 1, -1, -1):
		var r: Dictionary = ripples[i]
		r["r"] = float(r["r"]) + float(r["speed"]) * delta
		if not r["hit"] and float(r["r"]) >= (r["o"] as Vector2).distance_to(antenna):
			r["hit"] = true
			antenna_glow = maxf(antenna_glow, float(r["glow"]))
			_vibrate(int(r["buzz"]))
			if r.has("sound"):
				audio.play(String(r["sound"]), 0.12, float(r.get("pitch", 1.0)), float(r.get("db", 0.0)))
		if float(r["r"]) > float(r["max"]):
			ripples.remove_at(i)

	for i in range(dust.size() - 1, -1, -1):
		dust[i]["life"] = float(dust[i]["life"]) - delta
		if float(dust[i]["life"]) <= 0.0:
			dust.remove_at(i)

	for i in range(grains.size() - 1, -1, -1):
		var g: Dictionary = grains[i]
		var v: Vector2 = g["v"]
		v.y += 1800.0 * delta
		g["v"] = v
		g["p"] = (g["p"] as Vector2) + v * delta
		g["life"] = float(g["life"]) - delta
		if float(g["life"]) <= 0.0:
			grains.remove_at(i)

	for i in range(popups.size() - 1, -1, -1):
		popups[i]["life"] = float(popups[i]["life"]) - delta
		popups[i]["p"] = (popups[i]["p"] as Vector2) + Vector2(0, -40.0 * delta)
		if float(popups[i]["life"]) <= 0.0:
			popups.remove_at(i)


# ======================================================================
# Input: one pointer, touch on phones and mouse on PC (touch emulation)
# ======================================================================

func _input(event) -> void:
	if event is InputEventKey:
		if event.pressed and not event.echo:
			_on_key(event.keycode)
		return
	if phase != Phase.PLAY:
		return
	if event is InputEventScreenTouch:
		if event.index != 0:
			return
		if event.pressed:
			_pointer_press(event.position)
		else:
			_pointer_release(event.position)
	elif event is InputEventScreenDrag:
		if event.index != 0:
			return
		_pointer_move(event.position)


func _on_key(code: int) -> void:
	if code == KEY_ESCAPE or code == KEY_P:
		if phase == Phase.PAUSED:
			_resume()
		else:
			_pause()
		return
	if phase == Phase.OVER and (code == KEY_R or code == KEY_ENTER):
		_on_restart()
		return
	if phase != Phase.PLAY:
		return
	match code:
		KEY_A, KEY_LEFT:
			_flick(-1)
		KEY_D, KEY_RIGHT:
			_flick(1)
		KEY_W, KEY_UP:
			_flick(0)
		KEY_SPACE, KEY_S, KEY_DOWN:
			_hunker()
		_:
			pass


func _pointer_press(pos: Vector2) -> void:
	if pos.y < 130.0:
		return
	if clamped != null:
		pointer_down = true
		press_pos = pos
		cur_pos = pos
		press_time = time
		gesture_used = true
		if clamped.kind == Bug.Kind.PILL and not clamped.cracked:
			_crack_tap()
		else:
			clamp_hold = true
		return
	pointer_down = true
	press_pos = pos
	cur_pos = pos
	press_time = time
	gesture_used = false


func _pointer_move(pos: Vector2) -> void:
	cur_pos = pos
	if not pointer_down or gesture_used or clamped != null:
		return
	var d: Vector2 = pos - press_pos
	if time - press_time > SWIPE_TIME:
		return
	var swipe: float = SWIPE_DIST * settings.swipe_scale()
	if d.y <= -swipe:
		gesture_used = true
		var aim: int = 0
		if absf(d.x) > absf(d.y) * 0.35:
			aim = 1 if d.x > 0.0 else -1
		_flick(aim)
	elif d.y >= swipe * 1.2 and absf(d.y) > absf(d.x):
		gesture_used = true
		_hunker()


func _pointer_release(pos: Vector2) -> void:
	if not pointer_down:
		return
	pointer_down = false
	cur_pos = pos
	if clamped != null:
		if clamp_hold:
			_release_clamp("Let go")
		return
	if gesture_used:
		return
	if time - press_time < HOLD_TIME and press_pos.distance_to(pos) < HOLD_SLOP:
		if time - last_tap_time <= DOUBLE_TAP:
			last_tap_time = -10.0
			_hunker()
		else:
			last_tap_time = time


# ======================================================================
# Larva actions
# ======================================================================

func _flick(aim: int) -> void:
	if hunker_timer > 0.0 or clamped != null:
		return
	if overheat_timer > 0.0:
		_popup(Pit.VERTEX + Vector2(0, -110), "Too hot!", Color(1.0, 0.55, 0.2))
		audio.play("too_hot")
		return
	flick_count += 1
	audio.play("flick", 0.1)
	heat += 1.0
	var power: int = 1
	if acid_charge > 0:
		acid_charge -= 1
		power = 2
	var target = _pick_flick_target(aim)
	var side: int = aim
	var land: Vector2
	if target != null:
		side = target.side
		land = target.position()
	else:
		if side == 0:
			side = -1 if randf() < 0.5 else 1
		land = Pit.slope_point(side, 0.45)
	_spawn_grains(_mandible_tip(), land, 18, Color(0.75, 1.0, 0.4) if power > 1 else Color(0.93, 0.82, 0.58))
	_add_dust(Pit.rim(side).x + side * -40.0, DUST_FLICK * _dust_mult(), 42.0)
	pending_hits.append({"at": time + FLICK_TRAVEL, "target": target, "side": side, "count": flick_count, "land": land, "power": power})
	snap_timer = maxf(snap_timer, 0.08)
	shake = maxf(shake, 3.0)
	_vibrate(18)
	if heat >= HEAT_CAP:
		_overheat()


func _pick_flick_target(aim: int):
	var best = null
	var best_score: float = -1.0
	for b in bugs:
		if not b.hittable():
			continue
		if aim != 0 and b.side != aim:
			continue
		var score: float = b.t + (0.5 if b.grip < b.max_grip else 0.0)
		if b.kind == Bug.Kind.BEETLE and b.rear_turned:
			# a beetle with its tail up is picked only when nothing else is there
			score -= 2.0
		if score > best_score:
			best_score = score
			best = b
	if best == null and aim != 0:
		return _pick_flick_target(0)
	return best


func _resolve_flick(h: Dictionary) -> void:
	var count: int = int(h["count"])
	var target = h["target"]
	var power: int = int(h.get("power", 1))
	audio.play("sand_hit", 0.12)
	_burst(h["land"], Color(0.98, 0.9, 0.7) if power == 1 else Color(0.75, 1.0, 0.4), 22.0, 6)
	if _has("landslide") and count % 4 == 0:
		_popup(Vector2(360, Pit.SURFACE_Y + 60), "Landslide!", Color(1.0, 0.85, 0.5))
		audio.play("loose", 0.05, 0.8, 3.0)
		shake = maxf(shake, 9.0)
		for b in bugs:
			if b.hittable():
				_spawn_grains(b.position() + Vector2(0, -60), b.position(), 6)
				if b.kind == Bug.Kind.BEETLE and b.rear_turned:
					_acid_spray(b)
				elif b.hit(power):
					_on_knocked(b)
		return
	if target == null or not bugs.has(target):
		return
	if target.kind == Bug.Kind.BEETLE and target.rear_turned and target.hittable():
		_acid_spray(target)
		return
	if _has("static") and count % 5 == 0:
		if target.knock_loose():
			_popup(target.position() + Vector2(0, -40), "Zap!", Color(0.6, 0.9, 1.0))
			_on_knocked(target)
		return
	if target.hit(power):
		_on_knocked(target)
	elif target.hittable():
		_popup(target.position() + Vector2(0, -36), "Gripping", Color(0.9, 0.9, 0.9))


func _on_knocked(b) -> void:
	_popup(b.position() + Vector2(0, -40), "Loose!", Color(1.0, 0.9, 0.5))
	_burst(b.position() + Vector2(0, -8), Color(1.0, 0.92, 0.55), 38.0, 10)
	audio.play("loose", 0.1, 1.0 if b.kind == Bug.Kind.SUGAR else 0.85)
	if b.kind == Bug.Kind.PILL:
		audio.play("curl", 0.06)
	var dir: Vector2 = (Pit.VERTEX - Pit.rim(b.side)).normalized()
	for k in 8:
		grains.append({"p": b.position() + Vector2(randf_range(-10, 10), -4), "v": dir * randf_range(200, 420) + Vector2(0, -200), "life": randf_range(0.3, 0.5)})
	_vibrate(30)


func _overheat() -> void:
	heat = HEAT_CAP
	overheat_timer = OVERHEAT_LOCK
	_add_dust(Pit.VERTEX.x, DUST_PLUME * _dust_mult(), 120.0)
	_popup(Pit.VERTEX + Vector2(0, -130), "Overheated!", Color(1.0, 0.45, 0.15))
	audio.play("overheat", 0.04)
	_vibrate(80)
	if bird.is_empty() and bird_cooldown <= 0.0:
		_start_bird()


func _hunker() -> void:
	if hunker_timer > 0.0 or hunker_cooldown > 0.0:
		return
	if clamped != null:
		_release_clamp("Let go")
	hunker_timer = HUNKER_TIME
	_vibrate(25)
	audio.play("hunker", 0.08)


func _try_clamp() -> void:
	if hunker_timer > 0.0 or snap_timer > 0.0:
		return
	snap_timer = SNAP_COOLDOWN
	var best = null
	for b in bugs:
		if b.in_strike_zone() and (best == null or b.t > best.t):
			best = b
	if best == null:
		_popup(Pit.VERTEX + Vector2(0, -110), "Snap!", Color(0.8, 0.8, 0.8))
		_vibrate(10)
		audio.play("snap_miss", 0.1)
		return
	_vibrate(45)
	audio.play("snap", 0.06, 1.0 if best.kind == Bug.Kind.SUGAR else 0.88)
	_burst(_mandible_tip(), Color(1, 1, 1), 34.0, 8)
	if best.kind == Bug.Kind.SPIDER and best.state == Bug.State.CROUCH:
		_popup(best.position() + Vector2(0, -50), "Got it first!", Color(0.7, 1.0, 0.6))
	shake = maxf(shake, 5.0)
	if _has("serrated") and best.kind == Bug.Kind.SUGAR:
		_popup(Pit.VERTEX + Vector2(0, -110), "Serrated!", Color(1.0, 0.4, 0.4))
		_eat(best)
		return
	clamped = best
	best.state = Bug.State.CLAMPED
	best.hopping = false
	best.hop_h = 0.0
	drag_progress = 0.0
	drag_break = 0.0
	clamp_hold = true
	crack_hits = 0
	crack_needed = CRACK_TAPS_MOLTEN if _has("molten") else CRACK_TAPS
	if best.kind == Bug.Kind.PILL:
		best.curled = true
		best.cracked = false
		clamp_hold = false
		_popup(Pit.VERTEX + Vector2(0, -110), "Tap fast to crack it!", Color(0.8, 0.9, 1.0))
	drag_side = -1 if randf() < 0.5 else 1
	drag_flip_timer = _flip_interval(best)
	drag_dust_timer = 0.0


func _flip_interval(b) -> float:
	var range_s: Array = b.stat("flip")
	var base: float = randf_range(float(range_s[0]), float(range_s[1]))
	return base * (1.4 if _has("paralytic") else 1.0)


func _crack_tap() -> void:
	var b = clamped
	crack_hits += 1
	audio.play("crack_tap", 0.1, 1.0 + 0.05 * crack_hits)
	_vibrate(15)
	shake = maxf(shake, 3.0)
	b.flash = 0.12
	_spawn_grains(_mandible_tip(), _mandible_tip() + Vector2(randf_range(-30, 30), -20), 3)
	if crack_hits >= crack_needed:
		_count_event("shell_cracked")
		b.cracked = true
		drag_break = 0.0
		_burst(_mandible_tip(), Color(0.85, 0.88, 0.95), 46.0, 12)
		audio.play("shell_break", 0.05)
		_vibrate(50)
		shake = maxf(shake, 7.0)
		_popup(Pit.VERTEX + Vector2(0, -160), "Cracked! Hold and drag", Color(1.0, 0.95, 0.6))


func _update_drag(delta: float) -> void:
	var b = clamped
	if b.kind == Bug.Kind.PILL and not b.cracked:
		# tap phase: the bug wriggles inside its shell until you crack it
		drag_break += CRACK_BREAK_RATE * delta
		if drag_break >= 1.0:
			_release_clamp("Rolled free!")
		return
	var off: Vector2 = cur_pos - press_pos
	var pulling: bool = pointer_down and off.y > 35.0
	var steer: int = 0
	if absf(off.x) > 30.0:
		steer = 1 if off.x > 0.0 else -1
	drag_flip_timer -= delta
	if drag_flip_timer <= 0.0:
		drag_side = -drag_side
		drag_flip_timer = _flip_interval(b)
	var rate: float = float(b.stat("drag"))
	if _has("paralytic"):
		rate *= 1.4
	if pulling:
		var mult: float = 1.0
		if steer == drag_side:
			mult = DRAG_STEER_BONUS
			drag_break = maxf(0.0, drag_break - 0.2 * delta)
		elif steer == -drag_side:
			mult = DRAG_STEER_WRONG
			drag_break += DRAG_BREAK_RATE * delta
		drag_progress += rate * mult * delta
	else:
		drag_break += DRAG_BREAK_RATE * delta
	drag_dust_timer -= delta
	if drag_dust_timer <= 0.0:
		drag_dust_timer = 0.5
		audio.play("thrash", 0.18, 1.0 if b.kind == Bug.Kind.SUGAR else 0.8)
		_add_dust(Pit.VERTEX.x + randf_range(-60, 60), DUST_DRAG * _dust_mult(), 28.0)
	if drag_progress >= 1.0:
		clamped = null
		_eat(b)
	elif drag_break >= 1.0:
		_release_clamp("Broke free!")


func _release_clamp(msg: String) -> void:
	var b = clamped
	clamped = null
	if b == null:
		return
	clamp_hold = false
	b.t = 0.86
	b.grip = b.max_grip
	b.flash = 0.3
	b.curled = false
	if b.kind == Bug.Kind.SPIDER:
		b.leap_out()
	else:
		b.state = Bug.State.CLIMB
	_popup(Pit.VERTEX + Vector2(0, -110), msg, Color(1.0, 0.7, 0.5))
	audio.play("snap_miss", 0.1, 0.8)


func _eat(b) -> void:
	b.state = Bug.State.GONE
	clamp_hold = false
	eaten_count += 1
	var bio: int = int(b.stat("bio"))
	var chit: int = int(b.stat("chitin"))
	chitin += chit
	var amb: int = int(b.stat("amber"))
	if amb > 0:
		amber += amb
		_popup(Pit.VERTEX + Vector2(0, -150), "+%d amber" % amb, Color(1.0, 0.75, 0.25))
		audio.play("amber", 0.02)
	_count_event("ate_" + b.bug_name())
	if b.kind == Bug.Kind.BEETLE:
		acid_charge = ACID_FLICKS
		_popup(Pit.VERTEX + Vector2(0, -190), "Acid: %d strong flicks" % ACID_FLICKS, Color(0.75, 1.0, 0.4))
		audio.play("acid_ready", 0.02)
	heat = maxf(0.0, heat - 1.0)
	if _has("vampiric"):
		heat = 0.0
		overheat_timer = 0.0
		hp = mini(max_hp, hp + 1)
	_popup(Pit.VERTEX + Vector2(0, -80), "+%d biomass" % bio, Color(0.6, 1.0, 0.5))
	_burst(_mandible_tip() + Vector2(0, 20), Color(0.6, 1.0, 0.5), 50.0, 12)
	gulp_t = 0.35
	audio.play("gulp", 0.06, 1.0 if b.kind == Bug.Kind.SUGAR else 0.8)
	_vibrate(60)
	_add_biomass(bio)


func _add_biomass(n: int) -> void:
	bar_value += n
	var goal: float = float(BAR_GOALS[mini(bar_goal_index, BAR_GOALS.size() - 1)])
	if bar_value >= goal:
		var options: Array = Perks.choices(perks_taken, 3)
		if options.is_empty():
			bar_value = goal
			return
		bar_value -= goal
		bar_goal_index += 1
		if clamped != null:
			_release_clamp("Let go")
		phase = Phase.DRAFT
		pointer_down = false
		hud.show_draft(options)
		audio.play("perk_open", 0.0)
		if autoplay:
			_on_perk_chosen.call_deferred(String(options[0]["id"]))


func _on_perk_chosen(id: String) -> void:
	perks_taken.append(id)
	if id == "carapace":
		max_hp += 2
		hp = mini(max_hp, hp + 2)
	hud.hide_draft()
	audio.play("perk_pick", 0.0)
	pointer_down = false
	gesture_used = true
	_popup(Vector2(360, 700), Perks.perk_name(id), Color(0.7, 1.0, 0.6))
	phase = Phase.PLAY


func _damage(n: int) -> void:
	damage_taken += n
	hp -= n
	if autoplay:
		# the CI self-play keeps going so every wave gets exercised
		hp = maxi(hp, 1)
	damage_flash = 0.45
	shake = maxf(shake, 14.0)
	audio.play("hurt", 0.05)
	_vibrate(150)
	_popup(Pit.VERTEX + Vector2(0, -150), "-%d HP" % n, Color(1.0, 0.3, 0.3))
	_burst(Pit.VERTEX + Vector2(0, -10), Color(1.0, 0.35, 0.3), 70.0, 12)
	if hp <= 0:
		hp = 0
		_finish(false)


func _count_event(key: String) -> void:
	if autoplay:
		auto_events[key] = int(auto_events.get(key, 0)) + 1


func _has(id: String) -> bool:
	return perks_taken.has(id)


func _dust_mult() -> float:
	return 0.4 if _has("silent") else 1.0


# ======================================================================
# Beetle acid and spider pounce
# ======================================================================

func _acid_spray(b) -> void:
	_count_event("acid")
	b.flash = 0.3
	b.turn_timer = minf(b.turn_timer, 0.4)
	audio.play("acid", 0.05)
	var from: Vector2 = b.position() + Vector2(0, -10)
	_burst(from, Color(0.75, 1.0, 0.3), 30.0, 8)
	for k in 14:
		var dest: Vector2 = Pit.VERTEX + Vector2(randf_range(-30, 30), randf_range(-50, -10))
		var v: Vector2 = (dest - from) / 0.35 - Vector2(0, 1800.0) * 0.35 * 0.5
		grains.append({"p": from, "v": v * randf_range(0.9, 1.1), "life": 0.4, "c": Color(0.7, 1.0, 0.3)})
	if hunker_timer > 0.0:
		_popup(Pit.VERTEX + Vector2(0, -150), "Acid missed", Color(0.75, 1.0, 0.5))
		return
	if _has("molten"):
		_popup(Pit.VERTEX + Vector2(0, -150), "Acid sizzles off", Color(0.75, 1.0, 0.5))
		return
	_popup(b.position() + Vector2(0, -50), "Acid spray!", Color(0.75, 1.0, 0.3))
	_damage(1)


func _spider_pounce(b) -> void:
	if phase != Phase.PLAY:
		return
	_count_event("pounce")
	if autoplay:
		print("AUTOPLAY pounce at %.1f s, hunkered %s, clamping %s" % [time, str(hunker_timer > 0.0), str(clamped != null)])
	if hunker_timer > 0.0:
		_count_event("pounce_dodged")
		b.land_dazed()
		_popup(Pit.VERTEX + Vector2(0, -150), "Dodged! Clamp it now", Color(0.6, 1.0, 0.9))
		audio.play("safe", 0.0)
		_vibrate(40)
		return
	audio.play("bite", 0.05)
	_popup(Pit.VERTEX + Vector2(0, -190), "Spider bite!", Color(1.0, 0.35, 0.35))
	if clamped != null:
		_release_clamp("Dropped it!")
	_damage(1)
	b.leap_out()


# ======================================================================
# Bird hazard
# ======================================================================

func _start_bird() -> void:
	bird = {"state": "warn", "timer": BIRD_WARN, "x": 360.0 + randf_range(-80.0, 80.0), "hit": false}
	audio.play("bird_warn", 0.06)
	ripples.append({"o": Vector2(float(bird["x"]), Pit.SURFACE_Y + 20.0), "r": 0.0, "speed": 700.0, "w": 9.0,
		"c": Color(1.0, 0.85, 0.7), "max": 900.0, "hit": false, "glow": 1.0, "buzz": 90})
	shake = maxf(shake, 6.0)


func _update_bird(delta: float) -> void:
	if bird.is_empty():
		return
	bird["timer"] = float(bird["timer"]) - delta
	var st: String = bird["state"]
	if st == "warn" and float(bird["timer"]) <= 0.0:
		if _dust_active():
			bird["state"] = "peck"
			bird["timer"] = 0.55
		else:
			bird["state"] = "leave"
			bird["timer"] = 0.8
			_popup(Vector2(float(bird["x"]), Pit.SURFACE_Y - 60), "No dust, the bird moved on", Color(0.85, 0.9, 1.0))
	elif st == "peck":
		if not bird["hit"] and float(bird["timer"]) <= 0.3:
			bird["hit"] = true
			_bird_strike()
		if float(bird["timer"]) <= 0.0:
			bird["state"] = "retract"
			bird["timer"] = 0.35
	elif st == "retract" and float(bird["timer"]) <= 0.0:
		bird["state"] = "leave"
		bird["timer"] = 0.6
	elif st == "leave" and float(bird["timer"]) <= 0.0:
		bird = {}
		bird_cooldown = BIRD_COOLDOWN


func _bird_strike() -> void:
	shake = maxf(shake, 12.0)
	audio.play("peck", 0.05)
	if hunker_timer > 0.0:
		_popup(Pit.VERTEX + Vector2(0, -150), "Safe! +%d" % SURVIVAL_BONUS, Color(0.6, 1.0, 0.9))
		audio.play("safe", 0.0)
		_vibrate(40)
		_add_biomass(SURVIVAL_BONUS)
		return
	var dmg: int = 1
	if clamped != null:
		dmg = 2
		_release_clamp("Dropped it!")
	_damage(dmg)


func _dust_active() -> bool:
	return not dust.is_empty()


# ======================================================================
# Effects helpers
# ======================================================================

## Ripple look per kind: speed, width, colour, antenna glow, vibration ms, sound, pitch, extra dB.
const RIPPLE_STYLE := [
	[520.0, 2.0, Color(1.0, 0.85, 0.45), 0.55, 12, "ripple_light", 1.0, 0.0],
	[330.0, 6.0, Color(1.0, 0.55, 0.35), 1.0, 35, "ripple_heavy", 1.0, 0.0],
	[240.0, 4.0, Color(0.72, 0.78, 0.9), 0.45, 18, "ripple_heavy", 0.6, -7.0],
	[450.0, 3.0, Color(0.75, 1.0, 0.45), 0.6, 15, "bubble", 1.0, 0.0],
	[620.0, 9.0, Color(0.95, 0.45, 0.95), 1.0, 70, "spider_thud", 1.0, 0.0],
]


func _spawn_ripple(b) -> void:
	var origin := Vector2(clampf(b.x, 0.0, Pit.W), Pit.SURFACE_Y + 30.0)
	if b.state != Bug.State.APPROACH:
		origin = b.position()
	var st: Array = RIPPLE_STYLE[b.kind]
	ripples.append({
		"o": origin, "r": 0.0,
		"speed": st[0],
		"w": st[1],
		"c": st[2],
		"max": origin.distance_to(_antenna_point()) + 40.0,
		"hit": false,
		"glow": st[3],
		"buzz": st[4],
		"sound": st[5],
		"pitch": st[6],
		"db": st[7],
	})


func _add_dust(x: float, life: float, size: float) -> void:
	dust.append({"x": x, "life": life, "max": life, "size": size})


func _spawn_grains(from: Vector2, to: Vector2, n: int, col: Color = Color(0.93, 0.82, 0.58)) -> void:
	var travel: float = FLICK_TRAVEL
	var g := Vector2(0, 1800.0)
	for k in n:
		var dest: Vector2 = to + Vector2(randf_range(-18, 18), randf_range(-10, 6))
		var v: Vector2 = (dest - from) / travel - g * travel * 0.5
		grains.append({"p": from + Vector2(randf_range(-6, 6), 0), "v": v * randf_range(0.92, 1.08), "life": travel + randf_range(0.05, 0.2), "c": col})


func _popup(p: Vector2, text: String, col: Color) -> void:
	popups.append({"p": p, "text": text, "c": col, "life": 1.2})


## A quick ring with flying shards, for hits, snaps, eating and damage.
func _burst(p: Vector2, col: Color, size: float, shards: int) -> void:
	var dirs: Array = []
	for k in shards:
		var a: float = TAU * float(k) / float(shards) + randf_range(-0.3, 0.3)
		dirs.append(Vector2(cos(a), sin(a)) * randf_range(0.6, 1.0))
	bursts.append({"p": p, "c": col, "s": size, "life": 0.35, "max": 0.35, "dirs": dirs})


func _vibrate(ms: int) -> void:
	if ms > 0 and settings.vibration:
		Input.vibrate_handheld(ms)


func _antenna_point() -> Vector2:
	return Pit.VERTEX + Vector2(0, -28)


func _mandible_tip() -> Vector2:
	return Pit.VERTEX + Vector2(0, -46)


# ======================================================================
# Drawing
# ======================================================================

func _draw() -> void:
	var W: float = Pit.W
	var H: float = Pit.H
	var sy: float = Pit.SURFACE_Y
	var night: float = clampf((day_now - 0.6) / 0.4, 0.0, 1.0)
	# clouds drifting across the sky
	var cloud_c := Color(1, 1, 1, 0.55).lerp(Color(0.95, 0.6, 0.55, 0.45), clampf(day_now * 1.4, 0.0, 1.0)).lerp(Color(0.4, 0.4, 0.6, 0.25), night)
	for cl in clouds:
		var cp := Vector2(float(cl["x"]), float(cl["y"]))
		var cs: float = cl["s"]
		for k in 5:
			var off := Vector2((k - 2) * 26.0 * cs, -absf(k - 2.0) * -6.0 * cs - (14.0 * cs if k == 2 else 0.0))
			draw_circle(cp + off, (24.0 - absf(k - 2.0) * 4.0) * cs, cloud_c)
	# ripples through the soil
	for rp in ripples:
		var a: float = 1.0 - float(rp["r"]) / float(rp["max"])
		var c: Color = rp["c"]
		c.a = clampf(a, 0.0, 1.0) * 0.85
		var glow: Color = c
		glow.a *= 0.25
		_draw_soil_ring(rp["o"], float(rp["r"]), glow, float(rp["w"]) * 3.0)
		_draw_soil_ring(rp["o"], float(rp["r"]), c, float(rp["w"]))
	# sand trickling down the slopes
	for tr in trickles:
		var tp: Vector2 = Pit.slope_point(int(tr["side"]), float(tr["t"])) + Vector2(float(tr["o"]), -3.0)
		draw_circle(tp, 1.8, Color(0.98, 0.9, 0.7, 0.85))
	# grass blades swaying in the wind
	for tf in tufts:
		var bx: float = tf["x"]
		var hh: float = tf["h"]
		var sway: float = sin(time * 1.7 + float(tf["ph"])) * 3.0 + float(tf["lean"])
		var gc: Color = (tf["c"] as Color).lerp(Color(0.1, 0.14, 0.12), night * 0.7)
		draw_line(Vector2(bx, sy), Vector2(bx + sway, sy - hh), gc, 2.0)
		draw_line(Vector2(bx + 2.0, sy), Vector2(bx + 2.0 + sway * 1.3 + 3.0, sy - hh * 0.65), gc.lightened(0.12), 1.6)
		if tf["flower"]:
			draw_circle(Vector2(bx + sway, sy - hh), 3.2, Color(1.0, 0.9, 0.35).lerp(Color(0.5, 0.45, 0.4), night * 0.6))
	# bird shadow
	if not bird.is_empty():
		_draw_bird_shadow()
	# bugs, each with a soft contact shadow
	for b in bugs:
		if b == clamped:
			continue
		var bp: Vector2 = b.position()
		var ground: Vector2 = bp + Vector2(0, b.hop_h)
		var lift: float = clampf(b.hop_h / 60.0, 0.0, 1.0)
		var rot: float = 0.0 if (b.state == Bug.State.APPROACH or b.state == Bug.State.LEAVE) else Pit.slope_angle(b.side)
		if b.side > 0 and rot != 0.0:
			rot += PI
		draw_set_transform(ground + Vector2(0, 2), rot, Vector2(16.0 * b.scale_factor() * (1.0 - lift * 0.4), 4.0))
		draw_circle(Vector2.ZERO, 1.0, Color(0, 0, 0, 0.28 * (1.0 - lift * 0.6)))
		draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)
		b.draw(self, bp, b.heading())
	# larva and the clamped bug
	_draw_larva()
	# sand grains
	for g in grains:
		var gcol: Color = g.get("c", Color(0.93, 0.82, 0.58))
		draw_circle(g["p"], 3.0, Color(gcol.darkened(0.45), 0.5))
		draw_circle(g["p"], 2.2, gcol)
	# hit bursts
	for bs in bursts:
		var k: float = 1.0 - float(bs["life"]) / float(bs["max"])
		var bc: Color = bs["c"]
		var size: float = bs["s"]
		draw_arc(bs["p"], size * (0.3 + 0.7 * k), 0.0, TAU, 28, Color(bc, (1.0 - k) * 0.8), 4.0 * (1.0 - k) + 1.0)
		for dvec in bs["dirs"]:
			var dv: Vector2 = dvec
			var a: Vector2 = bs["p"] + dv * size * (0.3 + 0.9 * k)
			draw_line(a, a + dv * 9.0 * (1.0 - k), Color(bc, 1.0 - k), 3.0)
	# Echolocation: name the bugs that are still on their way
	if _has("echo"):
		var efont: Font = ThemeDB.fallback_font
		var stack := {-1: 0, 1: 0}
		for b in bugs:
			if b.state != Bug.State.APPROACH:
				continue
			var ex: float = clampf(b.x, 80.0, Pit.W - 80.0)
			var ep := Vector2(ex - 100.0, Pit.SURFACE_Y - 40.0 - 24.0 * float(stack[b.side]))
			stack[b.side] = int(stack[b.side]) + 1
			draw_string_outline(efont, ep, b.bug_name(), HORIZONTAL_ALIGNMENT_CENTER, 200.0, 20, 5, Color(0, 0, 0, 0.8))
			draw_string(efont, ep, b.bug_name(), HORIZONTAL_ALIGNMENT_CENTER, 200.0, 20, Color(0.9, 0.95, 1.0))
	# dust above the rim
	for d in dust:
		var life: float = float(d["life"]) / float(d["max"])
		var size: float = float(d["size"])
		var dy: float = (1.0 - life) * 40.0
		var x: float = d["x"]
		var grow: float = 1.0 + (1.0 - life) * 0.5
		for layer in 2:
			var lc := Color(0.9, 0.8, 0.62, (0.28 if layer == 0 else 0.42) * life)
			var ls: float = size * grow * (1.25 if layer == 0 else 1.0)
			draw_circle(Vector2(x, sy - 14.0 - dy), ls * 0.6, lc)
			draw_circle(Vector2(x - ls * 0.55, sy - 6.0 - dy * 0.7), ls * 0.45, lc)
			draw_circle(Vector2(x + ls * 0.5, sy - 8.0 - dy * 0.8), ls * 0.5, lc)
			draw_circle(Vector2(x + ls * 0.15, sy - 26.0 - dy * 1.2), ls * 0.35, lc)
	# bird beak strike
	if not bird.is_empty():
		_draw_bird_beak()
	# drag UI
	if clamped != null:
		_draw_drag_ui()
	# popups
	var font: Font = ThemeDB.fallback_font
	for p in popups:
		var pc: Color = p["c"]
		pc.a = clampf(float(p["life"]) / 0.4, 0.0, 1.0)
		var pp: Vector2 = p["p"]
		var age: float = 1.2 - float(p["life"])
		var fs: int = 28 + int(10.0 * clampf(1.0 - age / 0.15, 0.0, 1.0))
		draw_string_outline(font, pp - Vector2(200, 0), String(p["text"]), HORIZONTAL_ALIGNMENT_CENTER, 400.0, fs, 7, Color(0, 0, 0, pc.a * 0.8))
		draw_string(font, pp - Vector2(200, 0), String(p["text"]), HORIZONTAL_ALIGNMENT_CENTER, 400.0, fs, pc)
	# evening and night darken the scene a little
	if night > 0.0:
		draw_rect(Rect2(-40, -40, W + 80, H + 900), Color(0.05, 0.06, 0.2, 0.28 * night))
	_draw_vignette(Color(0, 0, 0, 0.35), 90.0)
	if damage_flash > 0.0:
		_draw_vignette(Color(0.95, 0.1, 0.05, damage_flash * 1.4), 220.0)


## Darkens the screen edges with a soft gradient frame.
func _draw_vignette(col: Color, depth: float) -> void:
	var W: float = Pit.W
	var H: float = Pit.H + 400.0
	var clear := Color(col, 0.0)
	var o := Vector2(-40, -40)
	var e := Vector2(W + 40, H)
	draw_polygon(PackedVector2Array([o, Vector2(e.x, o.y), Vector2(e.x, o.y + depth), Vector2(o.x, o.y + depth)]), PackedColorArray([col, col, clear, clear]))
	draw_polygon(PackedVector2Array([Vector2(o.x, e.y - depth), Vector2(e.x, e.y - depth), e, Vector2(o.x, e.y)]), PackedColorArray([clear, clear, col, col]))
	draw_polygon(PackedVector2Array([o, Vector2(o.x + depth, o.y), Vector2(o.x + depth, e.y), Vector2(o.x, e.y)]), PackedColorArray([col, clear, clear, col]))
	draw_polygon(PackedVector2Array([Vector2(e.x - depth, o.y), Vector2(e.x, o.y), e, Vector2(e.x - depth, e.y)]), PackedColorArray([clear, col, col, clear]))


func _draw_soil_ring(center: Vector2, r: float, col: Color, width: float) -> void:
	if r <= 1.0:
		return
	var n: int = 64
	var pts := PackedVector2Array()
	for i in n + 1:
		var a: float = TAU * float(i) / float(n)
		var p: Vector2 = center + Vector2(cos(a), sin(a)) * r
		var inside: bool = p.y >= Pit.SURFACE_Y + 4.0 and not Geometry2D.is_point_in_polygon(p, pit_poly)
		if inside:
			pts.append(p)
		else:
			if pts.size() >= 2:
				draw_polyline(pts, col, width)
			pts = PackedVector2Array()
	if pts.size() >= 2:
		draw_polyline(pts, col, width)


func _draw_larva() -> void:
	var v: Vector2 = Pit.VERTEX
	var sink: float = hunker_amount * 46.0
	var head: Vector2 = v + Vector2(0, 8.0 + sink)
	var heat_t: float = clampf(heat / HEAT_CAP, 0.0, 1.0)
	# abdomen, seen through the cutaway: plump bristly segments, darker spots
	var pulse: float = 1.0 + sin(time * 3.0) * 0.03 + gulp_t * 0.35
	var body_c: Vector2 = head + Vector2(0, 64)
	var seg_cols := [Color(0.5, 0.41, 0.31), Color(0.56, 0.46, 0.35), Color(0.6, 0.5, 0.38), Color(0.55, 0.45, 0.34)]
	draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)
	_ellipse(body_c + Vector2(3, 5), Vector2(56, 46) * pulse, Color(0, 0, 0, 0.3))
	for k in 4:
		var kk: float = float(k)
		var sc: Vector2 = body_c + Vector2(0, -26.0 + kk * 17.0)
		var rad := Vector2(36.0 + 14.0 * sin((kk + 0.5) / 4.0 * PI), 17.0) * pulse
		_ellipse(sc, rad, seg_cols[k])
		_ellipse(sc + Vector2(-rad.x * 0.25, -rad.y * 0.35), Vector2(rad.x * 0.5, rad.y * 0.35), Color(1, 1, 1, 0.07))
	draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)
	for k in 4:
		var yy: float = body_c.y - 26.0 + k * 17.0 + 13.0
		draw_arc(Vector2(body_c.x, yy - 46.0), 46.0 * pulse, PI * 0.25, PI * 0.75, 18, Color(0.33, 0.25, 0.18, 0.8), 2.0)
	for k in 6:
		var sp: Vector2 = body_c + Vector2([-24.0, 18.0, -8.0, 26.0, -30.0, 6.0][k], [-22.0, -14.0, 2.0, 10.0, 16.0, 26.0][k]) * pulse
		draw_circle(sp, 3.2, Color(0.36, 0.27, 0.19, 0.7))
	for k in 18:
		var a: float = TAU * k / 18.0 + 0.1
		var edge: Vector2 = body_c + Vector2(cos(a) * 50.0, sin(a) * 40.0) * pulse
		var bend: float = sin(time * 2.0 + k) * 1.5
		draw_line(edge, edge + Vector2(cos(a), sin(a)) * 8.0 + Vector2(bend, 0), Color(0.32, 0.25, 0.18), 1.4)
	# head: broad and flat, with a darker crown and side eyes
	_ellipse(head + Vector2(0, 2), Vector2(28, 18), Color(0.3, 0.23, 0.16))
	_ellipse(head, Vector2(26, 16), Color(0.5, 0.39, 0.28))
	_ellipse(head + Vector2(0, -5), Vector2(14, 7), Color(0.4, 0.3, 0.21))
	_ellipse(head + Vector2(-6, -8), Vector2(9, 4), Color(1, 1, 1, 0.08))
	draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)
	for s in [-1, 1]:
		draw_circle(head + Vector2(17.0 * s, -6), 3.4, Color(0.08, 0.05, 0.04))
		draw_circle(head + Vector2(17.0 * s - 1.0, -7), 1.1, Color(1, 1, 1, 0.5))
	# antennae, glowing when a ripple arrives
	var ant_col := Color(0.4, 0.32, 0.24).lerp(Color(1.0, 0.95, 0.6), antenna_glow)
	if antenna_glow > 0.05:
		for s in [-1, 1]:
			draw_circle(head + Vector2(22.0 * s, -36), 6.0 + antenna_glow * 8.0, Color(1.0, 0.95, 0.6, antenna_glow * 0.35))
	draw_line(head + Vector2(-6, -12), head + Vector2(-22, -36), ant_col, 2.0 + antenna_glow * 2.0)
	draw_line(head + Vector2(6, -12), head + Vector2(22, -36), ant_col, 2.0 + antenna_glow * 2.0)
	# mandibles: cream when cool, orange when hot, green with acid
	var m_col := Color(0.93, 0.86, 0.7).lerp(Color(1.0, 0.42, 0.08), heat_t)
	if overheat_timer > 0.0:
		m_col = m_col.lerp(Color(1.0, 0.2, 0.05), 0.5 + 0.5 * sin(time * 20.0))
	elif acid_charge > 0:
		m_col = m_col.lerp(Color(0.6, 1.0, 0.3), 0.55 + 0.25 * sin(time * 8.0))
	if heat_t > 0.3 or overheat_timer > 0.0 or acid_charge > 0:
		for s in [-1, 1]:
			draw_circle(head + Vector2(s * 26.0, -34.0), 22.0, Color(m_col, 0.18))
	var open: float = mandible_open
	for s in [-1, 1]:
		var a: Vector2 = head + Vector2(12.0 * s, -10.0)
		var c: Vector2 = head + Vector2(s * (26.0 + 18.0 * open), -32.0)
		var b: Vector2 = head + Vector2(s * (4.0 + 30.0 * open), -52.0 + 8.0 * (1.0 - open))
		var pts := PackedVector2Array()
		for i in 13:
			var k: float = i / 12.0
			pts.append(a * (1.0 - k) * (1.0 - k) + c * 2.0 * (1.0 - k) * k + b * k * k)
		# tapering: thick at the base, sharp at the tip
		for i in pts.size() - 1:
			var w: float = lerpf(11.0, 3.0, float(i) / float(pts.size() - 2))
			draw_line(pts[i], pts[i + 1], Color(0.22, 0.15, 0.09), w + 3.0)
		for i in pts.size() - 1:
			var w: float = lerpf(8.0, 1.6, float(i) / float(pts.size() - 2))
			draw_line(pts[i], pts[i + 1], m_col, w)
		# inner teeth
		for ti in [4, 6, 8]:
			var tp: Vector2 = pts[ti]
			var inward := Vector2(-s, 0.0)
			draw_line(tp, tp + inward * 6.0 + Vector2(0, 2), m_col.darkened(0.2), 2.0)
		# highlight along the outer edge
		var hl := PackedVector2Array()
		for i in range(1, 10):
			hl.append(pts[i] + Vector2(s * 1.5, -1.0))
		draw_polyline(hl, Color(1, 1, 1, 0.35), 1.4)
	# clamped prey, pulled under as the drag fills
	if clamped != null:
		var tip: Vector2 = head + Vector2(0, -46.0 + drag_progress * 40.0)
		var shake_x: float = sin(time * 40.0) * 3.0 * (1.0 - drag_progress)
		clamped.draw(self, tip + Vector2(shake_x, 10.0), -PI * 0.5 + 0.3 * drag_side, drag_progress)
	# sand plug when hunkered
	if hunker_amount > 0.01:
		var h: float = 70.0 * hunker_amount
		var depth: float = Pit.VERTEX.y - Pit.SURFACE_Y
		var tt: float = 1.0 - h / depth
		var l: Vector2 = Pit.slope_point(-1, tt)
		var r: Vector2 = Pit.slope_point(1, tt)
		draw_colored_polygon(PackedVector2Array([l, r, Pit.VERTEX + Vector2(0, 2)]), Color(0.82, 0.7, 0.5))
		draw_line(l, r, Color(0.9, 0.8, 0.6), 3.0)
	# heat pips
	for i in 3:
		var on: bool = heat >= float(i) + 0.5
		var pc: Color = Color(1.0, 0.5, 0.15) if on else Color(0.2, 0.15, 0.1, 0.6)
		draw_circle(v + Vector2(-24.0 + 24.0 * i, 150.0), 7.0, pc)


func _ellipse(center: Vector2, radii: Vector2, col: Color) -> void:
	draw_set_transform(center, 0.0, radii)
	draw_circle(Vector2.ZERO, 1.0, col)


func _draw_bird_shadow() -> void:
	var st: String = bird["state"]
	var k: float = 1.0
	if st == "warn":
		k = 1.0 - float(bird["timer"]) / BIRD_WARN
	elif st == "leave":
		k = clampf(float(bird["timer"]) / 0.8, 0.0, 1.0)
	var x: float = bird["x"]
	var col := Color(0.05, 0.03, 0.02, 0.45 * k)
	_ellipse(Vector2(x, Pit.SURFACE_Y - 4.0), Vector2(70.0 + 120.0 * k, 10.0 + 14.0 * k), col)
	draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)
	if st == "warn":
		var font: Font = ThemeDB.fallback_font
		var blink: float = 0.5 + 0.5 * sin(time * 18.0)
		draw_string_outline(font, Vector2(x - 40, Pit.SURFACE_Y - 70), "!", HORIZONTAL_ALIGNMENT_CENTER, 80.0, 64, 8, Color(0, 0, 0, blink))
		draw_string(font, Vector2(x - 40, Pit.SURFACE_Y - 70), "!", HORIZONTAL_ALIGNMENT_CENTER, 80.0, 64, Color(1.0, 0.35, 0.2, blink))


func _draw_bird_beak() -> void:
	var st: String = bird["state"]
	if st != "peck" and st != "retract":
		return
	var k: float
	if st == "peck":
		k = clampf((0.55 - float(bird["timer"])) / 0.25, 0.0, 1.0)
	else:
		k = clampf(float(bird["timer"]) / 0.35, 0.0, 1.0)
	var tip_y: float = lerpf(-80.0, Pit.VERTEX.y - 30.0, k)
	var x: float = lerpf(float(bird["x"]), Pit.VERTEX.x, k)
	var head_c := Vector2(x, tip_y - 210.0)
	draw_circle(head_c, 78.0, Color(0.45, 0.36, 0.28))
	draw_circle(head_c + Vector2(-26, 20), 12.0, Color(0.05, 0.05, 0.05))
	draw_colored_polygon(PackedVector2Array([head_c + Vector2(-34, 50), head_c + Vector2(34, 50), Vector2(x, tip_y)]), Color(0.25, 0.2, 0.15))


func _draw_drag_ui() -> void:
	var c: Vector2 = Pit.VERTEX + Vector2(0, 230)
	if clamped.kind == Bug.Kind.PILL and not clamped.cracked:
		var font0: Font = ThemeDB.fallback_font
		for i in crack_needed:
			var a: float = -PI * 0.5 + TAU * float(i) / float(crack_needed)
			var on: bool = i < crack_hits
			draw_circle(c + Vector2(cos(a), sin(a)) * 54.0, 11.0, Color(0.95, 0.9, 0.7) if on else Color(0, 0, 0, 0.5))
		draw_arc(c, 72.0, -PI * 0.5, -PI * 0.5 + TAU * clampf(drag_break, 0.0, 1.0), 48, Color(1.0, 0.3, 0.25), 6.0)
		draw_string_outline(font0, c + Vector2(-200, 110), "Tap fast to crack!", HORIZONTAL_ALIGNMENT_CENTER, 400.0, 26, 6, Color(0, 0, 0, 0.8))
		draw_string(font0, c + Vector2(-200, 110), "Tap fast to crack!", HORIZONTAL_ALIGNMENT_CENTER, 400.0, 26, Color(1, 1, 1))
		return
	draw_arc(c, 54.0, 0.0, TAU, 48, Color(0, 0, 0, 0.5), 12.0)
	draw_arc(c, 54.0, -PI * 0.5, -PI * 0.5 + TAU * clampf(drag_progress, 0.0, 1.0), 48, Color(0.55, 0.9, 0.4), 12.0)
	if drag_break > 0.0:
		draw_arc(c, 70.0, -PI * 0.5, -PI * 0.5 + TAU * clampf(drag_break, 0.0, 1.0), 48, Color(1.0, 0.3, 0.25), 6.0)
	# arrow to the side to steer
	var dir: float = float(drag_side)
	var base: Vector2 = c + Vector2(dir * 90.0, 0)
	draw_colored_polygon(PackedVector2Array([base + Vector2(dir * 46.0, 0), base + Vector2(0, -26), base + Vector2(0, 26)]), Color(1.0, 0.9, 0.4))
	var font: Font = ThemeDB.fallback_font
	draw_string_outline(font, c + Vector2(-200, 110), "Drag down + steer", HORIZONTAL_ALIGNMENT_CENTER, 400.0, 26, 6, Color(0, 0, 0, 0.8))
	draw_string(font, c + Vector2(-200, 110), "Drag down + steer", HORIZONTAL_ALIGNMENT_CENTER, 400.0, 26, Color(1, 1, 1))


## Drives the larva for the CI smoke test so every action runs at least once.
func _autoplay(delta: float) -> void:
	if wave_index == 1 and not auto_paused:
		# open and close the pause menu once, and change a setting, to exercise it
		auto_paused = true
		_pause()
		settings.sensitivity = 2
		hud.settings_changed.emit()
		_resume.call_deferred()
		print("AUTOPLAY pause menu opened and closed")
		return
	if clamped != null:
		if clamped.kind == Bug.Kind.PILL and not clamped.cracked:
			auto_tap_timer -= delta
			if auto_tap_timer <= 0.0:
				auto_tap_timer = 0.12
				_pointer_press(Vector2(360, 900))
				_pointer_release(Vector2(360, 900))
			return
		pointer_down = true
		cur_pos = press_pos + Vector2(60.0 * drag_side, 80.0)
		return
	auto_timer -= delta
	if auto_timer > 0.0:
		return
	auto_timer = 0.45
	if not bird.is_empty() and String(bird["state"]) == "warn" and hunker_timer <= 0.0:
		_hunker()
		return
	for b in bugs:
		if auto_pounce_test and b.kind == Bug.Kind.SPIDER:
			if b.state == Bug.State.CROUCH and int(auto_events.get("pounce", 0)) % 2 == 1 and b.timer < 0.5 and hunker_timer <= 0.0:
				_hunker()
				return
			continue
		if b.in_strike_zone():
			pointer_down = true
			press_pos = Vector2(360, 900)
			cur_pos = press_pos
			press_time = time - 1.0
			gesture_used = false
			return
	if heat < 2.0:
		var tgt = _pick_flick_target(0)
		if tgt != null and tgt.kind == Bug.Kind.BEETLE and tgt.rear_turned:
			return
		_flick(0)
