<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'
import type { ParseResponse, EngineHealth } from './api'
import { uploadNetlist, saveEdaSource, generateFirmware, checkEngineHealth, submitBuild, getBuildStatus, flashPlan, flashWrite, importFromUrl, debugStart, debugStatus, debugAddBreakpoint, debugRemoveBreakpoint, debugControl, listProjectMemory, addProjectMemory } from './api'
import type { EdaSource, DebugStartResult, ProjectMemoryEntry } from './api'
import { useHardwareModel } from './composables/useHardwareModel'
import type { PinModel, SleepModel, FlashPartition } from './composables/useHardwareModel'
import { useTaskModel } from './composables/useTaskModel'
import type { AppTaskModel } from './composables/useTaskModel'
import { useBindModel } from './composables/useBindModel'

import FileUpload from './components/FileUpload.vue'
import TopologyGraph from './components/TopologyGraph.vue'
import PinChip from './components/PinChip.vue'
import SchematicPreview from './components/SchematicPreview.vue'
import PeripheralList from './components/PeripheralList.vue'
import PeripheralConfig from './components/PeripheralConfig.vue'
import TaskAllocator from './components/TaskAllocator.vue'
import BindGraph from './components/BindGraph.vue'
import ClockTree from './components/ClockTree.vue'
import BankPartition from './components/BankPartition.vue'
import PinAfSelector from './components/PinAfSelector.vue'
import StateMachineEditor from './components/StateMachineEditor.vue'
import SleepConfig from './components/SleepConfig.vue'
import YamlWorkspace from './components/YamlWorkspace.vue'
import PdfViewer from './components/PdfViewer.vue'
import LuigiPanel from './components/LuigiPanel.vue'
import MarketplacePanel from './components/MarketplacePanel.vue'
import WorkspacePanel from './components/WorkspacePanel.vue'
import DebugConsole from './components/DebugConsole.vue'
import FirmwareProjectEditor from './components/FirmwareProjectEditor.vue'
import { validate, type PinAssignment } from './composables/ConstraintEngine'
import { getMcuDocUrls } from './composables/useMcudoc'

// ---- Reactive state ----
const results       = ref<ParseResponse | null>(null)
/** Last uploaded EDA source, kept on the server so Luigi can re-parse it. */
const edaSource     = ref<EdaSource | null>(null)
/** Debug session shared between Luigi proposals and the DebugConsole panel. */
const debugSession  = ref<DebugStartResult | null>(null)
const debugState    = ref<object | null>(null)
/** Persistent project facts injected into Luigi's context. */
const projectMemory = ref<ProjectMemoryEntry[]>([])
const loading       = ref(false)
const error         = ref('')
const hardwareYamlRef = ref('')
const taskYamlRef     = ref('')
const componentsYamlRef = ref('')
const bindYamlRef     = ref('')
const paramsYamlRef     = ref('')
const pubsubYamlRef     = ref('')
const selectedPeriIdx = ref(-1)
const generating    = ref(false)
const genError      = ref('')
/** Generated project zip held for the in-app project view (no auto-download). */
const projectBlob        = ref<Blob | null>(null)
/** Top-level view: config workspace vs. generated firmware project. */
const activeView = ref<'config' | 'project'>('config')

function openProjectView() {
    activeView.value = 'project'
}
function openConfigView() {
    activeView.value = 'config'
}

// ---- Engine health ----
const engineHealth = ref<EngineHealth | null>(null)
const showEngineGuide = ref(false)

async function loadEngineHealth() {
    try {
        engineHealth.value = await checkEngineHealth()
    } catch (e) {
        console.error('Engine health check failed:', e)
    }
}

function toggleEngineGuide() {
    showEngineGuide.value = !showEngineGuide.value
}

// ---- Marketplace ----
const showMarketplace = ref(false)

/** Request id of the most recent successful async build (for Luigi flash). */
const lastBuildRequestId = ref<string | null>(null)

function toggleMarketplace() {
    showMarketplace.value = !showMarketplace.value
}

// ---- Workspace panel (user-configurable workspaces + Git-versioned output) ----
interface ActiveWorkspaceInfo {
    id: string
    name: string
    path: string
}
const showWorkspace = ref(false)
const activeWorkspace = ref<ActiveWorkspaceInfo | null>(null)

function toggleWorkspace() {
    showWorkspace.value = !showWorkspace.value
}

async function loadActiveWorkspace() {
    try {
        const resp = await fetch('/api/workspaces')
        if (!resp.ok) return
        const data = await resp.json()
        const ws = (data.workspaces || []).find((w: ActiveWorkspaceInfo) => w.id === data.active_id)
        activeWorkspace.value = ws ? { id: ws.id, name: ws.name, path: ws.path } : null
        await loadProjectMemory()
    } catch { /* backend unavailable — the panel shows the error when opened */ }
}

async function loadProjectMemory() {
    if (!activeWorkspace.value) {
        projectMemory.value = []
        return
    }
    try {
        projectMemory.value = await listProjectMemory(activeWorkspace.value.id)
    } catch {
        projectMemory.value = []
    }
}

function onWorkspaceChanged(snapshot: { active_id: string; workspaces: ActiveWorkspaceInfo[] }) {
    const ws = snapshot.workspaces.find(w => w.id === snapshot.active_id)
    activeWorkspace.value = ws ? { id: ws.id, name: ws.name, path: ws.path } : null
    void loadProjectMemory()
}

/** Current six YAML layers (used by the Workspace panel to generate + commit). */
function getCurrentLayers(): Record<string, string> {
    return {
        hardware: hardwareYamlRef.value,
        task: taskYamlRef.value,
        components: componentsYamlRef.value,
        bind: bindYamlRef.value,
        params: paramsYamlRef.value,
        pubsub: pubsubYamlRef.value,
    }
}

// ---- Debug ----
const showDebugPanel = ref(false)
const debugBtnRef = ref<HTMLButtonElement | null>(null)

function closeDebugPanel() {
    showDebugPanel.value = false
    void nextTick(() => debugBtnRef.value?.focus())
}

function toggleDebugPanel() {
    if (showDebugPanel.value) closeDebugPanel()
    else showDebugPanel.value = true
}

/** Apply YAML layers (from the marketplace or a remote import) and reload models. */
function applyWorkspaceLayers(layers: Record<string, string>) {
    if (layers.hardware) {
        hardwareYamlRef.value = layers.hardware
    }
    if (layers.task) {
        taskYamlRef.value = layers.task
    }
    if (layers.components) {
        componentsYamlRef.value = layers.components
    }
    if (layers.bind) {
        bindYamlRef.value = layers.bind
    }
    if (layers.params) {
        paramsYamlRef.value = layers.params
    }
    if (layers.pubsub) {
        pubsubYamlRef.value = layers.pubsub
    }
    // Reload models from YAML
    loadHw(hardwareYamlRef.value)
    loadTask(taskYamlRef.value)
    loadBind(bindYamlRef.value)
}

function handleLoadPlugin(payload: { name: string; layers: Record<string, string> }) {
    applyWorkspaceLayers(payload.layers)
    showMarketplace.value = false
}

/** Luigi-proposed action: import a project from a URL (download runs server-side after confirm). */
async function luigiImportUrl(url: string): Promise<string> {
    const res = await importFromUrl(url)
    applyWorkspaceLayers(res.layers)
    const imported = Object.keys(res.layers).join(' / ')
    const notes = res.notes?.length ? `；${res.notes.join('；')}` : ''
    return `已导入 ${res.project_name || res.filename}（${imported}）${notes}`
}

