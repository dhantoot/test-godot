extends RefCounted
## One prey bug. The game script moves it each frame and draws it.

const Pit = preload("res://scripts/pit.gd")

enum Kind { SUGAR, CARPENTER, PILL, BEETLE, SPIDER }
enum State { APPROACH, DESCEND, PAUSE, CLIMB, SLIDE, DAZED, CLAMPED, LEAVE, GONE, CROUCH, POUNCE, LEAP }

## Per-kind numbers, indexed by Kind. Slope speeds are in slope lengths per second.
const STATS := [
	{"name": "Sugar Ant", "walk": 110.0, "descend": 0.18, "climb": 0.12, "grip": 1, "ripple": 0.35,
		"scale": 1.0, "bio": 10, "chitin": 1, "amber": 0, "drag": 0.55, "flip": [0.6, 1.1]},
	{"name": "Carpenter Ant", "walk": 70.0, "descend": 0.12, "climb": 0.09, "grip": 2, "ripple": 0.8,
		"scale": 1.45, "bio": 25, "chitin": 3, "amber": 0, "drag": 0.32, "flip": [0.4, 0.8]},
	{"name": "Pill Bug", "walk": 45.0, "descend": 0.08, "climb": 0.07, "grip": 1, "ripple": 0.22,
		"scale": 1.3, "bio": 15, "chitin": 6, "amber": 0, "drag": 0.6, "flip": [0.6, 1.0]},
	{"name": "Bombardier Beetle", "walk": 80.0, "descend": 0.14, "climb": 0.11, "grip": 1, "ripple": 0.5,
		"scale": 1.35, "bio": 30, "chitin": 3, "amber": 0, "drag": 0.4, "flip": [0.45, 0.85]},
	{"name": "Jumping Spider", "walk": 60.0, "descend": 0.1, "climb": 0.1, "grip": 1, "ripple": 1.0,
		"scale": 1.35, "bio": 40, "chitin": 4, "amber": 1, "drag": 0.3, "flip": [0.35, 0.7]},
]

## Spider: how long it crouches before it pounces, and where its hops stop.
const CROUCH_TIME := 1.0
const HOP_TIME := 0.28
const SPIDER_STOP_T := 0.88

var kind: int = Kind.SUGAR
var side: int = -1
var state: int = State.APPROACH
## Position on the grass while approaching or leaving.
var x: float = 0.0
## Depth on the slope: 0 = rim, 1 = vertex.
var t: float = 0.0
var turn_t: float = 0.5
var timer: float = 0.0
var grip: int = 1
var max_grip: int = 1
var grip_regen: float = 0.0
var step_timer: float = 0.0
var anim: float = 0.0
var flash: float = 0.0
var escaped: bool = false
var escape_counted: bool = false
var is_alarm: bool = false

# Pill Bug: rolled into a ball, and whether the shell is cracked while clamped.
var curled: bool = false
var cracked: bool = false
var roll: float = 0.0
# Bombardier Beetle: its glowing tail points at the larva and it sprays if flicked.
var rear_turned: bool = false
var turn_timer: float = 0.0
# Jumping Spider: hops, a thud on each landing, then a pounce from the bottom.
var hopping: bool = false
var hop_p: float = 0.0
var hop_from: float = 0.0
var hop_to: float = 0.0
var hop_h: float = 0.0
var thud: bool = false
var pounce_ready: bool = false
var leap_from: float = 0.0


func _init(p_kind: int, p_side: int) -> void:
	kind = p_kind
	side = p_side
	max_grip = int(STATS[kind]["grip"])
	grip = max_grip
	x = -220.0 if side < 0 else Pit.W + 220.0
	turn_t = randf_range(0.35, 0.6)
	anim = randf() * 10.0
	turn_timer = randf_range(1.2, 2.2)
	timer = randf_range(0.2, 0.6)


func bug_name() -> String:
	return String(STATS[kind]["name"])


func stat(key: String):
	return STATS[kind][key]


func walk_speed() -> float:
	return float(STATS[kind]["walk"])


