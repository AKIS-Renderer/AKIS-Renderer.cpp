// OTOMATİK ÜRETİLDİ: tools/gen_shaders.py (kaynak: tools/glsl_src/glsl.py, nodeglsl.py). Elle düzenlemeyin. CC0 1.0
#pragma once
namespace akis::glsl {
inline const char* UBO_STRUCT = R"AKISGL(
struct AkisData {
  mat4 viewProj;
  mat4 invViewProj;
  vec4 camPos;      /* xyz, isOrtho */
  vec4 res;         /* w, h, 1/w, 1/h */
  vec4 frame;       /* sample, totalSamples, time, debugMode */
  vec4 gOrigin;     /* xyz, voxelSize */
  vec4 gDim;        /* x, y, z, levels */
  vec4 gi;          /* intensity, maxDist, specIntensity, aoStrength */
  vec4 sky;         /* rgb*strength, hasEnv */
  vec4 skyParam;    /* rotZ, envStrength, envMaxLod, worldFogDensity */
  vec4 fog;         /* density, heightFalloff, baseHeight, anisotropy */
  vec4 fogColor;    /* rgb scatter albedo, noiseAmount */
  vec4 fogNoise;    /* scale, windSpeed, absorption, steps */
  vec4 misc;        /* liquidAbsorbScale, ssr, filmTransparent, fogMaxDist */
  vec4 counts;      /* nLights, nVolumes, hasMedium, fogEnabled */
  vec4 shadowInfo;  /* atlasRes, softness, biasMul, pcfTaps */
  vec4 Lpos[16];    /* xyz, type(0 point,1 spot,2 sun,3 area) */
  vec4 Lcol[16];    /* rgb intensity, radius */
  vec4 Ldir[16];    /* xyz forward, cos(spot half angle) */
  vec4 Lpar[16];    /* spotBlendFactor, shadowIndex, fogSlot, specular */
  mat4 Smat[32];
  vec4 Srect[32];   /* atlas uv offset xy, scale zw */
  vec4 Spar[32];    /* isOrtho, range, uvPerUnit, lightSize */
  mat4 Vinv[8];
  vec4 Vcol[8];     /* scatter color rgb, density */
  vec4 Vabs[8];     /* absorption color rgb, noise */
  vec4 Vemit[8];    /* emission rgb, edge softness */
  vec4 Vpar[8];     /* shape(0 box,1 ellipsoid), -, -, - */
  vec4 skyZen;      /* zenit rengi, gradyan açık */
  vec4 dfog;        /* sahte mesafe sisi: renk, yoğunluk */
  vec4 dfg[128];    /* yansıma ön-integral tablosu (16x16 x (A,B)) */
  vec4 skyVis;      /* dünya ışın görünürlüğü: diffuse, glossy, scatter, - */
  vec4 Lext[16];    /* ışık ek: falloff smooth, -, -, - */
  vec4 aoP;         /* ekran uzayı örtme: şiddet, yarıçap (m), örnek, - */
  vec4 Lax[16];     /* alan ışığı: yerel X ekseni * yarı genişlik */
  vec4 Lay[16];     /* alan ışığı: yerel Y ekseni * yarı yükseklik */
};
)AKISGL";
inline const char* COMMON = R"AKISGL(
#define PI 3.14159265359
#define INV_PI 0.31830988618
/* AKIŞ'a özgü tamsayı karıştırıcı (sabitler bu proje için seçildi) */
uint akH(uint x){ x ^= x >> 15; x *= 0x2C1B3C6Du; x ^= x >> 12; x *= 0x297A2D39u; x ^= x >> 15; return x; }
uint akH3(ivec3 c){ return akH(uint(c.x) ^ akH(uint(c.y) ^ akH(uint(c.z) + 0x51ED27u))); }
float akU(uint h){ return float(h >> 8) * (1.0/16777216.0); }
float hash12(vec2 p){ return akU(akH3(ivec3(floor(p), 7))); }
float hash13(vec3 p){ return akU(akH3(ivec3(floor(p)))); }
vec2 hash22(vec2 p){ uint h = akH3(ivec3(floor(p), 3)); return vec2(akU(h), akU(akH(h))); }
float luma(vec3 c){ return dot(c, vec3(0.2126,0.7152,0.0722)); }
float maxc(vec3 c){ return max(c.x,max(c.y,c.z)); }
vec3 gridUVW(vec3 p){ return (p - ak.gOrigin.xyz) / (ak.gOrigin.w * ak.gDim.xyz); }
bool inside01(vec3 u){ return all(greaterThanEqual(u,vec3(0.0))) && all(lessThanEqual(u,vec3(1.0))); }
float vnoise(vec3 p){
  vec3 i=floor(p); vec3 f=fract(p); f=f*f*(3.0-2.0*f);
  float a=hash13(i), b=hash13(i+vec3(1,0,0)), c=hash13(i+vec3(0,1,0)), d=hash13(i+vec3(1,1,0));
  float e=hash13(i+vec3(0,0,1)), g=hash13(i+vec3(1,0,1)), h=hash13(i+vec3(0,1,1)), k=hash13(i+vec3(1,1,1));
  return mix(mix(mix(a,b,f.x),mix(c,d,f.x),f.y), mix(mix(e,g,f.x),mix(h,k,f.x),f.y), f.z);
}
float fbm(vec3 p){ float s=0.0, a=0.5; for(int i=0;i<4;i++){ s+=a*vnoise(p); p=p*2.03+vec3(1.7,9.2,3.1); a*=0.5; } return s/0.9375; }
/* sabit "mavi gürültü" benzeri örnek başına kayma */
vec2 sampleJitter(vec2 pix){ float s=ak.frame.x; return fract(hash22(pix) + vec2(0.7548776662, 0.5698402910)*s); }
mat3 basisFrom(vec3 n){
  vec3 up = abs(n.z) < 0.999 ? vec3(0,0,1) : vec3(1,0,0);
  vec3 t = normalize(cross(up,n)); vec3 b = cross(n,t); return mat3(t,b,n);
}
)AKISGL";
inline const char* MEDIUM = R"AKISGL(
/* sahnedeki tüm katılımcı ortamlar: global yükseklik sisi + hacim nesneleri */
void mediumAt(vec3 p, out vec3 sS, out vec3 sT, out vec3 em){
  sS=vec3(0.0); sT=vec3(0.0); em=vec3(0.0);
  float t = ak.frame.z * ak.fogNoise.y;
  if(ak.counts.w > 0.5 && ak.fog.x > 0.0){
    float h = ak.fog.y > 0.0 ? exp(-max(p.z - ak.fog.z, 0.0) * ak.fog.y) : 1.0;
    float n = 1.0;
    if(ak.fogColor.w > 0.0){ n = max(mix(1.0, fbm(p*ak.fogNoise.x + vec3(t, 0.3*t, 0.1*t))*2.0 - 0.15, ak.fogColor.w), 0.0); }
    float d = ak.fog.x * h * n;
    sS += ak.fogColor.rgb * d;
    sT += d * (ak.fogColor.rgb + vec3(ak.fogNoise.z));
  }
  if(ak.skyParam.w > 0.0){ sS += vec3(ak.skyParam.w); sT += vec3(ak.skyParam.w); }
  int nv = int(ak.counts.y);
  for(int i=0;i<8;i++){
    if(i>=nv) break;
    vec3 q = (ak.Vinv[i]*vec4(p,1.0)).xyz;
    float e = ak.Vpar[i].x < 0.5 ? max(abs(q.x),max(abs(q.y),abs(q.z))) : length(q);
    if(e >= 1.0) continue;
    float soft = max(ak.Vemit[i].w, 0.001);
    float m = 1.0 - smoothstep(1.0 - soft, 1.0, e);
    if(ak.Vabs[i].w > 0.0){ m *= max(mix(1.0, fbm(q*3.0 + vec3(0.0,0.0,t*0.5))*2.0-0.2, ak.Vabs[i].w), 0.0); }
    float d = ak.Vcol[i].w * m;
    vec3 col = ak.Vcol[i].rgb;
    sS += col*d;
    sT += col*d + d*max(vec3(1.0)-col, vec3(0.0))*ak.Vabs[i].rgb;
    em += ak.Vemit[i].rgb * m;
  }
}
float phaseHG(float c, float g){ float g2=g*g; return (1.0-g2)/(4.0*PI*pow(max(1.0+g2-2.0*g*c, 1e-4), 1.5)); }
)AKISGL";
inline const char* SKY = R"AKISGL(
vec3 skyColor(vec3 D, float lod){
  if(ak.sky.w > 1.5){
    /* pişirilmiş dünya: v<0.5 bulanık, v>=0.5 keskin */
    float u = 0.5 - atan(D.y, D.x)/(2.0*PI);
    float v = clamp(0.5 + asin(clamp(D.z,-1.0,1.0))/PI, 0.004, 0.996);
    vec3 sharp = textureLod(envTex, vec2(u, 0.5 + v*0.5), 0.0).rgb;
    vec3 blur = textureLod(envTex, vec2(u, v*0.5), 0.0).rgb;
    return mix(sharp, blur, smoothstep(0.5, 3.0, lod));
  }
  if(ak.sky.w > 0.5){
    float r = ak.skyParam.x; float cr=cos(r), sr=sin(r);
    vec3 d = vec3(cr*D.x + sr*D.y, -sr*D.x + cr*D.y, D.z);
    float u = 0.5 - atan(d.y, d.x)/(2.0*PI);
    float v = 0.5 + asin(clamp(d.z,-1.0,1.0))/PI;
    return textureLod(envTex, vec2(u,v), min(lod, ak.skyParam.z)).rgb * ak.skyParam.y;
  }
  if(ak.skyZen.w > 0.5) return mix(ak.sky.rgb, ak.skyZen.rgb, smoothstep(0.0, 0.45, max(D.z, 0.0)));
  return ak.sky.rgb;
}
)AKISGL";
inline const char* LIGHTS = R"AKISGL(
/* altın açı spirali üzerinde eşit alanlı disk örnekleri */
vec2 diskPt(int i, int n){ float r = sqrt((float(i) + 0.5)/float(n)); float t = float(i)*2.39996323; return r*vec2(cos(t), sin(t)); }

int cubeFace(vec3 d){ vec3 a=abs(d); if(a.x>=a.y && a.x>=a.z) return d.x>0.0?0:1; if(a.y>=a.z) return d.y>0.0?2:3; return d.z>0.0?4:5; }

float linDepth(vec4 sp, float d){
  if(sp.x > 0.5) return d*sp.y;
  float n = 0.02, f = sp.y; float z = d*2.0-1.0;
  return 2.0*n*f/(f + n - z*(f - n));
}
float shadowFetch(int si, vec2 uv){
  vec4 r = ak.Srect[si];
  float T = r.z * ak.shadowInfo.x;
  uv = clamp(uv, vec2(1.0/T), vec2(1.0 - 1.0/T));
  return textureLod(shadowAtlas, r.xy + uv*r.zw, 0.0).r;
}

/* taps: 0 -> tek örnek (sis için), aksi halde PCSS */
float shadowVis(int li, vec3 P, vec3 N, float rnd, int taps){
  int s0 = int(ak.Lpar[li].y);
  if(s0 < 0) return 1.0;
  int type = int(ak.Lpos[li].w);
  vec3 Lp = ak.Lpos[li].xyz;
  vec3 toL = type==2 ? -ak.Ldir[li].xyz : normalize(Lp - P);
  int si = s0;
  if(type==0) si = s0 + cubeFace(P - Lp);
  vec4 sp = ak.Spar[si];
  float T = ak.Srect[si].z * ak.shadowInfo.x;
  float dist = type==2 ? 1.0 : length(Lp - P);
  float texelW = (sp.x > 0.5) ? 1.0/(sp.z*T) : dist/(sp.z*T);
  float nl = dot(N,toL);
  vec3 Pb = P + N*texelW*ak.shadowInfo.z*(1.5 - 0.5*clamp(nl,0.0,1.0)) + toL*texelW*ak.shadowInfo.z;
  if(type==0){ si = s0 + cubeFace(Pb - Lp); sp = ak.Spar[si]; }
  vec4 c = ak.Smat[si]*vec4(Pb,1.0);
  vec3 ndc = c.xyz/c.w;
  vec2 uv = ndc.xy*0.5+0.5;
  if(type==2 && (any(lessThan(uv,vec2(0.02))) || any(greaterThan(uv,vec2(0.98))) || abs(ndc.z) > 1.0) && ak.Lpar[li].x > 1.5){
    si = s0 + 1; sp = ak.Spar[si];
    T = ak.Srect[si].z * ak.shadowInfo.x;
    texelW = 1.0/(sp.z*T);
    Pb = P + N*texelW*ak.shadowInfo.z*(1.5 - 0.5*clamp(nl,0.0,1.0)) + toL*texelW*ak.shadowInfo.z;
    c = ak.Smat[si]*vec4(Pb,1.0); ndc = c.xyz/c.w; uv = ndc.xy*0.5+0.5;
  }
  if(any(lessThan(uv,vec2(0.0))) || any(greaterThan(uv,vec2(1.0))) || ndc.z > 1.0) return 1.0;
  float recv = linDepth(sp, ndc.z*0.5+0.5);
  float bias = texelW*1.5;
  if(taps == 0){
    vec2 o = (vec2(rnd, fract(rnd*7.31)) - 0.5) * 2.0 / T;
    return linDepth(sp, shadowFetch(si, uv + o)) >= recv - bias ? 1.0 : 0.0;
  }
  float worldToUv = 1.0/(texelW*T);
  float lsz = sp.w * ak.shadowInfo.y;
  float ang = rnd*6.2831853; float ca=cos(ang), sa=sin(ang); mat2 R = mat2(ca,sa,-sa,ca);
  float searchW = sp.x > 0.5 ? lsz*sp.y*0.15 : lsz;
  float searchUV = clamp(searchW*worldToUv, 1.5/T, 0.08);
  float bsum=0.0, bcnt=0.0;
  for(int i=0;i<8;i++){
    float d = linDepth(sp, shadowFetch(si, uv + R*diskPt(i, 8)*searchUV));
    if(d < recv - bias){ bsum += d; bcnt += 1.0; }
  }
  if(bcnt < 0.5) return 1.0;
  float avgB = bsum/bcnt;
  float pen = sp.x > 0.5 ? (recv-avgB)*lsz*2.0 : lsz*(recv-avgB)/max(avgB,1e-3);
  float fUV = clamp(pen*worldToUv, 1.2/T, 0.1);
  float lit=0.0;
  for(int i=0;i<16;i++){
    float d = linDepth(sp, shadowFetch(si, uv + R*diskPt(i, 16)*fUV));
    lit += d >= recv - bias*(1.0+fUV*T*0.15) ? 1.0 : 0.0;
  }
  return lit/16.0;
}

/* ışık geliş yönü ve gelen ışınım (irradiance, normal faktörü hariç) */
bool lightIncident(int li, vec3 P, out vec3 L, out vec3 Ei, out float dist){
  int type = int(ak.Lpos[li].w);
  vec3 col = ak.Lcol[li].rgb;
  if(type==2){ L = -ak.Ldir[li].xyz; Ei = col; dist = 1e5; return true; }
  vec3 d = ak.Lpos[li].xyz - P; float d2 = dot(d,d); dist = sqrt(d2); L = d/max(dist,1e-6);
  float r = ak.Lcol[li].w;
  float att = 1.0/max(d2, r*r*0.25 + 1e-4);
  float sm = ak.Lext[li].x;
  if(sm > 0.0) att *= d2/(sm + d2);
  if(type==1){
    float cd = dot(-L, ak.Ldir[li].xyz);
    att *= smoothstep(0.0, 1.0, (cd - ak.Ldir[li].w)/max(ak.Lpar[li].x, 1e-4));
  } else if(type==3){
    /* dikdörtgen: eşit alanlı diskin eksen üstü kesin ışınımı E = L A cos / (d^2 + A/pi); büyük ya da yakın
       yayıcıda pi L sınırını aşmaz, uzakta noktasal 1/d^2'ye döner */
    float A = 4.0*length(ak.Lax[li].xyz)*length(ak.Lay[li].xyz);
    att = max(dot(-L, ak.Ldir[li].xyz), 0.0)/(d2 + A*0.31830988 + 1e-4);
    if(sm > 0.0) att *= d2/(sm + d2);
  }
  Ei = col*att;
  return att > 0.0;
}
)AKISGL";
inline const char* BRDF = R"AKISGL(
vec3 F_schlick(vec3 f0, float c){ float m=clamp(1.0-c,0.0,1.0); float m2=m*m; return f0 + (1.0-f0)*m2*m2*m; }
float D_ggx(float nh, float a){ float a2=a*a; float d=nh*nh*(a2-1.0)+1.0; return a2/(PI*d*d); }
float V_smith(float nv, float nl, float a){ float a2=a*a; float gv=nl*sqrt(nv*nv*(1.0-a2)+a2); float gl=nv*sqrt(nl*nl*(1.0-a2)+a2); return 0.5/max(gv+gl,1e-5); }
/* GGX + yükseklik ilişkili Smith için ön-integrallenmiş (A,B) tablosu: 16x16, renderer.py dfg_table() */
vec2 dfgAt(int x, int y){ int k = y*16 + x; vec4 q = ak.dfg[k >> 1]; return (k & 1) == 0 ? q.xy : q.zw; }
vec3 envBRDF(vec3 f0, float rough, float nv){
  float fx = clamp(nv, 0.0, 1.0)*15.0, fy = clamp(rough, 0.0, 1.0)*15.0;
  int x0 = int(floor(fx)), y0 = int(floor(fy)); int x1 = min(x0 + 1, 15), y1 = min(y0 + 1, 15);
  float tx = fx - float(x0), ty = fy - float(y0);
  vec2 ab = mix(mix(dfgAt(x0, y0), dfgAt(x1, y0), tx), mix(dfgAt(x0, y1), dfgAt(x1, y1), tx), ty);
  return f0*ab.x + ab.y;
}
void shadeLight(int li, vec3 P, vec3 N, vec3 V, vec3 albedo, float rough, float metal, float vis, float rnd,
                inout vec3 diff, inout vec3 spec){
  vec3 L, Ei; float dist;
  if(!lightIncident(li, P, L, Ei, dist)) return;
  float nl = dot(N,L); if(nl <= 0.0) return;
  float v = vis;
  if(v < 0.0) v = shadowVis(li, P, N, rnd, 1);
  if(v <= 0.0) return;
  vec3 E = Ei*nl*v;
  float a = max(rough*rough, 0.002);
  float r = ak.Lcol[li].w; int type=int(ak.Lpos[li].w);
  /* temsili nokta: yansıma ışınına ışık kaynağı üzerindeki en yakın nokta (küre / dikdörtgen) */
  vec3 Ls = L;
  vec3 R = reflect(-V, N);
  if(type == 3){
    vec3 n = ak.Ldir[li].xyz, ax = ak.Lax[li].xyz, ay = ak.Lay[li].xyz;
    vec3 Lp = ak.Lpos[li].xyz;
    float dn = dot(R, n);
    vec3 hit = Lp;
    if(abs(dn) > 1e-4){
      float t = dot(Lp - P, n)/dn;
      if(t > 0.0) hit = P + R*t;
    }
    vec3 lc = hit - Lp;
    float hx = length(ax), hy = length(ay);
    vec3 axn = ax/max(hx, 1e-6), ayn = ay/max(hy, 1e-6);
    vec3 cp = Lp + axn*clamp(dot(lc, axn), -hx, hx) + ayn*clamp(dot(lc, ayn), -hy, hy);
    Ls = normalize(cp - P);
  } else if(type != 2 && r > 0.0){
    vec3 Lv = ak.Lpos[li].xyz - P;
    vec3 c2r = dot(Lv, R)*R - Lv;
    vec3 cp = Lv + c2r*clamp(r/max(length(c2r), 1e-6), 0.0, 1.0);
    Ls = normalize(cp);
  } else if(type == 2 && r > 0.0){
    /* güneş diski: yansıma yönünü disk açısı içinde ışık yönüne kıstır */
    float cR = dot(R, L);
    vec3 perp = R - cR*L;
    float lp = length(perp);
    float maxp = r*max(cR, 0.0);
    Ls = lp > maxp && lp > 1e-6 ? normalize(L*max(cR, 1e-3) + perp*(maxp/lp)) : R;
    if(cR <= 0.0) Ls = L;
  }
  float nls = max(dot(N, Ls), 1e-4);
  vec3 H = normalize(Ls + V);
  float nv = max(dot(N,V),1e-4), nh = max(dot(N,H),0.0), vh = max(dot(V,H),0.0);
  float aL = type==2 ? clamp(a + r*0.5, 0.0, 1.0) : clamp(a + 0.5*r/max(dist,1e-3), 0.0, 1.0);
  float norm = (a/aL)*(a/aL);
  vec3 f0 = mix(vec3(0.04), albedo, metal);
  vec3 F = F_schlick(f0, vh);
  spec += F * D_ggx(nh, a) * norm * V_smith(nv, nls, a) * (E*nls/max(nl, 1e-4)) * ak.Lpar[li].w;
  diff += (1.0 - F)*(1.0-metal)*albedo*INV_PI*E*ak.Lext[li].z;
}
)AKISGL";
inline const char* CONE = R"AKISGL(
/* her mip düzeyi: x ekseni boyunca 3 bölüm [ön | arka | ortalama normal] */
vec4 radTex(int l, vec3 u){
  if(l<=0) return textureLod(rad0,u,0.0);
  if(l==1) return textureLod(rad1,u,0.0);
  if(l==2) return textureLod(rad2,u,0.0);
  if(l==3) return textureLod(rad3,u,0.0);
  return textureLod(rad4,u,0.0);
}
/* 6 yönlü anizotropik voksel: x ekseni boyunca bölümler [+X | -X | +Y | -Y | +Z | -Z]
   bölüm k = o yöne doğru voksel yüzünden ÇIKAN ışınım (önceden çarpılmış) + yönlü opaklık */
