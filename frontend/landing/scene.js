/**
 * Cyberpunk Three.js stage for the HW2C Studio landing page.
 *
 * Procedural geometry + canvas-generated circuit textures only (no external
 * assets), so GitHub Pages serves the scene offline. Decorative (aria-hidden):
 * degrades to a CSS gradient when WebGL is unavailable, honors reduced motion,
 * pauses rendering when hidden, and drops Bloom on mobile for frame budget.
 */
import * as THREE from 'three'
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js'
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js'
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js'

const NEON = {
  cyan: 0x22d3ee,
  magenta: 0xff2e97,
  purple: 0xa855f7,
  blue: 0x3b82f6,
  green: 0x10b981,
  amber: 0xf59e0b,
}

const PHASES = {
  // Hero camera looks left of the chip so the 3D package sits in the right half,
  // clear of the headline and lead copy on both desktop and mobile.
  hero:        { pos: [2.5, 1.9, 6.4],  look: [-1.9, 0, 0], spin: 0.12, tint: NEON.cyan },
  positioning: { pos: [-3.2, 1.5, 6.0], look: [0, 0, 0],    spin: 0.10, tint: NEON.cyan },
  features:    { pos: [3.4, 2.4, 5.6],  look: [0, 0, 0],    spin: 0.14, tint: NEON.magenta },
  flow:        { pos: [0.2, 3.4, 6.2],  look: [0, 0, 0],    spin: 0.12, tint: NEON.purple },
  pomodoro:    { pos: [2.6, 1.6, 6.2],  look: [0, 0, 0],    spin: 0.14, tint: NEON.amber },
  project:     { pos: [-2.6, 2.0, 6.0], look: [0, 0, 0],    spin: 0.08, tint: NEON.blue },
}

const FOCUS = {
  pins:    { pos: [0.1, 4.6, 4.2],  look: [0, 0, 0], tint: NEON.cyan },
  tasks:   { pos: [4.6, 1.2, 4.4],  look: [0, 0, 0], tint: NEON.green },
  luigi:   { pos: [-4.6, 1.2, 4.4], look: [0, 0, 0], tint: NEON.magenta },
  project: { pos: [0.0, 1.0, 4.2],  look: [0, 0, 0], tint: NEON.blue },
  eda:     { pos: [-3.2, 3.8, 5.0], look: [0, 0, 0], tint: NEON.cyan },
  debug:   { pos: [4.8, 0.3, 3.8],  look: [0, 0, 0], tint: NEON.amber },
}

/** Procedural circuit-trace texture for the MCU die (no network fetch). */
function makeCircuitTexture() {
  const c = document.createElement('canvas')
  c.width = c.height = 256
  const g = c.getContext('2d')
  g.fillStyle = '#050b14'
  g.fillRect(0, 0, 256, 256)
  g.strokeStyle = 'rgba(34,211,238,0.55)'
  g.lineWidth = 2
  // Manhattan-style traces with pads
  for (let i = 0; i < 26; i++) {
    const x = 16 + ((i * 37) % 224)
    const y = 16 + ((i * 61) % 224)
    const horizontal = i % 2 === 0
    const len = 26 + ((i * 19) % 54)
    g.beginPath()
    g.moveTo(x, y)
    if (horizontal) { g.lineTo(x + len, y); g.lineTo(x + len + 12, y + 12) }
    else { g.lineTo(x, y + len); g.lineTo(x + 12, y + len + 12) }
    g.stroke()
    g.fillStyle = i % 3 === 0 ? '#ff2e97' : '#22d3ee'
    g.beginPath()
    g.arc(x, y, 2.6, 0, Math.PI * 2)
    g.fill()
  }
  // Central die core block
  g.strokeStyle = 'rgba(255,46,151,0.7)'
  g.lineWidth = 3
  g.strokeRect(86, 86, 84, 84)
  g.strokeStyle = 'rgba(34,211,238,0.4)'
  g.lineWidth = 1
  g.strokeRect(62, 62, 132, 132)
  const tex = new THREE.CanvasTexture(c)
  tex.colorSpace = THREE.SRGBColorSpace
  return tex
}

