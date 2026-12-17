<script setup lang="ts">
/**
 * BindGraph.vue — Three.js interactive 3D binding graph.
 *
 * Semantics of bind.yaml shown as a layered 3D scene:
 *   LEFT  (hardware layer): GPIO EXTI pins, peripherals, Software Timer, RTC
 *   RIGHT (software layer): FreeRTOS tasks (colour = priority)
 *   Links:
 *     - Hardware → Task, orange: interrupt binding (event label)
 *     - Hardware → Task, green:  peripheral_assign (role label)
 *     - Task → Task, purple arc: routing (signal label)
 *
 * Interactions:
 *   - Orbit: drag to rotate, wheel to zoom, right-drag to pan (OrbitControls)
 *   - Click a hardware node, then a task node → create interrupt / peripheral assign
 *   - Click a task node, then another task node → create routing
 *   - Click a link to edit it in the inline panel; Delete removes it; Esc cancels
 *   - Pulses travel along links to visualise the direction of each binding
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'

/* ---- Props (kept identical to the previous graph component) ---- */
const props = defineProps<{
    extiPins: { id: string; label: string }[]
    peripherals: { name: string; type: string }[]
    tasks: { name: string; priority: number; stack_size: number }[]
    bindInterrupt: { pin: string; task: string; event: string }[]
    bindPeripheralAssign: { peripheral: string; task: string; role: string }[]
    bindRouting: { from: string; to?: string | null; signal: string; condition?: string | null }[]
    hasRtc?: boolean
}>()

/* ---- Emits ---- */
const emit = defineEmits<{
    (e: 'add-interrupt', binding: { pin: string; task: string; event: string }): void
    (e: 'remove-interrupt', index: number): void
    (e: 'add-peripheral-assign', binding: { peripheral: string; task: string; role: string }): void
    (e: 'remove-peripheral-assign', index: number): void
    (e: 'add-routing', binding: { from: string; to: string; signal: string; condition?: string }): void
    (e: 'remove-routing', index: number): void
    (e: 'update-routing', index: number, field: string, value: unknown): void
    (e: 'update-interrupt', index: number, field: string, value: unknown): void
    (e: 'update-peripheral-assign', index: number, field: string, value: unknown): void
}>()

/* ------------------------------------------------------------------ */
/* Colours and small helpers                                           */
/* ------------------------------------------------------------------ */

const COLOR_SOURCE_GPIO = 0xf59e0b
const COLOR_SOURCE_PERI = 0x10b981
const COLOR_SOURCE_TIMER = 0x3b82f6
const COLOR_SOURCE_RTC = 0x14b8a6
const COLOR_LINK_INTERRUPT = 0xf59e0b
const COLOR_LINK_PERI = 0x10b981
const COLOR_LINK_ROUTING = 0x8b5cf6
const COLOR_LINK_SELECTED = 0x93c5fd

const PRIO_COLORS: Record<number, number> = {
    1: 0x6b7280,
    2: 0x3b82f6,
    3: 0x10b981,
    4: 0xf59e0b,
    5: 0xef4444,
}

function prioColorHex(priority: number): number {
    return PRIO_COLORS[priority] ?? 0x10b981
}

function hexStr(color: number): string {
    return `#${color.toString(16).padStart(6, '0')}`
}

function truncate(text: string, max = 22): string {
    return text.length > max ? `${text.slice(0, max - 1)}…` : text
}

function edgeTypeLabel(type: LinkHit['edgeType']): string {
    if (type === 'interrupt') return '中断绑定'
    if (type === 'peripheral_assign') return '外设分配'
    return '任务路由'
}

/* ------------------------------------------------------------------ */
/* UI state                                                            */
/* ------------------------------------------------------------------ */

interface EdgeEditInfo {
    edgeId: string
    type: 'interrupt' | 'peripheral_assign' | 'routing'
    index: number
}
const selectedEdge = ref<EdgeEditInfo | null>(null)

const editForm = ref({
    eventName: '',
    role: '',
    signalName: '',
    signalTarget: '',
    signalCondition: '',
})

interface PendingInfo {
    nodeId: string
    kind: 'source' | 'task' | 'ghost'
    label: string
    srcType?: SourceType
}
const pendingNode = ref<PendingInfo | null>(null)
const hoverText = ref('')
const tipText = ref('')
let tipTimer: number | undefined

function flashTip(text: string) {
    tipText.value = text
    if (tipTimer !== undefined) window.clearTimeout(tipTimer)
    tipTimer = window.setTimeout(() => {
        tipText.value = ''
        tipTimer = undefined
    }, 2600)
}

const pendingHint = computed(() => {
    const p = pendingNode.value
    if (!p) return ''
    if (p.kind === 'ghost') {
        return `已选未分配项（${p.label}）→ 点击右侧任务节点完成绑定（Esc 取消）`
    }
    if (p.kind === 'source') {
        const action = p.srcType === 'peri' ? '外设分配' : '中断绑定'
        return `已选 ${p.label} → 点击右侧任务节点创建「${action}」（Esc 取消）`
    }
    return `已选任务 ${p.label} → 点击另一任务创建「任务路由」，或点击左侧硬件源作起点（Esc 取消）`
})

const statusLine = computed(() => pendingHint.value || tipText.value || hoverText.value)

const taskNames = computed(() => props.tasks.map(t => t.name))

const editingInterrupt = computed(() => {
    if (!selectedEdge.value || selectedEdge.value.type !== 'interrupt') return null
    return props.bindInterrupt[selectedEdge.value.index] ?? null
})
const editingPeripheralAssign = computed(() => {
    if (!selectedEdge.value || selectedEdge.value.type !== 'peripheral_assign') return null
    return props.bindPeripheralAssign[selectedEdge.value.index] ?? null
})

/* ------------------------------------------------------------------ */
/* Three.js scene state                                                */
/* ------------------------------------------------------------------ */

type SourceType = 'gpio' | 'peri' | 'timer' | 'rtc'

interface SourceSpec {
    id: string
    srcType: SourceType
    badge: string
    name: string
    detail: string
    color: number
    pinId?: string
    periName?: string
}

interface LinkBinding {
    pin?: string
    task?: string
    event?: string
    peripheral?: string
    role?: string
    from?: string
    to?: string | null
    signal?: string
    condition?: string | null
}

interface NodeHit {
    id: string
    kind: 'source' | 'task' | 'ghost'
    label: string
    hoverText: string
    color: number
    group: THREE.Group
    position: THREE.Vector3
    ring: THREE.Mesh
    halo: THREE.Mesh
    srcType?: SourceType
    pinId?: string
    periName?: string
    taskName?: string
    ghostType?: 'interrupt' | 'peripheral_assign' | 'routing'
    ghostIndex?: number
}

interface LinkHit {
    edgeType: 'interrupt' | 'peripheral_assign' | 'routing'
    index: number
    binding: LinkBinding
    labelText: string
    curve: THREE.QuadraticBezierCurve3
    tube: THREE.Mesh
    arrow: THREE.Mesh
    pulse: THREE.Mesh
    color: number
    offset: number
    ghost: boolean
}

