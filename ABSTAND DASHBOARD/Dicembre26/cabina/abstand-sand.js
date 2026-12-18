/*!
 * abstand-sand.js – grafico della sabbia di Abstand, per la dashboard della cabina (versione del 10 dic 2026, nucleo che brulica dall'11 dic, granelli nuovi dal 16 dic,
 * confermata da David nel Generatore sabbia). Un solo file, nessuna dipendenza, nessuna build. Uso:
 *
 *   <canvas id="sand"></canvas>
 *   <script src="abstand-sand.js"></script>
 *   <script>
 *     const sand = AbstandSand.mount(document.getElementById('sand'), { tone: 'dark' })
 *     sand.set({ despair: .78, panic: .88, euphoria: .76, rage: .88, revulsion: .55, skin: .86 })   // valori 0–1
 *   </script>
 *
 * Cosa mostra: nucleo = tu (pallino pieno fermo, la sabbia intorno brulica appena); anello interno = pelle (GSR); anello esterno = volto, cinque spicchi
 * (EUPHORIA in alto, poi in senso orario RAGE, DESPAIR, REVULSION, PANIC).
 * A riposo la sabbia è già sparsa nelle due fasce, sfumata, con i bordi netti: da soli siamo stabili.
 * Le emozioni degli altri fanno vibrare il piatto e la sabbia prende forma solo dove arrivano:
 *   volto: ogni spicchio vibra con la «frequenza» della sua emozione (basso = figura semplice, alto = figura fitta);
 *   pelle: linee spezzate e irregolari che si annodano, che cambiano piano salendo.
 * Quando i valori tornano a zero la sabbia torna uniforme. Una parte fissa dei granelli sta sempre sui bordi delle fasce.
 * I valori si ammorbidiscono da soli (circa 0,8 s), quindi si possono passare anche dati rumorosi 10–30 volte al secondo.
 */
