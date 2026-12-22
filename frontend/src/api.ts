/** API client for HW2C Studio backend. */
import { load, dump } from 'js-yaml'

/**
 * hw2c rejects a `behavior` block that declares no `states`/`regions`
 * ("behavior has neither 'states' nor 'regions' defined"). Stale configs and
 * state-machine edits that clear all states can leave such an empty shell.
 * Strip it right before submission so generation does not fail on a
 * semantically empty behavior. Any other YAML is passed through untouched
 * (no re-serialization, comments preserved); syntax errors are left for the
 * engine to report as-is.
 */
function stripEmptyBehavior(yamlText: string): string {
    if (!yamlText || !yamlText.trim()) return yamlText
    let doc: any
    try {
        doc = load(yamlText)
    } catch {
        return yamlText
    }
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return yamlText
    const bf = doc.behavior
    if (!bf || typeof bf !== 'object' || Array.isArray(bf)) return yamlText
    // Mirror the engine rule: presence of the key is enough, even if empty.
    if ('states' in bf || 'regions' in bf) return yamlText
    delete doc.behavior
    return dump(doc, { indent: 2, sortKeys: false })
}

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

export interface EdaSource {
    id: string
    filename: string
    size: number
    bom_filename?: string | null
    created_at: string
}

export async function saveEdaSource(
    netlistFile: File,
    bomFile?: File,
): Promise<EdaSource> {
    const form = new FormData()
    form.append('netlist', netlistFile)
    if (bomFile) form.append('bom', bomFile)
    const resp = await fetch(`${BASE}/eda/sources`, { method: 'POST', body: form })
    if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`保存 EDA 源文件失败 (${resp.status}): ${text.slice(0, 200)}`)
    }
    return resp.json()
}

export interface DebugStartResult {
    session_id: string
    status: string
    message: string
    port: number
    mi_attached: boolean
}

export async function debugStart(target: string, firmwarePath?: string): Promise<DebugStartResult> {
    const resp = await fetch(`${BASE}/debug/session`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target, firmware_path: firmwarePath || undefined, confirm: true }),
    })
    if (!resp.ok) throw new Error(`启动调试会话失败 (${resp.status}): ${(await resp.text()).slice(0, 200)}`)
    return resp.json()
}

export async function debugStatus(sessionId: string): Promise<Record<string, unknown>> {
    const resp = await fetch(`${BASE}/debug/session/${encodeURIComponent(sessionId)}/status`)
    if (!resp.ok) throw new Error(`读取调试状态失败 (${resp.status})`)
    return resp.json()
}

export async function debugAddBreakpoint(sessionId: string, address: string, condition?: string): Promise<Record<string, unknown>> {
    const resp = await fetch(`${BASE}/debug/breakpoint`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId, address, condition: condition || undefined }),
    })
    if (!resp.ok) throw new Error(`添加断点失败 (${resp.status}): ${(await resp.text()).slice(0, 200)}`)
    return resp.json()
}

export async function debugRemoveBreakpoint(sessionId: string, breakpointId: string): Promise<Record<string, unknown>> {
    const resp = await fetch(`${BASE}/debug/breakpoint/${encodeURIComponent(breakpointId)}?session_id=${encodeURIComponent(sessionId)}`, { method: 'DELETE' })
    if (!resp.ok) throw new Error(`删除断点失败 (${resp.status})`)
    return resp.json()
}

export async function debugControl(sessionId: string, action: 'continue' | 'interrupt' | 'stop'): Promise<Record<string, unknown>> {
    const resp = await fetch(`${BASE}/debug/session/${encodeURIComponent(sessionId)}/${action}`, { method: 'POST' })
    if (!resp.ok) throw new Error(`调试控制失败 (${resp.status}): ${(await resp.text()).slice(0, 200)}`)
    return resp.json()
}

export interface ProjectMemoryEntry {
    id: string
    workspace_id: string
    kind: 'fact' | 'decision' | 'constraint' | 'note'
    content: string
    source: string
    created_at: string
}

export async function listProjectMemory(workspaceId: string): Promise<ProjectMemoryEntry[]> {
    const resp = await fetch(`${BASE}/workspaces/${encodeURIComponent(workspaceId)}/memory`)
    if (!resp.ok) throw new Error(`读取项目记忆失败 (${resp.status})`)
    return (await resp.json()).entries || []
}

export async function addProjectMemory(
    workspaceId: string,
    content: string,
    kind: ProjectMemoryEntry['kind'] = 'fact',
): Promise<ProjectMemoryEntry> {
    const resp = await fetch(`${BASE}/workspaces/${encodeURIComponent(workspaceId)}/memory`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content, kind, source: 'user' }),
    })
    if (!resp.ok) throw new Error(`保存项目记忆失败 (${resp.status})`)
    return (await resp.json()).entry
}

export async function deleteProjectMemory(workspaceId: string, entryId: string): Promise<void> {
    const resp = await fetch(`${BASE}/workspaces/${encodeURIComponent(workspaceId)}/memory/${encodeURIComponent(entryId)}`, { method: 'DELETE' })
    if (!resp.ok) throw new Error(`删除项目记忆失败 (${resp.status})`)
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
            hardware_yaml: stripEmptyBehavior(hardwareYaml),
            task_yaml: stripEmptyBehavior(taskYaml),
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
            hardware_yaml: stripEmptyBehavior(hardwareYaml),
            task_yaml: stripEmptyBehavior(taskYaml),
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