interface GhostSpec {
    key: string
    ghostType: 'interrupt' | 'peripheral_assign' | 'routing'
    ghostIndex: number
    labelText: string
    hoverText: string
    color: number
}

const ghostTarget = new Map<string, string>()

const containerRef = ref<HTMLDivElement | null>(null)

let renderer: THREE.WebGLRenderer | null = null
let scene: THREE.Scene | null = null
let camera: THREE.PerspectiveCamera | null = null
let controls: OrbitControls | null = null
let graphRoot: THREE.Group | null = null
let clock: THREE.Clock | null = null
let rafId = 0
let resizeObserver: ResizeObserver | null = null
let canvasEl: HTMLCanvasElement | null = null
let pointerDown: { x: number; y: number; button: number } | null = null
let hoveredNodeId: string | null = null

const nodeHits = new Map<string, NodeHit>()
const nodePickables: THREE.Mesh[] = []
const linkHits: LinkHit[] = []
const linkPickables: THREE.Mesh[] = []

const raycaster = new THREE.Raycaster()
const ndcPointer = new THREE.Vector2()
const tempVec = new THREE.Vector3()
const upAxis = new THREE.Vector3(0, 1, 0)
const cameraHome = new THREE.Vector3(-0.9, 1.0, 13.0)
const cameraTarget = new THREE.Vector3(-0.9, 0, 0)
let lastLayoutSig = ''

/* ------------------------------------------------------------------ */
/* Canvas label sprites                                                */
/* ------------------------------------------------------------------ */

interface LabelOptions {
    color?: string
    border?: string
    background?: string
    fontSize?: number
    height?: number
    bold?: boolean
}

function drawRoundRect(
    ctx: CanvasRenderingContext2D,
    x: number, y: number, w: number, h: number, r: number,
) {
    const radius = Math.min(r, w / 2, h / 2)
    ctx.beginPath()
    ctx.moveTo(x + radius, y)
    ctx.lineTo(x + w - radius, y)
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius)
    ctx.lineTo(x + w, y + h - radius)
    ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h)
    ctx.lineTo(x + radius, y + h)
    ctx.quadraticCurveTo(x, y + h, x, y + h - radius)
    ctx.lineTo(x, y + radius)
    ctx.quadraticCurveTo(x, y, x + radius, y)
    ctx.closePath()
}

function makeLabelSprite(text: string, options: LabelOptions = {}): THREE.Sprite {
    const fontSize = options.fontSize ?? 26
    const lines = text.split('\n')
    const dpr = 2
    const padX = 16
    const padY = 9
    const lineHeight = Math.round(fontSize * 1.28)
    const font = `${options.bold === false ? 500 : 700} ${fontSize}px "Segoe UI", "Noto Sans SC", Arial, sans-serif`

    const measureCanvas = document.createElement('canvas')
    const measureCtx = measureCanvas.getContext('2d')
    let textWidth = 40
    if (measureCtx) {
        measureCtx.font = font
        for (const line of lines) {
            textWidth = Math.max(textWidth, measureCtx.measureText(line).width)
        }
    }
    const logicalW = Math.ceil(textWidth + padX * 2)
    const logicalH = Math.ceil(lines.length * lineHeight + padY * 2)

    const canvas = document.createElement('canvas')
    canvas.width = logicalW * dpr
    canvas.height = logicalH * dpr
    const ctx = canvas.getContext('2d')
    if (ctx) {
        ctx.scale(dpr, dpr)
        drawRoundRect(ctx, 1.5, 1.5, logicalW - 3, logicalH - 3, 11)
        ctx.fillStyle = options.background ?? 'rgba(12, 20, 36, 0.88)'
        ctx.fill()
        ctx.lineWidth = 2
        ctx.strokeStyle = options.border ?? 'rgba(148, 163, 184, 0.55)'
        ctx.stroke()
        ctx.font = font
        ctx.textAlign = 'center'
        ctx.textBaseline = 'middle'
        ctx.fillStyle = options.color ?? '#e2e8f0'
        lines.forEach((line, i) => {
            ctx.fillText(line, logicalW / 2, padY + lineHeight * (i + 0.5) + 1)
        })
    }

    const texture = new THREE.CanvasTexture(canvas)
    texture.colorSpace = THREE.SRGBColorSpace
    texture.anisotropy = 4
    const material = new THREE.SpriteMaterial({
        map: texture,
        transparent: true,
        depthTest: false,
        depthWrite: false,
    })
    const sprite = new THREE.Sprite(material)
    const worldHeight = options.height ?? 0.52
    sprite.scale.set(worldHeight * (logicalW / logicalH), worldHeight, 1)
    sprite.renderOrder = 20
    return sprite
}

/* ------------------------------------------------------------------ */
/* Scene graph builders                                                */
/* ------------------------------------------------------------------ */

function collectSources(): SourceSpec[] {
    const sources: SourceSpec[] = []
    for (const pin of props.extiPins) {
        sources.push({
            id: `src-gpio-${pin.id}`,
            srcType: 'gpio',
            badge: 'EXTI',
            name: pin.id,
            detail: pin.label || '',
            color: COLOR_SOURCE_GPIO,
            pinId: pin.id,
        })
    }
    for (const peri of props.peripherals) {
        sources.push({
            id: `src-peri-${peri.name}`,
            srcType: 'peri',
            badge: 'PERI',
            name: peri.name,
            detail: peri.type || '',
            color: COLOR_SOURCE_PERI,
            periName: peri.name,
        })
    }
    sources.push({
        id: 'src-timer',
        srcType: 'timer',
        badge: 'TIMER',
        name: 'Software Timer',
        detail: 'FreeRTOS timer',
        color: COLOR_SOURCE_TIMER,
    })
    if (props.hasRtc) {
        sources.push({
            id: 'src-rtc',
            srcType: 'rtc',
            badge: 'RTC',
            name: 'RTC Tick',
            detail: '1 Hz wakeup',
            color: COLOR_SOURCE_RTC,
        })
    }
    return sources
}

function sourcePosition(index: number, count: number): THREE.Vector3 {
    // Keep ~1.8 units of vertical room per row so labels never collide.
    const gap = count > 1 ? Math.min(2.15, 9.0 / (count - 1)) : 0
    const y = (count > 1 ? (count - 1) / 2 * gap : 0) - index * gap
    return new THREE.Vector3(-4.85 - Math.abs(Math.sin(index * 0.9)) * 0.3, y, Math.sin(index * 1.3) * 0.85)
}

function rightPosition(index: number, count: number): THREE.Vector3 {
    // Right column holds tasks first, then unassigned ghosts; keep ~1.7+ spacing.
    const gap = count > 1 ? Math.min(2.6, 8.8 / (count - 1)) : 0
    const y = (count > 1 ? (count - 1) / 2 * gap : 0) - index * gap
    return new THREE.Vector3(3.0 + Math.sin(index * 1.7) * 0.3, y, Math.cos(index * 1.1) * 1.0)
}

