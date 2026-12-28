/* 打光选片的光：黑屋子里几束手电照在海报上，光柱里带一点浮尘。用显卡画；没有显卡或者实在太慢，就换成简单的画法。 */
(function (global) {
  "use strict";
  const POSTERS = 6, LAMPS = 9, { round, max, min, hypot } = Math;
  const BOX = "vec2 q=abs(p)-b+r;return length(max(q,0.))+min(max(q.x,q.y),0.)-r;";
  const FRAG = `#version 300 es
precision highp float;
uniform vec2 R,big; uniform float T,S,wallK; uniform int N,M,B;
uniform vec4 P[${POSTERS}],Q[${POSTERS}],L[${LAMPS}],K[${LAMPS}]; uniform float W[${LAMPS}];
uniform sampler2D A,F,G; out vec4 o;
float h(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float n(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),f.x),f.y);}
float box(vec2 p,vec2 b,float r){${BOX}}
vec2 fit(float ar,float ta){return ar>ta?vec2(1.,ta/ar):vec2(ar/ta,1.);}
vec3 lights(vec2 p,out vec3 air){vec3 s=vec3(0);air=vec3(0);for(int i=0;i<M;i++){float pw=K[i].a;if(pw<.003)continue;
 vec2 O=L[i].xy,G=L[i].zw,d=G-O;float len=max(length(d),1.);d/=len;vec2 v=p-O;float t=dot(v,d),r=abs(v.x*d.y-v.y*d.x),rad=W[i];
 vec2 e=p-G;float a=dot(e,d)/1.1,b=e.x*d.y-e.y*d.x,q=length(vec2(a,b))/rad;
 s+=mix(K[i].rgb,vec3(dot(K[i].rgb,vec3(.34))+.25),.42*smoothstep(.95,.1,q))*pw*(smoothstep(1.,.5,q)*(1.12-.35*q)+exp(-q*q*.9)*.3);
 float c=mix(4.,rad*.95,clamp(t/len,0.,1.)),cone=smoothstep(c,c*.1,r)*smoothstep(-6.,14.,t)*smoothstep(len*1.05,len*.72,t)*(.62/(1.+t/len*2.4));
 cone*=.72+.56*n(vec2(t*.011-T*.32,r*.035+float(i)*7.3)+n(p*.012+T*.1));
 float bulb=exp(-dot(v,v)/170.)*1.5;air+=K[i].rgb*pw*(cone*.30+bulb);}return s;}
void main(){vec2 p=vec2(gl_FragCoord.x,R.y*S-gl_FragCoord.y)/S;vec3 air;vec3 s=lights(p,air);
 vec2 uv=p/R;vec3 wall=pow(textureLod(F,uv,0.).rgb,vec3(2.2));float vig=smoothstep(1.25,.25,length((uv-.5)*vec2(1.1,1.)));
 vec3 col=wall*wallK*vig+(wall*.5+.02)*s*.42;
 for(int i=0;i<N;i++){float al=Q[i].z;if(al<.004)continue;vec2 q=p-P[i].xy;float c=cos(Q[i].x),k=sin(Q[i].x);q=mat2(c,-k,k,c)*q;vec2 b=P[i].zw*.5;float d=box(q,b,Q[i].w);
  col*=1.-.6*al*smoothstep(54.,-10.,box(q-vec2(0.,16.),b,Q[i].w));
  float m=smoothstep(.8,-.8,d)*al;if(m>0.){float ar=P[i].z/P[i].w;vec2 u=q/P[i].zw,t=.5+u*fit(ar,480./680.);
   vec3 x=textureLod(A,vec2((clamp(t.x,.004,.996)+float(i))/${POSTERS}.,t.y),max(0.,log2(480./(P[i].z*S)))).rgb;
   if(i==B&&big.y>0.)x=mix(x,textureLod(G,.5+u*fit(ar,big.x),0.).rgb,big.y);
   x=pow(x,vec3(2.2));vec3 lit=x*(Q[i].y+s*1.5)+s*.012;lit+=s*smoothstep(3.2,.4,abs(d+1.6))*.16;col=mix(col,lit,m);}}
 col+=air;col=1.-exp(-col*1.5);col=pow(col,vec3(1./2.2));col+=(h(p+fract(T))-.5)*.014;o=vec4(col,1.);}`;

  function gpu(cv) {
    const gl = cv.getContext("webgl2", { antialias: false, alpha: false }); if (!gl) return null;
    const pr = gl.createProgram(), U = {}, tex = [];
    for (const [t, s] of [[gl.VERTEX_SHADER, "#version 300 es\nin vec2 a;void main(){gl_Position=vec4(a,0,1);}"], [gl.FRAGMENT_SHADER, FRAG]]) { const sh = gl.createShader(t); gl.shaderSource(sh, s); gl.compileShader(sh); if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) return null; gl.attachShader(pr, sh); }
    gl.linkProgram(pr); if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return null;
    gl.useProgram(pr); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(gl.getAttribLocation(pr, "a"), 2, gl.FLOAT, false, 0, 0);
    for (const u of ["R", "big", "T", "S", "wallK", "N", "M", "B", "P", "Q", "L", "K", "W", "A", "F", "G"]) U[u] = gl.getUniformLocation(pr, u);
    ["A", "F", "G"].forEach((u, i) => { gl.uniform1i(U[u], i); tex[i] = gl.createTexture(); });
    const upload = (i, c) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, tex[i]); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D); for (const [a, b] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, a, b); };
    return {
      get lost() { return gl.isContextLost(); },
      atlas: c => upload(0, c), wall: c => upload(1, c), poster: c => upload(2, c),
      size(w, h, s) { cv.width = round(w * s); cv.height = round(h * s); gl.viewport(0, 0, cv.width, cv.height); },
      draw({ w, h, s, now, wall, big, posters, lamps }) {
        const P = new Float32Array(POSTERS * 4), Q = new Float32Array(POSTERS * 4), L = new Float32Array(LAMPS * 4), K = new Float32Array(LAMPS * 4), Z = new Float32Array(LAMPS);
        posters.forEach((q, i) => { P.set(q.rect, i * 4); Q.set([q.turn, q.glow, q.alpha, q.radius], i * 4); });
        lamps.forEach((l, i) => { L.set([...l.from, ...l.to], i * 4); K.set([...l.c, l.on], i * 4); Z[i] = l.r; });
        gl.uniform2f(U.R, w, h); gl.uniform2f(U.big, big.ratio, big.mix); gl.uniform1i(U.B, big.i); gl.uniform1f(U.T, now); gl.uniform1f(U.S, cv.height / h); gl.uniform1f(U.wallK, wall); gl.uniform1i(U.N, posters.length); gl.uniform1i(U.M, lamps.length);
        gl.uniform4fv(U.P, P); gl.uniform4fv(U.Q, Q); gl.uniform4fv(U.L, L); gl.uniform4fv(U.K, K); gl.uniform1fv(U.W, Z); gl.drawArrays(gl.TRIANGLES, 0, 3);
      },
      free() { gl.getExtension("WEBGL_lose_context")?.loseContext(); },
    };
  }

  /** 简单画法：暗着的海报上，每束光照亮圆圆一块。 */
  function plain(cv) {
    const g = cv.getContext("2d"), lit = document.createElement("canvas"), l = lit.getContext("2d");
    let art = null, back = null, large = null;
    const tone = c => c.map(v => round(255 * Math.pow(min(1, v), 1 / 2.2))).join();
    function sheet(t, q, i, big, z) {
      const [x, y, w, h] = q.rect, img = big.i === i && big.mix > .5 && large, ar = w / h, ta = img ? big.ratio : 480 / 680, [u, v] = ar > ta ? [1, ta / ar] : [ar / ta, 1], [iw, ih] = img ? [img.naturalWidth || img.width, img.naturalHeight || img.height] : [480, 680];
      t.save(); t.beginPath(); t.roundRect((x - w / 2) * z, (y - h / 2) * z, w * z, h * z, q.radius * z); t.clip(); t.drawImage(img || art, (img ? 0 : i * 480) + iw * (1 - u) / 2, ih * (1 - v) / 2, iw * u, ih * v, (x - w / 2) * z, (y - h / 2) * z, w * z, h * z); t.restore();
    }
    return {
      lost: false, atlas(c) { art = c; }, wall(c) { back = c; }, poster(c) { large = c; },
      size(w, h) { cv.width = w; cv.height = h; lit.width = round(w / 2); lit.height = round(h / 2); },
      draw({ w, h, wall, big, posters, lamps }) {
        g.globalAlpha = 1; g.fillStyle = "#090a0e"; g.fillRect(0, 0, w, h); if (back && wall > .01) { g.globalAlpha = min(1, wall * 1.5); g.drawImage(back, 0, 0, w, h); }
        if (!art) return;
        posters.forEach((q, i) => { g.globalAlpha = q.alpha * min(1, .1 + q.glow * 1.1); if (q.alpha > .01) sheet(g, q, i, big, 1); });
        for (const p of lamps) {
          if (p.on < .02) continue;
          const [x, y] = p.to, [ox, oy] = p.from, r = p.r, len = hypot(x - ox, y - oy) || 1, nx = (y - oy) / len, ny = -(x - ox) / len, X = (x - r) / 2, Y = (y - r) / 2;
          l.globalCompositeOperation = "source-over"; l.clearRect(X, Y, r, r); l.save(); l.beginPath(); l.rect(X, Y, r, r); l.clip(); posters.forEach((q, i) => { l.globalAlpha = q.alpha; if (q.alpha > .01) sheet(l, q, i, big, .5); }); l.globalAlpha = 1;
          const f = l.createRadialGradient(x / 2, y / 2, r * .1, x / 2, y / 2, r / 2); f.addColorStop(0, "#fff"); f.addColorStop(.6, "rgba(255,255,255,.9)"); f.addColorStop(1, "transparent"); l.globalCompositeOperation = "destination-in"; l.fillStyle = f; l.fillRect(X - 1, Y - 1, r + 2, r + 2); l.restore();
          g.globalAlpha = min(1, p.on); g.drawImage(lit, X, Y, r, r, x - r, y - r, r * 2, r * 2);
          g.globalCompositeOperation = "lighter"; const b = g.createLinearGradient(ox, oy, x, y), c = tone(p.c); b.addColorStop(0, `rgba(${c},.34)`); b.addColorStop(1, `rgba(${c},.03)`); g.fillStyle = b; g.beginPath(); g.moveTo(ox + nx * 3, oy + ny * 3); g.lineTo(x + nx * r * .9, y + ny * r * .9); g.lineTo(x - nx * r * .9, y - ny * r * .9); g.lineTo(ox - nx * 3, oy - ny * 3); g.fill(); g.globalCompositeOperation = "source-over";
        }
        g.globalAlpha = 1;
      },
      free() {},
    };
  }

  /** 先试显卡，不行就用简单画法。easy 是显卡画得太慢，直接换简单的。同一张画布不能两种都用，换法子时连画布一起换。 */
  function create(cv, easy) {
    const own = !easy && gpu(cv);
    if (own) return own;
    if (!cv.getContext("2d")) { const fresh = cv.cloneNode(); cv.replaceWith(fresh); cv = fresh; }
    return Object.assign(plain(cv), { easy: true });
  }
  global.YqkLight = { create, LAMPS };
})(window);