/** Silkscreen label texture for peripheral keycaps (KEY1 / KEY2 / WKUP). */
function makeLabelTexture(text, hex) {
  const c = document.createElement('canvas')
  c.width = 128; c.height = 128
  const g = c.getContext('2d')
  g.fillStyle = '#071321'
  g.fillRect(0, 0, 128, 128)
  g.strokeStyle = hex
  g.lineWidth = 6
  g.strokeRect(5, 5, 118, 118)
  g.fillStyle = hex
  g.font = 'bold 34px monospace'
  g.textAlign = 'center'
  g.textBaseline = 'middle'
  g.fillText(text, 64, 64)
  return new THREE.CanvasTexture(c)
}

/** Vertical gradient alpha texture for the LED light column (no white blowout). */
function makeBeamTexture() {
  const c = document.createElement('canvas')
  c.width = 16; c.height = 128
  const g = c.getContext('2d')
  const grad = g.createLinearGradient(0, 0, 0, 128)
  grad.addColorStop(0, 'rgba(255,255,255,0)')
  grad.addColorStop(0.25, 'rgba(255,255,255,0.35)')
  grad.addColorStop(0.75, 'rgba(255,255,255,0.55)')
  grad.addColorStop(1, 'rgba(255,255,255,0)')
  g.fillStyle = grad
  g.fillRect(0, 0, 16, 128)
  return new THREE.CanvasTexture(c)
}

/** Additive glow halo sprite built from a radial canvas gradient. */
function makeGlowTexture() {
  const c = document.createElement('canvas')
  c.width = c.height = 128
  const g = c.getContext('2d')
  const grad = g.createRadialGradient(64, 64, 2, 64, 64, 64)
  grad.addColorStop(0, 'rgba(255,255,255,0.95)')
  grad.addColorStop(0.25, 'rgba(255,255,255,0.45)')
  grad.addColorStop(0.6, 'rgba(255,255,255,0.12)')
  grad.addColorStop(1, 'rgba(255,255,255,0)')
  g.fillStyle = grad
  g.fillRect(0, 0, 128, 128)
  return new THREE.CanvasTexture(c)
}