/** Active tab: 0=Hardware, 1=Tasks, 2=Bind, 3=Behavior, 4=YAML */
const activeTab = ref<'chip' | 'schematic' | 'clock' | 'bank' | 'tasks' | 'bind' | 'behavior' | 'yaml'>('chip')

/** Six YAML layers bundled for the directory + editor workspace. */
const yamlLayers = computed(() => ({
    hardware: hardwareYamlRef.value,
    task: taskYamlRef.value,
    components: componentsYamlRef.value,
    bind: bindYamlRef.value,
    params: paramsYamlRef.value,
    pubsub: pubsubYamlRef.value,
}))

function updateYamlLayer(layer: string, value: string) {
    if (layer === 'hardware') hardwareYamlRef.value = value
    else if (layer === 'task') taskYamlRef.value = value
    else if (layer === 'components') componentsYamlRef.value = value
    else if (layer === 'bind') bindYamlRef.value = value
    else if (layer === 'params') paramsYamlRef.value = value
    else if (layer === 'pubsub') pubsubYamlRef.value = value
}

// ---- Six-layer YAML: three layers have structured models; components/params/pubsub are raw YAML for now ----
const {
    model: hwModel,
    writePin,
    writePeripheral, removePeripheral,
    writeSleep, writeClock, writeFlashPartitions,
    loadFromApi: loadHw,
} = useHardwareModel(hardwareYamlRef)

const {
    model: taskModel,
    writeTask, addTask, removeTask, setBehavior, writeHeapSize, writeEventTask, writeProject,
    loadFromApi: loadTask,
} = useTaskModel(taskYamlRef)

const {
    model: bindModel,
    addInterrupt, removeInterrupt, writeInterrupt,
    addPeripheralAssign, removePeripheralAssign, writePeripheralAssign,
    addRouting, removeRouting, writeRouting,
    loadFromApi: loadBind,
} = useBindModel(bindYamlRef)

// ---- Derived view models ----
const viewPins         = computed(() => hwModel.pins)
const viewPeripherals  = computed(() => hwModel.peripherals)
const viewTasks        = computed(() => taskModel.app_tasks)

const selectedPeripheral = computed(() => {
    if (selectedPeriIdx.value < 0 || selectedPeriIdx.value >= hwModel.peripherals.length) return null
    return hwModel.peripherals[selectedPeriIdx.value]
})

/** Peripheral names for task auto-suggestion */
const peripheralNames = computed(() =>
    viewPeripherals.value.map(p => p.name).filter(Boolean)
)

/** Whether RTC peripheral is present */
const hasRtc = computed(() =>
    viewPeripherals.value.some(p => p.type === 'Internal_RTC')
)

/** Selected pin for AF assignment popup */
const selectedPin = ref<string | null>(null)

/** Datasheet PDF viewer */
const showDatasheet = ref(false)
const dsUrls = ref<{ datasheet_url: string | null; reference_manual_url: string | null }>({
    datasheet_url: null,
    reference_manual_url: null,
})

function openDatasheet() {
    const part = hwModel.mcu.part
    if (!part) return
    dsUrls.value = getMcuDocUrls(part)
    showDatasheet.value = true
}

/** Real-time pin constraint validation */
const validationResult = computed(() => {
    const assignments: PinAssignment[] = viewPins.value.map(p => ({
        pinId: p.id,
        function: p.function,
        af: p.af,
    }))
    return validate(assignments)
})

const conflictPins = computed(() =>
    new Set(validationResult.value.issues
        .filter(i => i.severity === 'error')
        .flatMap(i => i.pins))
)

const warningPins = computed(() =>
    new Set(validationResult.value.issues
        .filter(i => i.severity === 'warning')
        .flatMap(i => i.pins))
)

/** Count of constraint issues by severity */
const validationBadge = computed(() => ({
    errors: conflictPins.value.size,
    warnings: warningPins.value.size,
}))

/** EXTI-capable pins for BindGraph */
const extiPins = computed(() =>
    viewPins.value
        .filter(p => p.exti || p.function === 'GPIO_Input' || p.function === 'GPIO_EXTI')
        .map(p => ({ id: p.id, label: p.label }))
)

// ---- Keyboard shortcuts ----
function onKeydown(e: KeyboardEvent) {
    const mod = e.ctrlKey || e.metaKey
    if (!mod) return

    if (e.key === 's' && hardwareYamlRef.value) {
        e.preventDefault()
        downloadYaml()
    }

    if (e.key === 'g' && hardwareYamlRef.value && !generating.value) {
        e.preventDefault()
        handleGenerate()
    }
}

onMounted(() => {
    window.addEventListener('keydown', onKeydown)
    loadEngineHealth()
    loadActiveWorkspace()
})
onUnmounted(() => window.removeEventListener('keydown', onKeydown))

// ---- Handlers ----
async function handleParse(netlistFile: File, bomFile?: File) {
    loading.value = true
    error.value = ''
    selectedPeriIdx.value = -1
    genError.value = ''
    try {
        const data = await uploadNetlist(netlistFile, bomFile)
        // Parsing failures come back as status="error" with the reason in
        // warning; surface them instead of rendering an empty default chip.
        if (data.status === 'error' || !data.hardware_yaml) {
            throw new Error(data.warning || '网表解析失败：未获得硬件配置')
        }
        results.value = data
        results.value.clock = data.clock ?? undefined
        // Keep a server-side copy so Luigi can re-parse the EDA source later.
        try {
            edaSource.value = await saveEdaSource(netlistFile, bomFile)
        } catch {
            edaSource.value = null
        }
        // A newly parsed netlist replaces the workspace; old undo snapshots
        // would restore layers that no longer match this hardware.
        configSnapshots.length = 0
        if (data.schematic) {
            activeTab.value = 'schematic'
        } else if (activeTab.value === 'schematic') {
            activeTab.value = 'chip'
        }

        // Load three-layer YAML into respective models
        loadHw(data.hardware_yaml || data.yaml)
        if (data.task_yaml) {
            loadTask(data.task_yaml)
        }
        componentsYamlRef.value = data.components_yaml || ''
        paramsYamlRef.value = data.params_yaml || ''
        pubsubYamlRef.value = data.pubsub_yaml || ''
        if (data.bind_yaml) {
            loadBind(data.bind_yaml)
        } else if (data.bind) {
            // Generate empty bind from backend BindInfo
            loadBind('')
        }
    } catch (e: any) {
        error.value = e.message || 'Unknown error'
        results.value = null
        edaSource.value = null
        hardwareYamlRef.value = ''
        taskYamlRef.value = ''
        componentsYamlRef.value = ''
        bindYamlRef.value = ''
        paramsYamlRef.value = ''
        pubsubYamlRef.value = ''
    } finally {
        loading.value = false
    }
}

function handleSelectPeripheral(index: number) {
    selectedPeriIdx.value = selectedPeriIdx.value === index ? -1 : index
}

function handleRemovePeripheral(index: number) {
    removePeripheral(index)
    if (selectedPeriIdx.value >= hwModel.peripherals.length) {
        selectedPeriIdx.value = -1
    }
}

function handlePeripheralUpdate(field: string, value: unknown) {
    writePeripheral(selectedPeriIdx.value, field as any, value)
}

async function handleGenerate() {
    if (!hardwareYamlRef.value) return
    generating.value = true
    genError.value = ''
    try {
        const blob = await generateFirmware(
            hardwareYamlRef.value,
            taskYamlRef.value,
            componentsYamlRef.value,
            bindYamlRef.value,
            paramsYamlRef.value,
            pubsubYamlRef.value,
        )
        // Jump to the in-app firmware project view instead of auto-downloading.
        // The project stays mounted there so it can be managed across tab switches.
        projectBlob.value = blob
        openProjectView()
    } catch (e: any) {
        genError.value = e.message || 'Generation failed'
    } finally {
        generating.value = false
    }
}

