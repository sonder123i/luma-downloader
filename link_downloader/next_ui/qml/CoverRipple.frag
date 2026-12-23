#version 440
// Build with Qt Shader Tools: qsb --qt6 -o CoverRipple.frag.qsb CoverRipple.frag
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float phase;
    vec2 extent;
    float daylight;
    float corner;
} ub;

mat2 rotateBy(float a) {
    float c = cos(a), s = sin(a);
    return mat2(c, s, -s, c);
}

// Map the nearest dot back to screen space with the local inverse Jacobian.
// This lets the rows bend while each individual dot stays round.
float ink(vec2 grid, mat2 toPixels, float radius) {
    float r = length(toPixels * (fract(grid) - 0.5));
    return 1.0 - smoothstep(radius - 0.8, radius + 0.8, r);
}

void main() {
    vec2 px = (qt_TexCoord0 - 0.5) * ub.extent;
    float scale = 0.5 * (ub.extent.x + ub.extent.y);
    vec2 p = px / scale;
    float t = ub.phase;

    // A turning crest and a low returning fold. All phases meet at 2 pi.
    vec2 q = rotateBy(-0.72 - t) * p;
    float swell = sin(4.6*q.x - 2.0*t + 0.7);
    float fold = sin(7.3*q.x + 2.7*q.y + 3.0*t);
    float v = q.y + 0.076*swell + 0.043*fold + 0.062*cos(3.0*t);
    v += 0.36*q.x*q.x*sin(t + 0.5);
    float wave = sin(3.28*v) / 3.28;
    float light = smoothstep(0.045, 0.95, exp(-25.0*wave*wave));
    vec3 offset = vec3(v) + vec3(0.072, 0.0, -0.072);
    vec3 band = sin(3.28*offset) / 3.28;
    vec3 intensity = max(vec3(0.0), 1.15*exp(-24.0*band*band) - 0.15);

    // Refract the lattice itself and slip the three screens past one another.
    // Pitch is in logical pixels so points stay legible on a small poster.
    vec2 warp = vec2(sin(7.0*p.y + 3.0*p.x + t), cos(6.0*p.x - 4.0*p.y - 2.0*t));
    warp += 0.46 * sin(12.0*p.yx + 3.0*p + vec2(-3.0, 2.0)*t);
    float pitch = max(5.8, 0.0147*scale);
    vec2 grid = rotateBy(0.48 + 0.15*sin(t)) * (p + 0.020*warp)
              * (scale / pitch);
    vec2 drift = vec2(swell, fold) * 0.34 + vec2(sin(t), cos(t))*0.42;
    vec2 slip = vec2(-grid.y, grid.x)*0.024 + drift;
    vec2 dx = dFdx(grid), dy = dFdy(grid);
    mat2 toPixels = mat2(dy.y, -dx.y, -dy.x, dx.x) / (dx.x*dy.y - dy.x*dx.y);
    float radius = pitch * mix(0.242, 0.181, ub.daylight) / length(dFdx(px));
    vec3 dots = vec3(ink(grid + slip, toPixels, radius),
                     ink(grid + vec2(0.44, 0.32), toPixels, radius),
                     ink(grid - slip + vec2(0.19, 0.65), toPixels, radius));

    vec3 night = vec3(0.095 + 0.325*light) + dots * intensity * 0.317;
    vec3 day = mix(vec3(0.946, 0.939, 0.939), vec3(1.0), light)
             - (1.0 - dots) * intensity * 0.061 * max(max(dots.r, dots.g), dots.b);
    vec2 d = abs(px) - 0.5*ub.extent + ub.corner;
    float inset = ub.corner - length(max(d, 0.0)) - min(max(d.x, d.y), 0.0);
    float alpha = smoothstep(0.0, clamp(scale*0.021, 4.0, 16.0), inset);
    fragColor = vec4(mix(night, day, ub.daylight), 1.0) * (ub.qt_Opacity * alpha);
}
