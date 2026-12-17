/** API client for HW2C Studio backend. */

export interface ParseResponse {
    status: string
    mcu:         { part: string; core: string; core_clock_mhz: number; ram_kb: number; flash_kb: number; dual_bank: boolean }
    clock?:      ClockConfig
    pins:        PinInfo[]
    peripherals: PeripheralInfo[]
    connections: ConnectionInfo[]
    app_tasks:   AppTaskInfo[]
    annotations: Annotations
    passive_constraints: { summary_text: string }
    yaml:        string                     /* [DEPRECATED] legacy monolithic */
    hardware_yaml: string
    task_yaml:   string
    components_yaml: string
    bind_yaml:   string
    params_yaml: string
    pubsub_yaml: string
    project?:    ProjectInfo
    bind?:       BindInfo
    warning?:    string
    /** Flattened EasyEDA Pro schematic scene (present for .epro2 uploads) */
    schematic?:  SchematicScene | null
}

// ---- EasyEDA Pro schematic preview scene ----

export interface SchematicText {
    t: 'text'
    x: number
    y: number
    text: string
    rot: number
    size: number
    anchor: string
}

export interface SchematicPoly {
    t: 'poly'
    pts: number[][]
    closed: boolean
    fill: boolean
}

export interface SchematicRect { t: 'rect'; x: number; y: number; w: number; h: number }
export interface SchematicCircle { t: 'circle'; cx: number; cy: number; r: number }
export interface SchematicLine { t: 'line'; x1: number; y1: number; x2: number; y2: number }

export type SchematicPrim =
    | SchematicText | SchematicPoly | SchematicRect | SchematicCircle | SchematicLine

export interface SchematicComponent {
    ref: string
    value: string
    power: string
    prims: SchematicPrim[]
    texts: SchematicText[]
}

export interface SchematicWire {
    net: string
    /** [x1, y1, x2, y2] per segment, in sheet coordinates */
    segs: number[][]
}

export interface SchematicLabel {
    text: string
    x: number
    y: number
    rot: number
    size: number
}

export interface SchematicScene {
    title?: string
    bounds: { minX: number; minY: number; maxX: number; maxY: number }
    components: SchematicComponent[]
    wires: SchematicWire[]
    labels: SchematicLabel[]
    stats?: { components: number; wires: number; nets: number; pins: number }
    notes?: string[]
}

export interface ProjectInfo {
    name: string
    version: string
}

export interface BindInterruptInfo {
    pin: string
    task: string
    event: string
}

export interface BindPeripheralAssignInfo {
    peripheral: string
    task: string
    role: string
}

export interface BindRoutingInfo {
    from: string
    to?: string | null
    signal: string
    condition?: string | null
}

export interface BindInfo {
    hardware: string
    task: string
    interrupt: BindInterruptInfo[]
    peripheral_assign: BindPeripheralAssignInfo[]
    routing: BindRoutingInfo[]
}

export interface PinInfo {
    id: string
    function: string
    label: string
    af: number
    active_level?: string | null
    pull?: string | null
    exti?: Record<string, unknown> | null
}

export interface PeripheralInfo {
    name: string
    type: string
    bus?: string | null
    uart?: string | null
}

export interface ConnectionInfo {
    from_ref: string
    from_pin: string
    to_ref: string
    to_pin: string
    net: string
}

export interface AppTaskInfo {
    name: string
    priority: number
    stack_size: number
}

export interface Annotations {
    bus_hints:         BusHint[]
    peripheral_hints:  PeripheralHint[]
    power_hints:       PowerHint[]
    signal_role_hints: SignalRoleHint[]
}

export interface BusHint {
    bus_name: string
    bus_type: string
    signals:  string[]
    nets:     string[]
}

export interface PeripheralHint {
    name:       string
    interface:  string
    nets:       string[]
}

export interface PowerHint {
    net_name: string
    voltage?: number | null
    domain:   string
}

export interface SignalRoleHint {
    net:  string
    role: string
}

/** --- Clock configuration --- */
export interface HseConfig {
    present: boolean
    frequency_hz: number
}
export interface LseConfig {
    present: boolean
    frequency_hz: number
}
export interface PllConfig {
    source: string
    m: number
    n: number
    r: number
}
export interface SysclkConfig {
    source: string
    frequency_hz: number
}
export interface ApbConfig {
    prescaler: number
}
export interface FreeRtosTickConfig {
    source: string
    frequency_hz: number
}
export interface ClockConfig {
    hsi_hz: number
    lsi_hz: number
    hse: HseConfig
    lse: LseConfig
    pll: PllConfig
    sysclk: SysclkConfig
    apb: ApbConfig
    freertos_tick: FreeRtosTickConfig
}

/** --- Engine health check --- */
export interface EngineHealth {
    ok: boolean
    hw2c: {
        exists: boolean
        path: string
        is_git: boolean
        version: string | null
        error?: string
        warning?: string
    }
    python: {
        version: string
        meets_minimum: boolean
        error?: string
    }
    toolchain: {
        complete: boolean
        found: string[]
        missing: string[]
        error?: string
    }
    optional: {
        found: string[]
        missing: string[]
    }
    missing: string[]
    install_guide: {
        hw2c: { url: string; commands: string[] }
        python: { url: string; note: string }
        toolchain: {
            'arm-none-eabi': { url: string; note: string }
            cmake: { url: string; note: string }
            ninja: { url: string; note: string }
        }
    }
}

