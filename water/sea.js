// You are the water: a small watercolor simulation. Water (W) spreads through paper grain,
// pigment in suspension (P) rides the water, then settles into the sheet (D).
// Colours are optical densities taken from the painting, so washes mix like glazes.
{
const $ = id => document.getElementById(id);
const sheet = $('sheet'), cv = $('sea'), boatEl = $('boat'), note = $('note'), cue = $('cue');
const calm = matchMedia('(prefers-reduced-motion:reduce)').matches;
const ASP = 1080 / 1910, SW = 360, SH = 636, STEP = 1 / 120;
const GW = 54, GH = 96;                       // boat grid
// dry: seconds a wash stays sailable; evap: how fast the water leaves; lift: how easily rain disturbs dry paint
const SCENES = {
  storm: {start: [.74, .92], home: [.25, .302], face: -1, dry: 1.8, evap: .44, lift: .011, wind: [.42, .9], glow: [.185, .232, .185, .232], wide: 1, pace: .5, far: .1,
    note: 'Paint the boat a path. When the wind rises, lift your brush. Dry paper holds.'},
  night: {start: [.66, .915], home: [.80, .312], face: 1, dry: 6.5, evap: .16, lift: .0022, wind: null, glow: [.8756, .2077, .902, .2065], wide: 0, pace: 1, far: .07,
    note: 'Drag to paint. The boat sails where the paper is wet.'}};
let S = SCENES.storm, name = 'storm';
const gl = cv.getContext('webgl2', {alpha: false, antialias: false, preserveDrawingBuffer: true});
const okFloat = gl && (gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float'));

const VS = `#version 300 es
in vec2 p; out vec2 uv; void main(){ uv=p*.5+.5; gl_Position=vec4(p,0.,1.); }`;

const PAPER = `#version 300 es
precision highp float; in vec2 uv; out vec4 o; uniform sampler2D grain;
float h(vec2 p){ return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
float n(vec2 p){ vec2 i=floor(p),f=fract(p); f=f*f*(3.-2.*f);
  return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+1.),f.x),f.y); }
void main(){
  vec2 q=uv*vec2(1.,1.7685);
  float big=n(q*7.)*.5+n(q*17.+3.)*.3+n(q*41.+9.)*.2;       // how thirsty this patch is
  float fine=n(q*95.)*.55+n(q*170.)*.45;
  float g=texture(grain,q*2.109).r;
  o=vec4(clamp(mix(fine,g,.4)*.24+big*.76,0.,1.),big,fine,1.);
}`;

const SIM = `#version 300 es
precision highp float; in vec2 uv;
layout(location=0) out vec4 oW; layout(location=1) out vec4 oP; layout(location=2) out vec4 oD;
uniform sampler2D W,P,D,pap,wash; uniform vec2 px; uniform vec4 seg; uniform vec3 br; uniform vec4 rain; uniform vec2 wind; uniform float evap,lift;
const float ASP=${ASP};
float edge(float h){ return smoothstep(0.,.3,h); }
void main(){
  float h=texture(W,uv).r; vec4 p=texture(P,uv), d=texture(D,uv); vec3 g=texture(pap,uv).rgb;
  float dh=0.; vec4 dp=vec4(0.);
  for(int i=0;i<4;i++){
    vec2 o = i==0?vec2(px.x,0.): i==1?vec2(-px.x,0.): i==2?vec2(0.,px.y): vec2(0.,-px.y);
    vec2 q=uv+o; if(q.x<0.||q.x>1.||q.y<0.||q.y>1.) continue;
    float hn=texture(W,q).r, gm=.5*(g.r+texture(pap,q).r);
    vec4 pn=texture(P,q);
    float tau=mix(.03,.62,smoothstep(.3,.72,gm))*(1.-.6*length(wind));           // water must beat the grain to move on
    float open=smoothstep(tau,tau+.08,max(h,hn));
    float both=smoothstep(0.,.05,min(h,hn));
    open=max(open,both*.8);
    float gale=dot(wind,o/px)*open;                          // wind drags the wet paint along
    dh+=.16*open*(hn-h)+.13*(max(-gale,0.)*hn-max(gale,0.)*h);
    dp+=.055*both*(pn-p);
    float u=clamp(.55*(h-hn)+.12*(edge(h)-edge(hn)),-.14,.14)*open;
    u=clamp(u+.15*gale,-.18,.18);  // flow out, plus the pull to drying edges
    dp+=max(-u,0.)*pn-max(u,0.)*p;
  }
  h+=dh; p=max(p+dp,0.);
  h=max(0.,h-evap*(.75+.5*g.g));
  float set=.0035+.14*(1.-smoothstep(.01,.12,h));            // pigment settles, fast once dry
  vec4 down=p*set, up=d*lift*smoothstep(.45,.9,h);          // fresh water lifts a little back
  p+=up-down; d+=down-up;
  if(br.x>0.){
    vec2 s=vec2(ASP,1.), a=seg.xy*s, b=seg.zw*s, c=uv*s, ab=b-a;
    float t=clamp(dot(c-a,ab)/max(dot(ab,ab),1e-8),0.,1.);
    float dist=length(c-a-ab*t)+(g.g-.5)*br.x*.95+(g.b-.5)*br.x*.08;
    float k=smoothstep(br.x,br.x*.45,dist);
    h=max(h,mix(h,br.y,k*.5));
    float room=1.-smoothstep(.75,1.25,p.a+d.a);
    float add=k*br.z*room*(.72+.56*g.g);
    vec3 dens=-log(max(texture(wash,uv).rgb,.02)/.965);
    p+=vec4(dens,1.)*add;
  }
  if(rain.w>0.){ float k=smoothstep(rain.z,rain.z*.4,length((uv-rain.xy)*vec2(ASP,1.))+(g.g-.5)*rain.z*.6); h=max(h,k*rain.w); }
  oW=vec4(h,0.,0.,1.); oP=p; oD=d;
}`;

const SHOW = `#version 300 es
precision highp float; in vec2 uv; out vec4 o;
uniform sampler2D W,P,D,paint,wash,data,grain; uniform vec2 px; uniform float time,glow,alive,rain,gust,flash,wide; uniform vec4 boat,win;
const float ASP=${ASP};
float hash(vec2 p){ return fract(sin(dot(p,vec2(41.3,289.1)))*43758.5453); }
// rain as a painter scratches it: short tapered strokes, redrawn nine times a second
float streaks(vec2 u,float n,float tq){
  float k=mix(.12,.62,gust); vec2 q=vec2(u.x*ASP-u.y*k*.5,u.y); q*=vec2(n,n*.13); q.y+=hash(vec2(floor(q.x),tq))*7.;
  vec2 i=floor(q), f=fract(q); float a=hash(i+tq*3.7), on=step(1.-mix(.12,.55,gust),a), x=.5+(hash(i+9.+tq)-.5)*.8;
  float len=smoothstep(0.,.5,f.y)*smoothstep(1.,.8,f.y); return on*len*smoothstep(.09,.02,abs(f.x-x)/(.4+len));
}
void main(){
  vec2 u=vec2(uv.x,1.-uv.y), gq=u*vec2(1.,1.7685)*2.109;
  float g=texture(grain,gq).r;
  vec2 gg=vec2(texture(grain,gq+vec2(.004,0.)).r-g,texture(grain,gq+vec2(0.,.004)).r-g);
  // once the painting is whole, its sea begins to move
  float sea=texture(data,u).g, near=smoothstep(.26,1.,u.y);
  float heave=max(alive,gust*.8); vec2 sway=heave*(1.+wide*.5)*sea*vec2(sin(u.y*mix(210.,70.,near)+time*1.5+sin(u.x*9.+time*.5)*1.6),.35*sin(u.x*26.+u.y*60.-time*1.1))*mix(.0008,.0042,near);
  sway*=texture(data,u+sway).g;
  vec2 q=u+gg*.0035;
  float h=texture(W,q).r; vec4 p=texture(P,q), d=texture(D,q);
  float amt=p.a+d.a, wet=smoothstep(.02,.3,h);
  vec3 c=(p.rgb+d.rgb)/max(amt,1e-3);
  float settle=smoothstep(.12,.85,d.a/max(amt,1e-3));
  float skip=smoothstep(.0,.24,amt+(g-.62)*.34*(1.-wet));      // dry brush catches only the tooth
  float s=1.75*(1.-exp(-.85*amt*skip));
  // pigment gathers in a dark line where a wash dried
  float ring=0.; for(int i=0;i<4;i++){ vec2 k=(i==0?vec2(1.,0.):i==1?vec2(-1.,0.):i==2?vec2(0.,1.):vec2(0.,-1.))*px*2.2; ring+=.25*min(texture(P,q+k).a+texture(D,q+k).a,1.); }
  s*=1.+1.5*clamp(min(amt,1.)-ring,0.,.4)*(1.-.75*wet);
  // masking tape: a clean margin, with a little paint crept under it
  vec2 m=min(u,1.-u)*vec2(1.,1.7685); float tape=smoothstep(.0,.0016,min(m.x,m.y)-.03+(g-.5)*.0035+(texture(grain,u*.6).r-.5)*.004);
  s*=tape;
  vec3 dat=texture(data,u+sway).rgb;
  vec3 full=-log(max(texture(paint,u+sway).rgb,.012)/.965), loose=-log(max(texture(wash,u).rgb,.02)/.965);
  vec3 dens=max(c+(full-loose)*mix(.12,1.,settle),0.);
  dens*=s*(1.+.16*wet)*(1.+(.5-g)*.5*(1.-.7*wet));
  dens*=1.-dat.b*mix(.8,1.,settle);
  dens*=1.-.5*flash;
  vec3 paper=vec3(.972,.965,.945)*(1.+(g-.5)*.11);
  float line=texture(data,u).r*tape;
  vec3 col=paper*exp(-dens)*(1.-line*.62*(1.-.72*clamp(s,0.,1.)));
  // the wet surface: a film of water picking up a window's light
  float hx=texture(W,q+vec2(px.x*1.5,0.)).r-texture(W,q-vec2(px.x*1.5,0.)).r;
  float hy=texture(W,q+vec2(0.,px.y*1.5)).r-texture(W,q-vec2(0.,px.y*1.5)).r;
  vec3 nrm=normalize(vec3(-vec2(hx,hy)*2.4-gg*mix(1.1,.35,wet),1.));
  float sp=pow(max(dot(nrm,normalize(vec3(-.42,-.62,1.05))),0.),38.);
  col+=wet*(sp*.34+.02)*mix(.25,1.,clamp(s,0.,1.))*vec3(.93,.96,1.);
  if(rain>0.){ float tq=floor(time*9.)/9., k=rain*(streaks(u,95.,tq)*.6+streaks(u+.37,60.,tq+1.)*.8)*tape;
    col=mix(col,paper,k*.5*clamp(s,0.,1.)); col*=1.-k*.2*(1.-clamp(s,0.,1.)); }
  // the boat's soft shadow on the water
  vec2 bd=(u-boat.xy)*vec2(ASP,1.)/boat.z; bd.y*=2.6;
  col*=1.-boat.w*.5*exp(-dot(bd,bd)*2.2);
  // someone is home
  vec2 w1=(u-win.xy)*vec2(ASP,1.), w2=(u-win.zw)*vec2(ASP,1.);
  float fl=.93+.07*sin(time*7.1)*sin(time*3.3), r=min(dot(w1,w1),dot(w2,w2));
  if(wide>.5) col+=glow*vec3(1.,.74,.45)*(.2*exp(-r*170.)+.1*exp(-r*28.));
  else col+=glow*fl*(vec3(1.,.72,.32)*(.55*exp(-r*26000.)+.16*exp(-r*900.))+vec3(1.,.8,.5)*.035*exp(-r*60.));
  o=vec4(col,1.);
}`;

function prog(fs){
  const p = gl.createProgram();
  for (const [t, s] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, fs]]) {
    const k = gl.createShader(t); gl.shaderSource(k, s); gl.compileShader(k);
    if (!gl.getShaderParameter(k, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(k));
    gl.attachShader(p, k);
  }
  gl.bindAttribLocation(p, 0, 'p'); gl.linkProgram(p);
  const u = {}, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) { const a = gl.getActiveUniform(p, i); u[a.name] = gl.getUniformLocation(p, a.name); }
  return {p, u};
}
function tex(w, h, internal, fmt, type, src, wrap, mip){
  const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
  if (src) gl.texImage2D(gl.TEXTURE_2D, 0, internal, fmt, type, src); else gl.texImage2D(gl.TEXTURE_2D, 0, internal, w, h, 0, fmt, type, null);
  const P = (a, b) => gl.texParameteri(gl.TEXTURE_2D, a, b);
  P(gl.TEXTURE_WRAP_S, wrap || gl.CLAMP_TO_EDGE); P(gl.TEXTURE_WRAP_T, wrap || gl.CLAMP_TO_EDGE);
  P(gl.TEXTURE_MAG_FILTER, gl.LINEAR); P(gl.TEXTURE_MIN_FILTER, mip ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
  if (mip) gl.generateMipmap(gl.TEXTURE_2D);
  return t;
}
const rnd = (a, b) => a + Math.random() * (b - a);
const bindAll = (pr, map) => { let i = 0; for (const k in map) { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, map[k]); gl.uniform1i(pr.u[k], i++); } };
const load = src => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = src; });