vec4 radFace(int l, vec3 u, int k){
  float h = 0.5*exp2(float(l))/ak.gDim.x;
  float ux = clamp(u.x, h, 1.0 - h);
  return radTex(l, vec3((ux + float(k))/6.0, u.yz));
}
vec4 radLevel(int l, vec3 u, vec3 D){
  /* koni D yönünde ilerler; kaynağa doğru (-D) çıkan ışığı görür */
  vec3 w = D*D;
  vec4 s = vec4(0.0);
  if(w.x > 1e-4) s += w.x*radFace(l, u, D.x < 0.0 ? 0 : 1);
  if(w.y > 1e-4) s += w.y*radFace(l, u, D.y < 0.0 ? 2 : 3);
  if(w.z > 1e-4) s += w.z*radFace(l, u, D.z < 0.0 ? 4 : 5);
  return s;
}
vec4 radSample(vec3 u, float lod, vec3 D){
  lod = clamp(lod, 0.0, ak.gDim.w - 1.0);
  float l0 = floor(lod); float f = lod - l0;
  vec4 a = radLevel(int(l0), u, D);
  if(f > 0.02) a = mix(a, radLevel(int(l0)+1, u, D), f);
  return a;
}
vec4 coneTrace(vec3 P, vec3 D, float tanH, float maxDist, float startOff, float skyW){
  float vs = ak.gOrigin.w;
  float dist = startOff;
  vec4 acc = vec4(0.0);
  bool left = true;   /* adım sınırı dolarsa koni kaçmış sayılır */
  for(int i=0;i<128;i++){
    float diam = max(vs, 2.0*tanH*dist);
    vec3 u = gridUVW(P + D*dist);
    if(!inside01(u)) break;
    vec4 s = radSample(u, log2(diam/vs), D);
    /* dar konilerde adımı mesafeyle büyüt: uzun yansımalar ızgaradan çıkabilsin */
    float stepL = max(max(diam*0.5, vs*0.5), dist*0.03);
    float a0 = clamp(s.a, 0.0, 0.999);
    if(a0 > 1e-4){
      float a1 = 1.0 - pow(1.0 - a0, min(stepL/diam, 4.0));
      s.rgb *= a1/a0; s.a = a1;
      acc += (1.0 - acc.a)*s;
    }
    if(acc.a > 0.97){ left = false; break; }
    dist += stepL;
    if(dist > maxDist) break;
  }
  if(skyW > 0.0 && left) acc.rgb += (1.0 - acc.a)*skyColor(D, tanH*10.0)*skyW;
  return acc;
}
/* 6 konili kosinüs ağırlıklı ışınım (irradiance) toplama */
vec4 diffuseCones(vec3 P, vec3 N, float rot, float startOff){
  /* kosinüs ağırlıklı 9 koni: merkez + 30° ve 65° halkaları (dar açıklık -> daha az sızıntı) */
  mat3 B = basisFrom(N);
  vec4 acc = coneTrace(P, N, 0.36, ak.gi.y, startOff, ak.skyVis.x) * 0.13;
  for(int i=0;i<4;i++){
    float a = float(i)*1.5707963 + rot;
    vec3 d = B*vec3(cos(a)*0.5, sin(a)*0.5, 0.8660254);
    acc += coneTrace(P, d, 0.40, ak.gi.y, startOff, ak.skyVis.x) * 0.135;
  }
  for(int i=0;i<4;i++){
    float a = float(i)*1.5707963 + rot + 0.7853982;
    vec3 d = B*vec3(cos(a)*0.9063, sin(a)*0.9063, 0.4226);
    acc += coneTrace(P, d, 0.45, ak.gi.y, startOff, ak.skyVis.x) * 0.0825;
  }
  return acc*PI; /* rgb = irradiance E, a = pi * örtme */
}
vec3 sphereCones(vec3 P, float startOff){
  vec3 s = vec3(0.0);
  s += coneTrace(P, vec3( 1,0,0), 1.0, ak.gi.y, startOff, ak.skyVis.x).rgb;
  s += coneTrace(P, vec3(-1,0,0), 1.0, ak.gi.y, startOff, ak.skyVis.x).rgb;
  s += coneTrace(P, vec3(0, 1,0), 1.0, ak.gi.y, startOff, ak.skyVis.x).rgb;
  s += coneTrace(P, vec3(0,-1,0), 1.0, ak.gi.y, startOff, ak.skyVis.x).rgb;
  s += coneTrace(P, vec3(0,0, 1), 1.0, ak.gi.y, startOff, ak.skyVis.x).rgb;
  s += coneTrace(P, vec3(0,0,-1), 1.0, ak.gi.y, startOff, ak.skyVis.x).rgb;
  return s/6.0; /* ortalama gelen ışıma */
}
)AKISGL";
inline const char* TRANS = R"AKISGL(
vec3 fogTrans(int li, vec3 P){
  if(ak.counts.z < 0.5) return vec3(1.0);
  int slot = int(ak.Lpar[li].z);
  if(slot < 0) return vec3(1.0);
  vec3 u = gridUVW(P);
  if(!inside01(u)) return vec3(1.0);
  if(slot==0) return textureLod(trans0,u,0.0).rgb;
  if(slot==1) return textureLod(trans1,u,0.0).rgb;
  if(slot==2) return textureLod(trans2,u,0.0).rgb;
  return textureLod(trans3,u,0.0).rgb;
}
)AKISGL";
inline const char* INST_FN = R"AKISGL(
mat4 instModel(){
  /* örnekli çizim: model[3].w = -1 işaretli, model[3].x = matris dokusundaki başlangıç */
  if(model[3].w < -0.5){
    /* geçiş planı: görünür örneklerin sıralı indeks listesi (kırpma + LOD sonrası) */
    int j = int(model[3].x + 0.5) + gl_InstanceID;
    int i = int(texelFetch(instIdx, ivec2(j % 4096, j / 4096), 0).r + 0.5)*4;
    ivec2 t = ivec2(i % 4096, i / 4096);
    return mat4(texelFetch(instTex, t, 0), texelFetch(instTex, t + ivec2(1, 0), 0),
                texelFetch(instTex, t + ivec2(2, 0), 0), texelFetch(instTex, t + ivec2(3, 0), 0));
  }
  return model;
}
)AKISGL";
inline const char* GBUF_VS = R"AKISGL(
void main(){
  mat4 Mw = instModel();
  vec4 w = Mw * vec4(pos,1.0);
  wpos = w.xyz;
  mat3 nm = transpose(inverse(mat3(Mw)));
  wnor = normalize(nm * nor);
  vuv = uv;
  vA = va;
  vB = vb;
  vC = vc;
  lpos = pos;
  lnor = nor;
  gl_Position = ak.viewProj * w;
}
)AKISGL";
inline const char* GBUF_FS = R"AKISGL(
void main(){
  vec4 base = vec4(vA.rgb, mBase.a);
  if(mEmit.w > 0.5){ base.rgb *= texture(baseTex, vuv).rgb; base.a *= texture(baseTex, vuv).a; }
  if(mode > 1.5){
    vec3 Vv = ak.camPos.w > 0.5 ? -normalize((ak.invViewProj*vec4(0,0,1,0)).xyz) : normalize(ak.camPos.xyz - wpos);
    float nvA = abs(dot(normalize(wnor), Vv));
    int facing = int(-mPar.y - 1.0 + 0.5);
    float ef = facing==1 ? pow(nvA, 2.5)*1.6 : (facing==2 ? ((1.0 - nvA) + 0.25)/0.6 : 1.0);
    out0 = mode < 2.5 ? vec4(vB.rgb*ef, 1.0) : vec4(base.rgb*clamp(mPar.w, 0.0, 1.0), 1.0);
    out1 = vec4(0.0); out2 = vec4(0.0); out3 = vec4(0.0);
    return;
  }
  if(base.a < 0.5) discard;
  vec3 n = normalize(wnor);
  vec3 V = ak.camPos.w > 0.5 ? -normalize((ak.invViewProj*vec4(0,0,1,0)).xyz) : normalize(ak.camPos.xyz - wpos);
  if(mode < 0.5){
    if(!gl_FrontFacing) n = -n;
  }
  vec3 emi = vB.rgb;
  if(mEmit.w > 1.5) emi *= texture(emitTex, vuv).rgb;   /* mEmit.w == 2: emisyon dokusu (tex_emit) */
  out0 = vec4(base.rgb, vA.a);
  out1 = vec4(n, mPar.z > 1.5 ? mPar.y : vB.a);
  out2 = vec4(emi, mode < 0.5 ? vC.x : mPar.w);
  out3 = vec4(wpos, 1.0);
}
)AKISGL";
inline const char* SHADOW_VS = R"AKISGL(
void main(){
  gl_Position = lightVP * (instModel() * vec4(pos,1.0));
}
)AKISGL";
inline const char* SHADOW_FS = R"AKISGL(
void main(){
  out0 = vec4(gl_FragCoord.z, 0.0, 0.0, 1.0);
}
)AKISGL";
inline const char* MEDIUM_BUILD = R"AKISGL(
void main(){
  ivec3 c = ivec3(gl_GlobalInvocationID);
  ivec3 dim = ivec3(ak.gDim.xyz);
  if(any(greaterThanEqual(c, dim))) return;
  vec3 P = ak.gOrigin.xyz + (vec3(c)+0.5)*ak.gOrigin.w;
  vec3 sS, sT, em; mediumAt(P, sS, sT, em);
  sT += texelFetch(liqTex, c, 0).rgb;
  imageStore(medOut, c, vec4(sT, 0.0));
}
)AKISGL";
inline const char* TRANS_BUILD = R"AKISGL(
void main(){
  ivec3 c = ivec3(gl_GlobalInvocationID);
  ivec3 dim = ivec3(ak.gDim.xyz)/2;
  if(any(greaterThanEqual(c, dim))) return;
  float vs = ak.gOrigin.w;
  vec3 P = ak.gOrigin.xyz + (vec3(c)+0.5)*vs*2.0;
  int li = lightIdx;
  vec3 L; vec3 Ei; float dist;
  lightIncident(li, P, L, Ei, dist);
  vec3 tau = vec3(0.0);
  float stepL = vs;
  float j = hash13(vec3(c))*stepL;
  float t = j;
  for(int i=0;i<512;i++){
    if(t > dist) break;
    vec3 u = gridUVW(P + L*t);
    if(!inside01(u)) break;
    tau += textureLod(medTex, u, 0.0).rgb * stepL;
    t += stepL;
  }
  imageStore(transOut, c, vec4(exp(-tau), 1.0));
}
)AKISGL";
inline const char* INJECT = R"AKISGL(
const vec3 FACE_DIR[6] = vec3[6](vec3(1,0,0), vec3(-1,0,0), vec3(0,1,0), vec3(0,-1,0), vec3(0,0,1), vec3(0,0,-1));
/* ön (normal yönü) ve arka yüz ışınımını altı eksen yüzüne dağıt; normalsiz (izotrop) vokselde hepsi eşit */
void storeRad(ivec3 c, vec3 rf, vec3 rb, float a, vec3 nrm){
  int dx = int(ak.gDim.x);
  float ln = length(nrm);
  vec3 N = ln > 1e-3 ? nrm/ln : vec3(0.0);
  for(int k=0;k<6;k++){
    vec3 r;
    if(ln > 1e-3){
      float d = dot(N, FACE_DIR[k]);
      /* yüzü normal ile hizalı taraf ön ışınımı, ters taraf arka ışınımı taşır; yan yüzler ikisinin karışımı */
      r = d > 0.0 ? mix(0.5*(rf + rb), rf, d) : mix(0.5*(rf + rb), rb, -d);
    } else r = 0.5*(rf + rb);
    imageStore(radOut, c + ivec3(k*dx, 0, 0), vec4(r*a*ak.gi.x, a));
  }
}
void main(){
  ivec3 c = ivec3(gl_GlobalInvocationID);
  ivec3 dim = ivec3(ak.gDim.xyz);
  if(any(greaterThanEqual(c, dim))) return;
  float vs = ak.gOrigin.w;
  vec3 P = ak.gOrigin.xyz + (vec3(c)+0.5)*vs;
  vec4 alb = texelFetch(albTex, c, 0);
  vec4 nr = texelFetch(norTex, c, 0);
  vec3 emi = texelFetch(emiTex, c, 0).rgb;
  int nL = int(ak.counts.x);
  int dx = dim.x;
  if(alb.a > 0.0){
    float ln = length(nr.xyz);
    bool two = ln > 0.2;
    vec3 N = two ? nr.xyz/ln : vec3(0.0);
    vec3 Ef = vec3(0.0), Eb = vec3(0.0);
    for(int i=0;i<16;i++){
      if(i>=nL) break;
      if(ak.Lext[i].y < 0.5) continue;
      vec3 L, Ei; float dist;
      if(!lightIncident(i, P, L, Ei, dist)) continue;
      if(two){
        float nl = dot(N, L);
        vec3 Ns = nl >= 0.0 ? N : -N;   /* ışığa bakan yüz */
        float v = shadowVis(i, P + Ns*vs*0.6 + L*vs*0.6, Ns, 0.5, 0);
        vec3 e = Ei*abs(nl)*v*fogTrans(i, P + Ns*vs)*ak.Lext[i].z;
        if(nl >= 0.0) Ef += e; else Eb += e;
      } else {
        float v = shadowVis(i, P + L*vs*1.2, L, 0.5, 0);
        vec3 e = Ei*0.5*v*fogTrans(i, P + L*vs)*ak.Lext[i].z;
        Ef += e; Eb += e;
      }
    }
    vec3 rf = emi + alb.rgb*INV_PI*Ef;
    vec3 rb = emi + alb.rgb*INV_PI*Eb;
    imageStore(directOut, c, vec4(rf, alb.a));
    imageStore(directOut, c + ivec3(dx, 0, 0), vec4(rb, alb.a));
    storeRad(c, rf, rb, alb.a, two ? N*min(ln*1.2, 1.0) : vec3(0.0));
  } else {
    vec3 sS, sT, em; mediumAt(P, sS, sT, em);
    vec3 liq = texelFetch(liqTex, c, 0).rgb;
    sT += liq;
    float st = (sT.r+sT.g+sT.b)/3.0;
    if(st < 1e-5){
      imageStore(directOut, c, vec4(0.0)); imageStore(directOut, c + ivec3(dx,0,0), vec4(0.0));
      storeRad(c, vec3(0.0), vec3(0.0), 0.0, vec3(0.0)); return;
    }
    vec3 src = em;
    for(int i=0;i<16;i++){
      if(i>=nL) break;
      if(maxc(sS) <= 0.0) break;
      if(ak.Lext[i].y < 0.5) continue;
      vec3 L, Ei; float dist;
      if(!lightIncident(i, P, L, Ei, dist)) continue;
      float v = shadowVis(i, P, L, 0.5, 0);
      src += sS*Ei*v*fogTrans(i, P)*(1.0/(4.0*PI));
    }
    float a = 1.0 - exp(-st*vs);
    imageStore(directOut, c, vec4(src, 0.0)); imageStore(directOut, c + ivec3(dx,0,0), vec4(src, 0.0));
    storeRad(c, src/st, src/st, a, vec3(0.0));
  }
}
)AKISGL";
inline const char* MIP = R"AKISGL(
/* anizotropik mip: her yön bölümü için çocuklar o eksende önden-arkaya birleştirilir
   (+X yüzüne bakan gözlemci +X tarafındadır: x=1 çocuğu öndedir) */
void main(){
  ivec3 c = ivec3(gl_GlobalInvocationID);
  ivec3 dd = imageSize(dstImg);
  if(any(greaterThanEqual(c, dd))) return;
  ivec3 sd = textureSize(srcTex, 0);
  int wd = dd.x/6, ws = sd.x/6;
  int k = c.x / wd; int lx = c.x - k*wd;
  int ax = k >> 1; bool pos = (k & 1) == 0;
  vec4 acc = vec4(0.0); float n = 0.0;
  for(int j=0;j<2;j++) for(int i=0;i<2;i++){
    ivec3 qn, qf;   /* ön ve arka çocuk */
    ivec3 base = ivec3(lx*2, c.y*2, c.z*2);
    ivec3 o = ax == 0 ? ivec3(0, i, j) : (ax == 1 ? ivec3(i, 0, j) : ivec3(i, j, 0));
    ivec3 e = ax == 0 ? ivec3(1,0,0) : (ax == 1 ? ivec3(0,1,0) : ivec3(0,0,1));
    qn = base + o + (pos ? e : ivec3(0)); qf = base + o + (pos ? ivec3(0) : e);
    bool vn = qn.x < ws && qn.y < sd.y && qn.z < sd.z;
    bool vf = qf.x < ws && qf.y < sd.y && qf.z < sd.z;
    vec4 a = vn ? texelFetch(srcTex, ivec3(qn.x + k*ws, qn.y, qn.z), 0) : vec4(0.0);
    vec4 b = vf ? texelFetch(srcTex, ivec3(qf.x + k*ws, qf.y, qf.z), 0) : vec4(0.0);
    if(vn || vf){ acc += a + (1.0 - a.a)*b; n += 1.0; }
  }
  imageStore(dstImg, c, acc/max(n, 1.0));
}
)AKISGL";
inline const char* BOUNCE = R"AKISGL(
const vec3 FACE_DIR[6] = vec3[6](vec3(1,0,0), vec3(-1,0,0), vec3(0,1,0), vec3(0,-1,0), vec3(0,0,1), vec3(0,0,-1));
/* ön (normal yönü) ve arka yüz ışınımını altı eksen yüzüne dağıt; normalsiz (izotrop) vokselde hepsi eşit */
void storeRad(ivec3 c, vec3 rf, vec3 rb, float a, vec3 nrm){
  int dx = int(ak.gDim.x);
  float ln = length(nrm);
  vec3 N = ln > 1e-3 ? nrm/ln : vec3(0.0);
  for(int k=0;k<6;k++){
    vec3 r;
    if(ln > 1e-3){
      float d = dot(N, FACE_DIR[k]);
      /* yüzü normal ile hizalı taraf ön ışınımı, ters taraf arka ışınımı taşır; yan yüzler ikisinin karışımı */
      r = d > 0.0 ? mix(0.5*(rf + rb), rf, d) : mix(0.5*(rf + rb), rb, -d);
    } else r = 0.5*(rf + rb);
    imageStore(radOut, c + ivec3(k*dx, 0, 0), vec4(r*a*ak.gi.x, a));
  }
}
void main(){
  ivec3 c = ivec3(gl_GlobalInvocationID);
  ivec3 dim = ivec3(ak.gDim.xyz);
  if(any(greaterThanEqual(c, dim))) return;
  float vs = ak.gOrigin.w;
  int dx = dim.x;
  vec3 P = ak.gOrigin.xyz + (vec3(c)+0.5)*vs;
  vec4 df = texelFetch(directTex, c, 0), db = texelFetch(directTex, c + ivec3(dx, 0, 0), 0);
  vec4 alb = texelFetch(albTex, c, 0);
  if(alb.a > 0.0){
    vec4 nr = texelFetch(norTex, c, 0);
    float ln = length(nr.xyz);
    vec3 Ef, Eb;
    vec3 N = ln > 0.2 ? nr.xyz/ln : vec3(0.0);
    float rot = hash13(vec3(c))*6.28;
    if(ln > 0.2){
      Ef = diffuseCones(P + N*vs*0.5, N, rot, vs*1.2).rgb;
      Eb = diffuseCones(P - N*vs*0.5, -N, rot, vs*1.2).rgb;
    } else {
      Ef = sphereCones(P, vs*1.5)*PI; Eb = Ef;
    }
    float k = INV_PI;
    vec3 rf = df.rgb + alb.rgb*k*Ef;
    vec3 rb = db.rgb + alb.rgb*k*Eb;
    storeRad(c, rf, rb, alb.a, ln > 0.2 ? N : vec3(0.0));
  } else {
    vec3 sS, sT, em; mediumAt(P, sS, sT, em);
    sT += texelFetch(liqTex, c, 0).rgb;
    float st = (sT.r+sT.g+sT.b)/3.0;
    if(st < 1e-5){ storeRad(c, vec3(0.0), vec3(0.0), 0.0, vec3(0.0)); return; }
    vec3 src = df.rgb;
    if(maxc(sS) > 0.0) src += sS*sphereCones(P, vs*1.0);
    float a = 1.0 - exp(-st*vs);
    storeRad(c, src/st, src/st, a, vec3(0.0));
  }
}
)AKISGL";
inline const char* FOGAMB = R"AKISGL(
void main(){
  ivec3 c = ivec3(gl_GlobalInvocationID);
  ivec3 dim = ivec3(ak.gDim.xyz)/2;
  if(any(greaterThanEqual(c, dim))) return;
  float vs = ak.gOrigin.w;
  vec3 P = ak.gOrigin.xyz + (vec3(c)+0.5)*vs*2.0;
  if(texelFetch(albTex, c*2, 0).a > 0.0 && texelFetch(albTex, c*2+1, 0).a > 0.0){ imageStore(ambOut, c, vec4(0.0)); return; }
  imageStore(ambOut, c, vec4(sphereCones(P, vs*1.0), 1.0));
}
)AKISGL";
inline const char* LIGHT_PASS = R"AKISGL(
/* ekran uzayı ortam örtmesi: normal yarıküresinde noktalar, G-buffer derinliğiyle karşılaştırma */
float ssaoR(vec3 P, vec3 N, vec2 rj, float rad, int n);
float ssao(vec3 P, vec3 N, vec2 rj){
  if(ak.aoP.x <= 0.0) return 1.0;
  /* iki ölçek: sahne ölçeği (ayar) + kamera uzaklığına bağlı küçük ölçek (göz çukuru, burun kenarı, parmak arası) */
  float camD = length(P - ak.camPos.xyz);
  float aoL = ssaoR(P, N, rj, ak.aoP.y, int(ak.aoP.z));
  float aoS = ssaoR(P, N, rj.yx, clamp(0.015 + camD*0.015, 0.015, 0.12), 8);
  return mix(1.0, aoL*aoS, clamp(ak.aoP.x, 0.0, 1.0));
}
float ssaoR(vec3 P, vec3 N, vec2 rj, float rad, int n){
  mat3 B = basisFrom(N);
  float ca = cos(rj.x*6.2831853), sa = sin(rj.x*6.2831853);
  vec3 cam = ak.camPos.xyz;
  float occ = 0.0, wsum = 0.0;
  for(int i=0;i<16;i++){
    if(i >= n) break;
    vec2 d = diskPt(i, n);
    d = vec2(ca*d.x - sa*d.y, sa*d.x + ca*d.y);
    float h = sqrt(max(1.0 - dot(d, d), 0.0));
    float t = mix(0.15, 1.0, fract(rj.y + float(i)*0.618034));
    vec3 S = P + B*vec3(d, h)*rad*t;
    vec4 c = ak.viewProj*vec4(S, 1.0);
    if(c.w <= 0.0) continue;
    vec2 uv = c.xy/c.w*0.5 + 0.5;
    if(any(lessThan(uv, vec2(0.0))) || any(greaterThan(uv, vec2(1.0)))) continue;
    vec4 q = texelFetch(gP, ivec2(uv*ak.res.xy), 0);
    wsum += 1.0;
    if(q.w < 0.5) continue;
    float dq = length(q.xyz - cam), ds = length(S - cam);
    float dz = ds - dq;
    if(dz > 0.02*rad) occ += smoothstep(0.0, 1.0, 1.0 - clamp((dz - rad)/rad, 0.0, 1.0));
  }
  float ao = wsum > 0.0 ? 1.0 - occ/wsum : 1.0;
  return ao*ao;
}
/* Saç ışığı (G-buffer'da gN.w = -2, gN.xyz = tangent):
   yaygın  : Kajiya-Kay sin(T,L), hafif sargılı -> saç boyunca yumuşak gradyan
   ileri saçılım: arkadan gelen ışığın lif içinden geçip göze ulaşması (renk albedo^2 ile koyulaşır)
   parlama : pulların eğimiyle köke/uca kaydırılmış iki lob; birincil beyaz-dar, ikincil saç renginde-geniş */
void shadeHair(vec3 T, vec3 Nv, vec3 V, vec3 L, vec3 Ei, vec3 albedo, float rough, float v, inout vec3 diff, inout vec3 spec){
  float tl = dot(T, L);
  float sTL = sqrt(max(1.0 - tl*tl, 0.0));
  float kd = mix(sTL, 1.0, 0.2);
  float fw = max(dot(-L, V), 0.0);
  float tt = fw*fw*fw*sTL;
  diff += Ei*v*(albedo*(INV_PI*0.72)*kd + albedo*albedo*(INV_PI*0.7)*tt);
  vec3 H = normalize(L + V);
  float r4 = max(rough*rough*rough*rough, 1e-4);
  float e1 = clamp(2.0/r4 - 2.0, 4.0, 2000.0), e2 = max(e1*0.35, 2.0);
  vec3 T1 = normalize(T - Nv*0.10), T2 = normalize(T + Nv*0.18);
  float h1 = dot(T1, H), h2 = dot(T2, H);
  float s1 = pow(sqrt(max(1.0 - h1*h1, 0.0)), e1)*(e1 + 2.0)*(INV_PI*0.125);
  float s2 = pow(sqrt(max(1.0 - h2*h2, 0.0)), e2)*(e2 + 2.0)*(INV_PI*0.125);
  spec += Ei*v*sTL*(vec3(0.03)*s1 + albedo*(0.16*s2));
}
/* Kontakt gölgesi: pikselden ışığa doğru kısa ekran-uzayı yürüyüşü (göz kapağı, burun, kırışık gibi
   gölge haritasının çözemediği küçük ölçekli gölgeler). Kalınlık sınırı arka plandaki nesneleri eler. */