function makeNodeMesh(spec: SourceSpec | { id: string; name: string; color: number; isTask: true; priority: number; stack: number }) {
    const isTask = 'isTask' in spec
    const radius = isTask ? 0.66 : 0.42
    const ringRadius = isTask ? 0.98 : 0.62
    const group = new THREE.Group()
    const color = spec.color

    const sphereMat = new THREE.MeshStandardMaterial({
        color,
        emissive: color,
        emissiveIntensity: isTask ? 0.5 : 0.42,
        roughness: 0.32,
        metalness: 0.22,
    })
    const sphere = new THREE.Mesh(new THREE.SphereGeometry(radius, 28, 20), sphereMat)
    group.add(sphere)

    // Soft outer wire shell for depth
    const shell = new THREE.Mesh(
        new THREE.IcosahedronGeometry(radius * 1.28, 1),
        new THREE.MeshBasicMaterial({ color, wireframe: true, transparent: true, opacity: 0.22 }),
    )
    group.add(shell)

    const ring = new THREE.Mesh(
        new THREE.TorusGeometry(ringRadius, 0.026, 10, 48),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.8, depthWrite: false }),
    )
    group.add(ring)

    const halo = new THREE.Mesh(
        new THREE.TorusGeometry(ringRadius + 0.17, 0.05, 10, 56),
        new THREE.MeshBasicMaterial({ color: 0x60a5fa, transparent: true, opacity: 0.9, depthWrite: false }),
    )
    halo.visible = false
    group.add(halo)

    return { group, sphere, ring, halo }
}

/** Hollow dashed-looking node for a binding that has no task yet. */
function makeGhostMesh(color: number) {
    const group = new THREE.Group()
    const radius = 0.5
    const sphere = new THREE.Mesh(
        new THREE.SphereGeometry(radius, 24, 16),
        new THREE.MeshStandardMaterial({
            color,
            emissive: color,
            emissiveIntensity: 0.22,
            roughness: 0.45,
            metalness: 0.1,
            transparent: true,
            opacity: 0.24,
        }),
    )
    group.add(sphere)
    const shell = new THREE.Mesh(
        new THREE.IcosahedronGeometry(radius * 1.3, 1),
        new THREE.MeshBasicMaterial({ color, wireframe: true, transparent: true, opacity: 0.58 }),
    )
    group.add(shell)
    const ring = new THREE.Mesh(
        new THREE.TorusGeometry(0.8, 0.024, 10, 48),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.55, depthWrite: false }),
    )
    group.add(ring)
    const halo = new THREE.Mesh(
        new THREE.TorusGeometry(0.98, 0.05, 10, 56),
        new THREE.MeshBasicMaterial({ color: 0x60a5fa, transparent: true, opacity: 0.9, depthWrite: false }),
    )
    halo.visible = false
    group.add(halo)
    return { group, sphere, ring, halo }
}

function addNode(params: {
    id: string
    kind: 'source' | 'task' | 'ghost'
    label: string
    hoverText: string
    color: number
    position: THREE.Vector3
    labelText: string
    labelHeight: number
    labelOffsetY: number
    /** 'right' places the label beside task/ghost nodes to avoid vertical overlap. */
    labelSide?: 'below' | 'right'
    pickRadius: number
    srcType?: SourceType
    pinId?: string
    periName?: string
    taskName?: string
    ghostType?: 'interrupt' | 'peripheral_assign' | 'routing'
    ghostIndex?: number
}) {
    if (!graphRoot) return
    const built = params.kind === 'ghost'
        ? makeGhostMesh(params.color)
        : params.kind === 'task'
            ? makeNodeMesh({ id: params.id, name: params.label, color: params.color, isTask: true, priority: 0, stack: 0 })
            : makeNodeMesh({
                id: params.id, srcType: params.srcType ?? 'gpio', badge: '', name: params.label,
                detail: '', color: params.color,
            })
    built.group.position.copy(params.position)

    const label = makeLabelSprite(params.labelText, {
        border: hexStr(params.color),
        color: '#f1f5f9',
        fontSize: 25,
        height: params.labelHeight,
    })
    if (params.labelSide === 'right') {
        const ringOuter = params.kind === 'task' ? 0.98 : 0.8
        label.position.set(ringOuter + 0.28 + label.scale.x / 2, 0, 0.06)
    } else {
        label.position.set(0, params.labelOffsetY, 0)
    }
    built.group.add(label)

    // Invisible larger pick target for easier clicking
    const pickMesh = new THREE.Mesh(
        new THREE.SphereGeometry(params.pickRadius, 12, 10),
        new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false, colorWrite: false }),
    )
    pickMesh.userData = { pickKind: 'node', nodeId: params.id }
    built.group.add(pickMesh)

    graphRoot.add(built.group)
    nodePickables.push(pickMesh)
    nodeHits.set(params.id, {
        id: params.id,
        kind: params.kind,
        label: params.label,
        hoverText: params.hoverText,
        color: params.color,
        group: built.group,
        position: params.position.clone(),
        ring: built.ring,
        halo: built.halo,
        srcType: params.srcType,
        pinId: params.pinId,
        periName: params.periName,
        taskName: params.taskName,
        ghostType: params.ghostType,
        ghostIndex: params.ghostIndex,
    })
}

function addLink(params: {
    edgeType: LinkHit['edgeType']
    index: number
    binding: LinkBinding
    fromId: string
    toId: string
    color: number
    label: string
    ghost?: boolean
}) {
    if (!graphRoot) return
    const fromHit = nodeHits.get(params.fromId)
    const toHit = nodeHits.get(params.toId)
    if (!fromHit || !toHit) return

    const from = fromHit.position.clone()
    const to = toHit.position.clone()
    const mid = from.clone().lerp(to, 0.5)
    const isRouting = params.edgeType === 'routing'

    const ctrl = mid.clone()
    if (isRouting) {
        // Task → task arcs bow upward and toward the viewer so opposite
        // directions and parallel routes stay distinguishable.
        const lift = 0.75 + Math.min(1.1, from.distanceTo(to) * 0.12)
        ctrl.y += lift + (params.index % 3) * 0.22
        ctrl.z += 1.4 + (params.index % 4) * 0.35
    } else {
        const sway = ((params.index % 5) - 2) * 0.34
        ctrl.y += sway
        ctrl.z += 0.85 + (params.index % 3) * 0.25
    }

    const curve = new THREE.QuadraticBezierCurve3(from, ctrl, to)
    const radius = isRouting ? 0.04 : 0.052
    const ghost = !!params.ghost
    const tube = new THREE.Mesh(
        new THREE.TubeGeometry(curve, 44, radius, 8, false),
        new THREE.MeshBasicMaterial({ color: params.color, transparent: true, opacity: ghost ? 0.5 : 0.82 }),
    )
    graphRoot.add(tube)

    // Arrowhead at the target
    const tangent = curve.getTangentAt(1).normalize()
    const arrow = new THREE.Mesh(
        new THREE.ConeGeometry(isRouting ? 0.105 : 0.14, isRouting ? 0.32 : 0.42, 12),
        new THREE.MeshBasicMaterial({ color: params.color, transparent: true, opacity: ghost ? 0.55 : 0.9 }),
    )
    arrow.position.copy(curve.getPointAt(0.985))
    arrow.quaternion.setFromUnitVectors(upAxis, tangent)
    graphRoot.add(arrow)

    // Moving pulse to show signal direction
    const pulse = new THREE.Mesh(
        new THREE.SphereGeometry(isRouting ? 0.07 : 0.085, 12, 10),
        new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.95 }),
    )
    graphRoot.add(pulse)

    // Label at the middle of the curve
    const labelPos = curve.getPointAt(0.5)
    const labelText = truncate(params.label || edgeTypeLabel(params.edgeType), 22)
    const label = makeLabelSprite(labelText, {
        border: hexStr(params.color),
        color: '#dbeafe',
        fontSize: 23,
        height: 0.46,
        bold: false,
        background: 'rgba(10, 16, 30, 0.82)',
    })
    label.position.set(
        labelPos.x,
        labelPos.y + (isRouting ? 0.4 : 0.32),
        labelPos.z + 0.25,
    )
    graphRoot.add(label)

    // Fat invisible tube for reliable edge picking
    const pick = new THREE.Mesh(
        new THREE.TubeGeometry(curve, 24, 0.2, 6, false),
        new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false, colorWrite: false }),
    )
    const linkIndex = linkHits.length
    pick.userData = { pickKind: 'edge', linkIndex }
    graphRoot.add(pick)
    linkPickables.push(pick)

    linkHits.push({
        edgeType: params.edgeType,
        index: params.index,
        binding: params.binding,
        labelText,
        curve,
        tube,
        arrow,
        pulse,
        color: params.color,
        offset: (params.index * 0.37 + linkHits.length * 0.19) % 1,
        ghost,
    })
}

