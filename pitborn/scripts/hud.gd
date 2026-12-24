extends CanvasLayer
## Minimal HUD built in code: stats, biomass bar, banners, perk draft, results.

signal perk_chosen(id: String)
signal restart_pressed
signal pause_pressed
signal resume_pressed
signal settings_changed

const SENSITIVITY_NAMES := ["Low", "Normal", "High"]

var root: Control
var stats_label: Label
var wave_label: Label
var bar: ProgressBar
var help_label: Label
var banner_label: Label
var banner_sub: Label
var banner_panel: Panel
var draft_layer: ColorRect
var draft_box: VBoxContainer
var result_layer: ColorRect
var result_title: Label
var result_body: Label
var pause_button: Button
var pause_layer: ColorRect
var master_slider: HSlider
var music_slider: HSlider
var sfx_slider: HSlider
var vibration_check: CheckButton
var shake_check: CheckButton
var help_check: CheckButton
var sensitivity_option: OptionButton
## Set by the game: the settings object and the audio player.
var settings = null
var audio = null


func _ready() -> void:
	root = Control.new()
	root.set_anchors_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	root.theme = _make_theme()
	add_child(root)

	bar = ProgressBar.new()
	bar.show_percentage = false
	bar.position = Vector2(20, 18)
	bar.size = Vector2(680, 22)
	bar.min_value = 0.0
	bar.max_value = 1.0
	bar.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var bg := StyleBoxFlat.new()
	bg.bg_color = Color(0.1, 0.08, 0.06, 0.75)
	bg.set_corner_radius_all(11)
	bg.set_border_width_all(2)
	bg.border_color = Color(0.92, 0.8, 0.55, 0.6)
	var fill := StyleBoxFlat.new()
	fill.bg_color = Color(0.55, 0.85, 0.35)
	fill.set_corner_radius_all(11)
	fill.border_width_top = 6
	fill.border_color = Color(0.75, 0.97, 0.55)
	bar.add_theme_stylebox_override("background", bg)
	bar.add_theme_stylebox_override("fill", fill)
	root.add_child(bar)

	stats_label = _label(Vector2(20, 46), Vector2(460, 40), 28, HORIZONTAL_ALIGNMENT_LEFT)
	wave_label = _label(Vector2(380, 46), Vector2(220, 40), 28, HORIZONTAL_ALIGNMENT_RIGHT)
	pause_button = Button.new()
	pause_button.text = "II"
	pause_button.position = Vector2(616, 46)
	pause_button.size = Vector2(84, 72)
	pause_button.add_theme_font_size_override("font_size", 32)
	pause_button.focus_mode = Control.FOCUS_NONE
	pause_button.pressed.connect(_on_pause_button)
	root.add_child(pause_button)
	help_label = _label(Vector2(20, 1200), Vector2(680, 70), 20, HORIZONTAL_ALIGNMENT_CENTER)
	help_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	help_label.text = "Swipe up: flick sand  |  Hold: clamp, then drag down and steer  |  Double-tap: hide\nKeys: A / D flick, Space hide"
	help_label.modulate = Color(1, 1, 1, 0.75)

	banner_panel = Panel.new()
	banner_panel.position = Vector2(30, 540)
	banner_panel.size = Vector2(660, 330)
	banner_panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var bp := StyleBoxFlat.new()
	bp.bg_color = Color(0.08, 0.06, 0.04, 0.62)
	bp.set_corner_radius_all(26)
	bp.set_border_width_all(3)
	bp.border_color = Color(0.92, 0.78, 0.5, 0.7)
	banner_panel.add_theme_stylebox_override("panel", bp)
	banner_panel.visible = false
	root.add_child(banner_panel)
	banner_label = _label(Vector2(0, 560), Vector2(720, 80), 64, HORIZONTAL_ALIGNMENT_CENTER)
	banner_label.add_theme_color_override("font_color", Color(1.0, 0.86, 0.55))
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
	again.pressed.connect(_on_restart_button)
	rbox.add_child(again)

	_build_pause_menu()