let T = {}, sim, show, A, B, fb, time = 0;
const wetGrid = new Float32Array(GW * GH), field = new Float32Array(GW * GH), sheets = {};
let water;
const queue = [];                                 // brush segments waiting for a simulation step
let gust = 0, wx, flash = 0, rainAmt = 0, idle = 0;      // the weather
let carry = 1, brush = null, aim = null, boat, painted, state, homeT, glow, alive, lastField = 0;

function target(){
  const t = [0, 1, 2].map(() => tex(SW, SH, gl.RGBA16F, gl.RGBA, gl.HALF_FLOAT));
  const f = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, f);
  t.forEach((x, i) => gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0 + i, gl.TEXTURE_2D, x, 0));
  gl.drawBuffers([0, 1, 2].map(i => gl.COLOR_ATTACHMENT0 + i));
  return {t, f};
}
function reset(){
  for (const x of [A, B]) { gl.bindFramebuffer(gl.FRAMEBUFFER, x.f); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); }
  wetGrid.fill(0); queue.length = 0; brush = null; painted = 0; state = 'sail'; homeT = 0; glow = 0; alive = 0; time = 0;
  const START = S.start; boat = {x: START[0], y: START[1], vx: 0, vy: 0, face: S.face, to: S.face, dry: 0};
  gust = flash = idle = 0; rainAmt = S.wind ? 1 : 0; wx = {t: 0, calm: 2.6, n: 0, blow: false}; $('b-night').classList.remove('go');
  aim = [...START]; note.classList.remove('off'); note.textContent = S.note; sheet.classList.remove('done');
  // one drop of blue, and the boat is afloat
  for (let i = 0; i < 16; i++) queue.push([START[0], START[1], START[0], START[1], .05, .95, .11]);
  wetAt(...START, .075, 2);
}

