// AKIŞ — süper hızlı kip (tek yineleme) için yerel süzgeç ve kenar yumuşatma. CC0 1.0 — kamu malı.
//
// ATROUS: G-tamponu yönlendirmeli à-trous süzgeci. Renk albedoya bölünür, normal/konum/parlaklık ağırlıklı 5x5 B3 çekirdeği
// 1,2,4 adımla uygulanır, sonra albedoyla çarpılır. İlk adımda ateş böceği kırpma ve saç kenarı yumuşatma yapılır;
// saç pikselleri yalnızca ince adımlarla süzülür (yün/saç dokusu gerçek ayrıntıdır).
// EDGEAA: tek yinelemede alt piksel titreşimi olmadığından ince geometri için parlaklık kontrastına dayalı kenar yumuşatma.
#pragma once
namespace akis { namespace sf {
inline const char* ATROUS = R"AKISDN(
uniform int stepw;
uniform float sigL;
uniform float edgeMix;   /* >0: saç kenarı yumuşatma (yalnız ilk adım): saç <-> diğer pikseller renk uzayında karışır */
float lumi(vec3 c){ return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
int kindOf(vec4 p, vec4 n){ return p.w < 0.5 ? 0 : (n.w < -1.5 ? 2 : 1); }
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 rs = ivec2(ak.res.xy);
  if(px.x >= rs.x || px.y >= rs.y) return;
  vec4 c = texelFetch(colorIn, px, 0);
  vec4 p = texelFetch(gP, px, 0);
  vec4 n = texelFetch(gN, px, 0);
  int kc = kindOf(p, n);
  if(edgeMix > 0.0){
    /* 5x5 komşuluğun (merkez hariç) ortalama ve en büyük parlaklığı: tek örneğin ışıltı kümeleri ortalamanın 4 katına,
       tekil ateş böcekleri en parlak komşunun 1.5 katına kırpılır; gerçek geniş vurgular (komşuları da parlak) korunur */
    float mx = 0.0, sm = 0.0;
    for(int j=-2;j<=2;j++) for(int i=-2;i<=2;i++){
      if(i == 0 && j == 0) continue;
      ivec2 q = clamp(px + ivec2(i, j), ivec2(0), rs - 1);
      float lq = lumi(texelFetch(colorIn, q, 0).rgb);
      sm += lq;
      if(abs(i) <= 1 && abs(j) <= 1) mx = max(mx, lq);
    }
    float l0 = lumi(c.rgb), lim = min(mx*1.5, sm/24.0*4.0) + 1e-4;
    if(l0 > lim) c.rgb *= lim/l0;
  }
  const float k[3] = float[3](0.375, 0.25, 0.0625);
  vec3 accX = vec3(0.0); float wX = 0.0;      /* farklı türden komşular (renk uzayı) */
  if(edgeMix > 0.0){
    for(int j=-1;j<=1;j++) for(int i=-1;i<=1;i++){
      ivec2 q = px + ivec2(i, j);
      if(q.x < 0 || q.y < 0 || q.x >= rs.x || q.y >= rs.y) continue;
      int kq = kindOf(texelFetch(gP, q, 0), texelFetch(gN, q, 0));
      if(kq == kc || (kq != 2 && kc != 2)) continue;
      float w = k[abs(i)]*k[abs(j)]*edgeMix;
      accX += texelFetch(colorIn, q, 0).rgb*w; wX += w;
    }
  }
  if(kc == 0){
    float w0 = k[0]*k[0];
    imageStore(colorOut, px, vec4((c.rgb*w0 + accX)/(w0 + wX), c.a));
    return;
  }
  bool hair = kc == 2;
  if(hair && stepw > 2 && wX == 0.0){ imageStore(colorOut, px, c); return; }   /* saç/yün dokusu gerçek ayrıntıdır: yalnız ince adımlar */
  float rough = texelFetch(gA, px, 0).a;
  if(!hair && rough < 0.35 && stepw > 1 && wX == 0.0){ imageStore(colorOut, px, c); return; }   /* pürüzsüz yüzeyde yansıma ayrıntıdır */
  vec3 alb = max(texelFetch(gA, px, 0).rgb, vec3(0.03));
  vec3 ic = c.rgb / alb;
  float lc = lumi(ic);
  float dcam = max(length(p.xyz - ak.camPos.xyz), 1e-3);
  float sp = dcam * 2.0 * ak.res.w * float(stepw) * 1.5;   /* bir adımın dünya boyutu (yaklaşık) */
  vec3 acc = vec3(0.0); float ws = 0.0;
  for(int j=-2;j<=2;j++) for(int i=-2;i<=2;i++){
    ivec2 q = px + ivec2(i, j)*stepw;
    if(q.x < 0 || q.y < 0 || q.x >= rs.x || q.y >= rs.y) continue;
    vec4 pq = texelFetch(gP, q, 0);
    vec4 nq = texelFetch(gN, q, 0);
    if(kindOf(pq, nq) != kc) continue;
    vec3 aq = max(texelFetch(gA, q, 0).rgb, vec3(0.03));
    vec3 iq = texelFetch(colorIn, q, 0).rgb / aq;
    float wN = hair ? 1.0 : pow(max(dot(n.xyz, nq.xyz), 0.0), 32.0);
    vec3 dp = pq.xyz - p.xyz;
    float wP = exp(-dot(dp, dp)/(sp*sp + 1e-8));
    float wL = exp(-abs(lumi(iq) - lc)/((hair ? 0.5 : 1.0)*sigL*(lc + lumi(iq))*0.5 + 1e-3));
    float w = k[abs(i)]*k[abs(j)]*wN*wP*wL;
    acc += iq*w; ws += w;
  }
  vec3 r = (ws > 1e-6 ? acc/ws : ic)*alb;
  float wS = k[0]*k[0];
  imageStore(colorOut, px, vec4((r*wS + accX)/(wS + wX), c.a));
}
)AKISDN";

// kenar yumuşatma (FXAA benzeri, kendi yazımımız): 3x3 parlaklık kontrastından kenar yönü bulunur,
// piksel kenara dik yönde komşusuyla, kenar boyunca ise iki yanındaki örneklerle karıştırılır.
inline const char* EDGEAA = R"AKISDN(
float lumi(vec3 c){ return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
float lg(vec3 c){ return log2(1.0 + lumi(max(c, vec3(0.0)))*8.0); }   /* algısal parlaklık */
void main(){
  ivec2 px = ivec2(gl_GlobalInvocationID.xy);
  ivec2 rs = ivec2(ak.res.xy);
  if(px.x >= rs.x || px.y >= rs.y) return;
  vec2 uv = (vec2(px) + 0.5)*ak.res.zw;
  vec4 c = texelFetch(colorIn, px, 0);
  float lM = lg(c.rgb);
  float lN = lg(textureLod(colorIn, uv + vec2(0, 1)*ak.res.zw, 0.0).rgb);
  float lS = lg(textureLod(colorIn, uv - vec2(0, 1)*ak.res.zw, 0.0).rgb);
  float lE = lg(textureLod(colorIn, uv + vec2(1, 0)*ak.res.zw, 0.0).rgb);
  float lW = lg(textureLod(colorIn, uv - vec2(1, 0)*ak.res.zw, 0.0).rgb);
  float lNE = lg(textureLod(colorIn, uv + vec2(1, 1)*ak.res.zw, 0.0).rgb);
  float lNW = lg(textureLod(colorIn, uv + vec2(-1, 1)*ak.res.zw, 0.0).rgb);
  float lSE = lg(textureLod(colorIn, uv + vec2(1, -1)*ak.res.zw, 0.0).rgb);
  float lSW = lg(textureLod(colorIn, uv + vec2(-1, -1)*ak.res.zw, 0.0).rgb);
  float lo = min(lM, min(min(lN, lS), min(lE, lW))), hi = max(lM, max(max(lN, lS), max(lE, lW)));
  float range = hi - lo;
  if(range < max(0.04, hi*0.1)){ imageStore(colorOut, px, c); return; }
  float eH = abs(lNW + lNE - 2.0*lN) + 2.0*abs(lW + lE - 2.0*lM) + abs(lSW + lSE - 2.0*lS);
  float eV = abs(lNW + lSW - 2.0*lW) + 2.0*abs(lN + lS - 2.0*lM) + abs(lNE + lSE - 2.0*lE);
  bool horz = eH >= eV;                       /* yatay kenar: dikey yönde karıştır */
  float l1 = horz ? lN : lE, l2 = horz ? lS : lW;
  vec2 nrm = horz ? vec2(0, 1) : vec2(1, 0);
  if(abs(l2 - lM) > abs(l1 - lM)) nrm = -nrm;
  float avg = (lN + lS + lE + lW)*0.25;
  float sub = clamp(abs(avg - lM)/range, 0.0, 1.0);
  sub = sub*sub*(3.0 - 2.0*sub);
  float off = 0.5*sub*sub;                    /* kenara dik alt piksel kayması (0..0.5 px) */
  vec2 tg = vec2(nrm.y, nrm.x);
  vec3 a = textureLod(colorIn, uv + nrm*off*ak.res.zw, 0.0).rgb;
  vec3 b = 0.5*(textureLod(colorIn, uv + (nrm*0.5 + tg*1.5)*ak.res.zw, 0.0).rgb + textureLod(colorIn, uv + (nrm*0.5 - tg*1.5)*ak.res.zw, 0.0).rgb);
  imageStore(colorOut, px, vec4(mix(a, b, 0.35*sub + 0.15), c.a));
}
)AKISDN";
}}
