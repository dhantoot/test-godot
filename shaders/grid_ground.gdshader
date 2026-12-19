shader_type spatial;

// Grass-colored ground with a 1 m grid that lines up with block cells.

uniform vec4 base_color : source_color = vec4(0.36, 0.55, 0.30, 1.0);
uniform vec4 line_color : source_color = vec4(0.27, 0.43, 0.22, 1.0);
uniform float line_width = 0.025;

varying vec3 world_pos;

void vertex() {
	world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec2 g = abs(fract(world_pos.xz) - 0.5);
	float d = 0.5 - max(g.x, g.y);
	float aa = fwidth(d) * 1.5 + 0.0001;
	float line = 1.0 - smoothstep(line_width, line_width + aa, d);
	ALBEDO = mix(base_color.rgb, line_color.rgb, line);
	ROUGHNESS = 0.95;
}
