#version 440
// Exact GPU port of Luma V4 GlyphRippleBackdrop.qml (zero blue flood, neutral silver
// monospace glyphs, organic warped wave ring, 0% CPU, 120-180fps on D3D11).
// Build: qsb --qt6 -o GlyphRipple.frag.qsb GlyphRipple.frag

layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;

layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 u_res;
    float u_dark;
    float u_pointerInside;
    vec2 u_pointer;
    vec2 u_ripple;
    float u_rippleAge;
    float u_pad0;
} ub;

layout(binding = 1) uniform sampler2D u_atlas;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float noise2(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash21(i);
    float b = hash21(i + vec2(1.0, 0.0));
    float c = hash21(i + vec2(0.0, 1.0));
    float d = hash21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void main() {
    vec2 px = qt_TexCoord0 * ub.u_res;
    float w = max(1.0, ub.u_res.x);
    float h = max(1.0, ub.u_res.y);

    const vec2 cell = vec2(7.0, 15.0);
    vec2 cid = floor(px / cell);
    vec2 local = fract(px / cell);
    vec2 origin = cid * cell;

    float yn = origin.y / h;
    float xn = origin.x / w;
    float topFeather = smoothstep(0.02, 0.22, yn);
    float sideFeather = smoothstep(0.0, 0.08, xn) * smoothstep(0.0, 0.08, 1.0 - xn);
    if (topFeather * sideFeather <= 0.01) {
        fragColor = vec4(0.0);
        return;
    }

    float rawHash = abs(sin(cid.x * 12.9898 + cid.y * 78.233) * 43758.5453);
    float frac = rawHash - floor(rawHash);
    // Natural organic sparsity + cloud clustering (eliminates rigid dense text wall)
    float patchVal = smoothstep(0.28, 0.96, frac);
    float cloud = noise2(origin * 0.0048) * 0.72 + noise2(origin * 0.011 + vec2(7.3, 3.1)) * 0.28;
    float cluster = smoothstep(0.22, 0.78, cloud);

    float dark = step(0.5, ub.u_dark);
    float idleCap = mix(0.115, 0.135, dark);
    float maxAlpha = mix(0.32, 0.44, dark);
    vec3 baseRgb = mix(vec3(74.0, 90.0, 118.0), vec3(148.0, 154.0, 166.0), dark) / 255.0;
    vec3 waveRgb = mix(vec3(37.0, 99.0, 235.0), vec3(216.0, 224.0, 238.0), dark) / 255.0;

    float cx = w * 0.5;
    float cy = h * 0.45;
    float maxR = sqrt(cx * cx + cy * cy);
    float dxC = origin.x - cx;
    float dyC = origin.y - cy;
    float dCenter = sqrt(dxC * dxC * 0.65 + dyC * dyC * 1.15) / maxR;
    float centerFade = 0.20 + 0.80 * smoothstep(0.12, 0.46, dCenter);
    float idleA = idleCap * patchVal * cluster * topFeather * sideFeather * centerFade;

    float waveE = 0.0;
    float warp = (cloud - 0.5) * 60.0 + (frac - 0.5) * 26.0;
    if (ub.u_pointerInside > 0.5) {
        float pd = length(origin - ub.u_pointer) + warp * 0.25;
        if (pd < 240.0) {
            float fall = 1.0 - pd / 240.0;
            waveE += fall * fall * fall * 0.56;
        }
    }

    float rAge = ub.u_rippleAge;
    if (rAge < 2.6) {
        float dist = length(origin - ub.u_ripple) + warp * 0.7;
        float ringR = rAge * 280.0;
        float halfW = 104.0 + rAge * 50.0;
        float d = abs(dist - ringR);
        if (d < halfW) {
            float env = pow(max(0.0, 1.0 - rAge / 2.6), 1.55);
            float soft = 1.0 - d / halfW;
            waveE += soft * soft * soft * env * 0.66 * (0.35 + 0.65 * cluster);
        }
    }

    float alpha = min(maxAlpha, idleA + waveE * 0.58 * (0.35 + 0.65 * patchVal));
    if (alpha < 0.012) {
        fragColor = vec4(0.0);
        return;
    }

    float gi = min(61.0, floor(frac * 62.0));
    vec2 atlasUv = vec2((gi + local.x) / 62.0, local.y);
    // Feather-light glyph stroke curve (removes hard chunky edge look)
    float mask = pow(max(0.0, texture(u_atlas, atlasUv).r), 1.25);
    if (mask <= 0.004) {
        fragColor = vec4(0.0);
        return;
    }

    float m = min(1.0, waveE * 2.0);
    vec3 col = mix(baseRgb, waveRgb, m);
    float a = alpha * mask;
    fragColor = vec4(col * a, a) * ub.qt_Opacity;
}