function buildLinks() {
    const taskIndexByName = new Map<string, number>()
    props.tasks.forEach((t, i) => taskIndexByName.set(t.name, i))
    const taskNodeId = (name: string | undefined | null): string | null => {
        if (!name) return null
        const idx = taskIndexByName.get(name)
        return idx === undefined ? null : `task-${idx}`
    }

    props.bindInterrupt.forEach((b, i) => {
        const fromId = b.pin === 'TIME'
            ? 'src-timer'
            : b.pin === 'RTC'
                ? 'src-rtc'
                : `src-gpio-${b.pin}`
        const realTarget = taskNodeId(b.task)
        const toId = realTarget ?? ghostTarget.get(`int:${i}`)
        if (!toId) return
        addLink({
            edgeType: 'interrupt', index: i, binding: b,
            fromId, toId, color: COLOR_LINK_INTERRUPT,
            label: realTarget ? (b.event || b.pin) : `${b.event || b.pin} · 未分配`,
            ghost: !realTarget,
        })
    })

    props.bindPeripheralAssign.forEach((b, i) => {
        const realTarget = taskNodeId(b.task)
        const toId = realTarget ?? ghostTarget.get(`pa:${i}`)
        if (!toId) return
        addLink({
            edgeType: 'peripheral_assign', index: i, binding: b,
            fromId: `src-peri-${b.peripheral}`, toId, color: COLOR_LINK_PERI,
            label: realTarget ? (b.role || b.peripheral) : `${b.role || b.peripheral} · 未分配`,
            ghost: !realTarget,
        })
    })

    props.bindRouting.forEach((b, i) => {
        const fromId = taskNodeId(b.from)
        if (!fromId) return
        const realTarget = taskNodeId(b.to)
        const toId = realTarget ?? ghostTarget.get(`route:${i}`)
        if (!toId) return
        addLink({
            edgeType: 'routing', index: i, binding: b,
            fromId, toId, color: COLOR_LINK_ROUTING,
            label: realTarget ? (b.signal || 'signal') : `${b.signal || 'signal'} · 未分配`,
            ghost: !realTarget,
        })
    })
}

function disposeObject(root: THREE.Object3D) {
    root.traverse(child => {
        const mesh = child as THREE.Mesh
        if (mesh.geometry) mesh.geometry.dispose()
        const mat = (mesh as unknown as { material?: THREE.Material | THREE.Material[] }).material
        const mats = Array.isArray(mat) ? mat : mat ? [mat] : []
        for (const m of mats) {
            const map = (m as THREE.SpriteMaterial).map
            if (map) map.dispose()
            m.dispose()
        }
    })
}

function clearGraph() {
    if (graphRoot) {
        graphRoot.traverse(child => {
            const mesh = child as THREE.Mesh
            if (mesh.geometry) mesh.geometry.dispose()
            const mat = (mesh as unknown as { material?: THREE.Material | THREE.Material[] }).material
            const mats = Array.isArray(mat) ? mat : mat ? [mat] : []
            for (const m of mats) {
                const map = (m as THREE.SpriteMaterial).map
                if (map) map.dispose()
                m.dispose()
            }
        })
        while (graphRoot.children.length) graphRoot.remove(graphRoot.children[0])
    }
    nodeHits.clear()
    nodePickables.length = 0
    linkHits.length = 0
    linkPickables.length = 0
    hoveredNodeId = null
    hoverText.value = ''
}

function updatePendingVisual() {
    const pendingId = pendingNode.value?.nodeId ?? null
    for (const hit of nodeHits.values()) {
        hit.halo.visible = hit.id === pendingId
    }
}

function updateSelectionVisual() {
    const sel = selectedEdge.value
    for (const link of linkHits) {
        const active = !!sel && sel.type === link.edgeType && sel.index === link.index
        const tubeMat = link.tube.material as THREE.MeshBasicMaterial
        tubeMat.color.setHex(active ? COLOR_LINK_SELECTED : link.color)
        tubeMat.opacity = active ? 1 : link.ghost ? 0.5 : 0.82
        const arrowMat = link.arrow.material as THREE.MeshBasicMaterial
        arrowMat.color.setHex(active ? COLOR_LINK_SELECTED : link.color)
        arrowMat.opacity = active ? 1 : link.ghost ? 0.55 : 0.9
    }
}

interface GhostEntry extends GhostSpec {
    nodeId: string
}

function collectGhosts(taskNameSet: Set<string>): GhostEntry[] {
    const ghosts: GhostEntry[] = []
    const add = (spec: GhostSpec) => {
        ghosts.push({ ...spec, nodeId: `ghost-${spec.key}` })
    }
    props.bindInterrupt.forEach((b, i) => {
        if (b.task && taskNameSet.has(b.task)) return
        add({
            key: `int:${i}`,
            ghostType: 'interrupt',
            ghostIndex: i,
            labelText: `未分配任务\n${b.pin} · ${b.event || ''}`,
            hoverText: `未分配中断：${b.pin} · ${b.event || ''} — 点击后再点右侧任务完成绑定`,
            color: COLOR_LINK_INTERRUPT,
        })
    })
    props.bindPeripheralAssign.forEach((b, i) => {
        if (b.task && taskNameSet.has(b.task)) return
        add({
            key: `pa:${i}`,
            ghostType: 'peripheral_assign',
            ghostIndex: i,
            labelText: `未分配任务\n${b.peripheral}`,
            hoverText: `未分配外设：${b.peripheral} — 点击后再点右侧任务完成分配`,
            color: COLOR_LINK_PERI,
        })
    })
    props.bindRouting.forEach((b, i) => {
        if (!b.from || !taskNameSet.has(b.from)) return
        if (b.to && taskNameSet.has(b.to)) return
        add({
            key: `route:${i}`,
            ghostType: 'routing',
            ghostIndex: i,
            labelText: `路由目标未指定\n${b.signal || 'signal'}`,
            hoverText: `路由 ${b.from} → 目标未指定 — 点击后再点右侧任务指定目标`,
            color: COLOR_LINK_ROUTING,
        })
    })
    return ghosts
}

