extends CanvasLayer
## On-screen UI: crosshair, block hotbar, block count, help and messages.
## Built in code so there is nothing to wire up in the editor.

const BlockTypes := preload("res://scripts/block_types.gd")
const HELP_TEXT := (
	"WASD move   Shift sprint   Space jump\n"
	+ "Right click place   Left click remove\n"
	+ "1-8 / wheel pick block   F5 save   F9 load\n"
	+ "Esc free mouse   H hide help"
)

var _slot_styles: Array[StyleBoxFlat] = []
var _name_label: Label
var _count_label: Label
var _help_label: Label
var _message_label: Label
var _message_time := 0.0
var _selected := 0


func _ready() -> void:
	var root := Control.new()
	root.set_anchors_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	add_child(root)

	var crosshair := _make_label("+", 28)
	crosshair.set_anchors_preset(Control.PRESET_FULL_RECT)
	crosshair.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	crosshair.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	root.add_child(crosshair)

	_help_label = _make_label(HELP_TEXT, 15)
	_help_label.position = Vector2(16, 12)
	root.add_child(_help_label)

	_count_label = _make_label("Blocks: 0", 16)
	_count_label.set_anchors_preset(Control.PRESET_FULL_RECT)
	_count_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_count_label.offset_right = -16
	_count_label.offset_top = 12
	root.add_child(_count_label)

	_message_label = _make_label("", 20)
	_message_label.set_anchors_preset(Control.PRESET_FULL_RECT)
	_message_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_message_label.offset_top = 60
	_message_label.visible = false
	root.add_child(_message_label)

	# Hotbar along the bottom edge.
	var bottom := VBoxContainer.new()
	bottom.set_anchors_preset(Control.PRESET_FULL_RECT)
	bottom.alignment = BoxContainer.ALIGNMENT_END
	bottom.mouse_filter = Control.MOUSE_FILTER_IGNORE
	bottom.add_theme_constant_override("separation", 6)
	root.add_child(bottom)

	_name_label = _make_label("", 18)
	_name_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	bottom.add_child(_name_label)

	var center := CenterContainer.new()
	center.mouse_filter = Control.MOUSE_FILTER_IGNORE
	bottom.add_child(center)

	var bar := HBoxContainer.new()
	bar.mouse_filter = Control.MOUSE_FILTER_IGNORE
	bar.add_theme_constant_override("separation", 6)
	center.add_child(bar)

	for i in BlockTypes.TYPES.size():
		var color: Color = BlockTypes.TYPES[i]["color"]
		var style := StyleBoxFlat.new()
		style.bg_color = Color(color.r, color.g, color.b, 1.0)
		style.set_corner_radius_all(6)
		style.set_border_width_all(3)
		style.border_color = Color(0, 0, 0, 0.6)
		_slot_styles.append(style)

		var slot := Panel.new()
		slot.custom_minimum_size = Vector2(52, 52)
		slot.mouse_filter = Control.MOUSE_FILTER_IGNORE
		slot.add_theme_stylebox_override("panel", style)
		bar.add_child(slot)

		var number := _make_label(str(i + 1), 14)
		number.position = Vector2(6, 2)
		slot.add_child(number)

	var spacer := Control.new()
	spacer.custom_minimum_size = Vector2(0, 14)
	spacer.mouse_filter = Control.MOUSE_FILTER_IGNORE
	bottom.add_child(spacer)

	set_selected(_selected)


func _process(delta: float) -> void:
	if _message_time > 0.0:
		_message_time -= delta
		if _message_time <= 0.0:
			_message_label.visible = false


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo and event.physical_keycode == KEY_H:
		_help_label.visible = not _help_label.visible


func set_selected(index: int) -> void:
	_selected = index
	if _slot_styles.is_empty():
		return  # Not built yet; _ready applies it.
	for i in _slot_styles.size():
		var style := _slot_styles[i]
		if i == index:
			style.border_color = Color(1, 1, 1, 1)
			style.set_border_width_all(4)
		else:
			style.border_color = Color(0, 0, 0, 0.6)
			style.set_border_width_all(3)
	_name_label.text = BlockTypes.TYPES[index]["name"]


func set_block_count(count: int) -> void:
	if _count_label:
		_count_label.text = "Blocks: %d" % count


func show_message(text: String, seconds := 2.0) -> void:
	_message_label.text = text
	_message_label.visible = true
	_message_time = seconds


func _make_label(text: String, font_size: int) -> Label:
	var label := Label.new()
	label.text = text
	label.mouse_filter = Control.MOUSE_FILTER_IGNORE
	label.add_theme_font_size_override("font_size", font_size)
	label.add_theme_color_override("font_color", Color(1, 1, 1))
	label.add_theme_color_override("font_outline_color", Color(0, 0, 0, 0.85))
	label.add_theme_constant_override("outline_size", 5)
	return label
