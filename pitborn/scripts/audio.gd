extends Node
## Plays the synthesized sounds (see tools/gen_sfx.py) on the SFX and Music buses.

const SOUNDS := {
	"flick": preload("res://sfx/flick.wav"),
	"sand_hit": preload("res://sfx/sand_hit.wav"),
	"loose": preload("res://sfx/loose.wav"),
	"snap": preload("res://sfx/snap.wav"),
	"snap_miss": preload("res://sfx/snap_miss.wav"),
	"thrash": preload("res://sfx/thrash.wav"),
	"gulp": preload("res://sfx/gulp.wav"),
	"ripple_light": preload("res://sfx/ripple_light.wav"),
	"ripple_heavy": preload("res://sfx/ripple_heavy.wav"),
	"bird_warn": preload("res://sfx/bird_warn.wav"),
	"peck": preload("res://sfx/peck.wav"),
	"hurt": preload("res://sfx/hurt.wav"),
	"safe": preload("res://sfx/safe.wav"),
	"hunker": preload("res://sfx/hunker.wav"),
	"overheat": preload("res://sfx/overheat.wav"),
	"too_hot": preload("res://sfx/too_hot.wav"),
	"perk_open": preload("res://sfx/perk_open.wav"),
	"perk_pick": preload("res://sfx/perk_pick.wav"),
	"wave_start": preload("res://sfx/wave_start.wav"),
	"wave_clear": preload("res://sfx/wave_clear.wav"),
	"win": preload("res://sfx/win.wav"),
	"lose": preload("res://sfx/lose.wav"),
	"escape": preload("res://sfx/escape.wav"),
	"ui_tap": preload("res://sfx/ui_tap.wav"),
	"curl": preload("res://sfx/curl.wav"),
	"crack_tap": preload("res://sfx/crack_tap.wav"),
	"shell_break": preload("res://sfx/shell_break.wav"),
	"bubble": preload("res://sfx/bubble.wav"),
	"acid": preload("res://sfx/acid.wav"),
	"acid_ready": preload("res://sfx/acid_ready.wav"),
	"spider_thud": preload("res://sfx/spider_thud.wav"),
	"spider_warn": preload("res://sfx/spider_warn.wav"),
	"bite": preload("res://sfx/bite.wav"),
	"amber": preload("res://sfx/amber.wav"),
}

## Per-sound mix in dB, so the stingers don't drown the small sounds.
const MIX := {
	"flick": -4.0, "sand_hit": -7.0, "loose": -5.0, "snap": 0.0, "snap_miss": -9.0,
	"thrash": -10.0, "gulp": -2.0, "ripple_light": -16.0, "ripple_heavy": -9.0,
	"bird_warn": -3.0, "peck": 0.0, "hurt": -3.0, "safe": -5.0, "hunker": -6.0,
	"overheat": -6.0, "too_hot": -11.0, "perk_open": -5.0, "perk_pick": -5.0,
	"wave_start": -5.0, "wave_clear": -4.0, "win": -3.0, "lose": -3.0,
	"escape": -6.0, "ui_tap": -10.0,
	"curl": -6.0, "crack_tap": -6.0, "shell_break": -1.0, "bubble": -14.0, "acid": -3.0,
	"acid_ready": -6.0, "spider_thud": -6.0, "spider_warn": -3.0, "bite": -1.0, "amber": -5.0,
}

const MUSIC := preload("res://sfx/music.wav")
const WIND := preload("res://sfx/wind.wav")

var players: Array = []
var next_player: int = 0
var music_player: AudioStreamPlayer
var wind_player: AudioStreamPlayer


func _ready() -> void:
	_ensure_bus("Music")
	_ensure_bus("SFX")
	for i in 14:
		var p := AudioStreamPlayer.new()
		p.bus = "SFX"
		add_child(p)
		players.append(p)
	music_player = _loop_player(MUSIC, -8.0)
	wind_player = _loop_player(WIND, -14.0)


func _loop_player(stream: AudioStream, db: float) -> AudioStreamPlayer:
	var p := AudioStreamPlayer.new()
	p.bus = "Music"
	p.stream = stream
	p.volume_db = db
	add_child(p)
	# Restart when it ends so the loop works without import settings.
	p.finished.connect(p.play)
	return p


func _ensure_bus(bus_name: String) -> void:
	if AudioServer.get_bus_index(bus_name) != -1:
		return
	AudioServer.add_bus()
	var idx: int = AudioServer.bus_count - 1
	AudioServer.set_bus_name(idx, bus_name)
	AudioServer.set_bus_send(idx, "Master")


func start_music() -> void:
	if not music_player.playing:
		music_player.play()
	if not wind_player.playing:
		wind_player.play()


func play(sound: String, jitter: float = 0.06, pitch: float = 1.0, extra_db: float = 0.0) -> void:
	if not SOUNDS.has(sound):
		return
	var p: AudioStreamPlayer = _free_player()
	p.stream = SOUNDS[sound]
	p.volume_db = float(MIX.get(sound, 0.0)) + extra_db
	p.pitch_scale = pitch * randf_range(1.0 - jitter, 1.0 + jitter)
	p.play()


func _free_player() -> AudioStreamPlayer:
	for p in players:
		if not p.playing:
			return p
	next_player = (next_player + 1) % players.size()
	return players[next_player]


func apply_volumes(master: float, music: float, sfx: float) -> void:
	_set_bus("Master", master)
	_set_bus("Music", music)
	_set_bus("SFX", sfx)


func _set_bus(bus_name: String, v: float) -> void:
	var idx: int = AudioServer.get_bus_index(bus_name)
	if idx == -1:
		return
	AudioServer.set_bus_volume_db(idx, linear_to_db(maxf(v, 0.0001)))
	AudioServer.set_bus_mute(idx, v <= 0.001)