float contactShadow(vec3 P, vec3 N, vec3 L, float rnd){
  vec3 cam = ak.camPos.xyz;
  float camD = length(P - cam);
  float len = clamp(0.02 + camD*0.01, 0.02, 0.08);
  float thick = len*0.6;
  vec3 o = P + N*(camD*0.0015);
  for(int i = 0; i < 12; i++){
    float t = (float(i) + rnd)/12.0;
    vec3 S = o + L*(len*t);
    vec4 c = ak.viewProj*vec4(S, 1.0);
    if(c.w <= 0.0) break;
    vec2 uv = c.xy/c.w*0.5 + 0.5;
    if(any(lessThan(uv, vec2(0.0))) || any(greaterThan(uv, vec2(1.0)))) break;
    vec4 q = texelFetch(gP, ivec2(uv*ak.res.xy), 0);
    if(q.w < 0.5) continue;
    float dz = length(S - cam) - length(q.xyz - cam);
    if(dz > camD*0.0008 && dz < thick) return smoothstep(0.0, 0.25, t);   /* yakındaki engel daha sert */
  }
  return 1.0;
}
vec3 viewDirAt(vec2 uv){
  vec4 a = ak.invViewProj*vec4(uv*2.0-1.0, -1.0, 1.0);
  vec4 b = ak.invViewProj*vec4(uv*2.0-1.0, 1.0, 1.0);
  return normalize(b.xyz/b.w - a.xyz/a.w);
}
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  if(px.x >= int(ak.res.x) || px.y >= int(ak.res.y)) return;
  vec4 g3 = texelFetch(gP, px, 0);
  vec2 uv = (vec2(px)+0.5)*ak.res.zw;
  int dbg = int(ak.frame.w);
  if(g3.w < 0.5){
    vec3 D = viewDirAt(uv);
    imageStore(colorOut, px, vec4(skyBG(D), 0.0));
    imageStore(specOut, px, vec4(0.0));
    imageStore(specW, px, vec4(0.0, 0.0, 0.0, 1.0));
    return;
  }
  vec4 g0 = texelFetch(gA, px, 0), g1 = texelFetch(gN, px, 0), g2 = texelFetch(gE, px, 0);
  vec3 P = g3.xyz, N = normalize(g1.xyz), albedo = g0.rgb;
  float rough = clamp(g0.a, 0.02, 1.0), metal = g1.w;
  vec3 V = ak.camPos.w > 0.5 ? -viewDirAt(uv) : normalize(ak.camPos.xyz - P);
  bool hairPx = metal < -1.5;
  float sssA = hairPx ? 0.0 : clamp(g3.w - 1.0, 0.0, 1.0);
  /* yüzey altı saçılım (deri): kanal başına sargılı yaygın terim; kırmızı derinin içinde daha uzağa gider */
  vec3 sssW = sssA*vec3(0.55, 0.22, 0.14);
  vec3 Th = N;
  if(hairPx){ N = normalize(V - Th*dot(V, Th) + vec3(0.0, 0.0, 1e-6)); metal = 0.0; }
  vec2 rj = sampleJitter(vec2(px));
  float spw = clamp(g2.w, 0.0, 4.0);
  vec3 diff = vec3(0.0), spec = vec3(0.0);
  int nL = int(ak.counts.x);
  for(int i=0;i<16;i++){
    if(i>=nL) break;
    vec3 L, Ei; float dist;
    if(!lightIncident(i, P, L, Ei, dist)) continue;
    if(hairPx){
      if(ak.Lpar[i].w <= 0.0) continue;
      vec3 Nl = normalize(L - Th*dot(L, Th) + vec3(0.0, 0.0, 1e-6));
      float vh = shadowVis(i, P, Nl, rj.x, 1);
      if(vh > 0.0) vh *= mix(1.0, contactShadow(P, Nl, L, rj.y), 0.5);
      vh *= luma(fogTrans(i, P + Nl*ak.gOrigin.w));
      shadeHair(Th, N, V, L, Ei*ak.Lpar[i].w, albedo, rough, vh, diff, spec);   /* saç BSDF'si parlak sınıfında (Cycles Chiang/Huang) */
      continue;
    }
    float nlS = dot(N, L);
    if(nlS <= -sssW.r) continue;
    float v = shadowVis(i, P, N, rj.x, 1);
    v *= luma(fogTrans(i, P + N*ak.gOrigin.w));
    if(v > 0.0) v *= contactShadow(P, N, L, rj.y);
    if(nlS > 0.0) shadeLight(i, P, N, V, albedo, rough, metal, v, rj.x, diff, spec);
    if(sssA > 0.0){
      vec3 dw = clamp((vec3(nlS) + sssW)/((1.0 + sssW)*(1.0 + sssW)), 0.0, 1.0);
      diff += Ei*v*albedo*(1.0 - metal)*INV_PI*(dw - vec3(max(nlS, 0.0)))*ak.Lext[i].z;
    }
  }
  spec *= spw;
  float vs = ak.gOrigin.w;
  vec3 f0 = mix(vec3(0.04), albedo, metal);
  float nv = max(dot(N,V), 1e-4);
  vec3 W = envBRDF(f0, rough, nv) * spw * (hairPx ? 0.15 : 1.0);
  vec4 gi = vec4(0.0);
  vec3 ind = vec3(0.0); vec3 sc = vec3(0.0);
  vec3 R = reflect(-V, N);
  /* ızgara dışı: örtmesiz gökyüzü ortam ışığı */
  vec3 indSky = albedo*(1.0-metal)*(1.0 - W)*skyColor(N, 6.0)*ak.skyVis.x;
  vec3 scSky = skyColor(R, rough*8.0)*ak.skyVis.y;
  vec3 gu = gridUVW(P);
  float edge = min(min(min(gu.x, 1.0-gu.x), min(gu.y, 1.0-gu.y)), min(gu.z, 1.0-gu.z));
  float fade = smoothstep(0.0, 0.1, edge);
  if(fade > 0.0){
    gi = diffuseCones(P + N*vs*1.0, N, rj.y*6.2831853, vs*(1.2 + 0.6*rj.x));
    vec3 indG = albedo*(1.0-metal)*(1.0 - W)*INV_PI*gi.rgb;
    float tanH = clamp(rough*rough*1.2, 0.02, 0.9);
    /* yatay (sıyırma) yansımalarda koniyi yüzeyin bir voksel üstüne çıktığı yerden başlat */
    float nr = max(dot(N, R), 0.02);
    vec3 scG = coneTrace(P + N*vs*1.0, R, tanH, ak.gi.y*2.0, vs*(1.0 + 1.0*rj.y) + min(vs*1.5/nr, vs*60.0), ak.skyVis.y).rgb;
    if(ak.gi.w == 1.0) scG = scSky;
    if(ak.gi.w == 2.0) indG = indSky;
    ind = mix(indSky, indG, fade);
    sc = mix(scSky, scG, fade);
    gi.a = mix(0.0, gi.a, fade);
  } else {
    ind = indSky;
    sc = scSky;
  }
  float aoF = ssao(P, N, rj);
  aoF = mix(aoF, 1.0, 0.5*sssA);
  ind *= ak.gi.x*aoF;
  sc *= ak.gi.z*mix(1.0, aoF, 0.6);
  vec3 col = g2.rgb + diff + spec + ind;
  if(dbg==1) col = albedo;
  else if(dbg==2) col = N*0.5+0.5;
  else if(dbg==3) col = diff + spec;
  else if(dbg==4) col = ind + sc*W;
  else if(dbg==5) col = vec3((1.0 - gi.a/PI)*aoF);
  if(dbg>0) sc = vec3(0.0);
  imageStore(colorOut, px, vec4(col, 1.0));
  imageStore(specOut, px, vec4(sc, 1.0));
  imageStore(specW, px, vec4(W, rough));
}
)AKISGL";
inline const char* REFLECT_PASS = R"AKISGL(
vec3 projUV(vec3 p){ vec4 c = ak.viewProj*vec4(p,1.0); return vec3(c.xy/c.w*0.5+0.5, c.w); }
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  if(px.x >= int(ak.res.x) || px.y >= int(ak.res.y)) return;
  vec4 base = texelFetch(colorIn, px, 0);
  vec4 sw = texelFetch(specWTex, px, 0);
  vec3 sc = texelFetch(specTex, px, 0).rgb;
  vec4 g3 = texelFetch(gP, px, 0);
  if(g3.w < 0.5 || int(ak.frame.w) > 0){ imageStore(colorOut, px, base); return; }
  vec3 refl = sc;
  float rough = sw.w;
  if(ak.misc.y > 0.5 && rough < 0.45 && texelFetch(gN, px, 0).w > -1.5){
    vec3 P = g3.xyz; vec3 N = normalize(texelFetch(gN, px, 0).xyz);
    vec3 V = normalize(ak.camPos.xyz - P);
    if(ak.camPos.w > 0.5){ vec4 d = ak.invViewProj*vec4(0,0,1,0); V = -normalize(d.xyz); }
    vec3 R = reflect(-V, N);
    float camD = length(ak.camPos.xyz - P);
    float stepL = max(camD*0.012, 0.02);
    float j = sampleJitter(vec2(px)).x;
    vec3 p = P + N*0.01 + R*stepL*(0.5+j);
    float hit = 0.0; vec2 huv = vec2(0.0);
    for(int i=0;i<64;i++){
      vec3 s = projUV(p);
      if(s.z <= 0.0 || any(lessThan(s.xy,vec2(0.0))) || any(greaterThan(s.xy,vec2(1.0)))) break;
      vec4 q = textureLod(gPs, s.xy, 0.0);
      if(q.w > 0.5){
        float dRay = length(p - ak.camPos.xyz), dScene = length(q.xyz - ak.camPos.xyz);
        if(dRay > dScene && dRay - dScene < stepL*2.5){
          vec3 a = p - R*stepL, b = p;
          for(int k=0;k<5;k++){ vec3 m=(a+b)*0.5; vec3 sm=projUV(m); vec4 qm=textureLod(gPs, sm.xy, 0.0);
            if(length(m-ak.camPos.xyz) > length(qm.xyz-ak.camPos.xyz)) b=m; else a=m; }
          huv = projUV(b).xy; hit = 1.0; break;
        }
      }
      p += R*stepL; stepL *= 1.06;
    }
    if(hit > 0.5){
      vec2 e = smoothstep(0.0, 0.08, huv) * smoothstep(0.0, 0.08, 1.0-huv);
      float conf = e.x*e.y * (1.0 - smoothstep(0.25, 0.45, rough));
      vec3 ssr = textureLod(colorS, huv, rough*4.0).rgb;
      refl = mix(sc, ssr, conf);
    }
  }
  imageStore(colorOut, px, vec4(base.rgb + refl*sw.rgb, base.a));
}
)AKISGL";
inline const char* LIQUID_PASS = R"AKISGL(
vec3 projUV(vec3 p){ vec4 c = ak.viewProj*vec4(p,1.0); return vec3(c.xy/c.w*0.5+0.5, c.w); }
vec3 thinLayer(vec3 P, vec3 N, vec3 V, vec3 tint, float rough, float transp, vec3 emit, int facing, vec3 bg, float rnd){
  float nvA = abs(dot(N, V));
  vec3 Nf = dot(N, V) < 0.0 ? -N : N;
  vec3 refl = vec3(0.0);
  bool glassy = rough < 0.35;   /* cam/kornea gibi: saydam kısmın üstünde de Fresnel yansıması vardır */
  if(transp < 0.98 || glassy){
    vec3 R = reflect(-V, Nf);
    if(inside01(gridUVW(P))) refl = coneTrace(P + Nf*ak.gOrigin.w*0.5, R, clamp(rough*rough*1.2, 0.02, 0.9), ak.gi.y*2.0, ak.gOrigin.w, ak.skyVis.y).rgb;
    else refl = skyColor(R, rough*8.0);
    vec3 sp = vec3(0.0), dm = vec3(0.0);
    int nLt = int(ak.counts.x);
    for(int i=0;i<16;i++){ if(i>=nLt) break; shadeLight(i, P, Nf, V, vec3(1.0), max(rough, 0.05), 1.0, -1.0, rnd, dm, sp); }
    refl = refl*ak.gi.z + sp;
  }
  float ef = facing==1 ? pow(nvA, 2.5)*1.6 : (facing==2 ? ((1.0 - nvA) + 0.25)/0.6 : 1.0);
  float Fd = glassy ? 0.04 + 0.96*pow(1.0 - nvA, 5.0) : 0.0;
  return (bg*tint*transp)*(1.0 - Fd*transp) + refl*(tint*(1.0 - transp) + vec3(Fd*transp)) + emit*ef;
}
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  if(px.x >= int(ak.res.x) || px.y >= int(ak.res.y)) return;
  vec4 base = texelFetch(colorIn, px, 0);
  vec4 lf = texelFetch(lP, px, 0);
  vec4 g3 = texelFetch(gP, px, 0);
  vec3 cam = ak.camPos.xyz;
  float dOpaque = g3.w > 0.5 ? length(g3.xyz - cam) : 1e9;
  if(lf.w < 0.5 || length(lf.xyz - cam) > dOpaque){ imageStore(colorOut, px, base); return; }
  vec3 Pf = lf.xyz;
  vec4 ln = texelFetch(lN, px, 0);
  vec4 lm = vec4(texelFetch(lA, px, 0).rgb, texelFetch(lE, px, 0).w);
  vec4 lb = texelFetch(lB, px, 0);
  vec3 N = normalize(ln.xyz);
  float rough = clamp(texelFetch(lA, px, 0).w, 0.0, 1.0);
  float ior = max(lm.w, 1.0001);
  vec3 V = normalize(cam - Pf);
  if(ak.camPos.w > 0.5){ vec4 d = ak.invViewProj*vec4(0,0,1,0); V = -normalize(d.xyz); }
  vec3 lemit = texelFetch(lE, px, 0).rgb;
  if(ln.w < -0.5){
    /* ince yüzey (cam, fener camı, ışık hüzmesi): iki katman — önce arka yüz, sonra ön yüz */
    vec2 rj = sampleJitter(vec2(px));
    vec3 bg = base.rgb;
    vec4 bpos = texelFetch(lB, px, 0);
    vec4 bnr = texelFetch(lBN, px, 0);
    float dB = length(bpos.xyz - cam);
    if(bpos.w > 0.5 && bnr.w < -0.5 && dB > length(Pf - cam) + 0.01 && dB < dOpaque){
      vec4 bA = texelFetch(lBA, px, 0); vec4 bE = texelFetch(lBE, px, 0);
      vec3 Nb = normalize(bnr.xyz);
      bg = thinLayer(bpos.xyz, Nb, normalize(cam - bpos.xyz), bA.rgb, bA.w, clamp(bE.w, 0.0, 1.0), bE.rgb,
                     int(-bnr.w - 1.0 + 0.5), bg, rj.y);
    }
    vec3 col;
    if(ak.misc.z > -1.0 && oitOn > 0.5){
      /* tüm katmanlar: geçirgenlik çarpımı + emisyon toplamı; yansıma en yakın iki katmandan */
      vec3 Toit = texelFetch(oitT, px, 0).rgb;
      vec3 Eoit = texelFetch(oitE, px, 0).rgb;
      float tf = clamp(lm.w, 0.0, 1.0);
      vec3 reflF = thinLayer(Pf, N, V, lm.rgb, rough, tf, vec3(0.0), 0, vec3(0.0), rj.x);
      vec3 reflB = vec3(0.0);
      if(bpos.w > 0.5 && bnr.w < -0.5 && dB > length(Pf - cam) + 0.01 && dB < dOpaque){
        vec4 bA = texelFetch(lBA, px, 0); vec4 bE = texelFetch(lBE, px, 0);
        reflB = thinLayer(bpos.xyz, normalize(bnr.xyz), normalize(cam - bpos.xyz), bA.rgb, bA.w, clamp(bE.w, 0.0, 1.0), vec3(0.0), 0, vec3(0.0), rj.y);
      }
      col = base.rgb*Toit + reflF + reflB*tf + Eoit;
    } else {
      col = thinLayer(Pf, N, V, lm.rgb, rough, clamp(lm.w, 0.0, 1.0), lemit, int(-ln.w - 1.0 + 0.5), bg, rj.x);
    }
    imageStore(colorOut, px, vec4(col, base.a));
    return;
  }
  bool inside = dot(N,V) < 0.0;
  if(inside) N = -N;
  float nv = max(dot(N,V), 1e-4);
  float th;
  float dFront = length(Pf - cam);
  if(lb.w > 0.5 && length(lb.xyz - cam) > dFront) th = min(length(lb.xyz - cam), dOpaque) - dFront;
  else th = min(dOpaque - dFront, 0.05);
  th = max(th, 0.0);
  vec3 T = refract(-V, N, inside ? ior : 1.0/ior);
  vec3 refr;
  vec2 rj = sampleJitter(vec2(px));
  vec3 liqC = clamp(lm.rgb, vec3(0.001), vec3(1.0));
  vec3 sigA = -log(liqC) * ak.misc.x;
  if(dot(T,T) < 1e-4){ refr = vec3(0.0); }
  else {
    /* 1) giriş -> çıkış noktası (arka yüz derinliği ile) */
    vec3 Pe = Pf + T*max(th, 0.001);
    vec3 T2 = T;
    float travel = th;
    vec3 se = projUV(Pe);
    /* sıvının içinde opak bir cisim varsa (göz küresi, sudaki taş) ikinci arayüz kullanılmaz: ışın opak yüzeye gider */
    bool opaqueInside = lb.w > 0.5 && dOpaque < length(lb.xyz - cam) - 1e-4;
    if(!inside && !opaqueInside && lb.w > 0.5 && se.z > 0.0 && all(greaterThan(se.xy, vec2(0.0))) && all(lessThan(se.xy, vec2(1.0)))){
      ivec2 bp = ivec2(se.xy*ak.res.xy);
      vec4 bpos = texelFetch(lB, bp, 0);
      vec3 bn = texelFetch(lBN, bp, 0).xyz;
      if(bpos.w > 0.5 && dot(bn,bn) > 0.1){
        /* çıkış noktasını arka yüz düzlemiyle kesiştir */
        vec3 nb = normalize(bn);
        float den = dot(T, nb);
        if(den > 1e-3){
          float tt = dot(bpos.xyz - Pf, nb)/den;
          if(tt > 0.0 && tt < th*3.0 + 0.5){ Pe = Pf + T*tt; travel = tt; }
        }
        vec3 t2 = refract(T, -nb, ior);
        T2 = dot(t2,t2) < 1e-4 ? reflect(T, -nb) : t2;
      }
    }
    /* 2) çıkıştan sonra ekran uzayında opak sahneye izle */
    vec3 hitC = vec3(-1.0);
    float stepL = max(length(Pe - cam)*0.01, 0.01);
    vec3 p = Pe + T2*stepL*(0.3 + 0.7*rj.x);
    if(opaqueInside){
      /* opak yüzey hemen arkada: kırılmış yönle çok kısa adımlarla, giriş noktasından başla */
      stepL = max(th*0.15, 1e-4);
      p = Pf + T*stepL*(0.5 + 0.5*rj.x);
      T2 = T;
    }
    for(int i=0;i<40;i++){
      vec3 sp = projUV(p);
      if(sp.z <= 0.0 || any(lessThan(sp.xy,vec2(0.0))) || any(greaterThan(sp.xy,vec2(1.0)))) break;
      vec4 q = textureLod(gPs, sp.xy, 0.0);
      if(q.w > 0.5){
        float dr = length(p - cam), ds = length(q.xyz - cam);
        if(dr > ds && dr - ds < stepL*4.0){
          float blur = rough*rough*0.02;
          vec2 o = (rj - 0.5)*blur;
          hitC = textureLod(colorS, sp.xy + o, 0.0).rgb;
          break;
        }
      }
      p += T2*stepL; stepL *= 1.08;
    }
    if(hitC.x < 0.0){
      if(inside01(gridUVW(Pe))) hitC = coneTrace(Pe, T2, clamp(rough*0.5+0.05, 0.05, 0.9), ak.gi.y*2.0, ak.gOrigin.w, ak.skyVis.y).rgb;
      else hitC = skyColor(T2, rough*6.0)*ak.skyVis.y;
    }
    refr = hitC * exp(-sigA * travel);
  }
  float f0s = pow((ior-1.0)/(ior+1.0), 2.0);
  vec3 f0 = vec3(f0s);
  vec3 W = envBRDF(f0, rough, nv);
  vec3 F = F_schlick(f0, nv);
  vec3 R = reflect(-V, N);
  vec3 refl;
  if(inside01(gridUVW(Pf))) refl = coneTrace(Pf + N*ak.gOrigin.w*0.5, R, clamp(rough*rough*1.2,0.02,0.9), ak.gi.y*2.0, ak.gOrigin.w, ak.skyVis.y).rgb;
  else refl = skyColor(R, rough*8.0)*ak.skyVis.y;
  if(ak.misc.y > 0.5 && rough < 0.4){
    float stepL = max(dFront*0.015, 0.02);
    vec3 p = Pf + R*stepL*(0.5+rj.x);
    for(int i=0;i<48;i++){
      vec3 s = projUV(p);
      if(s.z <= 0.0 || any(lessThan(s.xy,vec2(0.0))) || any(greaterThan(s.xy,vec2(1.0)))) break;
      vec4 q = textureLod(gPs, s.xy, 0.0);
      if(q.w > 0.5){
        float dr = length(p - cam), ds = length(q.xyz - cam);
        if(dr > ds && dr - ds < stepL*3.0){
          vec2 e = smoothstep(0.0,0.08,s.xy)*smoothstep(0.0,0.08,1.0-s.xy);
          refl = mix(refl, textureLod(colorS, s.xy, 0.0).rgb, e.x*e.y);
          break;
        }
      }
      p += R*stepL; stepL *= 1.07;
    }
  }
  refl *= ak.gi.z;
  vec3 spec = vec3(0.0), dummy = vec3(0.0);
  int nL = int(ak.counts.x);
  for(int i=0;i<16;i++){ if(i>=nL) break; shadeLight(i, Pf, N, V, vec3(0.0), max(rough,0.03), 0.0, -1.0, rj.y, dummy, spec); }
  vec3 col = refr*(1.0 - F) + refl*W + spec + lemit;
  imageStore(colorOut, px, vec4(col, 1.0));
}
)AKISGL";
inline const char* FOG_PASS = R"AKISGL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  if(px.x >= int(ak.res.x) || px.y >= int(ak.res.y)) return;
  vec4 base = texelFetch(colorIn, px, 0);
  vec2 uv = (vec2(px)+0.5)*ak.res.zw;
  vec4 a4 = ak.invViewProj*vec4(uv*2.0-1.0, -1.0, 1.0);
  vec4 b4 = ak.invViewProj*vec4(uv*2.0-1.0, 1.0, 1.0);
  vec3 ro = a4.xyz/a4.w; vec3 rb = b4.xyz/b4.w;
  vec3 rd = normalize(rb - ro);
  if(ak.camPos.w < 0.5) ro = ak.camPos.xyz;
  float tMax = ak.misc.w;
  vec4 g3 = texelFetch(gP, px, 0);
  if(g3.w > 0.5) tMax = min(tMax, dot(g3.xyz - ro, rd));
  vec4 lf = texelFetch(lP, px, 0);
  bool thinL = texelFetch(lN, px, 0).w < -0.5;
  if(lf.w > 0.5 && !thinL) tMax = min(tMax, dot(lf.xyz - ro, rd));
  int steps = int(ak.fogNoise.w);
  if(ak.counts.w < 0.5 && ak.counts.y < 0.5 && ak.skyParam.w <= 0.0) steps = 0;
  float j = sampleJitter(vec2(px)).x;
  vec3 Tr = vec3(1.0), Ls = vec3(0.0);
  float g = ak.fog.w;
  int nL = int(ak.counts.x);
  float dt = tMax/float(max(steps,1));
  /* adımları kameraya yakın yoğunlaştır */
  float tPrev = 0.0;
  for(int s=0;s<128;s++){
    if(s>=steps) break;
    float f1 = (float(s)+j)/float(steps);
    float t = tMax * f1*f1;
    float f2 = (float(s)+1.0)/float(steps);
    float tn = tMax*f2*f2;
    float ds = tn - tPrev; tPrev = tn;
    vec3 p = ro + rd*t;
    vec3 sS, sT, em; mediumAt(p, sS, sT, em);
    if(maxc(sT) < 1e-6) continue;
    vec3 S = em;
    for(int i=0;i<16;i++){
      if(i>=nL) break;
      vec3 L, Ei; float dist;
      if(!lightIncident(i, p, L, Ei, dist)) continue;
      float v = shadowVis(i, p, L, fract(j*13.7+float(s)*0.618), 0);
      if(v <= 0.0) continue;
      S += sS*Ei*v*fogTrans(i, p)*phaseHG(dot(rd, L), g);
    }
    vec3 u = gridUVW(p);
    if(inside01(u)) S += sS*textureLod(fogAmb, u, 0.0).rgb;
    else S += sS*skyColor(vec3(0,0,1), 8.0)*0.5*ak.skyVis.z;
    vec3 ex = exp(-sT*ds);
    Ls += Tr*(S - S*ex)/max(sT, vec3(1e-6));
    Tr *= ex;
    if(maxc(Tr) < 0.003) break;
  }
  float alpha = base.a;
  if(alpha < 0.5) alpha = 1.0 - luma(Tr);
  vec3 outc = base.rgb*Tr + Ls;
  if(ak.dfog.w > 0.0 && (g3.w > 0.5 || (lf.w > 0.5 && !thinL))){
    float ff = 1.0 - exp(-tMax*ak.dfog.w);
    outc = mix(outc, ak.dfog.rgb, ff);
  }
  imageStore(colorOut, px, vec4(outc, alpha));
}
)AKISGL";
inline const char* ACCUM = R"AKISGL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  if(px.x >= int(ak.res.x) || px.y >= int(ak.res.y)) return;
  vec4 c = texelFetch(colorIn, px, 0);
  if(ak.misc.z < 0.5) c.a = 1.0;
  c = max(c, vec4(0.0));
  c.rgb = min(c.rgb, vec3(64.0));  /* ateş böceği (firefly) kırpma */
  if(ak.frame.x < 0.5) imageStore(accumImg, px, c);
  else imageStore(accumImg, px, imageLoad(accumImg, px) + c);
}
)AKISGL";
inline const char* RESOLVE = R"AKISGL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  if(px.x >= int(ak.res.x) || px.y >= int(ak.res.y)) return;
  vec4 c = texelFetch(accumTex, px, 0) / max(ak.frame.y, 1.0);
  if(bloomOn > 0.5){
    vec3 b = textureLod(bloomTex, (vec2(px)+0.5)*ak.res.zw, 0.0).rgb;
    c.rgb = mix(c.rgb, b, bloomAmt);
  }
  imageStore(outImg, px, c);
}
)AKISGL";
inline const char* BLOOM_DOWN = R"AKISGL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 dd = imageSize(dstImg);
  if(px.x >= dd.x || px.y >= dd.y) return;
  vec2 ts = 1.0/vec2(textureSize(srcTex,0));
  vec2 uv = (vec2(px)+0.5)/vec2(dd);
  vec3 c = textureLod(srcTex, uv, 0.0).rgb*0.5;
  c += textureLod(srcTex, uv+ts*vec2(-1,-1), 0.0).rgb*0.125;
  c += textureLod(srcTex, uv+ts*vec2( 1,-1), 0.0).rgb*0.125;
  c += textureLod(srcTex, uv+ts*vec2(-1, 1), 0.0).rgb*0.125;
  c += textureLod(srcTex, uv+ts*vec2( 1, 1), 0.0).rgb*0.125;
  if(divide > 0.5) c /= max(ak.frame.y, 1.0);
  imageStore(dstImg, px, vec4(min(c, vec3(256.0)), 1.0));
}
)AKISGL";
inline const char* BLOOM_UP = R"AKISGL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 dd = imageSize(dstImg);
  if(px.x >= dd.x || px.y >= dd.y) return;
  vec2 ts = 1.0/vec2(textureSize(srcTex,0));
  vec2 uv = (vec2(px)+0.5)/vec2(dd);
  vec3 c = vec3(0.0);
  c += textureLod(srcTex, uv+ts*vec2(-1,-1), 0.0).rgb;
  c += textureLod(srcTex, uv+ts*vec2( 0,-1), 0.0).rgb*2.0;
  c += textureLod(srcTex, uv+ts*vec2( 1,-1), 0.0).rgb;
  c += textureLod(srcTex, uv+ts*vec2(-1, 0), 0.0).rgb*2.0;
  c += textureLod(srcTex, uv, 0.0).rgb*4.0;
  c += textureLod(srcTex, uv+ts*vec2( 1, 0), 0.0).rgb*2.0;
  c += textureLod(srcTex, uv+ts*vec2(-1, 1), 0.0).rgb;
  c += textureLod(srcTex, uv+ts*vec2( 0, 1), 0.0).rgb*2.0;
  c += textureLod(srcTex, uv+ts*vec2( 1, 1), 0.0).rgb;
  c /= 16.0;
  vec3 cur = imageLoad(dstImg, px).rgb;
  imageStore(dstImg, px, vec4(mix(cur, c, radiusMix), 1.0));
}
)AKISGL";
inline const char* VOXVIS = R"AKISGL(
/* hata ayıklama: voksel ızgarasını doğrudan göster */
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  if(px.x >= int(ak.res.x) || px.y >= int(ak.res.y)) return;
  vec2 uv = (vec2(px)+0.5)*ak.res.zw;
  vec4 a4 = ak.invViewProj*vec4(uv*2.0-1.0, -1.0, 1.0);
  vec4 b4 = ak.invViewProj*vec4(uv*2.0-1.0, 1.0, 1.0);
  vec3 ro = a4.xyz/a4.w; vec3 rd = normalize(b4.xyz/b4.w - ro);
  vec3 bmin = ak.gOrigin.xyz, bmax = ak.gOrigin.xyz + ak.gOrigin.w*ak.gDim.xyz;
  vec3 t0 = (bmin-ro)/rd, t1 = (bmax-ro)/rd;
  vec3 tn = min(t0,t1), tf = max(t0,t1);
  float tN = max(max(tn.x,tn.y),max(tn.z,0.0)), tF = min(tf.x,min(tf.y,tf.z));
  vec4 acc = vec4(0.0);
  float vs = ak.gOrigin.w;
  for(float t=tN; t<tF && acc.a<0.98; t+=vs*0.5){
    vec3 uu = gridUVW(ro+rd*t);
    float ux = clamp(uu.x, 0.0, 1.0);
    vec3 w = rd*rd;
    vec4 s = w.x*textureLod(rad0, vec3((ux + (rd.x < 0.0 ? 0.0 : 1.0))/6.0, uu.yz), 0.0)
           + w.y*textureLod(rad0, vec3((ux + (rd.y < 0.0 ? 2.0 : 3.0))/6.0, uu.yz), 0.0)
           + w.z*textureLod(rad0, vec3((ux + (rd.z < 0.0 ? 4.0 : 5.0))/6.0, uu.yz), 0.0);
    acc += (1.0-acc.a)*s;
  }
  imageStore(colorOut, px, vec4(acc.rgb + (1.0-acc.a)*vec3(0.02), 1.0));
}
)AKISGL";
inline const char* SKYBG_DEFAULT = R"AKISGL(
vec3 skyBG(vec3 D){ return skyColor(D, 0.0); }
)AKISGL";
inline const char* WORLD_BAKE = R"AKISGL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 sz = imageSize(envOut);
  if(px.x >= sz.x || px.y >= sz.y) return;
  vec2 uv = (vec2(px) + 0.5)/vec2(sz);
  float phi = (0.5 - uv.x)*2.0*PI;
  float th = (uv.y - 0.5)*PI;
  vec3 D = vec3(cos(th)*cos(phi), cos(th)*sin(phi), sin(th));
  imageStore(envOut, px, vec4(min(skyEval(D, 0.0), vec3(6.0e4)), 1.0));   /* aydınlatma dalı */
}
)AKISGL";
inline const char* ENV_PACK = R"AKISGL(
/* alt yarı: bulanık (ortam ışığı / pürüzlü yansıma), üst yarı: keskin */
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 sz = imageSize(atlas);
  int H = sz.y/2;
  if(px.x >= sz.x || px.y >= sz.y) return;
  if(px.y >= H){ imageStore(atlas, px, texelFetch(sharp, ivec2(px.x, px.y - H), 0)); return; }
  vec2 uv = (vec2(px) + 0.5)/vec2(sz.x, H);
  vec3 acc = vec3(0.0); float w = 0.0;
  for(int j=-3;j<=3;j++) for(int i=-3;i<=3;i++){
    vec2 o = vec2(float(i)/float(sz.x)*24.0, float(j)/float(H)*24.0);
    float k = exp(-0.12*float(i*i + j*j));
    acc += textureLod(sharp, vec2(fract(uv.x + o.x), clamp(uv.y + o.y, 0.0, 1.0)), 0.0).rgb*k; w += k;
  }
  imageStore(atlas, px, vec4(acc/w, 1.0));
}
)AKISGL";
inline const char* VOX_VS = R"AKISGL(
void main(){
  mat4 Mw = instModel();
  vec4 w = Mw * vec4(pos,1.0);
  wpos = w.xyz;
  mat3 nm = transpose(inverse(mat3(Mw)));
  wnor = normalize(nm * nor);
  vuv = uv; vA = va; vB = vb; vC = vc; lpos = pos; lnor = nor;
  vec3 g = (w.xyz - ak.gOrigin.xyz)/(ak.gOrigin.w*ak.gDim.xyz)*2.0 - 1.0;
  int ax = int(mode2);
  vec3 q = ax == 0 ? g.yzx : (ax == 1 ? g.zxy : g.xyz);
  gl_Position = vec4(q.xy, q.z*0.5, 1.0);
}
)AKISGL";
inline const char* VOX_WRITE = R"AKISGL(
uint vq8(float x){ return uint(clamp(x, 0.0, 1.0)*255.0 + 0.5); }
uint vqe(float e){ return uint(clamp(log2(1.0 + max(e, 0.0))*25.0, 0.0, 255.0) + 0.5); }
void voxWrite(vec3 base, float rough, float metal, vec3 emit, vec3 n, bool liquid){
  ivec3 vc = ivec3(floor((wpos - ak.gOrigin.xyz)/ak.gOrigin.w));
  if(any(lessThan(vc, ivec3(0))) || any(greaterThanEqual(vc, ivec3(ak.gDim.xyz)))) return;
  if(liquid){
    imageAtomicAdd(vL0, vc, vq8(base.r) | (vq8(base.g) << 16));
    imageAtomicAdd(vL1, vc, vq8(base.b) | (1u << 16));
    return;
  }
  vec3 alb = clamp(base*(1.0 - metal) + 0.5*base*metal, 0.0, 0.95);
  vec3 nn = n*0.5 + 0.5;
  imageAtomicAdd(vT0, vc, vq8(alb.r) | (vq8(alb.g) << 16));
  imageAtomicAdd(vT1, vc, vq8(alb.b) | (1u << 16));
  imageAtomicAdd(vT2, vc, vq8(nn.x) | (vq8(nn.y) << 16));
  imageAtomicAdd(vT3, vc, vq8(nn.z) | (vq8(rough) << 16));
  imageAtomicAdd(vT4, vc, vq8(metal) | (vqe(emit.r) << 16));
  imageAtomicAdd(vT5, vc, vqe(emit.g) | (vqe(emit.b) << 16));
}
)AKISGL";
inline const char* VOX_FS_BASIC = R"AKISGL(
void main(){
  /* derlenmiş malzemelerde voksel rengi = malzeme ortalaması (uniform); diğerlerinde köşe dizisi */
  if(useUni > 0.5) voxWrite(mBase.rgb, mPar.x, mPar.y, mEmit.rgb, normalize(wnor), mode > 0.5);
  else voxWrite(vA.rgb, vA.a, vB.a, vB.rgb, normalize(wnor), mode > 0.5);
  out0 = vec4(0.0);
}
)AKISGL";
inline const char* VOX_RESOLVE = R"AKISGL(
float vdq(uint v){ return float(v)/255.0; }
float vde(uint v){ return exp2(float(v)/25.0) - 1.0; }
void main(){
  ivec3 c = ivec3(gl_GlobalInvocationID);
  if(any(greaterThanEqual(c, ivec3(ak.gDim.xyz)))) return;
  uint t0 = texelFetch(vT0, c, 0).x, t1 = texelFetch(vT1, c, 0).x, t2 = texelFetch(vT2, c, 0).x;
  uint t3 = texelFetch(vT3, c, 0).x, t4 = texelFetch(vT4, c, 0).x, t5 = texelFetch(vT5, c, 0).x;
  uint l0 = texelFetch(vL0, c, 0).x, l1 = texelFetch(vL1, c, 0).x;
  uint cnt = t1 >> 16;
  if(cnt > 0u){
    float k = 1.0/float(cnt);
    vec3 alb = vec3(vdq(t0 & 0xFFFFu), vdq(t0 >> 16), vdq(t1 & 0xFFFFu))*k;
    vec3 n = vec3(vdq(t2 & 0xFFFFu), vdq(t2 >> 16), vdq(t3 & 0xFFFFu))*k*2.0 - 1.0;
    float rough = vdq(t3 >> 16)*k, metal = vdq(t4 & 0xFFFFu)*k;
    vec3 e = vec3(float(t4 >> 16), float(t5 & 0xFFFFu), float(t5 >> 16))*k;
    vec3 em = exp2(e/25.0) - 1.0;
    imageStore(albOut, c, vec4(alb, 1.0));
    imageStore(norOut, c, vec4(n, rough));
    imageStore(emiOut, c, vec4(em, metal));
  } else {
    imageStore(albOut, c, vec4(0.0));
    imageStore(norOut, c, vec4(0.0));
    imageStore(emiOut, c, vec4(0.0));
  }
  uint lc = l1 >> 16;
  if(lc > 0u){
    float k = 1.0/float(lc);
    vec3 b = vec3(vdq(l0 & 0xFFFFu), vdq(l0 >> 16), vdq(l1 & 0xFFFFu))*k;
    imageStore(liqOut, c, vec4(-log(clamp(b, vec3(0.02), vec3(1.0)))*ak.misc.x + 0.02, 1.0));
  } else imageStore(liqOut, c, vec4(0.0));
}
)AKISGL";
inline const char* LIQ_FILL = R"AKISGL(
/* sıvının içini z sütunu boyunca doldur (hacimsel soğurma) */
void main(){
  ivec2 xy = ivec2(gl_GlobalInvocationID.xy);
  ivec3 d = ivec3(ak.gDim.xyz);
  if(xy.x >= d.x || xy.y >= d.y) return;
  int z0 = -1, z1 = -1; vec3 sm = vec3(0.0);
  for(int z=0; z<512; z++){
    if(z >= d.z) break;
    vec4 v = imageLoad(liqImg, ivec3(xy, z));
    if(v.w > 0.5){ if(z0 < 0) z0 = z; z1 = z; sm = max(sm, v.rgb); }
  }
  if(z0 < 0 || z1 <= z0 + 1) return;
  for(int z=z0+1; z<z1; z++){
    vec4 v = imageLoad(liqImg, ivec3(xy, z));
    if(v.w < 0.5) imageStore(liqImg, ivec3(xy, z), vec4(sm, 0.5));
  }
}
)AKISGL";
inline const char* NOP = R"AKISGL(
void main(){ }
)AKISGL";
inline const char* DOF_COC = R"AKISGL(
/* işaretli bulanıklık çemberi (piksel): negatif = odağın önü */
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  if(px.x >= int(ak.res.x) || px.y >= int(ak.res.y)) return;
  vec4 c = texelFetch(colorIn, px, 0);
  vec4 p = texelFetch(gP, px, 0);
  float z = p.w > 0.5 ? max(dot(p.xyz - ak.camPos.xyz, camFwd.xyz), 1e-3) : 1e6;
  float coc = clamp(dofK*(1.0 - dofFocus/z), -dofMax, dofMax);
  imageStore(cocOut, px, vec4(c.rgb, coc));
}
)AKISGL";
inline const char* DOF_TILE = R"AKISGL(
/* 16x16 karo başına en büyük ön plan CoC'si, 3x3 komşulukla genişletilmiş */
void main(){
  ivec2 t = ivec2(gl_GlobalInvocationID.xy);
  ivec2 tsz = imageSize(tileOut);
  if(t.x >= tsz.x || t.y >= tsz.y) return;
  ivec2 res = ivec2(ak.res.xy);
  float m = 0.0;
  for(int ty=-1; ty<=1; ty++) for(int tx=-1; tx<=1; tx++){
    ivec2 b = (t + ivec2(tx, ty))*16;
    for(int y=0;y<16;y+=2) for(int x=0;x<16;x+=2){
      ivec2 q = b + ivec2(x, y);
      if(q.x < 0 || q.y < 0 || q.x >= res.x || q.y >= res.y) continue;
      float c = texelFetch(cocTex, q, 0).a;
      m = max(m, -c);
    }
  }
  imageStore(tileOut, t, vec4(m, 0.0, 0.0, 1.0));
}
)AKISGL";
inline const char* DOF_GATHER = R"AKISGL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 res = ivec2(ak.res.xy);
  if(px.x >= res.x || px.y >= res.y) return;
  vec4 cc = texelFetch(cocTex, px, 0);
  float cocC = cc.a;
  float nearT = texelFetch(tileTex, px/16, 0).r;
  float R = clamp(max(abs(cocC), nearT), 0.0, dofMax);
  vec4 orig = texelFetch(colorIn, px, 0);
  if(R < 0.5){ imageStore(outImg, px, orig); return; }
  float rot = hash12(vec2(px))*6.2831853;
  float cr = cos(rot), sr = sin(rot);
  vec3 acc = cc.rgb; float wsum = 1.0;
  const int N = 48;
  for(int i=0;i<N;i++){
    vec2 d = diskPt(i, N);
    d = vec2(cr*d.x - sr*d.y, sr*d.x + cr*d.y)*R;
    float r = length(d);
    ivec2 q = clamp(px + ivec2(round(d)), ivec2(0), res - 1);
    vec4 s = texelFetch(cocTex, q, 0);
    float cs = s.a;
    /* arka plan örneği, odaktaki ön planın üzerine kendi CoC'sinden fazla taşamaz */
    float eff = cs < cocC ? abs(cs) : min(abs(cs), abs(cocC) + 1.0);
    if(cs < 0.0) eff = abs(cs);
    float w = clamp(eff - r + 1.0, 0.0, 1.0);
    acc += s.rgb*w; wsum += w;
  }
  imageStore(outImg, px, vec4(acc/wsum, orig.a));
}
)AKISGL";
inline const char* HAIR_VS = R"AKISGL(
uint hxh(uint x){ x ^= x >> 16u; x *= 0x2C1B3C6Du; x ^= x >> 12u; x *= 0x297A2D39u; x ^= x >> 15u; return x; }
float hrn(int c, int k){ return float(hxh(uint(c)*2654435769u + uint(k)*40503u + 12345u) & 0xFFFFFFu)/16777215.0; }
/* değer gürültüsü: tamsayı ızgara köşelerinde karışım + yumuşatılmış trilineer aradeğer */
float hLat(ivec3 i){ return float(hxh(uint(i.x)*73856093u ^ uint(i.y)*19349663u ^ uint(i.z)*83492791u) & 0xFFFFu)/65535.0; }
float hVN(vec3 x){
  vec3 f0 = floor(x); ivec3 i = ivec3(f0); vec3 f = x - f0; f = f*f*(3.0 - 2.0*f);
  float a = mix(mix(hLat(i), hLat(i + ivec3(1, 0, 0)), f.x), mix(hLat(i + ivec3(0, 1, 0)), hLat(i + ivec3(1, 1, 0)), f.x), f.y);
  float b = mix(mix(hLat(i + ivec3(0, 0, 1)), hLat(i + ivec3(1, 0, 1)), f.x), mix(hLat(i + ivec3(0, 1, 1)), hLat(i + ivec3(1, 1, 1)), f.x), f.y);
  return mix(a, b, f.z);
}
float hTurb(vec3 x){ return (hVN(x) + 0.5*hVN(x*2.0 + 3.1))/1.5; }
/* [-1,1] türbülans; değer gürültüsünün dağılımı gradyan gürültüsünden geniş olduğundan genlik ~0.6 ile eşitlenir */
vec3 hTurb3(vec3 q){ return (vec3(hTurb(q), hTurb(q.yzx + 17.0), hTurb(q.zxy + 41.0))*2.0 - 1.0)*0.6; }
vec4 hTex(int i){ return texelFetch(hairTex, ivec2(i % 4096, i / 4096), 0); }
/* kılavuz eğrisi, parametre t in [0,1] */
vec3 hPar(int p, float t){
  int K = int(hA.y + 0.5);
  float f = clamp(t, 0.0, 1.0)*float(K - 1);
  int k0 = min(int(f), K - 2);
  int b = int(hB.x + 0.5) + p*K;
  return mix(hTex(b + k0).xyz, hTex(b + k0 + 1).xyz, f - float(k0));
}
vec3 hParVel(int p, float t){
  float e = 0.5/(hA.y - 1.0);
  return normalize(hPar(p, min(t + e, 1.0)) - hPar(p, max(t - e, 0.0)) + vec3(0.0, 0.0, 1e-9));
}
vec3 hRot(vec3 v, vec3 ax, float a){ return v*cos(a) + cross(ax, v)*sin(a) + ax*dot(ax, v)*(1.0 - cos(a)); }
/* a birim vektörünü b'ye götüren en kısa yay dönüşünü v'ye uygula */
vec3 hArc(vec3 a, vec3 b, vec3 v){
  vec3 ax = cross(a, b); float sn = length(ax), cs = dot(a, b);
  if(sn < 1e-6) return cs > 0.0 ? v : -v;
  return hRot(v, ax/sn, atan(sn, cs));
}
vec3 hFrameU(vec3 T){ vec3 r = abs(T.z) < 0.9 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0); return normalize(cross(T, r)); }
int hMd; int hP0; int hP1; int hP2; vec3 hW; vec3 hRoot; vec3 hOff;
/* çocuk başına doku/grup parametreleri (Blender'daki ParticleTexture karşılığı) */
vec2 hUV; vec3 hGen; vec4 hSUV; float hLenF; float hKF; float hKA; float hCL; float hRF; bool hAlive;
float hBlendTex(float out_, float val, float fac, float mode, float def_){
  float fact = val*fac;
  if(mode < 0.5) return fact*def_ + (1.0 - fact)*out_;            /* karışım */
  if(mode < 1.5) return (1.0 - fac + fact*def_)*out_;             /* çarpım */
  if(mode < 2.5) return fact*def_ + out_;                         /* toplama */
  return -fact*def_ + out_;                                       /* çıkarma */
}
float hWarp(float x){ return clamp(x < 0.0 ? 1.0 + x : x, 0.0, 1.0); }
/* çocuğun doku ve köşe grubu etkileri: uzunluk = (1 - rastgele uzunluk) * çocuk uzunluğu, ardından doku slotları */
void hPtexApply(int c, float vgD, float vgL, float vgC);
void hPtex(int c, vec3 bw){
  int eo = int(hB.y + 0.5);
  vec4 a0 = hTex(eo + hP0*4), a1 = hTex(eo + hP1*4), a2 = hTex(eo + hP2*4);
  vec4 b0 = hTex(eo + hP0*4 + 1), b1 = hTex(eo + hP1*4 + 1), b2 = hTex(eo + hP2*4 + 1);
  vec4 s0 = hTex(eo + hP0*4 + 2), s1 = hTex(eo + hP1*4 + 2), s2 = hTex(eo + hP2*4 + 2);
  vec4 c0 = hTex(eo + hP0*4 + 3), c1 = hTex(eo + hP1*4 + 3), c2 = hTex(eo + hP2*4 + 3);
  hUV = bw.x*a0.xy + bw.y*a1.xy + bw.z*a2.xy;
  hGen = bw.x*b0.xyz + bw.y*b1.xyz + bw.z*b2.xyz;
  hSUV = bw.x*s0 + bw.y*s1 + bw.z*s2;
  hPtexApply(c, bw.x*a0.w + bw.y*a1.w + bw.z*a2.w, bw.x*b0.w + bw.y*b1.w + bw.z*b2.w, bw.x*c0.x + bw.y*c1.x + bw.z*c2.x);
}
void hPtexApply(int c, float vgD, float vgL, float vgC){
  hLenF = 1.0; hKF = 1.0; hKA = 1.0; hCL = 1.0; hRF = 1.0; hAlive = true;
  if(hMd == 0) return;
  float ex = 1.0;
  hLenF = 1.0 - hP.x*hrn(c, 26);
  if(hP.z < hrn(c, 27)) hLenF *= hP.y;
  if(hP.w > 0.5){
    float v = textureLod(hMap0, hSUV.xy, 0.0).r;
    ex = hBlendTex(ex, v, hS0a.x, hS0a.w, hS0b.w);
    hLenF = hBlendTex(hLenF, v, hS0a.y, hS0a.w, hS0b.w);
    hKF = hBlendTex(hKF, v, hS0a.z, hS0a.w, hS0b.w);
    hKA = hBlendTex(hKA, v, hS0b.x, hS0a.w, hS0b.w);
    hCL = hBlendTex(hCL, v, hS0b.y, hS0a.w, hS0b.w);
    hRF = hBlendTex(hRF, v, hS0b.z, hS0a.w, hS0b.w);
  }
  if(hP.w > 1.5){
    float v = textureLod(hMap1, hSUV.zw, 0.0).r;
    ex = hBlendTex(ex, v, hS1a.x, hS1a.w, hS1b.w);
    hLenF = hBlendTex(hLenF, v, hS1a.y, hS1a.w, hS1b.w);
    hKF = hBlendTex(hKF, v, hS1a.z, hS1a.w, hS1b.w);
    hKA = hBlendTex(hKA, v, hS1b.x, hS1a.w, hS1b.w);
    hCL = hBlendTex(hCL, v, hS1b.y, hS1a.w, hS1b.w);
    hRF = hBlendTex(hRF, v, hS1b.z, hS1a.w, hS1b.w);
  }
  hLenF = clamp(hLenF, 0.0, 1.0)*vgL;
  hCL = hWarp(hCL)*vgC; hKA = hWarp(hKA); hKF = hWarp(hKF); hRF = hWarp(hRF);
  ex = hWarp(ex)*vgD;
  hAlive = ex >= hrn(c, 24) && hLenF > 1e-4;
}