function wetAt(x, y, r, extra = 0){
  const R = r * GH, cx = x * GW, cy = y * GH, k = GH * ASP / GW;
  for (let j = Math.max(0, cy - R | 0); j <= Math.min(GH - 1, cy + R); j++)
    for (let i = Math.max(0, cx - R / k | 0); i <= Math.min(GW - 1, cx + R / k); i++)
      if (Math.hypot((i + .5 - cx) * k, j + .5 - cy) < R) wetGrid[j * GW + i] = S.dry + extra;
}
function stroke(x0, y0, x1, y1, r){
  const len = Math.hypot((x1 - x0) * ASP, y1 - y0), n = Math.max(1, Math.ceil(len / (r * .5)));
  const pig = Math.min(.2, .055 + .1 / (1 + len * 60));
  for (let i = 0; i < n; i++) {
    const a = i / n, b = (i + 1) / n, X = t => x0 + (x1 - x0) * t, Y = t => y0 + (y1 - y0) * t;
    carry += (rnd(.74, 1.3) - carry) * .12;                    // the brush never carries the same water twice
    queue.push([X(a), Y(a), X(b), Y(b), r * carry, 1, pig * 1.9]); wetAt(X(b), Y(b), r * 1.02);
  }
  if (len > .004 && Math.random() < .055) {                // a fleck off the bristles
    const w = rnd(0, 6.28), d = rnd(1.5, 2.9) * r, x = x1 + Math.cos(w) * d / ASP, y = y1 + Math.sin(w) * d, q = rnd(.004, .011);
    queue.push([x, y, x, y, q, .8, .6], [x, y, x, y, q, .8, .4]);
  }
}
function step(){
  gl.useProgram(sim.p); gl.viewport(0, 0, SW, SH); gl.bindFramebuffer(gl.FRAMEBUFFER, B.f);
  bindAll(sim, {W: A.t[0], P: A.t[1], D: A.t[2], pap: T.pap, wash: T.wash});
  gl.uniform2f(sim.u.px, 1 / SW, 1 / SH); gl.uniform1f(sim.u.evap, S.evap * (wx.blow ? .35 : 1) * STEP); gl.uniform1f(sim.u.lift, S.lift);
  const g = wx.blow ? gust : 0; gl.uniform2f(sim.u.wind, S.wind ? S.wind[0] * g : 0, S.wind ? S.wind[1] * g : 0);
  if (rainAmt > .3 && Math.random() < (.16 + .5 * gust) * rainAmt) gl.uniform4f(sim.u.rain, Math.random(), Math.random(), rnd(.004, .015), .95); else gl.uniform4f(sim.u.rain, 0, 0, 0, 0);
  const s = queue.shift();
  if (s) { gl.uniform4f(sim.u.seg, s[0], s[1], s[2], s[3]); gl.uniform3f(sim.u.br, s[4], s[5], s[6]); } else gl.uniform3f(sim.u.br, 0, 0, 0);
  gl.drawArrays(gl.TRIANGLES, 0, 3); [A, B] = [B, A];
}
function draw(){
  gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, cv.width, cv.height); gl.useProgram(show.p);
  bindAll(show, {W: A.t[0], P: A.t[1], D: A.t[2], paint: T.paint, wash: T.wash, data: T.data, grain: T.grain});
  gl.uniform2f(show.u.px, 1 / SW, 1 / SH); gl.uniform1f(show.u.time, time); gl.uniform1f(show.u.glow, glow); gl.uniform1f(show.u.alive, calm ? 0 : alive);
  gl.uniform4f(show.u.boat, boat.x, boat.y + size(boat.y) * .015, size(boat.y) * .5 * ASP, 1); gl.uniform4f(show.u.win, ...S.glow);
  gl.uniform1f(show.u.rain, rainAmt); gl.uniform1f(show.u.gust, calm ? 0 : gust); gl.uniform1f(show.u.flash, calm ? 0 : flash); gl.uniform1f(show.u.wide, S.wide);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
}

