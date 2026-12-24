extends Node2D
## The still parts of the scene: sky, hills, soil layers, roots, pebbles and the
## sand funnel. Godot keeps these draw commands until queue_redraw(), so this
## only redraws when the time of day changes, not every frame.

const Pit = preload("res://scripts/pit.gd")

## 0 = midday, 1 = night. The game moves it as the waves go on.
var day_t: float = 0.0
var stars: Array = []
var speckles: Array = []
var pebbles: Array = []
var roots: Array = []
var strata: Array = []
var hills_far := PackedVector2Array()
var hills_near := PackedVector2Array()
var wall_specks: Array = []
var pit_poly: PackedVector2Array

const SKY_KEYS := [
	# t, top, horizon
	[0.0, Color(0.38, 0.6, 0.84), Color(0.95, 0.88, 0.7)],
	[0.45, Color(0.42, 0.56, 0.8), Color(1.0, 0.8, 0.55)],
	[0.75, Color(0.3, 0.28, 0.56), Color(1.0, 0.52, 0.32)],
	[1.0, Color(0.06, 0.08, 0.2), Color(0.32, 0.22, 0.38)],
]


func _ready() -> void:
	show_behind_parent = true
	pit_poly = Pit.pit_polygon()
	var rng := RandomNumberGenerator.new()
	rng.seed = 4242
	for i in 60:
		stars.append([Vector2(rng.randf_range(0, Pit.W), rng.randf_range(0, Pit.SURFACE_Y - 90)), rng.randf_range(0.8, 2.0), rng.randf()])
	# soil layers: wavy bands, darker with depth
	var band_cols := [Color(0.5, 0.36, 0.22), Color(0.44, 0.31, 0.19), Color(0.38, 0.26, 0.16), Color(0.31, 0.21, 0.13), Color(0.24, 0.16, 0.1)]
	var ys := [Pit.SURFACE_Y, 640.0, 830.0, 1010.0, 1170.0]
	for b in band_cols.size():
		var top := PackedVector2Array()
		var x := -40.0
		var phase := rng.randf() * TAU
		while x <= Pit.W + 40.0:
			var y: float = ys[b]
			if b > 0:
				y += sin(x * 0.012 + phase) * 16.0 + sin(x * 0.031 + phase * 2.0) * 6.0
			top.append(Vector2(x, y))
			x += 24.0
		var poly := top.duplicate()
		poly.append(Vector2(Pit.W + 40.0, Pit.H + 800.0))
		poly.append(Vector2(-40.0, Pit.H + 800.0))
		strata.append({"poly": poly, "line": top, "c": band_cols[b]})
	# grains and flecks in the soil
	for i in 520:
		var p := Vector2(rng.randf_range(-20, Pit.W + 20), rng.randf_range(Pit.SURFACE_Y + 6, Pit.H + 40))
		if Geometry2D.is_point_in_polygon(p, pit_poly):
			continue
		var light: bool = rng.randf() < 0.55
		var c: Color = Color(0.68, 0.55, 0.38, rng.randf_range(0.25, 0.55)) if light else Color(0.15, 0.1, 0.06, rng.randf_range(0.25, 0.5))
		speckles.append([p, rng.randf_range(0.8, 2.4), c])
	for i in 26:
		var p := Vector2(rng.randf_range(10.0, Pit.W - 10.0), rng.randf_range(Pit.SURFACE_Y + 50.0, Pit.H - 40.0))
		if Geometry2D.is_point_in_polygon(p, pit_poly.duplicate()) or _near_slope(p, 40.0):
			continue
		var base := Color(0.36, 0.32, 0.28).lerp(Color(0.55, 0.5, 0.44), rng.randf())
		pebbles.append({"p": p, "r": rng.randf_range(5.0, 16.0), "c": base, "sq": rng.randf_range(0.65, 0.95), "rot": rng.randf() * PI})
	# roots: tapering, with small side shoots
	for i in 5:
		var x: float = [36.0, 140.0, 590.0, 680.0, 250.0][i] + rng.randf_range(-16.0, 16.0)
		if i == 4:
			continue
		var pts := PackedVector2Array()
		var y: float = Pit.SURFACE_Y
		var px := x
		for k in 11:
			pts.append(Vector2(px, y))
			y += rng.randf_range(36.0, 70.0)
			px += rng.randf_range(-20.0, 20.0)
		var shoots: Array = []
		for k in range(2, pts.size() - 1, 2):
			var dir: float = -1.0 if rng.randf() < 0.5 else 1.0
			var a: Vector2 = pts[k]
			shoots.append([a, a + Vector2(dir * rng.randf_range(24, 50), rng.randf_range(14, 40)), a + Vector2(dir * rng.randf_range(40, 80), rng.randf_range(30, 70))])
		roots.append({"pts": pts, "shoots": shoots})
	# far and near hills along the horizon
	var hx := -40.0
	while hx <= Pit.W + 40.0:
		hills_far.append(Vector2(hx, Pit.SURFACE_Y - 46.0 - sin(hx * 0.009 + 1.3) * 26.0 - sin(hx * 0.023) * 10.0))
		hills_near.append(Vector2(hx, Pit.SURFACE_Y - 18.0 - sin(hx * 0.015 + 4.0) * 14.0 - sin(hx * 0.05) * 5.0))
		hx += 20.0
	# grains on the pit's back wall
	for i in 260:
		var p := Vector2(rng.randf_range(Pit.RIM_L.x, Pit.RIM_R.x), rng.randf_range(Pit.SURFACE_Y + 4.0, Pit.VERTEX.y))
		if Geometry2D.is_point_in_polygon(p, pit_poly):
			wall_specks.append([p, rng.randf_range(0.7, 1.8), rng.randf() < 0.5])