func descend_speed() -> float:
	return float(STATS[kind]["descend"])


func climb_speed() -> float:
	return float(STATS[kind]["climb"])


func ripple_interval() -> float:
	if kind == Kind.BEETLE:
		# erratic bubbling: bursts of quick pulses with gaps
		return randf_range(0.12, 0.9)
	return float(STATS[kind]["ripple"])


func on_slope() -> bool:
	return state == State.DESCEND or state == State.PAUSE or state == State.CLIMB


## Can a sand flick land on it right now? A spider in mid-hop can't be hit.
func hittable() -> bool:
	return on_slope() and not hopping


func in_strike_zone() -> bool:
	var ok: bool = on_slope() or state == State.DAZED or state == State.SLIDE or state == State.CROUCH
	return ok and t >= Pit.STRIKE_T and not hopping


func is_moving() -> bool:
	if kind == Kind.BEETLE and rear_turned:
		return false
	return state == State.APPROACH or state == State.DESCEND or state == State.CLIMB or state == State.LEAVE


func update(delta: float, slide_mult: float, quicksand: bool) -> void:
	anim += delta
	flash = maxf(0.0, flash - delta)
	thud = false
	if grip < max_grip and on_slope():
		grip_regen -= delta
		if grip_regen <= 0.0:
			grip = max_grip
	if kind == Kind.BEETLE:
		_update_beetle_turn(delta)
	if kind == Kind.SPIDER and (state == State.APPROACH or state == State.DESCEND):
		_update_spider_hops(delta)
		return
	match state:
		State.APPROACH:
			var target_x: float = Pit.rim(side).x
			if side < 0:
				x += walk_speed() * delta
				if x >= target_x:
					_enter_slope()
			else:
				x -= walk_speed() * delta
				if x <= target_x:
					_enter_slope()
		State.DESCEND:
			if not rear_turned:
				t += descend_speed() * delta
			if t >= turn_t:
				t = turn_t
				state = State.PAUSE
				timer = randf_range(0.8, 1.6)
		State.PAUSE:
			timer -= delta
			if timer <= 0.0:
				state = State.CLIMB
		State.CLIMB:
			var speed: float = climb_speed()
			if quicksand and t > 0.8:
				speed *= 0.5
			if not rear_turned:
				t -= speed * delta
			if t <= 0.0:
				t = 0.0
				state = State.LEAVE
				escaped = true
				x = Pit.rim(side).x
		State.SLIDE:
			var roll_mult: float = 1.3 if curled else 1.0
			t += 1.4 * slide_mult * roll_mult * delta
			roll += delta * 14.0
			if t >= 0.93:
				t = 0.93
				state = State.DAZED
				timer = 3.0 if curled else 2.5
		State.DAZED:
			timer -= delta
			if timer <= 0.0:
				if kind == Kind.SPIDER:
					_start_crouch()
				else:
					curled = false
					state = State.CLIMB
					grip = max_grip
		State.CROUCH:
			timer -= delta
			if timer <= 0.0:
				state = State.POUNCE
				pounce_ready = true
				timer = 0.15
		State.POUNCE:
			timer -= delta
			t = minf(1.0, t + delta * 0.8)
		State.LEAP:
			timer -= delta
			var k: float = clampf(1.0 - timer / 0.5, 0.0, 1.0)
			t = lerpf(leap_from, 0.0, k)
			hop_h = sin(k * PI) * 160.0
			if timer <= 0.0:
				hop_h = 0.0
				t = 0.0
				state = State.LEAVE
				escaped = true
				x = Pit.rim(side).x
		State.LEAVE:
			if side < 0:
				x -= walk_speed() * 1.3 * delta
			else:
				x += walk_speed() * 1.3 * delta
			if x < -80.0 or x > Pit.W + 80.0:
				state = State.GONE
		_:
			pass