func _build_pause_menu() -> void:
	pause_layer = _dim_layer()
	var center := CenterContainer.new()
	center.set_anchors_preset(Control.PRESET_FULL_RECT)
	pause_layer.add_child(center)
	var box := VBoxContainer.new()
	box.add_theme_constant_override("separation", 14)
	box.custom_minimum_size = Vector2(600, 0)
	center.add_child(box)
	var title := Label.new()
	title.text = "Paused"
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	title.add_theme_font_size_override("font_size", 52)
	box.add_child(title)

	master_slider = _slider_row(box, "Master volume")
	music_slider = _slider_row(box, "Music")
	sfx_slider = _slider_row(box, "Sound effects")
	master_slider.value_changed.connect(_on_setting.bind("master"))
	music_slider.value_changed.connect(_on_setting.bind("music"))
	sfx_slider.value_changed.connect(_on_setting.bind("sfx"))

	vibration_check = _check_row(box, "Vibration")
	shake_check = _check_row(box, "Screen shake")
	help_check = _check_row(box, "Controls help at the bottom")
	vibration_check.toggled.connect(_on_setting.bind("vibration"))
	shake_check.toggled.connect(_on_setting.bind("screen_shake"))
	help_check.toggled.connect(_on_setting.bind("show_help"))

	var sens_label := Label.new()
	sens_label.text = "Swipe sensitivity"
	sens_label.add_theme_font_size_override("font_size", 28)
	box.add_child(sens_label)
	sensitivity_option = OptionButton.new()
	for n in SENSITIVITY_NAMES:
		sensitivity_option.add_item(String(n))
	sensitivity_option.custom_minimum_size = Vector2(600, 72)
	sensitivity_option.add_theme_font_size_override("font_size", 28)
	sensitivity_option.focus_mode = Control.FOCUS_NONE
	sensitivity_option.item_selected.connect(_on_setting.bind("sensitivity"))
	box.add_child(sensitivity_option)

	var spacer := Control.new()
	spacer.custom_minimum_size = Vector2(0, 12)
	box.add_child(spacer)
	var resume := _menu_button(box, "Resume")
	resume.pressed.connect(_on_resume_button)
	var restart := _menu_button(box, "Restart run")
	restart.pressed.connect(_on_restart_button)


func _on_pause_button() -> void:
	_tap()
	pause_pressed.emit()


func _on_resume_button() -> void:
	_tap()
	resume_pressed.emit()


func _on_restart_button() -> void:
	_tap()
	restart_pressed.emit()


## One handler for every settings control; the bound key names the setting.
func _on_setting(value, key: String) -> void:
	if settings == null:
		return
	settings.set(key, value)
	if key != "master" and key != "music":
		_tap()
	settings_changed.emit()


func _slider_row(box: VBoxContainer, text: String) -> HSlider:
	var l := Label.new()
	l.text = text
	l.add_theme_font_size_override("font_size", 28)
	box.add_child(l)
	var sl := HSlider.new()
	sl.min_value = 0.0
	sl.max_value = 1.0
	sl.step = 0.05
	sl.custom_minimum_size = Vector2(600, 56)
	sl.focus_mode = Control.FOCUS_NONE
	box.add_child(sl)
	return sl


func _check_row(box: VBoxContainer, text: String) -> CheckButton:
	var c := CheckButton.new()
	c.text = text
	c.add_theme_font_size_override("font_size", 28)
	c.custom_minimum_size = Vector2(600, 64)
	c.focus_mode = Control.FOCUS_NONE
	box.add_child(c)
	return c


func _menu_button(box: VBoxContainer, text: String) -> Button:
	var b := Button.new()
	b.text = text
	b.custom_minimum_size = Vector2(600, 88)
	b.add_theme_font_size_override("font_size", 32)
	b.focus_mode = Control.FOCUS_NONE
	box.add_child(b)
	return b


func _tap() -> void:
	if audio != null:
		audio.play("ui_tap", 0.03)


func show_pause() -> void:
	if settings == null:
		return
	master_slider.set_value_no_signal(settings.master)
	music_slider.set_value_no_signal(settings.music)
	sfx_slider.set_value_no_signal(settings.sfx)
	vibration_check.set_pressed_no_signal(settings.vibration)
	shake_check.set_pressed_no_signal(settings.screen_shake)
	help_check.set_pressed_no_signal(settings.show_help)
	sensitivity_option.select(settings.sensitivity)
	pause_layer.visible = true
	pause_button.visible = false


func hide_pause() -> void:
	pause_layer.visible = false
	pause_button.visible = true