// ---- the boat ----
const size = y => S.far + (.197 - S.far) * Math.min(1, Math.max(0, (y - .3) / .62));     // share of the sheet's width
const cell = (x, y) => Math.min(GH - 1, Math.max(0, y * GH | 0)) * GW + Math.min(GW - 1, Math.max(0, x * GW | 0));
const sails = i => water[i] && wetGrid[i] > 0;
function chart(){                                  // distances through wet water, out from the brush
  field.fill(1e9); let best = -1, bd = 1e9;
  for (let i = 0; i < GW * GH; i++) if (sails(i)) {
    const d = Math.hypot((i % GW + .5) / GW - aim[0], ((i / GW | 0) + .5) / GH / ASP - aim[1] / ASP); if (d < bd) { bd = d; best = i; }
  }
  if (best < 0) return;
  let q = [best]; field[best] = 0;
  while (q.length) { const nx = []; for (const i of q) { const x = i % GW, y = i / GW | 0;
    for (let b = -1; b < 2; b++) for (let a = -1; a < 2; a++) { const X = x + a, Y = y + b, k = Y * GW + X; if ((!a && !b) || X < 0 || Y < 0 || X >= GW || Y >= GH || !sails(k)) continue;
      const d = field[i] + (a && b ? 1.41 : 1); if (d < field[k] - .01) { field[k] = d; nx.push(k); } } } q = nx; }
}
function sail(dt){
  const here = cell(boat.x, boat.y), afloat = sails(here), sc = size(boat.y) / .2;
  let ax = 0, ay = 0;
  if (afloat && state === 'sail') {
    const x = here % GW, y = here / GW | 0, f0 = field[here]; let gx = 0, gy = 0;
    if (f0 < 1e8 && f0 > 1.5) for (let b = -2; b < 3; b++) for (let a = -2; a < 3; a++) {
      const X = x + a, Y = y + b; if (X < 0 || Y < 0 || X >= GW || Y >= GH) continue; const f = field[Y * GW + X];
      if (f < f0) { const w = (f0 - f) ** 2; gx += a * w; gy += b * w; } }
    const l = Math.hypot(gx, gy); if (l) { const v = Math.min(1, f0 / 7) * (.1 + .16 * sc) * S.pace * (1 - (wx.blow ? .95 * gust : 0)); ax = gx / l * v / ASP * .72; ay = gy / l * v; }
    if (wx.blow) { ax += S.wind[0] * gust * .2 / ASP * .6; ay += S.wind[1] * gust * .2; }
  } else if (state === 'home') { ax = (S.home[0] - boat.x) * .8; ay = (S.home[1] - boat.y) * .8; }
  const k = 1 - Math.exp(-dt * (afloat || state === 'home' ? 2.2 : 9));
  boat.vx += (ax - boat.vx) * k; boat.vy += (ay - boat.vy) * k;
  const nx = boat.x + boat.vx * dt, ny = boat.y + boat.vy * dt;
  if (state === 'home' || sails(cell(nx, ny))) { boat.x = nx; boat.y = ny; }
  else if (sails(cell(nx, boat.y))) { boat.x = nx; boat.vy *= .5; } else if (sails(cell(boat.x, ny))) { boat.y = ny; boat.vx *= .5; } else { boat.vx *= .6; boat.vy *= .6; }
  if (Math.abs(boat.vx) > .012 && !wx.blow) boat.to = Math.sign(boat.vx);
  boat.face += Math.sign(boat.to - boat.face) * Math.min(Math.abs(boat.to - boat.face), dt * 9);
  boat.dry = Math.max(0, Math.min(1, boat.dry + (afloat || state === 'home' ? -dt * 2 : dt * 1.2)));
  const say = t => { if (cue.textContent !== t) cue.textContent = t; };
  if (painted > .12) note.classList.add('off');
  if (state === 'sail') {
    if (S.wind && gust > .05 && !wx.blow) say('The wind is rising. Lift your brush.');
    else if (wx.blow) say(boat.dry > .5 ? 'Dry paper holds.' : 'Hold on.');
    else if (!S.wind && boat.dry === 1 && painted > 1) say('Aground. Wet the paper around the boat.');
    else if (S.wind && idle > 3.5 && painted > 1 && gust < .05) say('Calm. Paint on.');
    else say('');
  } else say('');
  if (state === 'sail' && Math.hypot(boat.x - S.home[0], (boat.y - S.home[1]) / ASP) < .075) arrive();
}
function place(){
  const w = sheet.clientWidth, h = sheet.clientHeight, s = size(boat.y) / .19, bob = calm ? 0 : 1 - boat.dry;
  const rough = 1 + (S.wind ? rainAmt * (1.2 + gust * 1.8) : 0), hold = calm ? 0 : boat.dry * gust * Math.sin(time * 31) * 1.3;
  const tilt = hold + Math.sin(time * 1.7 * Math.sqrt(rough)) * 2.6 * rough * bob + boat.vy * -20 * Math.sign(boat.face) + boat.dry * 9;
  const bw = w * .19, bh = bw * 218 / 399, fx = Math.sign(boat.face || 1) * Math.max(.5, Math.abs(boat.face));
  boatEl.style.transform = `translate(${boat.x * w - bw / 2}px,${boat.y * h - bh * .72 + Math.sin(time * 2.1) * 1.6 * s * bob}px) rotate(${tilt}deg) scale(${fx * s},${s})`;
}
function arrive(){                                  // the rest of the night floods in from the landing
  state = 'home'; homeT = 0; note.classList.add('off'); const pts = [];
  for (let y = .02; y < 1; y += .034) for (let x = .03; x < 1; x += .062) {
    const X = x + (Math.random() - .5) * .04, Y = y + (Math.random() - .5) * .022;
    pts.push([X, Y, Math.hypot((X - S.home[0]) * ASP, Y - S.home[1]) + Math.random() * .07]); }
  pts.sort((a, b) => a[2] - b[2]);
  for (const [x, y] of pts) for (let k = 0; k < 2; k++) queue.push([x, y, x + (Math.random() - .5) * .05, y, .036 + Math.random() * .014, .95, .5]);
}