/* malzeme öznitelikleri: kılavuz başına 2 texel (hQ.z bölümün başı; 0 = yok), çocukta kılavuz ağırlıklarıyla karışır */
vec4 hAttrA = vec4(0.25); vec2 hAttrB = vec2(0.25);
void hAttrSetup(){
  int ao = int(hQ.z + 0.5);
  if(ao <= 0) return;
  vec4 a = hW.x*hTex(ao + hP0*2) + hW.y*hTex(ao + hP1*2) + hW.z*hTex(ao + hP2*2);
  vec4 b = hW.x*hTex(ao + hP0*2 + 1) + hW.y*hTex(ao + hP1*2 + 1) + hW.z*hTex(ao + hP2*2 + 1);
  hAttrA = a; hAttrB = b.xy;
}
/* Çocuk kurulumu.
   aradeğer: kök, üç kılavuz kökü arasında rastgele bir noktadır; ağırlıklar köke uzaklıkla w = 2^(-6 d / d_max),
   en yakın kılavuz başa alınır (kümelenme hedefi). Yol = ağırlıklı kılavuz şekli + (kök - ağırlıklı kılavuz kökü).
   basit: kılavuz çevresinde, kılavuzun kök çerçevesinde sabit ofset. */
void hSetup(int c){
  int P = int(hA.x + 0.5); hMd = int(hA.w + 0.5);
  hW = vec3(1.0, 0.0, 0.0); hOff = vec3(0.0);
  if(hMd == 0){ hP0 = c; hP1 = c; hP2 = c; hRoot = hPar(c, 0.0); hPtex(c, vec3(1.0, 0.0, 0.0)); return; }
  int p = c % P; hP0 = p; hP1 = p; hP2 = p;
  if(hMd == 2){
    /* yüzey dağılımı: alan CDF'inde ikili arama ile üçgen, içinde düzgün rastgele nokta */
    int so = int(hQ.x + 0.5), T = int(hQ.y + 0.5);
    float rr = hrn(c, 30);
    int lo = 0, hi = T - 1;
    for(int it = 0; it < 24 && lo < hi; it++){
      int mid = (lo + hi)/2;
      if(hTex(so + mid*11).w < rr) lo = mid + 1; else hi = mid;
    }
    int tb = so + lo*11;
    vec4 t0 = hTex(tb), t1 = hTex(tb + 1), t2 = hTex(tb + 2), t3 = hTex(tb + 3), t4 = hTex(tb + 4);
    float a = sqrt(hrn(c, 1)), b = hrn(c, 2);
    vec3 bw = vec3(1.0 - a, a*(1.0 - b), a*b);
    hRoot = bw.x*t0.xyz + bw.y*t1.xyz + bw.z*t2.xyz;
    hP0 = int(t1.w + 0.5); hP1 = int(t2.w + 0.5); hP2 = int(t4.z + 0.5);
    vec3 r0 = hPar(hP0, 0.0), r1 = hPar(hP1, 0.0), r2 = hPar(hP2, 0.0);
    vec3 d = vec3(length(hRoot - r0), length(hRoot - r1), length(hRoot - r2));
    float dm = max(max(d.x, d.y), max(d.z, 1e-7));
    hW = exp2(-6.0*d/dm);
    hW /= (hW.x + hW.y + hW.z);
    if(hW.y > hW.x && hW.y >= hW.z){ int q = hP0; hP0 = hP1; hP1 = q; hW = hW.yxz; vec3 t3_ = r0; r0 = r1; r1 = t3_; }
    else if(hW.z > hW.x && hW.z > hW.y){ int q = hP0; hP0 = hP2; hP2 = q; hW = hW.zyx; vec3 t3_ = r0; r0 = r2; r2 = t3_; }
    if(hK.x > 0.0){
      vec3 d0 = normalize(hPar(hP0, 1.0) - r0 + vec3(0.0, 0.0, 1e-7));
      vec3 d1 = normalize(hPar(hP1, 1.0) - r1 + vec3(0.0, 0.0, 1e-7));
      vec3 d2 = normalize(hPar(hP2, 1.0) - r2 + vec3(0.0, 0.0, 1e-7));
      float a1 = degrees(acos(clamp(dot(d0, d1), -1.0, 1.0))), a2 = degrees(acos(clamp(dot(d0, d2), -1.0, 1.0)));
      float den = hK.z - hK.y;
      float f1 = den > 0.0 ? (a1 - hK.y)/den : (a1 - hK.y <= 0.0 ? 0.0 : 1.0);
      float f2 = den > 0.0 ? (a2 - hK.y)/den : (a2 - hK.y <= 0.0 ? 0.0 : 1.0);
      vec3 w2 = hW*vec3(1.0, 1.0 - clamp(f1, 0.0, 1.0), 1.0 - clamp(f2, 0.0, 1.0));
      w2 /= max(w2.x + w2.y + w2.z, 1e-6);
      hW = mix(hW, w2, hK.x);
    }
    hOff = hRoot - (hW.x*r0 + hW.y*r1 + hW.z*r2);
    vec4 t5 = hTex(tb + 5), t6 = hTex(tb + 6), t7 = hTex(tb + 7), t8 = hTex(tb + 8), t9 = hTex(tb + 9), t10 = hTex(tb + 10);
    hUV = bw.x*t3.xy + bw.y*t3.zw + bw.z*t4.xy;
    hSUV = vec4(bw.x*t5.xy + bw.y*t5.zw + bw.z*t6.xy, bw.x*t6.zw + bw.y*t7.xy + bw.z*t7.zw);
    hGen = (hGM*vec4(hRoot, 1.0)).xyz;
    hPtexApply(c, dot(bw, t8.xyz), dot(bw, t9.xyz), dot(bw, t10.xyz));
  } else if(hMd == 3){
    vec4 nb = hTex(int(hB.z + 0.5) + p);
    hP1 = int(nb.x + 0.5); hP2 = int(nb.y + 0.5);
    float a = sqrt(hrn(c, 1)), b = hrn(c, 2);
    vec3 r0 = hPar(hP0, 0.0), r1 = hPar(hP1, 0.0), r2 = hPar(hP2, 0.0);
    hRoot = (1.0 - a)*r0 + a*(1.0 - b)*r1 + a*b*r2;
    hPtex(c, vec3(1.0 - a, a*(1.0 - b), a*b));
    vec3 d = vec3(length(hRoot - r0), length(hRoot - r1), length(hRoot - r2));
    float dm = max(max(d.x, d.y), max(d.z, 1e-7));
    hW = exp2(-6.0*d/dm);
    hW /= (hW.x + hW.y + hW.z);
    if(hW.y > hW.x && hW.y >= hW.z){ int q = hP0; hP0 = hP1; hP1 = q; hW = hW.yxz; vec3 t3 = r0; r0 = r1; r1 = t3; }
    else if(hW.z > hW.x && hW.z > hW.y){ int q = hP0; hP0 = hP2; hP2 = q; hW = hW.zyx; vec3 t3 = r0; r0 = r2; r2 = t3; }
    if(hK.x > 0.0){
      /* ayrılma: kök->uç yönü ana kılavuzdan farklı olan kılavuzların ağırlığı azalır */
      vec3 d0 = normalize(hPar(hP0, 1.0) - r0 + vec3(0.0, 0.0, 1e-7));
      vec3 d1 = normalize(hPar(hP1, 1.0) - r1 + vec3(0.0, 0.0, 1e-7));
      vec3 d2 = normalize(hPar(hP2, 1.0) - r2 + vec3(0.0, 0.0, 1e-7));
      float a1 = degrees(acos(clamp(dot(d0, d1), -1.0, 1.0))), a2 = degrees(acos(clamp(dot(d0, d2), -1.0, 1.0)));
      float den = hK.z - hK.y;
      float f1 = den > 0.0 ? (a1 - hK.y)/den : (a1 - hK.y <= 0.0 ? 0.0 : 1.0);
      float f2 = den > 0.0 ? (a2 - hK.y)/den : (a2 - hK.y <= 0.0 ? 0.0 : 1.0);
      vec3 w2 = hW*vec3(1.0, 1.0 - clamp(f1, 0.0, 1.0), 1.0 - clamp(f2, 0.0, 1.0));
      w2 /= max(w2.x + w2.y + w2.z, 1e-6);
      hW = mix(hW, w2, hK.x);
    }
    hOff = hRoot - (hW.x*r0 + hW.y*r1 + hW.z*r2);
  } else {
    vec3 T0 = hParVel(p, 0.0);
    vec3 u0 = hFrameU(T0), v0 = cross(T0, u0);
    float an = 6.2831853*hrn(c, 1), rr = sqrt(hrn(c, 2))*hD.x;
    hOff = (u0*cos(an) + v0*sin(an))*rr;
    hRoot = hPar(p, 0.0) + hOff;
    hPtex(c, vec3(1.0, 0.0, 0.0));
  }
}
float hLength(){
  int eo = int(hB.y + 0.5);
  return max((hW.x*hTex(eo + hP0*4).z + hW.y*hTex(eo + hP1*4).z + hW.z*hTex(eo + hP2*4).z)*hLenF, 1e-5);
}
/* değişikliklerden önceki çocuk yolu (kılavuz parametresi tl) */
vec3 hRaw(int c, float tl){
  if(hMd == 0) return hPar(c, tl);
  if(hMd >= 2) return hW.x*hPar(hP0, tl) + hW.y*hPar(hP1, tl) + hW.z*hPar(hP2, tl) + hOff;
  return hPar(hP0, tl) + hOff;
}
/* çocuk değiştiricileri, Blender sırası: kümelenme -> kıvrım -> pürüz. t: kılavuz zamanı */
vec3 hMod(int c, vec3 pos, float t, vec3 par, vec3 pvel){
  vec3 pt = pos;
  float clump = 0.0;
  if(hD.z > 1.5){
    float f = clamp(t, 0.0, 1.0)*7.0; int i0 = min(int(f), 6); float a = f - float(i0);
    float cs[8] = float[8](hH.x, hH.y, hH.z, hH.w, hI.x, hI.y, hI.z, hI.w);
    clump = 1.0 - clamp(mix(cs[i0], cs[i0 + 1], a), 0.0, 1.0);
  } else if(abs(hD.z) > 1e-4){
    float cp = hD.w < 0.0 ? 1.0 + hD.w : 1.0 + 9.0*hD.w;
    clump = hD.z > 0.0 ? hD.z*pow(max(t, 0.0), cp) : -hD.z*pow(max(1.0 - t, 0.0), cp);
  }
  clump *= hCL;
  pt = mix(pt, par, clump);
  int kt = int(hF.x + 0.5);
  float kfq = hF.z*hKF;
  if(kt != 0 && kt != 5 && kfq != 0.0){
    float amp = hF.y*hKA*(1.0 - hL.w*clump);
    float tm = clamp(t, 0.0, 1.0);
    if(hN.x != 0.0 && kt != 4) tm = hN.x < 0.0 ? pow(tm, 1.0 + hN.x) : pow(tm, 1.0/(1.0 - hN.x));
    float a = tm*kfq*3.14159265;
    float dt = hMd >= 2 ? sin(clamp(abs(a), 0.0, 3.14159265)*0.5) : 1.0;
    /* kıvrım ekseni kılavuzun döner çerçevesinde: kök çerçevesi (Z -> kök tangenti) + yol boyunca taşıma */
    vec3 T0 = hParVel(hP0, 0.0);
    vec3 kb = hArc(T0, pvel, hArc(vec3(0.0, 0.0, 1.0), T0, hM.xyz));
    vec3 kv = normalize(kb - pvel*dot(kb, pvel) + vec3(1e-7, 0.0, 0.0));
    vec3 res = pt;
    if(kt == 1) res = mix(pt, par, hL.z) + hRot(kv*amp, pvel, a);       /* curl */
    else if(kt == 2) res = pt + (par - pt)*(-amp*sin(a));                 /* radial */
    else res = pt + kv*(amp*sin(a));                                      /* wave (braid yaklaşık) */
    pt = mix(pt, res, dt);
  }
  if(hE.x > 0.0) pt += hE.x*hRF*hTurb3(hRoot*t/max(hE.y, 1e-4));
  if(hK.w > 0.0){
    vec3 rv = vec3(hrn(c, 14), hrn(c, 15), hrn(c, 16));
    if(hL.y == 0.0 || abs(-1.5 + rv.x + rv.y + rv.z) >= 1.5*hL.y) pt += hK.w*hRF*hTurb3(rv*t/max(hL.x, 1e-4));
  }
  if(hE.z > 0.0){
    vec3 rw = vec3(hrn(c, 14), hrn(c, 15), hrn(c, 16))*2.0 - 1.0;
    pt += hE.z*hRF*pow(max(t, 0.0), hE.w)*rw;
  }
  return pt;
}
/* spiral kıvrım: saç ucuna eklenen logaritmik spiral r = a*exp(b*theta); noktaları uç zamanıyla değiştirilir */
vec3 hSpiral(int c, float s){
  float L = hLenF;
  float e = 1.0/(hA.y - 1.0);
  vec3 tip = hRaw(c, L);
  vec3 dir = normalize(tip - hRaw(c, max(L - e, 0.0)) + vec3(0.0, 0.0, 1e-9));
  vec3 kv = normalize(hM.xyz - dir*dot(hM.xyz, dir) + vec3(1e-7, 0.0, 0.0));
  if(hM.w > 0.0) kv = hRot(kv, dir, hM.w*(hrn(c, 17)*2.0 - 1.0)*3.14159265);
  float amp = hF.y*hKA*(1.0 - hN.y*hrn(c, 18));
  float b = hN.x*(1.0 + sqrt(5.0))/3.14159265*0.25;
  float sa = (b != 0.0 ? atan(1.0/b) : -1.5707963) + (b > 0.0 ? -1.5707963 : 1.5707963);
  float th = hF.z*hKF*s*6.2831853;
  float r = amp*exp(b*th);
  if(amp < 0.0) th = -th;
  vec3 ax = normalize(cross(dir, kv) + vec3(1e-9, 0.0, 0.0));
  vec3 v = hRot(-r*kv, ax, th) + amp*kv;
  v = hRot(v, ax, -sa);
  return hMod(c, tip + v, L, hPar(hP0, L), hParVel(hP0, L));
}
float hSpiralN(){ return (int(hF.x + 0.5) == 5 && hMd != 0 && hF.y != 0.0) ? hN.z : 0.0; }
/* sürekli nokta indeksi u: [0, K-1] ana yol, (K-1, K-1+E] spiral */
vec3 hAt(int c, float u){
  float Km = hA.y - 1.0;
  float E = hSpiralN();
  if(u <= Km || E < 0.5){
    float tl = clamp(u/Km, 0.0, 1.0)*hLenF;
    vec3 raw = hRaw(c, tl);
    if(hMd == 0) return raw;
    return hMod(c, raw, tl, hPar(hP0, tl), hParVel(hP0, tl));
  }
  return hSpiral(c, clamp((u - Km)/E, 0.0, 1.0));
}
void main(){
  int c = gl_InstanceID + int(hB.w + 0.5);
  hSetup(c);
  hAttrSetup();
  float NU = hA.y - 1.0 + hSpiralN();
  float u = min(pos.x, NU);
  float t = u/NU;
  float side = pos.y*2.0 - 1.0;
  vec3 p0 = hAt(c, u);
  vec3 T = normalize(hAt(c, min(u + 0.5, NU)) - hAt(c, max(u - 0.5, 0.0)) + vec3(0.0, 0.0, 1e-9));
  vec3 E = hG.w > 0.5 ? hG.xyz - p0 : hG.xyz;
  float dist = hG.w > 0.5 ? length(E) : 1.0;
  vec3 V = normalize(E + vec3(0.0, 0.0, 1e-9));
  vec3 S = normalize(cross(T, V) + vec3(1e-9, 0.0, 0.0));
  /* olasılıksal saydamlık: tel başına alan A = gerçek çap * LOD çarpanı; çizim kalınlığı W >= 1 piksel,
     opaklık a = A / W (<= hO.x). Örnekler boyunca birikince yarı saydam, katmanlı bir saç bulutu oluşur. */
  float dTrue = mix(hC.x, hC.y, pow(max(t, 0.0), exp2(hC.z*2.0)));
  float Aw = dTrue*hC.w;
  float d = max(max(dist*hF.w, Aw/max(hO.x, 0.05)), 1e-7);
  float hAlpha = clamp(Aw/d, 0.0, 1.0);
  vec3 w = p0 + S*(side*0.5*d);
  vec3 Vp = normalize(V - T*dot(V, T) + vec3(0.0, 0.0, 1e-9));
  wpos = w;
  vec3 Nc = normalize(S*(side*0.8) + Vp*0.6);
  /* Kajiya-Kay yaygın terimi baskın ışık için: tangente dik, ışığa dönük normal -> N.L = sin(T, L) */
  vec3 Ld = hJ.w > 0.5 ? normalize(hJ.xyz - p0) : hJ.xyz;
  vec3 Lp = Ld - T*dot(Ld, T);
  float lp = length(Lp);
  wnor = Nc;   /* saç ışığı ışık geçişinde tangentten hesaplanır; malzeme için silindirik normal yeterli */
  vuv = hUV;
  vA = vec4(hGen, 0.0);
  vB = vec4(0.25, 0.25, 0.25, hAlpha);   /* .w: telin opaklığı (fragment'te olasılıksal kesme) */
  vD = hAttrA; vE = hAttrB;   /* kökte örneklenmiş malzeme öznitelikleri (G_attr, G_attr2) */
  vC = vec4(t, hrn(c, 12), hLength(), 1.0);
  lpos = w; lnor = T;   /* saç: lnor = tangent (G-buffer'a yazılır) */
  gl_Position = HAIR_PROJ * vec4(w, 1.0);
  if(!hAlive) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);   /* yoğunluk dokusunun elediği çocuk: kırpma dışına */
}
)AKISGL";
inline const char* HAIR_VS_GBUF = R"AKISGL(
uint hxh(uint x){ x ^= x >> 16u; x *= 0x2C1B3C6Du; x ^= x >> 12u; x *= 0x297A2D39u; x ^= x >> 15u; return x; }
float hrn(int c, int k){ return float(hxh(uint(c)*2654435769u + uint(k)*40503u + 12345u) & 0xFFFFFFu)/16777215.0; }
/* değer gürültüsü: tamsayı ızgara köşelerinde karışım + yumuşatılmış trilineer aradeğer */
float hLat(ivec3 i){ return float(hxh(uint(i.x)*73856093u ^ uint(i.y)*19349663u ^ uint(i.z)*83492791u) & 0xFFFFu)/65535.0; }
float hVN(vec3 x){
  vec3 f0 = floor(x); ivec3 i = ivec3(f0); vec3 f = x - f0; f = f*f*(3.0 - 2.0*f);
  float a = mix(mix(hLat(i), hLat(i + ivec3(1, 0, 0)), f.x), mix(hLat(i + ivec3(0, 1, 0)), hLat(i + ivec3(1, 1, 0)), f.x), f.y);
  float b = mix(mix(hLat(i + ivec3(0, 0, 1)), hLat(i + ivec3(1, 0, 1)), f.x), mix(hLat(i + ivec3(0, 1, 1)), hLat(i + ivec3(1, 1, 1)), f.x), f.y);
  return mix(a, b, f.z);
}
float hTurb(vec3 x){ return (hVN(x) + 0.5*hVN(x*2.0 + 3.1))/1.5; }
/* [-1,1] türbülans; değer gürültüsünün dağılımı gradyan gürültüsünden geniş olduğundan genlik ~0.6 ile eşitlenir */
vec3 hTurb3(vec3 q){ return (vec3(hTurb(q), hTurb(q.yzx + 17.0), hTurb(q.zxy + 41.0))*2.0 - 1.0)*0.6; }
vec4 hTex(int i){ return texelFetch(hairTex, ivec2(i % 4096, i / 4096), 0); }
/* kılavuz eğrisi, parametre t in [0,1] */
vec3 hPar(int p, float t){
  int K = int(hA.y + 0.5);
  float f = clamp(t, 0.0, 1.0)*float(K - 1);
  int k0 = min(int(f), K - 2);
  int b = int(hB.x + 0.5) + p*K;
  return mix(hTex(b + k0).xyz, hTex(b + k0 + 1).xyz, f - float(k0));
}
vec3 hParVel(int p, float t){
  float e = 0.5/(hA.y - 1.0);
  return normalize(hPar(p, min(t + e, 1.0)) - hPar(p, max(t - e, 0.0)) + vec3(0.0, 0.0, 1e-9));
}
vec3 hRot(vec3 v, vec3 ax, float a){ return v*cos(a) + cross(ax, v)*sin(a) + ax*dot(ax, v)*(1.0 - cos(a)); }
/* a birim vektörünü b'ye götüren en kısa yay dönüşünü v'ye uygula */
vec3 hArc(vec3 a, vec3 b, vec3 v){
  vec3 ax = cross(a, b); float sn = length(ax), cs = dot(a, b);
  if(sn < 1e-6) return cs > 0.0 ? v : -v;
  return hRot(v, ax/sn, atan(sn, cs));
}
vec3 hFrameU(vec3 T){ vec3 r = abs(T.z) < 0.9 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0); return normalize(cross(T, r)); }
int hMd; int hP0; int hP1; int hP2; vec3 hW; vec3 hRoot; vec3 hOff;
/* çocuk başına doku/grup parametreleri (Blender'daki ParticleTexture karşılığı) */
vec2 hUV; vec3 hGen; vec4 hSUV; float hLenF; float hKF; float hKA; float hCL; float hRF; bool hAlive;
float hBlendTex(float out_, float val, float fac, float mode, float def_){
  float fact = val*fac;
  if(mode < 0.5) return fact*def_ + (1.0 - fact)*out_;            /* karışım */
  if(mode < 1.5) return (1.0 - fac + fact*def_)*out_;             /* çarpım */
  if(mode < 2.5) return fact*def_ + out_;                         /* toplama */
  return -fact*def_ + out_;                                       /* çıkarma */
}
float hWarp(float x){ return clamp(x < 0.0 ? 1.0 + x : x, 0.0, 1.0); }
/* çocuğun doku ve köşe grubu etkileri: uzunluk = (1 - rastgele uzunluk) * çocuk uzunluğu, ardından doku slotları */
void hPtexApply(int c, float vgD, float vgL, float vgC);
void hPtex(int c, vec3 bw){
  int eo = int(hB.y + 0.5);
  vec4 a0 = hTex(eo + hP0*4), a1 = hTex(eo + hP1*4), a2 = hTex(eo + hP2*4);
  vec4 b0 = hTex(eo + hP0*4 + 1), b1 = hTex(eo + hP1*4 + 1), b2 = hTex(eo + hP2*4 + 1);
  vec4 s0 = hTex(eo + hP0*4 + 2), s1 = hTex(eo + hP1*4 + 2), s2 = hTex(eo + hP2*4 + 2);
  vec4 c0 = hTex(eo + hP0*4 + 3), c1 = hTex(eo + hP1*4 + 3), c2 = hTex(eo + hP2*4 + 3);
  hUV = bw.x*a0.xy + bw.y*a1.xy + bw.z*a2.xy;
  hGen = bw.x*b0.xyz + bw.y*b1.xyz + bw.z*b2.xyz;
  hSUV = bw.x*s0 + bw.y*s1 + bw.z*s2;
  hPtexApply(c, bw.x*a0.w + bw.y*a1.w + bw.z*a2.w, bw.x*b0.w + bw.y*b1.w + bw.z*b2.w, bw.x*c0.x + bw.y*c1.x + bw.z*c2.x);
}
void hPtexApply(int c, float vgD, float vgL, float vgC){
  hLenF = 1.0; hKF = 1.0; hKA = 1.0; hCL = 1.0; hRF = 1.0; hAlive = true;
  if(hMd == 0) return;
  float ex = 1.0;
  hLenF = 1.0 - hP.x*hrn(c, 26);
  if(hP.z < hrn(c, 27)) hLenF *= hP.y;
  if(hP.w > 0.5){
    float v = textureLod(hMap0, hSUV.xy, 0.0).r;
    ex = hBlendTex(ex, v, hS0a.x, hS0a.w, hS0b.w);
    hLenF = hBlendTex(hLenF, v, hS0a.y, hS0a.w, hS0b.w);
    hKF = hBlendTex(hKF, v, hS0a.z, hS0a.w, hS0b.w);
    hKA = hBlendTex(hKA, v, hS0b.x, hS0a.w, hS0b.w);
    hCL = hBlendTex(hCL, v, hS0b.y, hS0a.w, hS0b.w);
    hRF = hBlendTex(hRF, v, hS0b.z, hS0a.w, hS0b.w);
  }
  if(hP.w > 1.5){
    float v = textureLod(hMap1, hSUV.zw, 0.0).r;
    ex = hBlendTex(ex, v, hS1a.x, hS1a.w, hS1b.w);
    hLenF = hBlendTex(hLenF, v, hS1a.y, hS1a.w, hS1b.w);
    hKF = hBlendTex(hKF, v, hS1a.z, hS1a.w, hS1b.w);
    hKA = hBlendTex(hKA, v, hS1b.x, hS1a.w, hS1b.w);
    hCL = hBlendTex(hCL, v, hS1b.y, hS1a.w, hS1b.w);
    hRF = hBlendTex(hRF, v, hS1b.z, hS1a.w, hS1b.w);
  }
  hLenF = clamp(hLenF, 0.0, 1.0)*vgL;
  hCL = hWarp(hCL)*vgC; hKA = hWarp(hKA); hKF = hWarp(hKF); hRF = hWarp(hRF);
  ex = hWarp(ex)*vgD;
  hAlive = ex >= hrn(c, 24) && hLenF > 1e-4;
}