(function (root) {
  'use strict'
  var THEMES = {
    dark: { bg: '#171615', ink: [253, 253, 253], u32: 0x00fdfdfd },
    light: { bg: '#FDFDFD', ink: [23, 22, 21], u32: 0x00151617 },
  }
  var NP = 22000, RD = 0.4, Z1 = 0.28, Z2 = 0.6, Z2I = 0.55, Z2O = 0.65, P = Math.PI
  var ANG = [0, 1, 2, 3, 4].map(function (k) { return -P / 2 + (k * 2 * P) / 5 })
  var WALL = 0.014, LO = [0, Z1 + WALL, Z2O], HI = [Z1 - WALL, Z2I, 1], LIQ = 0.16
  HI[0] = LO[1] - (Z2O - Z2I)                       // nucleo: lo stacco dalla fascia interna è uguale a quello tra le fasce
  var LADDER = [[1, 3], [3, 5], [2, 6], [3, 7], [4, 8], [5, 9], [6, 10], [7, 11]]
  var SYMK = [0, 1, 2, 4, 3]
  /* regolazioni della versione confermata (nomi delle flag del generatore di prova) */
  var CFG = {
    NR: [0, 0.12, 0.05], NUCN: 0.05,   // nucleo: pallino pieno, un cerchio sfumato, sabbia sparsa
    QUOTA: 0.14,                        // quota di granelli sempre sui quattro bordi delle fasce
    RK: 1.5, WSIG: 0.2,                 // forza della distribuzione a riposo; larghezza della finestra di ogni spicchio
    RSP: 2.2, HOME: 0.02, SETTLE: 25,   // velocità della sabbia; ritorno al riposo; secondi dopo cui una zona ferma si blocca
    IEDGE: 0.05, IGOC: 1.1,             // anello interno: bordi fermi; quanto è sgranata la linea
    ICA: 0.9, ICB: 2.2, ICS0: 0.5, ICM: 0.27,  // anello interno: fasi fisse, quanto pesa la figura a pelle 34% e quanto cresce dopo
    NAMP: 0.006                         // nucleo che brulica: quanto trema ogni granello attorno al suo posto (0 = fermo)
  }
  /* ordine degli spicchi, dall'alto in senso orario; accetta sia i nomi di Abstand sia gli id interni (muting.py) */
  var SLICES = [['euphoria', 'joy'], ['rage', 'anger'], ['despair', 'sadness'], ['revulsion', 'disgust'], ['panic', 'fear']]
  /* soglie di muting.py (CFG, versione del 7 dic 2026) per passare dai sensori a 0–1.
     P: variazione relativa della pelle sulla baseline; V: salita media dell'espressione sulla sua baseline.
     Se in muting.py cambiano, copia qui i nuovi numeri. */
  var TUNE = { P_DEAD: 0.03, P_FULL: 0.2, V_DEAD: 0.2, V_FULL: 0.75 }

  var clamp01 = function (v) { v = +v; return v > 0 ? (v < 1 ? v : 1) : 0 }
  var nz = function (x, d, f) { return clamp01((x - d) / (f - d)) }
  var cl = function (v, a, b) { return v < a ? a : v > b ? b : v }
  /* campo di base: una sola linea ferma al centro di ogni fascia, bordi che restano */
  var base = function (rho) {
    return rho < Z1 ? 0.3 * Math.min(1 - Math.exp(-Math.pow((rho - CFG.NR[1]) / 0.03, 2)), Math.min(1, rho / CFG.NR[2]))
      : rho < Z2 ? Math.sin((P * (rho - LO[1])) / (HI[1] - LO[1]))
      : Math.sin(P * Math.max(0, (rho - LO[2]) / (HI[2] - LO[2])))
  }
  var chl = function (n, m, x, y) { return Math.cos(n * P * x) * Math.cos(m * P * y) + Math.cos(m * P * x) * Math.cos(n * P * y) }
  var zw = function (rho, a, b) { return Math.min(1, Math.max(0, (rho - a) / 0.03)) * Math.min(1, Math.max(0, (b - rho) / 0.03)) }
  var angd = function (th, k) { var d = th - ANG[k]; return Math.atan2(Math.sin(d), Math.cos(d)) }

  /* distribuzione a riposo: fascia piena e sfumata (più densa verso i bordi) */
  var RDEN = function (u) { return 0.12 + Math.pow(Math.abs(2 * u - 1), 4) }
  var CDT = (function () { var n = 400, c = new Float32Array(n + 1), a = 0; c[0] = 0; for (var k = 1; k <= n; k++) { a += RDEN((k - 0.5) / n); c[k] = a } for (k = 0; k <= n; k++) c[k] /= a; return c })()
  var CDF = function (u) { var n = CDT.length - 1, f = Math.min(n, Math.max(0, u * n)), k = Math.min(n - 1, Math.floor(f)); return CDT[k] + (CDT[k + 1] - CDT[k]) * (f - k) }
  var CDI = function (v) { var lo = 0, hi = CDT.length - 1; while (hi - lo > 1) { var m = (lo + hi) >> 1; if (CDT[m] < v) lo = m; else hi = m } var d = CDT[hi] - CDT[lo] || 1; return (lo + (v - CDT[lo]) / d) / (CDT.length - 1) }

  function figF(k, v, x, y) {
    var p = Math.min(LADDER.length - 1.001, Math.max(0, v * (LADDER.length - 1)))
    var i = Math.floor(p), f = p - i, s = f * f * (3 - 2 * f)
    var u = x, w = y, sy = SYMK[k]
    if (sy & 1) u = -u
    if (sy & 2) w = -w
    if (sy & 4) { var t2 = u; u = w; w = t2 }
    u = u * 0.5 + 0.5; w = w * 0.5 + 0.5
    var a = LADDER[i], b = LADDER[i + 1]
    return (1 - s) * chl(a[0], a[1], u, w) + s * chl(b[0], b[1], u, w)
  }
  /* quanto è attivo un punto del giro: solo negli spicchi delle emozioni accese */
  function oWin(th, fv) { var W = 0; for (var k = 0; k < 5; k++) W = Math.max(W, Math.min(1, fv[k] / 0.3) * Math.exp(-Math.pow(angd(th, k) / (0.22 * P), 4))); return W }
  function wS(th, fv) { var W = 0; for (var k = 0; k < 5; k++) W = Math.max(W, Math.min(1, fv[k] / 0.3) * Math.exp(-Math.pow(angd(th, k) / (CFG.WSIG * P), 2))); return W }
  function outerA(x, y, rho, th, fv) {
    var A = base(rho)
    if (rho >= Z2) { var ac = oWin(th, fv); A = (1 - ac) * A + ac * Math.sin((3 * P * (rho - Z2O)) / (1 - Z2O)) }
    var wo = zw(rho, Z2O - 0.02, 1.02)
    if (wo <= 0) return A
    var F = 0, G = 0, W = 0
    for (var k = 0; k < 5; k++) {
      var v = fv[k]
      if (v < 0.005) continue
      var d = angd(th, k)
      var g = v * Math.exp(-Math.pow(d / (0.2 * P), 2))
      F += g * figF(k, v, x, y); G += g
      W = Math.max(W, Math.min(1, v / 0.3) * Math.exp(-Math.pow(d / (0.17 * P), 4)))
    }
    if (G > 0.002) { var ws = W * wo; A = A * (1 - ws) + (ws * (F / G + LIQ)) / (1 + LIQ) }
    return A
  }

  function Engine(tone) {
    this.px = new Float32Array(NP); this.py = new Float32Array(NP); this.pz = new Uint8Array(NP)
    this.vx = new Float32Array(NP); this.vy = new Float32Array(NP); this.GO = new Float32Array(NP)
    this.RL = new Float32Array(NP); this.HX = new Float32Array(NP); this.HY = new Float32Array(NP)
    this.EG = new Uint8Array(NP); this.EW = new Float32Array(NP)
    this.gs = new Uint8Array(NP); this.ga = new Float32Array(NP)
    this.theme = THEMES[tone] || THEMES.dark
    this.target = { skin: 0, f: [0, 0, 0, 0, 0] }
    this.sm = { skin: 0, f: [0, 0, 0, 0, 0] }
    this.smooth = 0.8
    this.clock = 0; this.lastChange = [0, 0, 0]; this.prevS = 0; this.prevF = [0, 0, 0, 0, 0]
    this.SL = null; this.DL = null
    for (var i = 0; i < NP; i++) {
      this.GO[i] = (Math.random() + Math.random() + Math.random() - 1.5) * 0.24
      this.RL[i] = Math.random()
      var q = Math.random()
      this.gs[i] = q < 0.55 ? 0 : q < 0.85 ? 1 : q < 0.97 ? 2 : 3
      this.ga[i] = 0.32 + Math.random() * 0.5
    }
    this.scatter()
    this.placeRest()
  }
  /* nucleo fermo; granelli delle fasce; una quota fissa sui quattro bordi */
  Engine.prototype.scatter = function () {
    var px = this.px, py = this.py, pz = this.pz, NR = CFG.NR
    var m1 = (LO[1] + HI[1]) / 2, m2 = (LO[2] + HI[2]) / 2, A1 = HI[1] * HI[1] - LO[1] * LO[1], A2 = 1 - LO[2] * LO[2]
    var Wd = [[(A1 * LO[1]) / (LO[1] + HI[1]), LO[1], m1], [(A1 * HI[1]) / (LO[1] + HI[1]), m1, HI[1]], [(A2 * LO[2]) / (LO[2] + 1), LO[2], m2], [A2 / (LO[2] + 1), m2, 1]]
    var tot = 0, i, j, w, u
    for (j = 0; j < 4; j++) tot += Wd[j][0]
    for (i = 0; i < NP; i++) {
      var a = Math.random() * 6.2832, r = Math.sqrt(Math.random())
      if (r < HI[0] || Math.random() < CFG.NUCN) {
        var q = Math.random()
        r = q < 0.38 ? Math.sqrt(Math.random()) * NR[2] : q < 0.75 ? Math.max(0, NR[1] + (Math.random() + Math.random() + Math.random() - 1.5) * 0.03) : Math.sqrt(Math.random()) * HI[0]
        r = Math.min(r, HI[0])
      } else {
        u = Math.random() * tot; w = Wd[0]
        for (j = 0; j < 4; j++) { if (u < Wd[j][0]) { w = Wd[j]; break } u -= Wd[j][0] }
        r = w[1] + Math.random() * (w[2] - w[1])
      }
      px[i] = Math.cos(a) * r; py[i] = Math.sin(a) * r; pz[i] = r < Z1 ? 0 : r < Z2 ? 1 : 2
    }
    this.EG.fill(0)
    var Wq = [[LO[1], 1], [HI[1], 1], [LO[2], 2], [1, 2]], tq = LO[1] + HI[1] + LO[2] + 1, M = Math.round(NP * CFG.QUOTA)
    for (i = 0; i < M; i++) {
      u = Math.random() * tq; w = Wq[0]
      for (j = 0; j < 4; j++) { if (u < Wq[j][0]) { w = Wq[j]; break } u -= Wq[j][0] }
      var b = Math.random() * 6.2832
      px[i] = Math.cos(b) * w[0]; py[i] = Math.sin(b) * w[0]; pz[i] = w[1]; this.EG[i] = 1; this.EW[i] = w[0]
    }
  }
  /* riposo: ogni granello al suo posto nella fascia sfumata (anche la posizione a cui torna) */
  Engine.prototype.placeRest = function () {
    for (var i = 0; i < NP; i++) {
      var z = this.pz[i]
      if (z === 0 || this.EG[i]) continue
      var a = Math.atan2(this.py[i], this.px[i]), r = LO[z] + (HI[z] - LO[z]) * CDI(this.RL[i])
      this.px[i] = this.HX[i] = Math.cos(a) * r; this.py[i] = this.HY[i] = Math.sin(a) * r
    }
    this.vx.set(this.px); this.vy.set(this.py)
  }
  /* livello a cui si ferma il granello i: riposo sfumato mescolato con la figura, solo dove arriva la vibrazione */
  Engine.prototype.FR = function (i, x, y, skin, fv) {
    var r = Math.hypot(x, y), th = Math.atan2(y, x), z = this.pz[i]
    var u = cl((r - LO[z]) / (HI[z] - LO[z]), 0, 1), rest = (CDF(u) - this.RL[i]) * CFG.RK, w, fig
    if (z === 2) {
      w = wS(th, fv); fig = w < 0.01 ? 0 : outerA(x, y, r, th, fv) - this.GO[i]
    } else {
      /* anello interno: la formula della copertina (pelle media), con fasi fisse; salendo cambia piano, senza diventare fiori */
      var sk = Math.min(1, skin * 1.15), uu = (r - Z1) / (Z2I - Z1)
      var s2 = sk < 0.39 ? (sk * CFG.ICS0) / 0.39 : CFG.ICS0 + (sk - 0.39) * CFG.ICM
      var f = Math.sin(2 * P * uu) * Math.cos(4 * th + CFG.ICA) + 0.7 * Math.sin(3 * P * uu) * Math.cos(6 * th + CFG.ICB)
      fig = (1 - s2) * Math.sin(3 * P * uu) + s2 * 1.2 * f - this.GO[i] * CFG.IGOC
      var e = Math.min(u, 1 - u)
      w = cl((sk - 0.12) / 0.25, 0, 1) * (1 - Math.exp(-Math.pow(e / CFG.IEDGE, 2)))   // i bordi della fascia restano fermi
    }
    return (1 - w) * rest + w * fig
  }
  Engine.prototype.stepSand = function (skin, fv, force) {
    var px = this.px, py = this.py, pz = this.pz, EG = this.EG, EW = this.EW, HX = this.HX, HY = this.HY
    var now = this.clock, LC = this.lastChange, sk = Math.min(1, skin * 1.15)
    for (var i = 0; i < NP; i++) {
      var z = pz[i]
      if (z === 0) continue                                   // il nucleo è fermo
      var x = px[i], y = py[i], th, act, r0
      if (EG[i]) {                                            // granello di bordo: scivola lungo la parete quando la sua zona si agita
        th = Math.atan2(y, x)
        act = z === 2 ? oWin(th, fv) : sk
        act = Math.max(0, (act - 0.15) / 0.85)
        if (act === 0) continue
        th += (Math.random() - 0.5) * 0.03 * act
        r0 = EW[i] + (EW[i] === LO[z] ? 1 : -1) * Math.abs(Math.random() - 0.5) * 0.006 * act
        px[i] = Math.cos(th) * r0; py[i] = Math.sin(th) * r0
        continue
      }
      if (!force && now - LC[z] > CFG.SETTLE) continue        // zona ferma da un po': la sabbia non si muove
      var rho = Math.hypot(x, y)
      var A = this.FR(i, x, y, skin, fv), st = 0.0002
      if (z === 1) st += zw(rho, Z1, Z2I + 0.02) * 0.0003
      st = (st + Math.abs(A) * 0.03) * CFG.RSP
      var ox = x, oy = y
      x += (Math.random() - 0.5) * st; y += (Math.random() - 0.5) * st
      var a1 = Math.abs(this.FR(i, x, y, skin, fv)), a0 = Math.abs(A)   // un salto verso dove il piatto vibra di più spesso non riesce
      if (a1 > a0 && Math.random() > Math.exp(-(a1 - a0) / 0.05)) { x = ox; y = oy }
      var wz = z === 2 ? wS(Math.atan2(y, x), fv) : Math.max(0, (sk - 0.15) / 0.85)
      if (wz < 0.5) { var kh = CFG.HOME * (1 - 2 * wz); x += (HX[i] - x) * kh; y += (HY[i] - y) * kh }   // tornando a riposo la sabbia si ridistribuisce
      var r2 = Math.hypot(x, y) + 1e-9, lim = Math.min(HI[z], Math.max(LO[z], r2))
      if (lim !== r2) { x *= lim / r2; y *= lim / r2 }
      px[i] = x; py[i] = y
    }
    for (var n = 0; n < NP; n++) { this.vx[n] += 0.3 * (px[n] - this.vx[n]); this.vy[n] += 0.3 * (py[n] - this.vy[n]) }
  }
  /* posa subito la sabbia sulle linee dei valori attuali: il primo disegno è già formato */
  Engine.prototype.seed = function () {
    this.placeRest()
    var skin = this.sm.skin, f = this.sm.f, px = this.px, py = this.py, pz = this.pz
    for (var i = 0; i < NP; i++) {
      var z = pz[i]
      if (z === 0 || this.EG[i]) continue
      var a0 = Math.atan2(py[i], px[i]), bx = px[i], by = py[i], best = Math.abs(this.FR(i, bx, by, skin, f))
      for (var k = 0; k < 24 && best > 0.02; k++) {
        var a = a0 + (Math.random() - 0.5) * 0.4, r = LO[z] + Math.random() * (HI[z] - LO[z])
        var x = Math.cos(a) * r, y = Math.sin(a) * r, A = Math.abs(this.FR(i, x, y, skin, f))
        if (A < best) { best = A; bx = x; by = y }
      }
      px[i] = bx; py[i] = by
    }
    for (var j = 0; j < 12; j++) this.stepSand(skin, f, true)
    this.vx.set(px); this.vy.set(py)
    this.lastChange = [this.clock, this.clock, this.clock]
  }
  Engine.prototype.step = function (dt) {
    var a = 1 - Math.exp(-dt / Math.max(0.001, this.smooth)), t = this.target, sm = this.sm, k
    sm.skin += a * (t.skin - sm.skin)
    for (k = 0; k < 5; k++) sm.f[k] += a * (t.f[k] - sm.f[k])
    this.clock += dt
    if (Math.abs(sm.skin - this.prevS) > 4e-4) this.lastChange[1] = this.clock       // la pelle cambia: l'anello interno si muove
    for (k = 0; k < 5; k++) if (Math.abs(sm.f[k] - this.prevF[k]) > 4e-4) { this.lastChange[2] = this.clock; break }   // il volto cambia
    this.prevS = sm.skin; this.prevF = sm.f.slice()
    this.stepSand(sm.skin, sm.f, false)
  }
  /* Disegno dei granelli (16 dic 2026, versione «B» scelta da David): ogni granello è pieno (copre quello che ha sotto),
     ha un contorno irregolare tutto suo, la posizione esatta e una misura legata al piatto, non ai pixel, con un blur
     leggero sul bordo. Sono al 70% della misura dei quadratini di prima e ogni tanto uno simulato ne disegna un altro
     accanto (stesso movimento): a piatto intero la luce resta quella di prima, a ogni misura (extraFor). I granelli fissi sui bordi delle fasce
     sommano la luce e hanno la misura piena: le linee dei confini restano piene. Ingrandendo (registrazione dello
     schermo, video) non si vedono più i quadratini. Cambia solo il disegno: fisica, valori e API sono quelli di prima.
     La versione precedente, a quadratini, è in sabbia/scratch-epicentri/abstand-sand-15dic-quadratini.js. */
  var GrainRenderer = (function () {
    const RD = 0.4;
    const P = Math.PI;
    const LOOK = { soft: 0.12, blur: 0.2, size: 0.7, extraDist: 2.5, toneMin: 0.45, edgeSize: 1 };
    const SIDE = [0.7, 0.9, 1.1, 1.4].map((k) => 1.25 * k / (560 * RD));
    const SREF = 1080;
    const DUSTN = Math.round(3e4 * SREF * SREF / 1e6);
    const MINBLUR = 0.4;
    function extraFor(S) {
      return Math.min(0.45, Math.max(0.2, 0.45 - (S - 1080) / 2975));
    }
    function hsh(n, k) {
      let q = Math.imul(n + 1 ^ 2654435769, 2246822507) ^ Math.imul(k + 7, 3266489909);
      q ^= q >>> 13;
      q = Math.imul(q, 668265263);
      q ^= q >>> 16;
      return (q >>> 0) / 4294967296;
    }
    function splatDot(acc, W, H, X, Y, rr, soft, a) {
      const ext = rr + soft * 0.5 + 1;
      if (X + ext < 0 || Y + ext < 0 || X - ext > W || Y - ext > H) return;
      const x0 = Math.max(0, Math.floor(X - ext));
      const x1 = Math.min(W - 1, Math.ceil(X + ext));
      const y0 = Math.max(0, Math.floor(Y - ext));
      const y1 = Math.min(H - 1, Math.ceil(Y + ext));
      const inv = 1 / soft;
      const k0 = rr * inv + 0.5;
      for (let py = y0; py <= y1; py++) {
        const dy = py + 0.5 - Y;
        const dy2 = dy * dy;
        const row = py * W;
        for (let px = x0; px <= x1; px++) {
          const dx = px + 0.5 - X;
          const c = k0 - Math.sqrt(dx * dx + dy2) * inv;
          if (c <= 0) continue;
          acc[row + px] += a * (c > 1 ? 1 : c);
        }
      }
    }
    function splatGrain(acc, W, H, X, Y, rr, soft, tone, sh, o, nm) {
      const ext = (rr < 2 ? rr : rr * 1.45) + soft * 0.5 + 1;
      if (X + ext < 0 || Y + ext < 0 || X - ext > W || Y - ext > H) return;
      const x0 = Math.max(0, Math.floor(X - ext));
      const x1 = Math.min(W - 1, Math.ceil(X + ext));
      const y0 = Math.max(0, Math.floor(Y - ext));
      const y1 = Math.min(H - 1, Math.ceil(Y + ext));
      const inv = 1 / soft;
      if (rr < 2) {
        const k0 = rr * inv + 0.5;
        for (let py = y0; py <= y1; py++) {
          const dy = py + 0.5 - Y;
          const dy2 = dy * dy;
          const row = py * W;
          for (let px = x0; px <= x1; px++) {
            const dx = px + 0.5 - X;
            let c = k0 - Math.sqrt(dx * dx + dy2) * inv;
            if (c <= 0) continue;
            if (c > 1) c = 1;
            const j = row + px;
            acc[j] += (tone - acc[j]) * c * nm;
          }
        }
        return;
      }
      const ext2 = ext * ext;
      const a2 = sh[o], a3 = sh[o + 2], a5 = sh[o + 4];
      const C2 = sh[o + 6], S2 = sh[o + 7], C3 = sh[o + 8], S3 = sh[o + 9], C5 = sh[o + 10], S5 = sh[o + 11];
      for (let py = y0; py <= y1; py++) {
        const dy = py + 0.5 - Y;
        const dy2 = dy * dy;
        const row = py * W;
        for (let px = x0; px <= x1; px++) {
          const dx = px + 0.5 - X;
          const q = dx * dx + dy2;
          if (q > ext2) continue;
          const d = Math.sqrt(q) + 1e-9;
          const c1 = dx / d, s1 = dy / d;
          const c2 = c1 * c1 - s1 * s1, s2 = 2 * c1 * s1;
          const c3 = c2 * c1 - s2 * s1, s3 = s2 * c1 + c2 * s1;
          const c5 = c3 * c2 - s3 * s2, s5 = s3 * c2 + c3 * s2;
          const rb = rr * (1 + a2 * (c2 * C2 - s2 * S2) + a3 * (c3 * C3 - s3 * S3) + a5 * (c5 * C5 - s5 * S5));
          let c = (rb - d) * inv + 0.5;
          if (c <= 0) continue;
          if (c > 1) c = 1;
          const j = row + px;
          acc[j] += (tone - acc[j]) * c * nm;
        }
      }
    }
    function splatAdd(acc, W, H, X, Y, rr, soft, a, nm) {
      const ext = rr + soft * 0.5 + 1;
      if (X + ext < 0 || Y + ext < 0 || X - ext > W || Y - ext > H) return;
      const x0 = Math.max(0, Math.floor(X - ext));
      const x1 = Math.min(W - 1, Math.ceil(X + ext));
      const y0 = Math.max(0, Math.floor(Y - ext));
      const y1 = Math.min(H - 1, Math.ceil(Y + ext));
      const inv = 1 / soft;
      const k0 = rr * inv + 0.5;
      for (let py = y0; py <= y1; py++) {
        const dy = py + 0.5 - Y;
        const dy2 = dy * dy;
        const row = py * W;
        for (let px = x0; px <= x1; px++) {
          const dx = px + 0.5 - X;
          const c = k0 - Math.sqrt(dx * dx + dy2) * inv;
          if (c <= 0) continue;
          acc[row + px] += a * (c > 1 ? 1 : c) * nm;
        }
      }
    }
    function blurBuf(a, W, H, sigma, tmp) {
      if (!(sigma > 0.05)) return;
      const r = Math.max(1, Math.ceil(sigma * 3));
      const K = new Float32Array(2 * r + 1);
      let s = 0;
      for (let i = -r; i <= r; i++) s += K[i + r] = Math.exp(-(i * i) / (2 * sigma * sigma));
      for (let i = 0; i < K.length; i++) K[i] /= s;
      for (let y = 0; y < H; y++) {
        const row = y * W;
        for (let x = 0; x < W; x++) {
          let v = 0;
          for (let k = -r; k <= r; k++) {
            const j = x + k;
            v += K[k + r] * a[row + (j < 0 ? 0 : j >= W ? W - 1 : j)];
          }
          tmp[x] = v;
        }
        a.set(tmp.subarray(0, W), row);
      }
      for (let x = 0; x < W; x++) {
        for (let y = 0; y < H; y++) {
          let v = 0;
          for (let k = -r; k <= r; k++) {
            const j = y + k;
            v += K[k + r] * a[(j < 0 ? 0 : j >= H ? H - 1 : j) * W + x];
          }
          tmp[y] = v;
        }
        for (let y = 0; y < H; y++) a[y * W + x] = tmp[y];
      }
    }
    class GrainRenderer {
      constructor(np) {
        this.np = np;
        const sh = this.sh = new Float32Array(np * 12);
        for (let n = 0; n < np; n++) {
          const o = n * 12;
          sh[o] = 0.08 + 0.16 * hsh(n, 1);
          sh[o + 1] = hsh(n, 2) * 2 * P;
          sh[o + 2] = 0.04 + 0.09 * hsh(n, 3);
          sh[o + 3] = hsh(n, 4) * 2 * P;
          sh[o + 4] = 0.05 * hsh(n, 5);
          sh[o + 5] = hsh(n, 6) * 2 * P;
          sh[o + 6] = Math.cos(sh[o + 1]);
          sh[o + 7] = Math.sin(sh[o + 1]);
          sh[o + 8] = Math.cos(sh[o + 3]);
          sh[o + 9] = Math.sin(sh[o + 3]);
          sh[o + 10] = Math.cos(sh[o + 5]);
          sh[o + 11] = Math.sin(sh[o + 5]);
        }
        let sd = 7;
        const rnd = () => {
          sd |= 0;
          sd = sd + 1831565813 | 0;
          let q = Math.imul(sd ^ sd >>> 15, 1 | sd);
          q = q + Math.imul(q ^ q >>> 7, 61 | q) ^ q;
          return ((q ^ q >>> 14) >>> 0) / 4294967296;
        };
        const X = new Float32Array(DUSTN), Y = new Float32Array(DUSTN), A = new Float32Array(DUSTN);
        for (let n = 0; n < DUSTN; n++) {
          const a = rnd() * 6.2832;
          const r = Math.sqrt(rnd());
          X[n] = Math.cos(a) * r;
          Y[n] = Math.sin(a) * r;
          A[n] = (14 + rnd() * 30) / 255;
        }
        this.dust = { X, Y, A };
      }
      np;
      sh;
      dust;
      S = 0;
      aS = new Float32Array(0);
      aD = new Float32Array(0);
      tmp = new Float32Array(0);
      img = null;
      u32 = new Uint32Array(0);
      mD = new Float32Array(0);
      // quanto fondo lascia passare la polvere (1 = niente polvere)
      edgeA = new Uint8Array(0);
      // dentro il piatto 255, fuori 0, sul bordo la parte coperta
      lut = new Uint32Array(256);
      lutKey = "";
      /** Disegna in un'immagine S×S: dentro il piatto fondo del tema, polvere e sabbia; fuori trasparente.
       *  x, y: posizione dei granelli in raggi del piatto; gs: grandezza (0–3); ga: luminosità (0,32–0,82); eg: 1 = granello di bordo. */
      render(S, x, y, gs, ga, eg, ink, bg, transparent) {
        const N = S * S;
        const R = RD * S;
        const c = S / 2;
        if (this.S !== S || !this.img) {
          this.S = S;
          this.aS = new Float32Array(N);
          this.aD = new Float32Array(N);
          this.tmp = new Float32Array(S);
          this.img = new ImageData(S, S);
          this.u32 = new Uint32Array(this.img.data.buffer);
          this.mD = new Float32Array(N);
          this.edgeA = new Uint8Array(N);
          this.lutKey = "";
          const rd = R / (RD * SREF) / Math.sqrt(P);
          const sfd = Math.max(1, LOOK.soft * rd);
          for (let d = 0; d < DUSTN; d++) splatDot(this.aD, S, S, c + this.dust.X[d] * R, c + this.dust.Y[d] * R, rd, sfd, this.dust.A[d]);
          if (LOOK.blur * rd >= MINBLUR) blurBuf(this.aD, S, S, LOOK.blur * rd, this.tmp);
          const Rb = R * 1.014;
          for (let i = 0; i < N; i++) this.mD[i] = 1 - Math.min(1, this.aD[i]);
          for (let py = 0; py < S; py++) {
            const dy = py + 0.5 - c;
            for (let px = 0; px < S; px++) {
              const dx = px + 0.5 - c;
              const e = Rb - Math.sqrt(dx * dx + dy * dy) + 0.5;
              this.edgeA[py * S + px] = e <= 0 ? 0 : e >= 1 ? 255 : Math.round(255 * e);
            }
          }
        }
        const key = ink.join() + "|" + bg.join();
        if (this.lutKey !== key) {
          for (let k = 0; k < 256; k++) {
            const m = k / 255;
            const r = Math.round(ink[0] + (bg[0] - ink[0]) * m), g = Math.round(ink[1] + (bg[1] - ink[1]) * m), b = Math.round(ink[2] + (bg[2] - ink[2]) * m);
            this.lut[k] = 255 << 24 | b << 16 | g << 8 | r;
          }
          this.lutKey = key;
        }
        const { aS, sh } = this;
        aS.fill(0);
        const RR = SIDE.map((s) => s * R * LOOK.size / Math.sqrt(P));
        const SFT = RR.map((r) => Math.max(1, LOOK.soft * r));
        const RE = SIDE.map((s) => s * R * LOOK.edgeSize / Math.sqrt(P));
        const SFE = RE.map((r) => Math.max(1, LOOK.soft * r));
        const norm = (r, f) => {
          const e = Math.ceil(r + f);
          let sum = 0;
          for (let yy = -e; yy <= e; yy++)
            for (let xx = -e; xx <= e; xx++) {
              const v = (r - Math.hypot(xx, yy)) / f + 0.5;
              sum += v <= 0 ? 0 : v > 1 ? 1 : v;
            }
          return Math.min(1, P * r * r / Math.max(1e-6, sum));
        };
        const NM = RR.map((r, k) => norm(r, SFT[k]));
        const NME = RE.map((r, k) => norm(r, SFE[k]));
        const T0 = LOOK.toneMin;
        const T1 = 1 - T0;
        const EXD = LOOK.extraDist * SIDE[2] * LOOK.size;
        const EXTRA = extraFor(S);
        const np = this.np;
        for (let n = 0; n < np; n++) {
          const g = gs[n];
          const X = c + x[n] * R;
          const Y = c + y[n] * R;
          if (eg[n]) continue;
          splatGrain(aS, S, S, X, Y, RR[g], SFT[g], T0 + T1 * (ga[n] - 0.32) / 0.5, sh, n * 12, NM[g]);
          if (hsh(n, 20) < EXTRA) {
            const ea = hsh(n, 30) * 2 * P;
            const ed = EXD * (0.6 + 1.4 * hsh(n, 40));
            const eg2 = hsh(n, 50) * 4 | 0;
            const en = (n * 7 + 13) % np;
            splatGrain(aS, S, S, X + Math.cos(ea) * ed * R, Y + Math.sin(ea) * ed * R, RR[eg2], SFT[eg2], T0 + T1 * hsh(n, 60), sh, en * 12, NM[eg2]);
          }
        }
        for (let n = 0; n < np; n++) {
          if (!eg[n]) continue;
          const g = gs[n];
          splatAdd(aS, S, S, c + x[n] * R, c + y[n] * R, RE[g], SFE[g], 235 / 255 * ga[n], NME[g]);
        }
        if (LOOK.blur * RR[1] >= MINBLUR) blurBuf(aS, S, S, LOOK.blur * RR[1], this.tmp);
        const { u32, mD, edgeA, lut } = this;
        const out = this.img.data;
        for (let i = 0; i < N; i++) {
          const ea = edgeA[i];
          if (ea === 0) {
            u32[i] = 0;
            continue;
          }
          const q = aS[i];
          const m = mD[i] * (q >= 1 ? 0 : 1 - q);
          if (transparent) {
            u32[i] = (((1 - m) * ea + 0.5 | 0) << 24 | ink[2] << 16 | ink[1] << 8 | ink[0]) >>> 0;
            continue;
          }
          u32[i] = lut[m * 255 + 0.5 | 0];
          if (ea !== 255) out[i * 4 + 3] = ea;
        }
        return this.img;
      }
    }
    return GrainRenderer
  })()
  Engine.prototype.render = function (ctx, S, transparentInside) {
    if (!this.GR) { this.GR = new GrainRenderer(NP); this.RX = new Float32Array(NP); this.RY = new Float32Array(NP) }
    var vx = this.vx, vy = this.vy, pz = this.pz, rx = this.RX, ry = this.RY
    var tb = (typeof performance !== 'undefined' ? performance.now() : Date.now()) / 1000, NA = CFG.NAMP
    for (var n = 0; n < NP; n++) {
      var x = vx[n], y = vy[n]
      if (NA && pz[n] === 0) {   // nucleo: ogni granello brulica un poco attorno al suo posto; il pallino centrale resta fermo
        var qn = Math.min(1, Math.hypot(x, y) / HI[0]), ph = n * 0.618
        x += NA * Math.sin(tb * 1.9 + ph * 7) * qn; y += NA * Math.cos(tb * 1.6 + ph * 11) * qn
      }
      rx[n] = x; ry[n] = y
    }
    var th = this.theme, h = th.bg.replace('#', '')
    var bg = [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)]
    ctx.putImageData(this.GR.render(S, rx, ry, this.gs, this.ga, this.EG, th.ink, bg, !!transparentInside), 0, 0)
  }

  /* legge un oggetto di valori: nomi di Abstand (despair…) o id interni (sadness…), più skin; mancanti = invariati */
  function readValues(src, into) {
    if (!src) return
    for (var k = 0; k < 5; k++) {
      var names = SLICES[k]
      for (var j = 0; j < names.length; j++) if (src[names[j]] != null) into.f[k] = clamp01(src[names[j]])
    }
    if (src.skin != null) into.skin = clamp01(src.skin)
  }

  /**
   * mount(canvas, options) → controllo del grafico.
   * options: tone 'dark'|'light' (default 'dark'), smoothing secondi (default 0.8),
   *          transparentInside (default false: fondo pieno dentro il piatto, trasparente fuori), values iniziali.
   * Il canvas viene ridimensionato da solo sul suo riquadro CSS (quadrato: usa il lato minore).
   */
  function mount(canvas, options) {
    options = options || {}
    var eng = new Engine(options.tone || 'dark')
    if (options.smoothing != null) eng.smooth = +options.smoothing
    readValues(options.values, eng.target)
    eng.sm.skin = eng.target.skin; eng.sm.f = eng.target.f.slice()
    eng.seed()
    var ctx = canvas.getContext('2d'), transparentInside = !!options.transparentInside
    var raf = 0, last = 0, running = true, S = 0
    function size() {
      var r = canvas.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1)
      var s = Math.max(64, Math.round(Math.min(r.width || canvas.width, r.height || r.width || canvas.width) * dpr))
      if (s !== S) { S = s; canvas.width = canvas.height = S }
    }
    function frame(now) {
      if (!running) return
      var dt = last ? Math.min(0.1, (now - last) / 1000) : 1 / 60
      last = now
      size()
      eng.step(dt)
      eng.render(ctx, S, transparentInside)
      raf = requestAnimationFrame(frame)
    }
    raf = requestAnimationFrame(frame)
    return {
      /** valori 0–1: { despair|sadness, panic|fear, euphoria|joy, rage|anger, revulsion|disgust, skin } */
      set: function (values) { readValues(values, eng.target) },
      /** valori ammorbiditi che il grafico sta mostrando adesso */
      get: function () {
        var o = { skin: eng.sm.skin }
        for (var k = 0; k < 5; k++) o[SLICES[k][0]] = eng.sm.f[k]
        return o
      },
      /** salta l'ammorbidimento e ridisegna la sabbia già formata (per es. a inizio sessione) */
      jump: function (values) { readValues(values, eng.target); eng.sm.skin = eng.target.skin; eng.sm.f = eng.target.f.slice(); eng.seed() },
      setTone: function (tone) { eng.theme = THEMES[tone] || THEMES.dark },
      setTransparentInside: function (on) { transparentInside = !!on },
      /** PNG trasparente fuori dal piatto (Promise<Blob>) */
      toPNG: function () { return new Promise(function (res) { canvas.toBlob(res, 'image/png') }) },
      pause: function () { running = false; cancelAnimationFrame(raf) },
      resume: function () { if (!running) { running = true; last = 0; raf = requestAnimationFrame(frame) } },
      destroy: function () { running = false; cancelAnimationFrame(raf) },
    }
  }

  /**
   * Converte letture grezze in valori 0–1, con le stesse soglie di muting.py (AbstandSand.TUNE).
   *   skinDelta: variazione della pelle sulla baseline, come frazione (µS/baseline − 1; 0.12 = +12%)
   *   faceRise:  { sadness|despair: salita, fear|panic: salita, … } = probabilità dell'espressione MENO la sua baseline
   * Restituisce un oggetto da passare a set().
   */
  function fromSensors(skinDelta, faceRise) {
    var out = {}
    if (skinDelta != null) out.skin = nz(skinDelta, TUNE.P_DEAD, TUNE.P_FULL)
    if (faceRise) for (var k = 0; k < 5; k++) {
      var names = SLICES[k]
      for (var j = 0; j < names.length; j++) if (faceRise[names[j]] != null) out[names[0]] = nz(faceRise[names[j]], TUNE.V_DEAD, TUNE.V_FULL)
    }
    return out
  }

  /* secondo valore più alto: con N_NEED = 2 di muting.py, supera la soglia solo se lo superano almeno due emozioni */
  function second(a) { var s = a.slice().sort(function (x, y) { return y - x }); return s.length > 1 ? s[1] : (s[0] || 0) }

  /**
   * Converte la risposta di GET /state di muting.py in valori per set().
   *   Spicchi del volto: V di ogni emozione (0 finché il suo video non è iniziato; sale dal vivo durante il video).
   *   Pelle: durante la sessione, la variazione di ADESSO sulla baseline del video in corso (si muove dal vivo);
   *          a sessione finita, il secondo P più alto (stessa regola di muting.py: influenzato se almeno 2 su 5).
   * options.skin: 'auto' (default) | 'live' | 'result' per forzare uno dei due modi.
   * Se manca il contatto con le piastre la pelle non viene toccata (resta l'ultimo valore).
   */
  function fromState(state, options) {
    var out = {}
    if (!state || !state.emos) return out
    var mode = (options && options.skin) || 'auto'
    var Ps = []
    for (var i = 0; i < state.emos.length; i++) {
      var em = state.emos[i], k = idx(em.emo)
      if (k < 0) continue
      var waiting = em.state === 'wait'
      out[SLICES[k][0]] = waiting ? 0 : clamp01(em.V || 0)
      if (!waiting) Ps.push(clamp01(em.P || 0))
    }
    var live = mode === 'live' || (mode === 'auto' && state.mode === 'running')
    if (live) {
      var cur = state.emos[state.idx]
      if (state.contact && state.gsr_us != null && cur && cur.g_base) out.skin = nz(state.gsr_us / cur.g_base - 1, TUNE.P_DEAD, TUNE.P_FULL)
    } else if (state.mode === 'idle') {
      out.skin = 0
    } else {
      out.skin = second(Ps)
    }
    return out
  }
  function idx(name) {
    for (var k = 0; k < 5; k++) if (SLICES[k].indexOf(name) >= 0) return k
    return -1
  }

  /* i quattro profili, per provare (ipotesi del generatore) */
  var FACE_ON = { despair: 0.78, panic: 0.88, euphoria: 0.76, rage: 0.88, revulsion: 0.55 }
  var FACE_OFF = { despair: 0.06, panic: 0.08, euphoria: 0.05, rage: 0.07, revulsion: 0.06 }
  var mix = function (f, s) { var o = { skin: s }; for (var k in f) o[k] = f[k]; return o }
  var PROFILES = { absolute: mix(FACE_OFF, 0.08), disguised: mix(FACE_OFF, 0.86), dramatic: mix(FACE_ON, 0.08), exposed: mix(FACE_ON, 0.86) }
  /* numero del profilo in muting.py (1 nessuno, 2 solo pelle, 3 solo volto, 4 entrambi) → nome di Abstand */
  var PROFILE_NAMES = { 1: 'absolute', 2: 'disguised', 3: 'dramatic', 4: 'exposed' }

  root.AbstandSand = { mount: mount, fromState: fromState, fromSensors: fromSensors, PROFILE_NAMES: PROFILE_NAMES, TUNE: TUNE, PROFILES: PROFILES, SLICES: SLICES.map(function (s) { return s[0] }) }
})(typeof window !== 'undefined' ? window : this)