function fitCameraToContent() {
    if (!camera || !controls || nodeHits.size === 0) return
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity
    for (const hit of nodeHits.values()) {
        minX = Math.min(minX, hit.position.x)
        maxX = Math.max(maxX, hit.position.x)
        minY = Math.min(minY, hit.position.y)
        maxY = Math.max(maxY, hit.position.y)
    }
    // Right-column labels extend to the right of task/ghost nodes; hardware
    // column labels hang below their nodes.
    const left = minX - 0.9
    const right = maxX + 3.6
    const top = maxY + 0.95
    const bottom = minY - 1.65
    const cx = (left + right) / 2
    const cy = (top + bottom) / 2
    const halfY = (top - bottom) / 2
    const halfX = (right - left) / 2
    const halfFov = THREE.MathUtils.degToRad(camera.fov) / 2
    const distH = halfY / Math.tan(halfFov)
    const distW = halfX / (Math.tan(halfFov) * camera.aspect)
    const dist = Math.max(distH, distW, 7.5) * 1.06
    cameraHome.set(cx - 0.25, cy + 0.85, dist)
    cameraTarget.set(cx, cy, 0)
    camera.position.copy(cameraHome)
    controls.target.copy(cameraTarget)
    controls.update()
}

function rebuildScene() {
    if (!scene || !graphRoot) return
    selectedEdge.value = null
    pendingNode.value = null
    clearGraph()
    ghostTarget.clear()

    const sources = collectSources()
    const taskNameSet = new Set(props.tasks.map(t => t.name))
    const ghosts = collectGhosts(taskNameSet)
    for (const g of ghosts) ghostTarget.set(g.key, g.nodeId)

    sources.forEach((src, i) => {
        addNode({
            id: src.id,
            kind: 'source',
            label: src.name,
            hoverText: `${src.badge} ${src.name}${src.detail ? ` · ${src.detail}` : ''}`,
            color: src.color,
            position: sourcePosition(i, sources.length),
            labelText: truncate(`${src.badge} ${src.name}`, 24),
            labelHeight: 0.46,
            labelOffsetY: -0.92,
            pickRadius: 0.72,
            srcType: src.srcType,
            pinId: src.pinId,
            periName: src.periName,
        })
    })

    const rightTotal = props.tasks.length + ghosts.length
    props.tasks.forEach((task, i) => {
        addNode({
            id: `task-${i}`,
            kind: 'task',
            label: task.name,
            hoverText: `任务 ${task.name} · 优先级 P${task.priority} · 栈 ${task.stack_size}B`,
            color: prioColorHex(task.priority),
            position: rightPosition(i, rightTotal),
            labelText: `${truncate(task.name, 20)}\nP${task.priority} · ${task.stack_size}B`,
            labelHeight: 0.78,
            labelOffsetY: -1.47,
            labelSide: 'right',
            pickRadius: 1.12,
            taskName: task.name,
        })
    })

    ghosts.forEach((g, gi) => {
        addNode({
            id: g.nodeId,
            kind: 'ghost',
            label: g.labelText.replace('\n', ' · '),
            hoverText: g.hoverText,
            color: g.color,
            position: rightPosition(props.tasks.length + gi, rightTotal),
            labelText: g.labelText,
            labelHeight: 0.74,
            labelOffsetY: -1.28,
            labelSide: 'right',
            pickRadius: 1.0,
            ghostType: g.ghostType,
            ghostIndex: g.ghostIndex,
        })
    })

    buildLinks()
    updatePendingVisual()
    updateSelectionVisual()

    const sig = JSON.stringify({
        s: sources.map(s => s.id),
        t: props.tasks.map(t => t.name),
        g: ghosts.map(g => g.nodeId),
    })
    if (sig !== lastLayoutSig) {
        lastLayoutSig = sig
        fitCameraToContent()
    }
}

/* ------------------------------------------------------------------ */
/* Interaction                                                         */
/* ------------------------------------------------------------------ */

function setPending(hit: NodeHit | null) {
    pendingNode.value = hit
        ? { nodeId: hit.id, kind: hit.kind, label: hit.label, srcType: hit.srcType }
        : null
    updatePendingVisual()
}

function pickAt(clientX: number, clientY: number): { kind: 'node'; node: NodeHit } | { kind: 'edge'; link: LinkHit } | null {
    if (!camera || !canvasEl) return null
    const rect = canvasEl.getBoundingClientRect()
    if (rect.width === 0 || rect.height === 0) return null
    ndcPointer.x = ((clientX - rect.left) / rect.width) * 2 - 1
    ndcPointer.y = -((clientY - rect.top) / rect.height) * 2 + 1
    raycaster.setFromCamera(ndcPointer, camera)
    const objects: THREE.Object3D[] = [...nodePickables, ...linkPickables]
    const hits = raycaster.intersectObjects(objects, false)
    if (!hits.length) return null
    const data = hits[0].object.userData as { pickKind?: string; nodeId?: string; linkIndex?: number }
    if (data.pickKind === 'node' && data.nodeId) {
        const node = nodeHits.get(data.nodeId)
        if (node) return { kind: 'node', node }
    }
    if (data.pickKind === 'edge' && data.linkIndex !== undefined) {
        const link = linkHits[data.linkIndex]
        if (link) return { kind: 'edge', link }
    }
    return null
}

function selectLink(link: LinkHit) {
    setPending(null)
    selectedEdge.value = {
        edgeId: `e-${link.edgeType}-${link.index}`,
        type: link.edgeType,
        index: link.index,
    }
    const b = link.binding
    if (link.edgeType === 'interrupt') {
        editForm.value.eventName = b.event ?? ''
    } else if (link.edgeType === 'peripheral_assign') {
        editForm.value.role = b.role ?? ''
    } else {
        editForm.value.signalName = b.signal ?? ''
        editForm.value.signalTarget = b.to ?? ''
        editForm.value.signalCondition = b.condition ?? ''
    }
    updateSelectionVisual()
}