func _update_beetle_turn(delta: float) -> void:
	if not on_slope():
		rear_turned = false
		return
	turn_timer -= delta
	if turn_timer <= 0.0:
		rear_turned = not rear_turned
		turn_timer = randf_range(1.1, 1.7) if rear_turned else randf_range(1.5, 2.6)


func _update_spider_hops(delta: float) -> void:
	if hopping:
		hop_p += delta / HOP_TIME
		var k: float = minf(hop_p, 1.0)
		if state == State.APPROACH:
			x = lerpf(hop_from, hop_to, k)
			hop_h = sin(k * PI) * 46.0
		else:
			t = lerpf(hop_from, hop_to, k)
			hop_h = sin(k * PI) * 34.0
		if hop_p >= 1.0:
			hopping = false
			hop_h = 0.0
			thud = true
			timer = randf_range(0.5, 1.2)
			if state == State.APPROACH and absf(x - Pit.rim(side).x) < 1.0:
				_enter_slope()
				timer = randf_range(0.4, 0.8)
			elif state == State.DESCEND and t >= SPIDER_STOP_T - 0.001:
				_start_crouch()
		return
	timer -= delta
	if timer > 0.0:
		return
	hopping = true
	hop_p = 0.0
	if state == State.APPROACH:
		hop_from = x
		var target_x: float = Pit.rim(side).x
		var step: float = randf_range(110.0, 170.0)
		if side < 0:
			hop_to = minf(x + step, target_x)
		else:
			hop_to = maxf(x - step, target_x)
	else:
		hop_from = t
		hop_to = minf(t + randf_range(0.14, 0.22), SPIDER_STOP_T)


func _start_crouch() -> void:
	state = State.CROUCH
	timer = CROUCH_TIME
	hopping = false
	hop_h = 0.0
	t = maxf(t, Pit.STRIKE_T + 0.02)


## Spider jumps back out of the pit after a pounce or after breaking free.
func leap_out() -> void:
	state = State.LEAP
	leap_from = t
	timer = 0.5
	pounce_ready = false


## After a dodged pounce the spider lands in the sand, dazed and open to a clamp.
func land_dazed() -> void:
	state = State.DAZED
	pounce_ready = false
	t = 0.93
	timer = 2.0


func _enter_slope() -> void:
	state = State.DESCEND
	t = 0.0


## A sand hit. Returns true when the bug loses its footing.
func hit(power: int) -> bool:
	if not hittable():
		return false
	flash = 0.25
	grip -= power
	grip_regen = 1.0
	if grip <= 0:
		grip = 0
		_lose_footing()
		return true
	return false


func knock_loose() -> bool:
	if not hittable():
		return false
	flash = 0.25
	grip = 0
	_lose_footing()
	return true


func _lose_footing() -> void:
	state = State.SLIDE
	rear_turned = false
	if kind == Kind.PILL:
		curled = true


func position() -> Vector2:
	if state == State.APPROACH or state == State.LEAVE:
		return Vector2(x, Pit.SURFACE_Y - hop_h)
	return Pit.slope_point(side, t) + Vector2(0, -hop_h)


func heading() -> float:
	match state:
		State.APPROACH:
			return 0.0 if side < 0 else PI
		State.LEAVE:
			return PI if side < 0 else 0.0
		State.CLIMB, State.LEAP:
			return Pit.slope_angle(side) + PI
		_:
			if rear_turned:
				# turned around: tail pointing down at the larva
				return Pit.slope_angle(side) + PI
			return Pit.slope_angle(side)


func scale_factor() -> float:
	return float(STATS[kind]["scale"])