function downloadYaml() {
    if (!hardwareYamlRef.value) return
    const blob = new Blob([hardwareYamlRef.value], { type: 'application/x-yaml' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'hardware.yaml'
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
}

// ---- Task handlers ----
function handleAddTask(task: AppTaskModel) {
    addTask(task)
}

function handleUpdateTask(index: number, field: string, value: unknown) {
    writeTask(index, field as any, value)
}

function handleRemoveTask(index: number) {
    removeTask(index)
}

function handleUpdateHeap(size: number) {
    writeHeapSize(size)
}

function handleUpdateEventTask(partial: Record<string, unknown>) {
    writeEventTask(partial as any)
}

/* ---- Project rename ---- */
const editingProject = ref(false)
const editProjectName = ref('')
const projectNameInput = ref<HTMLInputElement | null>(null)

function startProjectRename() {
    editProjectName.value = taskModel.project.name
    editingProject.value = true
    /* Focus after Vue renders the input */
    setTimeout(() => { projectNameInput.value?.focus(); projectNameInput.value?.select() }, 50)
}

function commitProjectRename() {
    editingProject.value = false
    const name = editProjectName.value.trim()
    if (name && name !== taskModel.project.name) {
        writeProject({ name })
    }
}

// ---- Bind handlers ----
function handleAddInterrupt(binding: { pin: string; task: string; event: string }) {
    addInterrupt(binding)
}

function handleRemoveInterrupt(index: number) {
    removeInterrupt(index)
}

function handleAddPeripheralAssign(binding: { peripheral: string; task: string; role: string }) {
    addPeripheralAssign(binding)
}

function handleRemovePeripheralAssign(index: number) {
    removePeripheralAssign(index)
}

function handleAddRouting(binding: { from: string; to: string; signal: string; condition?: string }) {
    addRouting(binding)
}

function handleRemoveRouting(index: number) {
    removeRouting(index)
}

function handleUpdateRouting(index: number, field: string, value: unknown) {
    writeRouting(index, field as any, value)
}

function handleUpdateInterrupt(index: number, field: string, value: unknown) {
    writeInterrupt(index, field as any, value)
}

function handleUpdatePeripheralAssign(index: number, field: string, value: unknown) {
    writePeripheralAssign(index, field as any, value)
}

/** Update behavior (state machine) — single write path via setBehavior */
function handleUpdateBehavior(newBehavior: Record<string, unknown>) {
    setBehavior(newBehavior as any)
}

/** Pin selection for AF assignment */
function handlePinSelect(pinId: string) {
    selectedPin.value = selectedPin.value === pinId ? null : pinId
}

/** Assign a pin to a new AF function */
function handleAssignFunction(pinId: string, afFunction: string, af: number) {
    const idx = viewPins.value.findIndex(p => p.id === pinId)
    if (idx < 0) return
    writePin(idx, 'function', afFunction)
    writePin(idx, 'af', af)
    selectedPin.value = null
}

/** Update GPIO config from PinAfSelector */
function handleUpdateGpio(pinId: string, field: string, value: unknown) {
    const idx = viewPins.value.findIndex(p => p.id === pinId)
    if (idx < 0) return
    writePin(idx, field as keyof PinModel, value)
}

/** Update sleep / low-power configuration */
function handleUpdateSleep(sleep: SleepModel) {
    writeSleep(sleep)
}

function handleUpdateClock(partial: Record<string, unknown>) {
    writeClock(partial as any)
}

function handleUpdateFlashPartitions(partitions: FlashPartition[]) {
    writeFlashPartitions(partitions)
}

// ---- Luigi assistant bridge ----
/** Build a read-only workspace snapshot for Luigi (assistant reads, never writes). */
function luigiWorkspace() {
    return {
        workspace: activeWorkspace.value ? { ...activeWorkspace.value } : null,
        eda_source: edaSource.value ? { ...edaSource.value } : null,
        debug: debugSession.value ? { ...debugSession.value, ...(debugState.value || {}) } : null,
        project_memory: projectMemory.value.map(m => ({ ...m })),
        mcu: results.value ? { ...hwModel.mcu } : null,
        pins: viewPins.value.map(p => ({ id: p.id, function: p.function, label: p.label, af: p.af })),
        peripherals: viewPeripherals.value.map(p => ({ name: p.name, type: p.type, bus: p.bus })),
        tasks: viewTasks.value.map(t => ({ name: t.name, priority: t.priority, stack_size: t.stack_size })),
        event_task: taskModel.event_task ? { ...taskModel.event_task } : null,
        project: { ...taskModel.project },
        interrupts: bindModel.interrupt.map(i => ({ ...i })),
        routings: bindModel.routing.map(r => ({ ...r })),
        peripheral_assign: bindModel.peripheral_assign.map(p => ({ ...p })),
        clock: hwModel.clock ? JSON.parse(JSON.stringify(hwModel.clock)) : null,
        flash_partitions: hwModel.flash_partitions.map(p => ({ ...p })),
        behavior: taskModel.behavior ? JSON.parse(JSON.stringify(taskModel.behavior)) : null,
        validation_issues: validationResult.value.issues.map(i => ({
            severity: i.severity,
            message: i.message,
            pins: i.pins,
        })),
        has_yaml: !!hardwareYamlRef.value,
        yaml_layers: {
            hardware: hardwareYamlRef.value,
            task: taskYamlRef.value,
            components: componentsYamlRef.value,
            bind: bindYamlRef.value,
            params: paramsYamlRef.value,
            pubsub: pubsubYamlRef.value,
        },
    }
}

// ---- Configuration snapshots (undo stack for Luigi apply_config edits) ----
interface ConfigSnapshot {
    id: string
    at: string
    /** Previous text of the layers touched by that edit. */
    layers: Record<string, string>
}
const configSnapshots: ConfigSnapshot[] = []
let configSnapshotSeq = 0

function captureAffectedLayers(layers: Record<string, string>): Record<string, string> {
    const prev: Record<string, string> = {}
    const refs: Record<string, string> = {
        hardware: hardwareYamlRef.value,
        task: taskYamlRef.value,
        components: componentsYamlRef.value,
        bind: bindYamlRef.value,
        params: paramsYamlRef.value,
        pubsub: pubsubYamlRef.value,
    }
    for (const name of Object.keys(layers)) {
        if (name in refs) prev[name] = refs[name]
    }
    return prev
}

function validationNoteSuffix(): string {
    const errors = validationResult.value.issues.filter(i => i.severity === 'error').length
    const warns = validationResult.value.issues.filter(i => i.severity === 'warning').length
    if (errors) return `；仍有 ${errors} 个校验错误、${warns} 个警告，请检查引脚/绑定。`
    return `（${warns} 个警告）。`
}

/** Luigi-proposed edit: apply YAML layers after confirmation and report validation state. */
async function luigiApplyConfig(
    layers: Record<string, string>,
): Promise<{ note: string; snapshotId: string }> {
    const names = Object.keys(layers)
    if (!names.length) throw new Error('没有可应用的配置层')
    const prev = captureAffectedLayers(layers)
    const snapshotId = `cfg-${++configSnapshotSeq}`
    configSnapshots.push({ id: snapshotId, at: new Date().toISOString(), layers: prev })
    if (configSnapshots.length > 10) configSnapshots.shift()
    applyWorkspaceLayers(layers)
    await nextTick()
    const applied = names.map(n => `${n}.yaml`).join(' / ')
    return {
        note: `已应用 ${applied} 并重载模型${validationNoteSuffix()}`,
        snapshotId,
    }
}

/** Undo the most recent luigiApplyConfig edit by its card snapshot id. */
async function luigiUndoConfig(snapshotId: string): Promise<string> {
    const idx = configSnapshots.findIndex(s => s.id === snapshotId)
    if (idx < 0) throw new Error('该配置没有可用的撤销快照（可能已撤销或工作区已重新解析）')
    if (idx !== configSnapshots.length - 1) {
        throw new Error('该次配置之后还有新的配置改动，请先撤销更新的配置')
    }
    const snap = configSnapshots.pop() as ConfigSnapshot
    applyWorkspaceLayers(snap.layers)
    await nextTick()
    const restored = Object.keys(snap.layers).map(n => `${n}.yaml`).join(' / ')
    return `已撤销该次配置，恢复 ${restored}${validationNoteSuffix()}`
}

/** Luigi-proposed action: generate firmware (runs only after user confirms the card). */
async function luigiGenerate() {
    await handleGenerate()
}

/** Luigi-proposed action: download hardware.yaml (runs only after user confirms the card). */
function luigiDownloadYaml() {
    downloadYaml()
}

/** Luigi-proposed action: compile project (runs only after user confirms the card).
 *  Uses the async /api/build pipeline: submit → poll → report compile_check. */
async function luigiCompile() {
    if (!hardwareYamlRef.value) throw new Error('工作区为空，请先上传网表')
    const { request_id } = await submitBuild(
        hardwareYamlRef.value, taskYamlRef.value, componentsYamlRef.value,
        bindYamlRef.value, paramsYamlRef.value, pubsubYamlRef.value,
    )
    // Poll until terminal state (max ~3 min, matching backend GEN_TIMEOUT + queue)
    const deadline = Date.now() + 180_000
    while (Date.now() < deadline) {
        await new Promise(r => setTimeout(r, 2000))
        const st = await getBuildStatus(request_id)
        if (st.status === 'succeeded') {
            if (st.compile_check === 'failed') {
                const first = st.issues[0]?.message || '未知编译错误'
                throw new Error(`编译失败：${first}`)
            }
            if (st.compile_check === 'skipped') {
                throw new Error('编译检查被跳过：本机缺少 ARM 工具链（arm-none-eabi-gcc / cmake / ninja）')
            }
            lastBuildRequestId.value = request_id  // remember for flash
            return // success — confirmation card shows "编译完成"
        }
        if (st.status === 'failed' || st.status === 'cancelled') {
            const first = st.issues[0]?.message || `构建${st.status === 'failed' ? '失败' : '被取消'}`
            throw new Error(first)
        }
    }
    throw new Error('编译超时（>3 分钟），请查看后端日志')
}

/** Luigi-proposed action: flash firmware (runs only after user confirms the card).
 *  Two-step safety: dry-run plan → confirm card → write with readback verify.
 *  The last successful build's first .bin artifact is flashed. */
async function luigiFlash() {
    if (!lastBuildRequestId.value) {
        throw new Error('没有可烧录的构建产物：请先通过 Luigi 执行一次「编译项目」')
    }
    // Find a flashable .bin artifact from the last build
    const st = await getBuildStatus(lastBuildRequestId.value)
    const bin = st.artifact_manifest.find(a => a.name.endsWith('.bin'))
    if (!bin) {
        throw new Error('上次构建没有 .bin 产物，无法烧录（可烧录镜像仅支持 manifest 中的 .bin）')
    }
    // Dry-run plan first: validates image integrity, resolves address
    const plan = await flashPlan(lastBuildRequestId.value, bin.name)
    // Execute (backend enforces confirm=true + sector erase + readback)
    const result = await flashWrite(lastBuildRequestId.value, bin.name, plan.slot)
    if (result.ok === false) {
        const err = result.error as { message?: string } | undefined
        throw new Error(err?.message || '烧录回读校验失败')
    }
    if (result.already_identical) {
        throw new Error(`目标板内容与 ${bin.name} 完全一致，无需重复烧录`)
    }
}

/** Luigi-proposed debug tools. All are gated by the confirmation card in LuigiPanel. */
async function luigiDebugStart(target: string, firmwarePath?: string) {
    const created = await debugStart(target, firmwarePath)
    debugSession.value = created
    showDebugPanel.value = true
    try {
        debugState.value = await debugStatus(created.session_id)
    } catch {
        debugState.value = null
    }
    return `${created.message}（会话 ${created.session_id}）`
}

async function luigiDebugBreakpoint(
    operation: 'add' | 'remove',
    address: string,
    condition?: string,
    breakpointId?: string,
) {
    if (!debugSession.value) throw new Error('没有调试会话：请先通过 Luigi 启动会话')
    const id = debugSession.value.session_id
    if (operation === 'add') {
        if (!address) throw new Error('断点地址或符号缺失')
        await debugAddBreakpoint(id, address, condition)
        debugState.value = await debugStatus(id)
        return `已在 ${address} 设置断点${condition ? `（条件：${condition}）` : ''}`
    }
    if (!breakpointId) throw new Error('删除断点缺少 breakpoint_id')
    await debugRemoveBreakpoint(id, breakpointId)
    debugState.value = await debugStatus(id)
    return `已删除断点 ${breakpointId}`
}

async function luigiDebugControl(action: 'continue' | 'interrupt' | 'stop') {
    if (!debugSession.value) throw new Error('没有调试会话：请先通过 Luigi 启动会话')
    await debugControl(debugSession.value.session_id, action)
    if (action === 'stop') {
        debugSession.value = null
        debugState.value = null
        return '调试会话已停止'
    }
    debugState.value = await debugStatus(debugSession.value.session_id)
    return action === 'continue' ? '目标已继续运行' : '目标已暂停'
}

async function luigiRememberFact(content: string, kind: ProjectMemoryEntry['kind']) {
    if (!activeWorkspace.value) throw new Error('没有激活工作区，无法保存项目记忆')
    const entry = await addProjectMemory(activeWorkspace.value.id, content, kind)
    await loadProjectMemory()
    return `已保存到「${activeWorkspace.value.name}」项目记忆（${entry.kind}）`
}
</script>

<template>
    <div class="app-shell">
        <!-- Header -->
        <header class="header">
            <h1>HW2C Studio</h1>
            <span class="badge">BETA</span>
            <span class="header-spacer"></span>
            <!-- Firmware project view button -->
            <button
                class="project-btn"
                :class="{ active: activeView === 'project' }"
                :title="activeView === 'project' ? '返回配置工作区' : '固件工程：查看源码、配置编译选项、导出'"
                @click="activeView === 'project' ? openConfigView() : openProjectView()"
            >
                📦 工程<span v-if="projectBlob" class="project-dot" title="已有生成的工程" aria-label="已有生成的工程"></span>
            </button>
            <!-- Debug button -->
            <button ref="debugBtnRef" class="debug-btn" @click="toggleDebugPanel" title="在线调试（需 HW2C_ENABLE_FLASH=1）">
                🐛 Debug
            </button>
            <!-- Workspace button -->
            <button
                class="marketplace-btn workspace-btn"
                @click="toggleWorkspace"
                :title="activeWorkspace ? '工作区与 Git 版本：' + activeWorkspace.name : '工作区与 Git 版本'"
            >
                🗂 工作区
            </button>
            <!-- Marketplace button -->
            <button class="marketplace-btn" @click="toggleMarketplace" title="Plugin Marketplace">
                📦 Plugins
            </button>
            <!-- Engine status badge -->
            <span
                v-if="engineHealth"
                class="engine-badge"
                :class="{ 'engine-ok': engineHealth.ok, 'engine-missing': !engineHealth.ok }"
                @click="toggleEngineGuide"
                :title="engineHealth.ok ? 'Engine ready' : 'Engine missing: ' + engineHealth.missing.join(', ')"
            >
                <span class="engine-dot"></span>
                {{ engineHealth.ok ? 'Engine Ready' : 'Engine Missing' }}
            </span>
            <!-- Primary action: generate firmware -->
            <button
                class="header-gen-btn"
                :disabled="generating || !hardwareYamlRef"
                @click="handleGenerate"
                title="Generate Firmware (Ctrl+G)"
            >
                <span v-if="generating" class="spinner"></span>
                {{ generating ? 'Generating...' : 'Generate' }}
            </button>
            <span class="shortcuts-hint">Ctrl+S YAML &middot; Ctrl+G Generate</span>
        </header>

        <!-- Persistent project hint (only on config view) -->
        <div v-if="projectBlob && activeView === 'config'" class="project-resume-bar">
            <span class="project-resume-dot" aria-hidden="true"></span>
            <span>固件工程已保留，可随时返回查看源码、配置编译选项或导出。</span>
            <button type="button" @click="openProjectView">返回工程 →</button>
        </div>

        <!-- Generation error toast (visible from any tab) -->
        <div v-if="genError" class="gen-error gen-error-toast" role="alert">
            <span class="gen-error-text">{{ genError }}</span>
            <button class="gen-error-close" type="button" title="关闭" @click="genError = ''">&times;</button>
        </div>

        <!-- Marketplace panel -->
        <div v-if="showMarketplace" class="marketplace-overlay" @click.self="toggleMarketplace">
            <MarketplacePanel @load-plugin="handleLoadPlugin" />
        </div>

        <!-- Workspace panel -->
        <div v-if="showWorkspace" class="workspace-overlay" @click.self="showWorkspace = false">
            <WorkspacePanel
                :layers="getCurrentLayers"
                @close="showWorkspace = false"
                @changed="onWorkspaceChanged"
            />
        </div>

        <!-- Debug panel -->
        <div v-show="showDebugPanel" class="debug-overlay" @click.self="closeDebugPanel">
            <div class="debug-panel-content">
                <DebugConsole
                    :open="showDebugPanel"
                    :external-session="debugSession"
                    @close="closeDebugPanel"
                    @session-change="(s) => debugSession = s"
                    @status-change="(s) => debugState = s"
                />
            </div>
        </div>

        <!-- Engine guide card -->
        <div v-if="showEngineGuide && engineHealth && !engineHealth.ok" class="engine-guide-card">
            <div class="guide-header">
                <h3>Engine Setup Required</h3>
                <button class="guide-close" @click="showEngineGuide = false">&times;</button>
            </div>
            <p class="guide-desc">HW2C Studio requires the hw2c engine and toolchain to generate firmware.</p>
            <div class="guide-missing">
                <strong>Missing:</strong> {{ engineHealth.missing.join(', ') }}
            </div>
            <div class="guide-commands">
                <h4>Installation Commands:</h4>
                <pre><code>git clone https://github.com/jinliangliu/hw2c.git
cd hw2c && pip install -e .</code></pre>
                <p class="guide-note">
                    <a :href="engineHealth.install_guide.hw2c.url" target="_blank">hw2c repository</a> ·
                    <a :href="engineHealth.install_guide.toolchain['arm-none-eabi'].url" target="_blank">ARM GCC</a> ·
                    <a :href="engineHealth.install_guide.toolchain.cmake.url" target="_blank">CMake</a> ·
                    <a :href="engineHealth.install_guide.toolchain.ninja.url" target="_blank">Ninja</a>
                </p>
            </div>
        </div>

        <!-- Main: config workspace OR firmware project view -->
        <main class="main">
          <template v-if="activeView === 'config'">
            <!-- LEFT: upload + MCU + topology + peripherals -->
            <aside class="col-left">
                <FileUpload
                    :results="results"
                    :loading="loading"
                    @parse="handleParse"
                />

                <div v-if="error" class="panel error-box">{{ error }}</div>

                <!-- MCU card -->
                <div v-if="hwModel.mcu.part" class="panel mcu-card">
                    <div class="panel-title">MCU</div>
                    <div class="mcu-chip" @click="openDatasheet">
                        <code>{{ hwModel.mcu.part }}</code>
                        <span class="datasheet-icon" title="View Datasheet">&#128196;</span>
                        <span class="tag tag-mcu">{{ hwModel.mcu.core_clock_mhz }} MHz</span>
                    </div>
                    <div v-if="hwModel.mcu.core" class="mcu-core-info">
                        Core: <strong>{{ hwModel.mcu.core }}</strong>
                    </div>
                    <div class="mcu-resources">
                        <div class="mcu-res">
                            <span class="mcu-res-icon">&#9641;</span>
                            <span>Flash: <strong>{{ hwModel.mcu.flash_kb }}</strong> KB</span>
                            <span v-if="hwModel.mcu.dual_bank" class="tag tag-bank">Dual Bank</span>
                        </div>
                        <div class="mcu-res">
                            <span class="mcu-res-icon">&#9731;</span>
                            <span>RAM: <strong>{{ hwModel.mcu.ram_kb }}</strong> KB</span>
                        </div>
                    </div>
                </div>

                <!-- Project info -->
                <div v-if="results?.project" class="panel project-card">
                    <div class="panel-title">Project</div>
                    <div class="project-name" v-if="editingProject" @click.stop>
                        <input
                            ref="projectNameInput"
                            v-model="editProjectName"
                            class="project-name-input"
                            @keyup.enter="commitProjectRename"
                            @keyup.escape="editingProject = false"
                            @blur="commitProjectRename"
                        />
                    </div>
                    <div
                        v-else
                        class="project-name project-name-editable"
                        @click="startProjectRename"
                        title="Click to rename"
                    >{{ taskModel.project.name }}</div>
                    <div class="project-ver">v{{ taskModel.project.version }}</div>
                </div>

                <!-- Topology graph -->
                <TopologyGraph
                    v-if="results?.connections.length"
                    :connections="results.connections"
                    :peripherals="viewPeripherals"
                />

                <!-- Sleep / low-power -->
                <SleepConfig
                    v-if="results"
                    :sleep="hwModel.sleep"
                    @update-sleep="handleUpdateSleep"
                />

                <!-- Peripheral config -->
                <PeripheralConfig
                    v-if="selectedPeripheral"
                    :peripheral="selectedPeripheral"
                    :pins="viewPins"
                    :index="selectedPeriIdx"
                    @update-peripheral="handlePeripheralUpdate"
                    @update-pin="(idx, field, val) => writePin(idx, field as keyof PinModel, val)"
                />

                <!-- Bus hints -->
                <div v-if="results?.annotations.bus_hints.length" class="panel">
                    <div class="panel-title">Bus Hints</div>
                    <div class="hint-chips">
                        <span
                            v-for="hint in results.annotations.bus_hints"
                            :key="hint.bus_name"
                            class="chip"
                        >
                            <span class="tag tag-spi" v-if="hint.bus_type === 'SPI'">SPI</span>
                            <span class="tag tag-i2c" v-else-if="hint.bus_type === 'I2C'">I2C</span>
                            <span class="tag tag-uart" v-else>{{ hint.bus_type }}</span>
                            {{ hint.bus_name }}
                        </span>
                    </div>
                </div>
            </aside>

            <!-- CENTER + RIGHT: tabbed content area -->
            <section class="col-tabs" v-if="results">
                <!-- Tab bar -->
                <nav class="tab-bar">
                    <button
                        :class="['tab-btn', { active: activeTab === 'chip' }]"
                        @click="activeTab = 'chip'"
                    >Chip</button>
                    <button
                        v-if="results.schematic"
                        :class="['tab-btn', { active: activeTab === 'schematic' }]"
                        @click="activeTab = 'schematic'"
                    >Schematic</button>
                    <button
                        :class="['tab-btn', { active: activeTab === 'clock' }]"
                        @click="activeTab = 'clock'"
                        :disabled="!results"
                    >Clock</button>
                    <button
                        :class="['tab-btn', { active: activeTab === 'bank' }]"
                        @click="activeTab = 'bank'"
                        :disabled="!results"
                    >Bank</button>
                    <button
                        :class="['tab-btn', { active: activeTab === 'tasks' }]"
                        @click="activeTab = 'tasks'"
                    >
                        Tasks
                        <span class="tab-count" v-if="viewTasks.length">{{ viewTasks.length }}</span>
                    </button>
                    <button
                        :class="['tab-btn', { active: activeTab === 'bind' }]"
                        @click="activeTab = 'bind'"
                    >
                        Bind
                        <span class="tab-count" v-if="bindModel.interrupt.length || bindModel.routing.length">
                            {{ bindModel.interrupt.length + bindModel.routing.length }}
                        </span>
                    </button>
                    <button
                        :class="['tab-btn', { active: activeTab === 'behavior' }]"
                        @click="activeTab = 'behavior'"
                    >
                        Behavior
                        <span class="tab-count" v-if="taskModel.behavior?.states?.length">
                            {{ taskModel.behavior.states.length }}
                        </span>
                    </button>
                    <button
                        :class="['tab-btn', { active: activeTab === 'yaml' }]"
                        @click="activeTab = 'yaml'"
                    >YAML</button>
                </nav>

                <!-- Tab: Hardware -->
                <div v-show="activeTab === 'chip'" class="tab-content">
                    <!-- Validation badge -->
                    <div v-if="validationBadge.errors || validationBadge.warnings" class="validation-bar">
                        <span v-if="validationBadge.errors" class="val-badge val-error">
                            {{ validationBadge.errors }} pin conflict(s)
                        </span>
                        <span v-if="validationBadge.warnings" class="val-badge val-warn">
                            {{ validationBadge.warnings }} warning(s)
                        </span>
                    </div>

                    <PinChip
                        :pins="viewPins"
                        :conflicts="conflictPins"
                        :warnings="warningPins"
                        @select-pin="handlePinSelect"
                    />
                    <PeripheralList
                        v-if="viewPeripherals.length"
                        :peripherals="viewPeripherals"
                        :pins="viewPins"
                        :selected-index="selectedPeriIdx"
                        @select="handleSelectPeripheral"
                        @remove="handleRemovePeripheral"
                    />
                </div>

                <!-- Tab: Schematic preview (EasyEDA Pro .epro2 only) -->
                <div v-show="activeTab === 'schematic'" class="tab-content">
                    <SchematicPreview
                        v-if="results.schematic"
                        :scene="results.schematic"
                    />
                </div>

                <!-- Tab: Clock -->
                <div v-show="activeTab === 'clock'" class="tab-content">
                    <ClockTree
                        :clock="hwModel.clock"
                        @update-clock="handleUpdateClock"
                    />
                </div>

                <!-- Tab: Bank -->
                <div v-show="activeTab === 'bank'" class="tab-content">
                    <BankPartition
                        :flash-kb="hwModel.mcu.flash_kb"
                        :dual-bank="hwModel.mcu.dual_bank"
                        :partitions="hwModel.flash_partitions"
                        @update-partitions="handleUpdateFlashPartitions"
                    />
                </div>

                <!-- Tab: Tasks -->
                <div v-show="activeTab === 'tasks'" class="tab-content">
                    <TaskAllocator
                        :tasks="viewTasks"
                        :pins="viewPins"
                        :peripheral-names="peripheralNames"
                        :heap-size="taskModel.project.heap_size"
                        :event-task="taskModel.event_task"
                        @add-task="handleAddTask"
                        @remove-task="handleRemoveTask"
                        @update-task="handleUpdateTask"
                        @update-heap="handleUpdateHeap"
                        @update-event-task="handleUpdateEventTask"
                    />
                </div>

                <!-- Tab: Bind -->
                <div v-show="activeTab === 'bind'" class="tab-content">
                    <BindGraph
                        :exti-pins="extiPins"
                        :peripherals="viewPeripherals.map(p => ({ name: p.name, type: p.type }))"
                        :tasks="viewTasks"
                        :bind-interrupt="bindModel.interrupt"
                        :bind-peripheral-assign="bindModel.peripheral_assign"
                        :bind-routing="bindModel.routing"
                        :has-rtc="hasRtc"
                        @add-interrupt="handleAddInterrupt"
                        @remove-interrupt="handleRemoveInterrupt"
                        @add-peripheral-assign="handleAddPeripheralAssign"
                        @remove-peripheral-assign="handleRemovePeripheralAssign"
                        @add-routing="handleAddRouting"
                        @remove-routing="handleRemoveRouting"
                        @update-routing="handleUpdateRouting"
                        @update-interrupt="handleUpdateInterrupt"
                        @update-peripheral-assign="handleUpdatePeripheralAssign"
                    />
                </div>

                <!-- Tab: Behavior -->
                <div v-show="activeTab === 'behavior'" class="tab-content">
                    <StateMachineEditor
                        :behavior="taskModel.behavior"
                        @update-behavior="handleUpdateBehavior"
                    />
                </div>

                <!-- Tab: YAML -->
                <div v-show="activeTab === 'yaml'" class="tab-content tab-yaml">
                    <!-- Directory + single-editor YAML workspace -->
                    <YamlWorkspace
                        :layers="yamlLayers"
                        :can-download="!!hardwareYamlRef"
                        @update:layer="updateYamlLayer"
                        @download-yaml="downloadYaml"
                    />
                </div>
            </section>

            <!-- Pin AF Selector Popup -->
            <PinAfSelector
                v-if="selectedPin"
                :pin-id="selectedPin"
                :pins="viewPins"
                :conflicts="conflictPins"
                @assign-function="handleAssignFunction"
                @update-gpio="handleUpdateGpio"
                @close="selectedPin = null"
            />

            <!-- Empty state -->
            <div class="empty-state" v-if="!results && !loading">
                <div class="empty-state-inner">
                    <h2>Welcome to HW2C Studio</h2>
                    <p>Drop your EasyEDA Pro netlist (<code>.enet</code>) and BOM (<code>.csv</code>)</p>
                    <p class="dim">Parse &rarr; Hardware &rarr; Tasks &rarr; Bind &rarr; Generate</p>
                </div>
            </div>

            <!-- Loading overlay -->
            <div v-if="loading" class="loading-overlay">
                <div class="loading-card">
                    <span class="spinner spinner-lg"></span>
                    <p>Parsing netlist...</p>
                </div>
            </div>
          </template>

          <!-- Firmware project view: persistent, managed across tab switches -->
          <section v-show="activeView === 'project'" class="project-view">
            <FirmwareProjectEditor
                :blob="projectBlob"
                :project-name="taskModel.project.name || 'firmware'"
                :mcu="results?.mcu?.part || ''"
                :active="activeView === 'project'"
                @regenerate="handleGenerate"
                @back="openConfigView"
            />
          </section>
        </main>

        <!-- Datasheet PDF viewer -->
        <PdfViewer
            v-if="showDatasheet"
            :part="hwModel.mcu.part"
            :datasheet-url="dsUrls.datasheet_url"
            :reference-manual-url="dsUrls.reference_manual_url"
            @close="showDatasheet = false"
        />

        <!-- Luigi: built-in assistant (floating robot + drawer) -->
        <LuigiPanel
            :workspace="luigiWorkspace"
            :on-generate="luigiGenerate"
            :on-download-yaml="luigiDownloadYaml"
            :on-compile="luigiCompile"
            :on-flash="luigiFlash"
            :on-import-url="luigiImportUrl"
            :on-apply-config="luigiApplyConfig"
            :on-undo-config="luigiUndoConfig"
            :on-debug-start="luigiDebugStart"
            :on-debug-breakpoint="luigiDebugBreakpoint"
            :on-debug-control="luigiDebugControl"
            :on-remember-fact="luigiRememberFact"
        />
    </div>
</template>

<style scoped>
.app-shell { display: flex; flex-direction: column; min-height: 100vh; }
.header-spacer { flex: 1; }

/* ---- Engine status badge ---- */
.engine-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.25rem 0.6rem;
    border-radius: 12px;
    font-size: 0.75rem;
    font-weight: 500;
    cursor: pointer;
    transition: all 0.2s;
}
.engine-badge.engine-ok {
    background: rgba(16, 185, 129, 0.15);
    color: var(--green);
    border: 1px solid rgba(16, 185, 129, 0.3);
}
.engine-badge.engine-missing {
    background: rgba(239, 68, 68, 0.15);
    color: #ef4444;
    border: 1px solid rgba(239, 68, 68, 0.3);
}
.engine-badge:hover {
    transform: scale(1.05);
}
.engine-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: currentColor;
    animation: pulse 2s infinite;
}
@keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.5; }
}