// ---- the weather ----
let lastBlow = 0;
function weather(dt){
  if (!S.wind) return;
  flash *= Math.exp(-dt * 4.5);
  if (state === 'home') { gust *= Math.exp(-dt * 1.2); rainAmt = Math.max(0, rainAmt - dt / 5); wx.blow = false; return; }
  if (painted < .3) return;
  wx.t += dt; const t = wx.t - wx.calm;                    // calm, about two seconds of warning, three of wind
  if (t < 0) gust = Math.max(0, gust - dt * 1.4);
  else if (t < 2.2) gust = .4 * t / 2.2;
  else if (t < 5.2) { if (!wx.blow) { wx.blow = true; flash = 1; thunder(); } gust += (1 - gust) * Math.min(1, dt * 6); }
  else { wx = {t: 0, calm: rnd(2.8, 4.2), n: wx.n + 1, blow: false}; }
  if (wx.blow && time - lastBlow > .3) {                   // wet paint runs downwind, and stays sailable there
    lastBlow = time;
    for (let y = GH - 2; y >= 0; y--) for (let x = GW - 2; x >= 0; x--) { const w = wetGrid[y * GW + x] * .9; if (w > .25)
      for (const k of [(y + 1) * GW + x, (y + 1) * GW + x + 1]) if (wetGrid[k] < w) wetGrid[k] = w; }
  }
}

