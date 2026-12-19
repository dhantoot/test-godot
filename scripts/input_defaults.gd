extends RefCounted
## Fallback input bindings. project.godot already defines these actions
## (see Project Settings > Input Map); this only fills in any that are
## missing or empty, so the game stays playable if the map gets wiped.


static func ensure_actions() -> void:
	var defs := {
		"move_forward": [_key(KEY_W), _key(KEY_UP), _axis(JOY_AXIS_LEFT_Y, -1.0)],
		"move_back": [_key(KEY_S), _key(KEY_DOWN), _axis(JOY_AXIS_LEFT_Y, 1.0)],
		"move_left": [_key(KEY_A), _key(KEY_LEFT), _axis(JOY_AXIS_LEFT_X, -1.0)],
		"move_right": [_key(KEY_D), _key(KEY_RIGHT), _axis(JOY_AXIS_LEFT_X, 1.0)],
		"look_left": [_axis(JOY_AXIS_RIGHT_X, -1.0)],
		"look_right": [_axis(JOY_AXIS_RIGHT_X, 1.0)],
		"look_up": [_axis(JOY_AXIS_RIGHT_Y, -1.0)],
		"look_down": [_axis(JOY_AXIS_RIGHT_Y, 1.0)],
		"jump": [_key(KEY_SPACE), _button(JOY_BUTTON_A)],
		"sprint": [_key(KEY_SHIFT), _button(JOY_BUTTON_LEFT_STICK)],
		"place_block": [_mouse(MOUSE_BUTTON_RIGHT), _axis(JOY_AXIS_TRIGGER_RIGHT, 1.0)],
		"remove_block": [_mouse(MOUSE_BUTTON_LEFT), _axis(JOY_AXIS_TRIGGER_LEFT, 1.0)],
		"block_next": [_mouse(MOUSE_BUTTON_WHEEL_DOWN), _button(JOY_BUTTON_RIGHT_SHOULDER)],
		"block_prev": [_mouse(MOUSE_BUTTON_WHEEL_UP), _button(JOY_BUTTON_LEFT_SHOULDER)],
	}
	for action in defs:
		if InputMap.has_action(action) and not InputMap.action_get_events(action).is_empty():
			continue
		if not InputMap.has_action(action):
			InputMap.add_action(action, 0.2)
		for ev in defs[action]:
			InputMap.action_add_event(action, ev)


static func _key(code: Key) -> InputEventKey:
	var e := InputEventKey.new()
	e.device = -1
	e.physical_keycode = code
	return e


static func _mouse(button: MouseButton) -> InputEventMouseButton:
	var e := InputEventMouseButton.new()
	e.device = -1
	e.button_index = button
	return e


static func _button(button: JoyButton) -> InputEventJoypadButton:
	var e := InputEventJoypadButton.new()
	e.device = -1
	e.button_index = button
	return e


static func _axis(axis: JoyAxis, value: float) -> InputEventJoypadMotion:
	var e := InputEventJoypadMotion.new()
	e.device = -1
	e.axis = axis
	e.axis_value = value
	return e
