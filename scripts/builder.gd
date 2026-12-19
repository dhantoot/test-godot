extends Node3D
## Block building: aims a ray from the screen center, shows a ghost block
## where the next block will go, and handles place / remove / select / save.

const BlockTypes := preload("res://scripts/block_types.gd")

@export var reach := 9.0  ## How far past the character you can build, in meters.
@export var max_height := 64  ## Highest cell row you can build in.
@export var repeat_delay := 0.3  ## Hold place/remove this long to start repeating.
@export var repeat_interval := 0.15

var selected := 0

var _ghost: MeshInstance3D
var _ghost_mat: StandardMaterial3D
var _outline: MeshInstance3D
var _place_cell := Vector3i.ZERO
var _remove_cell := Vector3i.ZERO
var _can_place := false
var _can_remove := false
var _hold_timer := 0.0
var _skip_frame := -1

@onready var player = $"../Player"
@onready var blocks = $"../Blocks"
@onready var hud = $"../HUD"


func _ready() -> void:
	_ghost_mat = StandardMaterial3D.new()
	_ghost_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_ghost_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	var ghost_mesh := BoxMesh.new()
	ghost_mesh.size = Vector3.ONE * 1.02
	_ghost = MeshInstance3D.new()
	_ghost.mesh = ghost_mesh
	_ghost.material_override = _ghost_mat
	_ghost.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_ghost.visible = false
	add_child(_ghost)

	var outline_mat := StandardMaterial3D.new()
	outline_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	outline_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	outline_mat.albedo_color = Color(0.0, 0.0, 0.0, 0.18)
	var outline_mesh := BoxMesh.new()
	outline_mesh.size = Vector3.ONE * 1.015
	_outline = MeshInstance3D.new()
	_outline.mesh = outline_mesh
	_outline.material_override = outline_mat
	_outline.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_outline.visible = false
	add_child(_outline)

	blocks.changed.connect(_on_blocks_changed)
	_select(0)


func _unhandled_input(event: InputEvent) -> void:
	# A click while the mouse is free just grabs the mouse again.
	var mouse_free := Input.mouse_mode != Input.MOUSE_MODE_CAPTURED
	if event is InputEventMouseButton and event.pressed and mouse_free:
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
		_skip_frame = Engine.get_process_frames()
		get_viewport().set_input_as_handled()
		return

	if event is InputEventKey and event.pressed and not event.echo:
		var code: int = event.physical_keycode
		if code == KEY_ESCAPE:
			if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
				Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
			else:
				Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
			get_viewport().set_input_as_handled()
			return
		if code == KEY_F5:
			_save()
			return
		if code == KEY_F9:
			_load()
			return
		if code >= KEY_1 and code <= KEY_9:
			var index: int = code - int(KEY_1)
			if index < blocks.type_count():
				_select(index)
			return

	# Wheel and shoulder buttons are handled as events (the wheel never stays "held").
	if event.is_action_pressed("block_next"):
		_select(selected + 1)
	elif event.is_action_pressed("block_prev"):
		_select(selected - 1)


func _process(delta: float) -> void:
	_update_target()
	if Engine.get_process_frames() == _skip_frame:
		return

	var place_held := Input.is_action_pressed("place_block")
	var remove_held := Input.is_action_pressed("remove_block")
	if Input.is_action_just_pressed("place_block"):
		_place()
		_hold_timer = repeat_delay
	elif Input.is_action_just_pressed("remove_block"):
		_remove()
		_hold_timer = repeat_delay
	elif place_held or remove_held:
		_hold_timer -= delta
		if _hold_timer <= 0.0:
			_hold_timer = repeat_interval
			if place_held:
				_place()
			else:
				_remove()


func _update_target() -> void:
	_can_place = false
	_can_remove = false
	var cam: Camera3D = player.camera
	if cam == null:
		return

	var center := get_viewport().get_visible_rect().size * 0.5
	var from := cam.project_ray_origin(center)
	var dir := cam.project_ray_normal(center)
	# Start the ray level with the character's head so blocks between the
	# camera and the character are never targeted.
	var head: Vector3 = player.global_position + Vector3(0.0, 1.5, 0.0)
	from += dir * maxf(0.0, (head - from).dot(dir))
	var to := from + dir * reach

	var query := PhysicsRayQueryParameters3D.create(from, to)
	var excluded: Array[RID] = [player.get_rid()]
	query.exclude = excluded
	var hit := get_world_3d().direct_space_state.intersect_ray(query)

	if not hit.is_empty():
		var pos: Vector3 = hit["position"]
		var normal: Vector3 = hit["normal"]
		var collider: Object = hit["collider"]
		if collider != null and collider.has_meta("cell"):
			_remove_cell = collider.get_meta("cell")
			_can_remove = true
		_place_cell = blocks.world_to_cell(pos + normal * 0.5)
		_can_place = (
			_place_cell.y >= 0
			and _place_cell.y < max_height
			and not blocks.has_block(_place_cell)
			and not _overlaps_player(_place_cell)
		)

	_ghost.visible = _can_place
	if _can_place:
		_ghost.global_position = blocks.cell_center(_place_cell)
	_outline.visible = _can_remove
	if _can_remove:
		_outline.global_position = blocks.cell_center(_remove_cell)


func _overlaps_player(cell: Vector3i) -> bool:
	var p: Vector3 = player.global_position
	var pmin := p + Vector3(-0.35, 0.05, -0.35)
	var pmax := p + Vector3(0.35, 1.8, 0.35)
	var cmin := Vector3(cell)
	var cmax := cmin + Vector3.ONE
	return (
		pmin.x < cmax.x and pmax.x > cmin.x
		and pmin.y < cmax.y and pmax.y > cmin.y
		and pmin.z < cmax.z and pmax.z > cmin.z
	)


func _place() -> void:
	if _can_place:
		blocks.place_block(_place_cell, selected)
		_update_target()


func _remove() -> void:
	if _can_remove:
		blocks.remove_block(_remove_cell)
		_can_remove = false
		_outline.visible = false


func _select(index: int) -> void:
	selected = posmod(index, blocks.type_count())
	var color: Color = BlockTypes.TYPES[selected]["color"]
	_ghost_mat.albedo_color = Color(color.r, color.g, color.b, 0.45)
	hud.set_selected(selected)


func _save() -> void:
	if blocks.save_to_file():
		hud.show_message("Saved %d blocks" % blocks.block_count())
	else:
		hud.show_message("Could not save")


func _load() -> void:
	if blocks.load_from_file():
		hud.show_message("Loaded %d blocks" % blocks.block_count())
	else:
		hud.show_message("No save yet. Press F5 to save.")


func _on_blocks_changed() -> void:
	hud.set_block_count(blocks.block_count())