/* malzeme öznitelikleri: kılavuz başına 2 texel (hQ.z bölümün başı; 0 = yok), çocukta kılavuz ağırlıklarıyla karışır */
vec4 hAttrA = vec4(0.25); vec2 hAttrB = vec2(0.25);
void hAttrSetup(){
  int ao = int(hQ.z + 0.5);
  if(ao <= 0) return;
  vec4 a = hW.x*hTex(ao + hP0*2) + hW.y*hTex(ao + hP1*2) + hW.z*hTex(ao + hP2*2);
  vec4 b = hW.x*hTex(ao + hP0*2 + 1) + hW.y*hTex(ao + hP1*2 + 1) + hW.z*hTex(ao + hP2*2 + 1);
  hAttrA = a; hAttrB = b.xy;
}
/* Çocuk kurulumu.
   aradeğer: kök, üç kılavuz kökü arasında rastgele bir noktadır; ağırlıklar köke uzaklıkla w = 2^(-6 d / d_max),
   en yakın kılavuz başa alınır (kümelenme hedefi). Yol = ağırlıklı kılavuz şekli + (kök - ağırlıklı kılavuz kökü).
   basit: kılavuz çevresinde, kılavuzun kök çerçevesinde sabit ofset. */
void hSetup(int c){
  int P = int(hA.x + 0.5); hMd = int(hA.w + 0.5);
  hW = vec3(1.0, 0.0, 0.0); hOff = vec3(0.0);
  if(hMd == 0){ hP0 = c; hP1 = c; hP2 = c; hRoot = hPar(c, 0.0); hPtex(c, vec3(1.0, 0.0, 0.0)); return; }
  int p = c % P; hP0 = p; hP1 = p; hP2 = p;
  if(hMd == 2){
    /* yüzey dağılımı: alan CDF'inde ikili arama ile üçgen, içinde düzgün rastgele nokta */
    int so = int(hQ.x + 0.5), T = int(hQ.y + 0.5);
    float rr = hrn(c, 30);
    int lo = 0, hi = T - 1;
    for(int it = 0; it < 24 && lo < hi; it++){
      int mid = (lo + hi)/2;
      if(hTex(so + mid*11).w < rr) lo = mid + 1; else hi = mid;
    }
    int tb = so + lo*11;
    vec4 t0 = hTex(tb), t1 = hTex(tb + 1), t2 = hTex(tb + 2), t3 = hTex(tb + 3), t4 = hTex(tb + 4);
    float a = sqrt(hrn(c, 1)), b = hrn(c, 2);
    vec3 bw = vec3(1.0 - a, a*(1.0 - b), a*b);
    hRoot = bw.x*t0.xyz + bw.y*t1.xyz + bw.z*t2.xyz;
    hP0 = int(t1.w + 0.5); hP1 = int(t2.w + 0.5); hP2 = int(t4.z + 0.5);
    vec3 r0 = hPar(hP0, 0.0), r1 = hPar(hP1, 0.0), r2 = hPar(hP2, 0.0);
    vec3 d = vec3(length(hRoot - r0), length(hRoot - r1), length(hRoot - r2));
    float dm = max(max(d.x, d.y), max(d.z, 1e-7));
    hW = exp2(-6.0*d/dm);
    hW /= (hW.x + hW.y + hW.z);
    if(hW.y > hW.x && hW.y >= hW.z){ int q = hP0; hP0 = hP1; hP1 = q; hW = hW.yxz; vec3 t3_ = r0; r0 = r1; r1 = t3_; }
    else if(hW.z > hW.x && hW.z > hW.y){ int q = hP0; hP0 = hP2; hP2 = q; hW = hW.zyx; vec3 t3_ = r0; r0 = r2; r2 = t3_; }
    if(hK.x > 0.0){
      vec3 d0 = normalize(hPar(hP0, 1.0) - r0 + vec3(0.0, 0.0, 1e-7));
      vec3 d1 = normalize(hPar(hP1, 1.0) - r1 + vec3(0.0, 0.0, 1e-7));
      vec3 d2 = normalize(hPar(hP2, 1.0) - r2 + vec3(0.0, 0.0, 1e-7));
      float a1 = degrees(acos(clamp(dot(d0, d1), -1.0, 1.0))), a2 = degrees(acos(clamp(dot(d0, d2), -1.0, 1.0)));
      float den = hK.z - hK.y;
      float f1 = den > 0.0 ? (a1 - hK.y)/den : (a1 - hK.y <= 0.0 ? 0.0 : 1.0);
      float f2 = den > 0.0 ? (a2 - hK.y)/den : (a2 - hK.y <= 0.0 ? 0.0 : 1.0);
      vec3 w2 = hW*vec3(1.0, 1.0 - clamp(f1, 0.0, 1.0), 1.0 - clamp(f2, 0.0, 1.0));
      w2 /= max(w2.x + w2.y + w2.z, 1e-6);
      hW = mix(hW, w2, hK.x);
    }
    hOff = hRoot - (hW.x*r0 + hW.y*r1 + hW.z*r2);
    vec4 t5 = hTex(tb + 5), t6 = hTex(tb + 6), t7 = hTex(tb + 7), t8 = hTex(tb + 8), t9 = hTex(tb + 9), t10 = hTex(tb + 10);
    hUV = bw.x*t3.xy + bw.y*t3.zw + bw.z*t4.xy;
    hSUV = vec4(bw.x*t5.xy + bw.y*t5.zw + bw.z*t6.xy, bw.x*t6.zw + bw.y*t7.xy + bw.z*t7.zw);
    hGen = (hGM*vec4(hRoot, 1.0)).xyz;
    hPtexApply(c, dot(bw, t8.xyz), dot(bw, t9.xyz), dot(bw, t10.xyz));
  } else if(hMd == 3){
    vec4 nb = hTex(int(hB.z + 0.5) + p);
    hP1 = int(nb.x + 0.5); hP2 = int(nb.y + 0.5);
    float a = sqrt(hrn(c, 1)), b = hrn(c, 2);
    vec3 r0 = hPar(hP0, 0.0), r1 = hPar(hP1, 0.0), r2 = hPar(hP2, 0.0);
    hRoot = (1.0 - a)*r0 + a*(1.0 - b)*r1 + a*b*r2;
    hPtex(c, vec3(1.0 - a, a*(1.0 - b), a*b));
    vec3 d = vec3(length(hRoot - r0), length(hRoot - r1), length(hRoot - r2));
    float dm = max(max(d.x, d.y), max(d.z, 1e-7));
    hW = exp2(-6.0*d/dm);
    hW /= (hW.x + hW.y + hW.z);
    if(hW.y > hW.x && hW.y >= hW.z){ int q = hP0; hP0 = hP1; hP1 = q; hW = hW.yxz; vec3 t3 = r0; r0 = r1; r1 = t3; }
    else if(hW.z > hW.x && hW.z > hW.y){ int q = hP0; hP0 = hP2; hP2 = q; hW = hW.zyx; vec3 t3 = r0; r0 = r2; r2 = t3; }
    if(hK.x > 0.0){
      /* ayrılma: kök->uç yönü ana kılavuzdan farklı olan kılavuzların ağırlığı azalır */
      vec3 d0 = normalize(hPar(hP0, 1.0) - r0 + vec3(0.0, 0.0, 1e-7));
      vec3 d1 = normalize(hPar(hP1, 1.0) - r1 + vec3(0.0, 0.0, 1e-7));
      vec3 d2 = normalize(hPar(hP2, 1.0) - r2 + vec3(0.0, 0.0, 1e-7));
      float a1 = degrees(acos(clamp(dot(d0, d1), -1.0, 1.0))), a2 = degrees(acos(clamp(dot(d0, d2), -1.0, 1.0)));
      float den = hK.z - hK.y;
      float f1 = den > 0.0 ? (a1 - hK.y)/den : (a1 - hK.y <= 0.0 ? 0.0 : 1.0);
      float f2 = den > 0.0 ? (a2 - hK.y)/den : (a2 - hK.y <= 0.0 ? 0.0 : 1.0);
      vec3 w2 = hW*vec3(1.0, 1.0 - clamp(f1, 0.0, 1.0), 1.0 - clamp(f2, 0.0, 1.0));
      w2 /= max(w2.x + w2.y + w2.z, 1e-6);
      hW = mix(hW, w2, hK.x);
    }
    hOff = hRoot - (hW.x*r0 + hW.y*r1 + hW.z*r2);
  } else {
    vec3 T0 = hParVel(p, 0.0);
    vec3 u0 = hFrameU(T0), v0 = cross(T0, u0);
    float an = 6.2831853*hrn(c, 1), rr = sqrt(hrn(c, 2))*hD.x;
    hOff = (u0*cos(an) + v0*sin(an))*rr;
    hRoot = hPar(p, 0.0) + hOff;
    hPtex(c, vec3(1.0, 0.0, 0.0));
  }
}
float hLength(){
  int eo = int(hB.y + 0.5);
  return max((hW.x*hTex(eo + hP0*4).z + hW.y*hTex(eo + hP1*4).z + hW.z*hTex(eo + hP2*4).z)*hLenF, 1e-5);
}
/* değişikliklerden önceki çocuk yolu (kılavuz parametresi tl) */
vec3 hRaw(int c, float tl){
  if(hMd == 0) return hPar(c, tl);
  if(hMd >= 2) return hW.x*hPar(hP0, tl) + hW.y*hPar(hP1, tl) + hW.z*hPar(hP2, tl) + hOff;
  return hPar(hP0, tl) + hOff;
}
/* çocuk değiştiricileri, Blender sırası: kümelenme -> kıvrım -> pürüz. t: kılavuz zamanı */
vec3 hMod(int c, vec3 pos, float t, vec3 par, vec3 pvel){
  vec3 pt = pos;
  float clump = 0.0;
  if(hD.z > 1.5){
    float f = clamp(t, 0.0, 1.0)*7.0; int i0 = min(int(f), 6); float a = f - float(i0);
    float cs[8] = float[8](hH.x, hH.y, hH.z, hH.w, hI.x, hI.y, hI.z, hI.w);
    clump = 1.0 - clamp(mix(cs[i0], cs[i0 + 1], a), 0.0, 1.0);
  } else if(abs(hD.z) > 1e-4){
    float cp = hD.w < 0.0 ? 1.0 + hD.w : 1.0 + 9.0*hD.w;
    clump = hD.z > 0.0 ? hD.z*pow(max(t, 0.0), cp) : -hD.z*pow(max(1.0 - t, 0.0), cp);
  }
  clump *= hCL;
  pt = mix(pt, par, clump);
  int kt = int(hF.x + 0.5);
  float kfq = hF.z*hKF;
  if(kt != 0 && kt != 5 && kfq != 0.0){
    float amp = hF.y*hKA*(1.0 - hL.w*clump);
    float tm = clamp(t, 0.0, 1.0);
    if(hN.x != 0.0 && kt != 4) tm = hN.x < 0.0 ? pow(tm, 1.0 + hN.x) : pow(tm, 1.0/(1.0 - hN.x));
    float a = tm*kfq*3.14159265;
    float dt = hMd >= 2 ? sin(clamp(abs(a), 0.0, 3.14159265)*0.5) : 1.0;
    /* kıvrım ekseni kılavuzun döner çerçevesinde: kök çerçevesi (Z -> kök tangenti) + yol boyunca taşıma */
    vec3 T0 = hParVel(hP0, 0.0);
    vec3 kb = hArc(T0, pvel, hArc(vec3(0.0, 0.0, 1.0), T0, hM.xyz));
    vec3 kv = normalize(kb - pvel*dot(kb, pvel) + vec3(1e-7, 0.0, 0.0));
    vec3 res = pt;
    if(kt == 1) res = mix(pt, par, hL.z) + hRot(kv*amp, pvel, a);       /* curl */
    else if(kt == 2) res = pt + (par - pt)*(-amp*sin(a));                 /* radial */
    else res = pt + kv*(amp*sin(a));                                      /* wave (braid yaklaşık) */
    pt = mix(pt, res, dt);
  }
  if(hE.x > 0.0) pt += hE.x*hRF*hTurb3(hRoot*t/max(hE.y, 1e-4));
  if(hK.w > 0.0){
    vec3 rv = vec3(hrn(c, 14), hrn(c, 15), hrn(c, 16));
    if(hL.y == 0.0 || abs(-1.5 + rv.x + rv.y + rv.z) >= 1.5*hL.y) pt += hK.w*hRF*hTurb3(rv*t/max(hL.x, 1e-4));
  }
  if(hE.z > 0.0){
    vec3 rw = vec3(hrn(c, 14), hrn(c, 15), hrn(c, 16))*2.0 - 1.0;
    pt += hE.z*hRF*pow(max(t, 0.0), hE.w)*rw;
  }
  return pt;
}
/* spiral kıvrım: saç ucuna eklenen logaritmik spiral r = a*exp(b*theta); noktaları uç zamanıyla değiştirilir */
vec3 hSpiral(int c, float s){
  float L = hLenF;
  float e = 1.0/(hA.y - 1.0);
  vec3 tip = hRaw(c, L);
  vec3 dir = normalize(tip - hRaw(c, max(L - e, 0.0)) + vec3(0.0, 0.0, 1e-9));
  vec3 kv = normalize(hM.xyz - dir*dot(hM.xyz, dir) + vec3(1e-7, 0.0, 0.0));
  if(hM.w > 0.0) kv = hRot(kv, dir, hM.w*(hrn(c, 17)*2.0 - 1.0)*3.14159265);
  float amp = hF.y*hKA*(1.0 - hN.y*hrn(c, 18));
  float b = hN.x*(1.0 + sqrt(5.0))/3.14159265*0.25;
  float sa = (b != 0.0 ? atan(1.0/b) : -1.5707963) + (b > 0.0 ? -1.5707963 : 1.5707963);
  float th = hF.z*hKF*s*6.2831853;
  float r = amp*exp(b*th);
  if(amp < 0.0) th = -th;
  vec3 ax = normalize(cross(dir, kv) + vec3(1e-9, 0.0, 0.0));
  vec3 v = hRot(-r*kv, ax, th) + amp*kv;
  v = hRot(v, ax, -sa);
  return hMod(c, tip + v, L, hPar(hP0, L), hParVel(hP0, L));
}
float hSpiralN(){ return (int(hF.x + 0.5) == 5 && hMd != 0 && hF.y != 0.0) ? hN.z : 0.0; }
/* sürekli nokta indeksi u: [0, K-1] ana yol, (K-1, K-1+E] spiral */
vec3 hAt(int c, float u){
  float Km = hA.y - 1.0;
  float E = hSpiralN();
  if(u <= Km || E < 0.5){
    float tl = clamp(u/Km, 0.0, 1.0)*hLenF;
    vec3 raw = hRaw(c, tl);
    if(hMd == 0) return raw;
    return hMod(c, raw, tl, hPar(hP0, tl), hParVel(hP0, tl));
  }
  return hSpiral(c, clamp((u - Km)/E, 0.0, 1.0));
}
void main(){
  int c = gl_InstanceID + int(hB.w + 0.5);
  hSetup(c);
  hAttrSetup();
  float NU = hA.y - 1.0 + hSpiralN();
  float u = min(pos.x, NU);
  float t = u/NU;
  float side = pos.y*2.0 - 1.0;
  vec3 p0 = hAt(c, u);
  vec3 T = normalize(hAt(c, min(u + 0.5, NU)) - hAt(c, max(u - 0.5, 0.0)) + vec3(0.0, 0.0, 1e-9));
  vec3 E = hG.w > 0.5 ? hG.xyz - p0 : hG.xyz;
  float dist = hG.w > 0.5 ? length(E) : 1.0;
  vec3 V = normalize(E + vec3(0.0, 0.0, 1e-9));
  vec3 S = normalize(cross(T, V) + vec3(1e-9, 0.0, 0.0));
  /* olasılıksal saydamlık: tel başına alan A = gerçek çap * LOD çarpanı; çizim kalınlığı W >= 1 piksel,
     opaklık a = A / W (<= hO.x). Örnekler boyunca birikince yarı saydam, katmanlı bir saç bulutu oluşur. */
  float dTrue = mix(hC.x, hC.y, pow(max(t, 0.0), exp2(hC.z*2.0)));
  float Aw = dTrue*hC.w;
  float d = max(max(dist*hF.w, Aw/max(hO.x, 0.05)), 1e-7);
  float hAlpha = clamp(Aw/d, 0.0, 1.0);
  vec3 w = p0 + S*(side*0.5*d);
  vec3 Vp = normalize(V - T*dot(V, T) + vec3(0.0, 0.0, 1e-9));
  wpos = w;
  vec3 Nc = normalize(S*(side*0.8) + Vp*0.6);
  /* Kajiya-Kay yaygın terimi baskın ışık için: tangente dik, ışığa dönük normal -> N.L = sin(T, L) */
  vec3 Ld = hJ.w > 0.5 ? normalize(hJ.xyz - p0) : hJ.xyz;
  vec3 Lp = Ld - T*dot(Ld, T);
  float lp = length(Lp);
  wnor = Nc;   /* saç ışığı ışık geçişinde tangentten hesaplanır; malzeme için silindirik normal yeterli */
  vuv = hUV;
  vA = vec4(hGen, 0.0);
  vB = vec4(0.25, 0.25, 0.25, hAlpha);   /* .w: telin opaklığı (fragment'te olasılıksal kesme) */
  vD = hAttrA; vE = hAttrB;   /* kökte örneklenmiş malzeme öznitelikleri (G_attr, G_attr2) */
  vC = vec4(t, hrn(c, 12), hLength(), 1.0);
  lpos = w; lnor = T;   /* saç: lnor = tangent (G-buffer'a yazılır) */
  gl_Position = ak.viewProj * vec4(w, 1.0);
  if(!hAlive) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);   /* yoğunluk dokusunun elediği çocuk: kırpma dışına */
}
)AKISGL";
inline const char* HAIR_VS_SHADOW = R"AKISGL(vec3 wpos; vec3 wnor; vec2 vuv; vec4 vA; vec4 vB; vec4 vC; vec3 lpos; vec3 lnor; vec4 vD; vec2 vE;