/* ---- Engine guide card ---- */
.engine-guide-card {
    position: fixed;
    top: 60px;
    right: 1rem;
    width: 420px;
    max-height: 80vh;
    overflow-y: auto;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 8px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.3);
    z-index: 1000;
    padding: 1rem;
}
.guide-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.75rem;
}
.guide-header h3 {
    margin: 0;
    font-size: 1rem;
    color: var(--text);
}
.guide-close {
    background: none;
    border: none;
    font-size: 1.5rem;
    color: var(--text-dim);
    cursor: pointer;
    padding: 0;
    line-height: 1;
}
.guide-close:hover {
    color: var(--text);
}
.guide-desc {
    font-size: 0.85rem;
    color: var(--text-dim);
    margin: 0 0 0.75rem 0;
}
.guide-missing {
    background: rgba(239, 68, 68, 0.1);
    border: 1px solid rgba(239, 68, 68, 0.3);
    border-radius: 4px;
    padding: 0.5rem;
    margin-bottom: 0.75rem;
    font-size: 0.8rem;
    color: #ef4444;
}
.guide-commands h4 {
    margin: 0 0 0.5rem 0;
    font-size: 0.85rem;
    color: var(--text);
}
.guide-commands pre {
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.75rem;
    overflow-x: auto;
    margin: 0 0 0.75rem 0;
}
.guide-commands code {
    font-family: 'Consolas', 'Monaco', monospace;
    font-size: 0.75rem;
    color: var(--text);
}
.guide-note {
    font-size: 0.75rem;
    color: var(--text-dim);
    margin: 0;
}
.guide-note a {
    color: var(--accent);
    text-decoration: none;
}
.guide-note a:hover {
    text-decoration: underline;
}

