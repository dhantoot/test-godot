extends Node3D
## Scene setup: makes sure the input map exists, aims the sun, and loads
## the last save (or builds a small starter area on first run).

const InputDefaults := preload("res://scripts/input_defaults.gd")

@onready var blocks = $Blocks
@onready var sun: DirectionalLight3D = $Sun
@onready var hud = $HUD


func _enter_tree() -> void:
	InputDefaults.ensure_actions()


func _ready() -> void:
	sun.rotation_degrees = Vector3(-50.0, 30.0, 0.0)
	if blocks.has_save() and blocks.load_from_file():
		hud.show_message("Loaded your last save", 3.0)
	else:
		_build_starter_area()
		hud.show_message("Right click to place, left click to remove", 4.0)


func _build_starter_area() -> void:
	# Ids match the order in block_types.gd.
	const GRASS := 0
	const STONE := 2
	const WOOD := 3
	const BRICK := 4
	const GLASS := 5
	const GOLD := 6

	# Stone platform (one block high, so you can jump onto it).
	for x in range(4, 10):
		for z in range(-10, -4):
			blocks.place_block(Vector3i(x, 0, z), STONE)
	blocks.place_block(Vector3i(6, 1, -7), GOLD)

	# A tree: wood trunk with a grass canopy.
	for y in 4:
		blocks.place_block(Vector3i(-6, y, -6), WOOD)
	for x in range(-8, -3):
		for z in range(-8, -3):
			for y in range(4, 6):
				if abs(x + 6) + abs(z + 6) <= 3:
					blocks.place_block(Vector3i(x, y, z), GRASS)
	blocks.place_block(Vector3i(-6, 6, -6), GRASS)

	# A short brick wall with a window.
	for x in range(-3, 3):
		for y in 3:
			var id := GLASS if (y == 1 and (x == -1 or x == 0)) else BRICK
			blocks.place_block(Vector3i(x, y, -12), id)
