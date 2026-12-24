/**
 * Three.js stage for the HW2C Studio landing page.
 *
 * All geometry is procedural (no external assets), so GitHub Pages serves the
 * scene offline. The stage is decorative (aria-hidden) and intentionally
 * degrades to a CSS gradient when WebGL is unavailable.
 */
import * as THREE from 'three'

const PHASES = {
  // Hero camera looks left of the chip so the 3D package sits in the right half,
  // clear of the headline and lead copy on both desktop and mobile.
  hero:        { pos: [2.8, 1.8, 7.8],  look: [-2.5, 0, 0], spin: 0.16, tint: 0x3b82f6, ring: 0.9 },
  positioning: { pos: [-3.4, 1.2, 6.4], look: [0, 0, 0],    spin: 0.10, tint: 0x22d3ee, ring: 1.0 },
  features:    { pos: [3.6, 2.4, 5.8],  look: [0, 0, 0],    spin: 0.22, tint: 0x10b981, ring: 1.1 },
  flow:        { pos: [0.2, 3.4, 6.6],  look: [0, 0, 0],    spin: 0.14, tint: 0x8b5cf6, ring: 1.2 },
  pomodoro:    { pos: [2.6, 1.0, 5.4],  look: [0, 0, 0],    spin: 0.26, tint: 0xf59e0b, ring: 1.0 },
  project:     { pos: [-2.6, 2.0, 6.2], look: [0, 0, 0],    spin: 0.08, tint: 0x3b82f6, ring: 0.8 },
}

// Distinct camera angles + target tints so each feature visibly changes the 3D view.
const FOCUS = {
  pins:    { pos: [0.1, 4.6, 4.2],  look: [0, 0, 0], tint: 0x22d3ee },
  tasks:   { pos: [4.6, 1.2, 4.4],  look: [0, 0, 0], tint: 0x10b981 },
  luigi:   { pos: [-4.6, 1.2, 4.4], look: [0, 0, 0], tint: 0xa78bfa },
  project: { pos: [0.0, 1.0, 4.2],  look: [0, 0, 0], tint: 0x60a5fa },
  eda:     { pos: [-3.2, 3.8, 5.0], look: [0, 0, 0], tint: 0x22d3ee },
  debug:   { pos: [4.8, 0.3, 3.8],  look: [0, 0, 0], tint: 0xf59e0b },
}