/* ---- Marketplace button ---- */
.marketplace-btn {
    padding: 0.3rem 0.8rem;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text);
    cursor: pointer;
    font-size: 0.8rem;
    transition: all 0.2s;
    margin-right: 0.5rem;
}
.marketplace-btn:hover {
    background: var(--bg-hover);
    border-color: var(--accent);
}

/* ---- Firmware project view button ---- */
.project-btn {
    position: relative;
    padding: 0.3rem 0.8rem;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text);
    font-size: 0.8rem;
    margin-right: 0.5rem;
    cursor: pointer;
    transition: all 0.2s;
}
.project-btn:hover { background: var(--bg-hover); border-color: var(--text-dim); }
/* Active state: clear tint + bold label + underline, keeping Generate as the
   only solid blue CTA. */
.project-btn.active {
    background: rgba(59, 130, 246, .22);
    border-color: var(--accent); color: var(--accent);
    font-weight: 700;
    box-shadow: inset 0 -3px 0 var(--accent);
}
.project-dot {
    position: absolute; top: 3px; right: 4px;
    width: 6px; height: 6px; border-radius: 50%; background: var(--green);
    border: 1px solid var(--bg-input);
}

/* ---- Persistent project hint ---- */
.project-resume-bar {
    display: flex; align-items: center; gap: 0.6rem;
    padding: 0.45rem 1.5rem; font-size: 0.82rem;
    background: rgba(59, 130, 246, .1);
    border-bottom: 1px solid rgba(59, 130, 246, .3);
    color: var(--text-dim);
}
.project-resume-bar span:nth-child(2) { flex: 1; }
.project-resume-dot {
    width: 7px; height: 7px; border-radius: 50%; background: var(--green); flex-shrink: 0;
}
.project-resume-bar button {
    font: inherit; font-size: 0.8rem; cursor: pointer;
    background: transparent; border: 1px solid var(--accent);
    color: var(--accent); border-radius: 5px; padding: 0.25rem 0.7rem;
}
.project-resume-bar button:hover { background: rgba(59, 130, 246, .15); }
.project-resume-bar button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