export function createStage(canvas) {
  const mobile = window.matchMedia('(max-width: 780px)').matches
  // Mobile framing: look higher so the chip + peripheral cluster sits in the
  // lower half of the viewport, below the hero copy instead of behind it.
  if (mobile) {
    PHASES.hero = { ...PHASES.hero, pos: [2.4, 1.5, 6.9], look: [-0.4, 1.08, 0] }
  }

  let renderer
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false, powerPreference: 'high-performance' })
  } catch {
    document.body.classList.add('no-webgl')
    return { setPhase() {}, setFocus() {}, pulseSignal() {}, setPomodoroPhase() {}, setPaused() {}, isPaused: () => true, dispose() {} }
  }

  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, mobile ? 1.5 : 2))
  renderer.setSize(window.innerWidth, window.innerHeight, false)
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = 0.92

  const scene = new THREE.Scene()
  scene.background = new THREE.Color(0x070c14)
  scene.fog = new THREE.FogExp2(0x070c14, 0.038)
  const camera = new THREE.PerspectiveCamera(42, window.innerWidth / window.innerHeight, 0.1, 100)
  camera.position.set(...PHASES.hero.pos)

  // Desktop Bloom; mobile renders directly to preserve frame budget.
  let composer = null
  let bloom = null
  if (!mobile) {
    composer = new EffectComposer(renderer)
    composer.addPass(new RenderPass(scene, camera))
    bloom = new UnrealBloomPass(
      new THREE.Vector2(window.innerWidth, window.innerHeight),
      0.38, // strength — restrained so circuit/peripheral detail stays crisp
      0.30, // radius
      0.62, // threshold — only the brightest neon cores bloom
    )
    composer.addPass(bloom)
    composer.addPass(new OutputPass())
  }

  // --- lighting: cyan key + magenta rim (classic cyberpunk duo) ---
  scene.add(new THREE.AmbientLight(0x60a5fa, 0.5))
  const key = new THREE.PointLight(NEON.cyan, 46, 24)
  key.position.set(3, 4, 5)
  scene.add(key)
  const rim = new THREE.PointLight(NEON.magenta, 34, 20)
  rim.position.set(-4, 1.5, -3)
  scene.add(rim)
  const under = new THREE.PointLight(NEON.purple, 22, 14)
  under.position.set(0, -1.8, 0)
  scene.add(under)

  const root = new THREE.Group()
  if (mobile) root.scale.setScalar(0.78)
  scene.add(root)
  const glowTex = makeGlowTexture()
  const circuitTex = makeCircuitTexture()

  function glowSprite(color, size, opacity = 0.65) {
    const s = new THREE.Sprite(new THREE.SpriteMaterial({
      map: glowTex, color, transparent: true, opacity,
      blending: THREE.AdditiveBlending, depthWrite: false,
    }))
    s.scale.set(size, size, 1)
    return s
  }

  // --- cyber grid floor (neon horizon) ---
  const grid = new THREE.GridHelper(22, 44, NEON.cyan, 0x164e63)
  grid.position.y = -0.56
  grid.material.transparent = true
  grid.material.opacity = 0.22
  scene.add(grid)
  const grid2 = new THREE.GridHelper(22, 11, NEON.magenta, NEON.magenta)
  grid2.position.y = -0.555
  grid2.material.transparent = true
  grid2.material.opacity = 0.1
  scene.add(grid2)

  // --- PCB board with neon edge + corner brackets ---
  const board = new THREE.Mesh(
    new THREE.BoxGeometry(6.2, 0.12, 6.2),
    new THREE.MeshStandardMaterial({ color: 0x071626, roughness: 0.7, metalness: 0.35 }),
  )
  board.position.y = -0.42
  root.add(board)
  const boardEdge = new THREE.LineSegments(
    new THREE.EdgesGeometry(board.geometry),
    new THREE.LineBasicMaterial({ color: NEON.cyan, transparent: true, opacity: 0.85 }),
  )
  boardEdge.position.copy(board.position)
  root.add(boardEdge)
  const boardGlow = glowSprite(NEON.cyan, 7.5, 0.1)
  boardGlow.position.y = -0.45
  root.add(boardGlow)

  // --- MCU package (LQFP64) with etched circuit top ---
  const pkg = new THREE.Mesh(
    new THREE.BoxGeometry(2.5, 0.34, 2.5),
    new THREE.MeshStandardMaterial({ color: 0x090e18, roughness: 0.3, metalness: 0.6 }),
  )
  pkg.position.y = -0.16
  root.add(pkg)
  const pkgEdge = new THREE.LineSegments(
    new THREE.EdgesGeometry(pkg.geometry),
    new THREE.LineBasicMaterial({ color: NEON.magenta, transparent: true, opacity: 0.95 }),
  )
  pkgEdge.position.copy(pkg.position)
  root.add(pkgEdge)

  // Illuminated die window with procedural circuit traces
  const dieMat = new THREE.MeshStandardMaterial({
    color: 0x0b1a2e,
    map: circuitTex,
    emissive: NEON.cyan,
    emissiveMap: circuitTex,
    emissiveIntensity: 0.85,
    roughness: 0.18,
    metalness: 0.7,
  })
  const die = new THREE.Mesh(new THREE.BoxGeometry(1.55, 0.04, 1.55), dieMat)
  die.position.y = 0.03
  root.add(die)
  const dieGlow = glowSprite(NEON.cyan, 2.6, 0.26)
  dieGlow.position.y = 0.12
  root.add(dieGlow)

  // Floating holographic energy core above the die
  const core = new THREE.Group()
  core.position.y = 0.46
  root.add(core)
  const coreMat = new THREE.MeshBasicMaterial({ color: NEON.cyan, wireframe: true, transparent: true, opacity: 0.9 })
  const coreMesh = new THREE.Mesh(new THREE.IcosahedronGeometry(0.2, 1), coreMat)
  core.add(coreMesh)
  const coreInner = new THREE.Mesh(
    new THREE.IcosahedronGeometry(0.1, 0),
    new THREE.MeshBasicMaterial({ color: NEON.magenta }),
  )
  core.add(coreInner)
  const coreHalo = glowSprite(NEON.cyan, 1.1, 0.28)
  core.add(coreHalo)

  // Two orthogonal holographic scan rings
  const scanRings = []
  for (let i = 0; i < 2; i++) {
    const r = new THREE.Mesh(
      new THREE.TorusGeometry(0.48 + i * 0.18, 0.012, 8, 72),
      new THREE.MeshBasicMaterial({ color: i ? NEON.magenta : NEON.cyan, transparent: true, opacity: 0.75 }),
    )
    r.rotation.x = i ? Math.PI / 3 : Math.PI / 2.2
    r.rotation.y = i ? 0.4 : -0.3
    core.add(r)
    scanRings.push(r)
  }
  // Vertical holographic beams from package corners
  const beams = []
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    const beam = new THREE.Mesh(
      new THREE.CylinderGeometry(0.008, 0.008, 1.1, 6),
      new THREE.MeshBasicMaterial({ color: NEON.magenta, transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending }),
    )
    beam.position.set(sx * 1.18, 0.4, sz * 1.18)
    root.add(beam)
    beams.push(beam)
  }

  // --- 64 pins: per-instance neon scanning wave ---
  const pinGeo = new THREE.BoxGeometry(0.22, 0.06, 0.075)
  const pinMat = new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false })
  const pins = new THREE.InstancedMesh(pinGeo, pinMat, 64)
  const dummy = new THREE.Object3D()
  const pinBase = []
  let idx = 0
  for (let side = 0; side < 4; side++) {
    for (let i = 0; i < 16; i++) {
      const t = (i - 7.5) * 0.145
      let x, z, rot = 0
      if (side === 0) { x = t; z = 1.36 }
      if (side === 1) { x = 1.36; z = -t; rot = Math.PI / 2 }
      if (side === 2) { x = -t; z = -1.36 }
      if (side === 3) { x = -1.36; z = t; rot = Math.PI / 2 }
      dummy.position.set(x, -0.16, z)
      dummy.rotation.y = rot
      dummy.updateMatrix()
      pins.setMatrixAt(idx, dummy.matrix)
      pinBase.push({ x, z })
      idx++
    }
  }
  pins.instanceMatrix.needsUpdate = true
  root.add(pins)

  // --- peripheral nodes: 3D keys + status LED, wired to the MCU ---
  const peripherals = [
    { key: 'KEY1', pos: [-1.5, -0.2, 2.45], pin: [-0.58, -0.12, 1.36], color: NEON.cyan },
    { key: 'KEY2', pos: [0.0, -0.2, 2.45],  pin: [0.0, -0.12, 1.36],   color: NEON.green },
    { key: 'WKUP', pos: [1.5, -0.2, 2.45],  pin: [0.58, -0.12, 1.36],  color: NEON.amber },
  ]
  const keyCaps = {}
  const tubes = []
  const flowDots = []

  peripherals.forEach((p, pi) => {
    const group = new THREE.Group()
    group.position.set(...p.pos)
    root.add(group)
    // housing + neon ring + keycap
    const base = new THREE.Mesh(
      new THREE.CylinderGeometry(0.28, 0.32, 0.12, 6),
      new THREE.MeshStandardMaterial({ color: 0x0d1726, metalness: 0.7, roughness: 0.3 }),
    )
    group.add(base)
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.29, 0.018, 8, 32),
      new THREE.MeshBasicMaterial({ color: p.color, toneMapped: false }),
    )
    ring.rotation.x = Math.PI / 2
    ring.position.y = 0.07
    group.add(ring)
    const cap = new THREE.Mesh(
      new THREE.CylinderGeometry(0.24, 0.26, 0.18, 6),
      new THREE.MeshStandardMaterial({ color: p.color, emissive: p.color, emissiveIntensity: 0.55, metalness: 0.4, roughness: 0.25 }),
    )
    cap.position.y = 0.14
    group.add(cap)
    // Silkscreen KEY1 / KEY2 / WKUP label on top of the keycap
    const hex = '#' + p.color.toString(16).padStart(6, '0')
    const label = new THREE.Mesh(
      new THREE.PlaneGeometry(0.34, 0.34),
      new THREE.MeshBasicMaterial({ map: makeLabelTexture(p.key, hex), transparent: true, toneMapped: false }),
    )
    label.rotation.x = -Math.PI / 2
    label.position.y = 0.235
    group.add(label)
    const halo = glowSprite(p.color, 0.9, 0.22)
    halo.position.y = 0.16
    group.add(halo)
    keyCaps[p.key] = { cap, halo }

    // neon conduit from key to its MCU pin
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(p.pos[0], -0.26, p.pos[2] - 0.15),
      new THREE.Vector3((p.pos[0] + p.pin[0]) / 2, -0.3, (p.pos[2] + p.pin[2]) / 2),
      new THREE.Vector3(p.pin[0], -0.2, p.pin[2]),
    ])
    const tube = new THREE.Mesh(
      new THREE.TubeGeometry(curve, 24, 0.028, 6, false),
      new THREE.MeshBasicMaterial({ color: p.color, transparent: true, opacity: 0.75, toneMapped: false }),
    )
    root.add(tube)
    tubes.push(tube)
    // flowing light dot along the conduit
    for (let d = 0; d < 2; d++) {
      const dot = new THREE.Mesh(
        new THREE.SphereGeometry(0.065, 8, 8),
        new THREE.MeshBasicMaterial({ color: p.color, toneMapped: false }),
      )
      root.add(dot)
      flowDots.push({ mesh: dot, curve, offset: (d / 2 + pi * 0.17) % 1 })
    }
  })

  // Status LED (PC0) — tall neon beacon on the right edge
  const ledGroup = new THREE.Group()
  ledGroup.position.set(2.35, -0.2, 0)
  root.add(ledGroup)
  const ledBase = new THREE.Mesh(
    new THREE.CylinderGeometry(0.22, 0.28, 0.14, 8),
    new THREE.MeshStandardMaterial({ color: 0x0d1726, metalness: 0.7, roughness: 0.3 }),
  )
  ledGroup.add(ledBase)
  // Crossed gradient planes instead of an additive cylinder: keeps the neon
  // column visible without a blown-out white base under Bloom.
  const beamTex = makeBeamTexture()
  const ledMat = new THREE.MeshBasicMaterial({
    color: NEON.magenta, map: beamTex, transparent: true, opacity: 0.72,
    side: THREE.DoubleSide, depthWrite: false, toneMapped: false,
  })
  const ledBeam = new THREE.Mesh(new THREE.PlaneGeometry(0.34, 1.4), ledMat)
  ledBeam.position.y = 0.78
  ledGroup.add(ledBeam)
  const ledBeamCross = new THREE.Mesh(new THREE.PlaneGeometry(0.34, 1.4), ledMat)
  ledBeamCross.rotation.y = Math.PI / 2
  ledBeamCross.position.y = 0.78
  ledGroup.add(ledBeamCross)
  const ledOrb = new THREE.Mesh(
    new THREE.SphereGeometry(0.1, 12, 12),
    new THREE.MeshBasicMaterial({ color: NEON.magenta, toneMapped: false }),
  )
  ledOrb.position.y = 0.2
  ledGroup.add(ledOrb)
  const ledHalo = glowSprite(NEON.magenta, 0.95, 0.26)
  ledHalo.position.y = 0.3
  ledGroup.add(ledHalo)
  keyCaps.LED = { cap: ledOrb, halo: ledHalo }

  // --- six-layer YAML orbit: neon data tiles ---
  const layerOrbit = new THREE.Group()
  root.add(layerOrbit)
  const layerColors = [NEON.cyan, NEON.magenta, NEON.green, NEON.purple, NEON.amber, NEON.blue]
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2
    const tile = new THREE.Mesh(
      new THREE.BoxGeometry(0.52, 0.05, 0.28),
      new THREE.MeshBasicMaterial({ color: layerColors[i], transparent: true, opacity: 0.85, toneMapped: false }),
    )
    tile.position.set(Math.cos(a) * 2.35, 0.32 + Math.sin(a * 2) * 0.12, Math.sin(a) * 2.35)
    tile.rotation.y = -a
    layerOrbit.add(tile)
  }

  // --- FreeRTOS task ring with dual neon rails ---
  const taskRing = new THREE.Mesh(
    new THREE.TorusGeometry(3.05, 0.014, 8, 96),
    new THREE.MeshBasicMaterial({ color: NEON.cyan, transparent: true, opacity: 0.55, toneMapped: false }),
  )
  taskRing.rotation.x = Math.PI / 2
  taskRing.position.y = -0.2
  root.add(taskRing)
  const taskRing2 = new THREE.Mesh(
    new THREE.TorusGeometry(3.25, 0.007, 6, 96),
    new THREE.MeshBasicMaterial({ color: NEON.magenta, transparent: true, opacity: 0.22, toneMapped: false }),
  )
  taskRing2.rotation.x = Math.PI / 2
  taskRing2.position.y = -0.2
  root.add(taskRing2)
  const taskNodes = new THREE.Group()
  root.add(taskNodes)
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2
    const node = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.095, 0),
      new THREE.MeshBasicMaterial({ color: i === 2 ? NEON.amber : NEON.magenta, toneMapped: false }),
    )
    node.position.set(Math.cos(a) * 3.05, 0.15, Math.sin(a) * 3.05)
    taskNodes.add(node)
  }

  // --- neon particle field ---
  const count = mobile ? 160 : 420
  const positions = new Float32Array(count * 3)
  const colors = new Float32Array(count * 3)
  const cA = new THREE.Color(NEON.cyan)
  const cB = new THREE.Color(NEON.magenta)
  for (let i = 0; i < count; i++) {
    positions[i * 3] = (Math.random() - 0.5) * 18
    positions[i * 3 + 1] = (Math.random() - 0.5) * 11
    positions[i * 3 + 2] = (Math.random() - 0.5) * 15
    const c = i % 3 === 0 ? cB : cA
    colors[i * 3] = c.r; colors[i * 3 + 1] = c.g; colors[i * 3 + 2] = c.b
  }
  const pGeo = new THREE.BufferGeometry()
  pGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3))
  pGeo.setAttribute('color', new THREE.BufferAttribute(colors, 3))
  const stars = new THREE.Points(
    pGeo,
    new THREE.PointsMaterial({ size: 0.045, vertexColors: true, transparent: true, opacity: 0.7, blending: THREE.AdditiveBlending }),
  )
  scene.add(stars)

  // --- signal pulses + shockwaves on key press ---
  const pulses = []
  const shockwaves = []
  function pulseSignal(key) {
    const p = peripherals.find(x => x.key === key)
    const capEntry = keyCaps[key] || keyCaps.KEY1
    const color = p ? p.color : (key === 'LED' ? NEON.magenta : NEON.cyan)
    const origin = p ? new THREE.Vector3(p.pin[0], 0.15, p.pin[2]) : new THREE.Vector3(1.36, 0.15, 0)
    const orb = new THREE.Mesh(
      new THREE.SphereGeometry(0.1, 12, 12),
      new THREE.MeshBasicMaterial({ color, toneMapped: false }),
    )
    orb.position.copy(origin)
    orb.add(glowSprite(color, 0.85, 0.8))
    root.add(orb)
    pulses.push({ mesh: orb, target: new THREE.Vector3(0, 0.46, 0), t: 0 })

    // Expanding holographic shockwave ring from the core
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.35, 0.018, 8, 48),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.9, toneMapped: false }),
    )
    ring.rotation.x = Math.PI / 2
    ring.position.y = 0.46
    root.add(ring)
    shockwaves.push({ mesh: ring, t: 0 })

    if (capEntry) {
      capEntry.cap.position.y = (key === 'LED' ? 0.2 : 0.12) - 0.06
      capEntry.halo.material.opacity = 1
    }
  }

  // --- phase / focus state ---
  let target = { ...PHASES.hero, tint: new THREE.Color(PHASES.hero.tint) }
  const curPos = new THREE.Vector3(...PHASES.hero.pos)
  const curLook = new THREE.Vector3(...PHASES.hero.look)
  const curTint = new THREE.Color(PHASES.hero.tint)
  const pinColor = new THREE.Color()
  const pinOff = new THREE.Color(0x2a6b8a)
  let paused = reduced
  let spin = PHASES.hero.spin
  let frame = 0
  let hidden = false
  let last = performance.now()
  let pointer = { x: 0, y: 0 }
  let ledTargetColor = new THREE.Color(NEON.magenta)

  function setPhase(name) {
    const p = PHASES[name]
    if (!p) return
    target = { ...p, tint: new THREE.Color(p.tint) }
    spin = p.spin
  }
  function setFocus(key) {
    const f = FOCUS[key]
    if (!f) return
    target = { ...target, pos: f.pos, look: f.look, tint: new THREE.Color(f.tint) }
  }
  function setPomodoroPhase(phaseKey) {
    const map = { focus: NEON.cyan, short: NEON.green, long: NEON.amber }
    if (map[phaseKey]) ledTargetColor = new THREE.Color(map[phaseKey])
  }
  function setPaused(v) {
    paused = v
    if (!v) last = performance.now()
  }
  function onResize() {
    camera.aspect = window.innerWidth / window.innerHeight
    camera.updateProjectionMatrix()
    renderer.setSize(window.innerWidth, window.innerHeight, false)
    composer?.setSize(window.innerWidth, window.innerHeight)
  }
  function onPointer(e) {
    pointer.x = (e.clientX / window.innerWidth - 0.5) * 2
    pointer.y = (e.clientY / window.innerHeight - 0.5) * 2
  }
  function onVisibility() {
    hidden = document.hidden
    if (hidden) { cancelAnimationFrame(frame); frame = 0 }
    else if (!frame && !paused) { last = performance.now(); frame = requestAnimationFrame(tick) }
  }
  window.addEventListener('resize', onResize, { passive: true })
  window.addEventListener('pointermove', onPointer, { passive: true })
  document.addEventListener('visibilitychange', onVisibility)

  function tick(now) {
    frame = requestAnimationFrame(tick)
    const dt = Math.min((now - last) / 1000, 0.05)
    last = now
    if (paused || hidden) return

    const t = now * 0.001
    curPos.lerp(new THREE.Vector3(...target.pos), 1 - Math.exp(-dt * 2.2))
    curLook.lerp(new THREE.Vector3(...target.look), 1 - Math.exp(-dt * 2.2))
    curTint.lerp(target.tint, 1 - Math.exp(-dt * 2))
    camera.position.set(curPos.x + pointer.x * 0.18, curPos.y - pointer.y * 0.12, curPos.z)
    camera.lookAt(curLook)

    // Gentle oscillation keeps the key modules, LED beacon and pin array facing
    // the camera instead of rotating their detail away half the time.
    root.rotation.y = Math.sin(t * spin * 2.2) * 0.32
    layerOrbit.rotation.y -= dt * 0.14
    taskNodes.rotation.y += dt * 0.24
    stars.rotation.y += dt * 0.01
    core.rotation.y += dt * 0.55
    core.rotation.x = Math.sin(t * 0.7) * 0.18
    coreMesh.scale.setScalar(1 + Math.sin(t * 3.1) * 0.1)
    scanRings[0].rotation.z += dt * 0.5
    scanRings[1].rotation.z -= dt * 0.38
    dieMat.emissiveIntensity = 0.75 + Math.sin(t * 2.2) * 0.2
    dieMat.emissive.copy(curTint)
    dieGlow.material.color.copy(curTint)
    dieGlow.material.opacity = 0.22 + Math.sin(t * 2.2) * 0.06
    coreMat.color.copy(curTint)
    coreHalo.material.color.copy(curTint)
    key.color.copy(curTint)
    rim.color.copy(curTint).lerp(new THREE.Color(NEON.magenta), 0.45)
    taskRing.material.color.copy(curTint)
    beams.forEach((b, i) => { b.material.opacity = 0.3 + (Math.sin(t * 2 + i) + 1) * 0.18 })

    // Per-pin neon scanning wave around the 64-pin perimeter
    const wave = (t * 14) % 64
    const magenta = new THREE.Color(NEON.magenta)
    for (let i = 0; i < 64; i++) {
      const d = Math.min(Math.abs(i - wave), 64 - Math.abs(i - wave))
      const glow = Math.max(0, 1 - d / 12)
      pinColor.copy(pinOff).lerp(glow > 0.45 ? magenta : curTint, Math.max(glow * 0.85, i % 8 === 0 ? 0.35 : 0))
      pins.setColorAt(i, pinColor)
    }
    pins.instanceColor.needsUpdate = true

    // Flowing conduit dots
    flowDots.forEach(fd => {
      const u = (t * 0.42 + fd.offset) % 1
      fd.curve.getPointAt(u, fd.mesh.position)
    })

    // LED beacon phase color
    ledMat.color.lerp(ledTargetColor, Math.min(1, dt * 3))
    ledOrb.material.color.lerp(ledTargetColor, Math.min(1, dt * 3))
    ledHalo.material.color.lerp(ledTargetColor, Math.min(1, dt * 3))

    // Keycap spring-back
    Object.entries(keyCaps).forEach(([name, entry], i) => {
      const rest = name === 'LED' ? 0.2 : 0.12
      entry.cap.position.y += (rest - entry.cap.position.y) * Math.min(1, dt * 8)
      entry.halo.material.opacity += ((name === 'LED' ? 0.34 : 0.24) - entry.halo.material.opacity) * Math.min(1, dt * 4)
      if (name === 'LED') entry.cap.scale.setScalar(1 + Math.sin(t * 3 + i) * 0.15)
    })

    for (let i = pulses.length - 1; i >= 0; i--) {
      const p = pulses[i]
      p.t += dt * 2.2
      p.mesh.position.lerpVectors(p.mesh.userData.start ?? (p.mesh.userData.start = p.mesh.position.clone()), p.target, Math.min(p.t, 1))
      p.mesh.material.opacity = Math.max(0, 1 - p.t)
      if (p.t >= 1) {
        root.remove(p.mesh)
        p.mesh.traverse(o => { if (o.isMesh) o.geometry.dispose(); if (o.material) o.material.dispose() })
        pulses.splice(i, 1)
        dieMat.emissiveIntensity = 1.5
      }
    }
    for (let i = shockwaves.length - 1; i >= 0; i--) {
      const s = shockwaves[i]
      s.t += dt * 1.8
      s.mesh.scale.setScalar(1 + s.t * 4.5)
      s.mesh.material.opacity = Math.max(0, 0.9 * (1 - s.t))
      if (s.t >= 1) {
        root.remove(s.mesh)
        s.mesh.geometry.dispose()
        s.mesh.material.dispose()
        shockwaves.splice(i, 1)
      }
    }

    if (composer) composer.render()
    else renderer.render(scene, camera)
  }
  frame = requestAnimationFrame(tick)

  return {
    setPhase,
    setFocus,
    pulseSignal,
    setPomodoroPhase,
    setPaused,
    isPaused: () => paused,
    dispose() {
      cancelAnimationFrame(frame)
      window.removeEventListener('resize', onResize)
      window.removeEventListener('pointermove', onPointer)
      document.removeEventListener('visibilitychange', onVisibility)
      composer?.dispose()
      renderer.dispose()
    },
  }
}