uint hxh(uint x){ x ^= x >> 16u; x *= 0x2C1B3C6Du; x ^= x >> 12u; x *= 0x297A2D39u; x ^= x >> 15u; return x; }
float hrn(int c, int k){ return float(hxh(uint(c)*2654435769u + uint(k)*40503u + 12345u) & 0xFFFFFFu)/16777215.0; }
/* değer gürültüsü: tamsayı ızgara köşelerinde karışım + yumuşatılmış trilineer aradeğer */
float hLat(ivec3 i){ return float(hxh(uint(i.x)*73856093u ^ uint(i.y)*19349663u ^ uint(i.z)*83492791u) & 0xFFFFu)/65535.0; }
float hVN(vec3 x){
  vec3 f0 = floor(x); ivec3 i = ivec3(f0); vec3 f = x - f0; f = f*f*(3.0 - 2.0*f);
  float a = mix(mix(hLat(i), hLat(i + ivec3(1, 0, 0)), f.x), mix(hLat(i + ivec3(0, 1, 0)), hLat(i + ivec3(1, 1, 0)), f.x), f.y);
  float b = mix(mix(hLat(i + ivec3(0, 0, 1)), hLat(i + ivec3(1, 0, 1)), f.x), mix(hLat(i + ivec3(0, 1, 1)), hLat(i + ivec3(1, 1, 1)), f.x), f.y);
  return mix(a, b, f.z);
}
float hTurb(vec3 x){ return (hVN(x) + 0.5*hVN(x*2.0 + 3.1))/1.5; }
/* [-1,1] türbülans; değer gürültüsünün dağılımı gradyan gürültüsünden geniş olduğundan genlik ~0.6 ile eşitlenir */
vec3 hTurb3(vec3 q){ return (vec3(hTurb(q), hTurb(q.yzx + 17.0), hTurb(q.zxy + 41.0))*2.0 - 1.0)*0.6; }
vec4 hTex(int i){ return texelFetch(hairTex, ivec2(i % 4096, i / 4096), 0); }
/* kılavuz eğrisi, parametre t in [0,1] */
vec3 hPar(int p, float t){
  int K = int(hA.y + 0.5);
  float f = clamp(t, 0.0, 1.0)*float(K - 1);
  int k0 = min(int(f), K - 2);
  int b = int(hB.x + 0.5) + p*K;
  return mix(hTex(b + k0).xyz, hTex(b + k0 + 1).xyz, f - float(k0));
}
vec3 hParVel(int p, float t){
  float e = 0.5/(hA.y - 1.0);
  return normalize(hPar(p, min(t + e, 1.0)) - hPar(p, max(t - e, 0.0)) + vec3(0.0, 0.0, 1e-9));
}
vec3 hRot(vec3 v, vec3 ax, float a){ return v*cos(a) + cross(ax, v)*sin(a) + ax*dot(ax, v)*(1.0 - cos(a)); }
/* a birim vektörünü b'ye götüren en kısa yay dönüşünü v'ye uygula */
vec3 hArc(vec3 a, vec3 b, vec3 v){
  vec3 ax = cross(a, b); float sn = length(ax), cs = dot(a, b);
  if(sn < 1e-6) return cs > 0.0 ? v : -v;
  return hRot(v, ax/sn, atan(sn, cs));
}
vec3 hFrameU(vec3 T){ vec3 r = abs(T.z) < 0.9 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0); return normalize(cross(T, r)); }
int hMd; int hP0; int hP1; int hP2; vec3 hW; vec3 hRoot; vec3 hOff;
/* çocuk başına doku/grup parametreleri (Blender'daki ParticleTexture karşılığı) */
vec2 hUV; vec3 hGen; vec4 hSUV; float hLenF; float hKF; float hKA; float hCL; float hRF; bool hAlive;
float hBlendTex(float out_, float val, float fac, float mode, float def_){
  float fact = val*fac;
  if(mode < 0.5) return fact*def_ + (1.0 - fact)*out_;            /* karışım */
  if(mode < 1.5) return (1.0 - fac + fact*def_)*out_;             /* çarpım */
  if(mode < 2.5) return fact*def_ + out_;                         /* toplama */
  return -fact*def_ + out_;                                       /* çıkarma */
}
float hWarp(float x){ return clamp(x < 0.0 ? 1.0 + x : x, 0.0, 1.0); }
/* çocuğun doku ve köşe grubu etkileri: uzunluk = (1 - rastgele uzunluk) * çocuk uzunluğu, ardından doku slotları */
void hPtexApply(int c, float vgD, float vgL, float vgC);
void hPtex(int c, vec3 bw){
  int eo = int(hB.y + 0.5);
  vec4 a0 = hTex(eo + hP0*4), a1 = hTex(eo + hP1*4), a2 = hTex(eo + hP2*4);
  vec4 b0 = hTex(eo + hP0*4 + 1), b1 = hTex(eo + hP1*4 + 1), b2 = hTex(eo + hP2*4 + 1);
  vec4 s0 = hTex(eo + hP0*4 + 2), s1 = hTex(eo + hP1*4 + 2), s2 = hTex(eo + hP2*4 + 2);
  vec4 c0 = hTex(eo + hP0*4 + 3), c1 = hTex(eo + hP1*4 + 3), c2 = hTex(eo + hP2*4 + 3);
  hUV = bw.x*a0.xy + bw.y*a1.xy + bw.z*a2.xy;
  hGen = bw.x*b0.xyz + bw.y*b1.xyz + bw.z*b2.xyz;
  hSUV = bw.x*s0 + bw.y*s1 + bw.z*s2;
  hPtexApply(c, bw.x*a0.w + bw.y*a1.w + bw.z*a2.w, bw.x*b0.w + bw.y*b1.w + bw.z*b2.w, bw.x*c0.x + bw.y*c1.x + bw.z*c2.x);
}
void hPtexApply(int c, float vgD, float vgL, float vgC){
  hLenF = 1.0; hKF = 1.0; hKA = 1.0; hCL = 1.0; hRF = 1.0; hAlive = true;
  if(hMd == 0) return;
  float ex = 1.0;
  hLenF = 1.0 - hP.x*hrn(c, 26);
  if(hP.z < hrn(c, 27)) hLenF *= hP.y;
  if(hP.w > 0.5){
    float v = textureLod(hMap0, hSUV.xy, 0.0).r;
    ex = hBlendTex(ex, v, hS0a.x, hS0a.w, hS0b.w);
    hLenF = hBlendTex(hLenF, v, hS0a.y, hS0a.w, hS0b.w);
    hKF = hBlendTex(hKF, v, hS0a.z, hS0a.w, hS0b.w);
    hKA = hBlendTex(hKA, v, hS0b.x, hS0a.w, hS0b.w);
    hCL = hBlendTex(hCL, v, hS0b.y, hS0a.w, hS0b.w);
    hRF = hBlendTex(hRF, v, hS0b.z, hS0a.w, hS0b.w);
  }
  if(hP.w > 1.5){
    float v = textureLod(hMap1, hSUV.zw, 0.0).r;
    ex = hBlendTex(ex, v, hS1a.x, hS1a.w, hS1b.w);
    hLenF = hBlendTex(hLenF, v, hS1a.y, hS1a.w, hS1b.w);
    hKF = hBlendTex(hKF, v, hS1a.z, hS1a.w, hS1b.w);
    hKA = hBlendTex(hKA, v, hS1b.x, hS1a.w, hS1b.w);
    hCL = hBlendTex(hCL, v, hS1b.y, hS1a.w, hS1b.w);
    hRF = hBlendTex(hRF, v, hS1b.z, hS1a.w, hS1b.w);
  }
  hLenF = clamp(hLenF, 0.0, 1.0)*vgL;
  hCL = hWarp(hCL)*vgC; hKA = hWarp(hKA); hKF = hWarp(hKF); hRF = hWarp(hRF);
  ex = hWarp(ex)*vgD;
  hAlive = ex >= hrn(c, 24) && hLenF > 1e-4;
}