/* ---- Debug button (placeholder) ---- */
.debug-btn {
    padding: 0.3rem 0.8rem;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text-dim);
    font-size: 0.8rem;
    margin-right: 0.5rem;
    cursor: not-allowed;
    opacity: 0.5;
}

/* ---- Marketplace overlay ---- */
.marketplace-overlay {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    background: rgba(0, 0, 0, 0.5);
    z-index: 1500;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 2rem;
    overflow-y: auto;
}

/* ---- Workspace overlay ---- */
.workspace-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.55);
    z-index: 1600;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 2rem;
    overflow-y: auto;
}

.marketplace-overlay > * {
    background: var(--bg-card);
    border-radius: 8px;
    max-width: 1200px;
    width: 100%;
    max-height: 90vh;
    overflow-y: auto;
}

/* ---- Debug overlay ---- */
.debug-overlay {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    bottom: 0;
    background: rgba(0, 0, 0, 0.7);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 2000;
    padding: 2rem;
}

.debug-panel-content {
    background: var(--bg-card);
    border-radius: 8px;
    max-width: 900px;
    width: 100%;
    max-height: 88vh;
    overflow: hidden;
}

.debug-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 1rem;
    border-bottom: 1px solid var(--border);
}

.debug-header h2 {
    margin: 0;
    font-size: 1.25rem;
}