## Draws the bug with its feet at pos, facing rot. sink 0..1 pulls it into the sand.
func draw(canvas: CanvasItem, pos: Vector2, rot: float, sink: float = 0.0) -> void:
	var s: float = scale_factor() * (1.0 - 0.5 * sink)
	var flip: bool = cos(rot) < 0.0
	var xf := Transform2D(rot, Vector2(s, -s if flip else s), 0.0, pos)
	var alpha: float = 1.0 - sink * 0.8
	match kind:
		Kind.PILL:
			_draw_pill(canvas, xf, alpha)
		Kind.BEETLE:
			_draw_beetle(canvas, xf, alpha)
		Kind.SPIDER:
			_draw_spider(canvas, xf, alpha)
		_:
			_draw_ant(canvas, xf, alpha)
	if state == State.DAZED:
		canvas.draw_set_transform_matrix(xf)
		for k in 3:
			var a: float = anim * 5.0 + k * TAU / 3.0
			canvas.draw_circle(Vector2(8.0, -22.0) + Vector2(cos(a) * 6.0, sin(a) * 2.5), 1.3, Color(1.0, 0.95, 0.6))
	canvas.draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)


func _wobble() -> float:
	if state == State.DAZED:
		return sin(anim * 14.0) * 1.5
	if state == State.CLAMPED:
		return sin(anim * 30.0) * 2.0
	return 0.0


func _flashed(c: Color, a: float) -> Color:
	var out: Color = c
	if flash > 0.0:
		out = out.lerp(Color.WHITE, 0.6)
	out.a = a
	return out


func _draw_legs(canvas: CanvasItem, xf: Transform2D, leg_col: Color, count: int, spread: float, length: float, width: float) -> void:
	canvas.draw_set_transform_matrix(xf)
	var walking: bool = is_moving()
	for i in count:
		var hx: float = -spread * 0.5 + spread * float(i) / maxf(float(count - 1), 1.0)
		var hip := Vector2(hx * 0.4, -6.0)
		var swing: float = 0.0
		if walking:
			swing = sin(anim * 18.0 + i * 2.1) * 3.0
		if state == State.CLAMPED:
			swing = sin(anim * 26.0 + i) * 5.0
		var foot := Vector2(hx + swing, 0.0)
		var knee := (hip + foot) * 0.5 + Vector2(0.0, -length)
		canvas.draw_line(hip, knee, leg_col, width)
		canvas.draw_line(knee, foot, leg_col, width)
		var far_foot := Vector2(hx - swing, 0.5)
		canvas.draw_line(hip, far_foot, Color(leg_col, leg_col.a * 0.5), width * 0.75)


func _draw_ant(canvas: CanvasItem, xf: Transform2D, alpha: float) -> void:
	var body_col: Color
	var head_col: Color
	var leg_col: Color
	if kind == Kind.SUGAR:
		body_col = Color(0.86, 0.52, 0.18)
		head_col = Color(0.74, 0.40, 0.12)
		leg_col = Color(0.45, 0.25, 0.08)
	else:
		body_col = Color(0.16, 0.10, 0.09)
		head_col = Color(0.30, 0.12, 0.08)
		leg_col = Color(0.08, 0.05, 0.04)
	body_col = _flashed(body_col, alpha)
	head_col = _flashed(head_col, alpha)
	leg_col.a = alpha
	var wobble: float = _wobble()
	_draw_legs(canvas, xf, leg_col, 3, 18.0, 4.0, 1.6)
	canvas.draw_set_transform_matrix(xf)
	canvas.draw_line(Vector2(11.0, -10.0), Vector2(15.0, -16.0 + wobble), leg_col, 1.2)
	canvas.draw_line(Vector2(15.0, -16.0 + wobble), Vector2(20.0, -14.0 + wobble), leg_col, 1.2)
	_ellipse(canvas, xf, Vector2(-11.0, -7.0 + wobble * 0.5), Vector2(8.0, 5.5), body_col)
	_ellipse(canvas, xf, Vector2(0.0, -7.0), Vector2(5.0, 3.2), body_col)
	_ellipse(canvas, xf, Vector2(9.0, -8.0), Vector2(4.5, 4.0), head_col)
	if kind == Kind.CARPENTER:
		canvas.draw_set_transform_matrix(xf)
		canvas.draw_line(Vector2(12.0, -7.0), Vector2(16.0, -5.0), leg_col, 1.6)


