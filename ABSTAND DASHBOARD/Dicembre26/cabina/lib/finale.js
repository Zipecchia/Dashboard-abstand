/*
 * finale.js – dashboard finale della cabina (grafiche «Dashboard con passaggi», prova 2, 15 dic 2026).
 * Tutte le misure sono quelle delle grafiche (foglio 2464 × 1506) e vengono adattate allo schermo.
 * Il piatto di sabbia sta su un canvas a parte (abstand-sand.js), tra lo sfondo e il livello superiore.
 *
 * Passaggi (v.k = 0 → 1 e v.final = 0 → 1, li comanda cabina.html):
 *   1. dashboard vuota / piena: piatto in alto a sinistra, i 5 video sopra, i grafici di volto e pelle sotto
 *   2. «risultati inizio»  (k = 1):  il piatto si ingrandisce, restano solo i 4 profili in basso
 *   3. «risultati fine»    (final = 1): il profilo si accende, «Your profile is …» e il QR
 */
(function () {
  'use strict'
  const RW = 2464, RH = 1506
  const COLS = [44.5, 341.5, 638, 935, 1232, 1529, 1826, 2122.5, 2419.5]
  const ROWS = [44.5, 327, 611, 894, 1178, 1461]
  const INK = '#fdfdfd', BG = '#171615', GREY = '#797877', LINE = '#4a4947'
  const PLATE = { x: 489.5, y: 483, ring: 349, sand: 335 }          // piatto nella dashboard
  const BIG = { x: 633, y: 621, k: 1.331 }                          // piatto nei risultati (stessa grafica, più grande)
  const NAMES = ['EUPHORIA', 'RAGE', 'DESPAIR', 'REVULSION', 'PANIC']
  const TITLES = ['Euphoria', 'Rage', 'Despair', 'Revulsion', 'Panic']
  const PROF = ['absolute', 'disguised', 'dramatic', 'exposed']
  const CH = 14.84                                                  // larghezza di un carattere mono nelle grafiche (24,7 px)
  const MONO_SIZE = 24.7
  /* grafici: una striscia da x0 a x1, cinque tratti (uno per video). base = riga di riposo, h = altezza di 1.0 */
  const GRAPH = {
    x0: 935, x1: 2419.5,
    face: { base: 1138, h: 137, rest: 1138.5, fill: 1151, top: 894, key: 'vc' },
    skin: { base: 1439.3, h: 241, rest: 1423, fill: 1433, top: 1178, key: 'sc' },
  }
  const ICONS = { x: 187.5, dx: 297, y: 1285.5, side: 121, labelY: 1402, ref: [135, 146, 136, 127] }
  const QR = { cx: (COLS[6] + COLS[8]) / 2, cy: (ROWS[3] + ROWS[5]) / 2, side: 538 }   // centro del blocco 2x2
  const QRGREY = '#b4b3b1'
  const MONO = "'Abstand Mono','Marund Mono','IBM Plex Mono',Menlo,monospace"
  const SANS = "'Abstand Marund','Marund','Neue Haas Grotesk Display Pro','Inter','Helvetica Neue',Helvetica,Arial,sans-serif"

  /* due zone vuote nella griglia: A = dashboard (colonne 0-3, righe 0-3), B = risultati (colonne 0-4, righe 0-4) */
  const ZA = { c: 3, r: 3, stub: 10, ticks: false }
  const ZB = { c: 4, r: 4, stub: 19, ticks: true }

  const img = {}
  for (const k of PROF) { img[k] = new Image(); img[k].src = window.ABSTAND_SVG[k] }

  const G = { W: 0, H: 0, sx: 1, sy: 1, s: 1, dpr: 1 }
  const X = x => x * G.sx, Y = y => y * G.sy, U = v => v * G.s
  let back, top, sandSq, grain = null, thumbs = null, snap = null

  function fit(c) {
    c.width = Math.round(G.W * G.dpr); c.height = Math.round(G.H * G.dpr)
    c.getContext('2d').setTransform(G.dpr, 0, 0, G.dpr, 0, 0)
  }
  function layout(els) {
    if (els) ({ back, top, sandSq } = els)
    G.W = innerWidth; G.H = innerHeight; G.dpr = Math.min(2, devicePixelRatio || 1)
    G.sx = G.W / RW; G.sy = G.H / RH; G.s = Math.min(G.sx, G.sy)
    fit(back); fit(top)
    const side = U(PLATE.sand / 0.4)      // abstand-sand disegna il piatto con raggio 0,4 × lato
    Object.assign(sandSq.style, { width: side + 'px', height: side + 'px', left: X(PLATE.x) - side / 2 + 'px', top: Y(PLATE.y) - side / 2 + 'px', transformOrigin: '50% 50%' })
    grain = null; thumbs = null
  }

  function text(c, str, x, y, size, color, o = {}) {
    c.font = (o.weight || 400) + ' ' + U(size) + 'px ' + (o.sans ? SANS : MONO)
    c.fillStyle = color; c.textAlign = o.align || 'left'; c.textBaseline = o.base || 'middle'
    c.fillText(str, X(x), Y(y))
  }
  /* testo mono che occupa la stessa larghezza delle grafiche anche se il font di ripiego e' diverso */
  function mono(c, str, x, y, color) {
    c.font = '400 ' + U(MONO_SIZE) + 'px ' + MONO; c.textAlign = 'left'; c.textBaseline = 'middle'
    const k = U(CH * str.length) / c.measureText(str).width
    c.save(); c.translate(X(x), Y(y)); c.scale(k, 1); c.fillStyle = color; c.fillText(str, 0, 0); c.restore()
  }
  /* testo sans con la larghezza delle grafiche (k fissato da una riga, uguale per le altre) */
  function sansFit(c, str, x, y, size, refW, o = {}) {
    c.font = (o.weight || 400) + ' ' + U(size) + 'px ' + SANS; c.textAlign = o.align || 'left'; c.textBaseline = o.base || 'middle'
    const k = o.k || U(refW) / c.measureText(str).width
    c.save(); c.translate(X(x), Y(y)); c.scale(k, 1); c.fillStyle = o.color || INK; c.fillText(str, 0, 0); c.restore()
    return k
  }

  /* ---------- griglia 8 × 5 con zona vuota (piatto) ---------- */
  /* tratti visibili di una linea: orient 'h' (riga j, lungo x) o 'v' (colonna i, lungo y) */
  function spans(z, orient, idx) {
    if (!z) return [[0, orient === 'h' ? RW : RH]]
    if (orient === 'h') {
      if (idx === 0 || idx >= z.r) return [[0, RW]]
      return [[0, COLS[0] + 7], [COLS[z.c] - z.stub, RW]]
    }
    if (idx === 0 || idx >= z.c) return [[0, RH]]
    return [[0, ROWS[0] + (z.ticks ? 16 : 0)], [ROWS[z.r] - (z.ticks ? 13 : 0), RH]]
  }
  const inSpans = (list, v) => list.some(([a, b]) => v >= a && v <= b)
  const dotVisible = (z, i, j) => !z || !(i > 0 && i < z.c && j > 0 && j < z.r)

  /* z0 → z1 con k da 0 a 1 (null = griglia intera). Le parti comuni restano ferme, le altre sfumano. */
  function grid(c, z0, z1, k) {
    c.strokeStyle = LINE; c.lineWidth = Math.max(1, U(2.6))
    const draw = (orient, idx) => {
      const pos = orient === 'h' ? ROWS[idx] : COLS[idx]
      const a = spans(z0, orient, idx), b = spans(z1, orient, idx)
      const cuts = [...new Set([0, orient === 'h' ? RW : RH, ...a.flat(), ...b.flat()])].sort((p, q) => p - q)
      for (let n = 0; n < cuts.length - 1; n++) {
        const p = cuts[n], q = cuts[n + 1], mid = (p + q) / 2, ia = inSpans(a, mid), ib = inSpans(b, mid)
        const al = ia && ib ? 1 : ia ? 1 - k : ib ? k : 0
        if (al <= 0) continue
        c.globalAlpha = al; c.beginPath()
        if (orient === 'h') c.moveTo(Math.round(X(p)) + .5, Math.round(Y(pos)) + .5), c.lineTo(Math.round(X(q)) + .5, Math.round(Y(pos)) + .5)
        else c.moveTo(Math.round(X(pos)) + .5, Math.round(Y(p)) + .5), c.lineTo(Math.round(X(pos)) + .5, Math.round(Y(q)) + .5)
        c.stroke()
      }
    }
    c.save()
    for (let j = 0; j < ROWS.length; j++) draw('h', j)
    for (let i = 0; i < COLS.length; i++) draw('v', i)
    c.fillStyle = '#cfcecc'
    for (let i = 0; i < COLS.length; i++) for (let j = 0; j < ROWS.length; j++) {
      const ia = dotVisible(z0, i, j), ib = dotVisible(z1, i, j), al = ia && ib ? 1 : ia ? 1 - k : ib ? k : 0
      if (al <= 0) continue
      c.globalAlpha = al; c.beginPath(); c.arc(Math.round(X(COLS[i])) + .5, Math.round(Y(ROWS[j])) + .5, Math.max(1.5, U(4.5)), 0, 7); c.fill()
    }
    c.restore()
  }

  /* schermate prima dei video: tagli nella griglia attorno al testo.
     cuts.v = [[colonna, rigaDa, rigaA]] linee verticali tolte tra due righe · cuts.h = [[riga, colonnaDa, colonnaA]] linee orizzontali.
     Restano i moncherini ai due capi (tacche) e i puntini sui bordi della zona. */
  function applyCuts(c, cuts) {
    const t = Math.max(3, U(7)), r = Math.max(1.5, U(4.5))
    const vin = (i, j) => (cuts.v || []).some(([ci, a, b]) => ci === i && j > a && j < b)
    const hin = (i, j) => (cuts.h || []).some(([rj, a, b]) => rj === j && i > a && i < b)
    c.save(); c.fillStyle = BG
    for (const [col, a, b] of cuts.v || []) c.fillRect(Math.round(X(COLS[col])) - t / 2, Y(ROWS[a] + 16), t, Y(ROWS[b] - ROWS[a] - 29))
    for (const [row, a, b] of cuts.h || []) c.fillRect(X(COLS[a] + 19), Math.round(Y(ROWS[row])) - t / 2, X(COLS[b] - COLS[a] - 38), t)
    for (let i = 1; i < COLS.length - 1; i++) for (let j = 1; j < ROWS.length - 1; j++) if (vin(i, j) && hin(i, j)) {
      c.beginPath(); c.arc(Math.round(X(COLS[i])) + .5, Math.round(Y(ROWS[j])) + .5, r + 2, 0, 7); c.fill()
    }
    c.restore()
  }

  /* grana della sabbia sotto le curve: disegnata una volta, poi ritagliata */
  function grainPattern(c) {
    if (grain) return grain
    const n = 256, cv = document.createElement('canvas'); cv.width = cv.height = n
    const x = cv.getContext('2d')
    let seed = 7
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
    for (let i = 0; i < 15000; i++) {
      x.fillStyle = 'rgba(253,253,253,' + (0.08 + rnd() * rnd() * 0.5).toFixed(2) + ')'
      x.fillRect(Math.floor(rnd() * n), Math.floor(rnd() * n), 1.4, 1.4)
    }
    grain = c.createPattern(cv, 'repeat')
    grain.setTransform(new DOMMatrix().scale(Math.max(.6, G.s)))
    return grain
  }

  /* una striscia continua: cinque tratti (uno per emozione), ognuno rivelato fino alla sua quota q.
     Restituisce il massimo raggiunto finora (0..1) e la sua quota y. */
  function graph(c, cols, g) {
    const pts = [], w = (GRAPH.x1 - GRAPH.x0) / 5
    let max = 0, min = 1
    cols.forEach((col, k) => {
      const d = col[g.key], n = d.length, lim = col.q > 0 ? col.q * (n - 1) : -1
      for (let i = k ? 1 : 0; i < n && i <= lim; i++) {            // il primo punto coincide con l'ultimo della colonna prima
        pts.push([GRAPH.x0 + w * k + w * i / (n - 1), g.base - d[i] * g.h]); if (d[i] > max) max = d[i]; if (d[i] < min) min = d[i]
      }
    })
    const maxY = g.base - max * g.h
    const front = pts.length ? pts[pts.length - 1][0] : GRAPH.x0
    const lw = Math.max(1.4, U(4.2))
    /* parte non ancora raccontata: la linea prosegue piatta dall'ultimo punto, come un monitor (nessuno scalino) */
    const ry = pts.length ? pts[pts.length - 1][1] : g.rest
    if (front < GRAPH.x1 - 1) {
      c.beginPath(); c.moveTo(X(front), Y(ry)); c.lineTo(X(GRAPH.x1), Y(ry)); c.strokeStyle = INK; c.lineWidth = lw; c.stroke()
    }
    if (pts.length >= 2) {
      const path = () => {
        c.moveTo(X(pts[0][0]), Y(pts[0][1]))
        for (let i = 1; i < pts.length - 1; i++) c.quadraticCurveTo(X(pts[i][0]), Y(pts[i][1]), X((pts[i][0] + pts[i + 1][0]) / 2), Y((pts[i][1] + pts[i + 1][1]) / 2))
        c.lineTo(X(front), Y(pts[pts.length - 1][1]))
      }
      c.save(); c.beginPath(); path(); c.lineTo(X(front), Y(g.fill)); c.lineTo(X(GRAPH.x0), Y(g.fill)); c.closePath(); c.clip()
      c.fillStyle = grainPattern(c); c.fillRect(X(GRAPH.x0), Y(g.base - g.h - 5), X(GRAPH.x1 - GRAPH.x0), Y(g.h + 30))
      const fade = c.createLinearGradient(0, Y(g.fill - 83), 0, Y(g.fill))
      fade.addColorStop(0, 'rgba(23,22,21,0)'); fade.addColorStop(1, 'rgba(23,22,21,.75)')
      c.fillStyle = fade; c.fillRect(X(GRAPH.x0), Y(g.fill - 83), X(GRAPH.x1 - GRAPH.x0), Y(83))
      c.restore()
      c.beginPath(); path(); c.strokeStyle = INK; c.lineWidth = lw; c.lineJoin = 'round'; c.stroke()
    }
    return { max, min: pts.length ? min : 0 }
  }

  /* fotografia del piatto vuoto (la prende cabina.html a inizio resoconto): serve alle due miniature */
  function snapshot(cv) {
    if (snap || !cv || !cv.width) return
    snap = document.createElement('canvas'); snap.width = cv.width; snap.height = cv.height
    snap.getContext('2d').drawImage(cv, 0, 0); thumbs = null
  }
  /* le due miniature del piatto: anello esterno (volto) e interno (pelle). Stessa sabbia del piatto vuoto, una delle due metà spenta */
  function thumb(which) {
    const px = Math.ceil(U(206) * G.dpr), cv = document.createElement('canvas'); cv.width = cv.height = px
    const x = cv.getContext('2d'); x.fillStyle = BG; x.fillRect(0, 0, px, px)
    const u = G.s * G.dpr, ds = PLATE.sand / 0.4 * (99 / 335) * u, c0 = px / 2
    x.imageSmoothingQuality = 'high'; x.drawImage(snap, (px - ds) / 2, (px - ds) / 2, ds, ds)
    x.fillStyle = which === 'outer' ? 'rgba(23,22,21,.55)' : 'rgba(23,22,21,.8)'
    x.beginPath()
    if (which === 'inner') x.rect(0, 0, px, px)
    x.arc(c0, c0, 99 * .6 * u, 0, 7); x.fill(which === 'inner' ? 'evenodd' : 'nonzero')
    return cv
  }

  /* la dashboard con i dati (svanisce quando si passa ai risultati) */
  function panel(c, m) {
    /* i 5 video: riquadro vuoto sopra, nome sotto */
    TITLES.forEach((n, k) => {
      const x = 952 + 296.25 * k
      mono(c, 'VIDEO 0' + (k + 1), x, 643.5, INK)
      mono(c, n, x, 679.5, INK)
    })
    /* anello esterno / interno: miniatura + descrizione */
    if (snap) {                                                      // finche' non c'e' la fotografia non si disegna niente
      if (!thumbs) thumbs = { outer: thumb('outer'), inner: thumb('inner') }
      const ts = U(206)
      c.drawImage(thumbs.outer, X(194) - ts / 2, Y(1036) - ts / 2, ts, ts)
      c.drawImage(thumbs.inner, X(194) - ts / 2, Y(1322) - ts / 2, ts, ts)
    }
    for (const [y, rows] of [[924.5, [['OUTER RING', INK], ['Expressive', GREY], ['boundary', GREY], ['Face', INK]]],
                             [1209, [['INNER RING', INK], ['Psychological', GREY], ['boundary', GREY], ['Skin', INK]]]]) {
      rows.forEach(([str, col], i) => mono(c, str, 356, y + 36 * i, col))
    }
    /* grafici e valori massimi */
    const f = graph(c, m.cols, GRAPH.face), s = graph(c, m.cols, GRAPH.skin)
    const lo = m.range ? m.range[0] : 0, hi = m.range ? m.range[1] : 0
    const span = Math.max(hi - lo, .15 * lo, .5)
    const uS = v => (m.range ? (lo + (v - .08) / .9 * span).toFixed(2) + ' µS' : v.toFixed(2))
    const has = f.max > 0 || s.max > 0 || m.cols.some(cc => cc.q > 0)
    const rows = [
      [926.5, has ? f.max.toFixed(2) : '0', 'Face max'], [1111, has ? f.min.toFixed(2) : '0', 'Face min'],
      [1209, has ? uS(s.max) : '0', 'Skin max'], [1393.5, has ? uS(s.min) : '0', 'Skin min']]
    for (const [y, val, label] of rows) { mono(c, val, 655, y, INK); mono(c, label, 655, y + 33.5, GREY) }
  }

  /* piatto: posizione e scala (k = 0 dashboard, 1 risultati) */
  const lerp = (a, b, k) => a + (b - a) * k
  const plateAt = v => ({ x: lerp(PLATE.x, BIG.x, v.k), y: lerp(PLATE.y, BIG.y, v.k), s: lerp(1, BIG.k, v.k) })

  /* i quattro profili in basso (risultati) */
  function profiles(c, m, v) {
    PROF.forEach((k, i) => {
      const mine = m.profile === i + 1, x = ICONS.x + ICONS.dx * i
      const a = v.k * (mine ? lerp(.34, 1, v.final) : .34)
      if (a <= 0) return
      c.save(); c.globalAlpha = a
      const side = U(ICONS.side)
      if (img[k].complete) c.drawImage(img[k], X(x) - side / 2, Y(ICONS.y) - side / 2, side, side)
      sansFit(c, k[0].toUpperCase() + k.slice(1), x, ICONS.labelY, 33, ICONS.ref[i], { align: 'center', base: 'alphabetic' })
      c.restore()
    })
  }

  /* sfondo. v = stato dei passaggi: k (piatto grande, risultati), final (profilo, titolo, QR) */
  function drawBack(m, v) {
    const c = back.getContext('2d')
    c.fillStyle = BG; c.fillRect(0, 0, G.W, G.H)
    grid(c, ZA, ZB, v.k)
    if (v.final > 0 && m.profile) {                                   // ultimo passaggio
      const r = Math.max(1.5, U(4.5)), t = U(7)
      c.save(); c.globalAlpha = v.final
      const eraseV = (col, r0, r1) => { c.fillStyle = BG; c.fillRect(Math.round(X(COLS[col])) - t / 2, Y(ROWS[r0]) + r + 1, t, Y(ROWS[r1] - ROWS[r0]) - 2 * r - 2) }
      eraseV(7, 1, 2)                                                 // titolo: nessuna verticale dietro (come nel mockup)
      c.restore()
    }
    if (v.k < 1) { c.save(); c.globalAlpha = 1 - v.k; panel(c, m); c.restore() }
    if (v.k > 0) profiles(c, m, v)
    verdict(c, m, v)
  }

  /* ultimo passaggio: «Your profile is …», «Scan the QR…» e il codice */
  function verdict(c, m, v) {
    if (v.final <= 0 || !m.profile) return
    const name = PROF[m.profile - 1]
    c.save(); c.globalAlpha = v.final
    const k = sansFit(c, 'Your profile', 2386, 444, 96, 516, { align: 'right', base: 'alphabetic', weight: 500 })
    sansFit(c, 'is ' + name, 2386, 559, 96, 0, { align: 'right', base: 'alphabetic', weight: 500, k })
    mono(c, 'Scan the QR to learn more', 1857, 805, INK)
    mono(c, 'and start the training', 1857, 841, INK)
    // freccia: Freccia_destra.svg (24 x 24) ruotata di 90 gradi, punta in giu'
    const arrow = new Path2D('M16.5254 14.1417C17.1788 13.5125 16.7916 12.7381 16.0414 12.7381H3.19122V11.2377H16.0414C16.7674 11.2377 17.1546 10.5117 16.5254 9.8825L12.0484 5.5507L13.0648 4.5343L20.8088 11.9879L13.089 19.4657L12.0484 18.4735L16.5254 14.1417Z')
    c.save(); c.translate(X(2367), Y(825)); c.rotate(Math.PI / 2); c.scale(U(3.6), U(3.6)); c.translate(-12, -12)
    c.fillStyle = INK; c.fill(arrow); c.restore()
    c.restore()
    if (m.qr) drawQR(c, m.qr, v.final)
  }

  /* livello sopra la sabbia: cerchio, tacche, valori, lente */
  function drawTop(m, sand, v) {
    const c = top.getContext('2d')
    c.clearRect(0, 0, G.W, G.H)
    const p = plateAt(v)
    sandSq.style.transform = 'translate(' + (X(p.x) - X(PLATE.x)) + 'px,' + (Y(p.y) - Y(PLATE.y)) + 'px) scale(' + p.s + ')'
    c.save()
    c.translate(X(p.x), Y(p.y)); c.scale(p.s, p.s); c.translate(-X(PLATE.x), -Y(PLATE.y))     // da qui in poi: coordinate del piatto piccolo
    const cx = X(PLATE.x), cy = Y(PLATE.y), r = U(PLATE.ring)
    c.strokeStyle = 'rgba(253,253,253,.8)'; c.lineWidth = Math.max(1, U(2))
    c.beginPath(); c.arc(cx, cy, r, 0, 7); c.stroke()
    const dy = PLATE.y - 759, dx = PLATE.x - 490                      // le misure del piatto sono quelle di prima, solo spostate
    const at = [[490, 348, 'center'], [887, 617, 'right'], [718, 1082, 'center'], [262, 1082, 'center'], [93, 617, 'left']]
    const hi = Math.max(...m.plate), top1 = hi > 0.08 ? m.plate.indexOf(hi) : -1
    for (let k = 0; k < 5; k++) {
      const a = -Math.PI / 2 + k * 2 * Math.PI / 5
      c.beginPath(); c.moveTo(cx + Math.cos(a) * r, cy + Math.sin(a) * r); c.lineTo(cx + Math.cos(a) * (r + U(23)), cy + Math.sin(a) * (r + U(23))); c.stroke()
      const [x, y, align] = at[k], rows = [NAMES[k], m.plate[k].toFixed(4)]
      if (k === top1) rows.push('▲ MAX')
      rows.forEach((str, i) => text(c, str, x + dx, y + dy + i * 16.5, 15, INK, { align }))
    }
    if (m.zoom && sand.width) {
      const side = U(PLATE.sand / 0.4), kk = sand.width / side, left = X(PLATE.x) - side / 2, tp = Y(PLATE.y) - side / 2
      const bx = X(694 + dx), by = Y(540 + dy), bs = U(56), zx = X(745 + dx), zy = Y(423 + dy), zs = U(142)
      c.fillStyle = BG; c.fillRect(zx, zy, zs, zs)
      c.imageSmoothingEnabled = true
      c.drawImage(sand, (bx - left) * kk, (by - tp) * kk, bs * kk, bs * kk, zx, zy, zs, zs)
      c.lineWidth = Math.max(1, U(2)); c.strokeStyle = INK
      c.strokeRect(bx, by, bs, bs); c.strokeRect(zx, zy, zs, zs)
      text(c, m.zoom, 887 + dx, 410 + dy, 15, INK, { align: 'right' })
    }
    c.restore()
  }

  /* QR a puntini. qr.finder: 'blocks' = i tre mirini pieni con gli angoli arrotondati (si leggono su tutti i telefoni),
     'dots' = mirini fatti di puntini, come nella grafica. */
  function makeQR(str) {
    try { const q = qrcode(0, 'L'); q.addData(str); q.make(); return q } catch (e) { return null }
  }
  const FR = .66                                                    // puntini dei mirini un po' piu grandi: si toccano e il lettore li vede come un quadrato
  function drawQR(c, qr, alpha) {
    const q = qr.q, n = q.getModuleCount(), side = U(qr.size || QR.side), x0 = X(QR.cx) - side / 2, y0 = Y(QR.cy) - side / 2, m = side / n
    const blocks = qr.finder !== 'dots'
    c.save(); c.globalAlpha = alpha
    if (!qr.dark) { c.fillStyle = INK; c.fillRect(x0 - 3 * m, y0 - 3 * m, side + 6 * m, side + 6 * m) }
    const fg = qr.dark ? QRGREY : BG, bg = qr.dark ? BG : INK
    const isFinder = (r, col) => (r < 7 && col < 7) || (r < 7 && col >= n - 7) || (r >= n - 7 && col < 7)
    const finder = (r, col) => blocks && ((r < 7 && col < 7) || (r < 7 && col >= n - 7) || (r >= n - 7 && col < 7))
    c.fillStyle = fg
    for (let r = 0; r < n; r++) for (let col = 0; col < n; col++) if (q.isDark(r, col) && !finder(r, col)) {
      c.beginPath(); c.arc(x0 + (col + .5) * m, y0 + (r + .5) * m, m * (isFinder(r, col) ? FR : .5), 0, 7); c.fill()
    }
    if (blocks) for (const [r, col] of [[0, 0], [0, n - 7], [n - 7, 0]]) {
      const x = x0 + col * m, y = y0 + r * m
      for (const [inset, size, color, rad] of [[0, 7, fg, 1.6], [1, 5, bg, 1], [2, 3, fg, .6]]) {
        c.fillStyle = color; c.beginPath(); c.roundRect(x + inset * m, y + inset * m, size * m, size * m, rad * m); c.fill()
      }
    }
    c.restore()
  }

  window.Finale = { layout, drawBack, drawTop, makeQR, snapshot, hasSnap: () => !!snap, grid: (c, W, H, cuts) => { Object.assign(G, { W, H, sx: W / RW, sy: H / RH, s: Math.min(W / RW, H / RH) }); grid(c, null, null, 0); if (cuts) applyCuts(c, cuts) }, COLS, ROWS, QR }
})()