.debug-body {
    padding: 1.5rem;
    line-height: 1.6;
}

.debug-hint {
    font-size: 0.85rem;
    color: var(--text-dim);
    margin: 0.5rem 0;
}

.debug-hint code {
    background: var(--bg-input);
    padding: 0.2rem 0.4rem;
    border-radius: 3px;
    font-family: 'Consolas', 'Monaco', monospace;
    font-size: 0.8rem;
}

/* ---- MCU chip clickable ---- */
.mcu-chip {
    cursor: pointer;
    position: relative;
}
.mcu-chip:hover {
    opacity: 0.85;
}
.mcu-chip:hover .datasheet-icon {
    opacity: 1;
}
.datasheet-icon {
    font-size: 0.85rem;
    margin-left: 0.15rem;
    opacity: 0.4;
    transition: opacity 0.15s;
    vertical-align: middle;
}
.shortcuts-hint {
    font-size: 0.65rem;
    color: var(--text-dim);
    padding: 2px 8px;
    background: var(--bg-input);
    border-radius: 4px;
}

.main {
    flex: 1;
    display: grid;
    grid-template-columns: 280px 1fr;
    gap: 1rem;
    padding: 1rem;
}

.main:has(.empty-state) {
    grid-template-columns: 1fr;
    place-items: center;
}

