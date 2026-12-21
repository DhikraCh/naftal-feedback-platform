import React, { useEffect, useRef } from "react";

// Oil-slick background: a thin-film interference shader (the rainbow sheen of petrol on wet asphalt).
// Runs at half resolution, pauses when the tab is hidden, and draws one still frame if the
// viewer prefers reduced motion. If WebGL is unavailable the CSS gradient on <body> stays.
const VERT = `attribute vec2 a; void main(){ gl_Position = vec4(a, 0., 1.); }`;
const FRAG = `
precision mediump float;
uniform vec2 u_res; uniform float u_time; uniform float u_light; uniform vec2 u_mouse;
float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p); f = f*f*(3. - 2.*f);
  return mix(mix(hash(i), hash(i + vec2(1,0)), f.x), mix(hash(i + vec2(0,1)), hash(i + vec2(1,1)), f.x), f.y);
}
float fbm(vec2 p){ float v = 0., a = .5; for (int i = 0; i < 5; i++){ v += a*noise(p); p = p*2.03 + vec2(1.7, 9.2); a *= .5; } return v; }
void main(){
  vec2 uv = gl_FragCoord.xy / u_res;
  vec2 p = (gl_FragCoord.xy - .5*u_res) / min(u_res.x, u_res.y);
  float t = u_time * .04;
  vec2 q = vec2(fbm(p*1.5 + vec2(0., t)), fbm(p*1.5 + vec2(5.2, 1.3) - t));
  vec2 r = vec2(fbm(p*1.5 + 3.*q + vec2(1.7, 9.2) + 1.3*t), fbm(p*1.5 + 3.*q + vec2(8.3, 2.8) - t));
  float d = fbm(p*1.1 + 2.6*r + u_mouse*.12);
  // film thickness -> interference colour (cosine palette ~ thin-film spectrum)
  vec3 film = .5 + .5*cos(6.28318*(d*2.1 + vec3(0., .33, .67)) + 3.6);
  float ridge = 1. - abs(2.*fbm(p*2.1 + 2.*r) - 1.);
  float amt = smoothstep(.34, .96, ridge) * smoothstep(.12, .7, d);
  vec3 dark  = vec3(.055, .082, .067);     // wet bitumen
  vec3 light = vec3(.910, .902, .866);     // pale concrete
  vec3 base = mix(dark, light, u_light);
  vec3 filmc = mix(film*.85, mix(vec3(.97), film, .5), u_light);
  vec3 col = mix(base, filmc, amt * mix(.34, .26, u_light));
  col += (1. - u_light) * .05 * smoothstep(1., 0., length(uv - vec2(.15, .02)));   // wet-road highlight
  float vig = smoothstep(1.25, .2, length(uv - .5) * 1.25);
  col = mix(base, col, mix(.55, 1., vig));
  gl_FragColor = vec4(col, 1.);
}`;

export default function Atmosphere({ light }) {
  const ref = useRef(null);
  const lightRef = useRef(light ? 1 : 0);
  const redraw = useRef(() => {});

  useEffect(() => { lightRef.current = light ? 1 : 0; redraw.current(); }, [light]);

  useEffect(() => {
    const canvas = ref.current;
    const gl = canvas.getContext("webgl", { antialias: false, powerPreference: "low-power" });
    if (!gl) return;
    const sh = (type, src) => {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.warn("Background shader:", gl.getShaderInfoLog(s));
      return s;
    };
    const prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VERT));
    gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return;
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, "a");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const U = (n) => gl.getUniformLocation(prog, n);
    const uRes = U("u_res"), uTime = U("u_time"), uLight = U("u_light"), uMouse = U("u_mouse");

    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let shown = lightRef.current, mx = 0, my = 0, tx = 0, ty = 0, raf = 0, last = 0;
    const t0 = performance.now() - 40000; // start mid-flow so the first frame already has structure

    const resize = () => {
      const scale = 0.5;
      canvas.width = Math.max(2, Math.floor(window.innerWidth * scale));
      canvas.height = Math.max(2, Math.floor(window.innerHeight * scale));
      gl.viewport(0, 0, canvas.width, canvas.height);
    };
    const draw = (now) => {
      shown += (lightRef.current - shown) * 0.12;  // ease between dark and light
      mx += (tx - mx) * 0.04; my += (ty - my) * 0.04;
      gl.uniform2f(uRes, canvas.width, canvas.height);
      gl.uniform1f(uTime, (now - t0) / 1000);
      gl.uniform1f(uLight, shown);
      gl.uniform2f(uMouse, mx, my);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
    const loop = (now) => {
      raf = requestAnimationFrame(loop);
      if (now - last < 33) return;            // ~30 fps is plenty for a slow film
      last = now; draw(now);
    };
    const start = () => { cancelAnimationFrame(raf); if (!reduce && !document.hidden) raf = requestAnimationFrame(loop); };
    redraw.current = () => { shown = lightRef.current; draw(performance.now()); };

    const onMove = (e) => { tx = e.clientX / window.innerWidth - 0.5; ty = 0.5 - e.clientY / window.innerHeight; };
    const onResize = () => { resize(); draw(performance.now()); };
    resize(); draw(performance.now()); start();
    window.addEventListener("resize", onResize);
    window.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("visibilitychange", start);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("pointermove", onMove);
      document.removeEventListener("visibilitychange", start);
    };
  }, []);

  return (
    <>
      <canvas ref={ref} className="slick" aria-hidden="true" />
      <div className="grain" aria-hidden="true" />
    </>
  );
}