// ---- the brush ----
let spd = 0;
const at = e => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]; };
function down(x, y){ if (state !== 'sail') return; brush = {x, y, tx: x, ty: y}; }
function paint(dt){                                 // the bristles trail the finger a little
  spd *= Math.exp(-dt * 8); idle += dt; if (!brush) return; idle = 0;
  const k = 1 - Math.exp(-dt * 16), x = brush.x + (brush.tx - brush.x) * k, y = brush.y + (brush.ty - brush.y) * k;
  const v = Math.hypot((x - brush.x) * ASP, y - brush.y) / dt; spd = Math.max(spd, Math.min(1, v * 1.6));
  if (queue.length < 60) stroke(brush.x, brush.y, x, y, .046 - .013 * Math.min(1, v * .8));
  brush.x = x; brush.y = y; aim = [x, y]; painted += dt * (.25 + spd);
}
sheet.addEventListener('pointerdown', e => { e.preventDefault(); try { sheet.setPointerCapture(e.pointerId); } catch {} down(...at(e)); sound(); });
sheet.addEventListener('pointermove', e => { if (brush) [brush.tx, brush.ty] = at(e); });
for (const n of ['pointerup', 'pointercancel']) sheet.addEventListener(n, () => brush = null);

// ---- sound ----
let ac, master, windG, thunderB, song, wantSound = true;
const buf = async src => ac.decodeAudioData(await (await fetch(src)).arrayBuffer());
function play(b, g, loop = true){ const n = ac.createBufferSource(), v = ac.createGain(); n.buffer = b; n.loop = loop; v.gain.value = g; n.connect(v).connect(master); n.start(); return {n, v}; }
async function sound(){
  if (ac) { if (ac.state === 'suspended') ac.resume().catch(() => {}); return; }
  try {
    ac = new (self.AudioContext || webkitAudioContext)(); master = ac.createGain(); master.gain.value = wantSound ? 1 : 0; master.connect(ac.destination);
    windG = play(await buf(ASSETS.wind), 0).v; thunderB = await buf(ASSETS.thunder); music();
  } catch (e) { console.warn('No sound:', e); }
}
async function music(){                             // each sheet has its own piano
  if (!ac || !sheets[name] || song?.name === name) return; const me = name, old = song; song = {name};
  if (old?.v) { old.v.gain.setTargetAtTime(0, ac.currentTime, .8); old.n.stop(ac.currentTime + 5); }
  try { const b = await (sheets[me].song ??= buf(SHEETS[me].music)); if (name !== me) return; const p = play(b, 0); song = {name: me, ...p}; p.v.gain.linearRampToValueAtTime(.75, ac.currentTime + 1.5); } catch (e) { console.warn('No music:', e); }
}
function thunder(){ if (thunderB) setTimeout(() => play(thunderB, .9, false), rnd(350, 900)); }
$('snd').onclick = () => { wantSound = !wantSound; $('snd').textContent = wantSound ? 'Sound on' : 'Sound off'; $('snd').setAttribute('aria-pressed', wantSound);
  if (master) master.gain.setTargetAtTime(wantSound ? 1 : 0, ac.currentTime, .1); };
