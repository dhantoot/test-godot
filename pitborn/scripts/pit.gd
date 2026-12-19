extends RefCounted
## Geometry of the pit on the 720 x 1280 portrait screen.
## The pit is a V: two slopes from the rim corners down to the vertex.

const W := 720.0
const H := 1280.0
const SURFACE_Y := 448.0
const RIM_L := Vector2(70.0, 448.0)
const RIM_R := Vector2(650.0, 448.0)
const VERTEX := Vector2(360.0, 1000.0)
## Bugs at or past this depth (0 = rim, 1 = vertex) can be clamped.
const STRIKE_T := 0.82


static func rim(side: int) -> Vector2:
	return RIM_L if side < 0 else RIM_R


static func slope_point(side: int, t: float) -> Vector2:
	return rim(side).lerp(VERTEX, clampf(t, 0.0, 1.0))


## Angle of the downhill direction of one slope.
static func slope_angle(side: int) -> float:
	return (VERTEX - rim(side)).angle()


static func pit_polygon() -> PackedVector2Array:
	return PackedVector2Array([RIM_L, RIM_R, VERTEX])