func _draw_pill(canvas: CanvasItem, xf: Transform2D, alpha: float) -> void:
	var shell := _flashed(Color(0.47, 0.49, 0.53), alpha)
	var band := Color(0.3, 0.32, 0.36, alpha)
	var leg_col := Color(0.32, 0.3, 0.3, alpha)
	if curled:
		# armored ball, rolling while it slides
		var c := Vector2(0.0, -9.5)
		canvas.draw_set_transform_matrix(xf)
		canvas.draw_circle(c, 9.5, shell)
		for k in 5:
			var a: float = roll + k * TAU / 5.0
			var off := Vector2(cos(a), sin(a))
			canvas.draw_line(c + off * 2.0, c + off * 9.2, band, 1.4)
		canvas.draw_arc(c, 9.5, 0.0, TAU, 24, band, 1.2)
		canvas.draw_circle(c + Vector2(-3, -3), 2.4, Color(1, 1, 1, 0.25 * alpha))
		if cracked:
			var crack := Color(0.95, 0.9, 0.75, alpha)
			canvas.draw_polyline(PackedVector2Array([c + Vector2(-6, -6), c + Vector2(-1, -1), c + Vector2(-3, 3), c + Vector2(3, 7)]), crack, 1.4)
			canvas.draw_polyline(PackedVector2Array([c + Vector2(6, -5), c + Vector2(2, 0)]), crack, 1.2)
		return
	_draw_legs(canvas, xf, leg_col, 7, 22.0, 2.0, 1.1)
	# segmented dome
	_ellipse(canvas, xf, Vector2(0.0, -6.0 + _wobble() * 0.4), Vector2(14.0, 8.0), shell)
	canvas.draw_set_transform_matrix(xf)
	for k in 6:
		var sx: float = -10.0 + 4.0 * k
		canvas.draw_line(Vector2(sx, -13.0 + absf(sx) * 0.22), Vector2(sx + 1.0, -3.0), band, 1.2)
	canvas.draw_circle(Vector2(13.0, -5.0), 3.0, Color(0.36, 0.37, 0.4, alpha))
	canvas.draw_line(Vector2(15.0, -6.0), Vector2(20.0, -10.0 + _wobble()), leg_col, 1.1)


func _draw_beetle(canvas: CanvasItem, xf: Transform2D, alpha: float) -> void:
	var elytra := _flashed(Color(0.1, 0.13, 0.24), alpha)
	var orange := _flashed(Color(0.9, 0.45, 0.12), alpha)
	var leg_col := Color(0.55, 0.28, 0.08, alpha)
	var wobble: float = _wobble()
	_draw_legs(canvas, xf, leg_col, 3, 20.0, 4.5, 1.7)
	canvas.draw_set_transform_matrix(xf)
	canvas.draw_line(Vector2(15.0, -9.0), Vector2(21.0, -15.0 + wobble), leg_col, 1.3)
	_ellipse(canvas, xf, Vector2(-4.0, -8.0 + wobble * 0.4), Vector2(12.0, 6.5), elytra)
	canvas.draw_set_transform_matrix(xf)
	canvas.draw_line(Vector2(-15.0, -8.0), Vector2(7.0, -8.0), Color(0.3, 0.38, 0.6, alpha * 0.8), 1.0)
	canvas.draw_circle(Vector2(-7.0, -11.0), 2.2, Color(0.4, 0.5, 0.8, 0.35 * alpha))
	_ellipse(canvas, xf, Vector2(9.0, -8.0), Vector2(4.2, 4.6), orange)
	_ellipse(canvas, xf, Vector2(14.0, -8.0), Vector2(3.2, 3.0), orange.darkened(0.25))
	if rear_turned:
		# glowing, bubbling tail: flicking it now gets you sprayed
		canvas.draw_set_transform_matrix(xf)
		var pulse: float = 0.6 + 0.4 * sin(anim * 16.0)
		canvas.draw_circle(Vector2(-16.0, -8.0), 5.5 + pulse * 2.0, Color(1.0, 0.35, 0.05, 0.35 * alpha))
		canvas.draw_circle(Vector2(-16.0, -8.0), 3.2, Color(1.0, 0.75, 0.2, alpha))
		for k in 3:
			var ph: float = fmod(anim * 1.6 + k * 0.33, 1.0)
			canvas.draw_circle(Vector2(-18.0 - ph * 6.0, -10.0 - ph * 14.0), 1.6 * (1.0 - ph) + 0.4, Color(0.85, 1.0, 0.5, alpha * (1.0 - ph)))