function handleNodeClick(hit: NodeHit) {
    closeEditor()
    const cur = pendingNode.value
    if (!cur) {
        setPending(hit)
        return
    }
    if (cur.nodeId === hit.id) {
        setPending(null)
        return
    }
    const prev = nodeHits.get(cur.nodeId)
    if (!prev) {
        setPending(hit)
        return
    }

    // Assigning an unassigned binding: click the ghost node, then a task.
    if (prev.kind === 'ghost' && hit.kind === 'task' && hit.taskName) {
        const task = hit.taskName
        if (prev.ghostType === 'interrupt' && prev.ghostIndex !== undefined) {
            emit('update-interrupt', prev.ghostIndex, 'task', task)
            flashTip(`已把中断绑定分配给任务：${task}`)
        } else if (prev.ghostType === 'peripheral_assign' && prev.ghostIndex !== undefined) {
            emit('update-peripheral-assign', prev.ghostIndex, 'task', task)
            flashTip(`已把外设分配分配给任务：${task}`)
        } else if (prev.ghostType === 'routing' && prev.ghostIndex !== undefined) {
            emit('update-routing', prev.ghostIndex, 'to', task)
            flashTip(`已指定路由目标：${task}`)
        }
        setPending(null)
        return
    }

    if (prev.kind === 'source' && hit.kind === 'task' && hit.taskName) {
        const task = hit.taskName
        if (prev.srcType === 'gpio' && prev.pinId) {
            emit('add-interrupt', { pin: prev.pinId, task, event: prev.pinId })
            flashTip(`已创建中断绑定：${prev.pinId} → ${task}`)
            setPending(null)
            return
        }
        if (prev.srcType === 'peri' && prev.periName) {
            emit('add-peripheral-assign', { peripheral: prev.periName, task, role: '' })
            flashTip(`已创建外设分配：${prev.periName} → ${task}`)
            setPending(null)
            return
        }
        if (prev.srcType === 'timer') {
            emit('add-interrupt', { pin: 'TIME', task, event: 'TIMER' })
            flashTip(`已创建中断绑定：Software Timer → ${task}`)
            setPending(null)
            return
        }
        if (prev.srcType === 'rtc') {
            emit('add-interrupt', { pin: 'RTC', task, event: 'RTC_TICK' })
            flashTip(`已创建中断绑定：RTC Tick → ${task}`)
            setPending(null)
            return
        }
    }

    if (prev.kind === 'task' && hit.kind === 'task' && prev.taskName && hit.taskName) {
        emit('add-routing', {
            from: prev.taskName,
            to: hit.taskName,
            signal: `${prev.taskName}_to_${hit.taskName}`,
        })
        flashTip(`已创建任务路由：${prev.taskName} → ${hit.taskName}`)
        setPending(null)
        return
    }

    // Switching the pending start node (e.g. task → source starts a new link).
    setPending(hit)
}

function handleClickAt(clientX: number, clientY: number) {
    const picked = pickAt(clientX, clientY)
    if (!picked) {
        closeEditor()
        setPending(null)
        return
    }
    if (picked.kind === 'node') {
        handleNodeClick(picked.node)
    } else {
        selectLink(picked.link)
    }
}

function onPointerDown(e: PointerEvent) {
    pointerDown = { x: e.clientX, y: e.clientY, button: e.button }
}

function onPointerMove(e: PointerEvent) {
    if (!canvasEl) return
    if (e.buttons !== 0) {
        hoveredNodeId = null
        return
    }
    const picked = pickAt(e.clientX, e.clientY)
    if (picked?.kind === 'node') {
        hoveredNodeId = picked.node.id
        hoverText.value = picked.node.hoverText
        canvasEl.style.cursor = 'pointer'
    } else if (picked?.kind === 'edge') {
        hoveredNodeId = null
        hoverText.value = `${edgeTypeLabel(picked.link.edgeType)} · ${picked.link.labelText}（点击编辑）`
        canvasEl.style.cursor = 'pointer'
    } else {
        hoveredNodeId = null
        hoverText.value = ''
        canvasEl.style.cursor = 'grab'
    }
}

function onPointerUp(e: PointerEvent) {
    const down = pointerDown
    pointerDown = null
    if (!down || down.button !== 0 || e.button !== 0) return
    if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return
    handleClickAt(e.clientX, e.clientY)
}

function resetCamera() {
    if (!camera || !controls) return
    camera.position.copy(cameraHome)
    controls.target.copy(cameraTarget)
    controls.update()
}

/* ------------------------------------------------------------------ */
/* Edge editor actions (same emit contract as before)                  */
/* ------------------------------------------------------------------ */

function closeEditor() {
    if (!selectedEdge.value) return
    selectedEdge.value = null
    updateSelectionVisual()
}

function applyEdit() {
    if (!selectedEdge.value) return
    const { type, index } = selectedEdge.value

    if (type === 'interrupt') {
        const binding = props.bindInterrupt[index]
        if (!binding) return
        emit('remove-interrupt', index)
        emit('add-interrupt', {
            pin: binding.pin,
            task: binding.task,
            event: editForm.value.eventName || binding.event,
        })
    } else if (type === 'peripheral_assign') {
        const binding = props.bindPeripheralAssign[index]
        if (!binding) return
        emit('remove-peripheral-assign', index)
        emit('add-peripheral-assign', {
            peripheral: binding.peripheral,
            task: binding.task,
            role: editForm.value.role || binding.role,
        })
    } else if (type === 'routing') {
        emit('update-routing', index, 'signal', editForm.value.signalName)
        if (editForm.value.signalTarget) {
            emit('update-routing', index, 'to', editForm.value.signalTarget)
        }
        emit('update-routing', index, 'condition', editForm.value.signalCondition || null)
    }
    closeEditor()
}

function deleteSelectedEdge() {
    if (!selectedEdge.value) return
    const { type, index } = selectedEdge.value
    if (type === 'interrupt') emit('remove-interrupt', index)
    else if (type === 'peripheral_assign') emit('remove-peripheral-assign', index)
    else emit('remove-routing', index)
    closeEditor()
}

