extends RefCounted
## One prey bug. The game script moves it each frame and draws it.

const Pit = preload("res://scripts/pit.gd")

enum Kind { SUGAR, CARPENTER }
enum State { APPROACH, DESCEND, PAUSE, CLIMB, SLIDE, DAZED, CLAMPED, LEAVE, GONE }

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


func _init(p_kind: int, p_side: int) -> void:
	kind = p_kind
	side = p_side
	max_grip = 1 if kind == Kind.SUGAR else 2
	grip = max_grip
	x = -220.0 if side < 0 else Pit.W + 220.0
	turn_t = randf_range(0.35, 0.6)
	anim = randf() * 10.0


func walk_speed() -> float:
	return 110.0 if kind == Kind.SUGAR else 70.0


func descend_speed() -> float:
	return 0.18 if kind == Kind.SUGAR else 0.12


func climb_speed() -> float:
	return 0.12 if kind == Kind.SUGAR else 0.09


func ripple_interval() -> float:
	return 0.35 if kind == Kind.SUGAR else 0.8


func on_slope() -> bool:
	return state == State.DESCEND or state == State.PAUSE or state == State.CLIMB


func in_strike_zone() -> bool:
	var ok: bool = on_slope() or state == State.DAZED or state == State.SLIDE
	return ok and t >= Pit.STRIKE_T


func is_moving() -> bool:
	return state == State.APPROACH or state == State.DESCEND or state == State.CLIMB or state == State.LEAVE


func update(delta: float, slide_mult: float, quicksand: bool) -> void:
	anim += delta
	flash = maxf(0.0, flash - delta)
	if grip < max_grip and on_slope():
		grip_regen -= delta
		if grip_regen <= 0.0:
			grip = max_grip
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
			t -= speed * delta
			if t <= 0.0:
				t = 0.0
				state = State.LEAVE
				escaped = true
				x = Pit.rim(side).x
		State.SLIDE:
			t += 1.4 * slide_mult * delta
			if t >= 0.93:
				t = 0.93
				state = State.DAZED
				timer = 2.5
		State.DAZED:
			timer -= delta
			if timer <= 0.0:
				state = State.CLIMB
				grip = max_grip
		State.LEAVE:
			if side < 0:
				x -= walk_speed() * 1.3 * delta
			else:
				x += walk_speed() * 1.3 * delta
			if x < -80.0 or x > Pit.W + 80.0:
				state = State.GONE
		_:
			pass


func _enter_slope() -> void:
	state = State.DESCEND
	t = 0.0


## A sand hit. Returns true when the bug loses its footing.
func hit(power: int) -> bool:
	if not on_slope():
		return false
	flash = 0.25
	grip -= power
	grip_regen = 1.0
	if grip <= 0:
		grip = 0
		state = State.SLIDE
		return true
	return false


func knock_loose() -> bool:
	if not on_slope():
		return false
	flash = 0.25
	grip = 0
	state = State.SLIDE
	return true


func position() -> Vector2:
	if state == State.APPROACH or state == State.LEAVE:
		return Vector2(x, Pit.SURFACE_Y)
	return Pit.slope_point(side, t)


func heading() -> float:
	match state:
		State.APPROACH:
			return 0.0 if side < 0 else PI
		State.LEAVE:
			return PI if side < 0 else 0.0
		State.CLIMB:
			return Pit.slope_angle(side) + PI
		_:
			return Pit.slope_angle(side)


func scale_factor() -> float:
	return 1.0 if kind == Kind.SUGAR else 1.45


## Draws the bug with its feet at pos, facing rot. sink 0..1 pulls it into the sand.
func draw(canvas: CanvasItem, pos: Vector2, rot: float, sink: float = 0.0) -> void:
	var s: float = scale_factor() * (1.0 - 0.5 * sink)
	var flip: bool = cos(rot) < 0.0
	var xf := Transform2D(rot, Vector2(s, -s if flip else s), 0.0, pos)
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
	if flash > 0.0:
		body_col = body_col.lerp(Color.WHITE, 0.6)
		head_col = head_col.lerp(Color.WHITE, 0.6)
	if sink > 0.0:
		body_col.a = 1.0 - sink * 0.8
		head_col.a = body_col.a
		leg_col.a = body_col.a
	var walking: bool = is_moving()
	var wobble: float = 0.0
	if state == State.DAZED:
		wobble = sin(anim * 14.0) * 1.5
	if state == State.CLAMPED:
		wobble = sin(anim * 30.0) * 2.0
	# legs, three per side drawn as one set plus a faded far set
	canvas.draw_set_transform_matrix(xf)
	for i in 3:
		var hip := Vector2(-3.0 + 3.0 * i, -6.0)
		var swing: float = 0.0
		if walking:
			swing = sin(anim * 18.0 + i * 2.1) * 3.0
		if state == State.CLAMPED:
			swing = sin(anim * 26.0 + i) * 5.0
		var foot := Vector2(-10.0 + 9.0 * i + swing, 0.0)
		var knee := (hip + foot) * 0.5 + Vector2(0.0, -4.0)
		canvas.draw_line(hip, knee, leg_col, 1.6)
		canvas.draw_line(knee, foot, leg_col, 1.6)
		var far_foot := Vector2(-10.0 + 9.0 * i - swing, 0.5)
		canvas.draw_line(hip, far_foot, Color(leg_col, leg_col.a * 0.5), 1.2)
	# antennae
	canvas.draw_line(Vector2(11.0, -10.0), Vector2(15.0, -16.0 + wobble), leg_col, 1.2)
	canvas.draw_line(Vector2(15.0, -16.0 + wobble), Vector2(20.0, -14.0 + wobble), leg_col, 1.2)
	# body: abdomen, thorax, head
	_ellipse(canvas, xf, Vector2(-11.0, -7.0 + wobble * 0.5), Vector2(8.0, 5.5), body_col)
	_ellipse(canvas, xf, Vector2(0.0, -7.0), Vector2(5.0, 3.2), body_col)
	_ellipse(canvas, xf, Vector2(9.0, -8.0), Vector2(4.5, 4.0), head_col)
	if kind == Kind.CARPENTER:
		canvas.draw_set_transform_matrix(xf)
		canvas.draw_line(Vector2(12.0, -7.0), Vector2(16.0, -5.0), leg_col, 1.6)
	if state == State.DAZED:
		canvas.draw_set_transform_matrix(xf)
		for k in 3:
			var a: float = anim * 5.0 + k * TAU / 3.0
			canvas.draw_circle(Vector2(8.0, -20.0) + Vector2(cos(a) * 6.0, sin(a) * 2.5), 1.3, Color(1.0, 0.95, 0.6))
	canvas.draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)


func _ellipse(canvas: CanvasItem, xf: Transform2D, center: Vector2, radii: Vector2, col: Color) -> void:
	canvas.draw_set_transform_matrix(xf * Transform2D(0.0, radii, 0.0, center))
	canvas.draw_circle(Vector2.ZERO, 1.0, col)
