extends CanvasLayer
## Minimal HUD built in code: stats, biomass bar, banners, perk draft, results.

signal perk_chosen(id: String)
signal restart_pressed

var root: Control
var stats_label: Label
var wave_label: Label
var bar: ProgressBar
var help_label: Label
var banner_label: Label
var banner_sub: Label
var draft_layer: ColorRect
var draft_box: VBoxContainer
var result_layer: ColorRect
var result_title: Label
var result_body: Label


func _ready() -> void:
	root = Control.new()
	root.set_anchors_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	add_child(root)

	bar = ProgressBar.new()
	bar.show_percentage = false
	bar.position = Vector2(20, 18)
	bar.size = Vector2(680, 22)
	bar.min_value = 0.0
	bar.max_value = 1.0
	bar.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var bg := StyleBoxFlat.new()
	bg.bg_color = Color(0.1, 0.08, 0.06, 0.7)
	bg.set_corner_radius_all(6)
	var fill := StyleBoxFlat.new()
	fill.bg_color = Color(0.55, 0.85, 0.35)
	fill.set_corner_radius_all(6)
	bar.add_theme_stylebox_override("background", bg)
	bar.add_theme_stylebox_override("fill", fill)
	root.add_child(bar)

	stats_label = _label(Vector2(20, 46), Vector2(460, 40), 28, HORIZONTAL_ALIGNMENT_LEFT)
	wave_label = _label(Vector2(440, 46), Vector2(260, 40), 28, HORIZONTAL_ALIGNMENT_RIGHT)
	help_label = _label(Vector2(20, 1200), Vector2(680, 70), 20, HORIZONTAL_ALIGNMENT_CENTER)
	help_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	help_label.text = "Swipe up: flick sand  |  Hold: clamp, then drag down and steer  |  Double-tap: hide\nKeys: A / D flick, Space hide"
	help_label.modulate = Color(1, 1, 1, 0.75)

	banner_label = _label(Vector2(0, 560), Vector2(720, 80), 64, HORIZONTAL_ALIGNMENT_CENTER)
	banner_sub = _label(Vector2(50, 650), Vector2(620, 200), 28, HORIZONTAL_ALIGNMENT_CENTER)
	banner_sub.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART

	draft_layer = _dim_layer()
	var center := CenterContainer.new()
	center.set_anchors_preset(Control.PRESET_FULL_RECT)
	draft_layer.add_child(center)
	draft_box = VBoxContainer.new()
	draft_box.add_theme_constant_override("separation", 18)
	center.add_child(draft_box)

	result_layer = _dim_layer()
	var rcenter := CenterContainer.new()
	rcenter.set_anchors_preset(Control.PRESET_FULL_RECT)
	result_layer.add_child(rcenter)
	var rbox := VBoxContainer.new()
	rbox.add_theme_constant_override("separation", 24)
	rcenter.add_child(rbox)
	result_title = Label.new()
	result_title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	result_title.add_theme_font_size_override("font_size", 56)
	rbox.add_child(result_title)
	result_body = Label.new()
	result_body.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	result_body.add_theme_font_size_override("font_size", 28)
	rbox.add_child(result_body)
	var again := Button.new()
	again.text = "Play again"
	again.custom_minimum_size = Vector2(420, 100)
	again.add_theme_font_size_override("font_size", 34)
	again.pressed.connect(func() -> void: restart_pressed.emit())
	rbox.add_child(again)


func _label(pos: Vector2, size: Vector2, font_size: int, align: HorizontalAlignment) -> Label:
	var l := Label.new()
	l.position = pos
	l.size = size
	l.horizontal_alignment = align
	l.add_theme_font_size_override("font_size", font_size)
	l.add_theme_constant_override("outline_size", 8)
	l.add_theme_color_override("font_outline_color", Color(0, 0, 0, 0.75))
	l.mouse_filter = Control.MOUSE_FILTER_IGNORE
	root.add_child(l)
	return l


func _dim_layer() -> ColorRect:
	var c := ColorRect.new()
	c.color = Color(0, 0, 0, 0.72)
	c.set_anchors_preset(Control.PRESET_FULL_RECT)
	c.mouse_filter = Control.MOUSE_FILTER_STOP
	c.visible = false
	root.add_child(c)
	return c


func update_stats(hp: int, max_hp: int, wave: int, waves: int, chitin: int, bar_value: float, bar_goal: float) -> void:
	stats_label.text = "HP %d/%d    Chitin %d" % [hp, max_hp, chitin]
	wave_label.text = "Wave %d/%d" % [wave, waves]
	bar.value = clampf(bar_value / maxf(bar_goal, 1.0), 0.0, 1.0)


func show_banner(title: String, sub: String) -> void:
	banner_label.text = title
	banner_sub.text = sub
	banner_label.visible = true
	banner_sub.visible = true


func hide_banner() -> void:
	banner_label.visible = false
	banner_sub.visible = false


func show_draft(options: Array) -> void:
	for c in draft_box.get_children():
		c.queue_free()
	var title := Label.new()
	title.text = "Mutation: pick 1"
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	title.add_theme_font_size_override("font_size", 44)
	draft_box.add_child(title)
	for p in options:
		var b := Button.new()
		b.text = "%s\n%s" % [p["name"], p["desc"]]
		b.custom_minimum_size = Vector2(620, 140)
		b.add_theme_font_size_override("font_size", 26)
		b.pressed.connect(_on_perk_button.bind(String(p["id"])))
		draft_box.add_child(b)
	draft_layer.visible = true


func hide_draft() -> void:
	draft_layer.visible = false


func show_results(title: String, body: String) -> void:
	result_title.text = title
	result_body.text = body
	result_layer.visible = true


func _on_perk_button(id: String) -> void:
	perk_chosen.emit(id)