function isEditableTarget(target: EventTarget | null): boolean {
    const el = target as HTMLElement | null
    if (!el) return false
    const tag = el.tagName
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

function handleKeydown(e: KeyboardEvent) {
    if (!containerRef.value || containerRef.value.offsetParent === null) return
    if (isEditableTarget(e.target)) return
    if (e.key === 'Escape') {
        closeEditor()
        setPending(null)
        return
    }
    if (selectedEdge.value && (e.key === 'Delete' || e.key === 'Backspace')) {
        e.preventDefault()
        deleteSelectedEdge()
    }
}

/* ------------------------------------------------------------------ */
/* Three.js lifecycle                                                  */
/* ------------------------------------------------------------------ */

function animate() {
    rafId = requestAnimationFrame(animate)
    if (!renderer || !scene || !camera || !controls || !clock) return
    const dt = Math.min(clock.getDelta(), 0.05)
    const elapsed = clock.elapsedTime
    controls.update()

    // Billboards + hover/pending scale for nodes
    for (const hit of nodeHits.values()) {
        hit.ring.quaternion.copy(camera.quaternion)
        hit.halo.quaternion.copy(camera.quaternion)
        if (hit.halo.visible) {
            const haloMat = hit.halo.material as THREE.MeshBasicMaterial
            haloMat.opacity = 0.62 + 0.32 * Math.sin(elapsed * 5)
        }
        let target = 1
        if (pendingNode.value?.nodeId === hit.id) target = 1.14
        else if (hoveredNodeId === hit.id) target = 1.09
        const current = hit.group.scale.x
        const next = current + (target - current) * Math.min(1, dt * 12)
        hit.group.scale.setScalar(next)
    }

    // Signal pulses travelling along each link
    for (const link of linkHits) {
        const speed = link.edgeType === 'routing' ? 0.16 : 0.22
        const t = (elapsed * speed + link.offset) % 1
        link.curve.getPointAt(t, tempVec)
        link.pulse.position.copy(tempVec)
        const selected = !!selectedEdge.value
            && selectedEdge.value.type === link.edgeType
            && selectedEdge.value.index === link.index
        const pulseMat = link.pulse.material as THREE.MeshBasicMaterial
        pulseMat.opacity = selected ? 1 : 0.85
        const pulseScale = selected ? 1.5 : 1
        link.pulse.scale.setScalar(pulseScale + 0.12 * Math.sin(elapsed * 6 + link.offset * 9))
    }

    renderer.render(scene, camera)
}

function initScene() {
    const container = containerRef.value
    if (!container) return

    scene = new THREE.Scene()
    scene.background = new THREE.Color(0x0b1220)
    scene.fog = new THREE.Fog(0x0b1220, 17, 36)

    const width = Math.max(container.clientWidth, 320)
    const height = Math.max(container.clientHeight, 300)
    camera = new THREE.PerspectiveCamera(46, width / height, 0.1, 120)
    camera.position.copy(cameraHome)

    renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    renderer.setSize(width, height)
    const canvas = renderer.domElement
    canvasEl = canvas
    canvas.style.display = 'block'
    canvas.style.cursor = 'grab'
    canvas.style.touchAction = 'none'
    container.appendChild(canvas)

    controls = new OrbitControls(camera, canvas)
    controls.enableDamping = true
    controls.dampingFactor = 0.08
    controls.rotateSpeed = 0.7
    controls.zoomSpeed = 0.85
    controls.panSpeed = 0.7
    controls.minDistance = 6
    controls.maxDistance = 32
    controls.maxPolarAngle = Math.PI * 0.88
    controls.target.copy(cameraTarget)
    controls.update()

    // Lighting
    scene.add(new THREE.HemisphereLight(0x9ecbff, 0x0b1220, 1.15))
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.5)
    keyLight.position.set(6, 10, 9)
    scene.add(keyLight)
    const warmLight = new THREE.PointLight(0xf59e0b, 28, 34)
    warmLight.position.set(-9, 2, 6)
    scene.add(warmLight)
    const coolLight = new THREE.PointLight(0x3b82f6, 30, 36)
    coolLight.position.set(9, -4, 7)
    scene.add(coolLight)

    // Ground grid & depth stars (persistent, not part of graphRoot)
    const grid = new THREE.GridHelper(26, 26, 0x1e3a5f, 0x132033)
    grid.position.set(-0.6, -5.4, 0)
    const gridMat = grid.material as THREE.Material
    gridMat.transparent = true
    gridMat.opacity = 0.42
    scene.add(grid)

    const starGeo = new THREE.BufferGeometry()
    const starCount = 180
    const starPositions = new Float32Array(starCount * 3)
    for (let i = 0; i < starCount; i++) {
        starPositions[i * 3] = (Math.random() - 0.5) * 34
        starPositions[i * 3 + 1] = (Math.random() - 0.5) * 18
        starPositions[i * 3 + 2] = -6 - Math.random() * 10
    }
    starGeo.setAttribute('position', new THREE.BufferAttribute(starPositions, 3))
    const stars = new THREE.Points(starGeo, new THREE.PointsMaterial({
        color: 0x3b4f6e,
        size: 0.09,
        transparent: true,
        opacity: 0.85,
        sizeAttenuation: true,
    }))
    scene.add(stars)

    graphRoot = new THREE.Group()
    scene.add(graphRoot)
    clock = new THREE.Clock()

    canvas.addEventListener('pointerdown', onPointerDown)
    canvas.addEventListener('pointermove', onPointerMove)
    canvas.addEventListener('pointerup', onPointerUp)
    canvas.addEventListener('pointercancel', onPointerUp)

    resizeObserver = new ResizeObserver(() => {
        if (!renderer || !camera || !container) return
        const w = Math.max(container.clientWidth, 320)
        const h = Math.max(container.clientHeight, 300)
        renderer.setSize(w, h)
        camera.aspect = w / h
        camera.updateProjectionMatrix()
    })
    resizeObserver.observe(container)

    rebuildScene()
    animate()
}

function disposeScene() {
    if (rafId) cancelAnimationFrame(rafId)
    rafId = 0
    if (tipTimer !== undefined) {
        window.clearTimeout(tipTimer)
        tipTimer = undefined
    }
    resizeObserver?.disconnect()
    resizeObserver = null
    if (canvasEl) {
        canvasEl.removeEventListener('pointerdown', onPointerDown)
        canvasEl.removeEventListener('pointermove', onPointerMove)
        canvasEl.removeEventListener('pointerup', onPointerUp)
        canvasEl.removeEventListener('pointercancel', onPointerUp)
    }
    clearGraph()
    controls?.dispose()
    controls = null
    if (scene) {
        disposeObject(scene)
        scene = null
    }
    if (renderer) {
        renderer.dispose()
        if (renderer.domElement.parentElement) {
            renderer.domElement.parentElement.removeChild(renderer.domElement)
        }
        renderer = null
    }
    canvasEl = null
    camera = null
    graphRoot = null
    clock = null
}

watch(
    () => [
        props.extiPins,
        props.peripherals,
        props.tasks,
        props.bindInterrupt,
        props.bindPeripheralAssign,
        props.bindRouting,
        props.hasRtc,
    ],
    () => {
        closeEditor()
        rebuildScene()
    },
    { deep: true },
)

onMounted(() => {
    initScene()
    document.addEventListener('keydown', handleKeydown)
})

onBeforeUnmount(() => {
    document.removeEventListener('keydown', handleKeydown)
    disposeScene()
})
</script>