$('again').onclick = () => reset();

// ---- time ----
function advance(dt, steps){
  time += dt; weather(dt); paint(dt);
  if (queue.length > steps) steps = Math.min(queue.length, state === 'home' ? 3 : 6);
  for (let i = 0; i < steps; i++) step();
  for (let i = 0; i < wetGrid.length; i++) if (wetGrid[i] > 0) wetGrid[i] -= dt * (wx.blow ? .35 : 1);
  if (state === 'sail' && time - lastField > .1 || time < lastField) { chart(); lastField = time; }
  sail(dt);
  if (state === 'home' && !queue.length) {
    homeT += dt; glow = Math.min(1, Math.max(0, homeT - 1.5) / 2.5); alive = Math.min(1, Math.max(0, homeT - 4) / 5);
    if (homeT > 4) { sheet.classList.add('done'); if (S.wind) $('b-night').classList.add('go'); }
  }
  if (windG) windG.gain.setTargetAtTime(S.wind ? rainAmt * (.07 + .6 * gust) : 0, ac.currentTime, .25);
  place();
}
let last = 0, held = false;
function frame(t){
  requestAnimationFrame(frame); if (held) return;
  const dt = Math.min(.04, (t - last) / 1000 || .016); last = t;
  advance(dt, Math.max(1, Math.round(dt / STEP))); draw();
}
function fit(){ const d = Math.min(devicePixelRatio || 1, 2.5), w = Math.min(1080, Math.round(sheet.clientWidth * d)); if (w && w !== cv.width) { cv.width = w; cv.height = Math.round(w / ASP); } }