const BASE = '/api'

export async function checkEngineHealth(): Promise<EngineHealth> {
    const resp = await fetch(`${BASE}/health`)
    if (!resp.ok) {
        throw new Error(`Health check failed (${resp.status})`)
    }
    const data = await resp.json()
    return data.engine
}

export async function uploadNetlist(
    netlistFile: File,
    bomFile?: File,
): Promise<ParseResponse> {
    const form = new FormData()
    form.append('netlist', netlistFile)
    if (bomFile) {
        form.append('bom', bomFile)
    }

    const resp = await fetch(`${BASE}/parse`, { method: 'POST', body: form })
    if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Upload failed (${resp.status}): ${text}`)
    }
    return resp.json()
}

/** POST current YAMLs → download generated project zip. */
export async function generateFirmware(
    hardwareYaml: string,
    taskYaml: string = '',
    componentsYaml: string = '',
    bindYaml: string = '',
    paramsYaml: string = '',
    pubsubYaml: string = '',
    projectName: string = 'firmware',
): Promise<Blob> {
    const resp = await fetch(`${BASE}/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            hardware_yaml: hardwareYaml,
            task_yaml: taskYaml,
            components_yaml: componentsYaml,
            bind_yaml: bindYaml,
            params_yaml: paramsYaml,
            pubsub_yaml: pubsubYaml,
            project_name: projectName,
        }),
    })
    if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Generation failed (${resp.status}): ${text}`)
    }
    return resp.blob()
}

/** --- Async build (compile without ZIP download) --- */
export interface BuildStatus {
    request_id: string
    status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
    progress: number
    compile_check: 'passed' | 'failed' | 'skipped'
    artifact_manifest: { name: string; size: number; sha256: string }[]
    warnings: string[]
    issues: { code: string; message: string }[]
}

export interface FlashPlan {
    ok: boolean
    dry_run: boolean
    request_id: string
    artifact: string
    slot: string
    target: string
    address: number
    size: number
    sha256: string
    reset_handler: string
    region: string
}

export async function submitBuild(
    hardwareYaml: string,
    taskYaml = '',
    componentsYaml = '',
    bindYaml = '',
    paramsYaml = '',
    pubsubYaml = '',
    projectName = 'firmware',
): Promise<{ request_id: string; status: string }> {
    const resp = await fetch(`${BASE}/build`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            hardware_yaml: hardwareYaml,
            task_yaml: taskYaml,
            components_yaml: componentsYaml,
            bind_yaml: bindYaml,
            params_yaml: paramsYaml,
            pubsub_yaml: pubsubYaml,
            project_name: projectName,
        }),
    })
    if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Build submit failed (${resp.status}): ${text}`)
    }
    return resp.json()
}

export async function getBuildStatus(requestId: string): Promise<BuildStatus> {
    const resp = await fetch(`${BASE}/build/${requestId}`)
    if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Build status failed (${resp.status}): ${text}`)
    }
    return resp.json()
}

/** Dry-run flash plan: resolve image to verified address, no hardware I/O. */
export async function flashPlan(requestId: string, artifact: string, slot = ''): Promise<FlashPlan> {
    const resp = await fetch(`${BASE}/flash/plan`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ request_id: requestId, artifact, slot }),
    })
    if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Flash plan failed (${resp.status}): ${text}`)
    }
    return resp.json()
}

/** Execute flash write. Backend requires confirm=true (literal boolean). */
export async function flashWrite(
    requestId: string,
    artifact: string,
    slot = '',
): Promise<Record<string, unknown>> {
    const resp = await fetch(`${BASE}/flash`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ request_id: requestId, artifact, slot, confirm: true }),
    })
    if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Flash failed (${resp.status}): ${text}`)
    }
    return resp.json()
}

// ---- External project import (Luigi external access) ----

export interface ImportProbe {
    ok: boolean
    url: string
    filename: string
    content_type: string
    size: number | null
    kind: 'zip' | 'yaml' | 'unknown'
}

export interface ImportResult {
    ok: boolean
    source_kind: 'zip' | 'yaml'
    url: string
    filename: string
    size: number
    project_name: string
    layers: Record<string, string>
    notes: string[]
}

/** Extract a readable error from a FastAPI JSON error response. */
async function _readError(resp: Response, fallback: string): Promise<string> {
    try {
        const body = await resp.json()
        const detail = body?.detail
        if (typeof detail === 'string') return detail
        if (detail && typeof detail === 'object') {
            const code = detail.code ? `${detail.code}: ` : ''
            return `${code}${detail.message || fallback}`
        }
    } catch { /* non-JSON body */ }
    return `${fallback} (${resp.status})`
}

/** Probe a URL without downloading it: is it an hw2c project file? */
export async function probeImportUrl(url: string): Promise<ImportProbe> {
    const resp = await fetch(`${BASE}/import/probe`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url }),
    })
    if (!resp.ok) throw new Error(await _readError(resp, 'Probe failed'))
    return resp.json()
}

/** Download a project into the backend temp dir, read its YAML layers (confirm = true required). */
export async function importFromUrl(url: string): Promise<ImportResult> {
    const resp = await fetch(`${BASE}/import/url`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url, confirm: true }),
    })
    if (!resp.ok) throw new Error(await _readError(resp, 'Import failed'))
    return resp.json()
}