/* Firmware project view spans the full main area. */
.project-view {
    grid-column: 1 / -1;
    min-width: 0;
    min-height: 0;
    height: 100%;
    display: flex;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    overflow: hidden;
}

.main:has(.loading-overlay) {
    position: relative;
}

.col-left   { display: flex; flex-direction: column; gap: 1rem; }
.col-tabs  { display: flex; flex-direction: column; gap: 0; overflow: hidden; min-width: 0; }

/* ---- Tab bar ---- */
.tab-bar {
    display: flex;
    gap: 0;
    border-bottom: 1px solid var(--border);
    margin-bottom: 0;
}
.tab-btn {
    padding: 0.5rem 1rem;
    border: none;
    border-bottom: 2px solid transparent;
    background: transparent;
    color: var(--text-dim);
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.15s;
    display: flex;
    align-items: center;
    gap: 0.35rem;
}
.tab-btn:hover { color: var(--text); }
.tab-btn.active {
    color: var(--accent);
    border-bottom-color: var(--accent);
}
.tab-count {
    font-size: 0.6rem;
    background: var(--accent);
    color: #fff;
    border-radius: 99px;
    padding: 0 5px;
    line-height: 1.4;
}

/* ---- Tab content ---- */
.tab-content {
    flex: 1;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 1rem;
    padding: 1rem 0 0 0;
}

/* Validation bar */
.validation-bar {
    display: flex;
    gap: 0.5rem;
    flex-wrap: wrap;
}
.val-badge {
    font-size: 0.65rem;
    font-weight: 700;
    padding: 3px 10px;
    border-radius: 99px;
}
.val-error {
    background: rgba(239,68,68,0.15);
    color: #f87171;
    border: 1px solid rgba(239,68,68,0.4);
}
.val-warn {
    background: rgba(245,158,11,0.12);
    color: #fbbf24;
    border: 1px solid rgba(245,158,11,0.35);
}
.tab-yaml {
    padding-top: 0.5rem;
    overflow: hidden;
}

/* Header primary action: Generate */
.header-gen-btn {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.32rem 0.85rem;
    border: 1px solid var(--accent);
    border-radius: 6px;
    background: var(--accent);
    color: #fff;
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.15s, opacity 0.15s;
}
.header-gen-btn:hover:not(:disabled) { background: var(--accent-hover); }
.header-gen-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.header-gen-btn .spinner {
    width: 12px;
    height: 12px;
    border-width: 2px;
}

.gen-error {
    color: var(--red); font-size: 0.75rem;
    background: rgba(26, 31, 46, 0.96);
    border: 1px solid var(--red); border-radius: var(--radius);
}
.gen-error-toast {
    position: fixed;
    top: 58px;
    right: 1rem;
    z-index: 1300;
    max-width: 460px;
    display: flex;
    align-items: flex-start;
    gap: 0.5rem;
    padding: 0.55rem 0.75rem;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.4);
}
.gen-error-text {
    flex: 1;
    line-height: 1.45;
    word-break: break-word;
}
.gen-error-close {
    border: none;
    background: none;
    color: inherit;
    font-size: 1rem;
    line-height: 1;
    padding: 0 2px;
    cursor: pointer;
    opacity: 0.75;
}
.gen-error-close:hover { opacity: 1; }

/* Six-pane YAML layout */
.yaml-multi-pane {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    grid-auto-rows: minmax(180px, 1fr);
    gap: 0.5rem;
    flex: 1;
    min-height: 0;
}
.yaml-pane {
    display: flex;
    flex-direction: column;
    min-width: 0;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    overflow: hidden;
}
.yaml-pane-title {
    font-size: 0.7rem;
    font-weight: 700;
    color: var(--text-dim);
    padding: 4px 8px;
    background: var(--bg-input);
    border-bottom: 1px solid var(--border);
    font-family: monospace;
}

.error-box { color: var(--red); font-size: 0.8rem; border-color: var(--red); }

.mcu-card { text-align: center; }
.mcu-chip { display: flex; align-items: center; justify-content: center; gap: 0.5rem; margin-bottom: 0.4rem; }
.mcu-chip code { font-size: 0.95rem; font-weight: 700; }
.mcu-core-info {
    font-size: 0.7rem;
    color: var(--text-dim);
    margin-bottom: 0.4rem;
}
.mcu-core-info strong { color: var(--accent); }
.mcu-resources { display: flex; flex-direction: column; gap: 0.3rem; }
.mcu-res { display: flex; align-items: center; gap: 0.4rem; font-size: 0.75rem; color: var(--text-dim); }
.mcu-res-icon { font-size: 0.65rem; color: var(--blue); }
.mcu-res strong { color: var(--text); }

.project-card { text-align: center; }
.project-name { font-size: 1rem; font-weight: 700; }
.project-name-editable { cursor: pointer; transition: color 0.15s; }
.project-name-editable:hover { color: var(--accent); }
.project-name-input {
    font-size: 1rem; font-weight: 700; text-align: center;
    background: var(--bg-input); color: var(--text);
    border: 1px solid var(--accent); border-radius: 4px;
    padding: 2px 8px; width: 100%; outline: none;
    font-family: inherit;
}
.project-ver { font-size: 0.7rem; color: var(--text-dim); }

.tag-mcu {
    background: var(--bg-input); color: var(--text); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 1px 6px; font-size: 0.65rem; font-weight: 600;
}
.tag-bank {
    background: rgba(59,130,246,0.15); color: var(--blue); border-radius: var(--radius);
    padding: 0 4px; font-size: 0.55rem; font-weight: 600;
}

.hint-chips { display: flex; flex-wrap: wrap; gap: 0.5rem; }
.chip {
    display: inline-flex; align-items: center; gap: 0.3rem;
    padding: 3px 8px; background: var(--bg-input); border-radius: 99px; font-size: 0.75rem;
}

/* Spinner */
.spinner {
    display: inline-block;
    width: 14px; height: 14px;
    border: 2px solid rgba(255,255,255,0.3);
    border-top-color: #fff;
    border-radius: 50%;
    animation: spin 0.6s linear infinite;
    margin-right: 0.35rem;
    vertical-align: middle;
}
.spinner-lg { width: 24px; height: 24px; border-width: 3px; }
@keyframes spin { to { transform: rotate(360deg); } }

/* Loading overlay */
.loading-overlay {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    background: rgba(15,20,25,0.8);
    z-index: 10;
}
.loading-card {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.75rem;
    padding: 2rem;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
}
.loading-card p {
    font-size: 0.9rem;
    color: var(--text-dim);
}

.empty-state { display: flex; align-items: center; justify-content: center; min-height: 60vh; }
.empty-state-inner { text-align: center; color: var(--text-dim); }
.empty-state-inner h2 { font-size: 1.5rem; color: var(--text); margin-bottom: 0.5rem; }
.empty-state-inner p { margin-bottom: 0.25rem; }
.empty-state-inner code { background: var(--bg-input); padding: 1px 4px; border-radius: 3px; }
.dim { font-size: 0.8rem; }
</style>
