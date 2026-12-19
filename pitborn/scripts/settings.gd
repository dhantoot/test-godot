extends RefCounted
## Player settings, saved to user://settings.cfg on the device.

const PATH := "user://settings.cfg"
const SENSITIVITY_NAMES := ["Low", "Normal", "High"]

var master: float = 0.9
var music: float = 0.55
var sfx: float = 0.9
var vibration: bool = true
var screen_shake: bool = true
var show_help: bool = true
## 0 = Low, 1 = Normal, 2 = High: how far a swipe has to travel.
var sensitivity: int = 1


func load_settings() -> void:
	var cf := ConfigFile.new()
	if cf.load(PATH) != OK:
		return
	master = clampf(float(cf.get_value("audio", "master", master)), 0.0, 1.0)
	music = clampf(float(cf.get_value("audio", "music", music)), 0.0, 1.0)
	sfx = clampf(float(cf.get_value("audio", "sfx", sfx)), 0.0, 1.0)
	vibration = bool(cf.get_value("game", "vibration", vibration))
	screen_shake = bool(cf.get_value("game", "screen_shake", screen_shake))
	show_help = bool(cf.get_value("game", "show_help", show_help))
	sensitivity = clampi(int(cf.get_value("game", "sensitivity", sensitivity)), 0, 2)


func save_settings() -> void:
	var cf := ConfigFile.new()
	cf.set_value("audio", "master", master)
	cf.set_value("audio", "music", music)
	cf.set_value("audio", "sfx", sfx)
	cf.set_value("game", "vibration", vibration)
	cf.set_value("game", "screen_shake", screen_shake)
	cf.set_value("game", "show_help", show_help)
	cf.set_value("game", "sensitivity", sensitivity)
	cf.save(PATH)


## Multiplier on swipe distance: high sensitivity needs shorter swipes.
func swipe_scale() -> float:
	var scales: Array = [1.35, 1.0, 0.7]
	return float(scales[sensitivity])