func _draw_spider(canvas: CanvasItem, xf: Transform2D, alpha: float) -> void:
	var body := _flashed(Color(0.08, 0.07, 0.07), alpha)
	var fuzz := Color(0.85, 0.85, 0.8, alpha * 0.85)
	var leg_col := Color(0.16, 0.13, 0.12, alpha)
	var crouch: float = 0.0
	if state == State.CROUCH:
		crouch = 3.0 + sin(anim * 30.0) * 0.6
	var wobble: float = _wobble()
	# 4 thick, bent legs on the near side, front pair raised
	canvas.draw_set_transform_matrix(xf)
	for i in 4:
		var hip := Vector2(6.0 - 2.5 * i, -10.0 + crouch)
		var foot := Vector2(20.0 - 11.0 * i, 0.0)
		if i == 0:
			foot = Vector2(24.0, -9.0 + wobble)
		if is_moving() and not hopping:
			foot.x += sin(anim * 16.0 + i * 1.7) * 2.0
		if hopping:
			foot.x -= 4.0
			foot.y = -2.0
		var knee := Vector2((hip.x + foot.x) * 0.5 + 2.0, -21.0 + crouch * 1.5)
		canvas.draw_line(hip, knee, leg_col, 2.6)
		canvas.draw_line(knee, foot, leg_col, 2.2)
		canvas.draw_line(hip, Vector2(foot.x - 4.0, 0.5), Color(leg_col, alpha * 0.45), 1.6)
	# abdomen with white bands, then the head with its big front eyes
	_ellipse(canvas, xf, Vector2(-8.0, -10.0 + crouch), Vector2(8.5, 7.0), body)
	canvas.draw_set_transform_matrix(xf)
	canvas.draw_line(Vector2(-13.0, -12.0 + crouch), Vector2(-4.0, -13.0 + crouch), fuzz, 1.4)
	canvas.draw_line(Vector2(-12.0, -8.0 + crouch), Vector2(-4.0, -8.5 + crouch), fuzz, 1.2)
	_ellipse(canvas, xf, Vector2(5.0, -10.0 + crouch), Vector2(7.0, 6.2), body)
	canvas.draw_set_transform_matrix(xf)
	var eye := Color(0.15, 0.25, 0.2, alpha)
	if state == State.CROUCH or state == State.POUNCE:
		eye = Color(1.0, 0.15, 0.1, alpha)
	canvas.draw_circle(Vector2(10.5, -11.0 + crouch), 3.0, eye)
	canvas.draw_circle(Vector2(11.4, -11.8 + crouch), 0.9, Color(1, 1, 1, alpha * 0.8))
	canvas.draw_circle(Vector2(8.0, -15.0 + crouch), 1.3, eye)
	# pedipalps
	canvas.draw_line(Vector2(11.0, -7.0 + crouch), Vector2(14.0, -5.0 + crouch), Color(0.35, 0.3, 0.28, alpha), 1.8)


func _ellipse(canvas: CanvasItem, xf: Transform2D, center: Vector2, radii: Vector2, col: Color) -> void:
	canvas.draw_set_transform_matrix(xf * Transform2D(0.0, radii, 0.0, center))
	# a darker lower rim and a glossy highlight make the shapes read as round
	var rim: Color = col.darkened(0.3)
	rim.a = col.a
	canvas.draw_circle(Vector2.ZERO, 1.0, rim)
	canvas.draw_circle(Vector2(0.0, -0.12), 0.86, col)
	canvas.draw_circle(Vector2(-0.25, -0.4), 0.3, Color(1, 1, 1, 0.22 * col.a))
