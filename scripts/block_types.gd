extends RefCounted
## Block catalog. The index in TYPES is the block id stored in save files,
## so add new types at the end to keep old saves valid.

const TYPES := [
	{"name": "Grass", "color": Color(0.36, 0.66, 0.29)},
	{"name": "Dirt", "color": Color(0.47, 0.33, 0.21)},
	{"name": "Stone", "color": Color(0.55, 0.56, 0.58)},
	{"name": "Wood", "color": Color(0.62, 0.43, 0.24)},
	{"name": "Brick", "color": Color(0.66, 0.27, 0.22)},
	{"name": "Glass", "color": Color(0.7, 0.88, 1.0, 0.35)},
	{"name": "Gold", "color": Color(0.95, 0.77, 0.2), "metallic": 0.8, "roughness": 0.3},
	{"name": "Snow", "color": Color(0.95, 0.97, 1.0), "roughness": 0.6},
]