const rgb = (i, w, m) => tex(0, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, i, w, m);
async function open(n){                             // take out a sheet, fetching its pictures the first time
  if (!SCENES[n]) n = 'storm'; name = n; note.textContent = 'Taping down the paper\u2026'; note.classList.remove('off');
  for (const k in SCENES) $('b-' + k).setAttribute('aria-pressed', k === n);
  if (!sheets[n]) {
    const a = SHEETS[n], [p, w, d] = await Promise.all([a.paint, a.wash, a.data].map(load));
    sheets[n] ??= {paint: rgb(p, 0, true), wash: rgb(w), data: rgb(d, 0, true)};
  }
  if (name !== n) return;                           // another sheet was asked for meanwhile
  S = SCENES[n]; Object.assign(T, sheets[n]); water = SHEETS[n].sea; reset(); music(); lastField = 0;
}
const go = n => open(n).catch(e => { console.error(e); note.textContent = 'That sheet wouldn’t load. Try again.'; });
for (const n in SCENES) $('b-' + n).onclick = () => { if (location.hash === '#' + n) go(n); else location.hash = n; };
addEventListener('hashchange', () => T.pap && go(location.hash.slice(1)));

(async () => {
  if (!okFloat) { note.textContent = 'This browser can’t run the paint. Try a recent Chrome or Safari.'; return; }
  const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  boatEl.src = ASSETS.boat; T.grain = rgb(await load(ASSETS.grain), gl.REPEAT, true);
  sim = prog(SIM); show = prog(SHOW); const pap = prog(PAPER);
  T.pap = tex(SW, SH, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE); fb = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, T.pap, 0); gl.viewport(0, 0, SW, SH);
  gl.useProgram(pap.p); bindAll(pap, {grain: T.grain}); gl.drawArrays(gl.TRIANGLES, 0, 3);
  A = target(); B = target(); await open(location.hash.slice(1)); fit(); new ResizeObserver(fit).observe(sheet);
  cv.addEventListener('webglcontextlost', e => { e.preventDefault(); note.textContent = 'The paint dried up. Reload for a new sheet.'; note.classList.remove('off'); });
  boatEl.style.opacity = 1; requestAnimationFrame(frame);
  // lets a script drive the painting frame by frame, for filming it
  self.sea = {hold: v => held = v, advance, draw, down, move: (x, y) => { if (brush) { brush.tx = x; brush.ty = y; } }, up: () => brush = null, reset,
    get boat(){ return boat; }, get state(){ return state; }, get queue(){ return queue.length; }, get gust(){ return gust; }, get blow(){ return wx.blow; }, get scene(){ return name; }, open};
})().catch(e => { console.error(e); note.textContent = 'The paint wouldn’t load. Try reloading.'; });
}
