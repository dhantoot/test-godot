extends Node3D
## Stores and renders the placed blocks on a 1 m grid.
## Cell (x, y, z) covers the box from (x, y, z) to (x+1, y+1, z+1).

signal changed

const BlockTypes := preload("res://scripts/block_types.gd")
const BLOCK_SHADER := preload("res://shaders/block.gdshader")
const SAVE_PATH := "user://sandbox_save.json"

var _blocks := {}  # Vector3i -> {"id": int, "node": StaticBody3D}
var _mesh: BoxMesh
var _shape: BoxShape3D
var _materials: Array[Material] = []


func _ready() -> void:
	_mesh = BoxMesh.new()
	_mesh.size = Vector3.ONE
	_shape = BoxShape3D.new()
	_shape.size = Vector3.ONE
	for def in BlockTypes.TYPES:
		_materials.append(_make_material(def))


func type_count() -> int:
	return _materials.size()


func world_to_cell(pos: Vector3) -> Vector3i:
	return Vector3i(floori(pos.x), floori(pos.y), floori(pos.z))


func cell_center(cell: Vector3i) -> Vector3:
	return Vector3(cell) + Vector3(0.5, 0.5, 0.5)


func has_block(cell: Vector3i) -> bool:
	return _blocks.has(cell)


func get_block_id(cell: Vector3i) -> int:
	if not _blocks.has(cell):
		return -1
	return _blocks[cell]["id"]


func block_count() -> int:
	return _blocks.size()


func place_block(cell: Vector3i, id: int) -> bool:
	if _blocks.has(cell) or id < 0 or id >= _materials.size():
		return false
	var body := StaticBody3D.new()
	body.position = cell_center(cell)
	body.set_meta("cell", cell)
	var mesh_instance := MeshInstance3D.new()
	mesh_instance.mesh = _mesh
	mesh_instance.material_override = _materials[id]
	body.add_child(mesh_instance)
	var collision := CollisionShape3D.new()
	collision.shape = _shape
	body.add_child(collision)
	add_child(body)
	_blocks[cell] = {"id": id, "node": body}
	changed.emit()
	return true


func remove_block(cell: Vector3i) -> bool:
	if not _blocks.has(cell):
		return false
	var node: Node = _blocks[cell]["node"]
	node.queue_free()
	_blocks.erase(cell)
	changed.emit()
	return true


func clear() -> void:
	for cell in _blocks:
		var node: Node = _blocks[cell]["node"]
		node.queue_free()
	_blocks.clear()
	changed.emit()


func save_to_file() -> bool:
	var list := []
	for cell in _blocks:
		var c: Vector3i = cell
		list.append([c.x, c.y, c.z, _blocks[c]["id"]])
	var file := FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	if file == null:
		push_warning("Could not write %s (error %d)" % [SAVE_PATH, FileAccess.get_open_error()])
		return false
	file.store_string(JSON.stringify({"version": 1, "blocks": list}))
	file.close()
	return true


func has_save() -> bool:
	return FileAccess.file_exists(SAVE_PATH)


func load_from_file() -> bool:
	if not has_save():
		return false
	var data = JSON.parse_string(FileAccess.get_file_as_string(SAVE_PATH))
	if typeof(data) != TYPE_DICTIONARY or not data.has("blocks"):
		push_warning("Save file %s is not valid" % SAVE_PATH)
		return false
	clear()
	for entry in data["blocks"]:
		if entry is Array and entry.size() == 4:
			place_block(Vector3i(int(entry[0]), int(entry[1]), int(entry[2])), int(entry[3]))
	return true


func _make_material(def: Dictionary) -> Material:
	var color: Color = def["color"]
	if color.a < 1.0:
		# Transparent blocks (glass) use a standard material.
		var glass := StandardMaterial3D.new()
		glass.albedo_color = color
		glass.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		glass.roughness = 0.05
		glass.metallic_specular = 0.9
		return glass
	var mat := ShaderMaterial.new()
	mat.shader = BLOCK_SHADER
	mat.set_shader_parameter("albedo", color)
	mat.set_shader_parameter("roughness_value", float(def.get("roughness", 0.85)))
	mat.set_shader_parameter("metallic_value", float(def.get("metallic", 0.0)))
	return mat