func _near_slope(p: Vector2, dist: float) -> bool:
	for side in [-1, 1]:
		var a: Vector2 = Pit.rim(side)
		var q: Vector2 = Geometry2D.get_closest_point_to_segment(p, a, Pit.VERTEX)
		if q.distance_to(p) < dist:
			return true
	return false


func set_day(t: float) -> void:
	if absf(t - day_t) < 0.0005:
		return
	day_t = t
	queue_redraw()


static func sky_colors(t: float) -> Array:
	for i in SKY_KEYS.size() - 1:
		var a: Array = SKY_KEYS[i]
		var b: Array = SKY_KEYS[i + 1]
		if t <= float(b[0]):
			var k: float = (t - float(a[0])) / (float(b[0]) - float(a[0]))
			return [(a[1] as Color).lerp(b[1], k), (a[2] as Color).lerp(b[2], k)]
	var last: Array = SKY_KEYS[SKY_KEYS.size() - 1]
	return [last[1], last[2]]


func _draw() -> void:
	var W: float = Pit.W
	var H: float = Pit.H
	var sy: float = Pit.SURFACE_Y
	var sky: Array = sky_colors(day_t)
	var top: Color = sky[0]
	var hor: Color = sky[1]
	var mid: Color = top.lerp(hor, 0.55)
	draw_polygon(PackedVector2Array([Vector2(-40, -40), Vector2(W + 40, -40), Vector2(W + 40, 230), Vector2(-40, 230)]),
		PackedColorArray([top, top, mid, mid]))
	draw_polygon(PackedVector2Array([Vector2(-40, 230), Vector2(W + 40, 230), Vector2(W + 40, sy), Vector2(-40, sy)]),
		PackedColorArray([mid, mid, hor, hor]))
	# stars come out at dusk
	var night: float = clampf((day_t - 0.7) / 0.3, 0.0, 1.0)
	if night > 0.0:
		for s in stars:
			draw_circle(s[0], s[1], Color(1, 1, 0.95, night * (0.45 + 0.5 * float(s[2]))))
	# sun sinks and reddens; the moon rises at night
	var sun_p := Vector2(lerpf(590.0, 470.0, day_t), lerpf(118.0, 470.0, pow(day_t, 1.6)))
	var sun_c := Color(1.0, 0.95, 0.72).lerp(Color(1.0, 0.45, 0.25), clampf(day_t * 1.3, 0.0, 1.0))
	if sun_p.y < sy + 40.0:
		for k in 4:
			draw_circle(sun_p, 46.0 + 22.0 * (4 - k), Color(sun_c, 0.05 + 0.02 * k))
		draw_circle(sun_p, 46.0, sun_c)
	if night > 0.0:
		var moon_p := Vector2(150, 130)
		draw_circle(moon_p, 70.0, Color(0.85, 0.88, 1.0, 0.08 * night))
		draw_circle(moon_p, 32.0, Color(0.92, 0.93, 0.98, night))
		draw_circle(moon_p + Vector2(10, -6), 28.0, Color(top, night))
	# hills
	var far_c: Color = Color(0.55, 0.62, 0.55).lerp(hor, 0.45).lerp(Color(0.12, 0.1, 0.2), night * 0.7)
	var near_c: Color = Color(0.36, 0.5, 0.3).lerp(hor, 0.2).lerp(Color(0.08, 0.08, 0.14), night * 0.75)
	_fill_down(hills_far, sy + 2.0, far_c)
	_fill_down(hills_near, sy + 2.0, near_c)
	# soil layers
	for st in strata:
		draw_colored_polygon(st["poly"], st["c"])
		draw_polyline(st["line"], (st["c"] as Color).lightened(0.08), 2.0)
	for sp in speckles:
		draw_circle(sp[0], sp[1], sp[2])
	# roots
	for r in roots:
		var pts: PackedVector2Array = r["pts"]
		for k in pts.size() - 1:
			var w: float = lerpf(9.0, 2.0, float(k) / float(pts.size() - 1))
			draw_line(pts[k], pts[k + 1], Color(0.27, 0.18, 0.1), w)
			draw_line(pts[k] + Vector2(-w * 0.2, 0), pts[k + 1] + Vector2(-w * 0.2, 0), Color(0.42, 0.3, 0.18), maxf(w * 0.3, 1.0))
		for sh in r["shoots"]:
			draw_polyline(PackedVector2Array(sh), Color(0.3, 0.2, 0.12), 2.0)
	# pebbles with a lit top and a shadow side
	for pb in pebbles:
		var p: Vector2 = pb["p"]
		var rr: float = pb["r"]
		var c: Color = pb["c"]
		draw_set_transform(p + Vector2(2, 3), float(pb["rot"]), Vector2(1.0, float(pb["sq"])))
		draw_circle(Vector2.ZERO, rr, Color(0, 0, 0, 0.25))
		draw_set_transform(p, float(pb["rot"]), Vector2(1.0, float(pb["sq"])))
		draw_circle(Vector2.ZERO, rr, c)
		draw_circle(Vector2(-rr * 0.25, -rr * 0.3), rr * 0.55, c.lightened(0.12))
		draw_circle(Vector2(-rr * 0.35, -rr * 0.4), rr * 0.2, Color(1, 1, 1, 0.18))
		draw_set_transform(Vector2.ZERO, 0.0, Vector2.ONE)
	# the funnel: the pit's curved back wall, lit from the top
	var wall_top := Color(0.66, 0.54, 0.38)
	var wall_bot := Color(0.3, 0.22, 0.15)
	draw_polygon(pit_poly, PackedColorArray([wall_top, wall_top, wall_bot]))
	var depth: float = Pit.VERTEX.y - sy
	for k in range(1, 9):
		var tt: float = float(k) / 9.0
		var l: Vector2 = Pit.slope_point(-1, tt)
		var r: Vector2 = Pit.slope_point(1, tt)
		var cx: float = (l.x + r.x) * 0.5
		var half: float = (r.x - l.x) * 0.5
		var ry: float = 10.0 + 8.0 * (1.0 - tt)
		var arc := PackedVector2Array()
		for j in 25:
			var a: float = lerpf(0.06, PI - 0.06, float(j) / 24.0)
			arc.append(Vector2(cx + cos(a) * half, l.y + sin(a) * ry))
		draw_polyline(arc, Color(0.2, 0.14, 0.09, 0.2 * (1.0 - tt * 0.5)), 2.0)
	for ws in wall_specks:
		var a: float = 0.35
		draw_circle(ws[0], ws[1], Color(0.95, 0.85, 0.65, a) if ws[2] else Color(0.15, 0.1, 0.06, a))
	# soft shadow in the pit's lower half
	draw_polygon(PackedVector2Array([Pit.slope_point(-1, 0.45), Pit.slope_point(1, 0.45), Pit.VERTEX]),
		PackedColorArray([Color(0, 0, 0, 0.0), Color(0, 0, 0, 0.0), Color(0, 0, 0, 0.35)]))
	# a wedge of loose sand under each slope
	var sand := Color(0.88, 0.76, 0.54)
	var sand_deep := Color(0.7, 0.56, 0.36, 0.0)
	for side in [-1, 1]:
		var rim: Vector2 = Pit.rim(side)
		var n: Vector2 = (Pit.VERTEX - rim).normalized().orthogonal() * float(side)
		if n.y < 0.0:
			n = -n
		var a := rim + n * 30.0
		var b := Pit.VERTEX + n * 30.0
		draw_polygon(PackedVector2Array([rim, Pit.VERTEX, b, a]), PackedColorArray([sand, sand, sand_deep, sand_deep]))
		draw_line(rim, Pit.VERTEX, Color(0.95, 0.85, 0.63), 7.0)
		draw_line(rim + n * 4.0, Pit.VERTEX + n * 4.0, Color(0.72, 0.58, 0.38, 0.7), 2.0)
	# strike zone hint
	var zl: Vector2 = Pit.slope_point(-1, Pit.STRIKE_T)
	var zr: Vector2 = Pit.slope_point(1, Pit.STRIKE_T)
	draw_line(zl, Pit.VERTEX, Color(1.0, 0.58, 0.3, 0.6), 9.0)
	draw_line(zr, Pit.VERTEX, Color(1.0, 0.58, 0.3, 0.6), 9.0)
	# turf along the surface
	var turf := Color(0.34, 0.52, 0.2).lerp(Color(0.12, 0.18, 0.14), night * 0.6)
	draw_rect(Rect2(-40, sy - 3, Pit.RIM_L.x + 40, 9), turf)
	draw_rect(Rect2(Pit.RIM_R.x, sy - 3, W - Pit.RIM_R.x + 40, 9), turf)
	draw_rect(Rect2(-40, sy + 6, Pit.RIM_L.x + 40, 4), Color(0.28, 0.2, 0.12))
	draw_rect(Rect2(Pit.RIM_R.x, sy + 6, W - Pit.RIM_R.x + 40, 4), Color(0.28, 0.2, 0.12))


func _fill_down(line: PackedVector2Array, bottom: float, col: Color) -> void:
	var poly := line.duplicate()
	poly.append(Vector2(Pit.W + 40.0, bottom))
	poly.append(Vector2(-40.0, bottom))
	draw_colored_polygon(poly, col)