<template>
    <div class="bind-graph-panel panel">
        <div class="panel-title">
            Bind Graph · 3D
            <span class="graph-hint">左键旋转 · 滚轮缩放 · 右键平移 · 点击节点连绑定 · 点击连线编辑</span>
        </div>

        <div class="graph-container">
            <div ref="containerRef" class="three-mount"></div>

            <div v-if="statusLine" class="bind-status" :class="{ pending: !!pendingNode }">
                {{ statusLine }}
            </div>

            <button class="reset-view-btn" type="button" title="重置视角" @click="resetCamera">
                重置视角
            </button>

            <!-- Inline edge editor popup -->
            <div v-if="selectedEdge" class="edge-editor" @click.stop>
                <div class="edge-editor-head">
                    <span>
                        Edit
                        <strong>{{
                            selectedEdge.type === 'interrupt' ? 'Interrupt' :
                            selectedEdge.type === 'peripheral_assign' ? 'Peripheral Assign' : 'Routing'
                        }}</strong>
                    </span>
                    <button class="edge-editor-close" @click="closeEditor">&times;</button>
                </div>

                <template v-if="selectedEdge.type === 'interrupt' && editingInterrupt">
                    <div class="edge-editor-row">
                        <label>Pin</label>
                        <code class="edge-editor-code">{{ editingInterrupt.pin }}</code>
                    </div>
                    <div class="edge-editor-row">
                        <label>Task</label>
                        <code class="edge-editor-code">{{ editingInterrupt.task }}</code>
                    </div>
                    <div class="edge-editor-row">
                        <label>Event Name</label>
                        <input
                            v-model="editForm.eventName"
                            type="text"
                            placeholder="e.g. FALLING_EDGE"
                            class="edge-editor-input"
                        />
                    </div>
                    <div class="edge-editor-actions">
                        <button class="btn btn-sm btn-danger" @click="deleteSelectedEdge">Remove</button>
                        <button class="btn btn-sm btn-primary" @click="applyEdit">Apply</button>
                    </div>
                </template>

                <template v-if="selectedEdge.type === 'peripheral_assign' && editingPeripheralAssign">
                    <div class="edge-editor-row">
                        <label>Peripheral</label>
                        <code class="edge-editor-code peri-code">{{ editingPeripheralAssign.peripheral }}</code>
                    </div>
                    <div class="edge-editor-row">
                        <label>Task</label>
                        <code class="edge-editor-code">{{ editingPeripheralAssign.task }}</code>
                    </div>
                    <div class="edge-editor-row">
                        <label>Role</label>
                        <input
                            v-model="editForm.role"
                            type="text"
                            placeholder="e.g. MASTER"
                            class="edge-editor-input"
                        />
                    </div>
                    <div class="edge-editor-actions">
                        <button class="btn btn-sm btn-danger" @click="deleteSelectedEdge">Remove</button>
                        <button class="btn btn-sm btn-primary" @click="applyEdit">Apply</button>
                    </div>
                </template>

                <template v-if="selectedEdge.type === 'routing'">
                    <div class="edge-editor-row">
                        <label>Signal Name</label>
                        <input
                            v-model="editForm.signalName"
                            type="text"
                            placeholder="e.g. DATA_READY"
                            class="edge-editor-input"
                        />
                    </div>
                    <div class="edge-editor-row">
                        <label>Target Task</label>
                        <select v-model="editForm.signalTarget" class="edge-editor-input">
                            <option v-for="n in taskNames" :key="n" :value="n">{{ n }}</option>
                        </select>
                    </div>
                    <div class="edge-editor-row">
                        <label>Condition (optional)</label>
                        <input
                            v-model="editForm.signalCondition"
                            type="text"
                            placeholder="e.g. count >= 3"
                            class="edge-editor-input"
                        />
                    </div>
                    <div class="edge-editor-actions">
                        <button class="btn btn-sm btn-danger" @click="deleteSelectedEdge">Remove</button>
                        <button class="btn btn-sm btn-primary" @click="applyEdit">Apply</button>
                    </div>
                </template>
            </div>
        </div>

        <!-- Legend -->
        <div class="graph-legend">
            <span class="legend-line legend-interrupt">Hardware → Task（中断绑定）</span>
            <span class="legend-line legend-routing">Task → Task（任务路由）</span>
            <span class="legend-line legend-peri">Peripheral Assign（外设分配）</span>
        </div>
    </div>
</template>

<style scoped>
.bind-graph-panel {
    display: flex;
    flex-direction: column;
}

.graph-hint {
    font-size: 0.6rem;
    color: var(--text-dim);
    font-weight: 400;
    margin-left: auto;
    text-align: right;
}

.graph-container {
    position: relative;
    height: 500px;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    overflow: hidden;
    background: #0b1220;
}

.three-mount {
    position: absolute;
    inset: 0;
}

.bind-status {
    position: absolute;
    top: 10px;
    left: 10px;
    max-width: calc(100% - 120px);
    padding: 4px 10px;
    border-radius: 999px;
    background: rgba(15, 23, 42, 0.82);
    border: 1px solid rgba(148, 163, 184, 0.35);
    color: #cbd5e1;
    font-size: 0.68rem;
    line-height: 1.35;
    pointer-events: none;
    backdrop-filter: blur(4px);
}
.bind-status.pending {
    border-color: #3b82f6;
    color: #93c5fd;
    background: rgba(30, 58, 138, 0.55);
}

.reset-view-btn {
    position: absolute;
    right: 10px;
    bottom: 10px;
    height: 26px;
    padding: 0 10px;
    border-radius: 6px;
    border: 1px solid rgba(148, 163, 184, 0.35);
    background: rgba(15, 23, 42, 0.78);
    color: #cbd5e1;
    font-size: 0.68rem;
    cursor: pointer;
    backdrop-filter: blur(4px);
}
.reset-view-btn:hover {
    border-color: #60a5fa;
    color: #93c5fd;
}

/* ---- Edge editor popup ---- */
.edge-editor {
    position: absolute;
    top: 10px;
    right: 10px;
    width: 260px;
    background: #141c2c;
    border: 1px solid var(--accent);
    border-radius: 8px;
    padding: 0.75rem;
    z-index: 20;
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.55);
    cursor: default;
}
.edge-editor-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.6rem;
    font-size: 0.75rem;
    color: var(--text);
}
.edge-editor-head strong {
    color: var(--accent);
}
.edge-editor-close {
    background: none;
    border: none;
    color: var(--text-dim);
    cursor: pointer;
    font-size: 1rem;
    line-height: 1;
}
.edge-editor-close:hover {
    color: #f87171;
}
.edge-editor-row {
    margin-bottom: 0.5rem;
}
.edge-editor-row label {
    display: block;
    font-size: 0.65rem;
    font-weight: 600;
    color: var(--text-dim);
    margin-bottom: 0.2rem;
    text-transform: uppercase;
}
.edge-editor-input {
    width: 100%;
    padding: 4px 8px;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--text);
    font-size: 0.75rem;
    font-family: inherit;
}
.edge-editor-input:focus {
    border-color: var(--accent);
    outline: none;
}
.edge-editor-code {
    display: block;
    font-size: 0.75rem;
    color: #f59e0b;
    background: rgba(245, 158, 11, 0.1);
    padding: 2px 6px;
    border-radius: 3px;
}
.peri-code {
    color: #34d399;
    background: rgba(16, 185, 129, 0.1);
}
.edge-editor-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.4rem;
    margin-top: 0.6rem;
    padding-top: 0.5rem;
    border-top: 1px solid var(--border);
}

/* ---- Legend ---- */
.graph-legend {
    display: flex;
    flex-wrap: wrap;
    gap: 1rem;
    justify-content: center;
    margin-top: 0.45rem;
}
.legend-line {
    font-size: 0.65rem;
    position: relative;
    padding-left: 18px;
    color: var(--text-dim);
}
.legend-line::before {
    content: '';
    position: absolute;
    left: 0;
    top: 50%;
    width: 12px;
    height: 3px;
    border-radius: 2px;
    transform: translateY(-50%);
}
.legend-interrupt::before {
    background: #f59e0b;
}
.legend-routing::before {
    background: repeating-linear-gradient(90deg, #8b5cf6 0, #8b5cf6 4px, transparent 4px, transparent 6px);
}
.legend-peri::before {
    background: #10b981;
}

/* Small button variants */
.btn-sm {
    padding: 3px 10px;
    font-size: 0.7rem;
    border: none;
    border-radius: 4px;
    cursor: pointer;
    font-weight: 600;
}
.btn-primary {
    background: var(--accent);
    color: #fff;
}
.btn-primary:hover {
    opacity: 0.9;
}
.btn-danger {
    background: rgba(239, 68, 68, 0.15);
    color: #f87171;
}
.btn-danger:hover {
    background: rgba(239, 68, 68, 0.3);
}
</style>