export function createStage(canvas) {
  let renderer
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' })
  } catch {
    document.body.classList.add('no-webgl')
    return { setPhase() {}, setFocus() {}, pulseSignal() {}, setPaused() {}, dispose() {} }
  }

  const mobile = window.matchMedia('(max-width: 780px)').matches
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, mobile ? 1.5 : 2))
  renderer.setSize(window.innerWidth, window.innerHeight, false)
  renderer.setClearColor(0x000000, 0)

  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(42, window.innerWidth / window.innerHeight, 0.1, 100)
  camera.position.set(...PHASES.hero.pos)

  // --- lighting ---
  scene.add(new THREE.AmbientLight(0x93c5fd, 0.65))
  const key = new THREE.PointLight(0x3b82f6, 42, 22)
  key.position.set(3, 4, 5)
  scene.add(key)
  const rim = new THREE.PointLight(0x22d3ee, 26, 18)
  rim.position.set(-4, -1.5, -3)
  scene.add(rim)

  const root = new THREE.Group()
  scene.add(root)

  // --- PCB board ---
  const board = new THREE.Mesh(
    new THREE.BoxGeometry(6.2, 0.12, 6.2),
    new THREE.MeshStandardMaterial({ color: 0x0f2233, roughness: 0.85, metalness: 0.15 }),
  )
  board.position.y = -0.42
  root.add(board)
  const boardEdge = new THREE.LineSegments(
    new THREE.EdgesGeometry(board.geometry),
    new THREE.LineBasicMaterial({ color: 0x1d4ed8, transparent: true, opacity: 0.45 }),
  )
  boardEdge.position.copy(board.position)
  root.add(boardEdge)

  // --- MCU package (LQFP64 silhouette) ---
  const pkg = new THREE.Mesh(
    new THREE.BoxGeometry(2.5, 0.34, 2.5),
    new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.42, metalness: 0.35 }),
  )
  pkg.position.y = -0.16
  root.add(pkg)
  const pkgEdge = new THREE.LineSegments(
    new THREE.EdgesGeometry(pkg.geometry),
    new THREE.LineBasicMaterial({ color: 0x60a5fa, transparent: true, opacity: 0.7 }),
  )
  pkgEdge.position.copy(pkg.position)
  root.add(pkgEdge)

  // Glowing die window on top
  const dieMat = new THREE.MeshStandardMaterial({
    color: 0x1e40af, emissive: 0x3b82f6, emissiveIntensity: 1.1, roughness: 0.2, metalness: 0.6,
  })
  const die = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.04, 1.15), dieMat)
  die.position.y = 0.03
  root.add(die)
  const dieRing = new THREE.Mesh(
    new THREE.RingGeometry(0.82, 0.88, 4),
    new THREE.MeshBasicMaterial({ color: 0x22d3ee, side: THREE.DoubleSide, transparent: true, opacity: 0.8 }),
  )
  dieRing.rotation.x = -Math.PI / 2
  dieRing.rotation.z = Math.PI / 4
  dieRing.position.y = 0.06
  root.add(dieRing)

  // --- 64 pins (16 per side) via InstancedMesh ---
  const pinGeo = new THREE.BoxGeometry(0.22, 0.06, 0.075)
  const pinMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.3, metalness: 0.85 })
  const pins = new THREE.InstancedMesh(pinGeo, pinMat, 64)
  const dummy = new THREE.Object3D()
  let idx = 0
  for (let side = 0; side < 4; side++) {
    for (let i = 0; i < 16; i++) {
      const t = (i - 7.5) * 0.145
      if (side === 0) { dummy.position.set(t, -0.16, 1.36); dummy.rotation.y = 0 }
      if (side === 1) { dummy.position.set(1.36, -0.16, -t); dummy.rotation.y = Math.PI / 2 }
      if (side === 2) { dummy.position.set(-t, -0.16, -1.36); dummy.rotation.y = 0 }
      if (side === 3) { dummy.position.set(-1.36, -0.16, t); dummy.rotation.y = Math.PI / 2 }
      dummy.updateMatrix()
      pins.setMatrixAt(idx++, dummy.matrix)
    }
  }
  root.add(pins)

  // Highlighted pins for the Pomodoro keys (PA0 / PD4 / PD5) + status LED (PC0)
  const hotPins = [
    { pos: [-0.58, -0.12, 1.36], color: 0x22d3ee, name: 'KEY1' },
    { pos: [0.0, -0.12, 1.36],   color: 0x10b981, name: 'KEY2' },
    { pos: [0.58, -0.12, 1.36],  color: 0xf59e0b, name: 'WKUP' },
    { pos: [1.36, -0.12, 0.0],   color: 0xa78bfa, name: 'LED' },
  ]
  const hotMeshes = hotPins.map(p => {
    const m = new THREE.Mesh(
      new THREE.BoxGeometry(0.25, 0.09, 0.1),
      new THREE.MeshStandardMaterial({ color: p.color, emissive: p.color, emissiveIntensity: 1.2 }),
    )
    m.position.set(...p.pos)
    root.add(m)
    return m
  })

  // --- six-layer YAML orbit (six glowing tiles) ---
  const layerOrbit = new THREE.Group()
  root.add(layerOrbit)
  const layerColors = [0x3b82f6, 0x22d3ee, 0x10b981, 0xa78bfa, 0xf59e0b, 0x60a5fa]
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2
    const tile = new THREE.Mesh(
      new THREE.BoxGeometry(0.52, 0.06, 0.28),
      new THREE.MeshStandardMaterial({ color: layerColors[i], emissive: layerColors[i], emissiveIntensity: 0.7, transparent: true, opacity: 0.88 }),
    )
    tile.position.set(Math.cos(a) * 2.35, 0.32 + Math.sin(a * 2) * 0.12, Math.sin(a) * 2.35)
    tile.rotation.y = -a
    layerOrbit.add(tile)
  }

  // --- FreeRTOS task ring ---
  const taskRing = new THREE.Mesh(
    new THREE.TorusGeometry(3.05, 0.014, 8, 96),
    new THREE.MeshBasicMaterial({ color: 0x3b82f6, transparent: true, opacity: 0.55 }),
  )
  taskRing.rotation.x = Math.PI / 2
  taskRing.position.y = 0.15
  root.add(taskRing)
  const taskNodes = new THREE.Group()
  root.add(taskNodes)
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2
    const node = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.085, 0),
      new THREE.MeshStandardMaterial({ color: i === 2 ? 0xf59e0b : 0x22d3ee, emissive: i === 2 ? 0xf59e0b : 0x22d3ee, emissiveIntensity: 0.9 }),
    )
    node.position.set(Math.cos(a) * 3.05, 0.15, Math.sin(a) * 3.05)
    taskNodes.add(node)
  }

  // --- background particle field ---
  const count = mobile ? 180 : 420
  const positions = new Float32Array(count * 3)
  for (let i = 0; i < count; i++) {
    positions[i * 3] = (Math.random() - 0.5) * 16
    positions[i * 3 + 1] = (Math.random() - 0.5) * 10
    positions[i * 3 + 2] = (Math.random() - 0.5) * 14
  }
  const pGeo = new THREE.BufferGeometry()
  pGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3))
  const stars = new THREE.Points(
    pGeo,
    new THREE.PointsMaterial({ color: 0x7dd3fc, size: 0.035, transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending }),
  )
  scene.add(stars)

  // --- signal pulses (key press → MCU) ---
  const pulses = []
  function pulseSignal(key) {
    const map = { KEY1: 0, KEY2: 1, WKUP: 2, LED: 3 }
    const p = hotPins[map[key] ?? 0]
    if (!p) return
    const orb = new THREE.Mesh(
      new THREE.SphereGeometry(0.09, 12, 12),
      new THREE.MeshBasicMaterial({ color: p.color, transparent: true, opacity: 0.95 }),
    )
    orb.position.set(p.pos[0] * 2.6, 0.45, p.pos[2] * 2.6)
    root.add(orb)
    pulses.push({ mesh: orb, target: new THREE.Vector3(0, 0.1, 0), t: 0 })
    hotMeshes[map[key] ?? 0].material.emissiveIntensity = 3
  }

  // --- phase / focus state ---
  let target = { ...PHASES.hero, tint: new THREE.Color(PHASES.hero.tint) }
  const curPos = new THREE.Vector3(...PHASES.hero.pos)
  const curLook = new THREE.Vector3(0, 0, 0)
  const curTint = new THREE.Color(PHASES.hero.tint)
  let paused = reduced
  let spin = PHASES.hero.spin
  let frame = 0
  let last = performance.now()
  let pointer = { x: 0, y: 0 }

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
  function setPaused(v) {
    paused = v
    if (!v) last = performance.now()
  }
  function onResize() {
    camera.aspect = window.innerWidth / window.innerHeight
    camera.updateProjectionMatrix()
    renderer.setSize(window.innerWidth, window.innerHeight, false)
  }
  function onPointer(e) {
    pointer.x = (e.clientX / window.innerWidth - 0.5) * 2
    pointer.y = (e.clientY / window.innerHeight - 0.5) * 2
  }
  window.addEventListener('resize', onResize, { passive: true })
  window.addEventListener('pointermove', onPointer, { passive: true })

  function tick(now) {
    frame = requestAnimationFrame(tick)
    const dt = Math.min((now - last) / 1000, 0.05)
    last = now
    if (paused) return

    const t = now * 0.001
    curPos.lerp(new THREE.Vector3(...target.pos), 1 - Math.exp(-dt * 2.2))
    curLook.lerp(new THREE.Vector3(...target.look), 1 - Math.exp(-dt * 2.2))
    curTint.lerp(target.tint, 1 - Math.exp(-dt * 2))
    camera.position.set(curPos.x + pointer.x * 0.18, curPos.y - pointer.y * 0.12, curPos.z)
    camera.lookAt(curLook)

    root.rotation.y += dt * spin
    layerOrbit.rotation.y -= dt * 0.12
    taskNodes.rotation.y += dt * 0.22
    stars.rotation.y += dt * 0.008
    dieMat.emissiveIntensity = 0.95 + Math.sin(t * 2.2) * 0.28
    dieMat.emissive.copy(curTint)
    taskRing.material.color.copy(curTint)
    key.color.copy(curTint)
    hotMeshes.forEach((m, i) => {
      m.material.emissiveIntensity += (1.15 - m.material.emissiveIntensity) * Math.min(1, dt * 4)
      if (i === 3) m.material.emissiveIntensity = 1.1 + Math.sin(t * 3) * 0.35
    })

    for (let i = pulses.length - 1; i >= 0; i--) {
      const p = pulses[i]
      p.t += dt * 2.4
      p.mesh.position.lerpVectors(p.mesh.userData.start ?? (p.mesh.userData.start = p.mesh.position.clone()), p.target, Math.min(p.t, 1))
      p.mesh.material.opacity = Math.max(0, 1 - p.t)
      if (p.t >= 1) {
        root.remove(p.mesh)
        p.mesh.geometry.dispose()
        p.mesh.material.dispose()
        pulses.splice(i, 1)
        dieMat.emissiveIntensity = 2.2
      }
    }
    renderer.render(scene, camera)
  }
  frame = requestAnimationFrame(tick)

  return {
    setPhase,
    setFocus,
    pulseSignal,
    setPaused,
    isPaused: () => paused,
    dispose() {
      cancelAnimationFrame(frame)
      window.removeEventListener('resize', onResize)
      window.removeEventListener('pointermove', onPointer)
      renderer.dispose()
    },
  }
}