func set_help_visible(on: bool) -> void:
	help_label.visible = on


func set_pause_button_visible(on: bool) -> void:
	pause_button.visible = on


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


## Sandy, rounded buttons and panels for every menu.
func _make_theme() -> Theme:
	var th := Theme.new()
	var cream := Color(1.0, 0.94, 0.8)
	th.set_color("font_color", "Button", cream)
	th.set_color("font_hover_color", "Button", Color(1, 1, 1))
	th.set_color("font_pressed_color", "Button", Color(1.0, 0.85, 0.5))
	th.set_color("font_color", "CheckButton", cream)
	th.set_color("font_color", "Label", cream)
	th.set_stylebox("normal", "Button", _box(Color(0.24, 0.17, 0.1, 0.94), Color(0.9, 0.72, 0.45)))
	th.set_stylebox("hover", "Button", _box(Color(0.32, 0.23, 0.14, 0.96), Color(1.0, 0.82, 0.55)))
	th.set_stylebox("pressed", "Button", _box(Color(0.45, 0.31, 0.16, 0.98), Color(1.0, 0.9, 0.6)))
	th.set_stylebox("focus", "Button", StyleBoxEmpty.new())
	th.set_stylebox("normal", "OptionButton", _box(Color(0.24, 0.17, 0.1, 0.94), Color(0.9, 0.72, 0.45)))
	th.set_stylebox("hover", "OptionButton", _box(Color(0.32, 0.23, 0.14, 0.96), Color(1.0, 0.82, 0.55)))
	th.set_stylebox("pressed", "OptionButton", _box(Color(0.45, 0.31, 0.16, 0.98), Color(1.0, 0.9, 0.6)))
	th.set_stylebox("normal", "CheckButton", StyleBoxEmpty.new())
	th.set_stylebox("hover", "CheckButton", StyleBoxEmpty.new())
	th.set_stylebox("pressed", "CheckButton", StyleBoxEmpty.new())
	return th


func _box(bg: Color, border: Color) -> StyleBoxFlat:
	var b := StyleBoxFlat.new()
	b.bg_color = bg
	b.border_color = border
	b.set_border_width_all(3)
	b.set_corner_radius_all(18)
	b.content_margin_left = 18
	b.content_margin_right = 18
	b.content_margin_top = 10
	b.content_margin_bottom = 10
	b.shadow_color = Color(0, 0, 0, 0.35)
	b.shadow_size = 6
	b.shadow_offset = Vector2(0, 3)
	return b


func _dim_layer() -> ColorRect:
	var c := ColorRect.new()
	c.color = Color(0.04, 0.03, 0.02, 0.78)
	c.set_anchors_preset(Control.PRESET_FULL_RECT)
	c.mouse_filter = Control.MOUSE_FILTER_STOP
	c.visible = false
	root.add_child(c)
	return c


func update_stats(hp: int, max_hp: int, wave: int, waves: int, chitin: int, amber: int, bar_value: float, bar_goal: float) -> void:
	if amber > 0:
		stats_label.text = "HP %d/%d   Chitin %d   Amber %d" % [hp, max_hp, chitin, amber]
	else:
		stats_label.text = "HP %d/%d    Chitin %d" % [hp, max_hp, chitin]
	wave_label.text = "Wave %d/%d" % [wave, waves]
	bar.value = clampf(bar_value / maxf(bar_goal, 1.0), 0.0, 1.0)


func show_banner(title: String, sub: String) -> void:
	banner_label.text = title
	banner_sub.text = sub
	banner_label.visible = true
	banner_sub.visible = true
	banner_panel.visible = true


func hide_banner() -> void:
	banner_label.visible = false
	banner_sub.visible = false
	banner_panel.visible = false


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
		b.custom_minimum_size = Vector2(620, 150)
		b.add_theme_font_size_override("font_size", 26)
		b.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		b.focus_mode = Control.FOCUS_NONE
		b.pressed.connect(_on_perk_button.bind(String(p["id"])))
		draft_box.add_child(b)
	draft_layer.visible = true


func hide_draft() -> void:
	draft_layer.visible = false


func show_results(title: String, body: String) -> void:
	result_title.text = title
	result_body.text = body
	result_layer.visible = true
	pause_button.visible = false


func _on_perk_button(id: String) -> void:
	_tap()
	perk_chosen.emit(id)
