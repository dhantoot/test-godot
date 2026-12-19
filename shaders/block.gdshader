shader_type spatial;

// Flat-colored block with darkened edges and a little pixel noise,
// so neighbouring blocks read as separate cubes.

uniform vec4 albedo : source_color = vec4(1.0);
uniform float roughness_value = 0.85;
uniform float metallic_value = 0.0;
uniform float edge_darkness = 0.35;

varying vec3 local_pos;

void vertex() {
	local_pos = VERTEX;
}

float hash(vec3 p) {
	p = fract(p * 0.3183099 + vec3(0.1, 0.2, 0.3));
	p *= 17.0;
	return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

void fragment() {
	vec3 a = abs(local_pos);
	vec3 e = smoothstep(vec3(0.42), vec3(0.5), a);
	float edge = clamp(e.x + e.y + e.z - 1.0, 0.0, 1.0);
	vec3 cell = floor(local_pos * 7.99);
	float n = hash(cell) * 0.12 - 0.06;
	vec3 col = albedo.rgb * (1.0 + n);
	col *= 1.0 - edge * edge_darkness;
	ALBEDO = col;
	ROUGHNESS = roughness_value;
	METALLIC = metallic_value;
}