/* malzeme öznitelikleri: kılavuz başına 2 texel (hQ.z bölümün başı; 0 = yok), çocukta kılavuz ağırlıklarıyla karışır */
vec4 hAttrA = vec4(0.25); vec2 hAttrB = vec2(0.25);
void hAttrSetup(){
  int ao = int(hQ.z + 0.5);
  if(ao <= 0) return;
  vec4 a = hW.x*hTex(ao + hP0*2) + hW.y*hTex(ao + hP1*2) + hW.z*hTex(ao + hP2*2);
  vec4 b = hW.x*hTex(ao + hP0*2 + 1) + hW.y*hTex(ao + hP1*2 + 1) + hW.z*hTex(ao + hP2*2 + 1);
  hAttrA = a; hAttrB = b.xy;
}
/* Çocuk kurulumu.
   aradeğer: kök, üç kılavuz kökü arasında rastgele bir noktadır; ağırlıklar köke uzaklıkla w = 2^(-6 d / d_max),
   en yakın kılavuz başa alınır (kümelenme hedefi). Yol = ağırlıklı kılavuz şekli + (kök - ağırlıklı kılavuz kökü).
   basit: kılavuz çevresinde, kılavuzun kök çerçevesinde sabit ofset. */
void hSetup(int c){
  int P = int(hA.x + 0.5); hMd = int(hA.w + 0.5);
  hW = vec3(1.0, 0.0, 0.0); hOff = vec3(0.0);
  if(hMd == 0){ hP0 = c; hP1 = c; hP2 = c; hRoot = hPar(c, 0.0); hPtex(c, vec3(1.0, 0.0, 0.0)); return; }
  int p = c % P; hP0 = p; hP1 = p; hP2 = p;
  if(hMd == 2){
    /* yüzey dağılımı: alan CDF'inde ikili arama ile üçgen, içinde düzgün rastgele nokta */
    int so = int(hQ.x + 0.5), T = int(hQ.y + 0.5);
    float rr = hrn(c, 30);
    int lo = 0, hi = T - 1;
    for(int it = 0; it < 24 && lo < hi; it++){
      int mid = (lo + hi)/2;
      if(hTex(so + mid*11).w < rr) lo = mid + 1; else hi = mid;
    }
    int tb = so + lo*11;
    vec4 t0 = hTex(tb), t1 = hTex(tb + 1), t2 = hTex(tb + 2), t3 = hTex(tb + 3), t4 = hTex(tb + 4);
    float a = sqrt(hrn(c, 1)), b = hrn(c, 2);
    vec3 bw = vec3(1.0 - a, a*(1.0 - b), a*b);
    hRoot = bw.x*t0.xyz + bw.y*t1.xyz + bw.z*t2.xyz;
    hP0 = int(t1.w + 0.5); hP1 = int(t2.w + 0.5); hP2 = int(t4.z + 0.5);
    vec3 r0 = hPar(hP0, 0.0), r1 = hPar(hP1, 0.0), r2 = hPar(hP2, 0.0);
    vec3 d = vec3(length(hRoot - r0), length(hRoot - r1), length(hRoot - r2));
    float dm = max(max(d.x, d.y), max(d.z, 1e-7));
    hW = exp2(-6.0*d/dm);
    hW /= (hW.x + hW.y + hW.z);
    if(hW.y > hW.x && hW.y >= hW.z){ int q = hP0; hP0 = hP1; hP1 = q; hW = hW.yxz; vec3 t3_ = r0; r0 = r1; r1 = t3_; }
    else if(hW.z > hW.x && hW.z > hW.y){ int q = hP0; hP0 = hP2; hP2 = q; hW = hW.zyx; vec3 t3_ = r0; r0 = r2; r2 = t3_; }
    if(hK.x > 0.0){
      vec3 d0 = normalize(hPar(hP0, 1.0) - r0 + vec3(0.0, 0.0, 1e-7));
      vec3 d1 = normalize(hPar(hP1, 1.0) - r1 + vec3(0.0, 0.0, 1e-7));
      vec3 d2 = normalize(hPar(hP2, 1.0) - r2 + vec3(0.0, 0.0, 1e-7));
      float a1 = degrees(acos(clamp(dot(d0, d1), -1.0, 1.0))), a2 = degrees(acos(clamp(dot(d0, d2), -1.0, 1.0)));
      float den = hK.z - hK.y;
      float f1 = den > 0.0 ? (a1 - hK.y)/den : (a1 - hK.y <= 0.0 ? 0.0 : 1.0);
      float f2 = den > 0.0 ? (a2 - hK.y)/den : (a2 - hK.y <= 0.0 ? 0.0 : 1.0);
      vec3 w2 = hW*vec3(1.0, 1.0 - clamp(f1, 0.0, 1.0), 1.0 - clamp(f2, 0.0, 1.0));
      w2 /= max(w2.x + w2.y + w2.z, 1e-6);
      hW = mix(hW, w2, hK.x);
    }
    hOff = hRoot - (hW.x*r0 + hW.y*r1 + hW.z*r2);
    vec4 t5 = hTex(tb + 5), t6 = hTex(tb + 6), t7 = hTex(tb + 7), t8 = hTex(tb + 8), t9 = hTex(tb + 9), t10 = hTex(tb + 10);
    hUV = bw.x*t3.xy + bw.y*t3.zw + bw.z*t4.xy;
    hSUV = vec4(bw.x*t5.xy + bw.y*t5.zw + bw.z*t6.xy, bw.x*t6.zw + bw.y*t7.xy + bw.z*t7.zw);
    hGen = (hGM*vec4(hRoot, 1.0)).xyz;
    hPtexApply(c, dot(bw, t8.xyz), dot(bw, t9.xyz), dot(bw, t10.xyz));
  } else if(hMd == 3){
    vec4 nb = hTex(int(hB.z + 0.5) + p);
    hP1 = int(nb.x + 0.5); hP2 = int(nb.y + 0.5);
    float a = sqrt(hrn(c, 1)), b = hrn(c, 2);
    vec3 r0 = hPar(hP0, 0.0), r1 = hPar(hP1, 0.0), r2 = hPar(hP2, 0.0);
    hRoot = (1.0 - a)*r0 + a*(1.0 - b)*r1 + a*b*r2;
    hPtex(c, vec3(1.0 - a, a*(1.0 - b), a*b));
    vec3 d = vec3(length(hRoot - r0), length(hRoot - r1), length(hRoot - r2));
    float dm = max(max(d.x, d.y), max(d.z, 1e-7));
    hW = exp2(-6.0*d/dm);
    hW /= (hW.x + hW.y + hW.z);
    if(hW.y > hW.x && hW.y >= hW.z){ int q = hP0; hP0 = hP1; hP1 = q; hW = hW.yxz; vec3 t3 = r0; r0 = r1; r1 = t3; }
    else if(hW.z > hW.x && hW.z > hW.y){ int q = hP0; hP0 = hP2; hP2 = q; hW = hW.zyx; vec3 t3 = r0; r0 = r2; r2 = t3; }
    if(hK.x > 0.0){
      /* ayrılma: kök->uç yönü ana kılavuzdan farklı olan kılavuzların ağırlığı azalır */
      vec3 d0 = normalize(hPar(hP0, 1.0) - r0 + vec3(0.0, 0.0, 1e-7));
      vec3 d1 = normalize(hPar(hP1, 1.0) - r1 + vec3(0.0, 0.0, 1e-7));
      vec3 d2 = normalize(hPar(hP2, 1.0) - r2 + vec3(0.0, 0.0, 1e-7));
      float a1 = degrees(acos(clamp(dot(d0, d1), -1.0, 1.0))), a2 = degrees(acos(clamp(dot(d0, d2), -1.0, 1.0)));
      float den = hK.z - hK.y;
      float f1 = den > 0.0 ? (a1 - hK.y)/den : (a1 - hK.y <= 0.0 ? 0.0 : 1.0);
      float f2 = den > 0.0 ? (a2 - hK.y)/den : (a2 - hK.y <= 0.0 ? 0.0 : 1.0);
      vec3 w2 = hW*vec3(1.0, 1.0 - clamp(f1, 0.0, 1.0), 1.0 - clamp(f2, 0.0, 1.0));
      w2 /= max(w2.x + w2.y + w2.z, 1e-6);
      hW = mix(hW, w2, hK.x);
    }
    hOff = hRoot - (hW.x*r0 + hW.y*r1 + hW.z*r2);
  } else {
    vec3 T0 = hParVel(p, 0.0);
    vec3 u0 = hFrameU(T0), v0 = cross(T0, u0);
    float an = 6.2831853*hrn(c, 1), rr = sqrt(hrn(c, 2))*hD.x;
    hOff = (u0*cos(an) + v0*sin(an))*rr;
    hRoot = hPar(p, 0.0) + hOff;
    hPtex(c, vec3(1.0, 0.0, 0.0));
  }
}
float hLength(){
  int eo = int(hB.y + 0.5);
  return max((hW.x*hTex(eo + hP0*4).z + hW.y*hTex(eo + hP1*4).z + hW.z*hTex(eo + hP2*4).z)*hLenF, 1e-5);
}
/* değişikliklerden önceki çocuk yolu (kılavuz parametresi tl) */
vec3 hRaw(int c, float tl){
  if(hMd == 0) return hPar(c, tl);
  if(hMd >= 2) return hW.x*hPar(hP0, tl) + hW.y*hPar(hP1, tl) + hW.z*hPar(hP2, tl) + hOff;
  return hPar(hP0, tl) + hOff;
}
/* çocuk değiştiricileri, Blender sırası: kümelenme -> kıvrım -> pürüz. t: kılavuz zamanı */
vec3 hMod(int c, vec3 pos, float t, vec3 par, vec3 pvel){
  vec3 pt = pos;
  float clump = 0.0;
  if(hD.z > 1.5){
    float f = clamp(t, 0.0, 1.0)*7.0; int i0 = min(int(f), 6); float a = f - float(i0);
    float cs[8] = float[8](hH.x, hH.y, hH.z, hH.w, hI.x, hI.y, hI.z, hI.w);
    clump = 1.0 - clamp(mix(cs[i0], cs[i0 + 1], a), 0.0, 1.0);
  } else if(abs(hD.z) > 1e-4){
    float cp = hD.w < 0.0 ? 1.0 + hD.w : 1.0 + 9.0*hD.w;
    clump = hD.z > 0.0 ? hD.z*pow(max(t, 0.0), cp) : -hD.z*pow(max(1.0 - t, 0.0), cp);
  }
  clump *= hCL;
  pt = mix(pt, par, clump);
  int kt = int(hF.x + 0.5);
  float kfq = hF.z*hKF;
  if(kt != 0 && kt != 5 && kfq != 0.0){
    float amp = hF.y*hKA*(1.0 - hL.w*clump);
    float tm = clamp(t, 0.0, 1.0);
    if(hN.x != 0.0 && kt != 4) tm = hN.x < 0.0 ? pow(tm, 1.0 + hN.x) : pow(tm, 1.0/(1.0 - hN.x));
    float a = tm*kfq*3.14159265;
    float dt = hMd >= 2 ? sin(clamp(abs(a), 0.0, 3.14159265)*0.5) : 1.0;
    /* kıvrım ekseni kılavuzun döner çerçevesinde: kök çerçevesi (Z -> kök tangenti) + yol boyunca taşıma */
    vec3 T0 = hParVel(hP0, 0.0);
    vec3 kb = hArc(T0, pvel, hArc(vec3(0.0, 0.0, 1.0), T0, hM.xyz));
    vec3 kv = normalize(kb - pvel*dot(kb, pvel) + vec3(1e-7, 0.0, 0.0));
    vec3 res = pt;
    if(kt == 1) res = mix(pt, par, hL.z) + hRot(kv*amp, pvel, a);       /* curl */
    else if(kt == 2) res = pt + (par - pt)*(-amp*sin(a));                 /* radial */
    else res = pt + kv*(amp*sin(a));                                      /* wave (braid yaklaşık) */
    pt = mix(pt, res, dt);
  }
  if(hE.x > 0.0) pt += hE.x*hRF*hTurb3(hRoot*t/max(hE.y, 1e-4));
  if(hK.w > 0.0){
    vec3 rv = vec3(hrn(c, 14), hrn(c, 15), hrn(c, 16));
    if(hL.y == 0.0 || abs(-1.5 + rv.x + rv.y + rv.z) >= 1.5*hL.y) pt += hK.w*hRF*hTurb3(rv*t/max(hL.x, 1e-4));
  }
  if(hE.z > 0.0){
    vec3 rw = vec3(hrn(c, 14), hrn(c, 15), hrn(c, 16))*2.0 - 1.0;
    pt += hE.z*hRF*pow(max(t, 0.0), hE.w)*rw;
  }
  return pt;
}
/* spiral kıvrım: saç ucuna eklenen logaritmik spiral r = a*exp(b*theta); noktaları uç zamanıyla değiştirilir */
vec3 hSpiral(int c, float s){
  float L = hLenF;
  float e = 1.0/(hA.y - 1.0);
  vec3 tip = hRaw(c, L);
  vec3 dir = normalize(tip - hRaw(c, max(L - e, 0.0)) + vec3(0.0, 0.0, 1e-9));
  vec3 kv = normalize(hM.xyz - dir*dot(hM.xyz, dir) + vec3(1e-7, 0.0, 0.0));
  if(hM.w > 0.0) kv = hRot(kv, dir, hM.w*(hrn(c, 17)*2.0 - 1.0)*3.14159265);
  float amp = hF.y*hKA*(1.0 - hN.y*hrn(c, 18));
  float b = hN.x*(1.0 + sqrt(5.0))/3.14159265*0.25;
  float sa = (b != 0.0 ? atan(1.0/b) : -1.5707963) + (b > 0.0 ? -1.5707963 : 1.5707963);
  float th = hF.z*hKF*s*6.2831853;
  float r = amp*exp(b*th);
  if(amp < 0.0) th = -th;
  vec3 ax = normalize(cross(dir, kv) + vec3(1e-9, 0.0, 0.0));
  vec3 v = hRot(-r*kv, ax, th) + amp*kv;
  v = hRot(v, ax, -sa);
  return hMod(c, tip + v, L, hPar(hP0, L), hParVel(hP0, L));
}
float hSpiralN(){ return (int(hF.x + 0.5) == 5 && hMd != 0 && hF.y != 0.0) ? hN.z : 0.0; }
/* sürekli nokta indeksi u: [0, K-1] ana yol, (K-1, K-1+E] spiral */
vec3 hAt(int c, float u){
  float Km = hA.y - 1.0;
  float E = hSpiralN();
  if(u <= Km || E < 0.5){
    float tl = clamp(u/Km, 0.0, 1.0)*hLenF;
    vec3 raw = hRaw(c, tl);
    if(hMd == 0) return raw;
    return hMod(c, raw, tl, hPar(hP0, tl), hParVel(hP0, tl));
  }
  return hSpiral(c, clamp((u - Km)/E, 0.0, 1.0));
}
void main(){
  int c = gl_InstanceID + int(hB.w + 0.5);
  hSetup(c);
  hAttrSetup();
  float NU = hA.y - 1.0 + hSpiralN();
  float u = min(pos.x, NU);
  float t = u/NU;
  float side = pos.y*2.0 - 1.0;
  vec3 p0 = hAt(c, u);
  vec3 T = normalize(hAt(c, min(u + 0.5, NU)) - hAt(c, max(u - 0.5, 0.0)) + vec3(0.0, 0.0, 1e-9));
  vec3 E = hG.w > 0.5 ? hG.xyz - p0 : hG.xyz;
  float dist = hG.w > 0.5 ? length(E) : 1.0;
  vec3 V = normalize(E + vec3(0.0, 0.0, 1e-9));
  vec3 S = normalize(cross(T, V) + vec3(1e-9, 0.0, 0.0));
  /* olasılıksal saydamlık: tel başına alan A = gerçek çap * LOD çarpanı; çizim kalınlığı W >= 1 piksel,
     opaklık a = A / W (<= hO.x). Örnekler boyunca birikince yarı saydam, katmanlı bir saç bulutu oluşur. */
  float dTrue = mix(hC.x, hC.y, pow(max(t, 0.0), exp2(hC.z*2.0)));
  float Aw = dTrue*hC.w;
  float d = max(max(dist*hF.w, Aw/max(hO.x, 0.05)), 1e-7);
  float hAlpha = clamp(Aw/d, 0.0, 1.0);
  vec3 w = p0 + S*(side*0.5*d);
  vec3 Vp = normalize(V - T*dot(V, T) + vec3(0.0, 0.0, 1e-9));
  wpos = w;
  vec3 Nc = normalize(S*(side*0.8) + Vp*0.6);
  /* Kajiya-Kay yaygın terimi baskın ışık için: tangente dik, ışığa dönük normal -> N.L = sin(T, L) */
  vec3 Ld = hJ.w > 0.5 ? normalize(hJ.xyz - p0) : hJ.xyz;
  vec3 Lp = Ld - T*dot(Ld, T);
  float lp = length(Lp);
  wnor = Nc;   /* saç ışığı ışık geçişinde tangentten hesaplanır; malzeme için silindirik normal yeterli */
  vuv = hUV;
  vA = vec4(hGen, 0.0);
  vB = vec4(0.25, 0.25, 0.25, hAlpha);   /* .w: telin opaklığı (fragment'te olasılıksal kesme) */
  vD = hAttrA; vE = hAttrB;   /* kökte örneklenmiş malzeme öznitelikleri (G_attr, G_attr2) */
  vC = vec4(t, hrn(c, 12), hLength(), 1.0);
  lpos = w; lnor = T;   /* saç: lnor = tangent (G-buffer'a yazılır) */
  gl_Position = lightVP * vec4(w, 1.0);
  if(!hAlive) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);   /* yoğunluk dokusunun elediği çocuk: kırpma dışına */
}
)AKISGL";
inline const char* HAIR_BASIC_FS = R"AKISGL(
void main(){
  uint hq = uint(gl_FragCoord.x)*1973u + uint(gl_FragCoord.y)*9277u + uint(ak.frame.x)*26699u + uint(vC.y*65535.0)*7919u;
  hq = (hq ^ (hq >> 15u))*0x2C1B3C6Du; hq = (hq ^ (hq >> 12u))*0x297A2D39u; hq ^= hq >> 15u;
  if(float(hq & 0xFFFFu)/65535.0 >= vB.w) discard;
  vec3 n = normalize(wnor);
  out0 = vec4(mBase.rgb, clamp(mPar.x, 0.0, 1.0));
  out1 = vec4(normalize(lnor), -2.0);
  out2 = vec4(max(mEmit.rgb, vec3(0.0)), 0.5);
  out3 = vec4(wpos, 1.0);
}
)AKISGL";
inline const char* HAIR_BLUR = R"AKISGL(
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 rs = ivec2(ak.res.xy);
  if(px.x >= rs.x || px.y >= rs.y) return;
  vec4 c = texelFetch(colorIn, px, 0);
  vec4 n = texelFetch(gN, px, 0);
  vec4 p = texelFetch(gP, px, 0);
  if(n.w > -1.5 || p.w < 0.5){ imageStore(colorOut, px, c); return; }
  vec3 cam = ak.camPos.xyz;
  vec3 P = p.xyz, T = normalize(n.xyz);
  float depth = length(P - cam);
  vec4 a = ak.viewProj*vec4(P, 1.0), b = ak.viewProj*vec4(P + T*0.01*depth, 1.0);
  vec2 d = (b.xy/b.w - a.xy/a.w)*ak.res.xy*0.5;
  float dl = length(d);
  vec2 t2 = dl > 1e-5 ? d/dl : vec2(1.0, 0.0), n2 = vec2(-t2.y, t2.x);
  float stp = max(1.0, ak.res.y/1080.0)*0.75*blurAmt;
  vec3 acc = c.rgb; float ws = 1.0;
  for(int k = 0; k < 14; k++){
    int i = k/2 + 1; float sg = (k & 1) == 0 ? 1.0 : -1.0;
    bool across = i > 6;
    vec2 off = across ? n2*sg*float(i - 6) : t2*sg*float(i)*stp;
    ivec2 q = ivec2(vec2(px) + off + 0.5);
    if(any(lessThan(q, ivec2(0))) || any(greaterThanEqual(q, rs))) continue;
    vec4 nq = texelFetch(gN, q, 0);
    if(nq.w > -1.5) continue;
    vec4 pq = texelFetch(gP, q, 0);
    if(abs(length(pq.xyz - cam) - depth) > 0.02*depth) continue;
    float fi = across ? 0.0 : float(i);
    float w = (across ? 0.45 : exp(-fi*fi/18.0))*(0.25 + 0.75*abs(dot(normalize(nq.xyz), T)));
    acc += texelFetch(colorIn, q, 0).rgb*w; ws += w;
  }
  imageStore(colorOut, px, vec4(acc/ws, c.a));
}
)AKISGL";
constexpr int MAX_LIGHTS = 16;
constexpr int MAX_SHADOW = 32;
constexpr int MAX_VOL = 8;
inline const char* NG_LIB = R"AKISGL(
#define PI 3.14159265359
uint nk_h(uint x){ x ^= x >> 15; x *= 0x2C1B3C6Du; x ^= x >> 12; x *= 0x297A2D39u; x ^= x >> 15; return x; }
uint nk_h3i(ivec3 c){ return nk_h(uint(c.x) ^ nk_h(uint(c.y) ^ nk_h(uint(c.z) + 0x51ED27u))); }
float nk_u(uint h){ return float(h >> 8)*(1.0/16777216.0); }
vec3 nk_hash33(vec3 p){ uint h = nk_h3i(ivec3(floor(p))); uint h2 = nk_h(h); return vec3(nk_u(h), nk_u(h2), nk_u(nk_h(h2))); }
float nk_hash13(vec3 p){ return nk_u(nk_h3i(ivec3(floor(p)))); }
/* kafes köşesine bağlı rastgele gradyan (tablosuz; hash bitlerinden) */
vec3 nk_gvec(ivec3 c){
  uint h = nk_h3i(c);
  vec3 g = vec3(float(h & 2047u), float((h >> 11) & 2047u), float((h >> 22) & 1023u)*2.0)/1023.5 - 1.0;
  return g*inversesqrt(max(dot(g, g), 1e-6));
}
/* gradyan gürültüsü, ~[-1,1] */
float nk_gnoise(vec3 p){
  ivec3 i = ivec3(floor(p)); vec3 f = p - floor(p);
  vec3 w = f*f*f*(f*(f*6.0 - 15.0) + 10.0);
  float v[8];
  for(int k=0;k<8;k++){
    ivec3 o = ivec3(k & 1, (k >> 1) & 1, (k >> 2) & 1);
    v[k] = dot(nk_gvec(i + o), f - vec3(o));
  }
  float x0 = mix(v[0], v[1], w.x), x1 = mix(v[2], v[3], w.x), x2 = mix(v[4], v[5], w.x), x3 = mix(v[6], v[7], w.x);
  return mix(mix(x0, x1, w.y), mix(x2, x3, w.y), w.z)*1.6;
}
float nk_snoise(vec3 p){ return clamp(nk_gnoise(p), -1.0, 1.0); }
/* fraktal toplam: tam oktavlar + kesirli son oktav; sonuç [0,1] */
float nk_fbm_raw(vec3 p, float detail, float rough, float lac){
  detail = clamp(detail, 0.0, 10.0);
  float g = clamp(rough, 0.0, 1.0);
  float total = 0.0, amp = 1.0, freq = 1.0;
  int full = int(detail);
  for(int i=0;i<=11;i++){
    float k = i <= full ? 1.0 : (i == full + 1 ? detail - float(full) : 0.0);
    if(k <= 0.0) break;
    total += nk_snoise(p*freq)*amp*k;
    amp *= g; freq *= lac;
  }
  return total;
}
float nk_fbm(vec3 p, float detail, float rough, float lac){
  detail = clamp(detail, 0.0, 10.0);
  float g = clamp(rough, 0.0, 1.0);
  float total = 0.0, wsum = 0.0, amp = 1.0, freq = 1.0;
  int full = int(detail);
  for(int i=0;i<=11;i++){
    float k = i <= full ? 1.0 : (i == full + 1 ? detail - float(full) : 0.0);
    if(k <= 0.0) break;
    total += nk_snoise(p*freq)*amp*k;
    wsum += amp*k;
    amp *= g; freq *= lac;
  }
  return 0.5 + 0.5*total/max(wsum, 1e-6);
}
float nk_noise_tex_raw(vec3 p, float scale, float detail, float rough, float lac, float dist, out vec3 col){
  p *= scale;
  if(dist != 0.0) p += vec3(nk_snoise(p + vec3(12.3, 45.1, 78.4)), nk_snoise(p + vec3(91.7, 23.2, 54.6)), nk_snoise(p + vec3(37.9, 68.3, 15.8)))*dist;
  float f = nk_fbm_raw(p, detail, rough, lac);
  col = vec3(f, nk_fbm_raw(p + vec3(31.4, 15.9, 26.5), detail, rough, lac), nk_fbm_raw(p + vec3(53.5, 89.7, 93.2), detail, rough, lac));
  return f;
}
/* yalnız Fac kullanılıyorsa: renk kanallarının iki ek fBm'i hesaplanmaz */
float nk_noise_f_raw(vec3 p, float scale, float detail, float rough, float lac, float dist){
  p *= scale;
  if(dist != 0.0) p += vec3(nk_snoise(p + vec3(12.3, 45.1, 78.4)), nk_snoise(p + vec3(91.7, 23.2, 54.6)), nk_snoise(p + vec3(37.9, 68.3, 15.8)))*dist;
  return nk_fbm_raw(p, detail, rough, lac);
}
float nk_noise_f(vec3 p, float scale, float detail, float rough, float lac, float dist){
  p *= scale;
  if(dist != 0.0) p += vec3(nk_snoise(p + vec3(12.3, 45.1, 78.4)), nk_snoise(p + vec3(91.7, 23.2, 54.6)), nk_snoise(p + vec3(37.9, 68.3, 15.8)))*dist;
  return nk_fbm(p, detail, rough, lac);
}
float nk_noise_tex(vec3 p, float scale, float detail, float rough, float lac, float dist, out vec3 col){
  p *= scale;
  if(dist != 0.0){
    p += vec3(nk_snoise(p + vec3(12.3, 45.1, 78.4)), nk_snoise(p + vec3(91.7, 23.2, 54.6)), nk_snoise(p + vec3(37.9, 68.3, 15.8)))*dist;
  }
  float f = nk_fbm(p, detail, rough, lac);
  col = vec3(f, nk_fbm(p + vec3(31.4, 15.9, 26.5), detail, rough, lac), nk_fbm(p + vec3(53.5, 89.7, 93.2), detail, rough, lac));
  return f;
}
float nk_voronoi(vec3 p, float scale, float rnd, out vec3 col, out vec3 pos){
  p *= scale;
  vec3 cell = floor(p); vec3 lp = p - cell;
  float md = 8.0; vec3 tc = cell; vec3 tp = vec3(0.0);
  for(int k=-1;k<=1;k++) for(int j=-1;j<=1;j++) for(int i=-1;i<=1;i++){
    vec3 o = vec3(i,j,k);
    vec3 pp = o + nk_hash33(cell + o)*clamp(rnd,0.0,1.0);
    float d = length(pp - lp);
    if(d < md){ md = d; tc = cell + o; tp = pp + cell; }
  }
  col = nk_hash33(tc + vec3(7.0)); pos = tp/max(scale, 1e-6);
  return md;
}
float nk_wave(vec3 p, float scale, float dist, float detail, float dscale, float rough, int bands, int prof){
  p *= scale;
  float n = bands == 1 ? length(p)*20.0 : (p.x + p.y + p.z)*10.0;
  if(dist != 0.0) n += dist*(nk_fbm(p*dscale, detail, rough, 2.0)*2.0 - 1.0);
  if(prof == 1) return fract(n*0.5/PI);
  if(prof == 2){ float t = fract(n*0.5/PI); return 1.0 - abs(t*2.0 - 1.0); }
  return 0.5 + 0.5*sin(n - PI*0.5);
}
/* dielektrik Fresnel yansıtırlığı, s ve p kutuplanmalarının ortalaması (eta = n2/n1) */
float nk_fresnel(float cosi, float eta){
  float ci = clamp(abs(cosi), 0.0, 1.0);
  float st2 = (1.0 - ci*ci)/(eta*eta);
  if(st2 >= 1.0) return 1.0;
  float ct = sqrt(1.0 - st2);
  float rs = (ci - eta*ct)/(ci + eta*ct);
  float rp = (eta*ci - ct)/(eta*ci + ct);
  return 0.5*(rs*rs + rp*rp);
}
mat3 nk_euler(vec3 r){
  float cx=cos(r.x), sx=sin(r.x), cy=cos(r.y), sy=sin(r.y), cz=cos(r.z), sz=sin(r.z);
  mat3 X = mat3(1,0,0, 0,cx,sx, 0,-sx,cx);
  mat3 Y = mat3(cy,0,-sy, 0,1,0, sy,0,cy);
  mat3 Z = mat3(cz,sz,0, -sz,cz,0, 0,0,1);
  return Z*Y*X;
}
vec3 nk_rgb2hsv(vec3 c){
  float mx = max(c.r, max(c.g, c.b)), mn = min(c.r, min(c.g, c.b)), d = mx - mn;
  float h = 0.0;
  if(d > 1e-8){
    if(mx == c.r) h = (c.g - c.b)/d;
    else if(mx == c.g) h = 2.0 + (c.b - c.r)/d;
    else h = 4.0 + (c.r - c.g)/d;
    h = fract(h/6.0 + 1.0);
  }
  return vec3(h, mx > 0.0 ? d/mx : 0.0, mx);
}
vec3 nk_hsv2rgb(vec3 c){
  float h = fract(c.x)*6.0, s = clamp(c.y, 0.0, 1.0), v = c.z;
  float k = floor(h), f = h - k;
  float p = v*(1.0 - s), q = v*(1.0 - s*f), t = v*(1.0 - s*(1.0 - f));
  int i = int(k) % 6;
  if(i == 0) return vec3(v, t, p);
  if(i == 1) return vec3(q, v, p);
  if(i == 2) return vec3(p, v, t);
  if(i == 3) return vec3(p, q, v);
  if(i == 4) return vec3(t, p, v);
  return vec3(v, p, q);
}
/* Blender karışım tanımları: Burn/Dodge faktörü bölene uygular */
vec3 nk_burn(vec3 a, vec3 b, float f){
  vec3 t = vec3(1.0 - f) + f*b;
  vec3 r = vec3(1.0) - (vec3(1.0) - a)/max(t, vec3(1e-6));
  return mix(clamp(r, 0.0, 1.0), vec3(0.0), vec3(lessThanEqual(t, vec3(0.0))));
}
vec3 nk_dodge(vec3 a, vec3 b, float f){
  vec3 t = vec3(1.0) - f*b;
  vec3 r = a/max(t, vec3(1e-6));
  return mix(clamp(r, 0.0, 1.0), vec3(1.0), vec3(lessThanEqual(t, vec3(0.0)))*vec3(greaterThan(a, vec3(0.0))));
}
float nk_lum(vec3 c){ return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
vec3 nk_blackbody(float t){
  float q = clamp((t - 800.0)/6000.0, 0.0, 1.0);
  return vec3(1.0, 0.3 + 0.65*q, 0.05 + 0.9*q*q);
}
float nk_safediv(float a, float b){ return b != 0.0 ? a/b : 0.0; }
vec3 nk_safediv3(vec3 a, vec3 b){ return vec3(nk_safediv(a.x,b.x), nk_safediv(a.y,b.y), nk_safediv(a.z,b.z)); }
float nk_wrap(float v, float lo, float hi){ float r = hi - lo; return r != 0.0 ? v - r*floor((v - lo)/r) : lo; }
float nk_pingpong(float a, float s){ return s != 0.0 ? abs(fract((a - s)/(s*2.0))*s*2.0 - s) : 0.0; }
float nk_smin(float a, float b, float k){ if(k <= 0.0) return min(a,b); float h = max(k - abs(a - b), 0.0)/k; return min(a,b) - h*h*h*k/6.0; }

struct Cl { vec3 base; float rough; float metal; float spec; vec3 emit; float transp; vec3 N; float trans; float ior; float alpha; float sss; };
Cl clNew(vec3 N){ Cl c; c.base = vec3(0.8); c.rough = 0.5; c.metal = 0.0; c.spec = 1.0; c.emit = vec3(0.0); c.transp = 0.0; c.N = N; c.trans = 0.0; c.ior = 1.45; c.alpha = 1.0; c.sss = 0.0; return c; }
Cl clMix(Cl a, Cl b, float f){
  f = clamp(f, 0.0, 1.0); Cl c;
  c.base = mix(a.base, b.base, f);
  /* yaygın albedo korunur: Cycles'ta karışımın yaygın payı yalnız yaygın kapanışın rengini taşır
     (ör. yeşil yaygın + gri parlak -> yaygın albedo (1-f) x yeşil; gri renk yaygına sızmaz) */
  float mm = mix(a.metal, b.metal, f);
  if(a.metal != b.metal && mm < 0.999)
    c.base = min(mix(a.base*(1.0 - a.metal), b.base*(1.0 - b.metal), f)/(1.0 - mm), vec3(1.0));
  c.rough = exp(mix(log(max(a.rough, 0.02)), log(max(b.rough, 0.02)), f));
  c.metal = mix(a.metal, b.metal, f); c.spec = mix(a.spec, b.spec, f); c.emit = mix(a.emit, b.emit, f);
  c.transp = mix(a.transp, b.transp, f); c.N = normalize(mix(a.N, b.N, f) + vec3(0.0, 0.0, 1e-6));
  c.trans = mix(a.trans, b.trans, f); c.ior = mix(a.ior, b.ior, f); c.alpha = mix(a.alpha, b.alpha, f); c.sss = mix(a.sss, b.sss, f);
  return c;
}
Cl clAdd(Cl a, Cl b){
  Cl c = clMix(a, b, 0.5);
  c.emit = a.emit + b.emit; c.transp = min(1.0, a.transp + b.transp); c.sss = max(a.sss, b.sss);
  if(a.transp > 0.5 && b.transp < 0.5 && max(b.base.r, max(b.base.g, b.base.b)) == 0.0) c.base = a.base;
  else if(b.transp > 0.5 && a.transp < 0.5 && max(a.base.r, max(a.base.g, a.base.b)) == 0.0) c.base = b.base;
  return c;
}
)AKISGL";
inline const char* NG_LUMW = R"AKISGL(vec3(0.2126, 0.7152, 0.0722))AKISGL";
inline const char* NG_GLOBALS = R"AKISGL(
vec3 G_P; vec3 G_N0; vec3 G_NG; vec3 G_V; vec3 G_gen; vec3 G_lpos; vec3 G_lnor; vec3 G_uv; vec3 G_cam; vec3 G_win; vec3 G_T;
vec4 G_attr; vec3 G_objloc; float G_objrand; float G_back; float G_camray;
vec4 G_hair; /* saç: (intercept, rastgele, uzunluk, saç mı) */
vec2 G_attr2; /* ek öznitelik kanalları (vC.zw) */
)AKISGL";
inline const char* NG_CLEMIT = R"AKISGL(
Cl _clemit(vec3 e){ Cl c = clNew(G_N0); c.base = vec3(0.0); c.spec = 0.0; c.emit = e; return c; }
)AKISGL";
inline const char* NG_SURFACE_FS = R"AKISGL(
void main(){
  G_P = wpos; vec3 n = normalize(wnor); G_back = gl_FrontFacing ? 0.0 : 1.0;
  if(mode < 0.5 && !gl_FrontFacing) n = -n;
  G_N0 = n;
  G_NG = normalize(cross(dFdx(wpos), dFdy(wpos)) + vec3(0.0, 0.0, 1e-12)); if(dot(G_NG, n) < 0.0) G_NG = -G_NG;
  G_V = ak.camPos.w > 0.5 ? -normalize((ak.invViewProj*vec4(0,0,1,0)).xyz) : normalize(ak.camPos.xyz - wpos);
  G_gen = vA.xyz; G_lpos = lpos; G_lnor = normalize(lnor + vec3(0.0, 0.0, 1e-9)); G_uv = vec3(vuv, 0.0);
  G_cam = wpos - ak.camPos.xyz; G_win = vec3(gl_FragCoord.xy*ak.res.zw, 0.0);
  G_T = normalize(cross(n, vec3(0.0, 0.0, 1.0)) + vec3(1e-6, 0.0, 0.0)); G_attr = vB; G_objloc = model[3].xyz;
  G_objrand = vC.y; G_hair = vec4(0.0); G_attr2 = vC.zw; G_camray = 1.0;
  Cl c = surf_eval();
  if(mode > 1.5){
    /* sırasız ince yüzey geçişleri: 2 = emisyon (toplamsal), 3 = geçirgenlik (çarpımsal) */
    out0 = mode < 2.5 ? vec4(max(c.emit, vec3(0.0)), 1.0) : vec4(max(c.base, vec3(0.0))*clamp(c.transp, 0.0, 1.0), 1.0);
    out1 = vec4(0.0); out2 = vec4(0.0); out3 = vec4(0.0);
    return;
  }
  if(mode < 0.5 && (c.alpha < 0.5 || c.transp > 0.5)) discard;   /* Saydam BSDF (ör. kameraya görünmez gölge kartı) */
  vec3 N = normalize(c.N);
  if(dot(N, n) < 0.0) N = normalize(N - 1.01*dot(N, n)*n);
  out0 = vec4(max(c.base, vec3(0.0)), clamp(c.rough, 0.0, 1.0));
  if(mPar.z > 1.5){
    /* yansımasız ince yüzey (Saydam BSDF + emisyon kartları): cam sayılmasın; pürüzlülük 1 -> Fresnel/parlama yok */
    if(c.spec < 0.01) out0.a = 1.0;
    out1 = vec4(N, -1.0);
    out2 = vec4(max(c.emit, vec3(0.0)), clamp(c.transp, 0.0, 1.0));
  } else if(mode > 0.5){
    out1 = vec4(N, c.metal);
    out2 = vec4(max(c.emit, vec3(0.0)), max(c.ior, 1.0001));
  } else {
    out1 = vec4(N, clamp(c.metal, 0.0, 1.0));
    out2 = vec4(max(c.emit, vec3(0.0)), clamp(c.spec, 0.0, 4.0));
  }
  out3 = vec4(wpos, 1.0 + clamp(c.sss, 0.0, 1.0));   /* .w: 1 = yüzey, 1+sss = yüzey altı saçılımlı */
}
)AKISGL";
inline const char* NG_VOX_FS = R"AKISGL(
void main(){
  G_P = wpos; vec3 n = normalize(wnor); G_back = 0.0;
  G_N0 = n; G_NG = n; G_V = n;
  G_gen = vA.xyz; G_lpos = lpos; G_lnor = normalize(lnor + vec3(0.0, 0.0, 1e-9)); G_uv = vec3(vuv, 0.0);
  G_cam = wpos - ak.camPos.xyz; G_win = vec3(0.0); G_T = normalize(cross(n, vec3(0.0, 0.0, 1.0)) + vec3(1e-6, 0.0, 0.0));
  G_attr = vB; G_objloc = model[3].xyz; G_objrand = vC.y; G_hair = vec4(0.0); G_attr2 = vC.zw; G_camray = 0.0;
  Cl c = surf_eval();
  if(c.alpha < 0.5) discard;
  voxWrite(c.base, c.rough, c.metal, c.emit, n, mode > 0.5);
  out0 = vec4(0.0);
}
)AKISGL";
inline const char* NG_WORLD_SKYBG = R"AKISGL(
/* cam = 1: kamera ışını (görünen arka plan), cam = 0: aydınlatma (Light Path 'Is Camera Ray' hileleri için) */
vec3 skyEval(vec3 D, float cam){
  G_gen = D; G_N0 = D; G_NG = D; G_P = D*1.0e4; G_V = -D; G_lpos = D; G_lnor = D; G_uv = D; G_cam = D;
  G_win = vec3(0.0); G_T = vec3(1.0, 0.0, 0.0); G_attr = vec4(0.0); G_objloc = vec3(0.0); G_objrand = 0.5; G_hair = vec4(0.0); G_attr2 = vec2(0.0);
  G_back = 0.0; G_camray = cam;
  /* Window koordinatı: her ışında (kamera ve aydınlatma) yönün kamera görüntü düzlemine izdüşümü (Cycles gibi);
     kameranın arkasındaki yönler de düzlemin dışına düşer (gradyan arka planlar aydınlatmada da doğru kararır) */
  { vec4 wc = ak.viewProj*vec4(ak.camPos.xyz + D*100.0, 1.0); G_win = vec3(wc.xy/max(abs(wc.w), 1e-6)*0.5 + 0.5, 0.0); }
  return max(surf_eval().emit, vec3(0.0));
}
vec3 skyBG(vec3 D){ return skyEval(D, 1.0); }
)AKISGL";
inline const char* NG_HAIR_SURFACE_FS = R"AKISGL(
void main(){
  G_P = wpos; vec3 n = normalize(wnor); G_back = gl_FrontFacing ? 0.0 : 1.0;
  if(mode < 0.5 && !gl_FrontFacing) n = -n;
  G_N0 = n;
  G_NG = normalize(cross(dFdx(wpos), dFdy(wpos)) + vec3(0.0, 0.0, 1e-12)); if(dot(G_NG, n) < 0.0) G_NG = -G_NG;
  G_V = ak.camPos.w > 0.5 ? -normalize((ak.invViewProj*vec4(0,0,1,0)).xyz) : normalize(ak.camPos.xyz - wpos);
  G_gen = vA.xyz; G_lpos = lpos; G_lnor = normalize(lnor + vec3(0.0, 0.0, 1e-9)); G_uv = vec3(vuv, 0.0);
  G_cam = wpos - ak.camPos.xyz; G_win = vec3(gl_FragCoord.xy*ak.res.zw, 0.0);
  G_T = normalize(cross(n, vec3(0.0, 0.0, 1.0)) + vec3(1e-6, 0.0, 0.0)); G_attr = vD; G_objloc = model[3].xyz;
  G_objrand = vC.y; G_hair = vC; G_attr2 = vE; G_camray = 1.0;
  if(mode < 0.5){ uint hq = uint(gl_FragCoord.x)*1973u + uint(gl_FragCoord.y)*9277u + uint(ak.frame.x)*26699u + uint(vC.y*65535.0)*7919u;
    hq = (hq ^ (hq >> 15u))*0x2C1B3C6Du; hq = (hq ^ (hq >> 12u))*0x297A2D39u; hq ^= hq >> 15u;
    if(float(hq & 0xFFFFu)/65535.0 >= vB.w) discard; }
  Cl c = surf_eval();
  if(mode > 1.5){
    /* sırasız ince yüzey geçişleri: 2 = emisyon (toplamsal), 3 = geçirgenlik (çarpımsal) */
    out0 = mode < 2.5 ? vec4(max(c.emit, vec3(0.0)), 1.0) : vec4(max(c.base, vec3(0.0))*clamp(c.transp, 0.0, 1.0), 1.0);
    out1 = vec4(0.0); out2 = vec4(0.0); out3 = vec4(0.0);
    return;
  }
  { uint hq = uint(gl_FragCoord.x)*1973u + uint(gl_FragCoord.y)*9277u + uint(ak.frame.x)*26699u + uint(vC.y*65535.0)*7919u;
    hq = (hq ^ (hq >> 15u))*0x2C1B3C6Du; hq = (hq ^ (hq >> 12u))*0x297A2D39u; hq ^= hq >> 15u;
    float hr = float(hq & 0xFFFFu)/65535.0;
    float tp = clamp(c.transp, 0.0, 1.0);
    if(hr >= vB.w*(1.0 - tp)*clamp(c.alpha, 0.0, 1.0)) discard;   /* tel opaklığı x malzeme saydamlığı */
    /* saydam (beyaz) BSDF ile karışmış rengi geri ayır: saç rengi açılmasın */
    if(tp > 0.0 && tp < 0.98) c.base = max((c.base - vec3(tp))/(1.0 - tp), vec3(0.0));
    c.transp = 0.0; }
  /* çoklu saçılım (lif kümesi): ışık birçok telden geçtikçe renk koyulaşır ve doygunlaşır; beyaz korunur */
  c.base = pow(clamp(c.base, vec3(0.0), vec3(1.0)), vec3(1.55));
  vec3 N = normalize(c.N);
  if(dot(N, n) < 0.0) N = normalize(N - 1.01*dot(N, n)*n);
  out0 = vec4(max(c.base, vec3(0.0)), clamp(c.rough, 0.0, 1.0));
  if(mPar.z > 1.5){
    /* yansımasız ince yüzey (Saydam BSDF + emisyon kartları): cam sayılmasın; pürüzlülük 1 -> Fresnel/parlama yok */
    if(c.spec < 0.01) out0.a = 1.0;
    out1 = vec4(N, -1.0);
    out2 = vec4(max(c.emit, vec3(0.0)), clamp(c.transp, 0.0, 1.0));
  } else if(mode > 0.5){
    out1 = vec4(N, c.metal);
    out2 = vec4(max(c.emit, vec3(0.0)), max(c.ior, 1.0001));
  } else {
    out1 = vec4(normalize(lnor), -2.0);   /* saç bayrağı + tangent */
    out2 = vec4(max(c.emit, vec3(0.0)), clamp(c.spec, 0.0, 4.0));
  }
  out3 = vec4(wpos, 1.0 + clamp(c.sss, 0.0, 1.0));   /* .w: 1 = yüzey, 1+sss = yüzey altı saçılımlı */
}
)AKISGL";
}  // namespace akis::glsl
