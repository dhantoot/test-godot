extends CharacterBody3D
## Third-person character: camera-relative movement, sprint, jump,
## and an orbit camera on a SpringArm3D so it never clips into walls.

@export var walk_speed := 5.0
@export var sprint_speed := 9.0
@export var acceleration := 12.0
@export var air_control := 0.35
@export var jump_velocity := 6.5
@export var mouse_sensitivity := 0.0025
@export var stick_sensitivity := 2.8
@export var min_pitch_deg := -75.0
@export var max_pitch_deg := 55.0
@export var turn_speed := 12.0
@export var respawn_height := -30.0

var gravity: float = ProjectSettings.get_setting("physics/3d/default_gravity")
var _spawn_point := Vector3.ZERO

@onready var camera_yaw: Node3D = $CameraYaw
@onready var camera_pitch: Node3D = $CameraYaw/CameraPitch
@onready var spring_arm: SpringArm3D = $CameraYaw/CameraPitch/SpringArm3D
@onready var camera: Camera3D = $CameraYaw/CameraPitch/SpringArm3D/Camera3D
@onready var model: Node3D = $Model


func _ready() -> void:
	_spawn_point = global_position
	spring_arm.add_excluded_object(get_rid())
	camera_pitch.rotation.x = deg_to_rad(-15.0)
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		_rotate_camera(-event.relative.x * mouse_sensitivity, -event.relative.y * mouse_sensitivity)


func _physics_process(delta: float) -> void:
	# Right-stick look.
	var look := Input.get_vector("look_left", "look_right", "look_up", "look_down")
	if look != Vector2.ZERO:
		_rotate_camera(-look.x * stick_sensitivity * delta, -look.y * stick_sensitivity * delta)

	# Gravity and jumping.
	if is_on_floor():
		if Input.is_action_just_pressed("jump"):
			velocity.y = jump_velocity
	else:
		velocity.y -= gravity * delta

	# Movement relative to where the camera is facing.
	var input := Input.get_vector("move_left", "move_right", "move_forward", "move_back")
	var yaw_basis := Basis(Vector3.UP, camera_yaw.rotation.y)
	var direction := yaw_basis * Vector3(input.x, 0.0, input.y)
	if direction.length() > 1.0:
		direction = direction.normalized()

	var speed := sprint_speed if Input.is_action_pressed("sprint") else walk_speed
	var target := direction * speed
	var accel := acceleration if is_on_floor() else acceleration * air_control
	var blend := 1.0 - exp(-accel * delta)
	velocity.x = lerpf(velocity.x, target.x, blend)
	velocity.z = lerpf(velocity.z, target.z, blend)

	# Turn the character model to face the way it is moving.
	if direction.length() > 0.1:
		var target_yaw := atan2(-direction.x, -direction.z)
		model.rotation.y = lerp_angle(model.rotation.y, target_yaw, 1.0 - exp(-turn_speed * delta))

	move_and_slide()

	if global_position.y < respawn_height:
		global_position = _spawn_point
		velocity = Vector3.ZERO


func _rotate_camera(yaw_delta: float, pitch_delta: float) -> void:
	camera_yaw.rotation.y = wrapf(camera_yaw.rotation.y + yaw_delta, -PI, PI)
	camera_pitch.rotation.x = clampf(
		camera_pitch.rotation.x + pitch_delta,
		deg_to_rad(min_pitch_deg),
		deg_to_rad(max_pitch_deg)
	)
