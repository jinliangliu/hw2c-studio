<script setup lang="ts">
/**
 * LuigiPanel — built-in assistant panel for HW2C Studio.
 *
 * Ported from the personal-agent-platform "构建助手" (Studio Assistant)
 * design: floating robot FAB with rocket-transform animation, right-side
 * drawer, inline confirmation cards, and notice cards for errors.
 *
 * Luigi is rule-driven (backend /api/assistant/chat): it reads the workspace
 * snapshot, answers configuration questions, and proposes actions
 * (generate firmware / download YAML) that require explicit confirmation.
 * Luigi never executes anything by itself.
 */
import { ref, reactive, computed, watch, nextTick, onMounted, onUnmounted } from 'vue'

// ---- Types ----
interface ProposalParams {
    url?: string
    summary?: string
    /** Layer name → full YAML text for apply_config proposals. */
    layers?: Record<string, string>
    layers_text?: string
    notes?: string
    /** True when the backend preflighted the layers with the hw2c engine. */
    engine_checked?: boolean
    /** Debug tool arguments. */
    target?: string
    firmware_path?: string
    operation?: 'add' | 'remove'
    address?: string
    condition?: string
    breakpoint_id?: string
    action?: 'continue' | 'interrupt' | 'stop'
    /** remember_project_fact arguments. */
    content?: string
    kind?: 'fact' | 'decision' | 'constraint' | 'note'
}

/** Result of applying an apply_config card; snapshotId enables undo. */
interface ApplyConfigResult {
    note: string
    snapshotId?: string
}

interface Proposal {
    action: 'generate_firmware' | 'download_yaml' | 'compile_project' | 'flash_firmware' | 'import_url' | 'apply_config' | 'debug_start' | 'debug_breakpoint' | 'debug_control' | 'remember_project_fact'
    label: string
    summary: string
    /** Action-specific arguments, e.g. { url } for import_url. */
    params?: ProposalParams
}

interface AgentStep {
    tool: string
    label: string
    status: 'ok' | 'error' | 'pending'
    summary?: string
    duration_ms?: number
}

interface AgentTask {
    id: string
    goal: string
    round: number
    max_rounds: number
    status: 'running' | 'continue' | 'awaiting_confirmation' | 'done' | 'blocked'
    steps: AgentStep[]
    next_hint?: string
}

interface UsageCallEntry {
    model?: string
    prompt_tokens?: number
    completion_tokens?: number
    total_tokens?: number
    duration_ms?: number
    cached_prompt_tokens?: number
    estimated?: boolean
    tool_calls?: boolean
}

interface TurnUsage {
    calls: number
    prompt_tokens: number
    completion_tokens: number
    total_tokens: number
    duration_ms?: number
    cached_prompt_tokens?: number
    estimated?: boolean
    entries?: UsageCallEntry[]
}

interface ContextPart {
    chars: number
    tokens: number
}

interface ContextStats {
    context_window: number
    estimated_prompt_tokens: number
    used_pct: number
    chars: number
    messages: number
    breakdown: Record<string, ContextPart>
}

interface StatsRecord {
    at: string
    model: string
    prompt_tokens: number
    completion_tokens: number
    total_tokens: number
    cached_tokens: number
    duration_ms: number
    calls: number
    estimated: boolean
}

interface LuigiStats {
    requests: number
    calls: number
    prompt_tokens: number
    completion_tokens: number
    total_tokens: number
    cached_tokens: number
    duration_ms: number
    records: StatsRecord[]
    lastContext: ContextStats | null
}

/** A concrete next step offered after a proposal finishes successfully. */
interface FollowUp {
    /** Guidance text explaining what to do next and why. */
    text: string
    /** Optional action button; omit for informational guidance only. */
    action?: 'generate' | 'download'
    label?: string
}

interface ChatMessage {
    id: number
    role: 'user' | 'assistant' | 'notice'
    text: string
    /** Progress trace of tool calls executed by the agent for this reply. */
    steps?: AgentStep[]
    /** Token usage of the turn that produced this reply (LLM mode only). */
    usage?: TurnUsage
    /** When set, this assistant message carries an inline confirmation card. */
    proposal?: Proposal
    /** Confirmation card state: null = pending, 'confirmed' | 'cancelled' | 'done' */
    cardState?: 'pending' | 'confirmed' | 'cancelled' | 'done' | 'error'
    cardNote?: string
    /** Next-step guidance shown after an action completes (not just a status tag). */
    followUp?: FollowUp
    followUpBusy?: boolean
    /** Undo snapshot token returned by onApplyConfig (apply_config cards). */
    undoId?: string
    undone?: boolean
    noticeLevel?: 'err' | 'ok' | 'info'
    at?: string
    /** Consecutive identical notice counter (merge duplicates instead of stacking). */
    count?: number
}

interface WorkspaceSnapshot {
    workspace?: { id?: string; name?: string; path?: string } | null
    mcu: Record<string, unknown> | null
    pins: Record<string, unknown>[]
    peripherals: Record<string, unknown>[]
    tasks: Record<string, unknown>[]
    event_task: Record<string, unknown> | null
    project: Record<string, unknown> | null
    interrupts: Record<string, unknown>[]
    routings: Record<string, unknown>[]
    peripheral_assign: Record<string, unknown>[]
    clock: Record<string, unknown> | null
    flash_partitions: Record<string, unknown>[]
    behavior: Record<string, unknown> | null
    validation_issues: Record<string, unknown>[]
    has_yaml: boolean
    /** Current YAML text of the six layers, read by the LLM to propose edits. */
    yaml_layers?: Record<string, string>
}

const props = defineProps<{
    /** Current workspace snapshot; Luigi reads it read-only. */
    workspace: () => WorkspaceSnapshot
    /** Executed after the user confirms a generate_firmware proposal. */
    onGenerate: () => Promise<void> | void
    /** Executed after the user confirms a download_yaml proposal. */
    onDownloadYaml: () => Promise<void> | void
    /** Executed after the user confirms a compile_project proposal. */
    onCompile?: () => Promise<void> | void
    /** Executed after the user confirms a flash_firmware proposal. */
    onFlash?: () => Promise<void> | void
    /** Executed after the user confirms an import_url proposal; returns a result note. */
    onImportUrl?: (url: string) => Promise<string | void> | string | void
    /** Executed after the user confirms an apply_config proposal; applies YAML layers. */
    onApplyConfig?: (
        layers: Record<string, string>,
    ) => Promise<string | ApplyConfigResult | void> | string | ApplyConfigResult | void
    /** Executed when the user clicks "撤销本次配置" on an applied card. */
    onUndoConfig?: (snapshotId: string) => Promise<string | void> | string | void
    /** Debug tools: all actions still require this confirmation card. */
    onDebugStart?: (target: string, firmwarePath?: string) => Promise<string | void> | string | void
    onDebugBreakpoint?: (operation: 'add' | 'remove', address: string, condition?: string, breakpointId?: string) => Promise<string | void> | string | void
    onDebugControl?: (action: 'continue' | 'interrupt' | 'stop') => Promise<string | void> | string | void
    onRememberFact?: (content: string, kind: 'fact' | 'decision' | 'constraint' | 'note') => Promise<string | void> | string | void
}>()

// ---- State ----
const STORAGE_KEY = 'hw2c-studio.luigi'
const LLM_CONFIG_KEY = 'hw2c-studio.luigi.llm'
const open = ref(false)
const expanded = ref(false)
const busy = ref(false)
const unseen = ref(false)
const inputText = ref('')
const messages = ref<ChatMessage[]>([])
let msgSeq = 0

/** Monotonic message id; self-heals if the counter was ever corrupted (NaN). */
function nextMsgId(): number {
    if (!Number.isFinite(msgSeq) || msgSeq < 0) {
        msgSeq = messages.value.reduce((max, m) => {
            const n = Number(m?.id)
            return Number.isFinite(n) && n > max ? Math.floor(n) : max
        }, 0)
    }
    return ++msgSeq
}

// ---- Agent progress (live, while a turn is running) ----
const liveSteps = ref<AgentStep[]>([])
const liveStatus = ref('')

// ---- Copy / multi-select forward ----
const selectMode = ref(false)
/** Ids of messages checked in multi-select mode. */
const selectedIds = ref<number[]>([])
/** Message whose text was just copied (shows ✓ for a moment). */
const copiedId = ref<number | null>(null)
const toast = ref('')
let toastTimer: number | undefined
let copyTimer: number | undefined

const selectedCount = computed(() => selectedIds.value.length)
const allSelected = computed(
    () => messages.value.length > 0
        && messages.value.every(m => selectedIds.value.includes(m.id)),
)

// ---- Background tasks (background agent runs — pill above composer) ----
interface BgTask {
    id: number
    title: string
    status: 'running' | 'done' | 'error'
    startedAt: number
    finishedAt?: number
    messageId?: number
    error?: string
}

const bgTasks = ref<BgTask[]>([])
let bgSeq = 0
let currentAbort: AbortController | null = null
const showBgTasks = ref(false)
const nowTick = ref(Date.now())
let clockTimer: number | undefined

const runningBgCount = computed(() => bgTasks.value.filter(t => t.status === 'running').length)
const bgTasksNewest = computed(() => [...bgTasks.value].reverse())

function fmtElapsed(t: BgTask): string {
    const end = t.finishedAt ?? nowTick.value
    const s = Math.max(0, Math.floor((end - t.startedAt) / 1000))
    if (s < 60) return `${s} 秒`
    return `${Math.floor(s / 60)} 分 ${s % 60} 秒`
}

// ---- Message minimap (right-edge ticks) + floating scroll-to-bottom ----
interface MapTick {
    id: number
    role: ChatMessage['role']
    topPct: number
    inView: boolean
    tip: string
}

const atBottom = ref(true)
const minimapTicks = ref<MapTick[]>([])
const minimapViewport = ref({ top: 0, height: 0 })
let minimapRaf = 0

// ---- Token usage + context analysis stats ----
const STATS_KEY = 'hw2c-studio.luigi.stats'
const showStats = ref(false)

function emptyStats(): LuigiStats {
    return {
        requests: 0, calls: 0, prompt_tokens: 0, completion_tokens: 0,
        total_tokens: 0, cached_tokens: 0, duration_ms: 0,
        records: [], lastContext: null,
    }
}

const stats = ref<LuigiStats>(emptyStats())

function loadStats() {
    try {
        const raw = localStorage.getItem(STATS_KEY)
        if (!raw) return
        const stored = JSON.parse(raw)
        if (stored && typeof stored === 'object') {
            stats.value = {
                ...emptyStats(),
                ...stored,
                records: Array.isArray(stored.records) ? stored.records.slice(-40) : [],
            }
        }
    } catch { /* corrupt or unavailable storage — start clean */ }
}

watch(stats, () => {
    try {
        localStorage.setItem(STATS_KEY, JSON.stringify(stats.value))
    } catch { /* ignore */ }
}, { deep: true })

function clearStats() {
    stats.value = emptyStats()
}

function toggleStats() {
    showStats.value = !showStats.value
    if (showStats.value) showSettings.value = false
}

function fmtTok(n?: number | null): string {
    const v = Number(n || 0)
    if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`
    if (v >= 1000) return `${(v / 1000).toFixed(1)}k`
    return String(v)
}

function fmtMs(ms?: number | null): string {
    const v = Number(ms || 0)
    return v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${v}ms`
}

const ctxParts = computed(() => {
    const b = stats.value.lastContext?.breakdown
    if (!b) return []
    const labels: Array<[string, string]> = [
        ['system', '系统提示'], ['workspace', '工作区上下文'],
        ['history', '历史对话'], ['message', '当前提问'], ['tools', '工具定义'],
    ]
    return labels.map(([key, label]) => ({
        key, label,
        chars: b[key]?.chars || 0,
        tokens: b[key]?.tokens || 0,
    }))
})

function mergeUsage(acc: TurnUsage | null, add?: TurnUsage | null): TurnUsage | null {
    if (!add) return acc
    if (!acc) return { ...add, entries: [...(add.entries || [])] }
    return {
        calls: acc.calls + (add.calls || 0),
        prompt_tokens: acc.prompt_tokens + (add.prompt_tokens || 0),
        completion_tokens: acc.completion_tokens + (add.completion_tokens || 0),
        total_tokens: acc.total_tokens + (add.total_tokens || 0),
        duration_ms: (acc.duration_ms || 0) + (add.duration_ms || 0),
        cached_prompt_tokens: (acc.cached_prompt_tokens || 0) + (add.cached_prompt_tokens || 0),
        estimated: !!acc.estimated || !!add.estimated,
        entries: [...(acc.entries || []), ...(add.entries || [])].slice(-24),
    }
}

function recordStats(usage: TurnUsage | null, context: ContextStats | null, model: string) {
    if (!usage && !context) return
    const s = stats.value
    if (usage && usage.calls > 0) {
        s.requests += 1
        s.calls += usage.calls
        s.prompt_tokens += usage.prompt_tokens || 0
        s.completion_tokens += usage.completion_tokens || 0
        s.total_tokens += usage.total_tokens || 0
        s.cached_tokens += usage.cached_prompt_tokens || 0
        s.duration_ms += usage.duration_ms || 0
        s.records = [...s.records, {
            at: nowIso(),
            model: model || usage.entries?.[0]?.model || '—',
            prompt_tokens: usage.prompt_tokens || 0,
            completion_tokens: usage.completion_tokens || 0,
            total_tokens: usage.total_tokens || 0,
            cached_tokens: usage.cached_prompt_tokens || 0,
            duration_ms: usage.duration_ms || 0,
            calls: usage.calls,
            estimated: !!usage.estimated,
        }].slice(-40)
    }
    if (context && typeof context.estimated_prompt_tokens === 'number') {
        s.lastContext = context
    }
}

// ---- LLM Configuration ----
interface LLMConfig {
    enabled: boolean
    provider: string
    model: string
    api_key: string
    base_url: string
    temperature: number
    max_tokens: number
}

interface ProviderPreset {
    label: string
    baseUrl: string
    models: string[]
}

/** OpenAI-compatible providers with sensible defaults for the form. */
const PROVIDER_PRESETS: Record<string, ProviderPreset> = {
    openai: {
        label: 'OpenAI',
        baseUrl: 'https://api.openai.com/v1',
        models: ['gpt-4o-mini', 'gpt-4o'],
    },
    deepseek: {
        label: 'DeepSeek',
        // Per https://api-docs.deepseek.com/zh-cn/ (2026-12): base_url is
        // https://api.deepseek.com, models deepseek-flash / deepseek-v4-pro.
        baseUrl: 'https://api.deepseek.com',
        models: ['deepseek-flash', 'deepseek-v4-pro'],
    },
    ollama: {
        label: 'Ollama (local)',
        baseUrl: 'http://localhost:11434/v1',
        models: ['qwen2.5:7b', 'llama3.1:8b'],
    },
    vllm: {
        label: 'vLLM (local)',
        baseUrl: 'http://localhost:8000/v1',
        models: [],
    },
}

const showSettings = ref(false)
const llmConfig = ref<LLMConfig>({
    enabled: false,
    provider: 'openai',
    model: 'gpt-4o-mini',
    api_key: '',
    base_url: '',
    temperature: 0.7,
    max_tokens: 4096,
})

const currentPreset = computed(() => PROVIDER_PRESETS[llmConfig.value.provider] ?? null)
const isDeepSeek = computed(() =>
    llmConfig.value.provider === 'deepseek'
    || llmConfig.value.base_url.includes('api.deepseek.com'),
)

/** Switching provider resets base URL / model only when they were still a preset default. */
function onProviderChange() {
    const preset = PROVIDER_PRESETS[llmConfig.value.provider]
    if (!preset) return
    // Include legacy preset URLs so switching away from an old value still resets.
    const knownBaseUrls = [
        ...Object.values(PROVIDER_PRESETS).map(p => p.baseUrl),
        'https://api.deepseek.com/v1',
    ]
    if (!llmConfig.value.base_url || knownBaseUrls.includes(llmConfig.value.base_url)) {
        llmConfig.value.base_url = preset.baseUrl
    }
    const knownModels = Object.values(PROVIDER_PRESETS).flatMap(p => p.models)
    if (!llmConfig.value.model || knownModels.includes(llmConfig.value.model)) {
        llmConfig.value.model = preset.models[0] ?? ''
    }
    saveLLMConfig()
}

function pickModel(model: string) {
    llmConfig.value.model = model
    saveLLMConfig()
}

function loadLLMConfig() {
    try {
        const raw = localStorage.getItem(LLM_CONFIG_KEY)
        if (!raw) return
        const data = JSON.parse(raw)
        llmConfig.value = { ...llmConfig.value, ...data }
        normalizeLLMConfig()
    } catch { /* ignore */ }
}

/** Migrate stored values written before the DeepSeek preset was aligned. */
function normalizeLLMConfig() {
    const cfg = llmConfig.value
    let changed = false
    if (cfg.provider === 'deepseek') {
        if (cfg.model === 'deepseek-v4-flash') {
            cfg.model = 'deepseek-flash'
            changed = true
        }
        if (!cfg.base_url || cfg.base_url === 'https://api.deepseek.com/v1') {
            cfg.base_url = 'https://api.deepseek.com'
            changed = true
        }
        if (cfg.max_tokens === 2048) {
            cfg.max_tokens = 4096
            changed = true
        }
    }
    if (changed) saveLLMConfig()
}

function saveLLMConfig() {
    try {
        localStorage.setItem(LLM_CONFIG_KEY, JSON.stringify(llmConfig.value))
    } catch { /* ignore */ }
}

function toggleSettings() {
    showSettings.value = !showSettings.value
    if (showSettings.value) {
        showStats.value = false
        loadLLMConfig()
        refreshServerConfig()
    }
}

// ---- Server-side config (memory-only on backend; key is write-only) ----
const serverConfig = ref<{
    enabled: boolean; provider: string; model: string; source: string; has_api_key: boolean
} | null>(null)
const serverMsg = ref('')

async function refreshServerConfig() {
    try {
        const resp = await fetch('/api/assistant/config')
        if (resp.ok) serverConfig.value = await resp.json()
    } catch { /* backend offline — local config still usable */ }
}

/** Push the current local config to the server (key sent once, never returned). */
async function pushToServer() {
    serverMsg.value = ''
    try {
        const resp = await fetch('/api/assistant/config', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                enabled: llmConfig.value.enabled,
                provider: llmConfig.value.provider,
                model: llmConfig.value.model,
                api_key: llmConfig.value.api_key,
                base_url: llmConfig.value.base_url,
                temperature: llmConfig.value.temperature,
                max_tokens: llmConfig.value.max_tokens,
            }),
        })
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
        serverConfig.value = await resp.json()
        serverMsg.value = '已保存到服务端（重启后端后失效，Ollama 等本地服务无需 key 时可免填）'
    } catch (e) {
        serverMsg.value = `保存失败：${e instanceof Error ? e.message : String(e)}`
    }
}

async function clearServerConfig() {
    serverMsg.value = ''
    try {
        const resp = await fetch('/api/assistant/config', { method: 'DELETE' })
        if (resp.ok) {
            serverConfig.value = await resp.json()
            serverMsg.value = '服务端配置已清除'
        }
    } catch { /* ignore */ }
}

const logRef = ref<HTMLElement | null>(null)
const inputRef = ref<HTMLTextAreaElement | null>(null)

// Rocket animation state machine: idle → morph (240ms) → launch (580ms) → open
// Close: landing (520ms) → morph back. Skipped entirely under prefers-reduced-motion.
const fabState = ref<'idle' | 'morph' | 'launch' | 'landing'>('idle')
const reduceMotion = ref(false)
let animTimers: number[] = []

// ---- Persistence ----
function loadPersisted() {
    try {
        const raw = localStorage.getItem(STORAGE_KEY)
        if (!raw) return
        const data = JSON.parse(raw)
        if (typeof data.expanded === 'boolean') expanded.value = data.expanded
        if (typeof data.open === 'boolean') open.value = data.open
        if (Array.isArray(data.messages)) {
            const rawMsgs = data.messages as ChatMessage[]
            // Repair ids: legacy/corrupt entries may have a missing, non-numeric
            // or duplicated id. A single invalid id used to poison ``msgSeq``
            // with NaN, making every later message share id NaN so selecting one
            // matched all of them in multi-select.
            let maxId = rawMsgs.reduce((max, m) => {
                const n = Number(m?.id)
                return Number.isFinite(n) && n > max ? Math.floor(n) : max
            }, 0)
            const seen = new Set<number>()
            // Restore messages but reset any pending cards to a safe state.
            messages.value = rawMsgs.slice(-50).map((m: ChatMessage) => {
                const n = Number(m?.id)
                let id: number
                if (Number.isFinite(n) && n > 0 && !seen.has(Math.floor(n))) {
                    id = Math.floor(n)
                } else {
                    id = ++maxId
                }
                seen.add(id)
                return {
                    ...m,
                    id,
                    cardState: m.cardState === 'pending' ? 'cancelled' : m.cardState,
                    cardNote: m.cardState === 'pending' ? '页面刷新，此确认已失效' : m.cardNote,
                }
            })
            // Restore msgSeq past the highest restored id so new messages don't collide.
            msgSeq = messages.value.reduce((max, m) => Math.max(max, m.id), maxId)
        }
    } catch { /* private mode / corrupt data — start fresh */ }
}

function persist() {
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({
            expanded: expanded.value,
            open: open.value,
            messages: messages.value.slice(-50),
        }))
    } catch { /* ignore */ }
}

watch([open, expanded, messages], persist, { deep: true })

// ---- Time formatting ----
function fmtTime(iso?: string): string {
    if (!iso) return ''
    const d = new Date(iso)
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function nowIso(): string { return new Date().toISOString() }

// ---- Notice cards ----
function addNotice(text: string, level: 'err' | 'ok' | 'info' = 'info') {
    // Same text consecutively → merge with a counter instead of stacking duplicates.
    const last = messages.value[messages.value.length - 1]
    if (last && last.role === 'notice' && last.noticeLevel === level && last.text === text) {
        last.count = (last.count || 1) + 1
        return
    }
    messages.value.push({
        id: nextMsgId(), role: 'notice', text, noticeLevel: level, at: nowIso(),
    })
    // Notice cards are transient system feedback — follow only when the user is
    // already at the bottom; otherwise leave the marker alone.
    if (isAtBottom()) nextTick(() => scrollToEnd(false))
}

// ---- Scroll management (follow / quiet / unseen marker) ----
function isAtBottom(): boolean {
    const log = logRef.value
    if (!log) return true
    return log.scrollTop + log.clientHeight >= log.scrollHeight - 4
}

function scrollToEnd(smooth = false) {
    const log = logRef.value
    if (!log) return
    const target = log.scrollHeight
    const far = target - log.scrollTop > log.clientHeight * 2
    if (smooth && !far) {
        log.scrollTo({ top: target, behavior: 'smooth' })
    } else {
        log.scrollTop = target
    }
    unseen.value = false
    atBottom.value = true
    scheduleMinimap()
}

function onLogScroll() {
    const bottom = isAtBottom()
    atBottom.value = bottom
    // User scrolled up while new content arrives → mark unseen instead of dragging.
    if (!bottom) unseen.value = true
    else unseen.value = false
    scheduleMinimap()
}

function scrollToLatest() {
    scrollToEnd(true)
}

// ---- Minimap: ticks for each message + current viewport indicator ----
function scheduleMinimap() {
    if (minimapRaf) return
    minimapRaf = requestAnimationFrame(() => {
        minimapRaf = 0
        updateMinimap()
    })
}

function updateMinimap() {
    const log = logRef.value
    if (!log) return
    const sh = log.scrollHeight || 1
    const ch = log.clientHeight || 1
    const st = log.scrollTop
    const logRect = log.getBoundingClientRect()

    minimapViewport.value = {
        top: Math.max(0, Math.min(98, (st / sh) * 100)),
        height: Math.min(100, Math.max(5, (ch / sh) * 100)),
    }

    const els = Array.from(log.querySelectorAll<HTMLElement>('.luigi-msg[data-msg-id]'))
    const byId = new Map(messages.value.map(m => [m.id, m]))
    const ticks: MapTick[] = []
    for (const el of els) {
        const id = Number(el.dataset.msgId)
        const msg = byId.get(id)
        if (!msg) continue
        const rect = el.getBoundingClientRect()
        const center = rect.top - logRect.top + st + rect.height / 2
        const pct = Math.min(98.5, Math.max(1.5, (center / sh) * 100))
        const inView = center >= st - 4 && center <= st + ch + 4
        const preview = msg.text.replace(/\s+/g, ' ').trim().slice(0, 26)
        ticks.push({
            id,
            role: msg.role,
            topPct: pct,
            inView,
            tip: `${ROLE_LABEL[msg.role]}：${preview}${msg.text.length > 26 ? '…' : ''}`,
        })
    }
    minimapTicks.value = ticks
}

function jumpToMessage(id: number) {
    const log = logRef.value
    if (!log) return
    const el = log.querySelector<HTMLElement>(`.luigi-msg[data-msg-id="${id}"]`)
    if (!el) return
    const logRect = log.getBoundingClientRect()
    const rect = el.getBoundingClientRect()
    const target = log.scrollTop + (rect.top - logRect.top) - 24
    log.scrollTo({ top: Math.max(0, target), behavior: 'smooth' })
}

// ---- Background task actions ----
function stopBgTask(t: BgTask) {
    if (t.status === 'running' && currentAbort) {
        currentAbort.abort()
    }
}

function jumpToBgTask(t: BgTask) {
    showBgTasks.value = false
    if (t.status === 'running') {
        scrollToLatest()
        return
    }
    if (t.messageId != null) jumpToMessage(t.messageId)
}

// ---- Auto-grow input (64–180px, then internal scroll) ----
const INPUT_MIN = 64
const INPUT_MAX = 180
function autoGrow() {
    const el = inputRef.value
    if (!el) return
    el.style.height = 'auto'
    const next = Math.min(Math.max(el.scrollHeight, INPUT_MIN), INPUT_MAX)
    el.style.height = `${next}px`
    el.style.overflowY = el.scrollHeight > INPUT_MAX ? 'auto' : 'hidden'
}
watch(inputText, () => nextTick(autoGrow))

// ---- Agent request helpers: SSE stream with JSON fallback ----
interface AgentFinal {
    reply: string
    proposal?: Proposal | null
    task?: AgentTask
    mode?: string
    usage?: TurnUsage | null
    context?: ContextStats | null
}

async function requestAgentClassic(
    body: Record<string, unknown>,
    signal?: AbortSignal,
): Promise<AgentFinal> {
    const resp = await fetch('/api/assistant/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal,
    })
    if (!resp.ok) {
        const t = await resp.text()
        throw new Error(`HTTP ${resp.status}: ${t.slice(0, 200)}`)
    }
    return await resp.json() as AgentFinal
}

function handleStreamEvent(name: string, data: any): AgentFinal | null {
    if (name === 'progress') {
        if (data?.type === 'status' && data.text) {
            liveStatus.value = String(data.text)
        } else if (data?.type === 'step' && data.step) {
            liveSteps.value = [...liveSteps.value, data.step as AgentStep]
            liveStatus.value = ''
        }
        return null
    }
    if (name === 'final') return data as AgentFinal
    if (name === 'error') throw new Error(String(data?.message || '流式请求失败'))
    return null
}

async function requestAgentStream(
    body: Record<string, unknown>,
    onUpdate?: () => void,
    signal?: AbortSignal,
): Promise<AgentFinal> {
    const resp = await fetch('/api/assistant/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal,
    })
    if (!resp.ok || !resp.body) {
        const t = await resp.text().catch(() => '')
        const err = Object.assign(new Error(`HTTP ${resp.status}: ${t.slice(0, 200)}`), { status: resp.status })
        throw err
    }
    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    let final: AgentFinal | null = null
    while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        let idx: number
        while ((idx = buf.indexOf('\n\n')) >= 0) {
            const block = buf.slice(0, idx)
            buf = buf.slice(idx + 2)
            let evName = 'message'
            const dataLines: string[] = []
            for (const line of block.split(/\r?\n/)) {
                if (line.startsWith('event:')) evName = line.slice(6).trim()
                else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
            }
            if (!dataLines.length) continue
            const parsed = handleStreamEvent(evName, JSON.parse(dataLines.join('\n')))
            if (parsed) final = parsed
            onUpdate?.()
        }
    }
    if (!final) throw new Error('响应流提前结束，未收到最终结果')
    return final
}

async function requestAgent(
    body: Record<string, unknown>,
    onUpdate?: () => void,
    signal?: AbortSignal,
): Promise<AgentFinal> {
    try {
        return await requestAgentStream(body, onUpdate, signal)
    } catch (e: unknown) {
        if (signal?.aborted) throw e
        const status = (e as { status?: number } | null)?.status
        // Older backend without /chat/stream → fall back to the JSON endpoint.
        if (status === 404 || status === 405 || status === 501) {
            return await requestAgentClassic(body, signal)
        }
        throw e
    }
}

// ---- Send message ----
async function send() {
    const text = inputText.value.trim()
    if (!text || busy.value) return
    inputText.value = ''
    nextTick(autoGrow)

    // Record position BEFORE pushing: only follow if the user was already at
    // the bottom. If they had scrolled up to read history, keep them there and
    // raise the unseen marker instead of dragging them down (source-project rule).
    const wasAtBottom = isAtBottom()
    messages.value.push({ id: nextMsgId(), role: 'user', text, at: nowIso() })
    if (wasAtBottom) nextTick(() => scrollToEnd(false))
    else unseen.value = true
    busy.value = true
    liveSteps.value = []
    liveStatus.value = '正在思考…'

    // Register as a background task: it keeps streaming even if the drawer is
    // closed; the pill above the composer lists running/finished tasks and can
    // stop the active run.
    const bgTask = reactive<BgTask>({
        id: ++bgSeq,
        title: text.length > 42 ? `${text.slice(0, 42)}…` : text,
        status: 'running',
        startedAt: Date.now(),
    })
    bgTasks.value.push(bgTask)
    if (bgTasks.value.length > 12) bgTasks.value = bgTasks.value.slice(-12)
    const controller = new AbortController()
    currentAbort = controller

    try {
        // Build request body with optional LLM config
        const requestBody: Record<string, unknown> = {
            message: text,
            workspace: props.workspace(),
        }

        // Include LLM config if enabled
        if (llmConfig.value.enabled) {
            requestBody.llm_config = {
                provider: llmConfig.value.provider,
                model: llmConfig.value.model,
                api_key: llmConfig.value.api_key,
                base_url: llmConfig.value.base_url,
                temperature: llmConfig.value.temperature,
                max_tokens: llmConfig.value.max_tokens,
            }
            // Include conversation history (last turns, excluding the current
            // user message which is sent as `message`). Card outcomes are folded
            // into the assistant content so Luigi can see why an action failed.
            const history = messages.value
                .filter(m => m.role === 'user' || m.role === 'assistant')
                .slice(0, -1)
                .slice(-10)
                .map(m => {
                    let content = m.text
                    if (m.role === 'assistant' && m.proposal) {
                        const label = m.proposal.label
                        if (m.cardState === 'done') {
                            content = `${content} [已确认执行：${label}] ${m.cardNote || '执行完成'}`
                        } else if (m.cardState === 'error') {
                            content = `${content} [已确认但执行失败：${label}] ${m.cardNote || '执行失败'}`
                        } else if (m.cardState === 'cancelled') {
                            content = `${content} [用户已取消：${label}]`
                        } else if (m.cardState === 'pending') {
                            content = `${content} [待用户确认的提案：${label}] ${m.proposal.summary}`
                        }
                    }
                    return { role: m.role, content }
                })
            requestBody.conversation_history = history
        }

        const followIfAtBottom = () => {
            if (wasAtBottom && isAtBottom()) nextTick(() => scrollToEnd(false))
            scheduleMinimap()
        }
        let data = await requestAgent(requestBody, followIfAtBottom, controller.signal)
        let usageAcc: TurnUsage | null = mergeUsage(null, data.usage)
        let lastContext: ContextStats | null = data.context || null
        let modelUsed = llmConfig.value.model
        if (data.usage?.entries?.[0]?.model) modelUsed = String(data.usage.entries[0].model)
        // Resumable task loop: the backend returns task.status === 'continue'
        // when a round ended on a budget hard stop. Keep the same assistant
        // reply (no extra user bubble) and continue until done/awaiting/blocked.
        let rounds = 0
        while (data.task && data.task.status === 'continue' && rounds < 5) {
            if (controller.signal.aborted) throw new DOMException('已停止', 'AbortError')
            rounds += 1
            const contTask = data.task
            liveStatus.value = `第 ${contTask.round}/${contTask.max_rounds} 轮预算用完，自动继续下一步…`
            data = await requestAgent({
                ...requestBody,
                task: contTask,
                continue_task: true,
            }, followIfAtBottom, controller.signal)
            usageAcc = mergeUsage(usageAcc, data.usage)
            if (data.context) lastContext = data.context
            if (data.usage?.entries?.[0]?.model) modelUsed = String(data.usage.entries[0].model)
        }

        const msg: ChatMessage = {
            id: nextMsgId(),
            role: 'assistant',
            text: data.reply || '（没有回答）',
            at: nowIso(),
        }
        if (usageAcc) msg.usage = usageAcc
        recordStats(usageAcc, lastContext, modelUsed)
        const steps = data.task?.steps?.length ? data.task.steps : liveSteps.value
        if (steps.length) msg.steps = steps.map(s => ({ ...s }))
        if (data.proposal) {
            msg.proposal = data.proposal
            msg.cardState = 'pending'
        }
        messages.value.push(msg)
        bgTask.status = 'done'
        bgTask.finishedAt = Date.now()
        bgTask.messageId = msg.id
        // Follow mode: only scroll if the user was at the bottom when they sent
        // (and hasn't scrolled up since). Otherwise keep them reading history and
        // mark the new reply as unseen. Double rAF: first frame lets Vue patch the
        // DOM, second frame lets the browser lay it out so scrollHeight is final.
        const stayAtBottom = wasAtBottom && isAtBottom()
        if (stayAtBottom) {
            nextTick(() => requestAnimationFrame(() => scrollToEnd(false)))
        } else {
            unseen.value = true
        }
        nextTick(scheduleMinimap)
    } catch (e: unknown) {
        const aborted = controller.signal.aborted
            || (e as { name?: string } | null)?.name === 'AbortError'
        bgTask.status = 'error'
        bgTask.finishedAt = Date.now()
        if (aborted) {
            bgTask.error = '已停止'
            showToast('已停止当前任务')
        } else {
            const text = e instanceof Error ? e.message : String(e)
            bgTask.error = text.slice(0, 80)
            addNotice(`没能联系上 Luigi 后端：${text}`, 'err')
        }
    } finally {
        if (currentAbort === controller) currentAbort = null
        busy.value = false
        liveSteps.value = []
        liveStatus.value = ''
        nextTick(scheduleMinimap)
    }
}

function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        send()
    }
}

/** Clickable example questions in the empty state — one tap to start. */
const sampleQuestions = ['当前工程概况', '有哪些任务', '有没有引脚冲突', '生成固件']

function askSample(q: string) {
    if (busy.value) return
    inputText.value = q
    nextTick(() => { autoGrow(); send() })
}

// ---- Confirmation card actions ----
const IMPACT_TEXT: Record<Proposal['action'], string> = {
    generate_firmware: '将调用 hw2c 生成固件工程并下载 ZIP。',
    download_yaml: '将下载当前 hardware.yaml 文件。',
    compile_project: '将调用本地工具链编译当前工程，生成 .elf/.bin 镜像。',
    flash_firmware: '将通过 pyOCD 烧录上次编译产物到目标板，烧录后回读校验。',
    import_url: '将把该链接下载到后端临时目录，读取其中的 YAML 层并覆盖当前工作区同名层。',
    apply_config: '将覆盖工作区对应层 YAML 并重新加载模型。',
    debug_start: '将启动本机 pyOCD gdbserver 并附着 GDB/MI；需 HW2C_ENABLE_FLASH=1 与显式确认。',
    debug_breakpoint: '将修改当前调试会话的断点列表（真实 GDB 断点，需 MI 已连接）。',
    debug_control: '将向当前调试会话下发继续、暂停或停止指令。',
    remember_project_fact: '将把这条事实/决策保存到当前工作区，重启后仍可注入 Luigi 上下文。',
}

function impactOf(p: Proposal): string {
    if (p.action === 'apply_config') {
        const names = Object.keys(p.params?.layers || {})
        const layersText = names.length ? names.map(n => `${n}.yaml`).join(' / ') : '对应层'
        return `将覆盖工作区中的 ${layersText} 并重新加载模型，其余层保持不变；可在 YAML 标签页复核，必要时用 Ctrl+Z 前的版本对照。`
    }
    return IMPACT_TEXT[p.action] ?? ''
}

async function resolveProposal(msg: ChatMessage, action: 'confirm' | 'cancel') {
    if (!msg.proposal || msg.cardState !== 'pending') return
    if (action === 'cancel') {
        msg.cardState = 'cancelled'
        msg.cardNote = '已取消，未执行任何操作。'
        return
    }
    msg.cardState = 'done'
    msg.cardNote = '执行中…'
    try {
        if (msg.proposal.action === 'generate_firmware') {
            await props.onGenerate()
            msg.cardNote = '固件工程已生成。'
            msg.followUp = {
                text: '工程已在编辑器中打开：可配置优化级别、宏定义等编译选项，确认后导出源码 ZIP。',
            }
        } else if (msg.proposal.action === 'download_yaml') {
            await props.onDownloadYaml()
            msg.cardNote = 'hardware.yaml 已下载。'
            msg.followUp = { text: '如需复核或继续编辑，可切换到 YAML 标签页查看六层配置。' }
        } else if (msg.proposal.action === 'compile_project') {
            if (props.onCompile) {
                await props.onCompile()
                msg.cardNote = '项目编译完成。'
                msg.followUp = { text: '编译通过后可在调试控制台启动会话，或请求烧录到目标板。' }
            } else {
                msg.cardNote = '编译功能未配置。'
            }
        } else if (msg.proposal.action === 'flash_firmware') {
            if (props.onFlash) {
                await props.onFlash()
                msg.cardNote = '固件烧录完成。'
                msg.followUp = { text: '烧录已回读校验。可在调试控制台附着会话查看运行日志。' }
            } else {
                msg.cardNote = '烧录功能未配置。'
            }
        } else if (msg.proposal.action === 'import_url') {
            const url = msg.proposal.params?.url
            if (!url) throw new Error('导入链接缺失，请重新发送链接')
            if (!props.onImportUrl) throw new Error('导入功能未配置')
            const note = await props.onImportUrl(url)
            msg.cardNote = typeof note === 'string' && note ? note : '工程已导入工作区。'
            msg.followUp = {
                text: '外部工程已载入工作区。建议先复核引脚/外设，再生成固件。',
                action: 'generate',
                label: '生成固件',
            }
        } else if (msg.proposal.action === 'apply_config') {
            const layers = msg.proposal.params?.layers || {}
            if (!Object.keys(layers).length) throw new Error('没有可应用的配置层')
            if (!props.onApplyConfig) throw new Error('配置应用功能未配置')
            const result = await props.onApplyConfig(layers)
            if (typeof result === 'string') {
                msg.cardNote = result || '配置已应用到工作区。'
            } else if (result && typeof result === 'object') {
                msg.cardNote = result.note || '配置已应用到工作区。'
                if (result.snapshotId) msg.undoId = result.snapshotId
            } else {
                msg.cardNote = '配置已应用到工作区。'
            }
            msg.followUp = {
                text: '配置已写入工作区并重载模型。生成固件后即可查看/导出更新后的工程源码。',
                action: 'generate',
                label: '生成固件',
            }
        } else if (msg.proposal.action === 'debug_start') {
            if (!props.onDebugStart) throw new Error('调试会话功能未配置')
            const target = msg.proposal.params?.target
            if (!target) throw new Error('调试目标缺失')
            const note = await props.onDebugStart(target, msg.proposal.params?.firmware_path)
            msg.cardNote = typeof note === 'string' && note ? note : '调试会话已启动。'
            msg.followUp = { text: '调试会话已附着，调试控制台已打开。现在可设置断点、单步执行或查看运行日志。' }
        } else if (msg.proposal.action === 'debug_breakpoint') {
            if (!props.onDebugBreakpoint) throw new Error('断点功能未配置')
            const params = msg.proposal.params || {}
            const operation = params.operation || 'add'
            const note = await props.onDebugBreakpoint(
                operation,
                params.address || '',
                params.condition,
                params.breakpoint_id,
            )
            msg.cardNote = typeof note === 'string' && note ? note : '断点操作已完成。'
            msg.followUp = { text: '断点已更新。继续执行后可在命中处查看调用栈与变量。' }
        } else if (msg.proposal.action === 'debug_control') {
            if (!props.onDebugControl) throw new Error('调试控制功能未配置')
            const action = msg.proposal.params?.action || 'continue'
            const note = await props.onDebugControl(action)
            msg.cardNote = typeof note === 'string' && note ? note : '调试控制已执行。'
            msg.followUp = { text: '控制指令已下发。可在调试控制台查看目标当前状态与日志。' }
        } else if (msg.proposal.action === 'remember_project_fact') {
            if (!props.onRememberFact) throw new Error('项目记忆功能未配置')
            const content = msg.proposal.params?.content
            if (!content) throw new Error('记忆内容缺失')
            const kind = msg.proposal.params?.kind || 'fact'
            const note = await props.onRememberFact(content, kind)
            msg.cardNote = typeof note === 'string' && note ? note : '项目记忆已保存。'
            msg.followUp = { text: '该信息已持久保存，后续会话会持续注入 Luigi 上下文。' }
        }
        msg.cardState = 'done'
    } catch (e: unknown) {
        const text = e instanceof Error ? e.message : String(e)
        msg.cardState = 'error'
        msg.cardNote = `执行失败：${text}`
        addNotice(`动作执行失败：${text}`, 'err')
    }
}

/** Run the next-step action offered by a completed card. */
async function runFollowUp(msg: ChatMessage) {
    const fu = msg.followUp
    if (!fu?.action || msg.followUpBusy) return
    msg.followUpBusy = true
    try {
        if (fu.action === 'generate') await props.onGenerate()
        else if (fu.action === 'download') await props.onDownloadYaml()
        // Mark the guidance as consumed so it is not offered twice.
        msg.followUp = { ...fu, action: undefined }
    } catch (e: unknown) {
        const text = e instanceof Error ? e.message : String(e)
        addNotice(`后续操作失败：${text}`, 'err')
    } finally {
        msg.followUpBusy = false
    }
}

/** Undo a previously applied configuration snapshot from its confirmation card. */
async function undoFromCard(msg: ChatMessage) {
    if (!msg.undoId || !props.onUndoConfig) return
    try {
        const note = await props.onUndoConfig(msg.undoId)
        msg.undone = true
        msg.cardNote = typeof note === 'string' && note ? note : '已撤销本次配置。'
        // Keep the assistant bubble in sync with the card — otherwise the
        // message says "已提交配置" while the card says "已撤销".
        msg.text = msg.text
            .replace(/已提交配置/g, '已撤销配置')
            .replace(/配置已应用/g, '配置已撤销')
        msg.followUp = undefined // guidance to generate is invalid once config is undone
        addNotice('已撤销本次配置，工作区已恢复', 'ok')
    } catch (e: unknown) {
        const text = e instanceof Error ? e.message : String(e)
        msg.cardNote = `撤销失败：${text}`
        addNotice(`撤销失败：${text}`, 'err')
    }
}

// ---- Open / close with rocket animation ----
function clearTimers() {
    animTimers.forEach(t => clearTimeout(t))
    animTimers = []
}

function openPanel() {
    if (open.value || busy.value) return
    if (reduceMotion.value) {
        open.value = true
        afterOpen()
        return
    }
    // morph (240ms) → launch (580ms) → open panel
    fabState.value = 'morph'
    animTimers.push(window.setTimeout(() => {
        fabState.value = 'launch'
    }, 240))
    animTimers.push(window.setTimeout(() => {
        fabState.value = 'idle'
        open.value = true
        afterOpen()
    }, 240 + 580))
}

function afterOpen() {
    nextTick(() => {
        // Double rAF: DOM patch + layout settle before measuring scrollHeight.
        requestAnimationFrame(() => scrollToEnd(false))
        // Do NOT auto-focus the textarea: the green focus ring on an empty
        // composer reads like an error state, and stealing focus surprises
        // users who just wanted to read the panel. Focus on explicit click.
    })
}

function closePanel() {
    if (!open.value) return
    open.value = false
    if (reduceMotion.value) {
        fabState.value = 'idle'
        return
    }
    // landing (520ms) → robot interpolates back via CSS transitions
    fabState.value = 'landing'
    clearTimers()
    animTimers.push(window.setTimeout(() => {
        fabState.value = 'idle'
    }, 520))
}

function onFabClick() {
    if (open.value) closePanel()
    else openPanel()
}

// ---- Workspace snapshot helper (exposed for parent) ----
// The parent builds the snapshot; Luigi only reads it.

// ---- Lifecycle ----
let logObserver: ResizeObserver | undefined

onMounted(() => {
    reduceMotion.value = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    loadPersisted()
    loadStats()
    nextTick(autoGrow)
    window.addEventListener('keydown', onGlobalKeydown)
    nextTick(() => {
        updateMinimap()
        if (typeof ResizeObserver !== 'undefined' && logRef.value) {
            logObserver = new ResizeObserver(() => scheduleMinimap())
            logObserver.observe(logRef.value)
        }
    })
})

onUnmounted(() => {
    clearTimers()
    if (toastTimer) clearTimeout(toastTimer)
    if (copyTimer) clearTimeout(copyTimer)
    if (clockTimer) clearInterval(clockTimer)
    if (minimapRaf) cancelAnimationFrame(minimapRaf)
    logObserver?.disconnect()
    currentAbort?.abort()
    window.removeEventListener('keydown', onGlobalKeydown)
})

// Keep selection consistent with the live message list; exit when closed.
watch(() => messages.value.map(m => m.id), ids => {
    const alive = new Set(ids)
    selectedIds.value = selectedIds.value.filter(id => alive.has(id))
    if (!ids.length) selectMode.value = false
})
watch(open, v => {
    if (!v) {
        exitSelectMode()
        showBgTasks.value = false
    }
    nextTick(scheduleMinimap)
})
watch(messages, () => nextTick(scheduleMinimap), { deep: true })
watch([busy, liveSteps, liveStatus, selectMode], () => nextTick(scheduleMinimap))
// 1s clock only while a background task is running (task durations in pill popover).
watch(runningBgCount, count => {
    if (count > 0 && !clockTimer) {
        nowTick.value = Date.now()
        clockTimer = window.setInterval(() => { nowTick.value = Date.now() }, 1000)
    } else if (count === 0 && clockTimer) {
        clearInterval(clockTimer)
        clockTimer = undefined
    }
}, { immediate: true })

const canSend = computed(() => inputText.value.trim().length > 0 && !busy.value)
const hasMessages = computed(() => messages.value.length > 0)

// ---- Copy / multi-select forward ----
const ROLE_LABEL: Record<ChatMessage['role'], string> = {
    user: '你',
    assistant: 'Luigi',
    notice: '提示',
}

async function writeClipboard(text: string): Promise<boolean> {
    try {
        if (navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(text)
            return true
        }
    } catch { /* fall through to legacy path (insecure origin / denied) */ }
    try {
        const ta = document.createElement('textarea')
        ta.value = text
        ta.setAttribute('readonly', '')
        ta.style.position = 'fixed'
        ta.style.top = '-1000px'
        ta.style.opacity = '0'
        document.body.appendChild(ta)
        ta.select()
        const ok = document.execCommand('copy')
        document.body.removeChild(ta)
        return ok
    } catch {
        return false
    }
}

function showToast(text: string) {
    toast.value = text
    if (toastTimer) clearTimeout(toastTimer)
    toastTimer = window.setTimeout(() => { toast.value = '' }, 1600)
}

async function copyMessage(msg: ChatMessage) {
    // Include the same details shown under the bubble (trace + card summary).
    const ok = await writeClipboard(formatMessage(msg, 'plain'))
    if (!ok) {
        showToast('复制失败，请检查剪贴板权限')
        return
    }
    copiedId.value = msg.id
    if (copyTimer) clearTimeout(copyTimer)
    copyTimer = window.setTimeout(() => {
        if (copiedId.value === msg.id) copiedId.value = null
    }, 1400)
}

function enterSelectMode() {
    if (!messages.value.length) return
    selectMode.value = true
    selectedIds.value = []
}

function exitSelectMode() {
    selectMode.value = false
    selectedIds.value = []
}

function isSelected(id: number): boolean {
    return selectedIds.value.includes(id)
}

function toggleSelect(id: number) {
    const i = selectedIds.value.indexOf(id)
    if (i >= 0) selectedIds.value.splice(i, 1)
    else selectedIds.value.push(id)
}

function toggleSelectAll() {
    selectedIds.value = allSelected.value ? [] : messages.value.map(m => m.id)
}

function selectedMessages(): ChatMessage[] {
    return messages.value.filter(m => selectedIds.value.includes(m.id))
}

const CARD_STATE_TEXT: Record<NonNullable<ChatMessage['cardState']>, string> = {
    pending: '待确认',
    confirmed: '已确认',
    cancelled: '已取消',
    done: '已执行',
    error: '执行失败',
}

function cardTitleOf(msg: ChatMessage): string {
    if (!msg.proposal) return ''
    if (msg.undone) return `已撤销 · ${msg.proposal.label}`
    const state = msg.cardState ? CARD_STATE_TEXT[msg.cardState] : ''
    return state ? `${state} · ${msg.proposal.label}` : msg.proposal.label
}

function stepsMetaOf(msg: ChatMessage): string {
    const steps = msg.steps || []
    if (!steps.length) return ''
    const parts = [`${steps.length} 步`]
    if (steps.some(s => s.status === 'error')) parts.push('含重试')
    if (msg.usage) parts.push(`${fmtTok(msg.usage.total_tokens)} tokens`)
    return parts.join(' · ')
}

/**
 * Extra detail shown under an assistant bubble in the UI (tool trace +
 * confirmation card summary/state). Plain / Markdown variants keep the
 * copied transcript faithful to what the user sees on screen.
 */
function formatMessageDetails(msg: ChatMessage, style: 'plain' | 'markdown'): string {
    const lines: string[] = []
    if (msg.role === 'assistant') {
        if (msg.steps?.length) {
            const title = `执行过程（${stepsMetaOf(msg)}）`
            lines.push(style === 'markdown' ? `**${title}**` : `${title}：`)
            msg.steps.forEach((s, i) => {
                const mark = style === 'markdown'
                    ? (s.status === 'ok' ? '✅' : s.status === 'error' ? '❌' : '⏳')
                    : (s.status === 'ok' ? '[成功]' : s.status === 'error' ? '[失败]' : '[进行中]')
                const dur = s.duration_ms != null ? `（${(s.duration_ms / 1000).toFixed(1)}s）` : ''
                const sum = s.summary ? `：${s.summary}` : ''
                lines.push(`${i + 1}. ${mark} ${s.label}${dur}${sum}`)
            })
        }
        if (msg.proposal) {
            if (lines.length) lines.push('')
            const title = cardTitleOf(msg)
            lines.push(style === 'markdown' ? `**${title}**` : `确认卡：${title}`)
            const quote = (text: string) => (
                style === 'markdown'
                    ? text.split('\n').map(l => `> ${l}`)
                    : text.split('\n')
            )
            if (msg.proposal.summary) {
                if (style === 'markdown') lines.push(...quote(msg.proposal.summary))
                else lines.push(`摘要：${msg.proposal.summary}`)
            }
            const notes = msg.proposal.params?.notes
            if (notes) {
                if (style === 'markdown') lines.push(...quote(notes))
                else lines.push(`备注：${notes}`)
            }
            if (msg.cardState && msg.cardState !== 'pending') {
                const note = msg.undone ? '已撤销本次配置。' : (msg.cardNote || '')
                if (note) lines.push(`结果：${note}`)
            }
        }
    }
    return lines.join('\n')
}

function formatMessage(msg: ChatMessage, style: 'plain' | 'markdown'): string {
    const label = ROLE_LABEL[msg.role]
    let block = style === 'markdown' ? `### ${label}\n\n${msg.text}` : `[${label}] ${msg.text}`
    const details = formatMessageDetails(msg, style)
    if (details) block += `\n\n${details}`
    if (msg.role === 'notice' && msg.count && msg.count > 1) block += `\n同类提示 ×${msg.count}`
    return block
}

function formatTranscript(msgs: ChatMessage[], style: 'plain' | 'markdown'): string {
    return msgs.map(m => formatMessage(m, style)).join(style === 'markdown' ? '\n\n---\n\n' : '\n\n')
}

async function copySelected() {
    const picked = selectedMessages()
    if (!picked.length) return
    const ok = await writeClipboard(formatTranscript(picked, 'plain'))
    showToast(ok ? `已复制 ${picked.length} 条完整会话内容` : '复制失败，请检查剪贴板权限')
}

/** Copy checked messages as share-ready Markdown for pasting into external apps. */
async function forwardSelected() {
    const picked = selectedMessages()
    if (!picked.length) return
    const ok = await writeClipboard(formatTranscript(picked, 'markdown'))
    if (!ok) {
        showToast('复制失败，请检查剪贴板权限')
        return
    }
    exitSelectMode()
    showToast(`已复制 ${picked.length} 条为 Markdown，可粘贴到外部转发`)
}

function onGlobalKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && selectMode.value) exitSelectMode()
}

/**
 * Hide the "你 / Luigi + time" label when the previous message is from the
 * same role — consecutive messages from one speaker read as one thread, and
 * repeating the label on every bubble is noise.
 */
function showWho(msg: ChatMessage, index: number): boolean {
    if (index === 0) return true
    const prev = messages.value[index - 1]
    return prev.role !== msg.role
}

defineExpose({ open: openPanel, close: closePanel })
</script>

<template>
    <!-- Floating robot FAB -->
    <button
        class="luigi-fab"
        :class="[
            { hidden: open, busy: busy },
            fabState === 'morph' ? 'is-rocket' : '',
            fabState === 'launch' ? 'is-launch' : '',
            fabState === 'landing' ? 'is-landing' : '',
        ]"
        type="button"
        :title="open ? '收起 Luigi' : 'Luigi 助手'"
        aria-label="Luigi 助手"
        @click="onFabClick"
    >
        <span class="luigi-bot" aria-hidden="true">
            <svg class="bot-svg" viewBox="0 0 48 48" fill="none">
                <!-- Antenna: retracts when transforming -->
                <g class="bot-antenna">
                    <line x1="24" y1="13.4" x2="24" y2="9.8" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
                    <circle class="bot-antenna-dot" cx="24" cy="7.4" r="1.9" fill="currentColor" />
                </g>
                <!-- Ears: move down and outward → become fins -->
                <rect class="bot-ear bot-ear-l" x="5.2" y="19" width="5" height="10" rx="2.5" fill="currentColor" />
                <rect class="bot-ear bot-ear-r" x="37.8" y="19" width="5" height="10" rx="2.5" fill="currentColor" />
                <!-- Head: narrows and stretches → rocket body -->
                <rect class="bot-head" x="10" y="13" width="28" height="22" rx="7" fill="currentColor" />
                <!-- Eyes: converge to middle and enlarge → one porthole.
                     Kept OUT of the head group: the head squashes horizontally,
                     eyes inside would become slits; the porthole must stay round. -->
                <g class="bot-eye bot-eye-l"><circle class="bot-eye-dot" cx="18" cy="22.4" r="2.4" fill="var(--bg-card)" /></g>
                <g class="bot-eye bot-eye-r"><circle class="bot-eye-dot" cx="30" cy="22.4" r="2.4" fill="var(--bg-card)" /></g>
                <rect class="bot-mouth" x="20.6" y="27.5" width="6.8" height="1.9" rx=".95" fill="var(--bg-card)" />
                <!-- Flame: transparent until launch -->
                <g class="bot-flame">
                    <path d="M24 48c-3.4-2.6-5.4-6.2-5.4-9.6 0-1.4 2.4-2.6 5.4-2.6s5.4 1.2 5.4 2.6c0 3.4-2 7-5.4 9.6z" fill="#f0883e" />
                    <path d="M24 45.2c-1.7-1.3-2.7-3.1-2.7-4.8 0-.7 1.2-1.3 2.7-1.3s2.7.6 2.7 1.3c0 1.7-1 3.5-2.7 4.8z" fill="#fbbf24" />
                </g>
            </svg>
        </span>
    </button>

    <!-- Drawer -->
    <aside
        v-show="open"
        class="luigi-drawer"
        :class="{ expanded: expanded }"
        role="dialog"
        aria-label="Luigi 助手面板"
    >
        <header class="luigi-head">
            <span class="luigi-badge" aria-hidden="true">
                <span class="luigi-bot">
                    <svg class="bot-svg" viewBox="0 0 48 48" fill="none">
                        <g class="bot-antenna">
                            <line x1="24" y1="13.4" x2="24" y2="9.8" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
                            <circle class="bot-antenna-dot" cx="24" cy="7.4" r="1.9" fill="currentColor" />
                        </g>
                        <rect class="bot-ear bot-ear-l" x="5.2" y="19" width="5" height="10" rx="2.5" fill="currentColor" />
                        <rect class="bot-ear bot-ear-r" x="37.8" y="19" width="5" height="10" rx="2.5" fill="currentColor" />
                        <rect class="bot-head" x="10" y="13" width="28" height="22" rx="7" fill="currentColor" />
                        <g class="bot-eye bot-eye-l"><circle class="bot-eye-dot" cx="18" cy="22.4" r="2.4" fill="var(--bg-card)" /></g>
                        <g class="bot-eye bot-eye-r"><circle class="bot-eye-dot" cx="30" cy="22.4" r="2.4" fill="var(--bg-card)" /></g>
                        <rect class="bot-mouth" x="20.6" y="27.5" width="6.8" height="1.9" rx=".95" fill="var(--bg-card)" />
                    </svg>
                </span>
            </span>
            <div class="luigi-title">
                <strong>Luigi</strong>
                <span>HW2C Studio 助手</span>
            </div>
            <div class="luigi-acts">
                <!-- Order: select → settings → read (scroll to latest) → view (resize) → exit (close). -->
                <button
                    class="icon-btn"
                    type="button"
                    :title="selectMode ? '退出多选' : '多选消息'"
                    :aria-label="selectMode ? '退出多选' : '多选消息'"
                    :class="{ active: selectMode }"
                    :disabled="!hasMessages"
                    @click="selectMode ? exitSelectMode() : enterSelectMode()"
                >
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <rect x="3" y="5" width="5" height="5" rx="1" />
                        <path d="M12 7h9M3 14h5v5H3zM12 16h9" />
                    </svg>
                </button>
                <button
                    class="icon-btn"
                    type="button"
                    title="用量与上下文统计"
                    aria-label="用量与上下文统计"
                    :class="{ active: showStats }"
                    @click="toggleStats"
                >
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
                    </svg>
                </button>
                <button
                    class="icon-btn"
                    type="button"
                    title="设置"
                    aria-label="设置"
                    @click="toggleSettings"
                >
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <circle cx="12" cy="12" r="3" />
                        <path d="M12 1v6m0 6v6m9.4-9.4h-6m-6 0H3.6m16.2-6.6l-4.2 4.2m-4.2 4.2l-4.2 4.2m12.6 0l-4.2-4.2m-4.2-4.2L5.2 5.2" />
                    </svg>
                </button>
                <button
                    class="icon-btn"
                    type="button"
                    title="滚动到最新"
                    aria-label="滚动到最新"
                    :class="{ 'has-new': unseen }"
                    @click="scrollToLatest"
                >
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1" />
                        <path d="M20.7 4.6v4.9h-4.9" />
                    </svg>
                </button>
                <button
                    class="icon-btn"
                    type="button"
                    :title="expanded ? '恢复尺寸' : '放大窗口'"
                    :aria-label="expanded ? '恢复尺寸' : '放大窗口'"
                    @click="expanded = !expanded"
                >
                    <svg v-if="!expanded" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M4 9V4h5M20 9V4h-5M20 15v5h-5M4 15v5h5" />
                    </svg>
                    <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M9 4v5H4M15 4v5h5M15 20v-5h5M9 20v-5H4" />
                    </svg>
                </button>
                <button
                    class="icon-btn"
                    type="button"
                    title="关闭"
                    aria-label="关闭"
                    @click="closePanel"
                >
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M6 6l12 12M18 6L6 18" />
                    </svg>
                </button>
            </div>
        </header>

        <!-- Multi-select action bar -->
        <div v-if="selectMode" class="select-bar">
            <span class="select-count">已选 {{ selectedCount }} 条</span>
            <button class="sel-act" type="button" @click="toggleSelectAll">
                {{ allSelected ? '取消全选' : '全选' }}
            </button>
            <span class="select-spacer"></span>
            <button class="sel-act" type="button" :disabled="!selectedCount" title="复制完整会话文本（含执行过程、确认卡摘要与结果），可粘贴到外部" @click="copySelected">复制</button>
            <button
                class="sel-act primary"
                type="button"
                :disabled="!selectedCount"
                title="复制为 Markdown（含完整详情），用于粘贴到外部转发"
                @click="forwardSelected"
            >转发</button>
            <button class="sel-act" type="button" @click="exitSelectMode">取消</button>
        </div>

        <!-- LLM Settings Panel -->
        <div v-if="showSettings" class="llm-settings-panel">
            <div class="settings-header">
                <h4>LLM Configuration</h4>
                <button class="close-settings" @click="toggleSettings">&times;</button>
            </div>
            <div class="settings-body">
                <label class="setting-row">
                    <input type="checkbox" v-model="llmConfig.enabled" @change="saveLLMConfig" />
                    <span>Enable LLM mode</span>
                </label>
                <div v-if="llmConfig.enabled" class="settings-fields">
                    <label class="setting-field">
                        <span>Provider</span>
                        <select v-model="llmConfig.provider" @change="onProviderChange">
                            <option value="openai">OpenAI</option>
                            <option value="deepseek">DeepSeek</option>
                            <option value="ollama">Ollama (local)</option>
                            <option value="vllm">vLLM (local)</option>
                        </select>
                    </label>
                    <label class="setting-field">
                        <span>Model</span>
                        <input
                            type="text"
                            v-model="llmConfig.model"
                            :list="currentPreset && currentPreset.models.length ? 'llm-model-options' : undefined"
                            :placeholder="currentPreset?.models[0] || 'model name'"
                            @change="saveLLMConfig"
                        />
                        <datalist id="llm-model-options">
                            <option v-for="m in currentPreset?.models || []" :key="m" :value="m" />
                        </datalist>
                        <span v-if="currentPreset && currentPreset.models.length" class="model-chips">
                            <button
                                v-for="m in currentPreset.models"
                                :key="m"
                                type="button"
                                class="model-chip"
                                :class="{ active: llmConfig.model === m }"
                                @click="pickModel(m)"
                            >{{ m }}</button>
                        </span>
                    </label>
                    <label class="setting-field">
                        <span>API Key</span>
                        <input type="password" v-model="llmConfig.api_key" placeholder="sk-..." @change="saveLLMConfig" />
                    </label>
                    <label class="setting-field">
                        <span>Base URL</span>
                        <input
                            type="text"
                            v-model="llmConfig.base_url"
                            :placeholder="currentPreset?.baseUrl || 'https://api.openai.com/v1'"
                            @change="saveLLMConfig"
                        />
                    </label>
                    <label class="setting-field">
                        <span>Temperature: {{ llmConfig.temperature }}</span>
                        <input type="range" min="0" max="2" step="0.1" v-model.number="llmConfig.temperature" @change="saveLLMConfig" />
                    </label>
                    <div class="server-config-row">
                        <button class="server-btn" type="button" @click="pushToServer">保存到服务端</button>
                        <button class="server-btn" type="button" @click="clearServerConfig">清除服务端配置</button>
                    </div>
                    <p v-if="serverConfig" class="server-status">
                        服务端：<template v-if="serverConfig.source === 'env'">环境变量注入</template><template v-else-if="serverConfig.model">{{ serverConfig.provider }} / {{ serverConfig.model }}<template v-if="serverConfig.has_api_key">（key 已存）</template></template><template v-else>未配置</template>
                    </p>
                    <p v-if="serverMsg" class="settings-note">{{ serverMsg }}</p>
                    <p v-if="isDeepSeek" class="settings-note">
                        DeepSeek 使用 <code>deepseek-flash</code>（推荐）或 <code>deepseek-v4-pro</code>；
                        Luigi 请求固定关闭思考模式，保证工具调用（生成 / 编译 / 烧录提议）稳定且响应更快，
                        此时 Temperature 生效；思考模式默认开启且需在后续请求回传 reasoning_content，与当前对话历史不兼容。
                    </p>
                    <p class="settings-note">
                        LLM 模式使用自然语言理解获得更自然的回答。
                        「保存到服务端」后 API key 仅存于后端内存（重启失效），无需每次请求携带；
                        仅本地保存则每次请求随消息发送。
                    </p>
                </div>
            </div>
        </div>

        <!-- Token usage + context analysis panel -->
        <div v-if="showStats" class="stats-panel">
            <div class="settings-header">
                <h4>用量与上下文统计</h4>
                <button class="close-settings" type="button" aria-label="关闭统计" @click="showStats = false">&times;</button>
            </div>

            <div v-if="stats.lastContext" class="stats-ctx">
                <div class="stats-ctx-head">
                    <span>上下文占用（估算）</span>
                    <strong>
                        {{ fmtTok(stats.lastContext.estimated_prompt_tokens) }} / {{ fmtTok(stats.lastContext.context_window) }} tokens
                        · {{ stats.lastContext.used_pct }}%
                    </strong>
                </div>
                <div class="stats-bar" role="progressbar" :aria-valuenow="stats.lastContext.used_pct" aria-valuemin="0" aria-valuemax="100">
                    <div class="stats-bar-fill" :style="{ width: Math.min(100, stats.lastContext.used_pct) + '%' }"></div>
                </div>
                <ul class="stats-parts">
                    <li v-for="p in ctxParts" :key="p.key">
                        <span class="part-name">{{ p.label }}</span>
                        <span class="part-tokens">{{ fmtTok(p.tokens) }} tok</span>
                        <span class="part-chars">{{ p.chars }} 字符</span>
                    </li>
                </ul>
                <div class="stats-ctx-foot">{{ stats.lastContext.messages }} 条消息；字符/token 为本地估算，实际消耗以 API 返回为准。</div>
            </div>
            <div v-else class="stats-empty">开启 LLM 模式并发送消息后，这里会显示上下文占用分析。</div>

            <div class="stats-grid">
                <div class="stat-cell"><span>请求</span><strong>{{ stats.requests }}</strong></div>
                <div class="stat-cell"><span>模型调用</span><strong>{{ stats.calls }}</strong></div>
                <div class="stat-cell"><span>输入 Tokens</span><strong>{{ fmtTok(stats.prompt_tokens) }}</strong></div>
                <div class="stat-cell"><span>输出 Tokens</span><strong>{{ fmtTok(stats.completion_tokens) }}</strong></div>
                <div class="stat-cell"><span>合计 Tokens</span><strong>{{ fmtTok(stats.total_tokens) }}</strong></div>
                <div class="stat-cell"><span>缓存命中</span><strong>{{ fmtTok(stats.cached_tokens) }}</strong></div>
                <div class="stat-cell"><span>累计耗时</span><strong>{{ fmtMs(stats.duration_ms) }}</strong></div>
                <div class="stat-cell"><span>平均耗时</span><strong>{{ stats.requests ? fmtMs(stats.duration_ms / stats.requests) : '—' }}</strong></div>
            </div>

            <div class="stats-recent-head">
                <span>最近请求</span>
                <button class="stats-clear" type="button" :disabled="!stats.requests && !stats.lastContext" @click="clearStats">清空统计</button>
            </div>
            <ul v-if="stats.records.length" class="stats-records">
                <li v-for="(r, i) in [...stats.records].reverse().slice(0, 8)" :key="i" class="stats-rec">
                    <span class="rec-time">{{ fmtTime(r.at) }}</span>
                    <span class="rec-model">{{ r.model }}</span>
                    <span class="rec-tokens">{{ fmtTok(r.prompt_tokens) }} → {{ fmtTok(r.completion_tokens) }} · {{ fmtTok(r.total_tokens) }}</span>
                    <span class="rec-meta">{{ r.calls }} 次 · {{ fmtMs(r.duration_ms) }}<template v-if="r.estimated"> · 估算</template></span>
                </li>
            </ul>
            <div v-else class="stats-empty small">暂无 LLM 用量记录。</div>
        </div>

        <!-- Message log + minimap rail -->
        <div class="luigi-log-wrap">
            <div ref="logRef" class="luigi-log" @scroll="onLogScroll">
                <div v-if="!hasMessages" class="luigi-intro">
                <strong>Luigi</strong><br />
                我是 HW2C Studio 的内置助手。可以问我当前工程配置：MCU 资源、引脚、外设、
                FreeRTOS 任务、绑定、时钟、Flash 分区，也能诊断约束冲突。<br />
                我能提议执行「生成固件」「下载 YAML」——执行前会给你一张确认卡，点了才生效。<br />
                <span class="muted">烧录硬件、改项目代码、连接 PLC 不在范围内。</span>
                <div class="intro-samples">
                    <button v-for="s in sampleQuestions" :key="s" class="sample-chip" type="button" @click="askSample(s)">{{ s }}</button>
                </div>
            </div>

            <div
                v-for="(msg, index) in messages"
                :key="msg.id"
                class="luigi-msg"
                :data-msg-id="msg.id"
                :class="[
                    msg.role, msg.noticeLevel || '',
                    { selectable: selectMode, selected: selectMode && isSelected(msg.id) },
                ]"
                @click="selectMode && toggleSelect(msg.id)"
            >
                <!-- Multi-select checkbox -->
                <button
                    v-if="selectMode"
                    class="msg-check"
                    :class="{ on: isSelected(msg.id) }"
                    type="button"
                    :aria-pressed="isSelected(msg.id)"
                    :aria-label="isSelected(msg.id) ? '取消选择这条消息' : '选择这条消息'"
                    @click.stop="toggleSelect(msg.id)"
                >
                    <svg v-if="isSelected(msg.id)" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M5 12l5 5 9-10" />
                    </svg>
                </button>
                <!-- Quick copy -->
                <button
                    v-if="!selectMode"
                    class="msg-copy"
                    :class="{ copied: copiedId === msg.id }"
                    type="button"
                    :title="copiedId === msg.id ? '已复制' : '复制消息'"
                    :aria-label="copiedId === msg.id ? '已复制' : '复制消息'"
                    @click.stop="copyMessage(msg)"
                >
                    <svg v-if="copiedId === msg.id" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M5 12l5 5 9-10" />
                    </svg>
                    <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <rect x="9" y="9" width="11" height="11" rx="2" />
                        <path d="M5 15V5a2 2 0 0 1 2-2h10" />
                    </svg>
                </button>

                <!-- Notice card: not something Luigi said — left color bar, stays visible -->
                <template v-if="msg.role === 'notice'">
                    <div class="n-head">
                        <svg v-if="msg.noticeLevel === 'err'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="n-ico" aria-hidden="true">
                            <circle cx="12" cy="12" r="10" /><path d="M12 8v4M12 16h.01" />
                        </svg>
                        <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="n-ico" aria-hidden="true">
                            <circle cx="12" cy="12" r="10" /><path d="M12 16v-4M12 8h.01" />
                        </svg>
                        <span>{{ msg.noticeLevel === 'err' ? '没能完成这一步' : '提示' }}</span>
                        <span v-if="msg.at" class="n-time">{{ fmtTime(msg.at) }}</span>
                    </div>
                    <div class="n-body">{{ msg.text }}</div>
                    <div v-if="msg.count && msg.count > 1" class="n-count">同类提示 ×{{ msg.count }}</div>
                </template>

                <!-- User bubble -->
                <template v-else-if="msg.role === 'user'">
                    <div v-if="showWho(msg, index)" class="msg-who">你 <span class="msg-time">{{ fmtTime(msg.at) }}</span></div>
                    <div class="msg-body">{{ msg.text }}</div>
                </template>

                <!-- Assistant bubble + optional confirmation card -->
                <template v-else>
                    <div v-if="showWho(msg, index)" class="msg-who">Luigi <span class="msg-time">{{ fmtTime(msg.at) }}</span></div>
                    <div class="msg-body rich">{{ msg.text }}</div>

                    <!-- Tool-call trace of the agent turn (collapsed unless a step failed) -->
                    <details
                        v-if="msg.steps && msg.steps.length"
                        class="agent-trace"
                        :open="msg.steps.some(s => s.status === 'error')"
                    >
                        <summary>
                            <span class="trace-title">执行过程</span>
                            <span class="trace-meta">{{ msg.steps.length }} 步<template v-if="msg.steps.some(s => s.status === 'error')"> · 含重试</template><template v-if="msg.usage"> · {{ fmtTok(msg.usage.total_tokens) }} tokens</template></span>
                        </summary>
                        <ol class="agent-steps">
                            <li v-for="(s, i) in msg.steps" :key="i" :class="s.status">
                                <span class="step-dot" aria-hidden="true"></span>
                                <span class="step-label">{{ s.label }}</span>
                                <span v-if="s.duration_ms != null" class="step-time">{{ (s.duration_ms / 1000).toFixed(1) }}s</span>
                                <span v-if="s.summary" class="step-summary">{{ s.summary }}</span>
                            </li>
                        </ol>
                    </details>

                    <!-- Inline confirmation card: shows what will change, confirm/cancel.
                         Title reflects current state — a resolved card must not still say 待确认. -->
                    <div v-if="msg.proposal" class="luigi-card" :class="msg.cardState">
                        <div class="c-title">
                            <template v-if="msg.cardState === 'pending'">待确认 · {{ msg.proposal.label }}</template>
                            <template v-else-if="msg.cardState === 'cancelled'">已取消 · {{ msg.proposal.label }}</template>
                            <template v-else-if="msg.cardState === 'done' && msg.undone">已撤销 · {{ msg.proposal.label }}</template>
                            <template v-else-if="msg.cardState === 'done'">已执行 · {{ msg.proposal.label }}</template>
                            <template v-else-if="msg.cardState === 'error'">执行失败 · {{ msg.proposal.label }}</template>
                            <template v-else>{{ msg.proposal.label }}</template>
                        </div>
                        <div class="c-summary">{{ msg.proposal.summary }}</div>
                        <div v-if="msg.proposal.params?.notes" class="c-note">{{ msg.proposal.params.notes }}</div>
                        <!-- Impact hint only while pending: after resolution it reads as a live warning. -->
                        <div v-if="msg.cardState === 'pending'" class="c-impact">影响：{{ impactOf(msg.proposal) }}</div>

                        <template v-if="msg.cardState === 'pending'">
                            <div class="c-actions">
                                <button class="btn-confirm" type="button" @click="resolveProposal(msg, 'confirm')">确认执行</button>
                                <button class="btn-cancel" type="button" @click="resolveProposal(msg, 'cancel')">取消</button>
                            </div>
                        </template>
                        <div v-else class="c-result">
                            <!-- Title already carries the state; the tag only adds value
                                 for the undone case (neutral, not success green). -->
                            <span v-if="msg.undone" class="state-tag undone">已撤销</span>
                            <span v-if="msg.cardNote" class="c-note">{{ msg.cardNote }}</span>
                            <button
                                v-if="msg.proposal.action === 'apply_config' && msg.undoId && msg.cardState === 'done' && !msg.undone"
                                class="btn-cancel undo-btn"
                                type="button"
                                @click="undoFromCard(msg)"
                            >撤销本次配置</button>
                            <!-- Next-step guidance: a concrete, actionable prompt instead of
                                 a bare status tag. Hidden once undone/cancelled. -->
                            <div
                                v-if="msg.cardState === 'done' && !msg.undone && msg.followUp"
                                class="c-next"
                            >
                                <div class="c-next-text">
                                    <span class="c-next-badge">下一步</span>
                                    <span>{{ msg.followUp.text }}</span>
                                </div>
                                <button
                                    v-if="msg.followUp.action && msg.followUp.label"
                                    class="btn-next"
                                    type="button"
                                    :disabled="msg.followUpBusy"
                                    @click="runFollowUp(msg)"
                                >{{ msg.followUpBusy ? '处理中…' : msg.followUp.label }}</button>
                            </div>
                        </div>
                    </div>
                </template>
            </div>

            <!-- Busy indicator + live progress timeline -->
            <div v-if="busy" class="luigi-msg assistant">
                <div class="msg-who">Luigi</div>
                <div class="msg-body typing">
                    <span class="dot"></span><span class="dot"></span><span class="dot"></span>
                    <span v-if="liveStatus" class="typing-status">{{ liveStatus }}</span>
                </div>
                <ol v-if="liveSteps.length" class="agent-steps live">
                    <li v-for="(s, i) in liveSteps" :key="i" :class="s.status">
                        <span class="step-dot" aria-hidden="true"></span>
                        <span class="step-label">{{ s.label }}</span>
                        <span v-if="s.duration_ms != null" class="step-time">{{ (s.duration_ms / 1000).toFixed(1) }}s</span>
                        <span v-if="s.summary" class="step-summary">{{ s.summary }}</span>
                    </li>
                </ol>
            </div>
            </div>

            <!-- Right-edge message minimap: one tick per message, click to jump -->
            <div v-if="messages.length" class="log-minimap" role="navigation" aria-label="消息定位">
                <div
                    class="minimap-viewport"
                    :style="{ top: minimapViewport.top + '%', height: minimapViewport.height + '%' }"
                ></div>
                <button
                    v-for="t in minimapTicks"
                    :key="t.id"
                    type="button"
                    class="map-tick"
                    :class="[t.role, { active: t.inView }]"
                    :style="{ top: t.topPct + '%' }"
                    :title="t.tip"
                    :aria-label="t.tip"
                    @click="jumpToMessage(t.id)"
                ></button>
            </div>
        </div>

        <!-- Transient action feedback (copy / forward) -->
        <div v-if="toast" class="luigi-toast" role="status">{{ toast }}</div>

        <!-- Composer: one card — input + buttons share one border -->
        <div class="luigi-foot">
            <button
                v-if="!atBottom"
                class="scroll-down-btn"
                type="button"
                title="滚动到最新"
                aria-label="滚动到最新"
                @click="scrollToLatest"
            >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <path d="M12 5v14M6 13l6 6 6-6" />
                </svg>
            </button>

            <!-- Background tasks: pill + popover list -->
            <div v-if="bgTasks.length && (runningBgCount > 0 || showBgTasks)" class="bg-tasks-wrap">
                <button
                    class="bg-pill"
                    :class="{ running: runningBgCount > 0 }"
                    type="button"
                    :aria-expanded="showBgTasks"
                    @click="showBgTasks = !showBgTasks"
                >
                    <svg class="bg-clock" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <circle cx="12" cy="12" r="9" />
                        <path d="M12 7v5l3 2" />
                    </svg>
                    <span>{{ runningBgCount > 0 ? `${runningBgCount} 个后台任务运行中` : `${bgTasks.length} 个后台任务已完成` }}</span>
                    <svg class="bg-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M6 9l6 6 6-6" />
                    </svg>
                </button>
                <div v-if="showBgTasks" class="bg-pop">
                    <div class="bg-pop-head">后台任务</div>
                    <ul class="bg-list">
                        <li v-for="t in bgTasksNewest" :key="t.id" class="bg-item">
                            <span class="bg-dot" :class="t.status" aria-hidden="true"></span>
                            <div class="bg-info">
                                <div class="bg-title" :title="t.title">{{ t.title }}</div>
                                <div class="bg-meta">
                                    <template v-if="t.status === 'running'">运行中 · {{ fmtElapsed(t) }}</template>
                                    <template v-else-if="t.status === 'done'">已完成 · {{ fmtElapsed(t) }}</template>
                                    <template v-else>{{ t.error ? `失败：${t.error}` : '已失败' }}</template>
                                </div>
                            </div>
                            <button v-if="t.status === 'running'" class="bg-act stop" type="button" @click="stopBgTask(t)">停止</button>
                            <button v-else-if="t.messageId != null" class="bg-act" type="button" @click="jumpToBgTask(t)">查看</button>
                        </li>
                    </ul>
                </div>
            </div>

            <div class="luigi-composer" :class="{ focused: false }">
                <textarea
                    ref="inputRef"
                    v-model="inputText"
                    rows="2"
                    placeholder="问点什么，或说「生成固件」…"
                    :disabled="busy"
                    @keydown="onKeydown"
                ></textarea>
                <div class="luigi-tools">
                    <span class="tools-hint">Enter 发送 · Shift+Enter 换行</span>
                    <button
                        class="send-btn"
                        type="button"
                        :disabled="!canSend"
                        :class="{ busy: busy }"
                        aria-label="发送"
                        @click="send"
                    >
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" class="send-ico" aria-hidden="true">
                            <path d="M12 19V5M5 12l7-7 7 7" />
                        </svg>
                    </button>
                </div>
            </div>
        </div>
    </aside>
</template>

<style scoped>
/* ============ LLM Settings Panel ============ */
.llm-settings-panel {
    background: var(--bg-input);
    border-bottom: 1px solid var(--border);
    padding: 0.75rem 1rem;
}
.settings-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.75rem;
}
.settings-header h4 {
    margin: 0;
    font-size: 0.9rem;
    color: var(--text);
}
.close-settings {
    background: none;
    border: none;
    font-size: 1.25rem;
    color: var(--text-dim);
    cursor: pointer;
    padding: 0;
    line-height: 1;
}
.close-settings:hover {
    color: var(--text);
}
.settings-body {
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
}
.setting-row {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.85rem;
    color: var(--text);
    cursor: pointer;
}
.setting-row input[type="checkbox"] {
    width: 16px;
    height: 16px;
    cursor: pointer;
}
.settings-fields {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
}
.setting-field {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
    font-size: 0.8rem;
    color: var(--text-dim);
}
.setting-field input[type="text"],
.setting-field input[type="password"],
.setting-field select {
    padding: 0.4rem 0.6rem;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--text);
    font-size: 0.8rem;
}
.setting-field input[type="range"] {
    width: 100%;
}
.settings-note {
    font-size: 0.75rem;
    color: var(--text-dim);
    margin: 0;
    line-height: 1.4;
}
.model-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 0.3rem;
    margin-top: 0.25rem;
}
.model-chip {
    padding: 1px 7px;
    border: 1px solid var(--border);
    border-radius: 99px;
    background: transparent;
    color: var(--text-dim);
    font-size: 0.68rem;
    cursor: pointer;
}
.model-chip:hover {
    border-color: #3b82f6;
    color: #60a5fa;
}
.model-chip.active {
    border-color: #3b82f6;
    color: #60a5fa;
    background: rgba(59, 130, 246, 0.12);
}
.server-config-row {
    display: flex;
    gap: 0.5rem;
}
.server-btn {
    padding: 0.3rem 0.7rem;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--text);
    cursor: pointer;
    font-size: 0.75rem;
}
.server-btn:hover {
    border-color: var(--accent);
}
.server-status {
    font-size: 0.75rem;
    color: var(--green);
    margin: 0;
}

/* ============ Token usage + context stats panel ============ */
.stats-panel {
    background: var(--bg-input);
    border-bottom: 1px solid var(--border);
    padding: 0.75rem 1rem;
    max-height: 46vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
}
.stats-ctx {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 9px;
    display: flex;
    flex-direction: column;
    gap: 6px;
}
.stats-ctx-head {
    display: flex; align-items: baseline; justify-content: space-between; gap: 8px;
    font-size: 0.72rem; color: var(--text-dim);
}
.stats-ctx-head strong { color: var(--text); font-size: 0.72rem; font-weight: 600; }
.stats-bar {
    height: 6px; border-radius: 3px;
    background: rgba(148, 163, 184, .18);
    overflow: hidden;
}
.stats-bar-fill {
    height: 100%; border-radius: 3px;
    background: linear-gradient(90deg, #3b82f6, #10b981);
    transition: width .2s ease;
}
.stats-parts {
    list-style: none; margin: 0; padding: 0;
    display: grid; grid-template-columns: 1fr 1fr; gap: 2px 10px;
}
.stats-parts li {
    display: flex; align-items: baseline; gap: 6px;
    font-size: 0.68rem; color: var(--text-dim);
}
.part-name { color: var(--text); flex: 1; }
.part-tokens { font-variant-numeric: tabular-nums; color: #93c5fd; }
.part-chars { opacity: .7; font-variant-numeric: tabular-nums; min-width: 46px; text-align: right; }
.stats-ctx-foot { font-size: 0.64rem; color: var(--text-dim); opacity: .75; line-height: 1.5; }
.stats-empty { font-size: 0.72rem; color: var(--text-dim); line-height: 1.6; }
.stats-empty.small { font-size: 0.68rem; }
.stats-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 6px;
}
.stat-cell {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 5px 7px;
    display: flex; flex-direction: column; gap: 2px;
    min-width: 0;
}
.stat-cell span { font-size: 0.62rem; color: var(--text-dim); white-space: nowrap; }
.stat-cell strong { font-size: 0.78rem; color: var(--text); font-variant-numeric: tabular-nums; }
.stats-recent-head {
    display: flex; align-items: center; justify-content: space-between;
    font-size: 0.7rem; color: var(--text-dim); font-weight: 600;
}
.stats-clear {
    border: 1px solid var(--border); border-radius: 4px;
    background: transparent; color: var(--text-dim);
    font-size: 0.65rem; padding: 2px 7px; cursor: pointer;
}
.stats-clear:hover:not(:disabled) { color: var(--red); border-color: var(--red); }
.stats-clear:disabled { opacity: .4; cursor: not-allowed; }
.stats-records {
    list-style: none; margin: 0; padding: 0;
    display: flex; flex-direction: column; gap: 3px;
}
.stats-rec {
    display: flex; align-items: baseline; gap: 7px; flex-wrap: wrap;
    font-size: 0.68rem; color: var(--text-dim);
    padding: 4px 6px; border-radius: 5px;
    background: var(--bg-card);
    border: 1px solid rgba(45, 55, 72, .6);
}
.rec-time { font-variant-numeric: tabular-nums; opacity: .8; }
.rec-model { color: var(--text); font-weight: 600; }
.rec-tokens { color: #93c5fd; font-variant-numeric: tabular-nums; }
.rec-meta { margin-left: auto; opacity: .75; }

/* ============ Floating FAB ============ */
.luigi-fab {
    position: fixed; right: 20px; bottom: 20px; z-index: 55;
    width: 52px; height: 52px; border-radius: 50%;
    display: grid; place-items: center;
    background: var(--bg-card); color: var(--green);
    border: 1px solid var(--border);
    cursor: pointer;
    overflow: visible;
    transition: background .15s ease, border-color .15s ease;
}
.luigi-fab:hover { background: var(--bg-input); border-color: var(--green); }
.luigi-fab.busy { opacity: .6; cursor: progress; }
.luigi-fab.hidden { display: none; }

/* ============ Robot avatar (shared by FAB + drawer badge) ============ */
.luigi-bot {
    display: block; width: 36px; height: 36px;
    animation: bot-bob 3.6s ease-in-out infinite;
}
.bot-svg { display: block; width: 100%; height: 100%; }
.bot-svg * { transform-box: fill-box; transform-origin: center; }

.bot-head, .bot-ear, .bot-eye, .bot-mouth, .bot-antenna, .bot-flame {
    transition: transform .24s cubic-bezier(.34,.8,.3,1), opacity .16s linear;
}

/* Idle: bob + blink + antenna pulse — three non-commensurate periods */
@keyframes bot-bob {
    0%, 100% { transform: translateY(0); }
    50% { transform: translateY(-1.6px); }
}
@keyframes bot-blink {
    0%, 91%, 100% { transform: scaleY(1); }
    93.5% { transform: scaleY(.12); }
}
@keyframes bot-pulse {
    0%, 100% { opacity: .45; transform: scale(.8); }
    50% { opacity: 1; transform: scale(1.15); }
}
.bot-eye-dot { animation: bot-blink 5.4s ease-in-out infinite; }
.bot-antenna-dot { animation: bot-pulse 2.6s ease-in-out infinite; }

.bot-flame { opacity: 0; transform: translateY(-5px) scaleY(.25); }

.luigi-fab:hover .luigi-bot { animation-duration: 1.5s; }
.luigi-fab:hover .bot-antenna-dot { animation-duration: 1.1s; }

/* ---- Transform: robot → rocket (each part interpolates) ---- */
.luigi-fab.is-rocket .bot-head { transform: translateY(-1px) scale(.5357, 1.3636); }
.luigi-fab.is-rocket .bot-ear-l { transform: translate(6px, 10px) rotate(14deg) scale(.92, 1.12); }
.luigi-fab.is-rocket .bot-ear-r { transform: translate(-6px, 10px) rotate(-14deg) scale(.92, 1.12); }
.luigi-fab.is-rocket .bot-eye-l { transform: translate(6px, -.9px) scale(1.55); }
.luigi-fab.is-rocket .bot-eye-r { transform: translate(-6px, -.9px) scale(1.55); }
.luigi-fab.is-rocket .bot-mouth { opacity: 0; transform: scale(.3); }
.luigi-fab.is-rocket .bot-antenna { opacity: 0; transform: translateY(-5px); }
.luigi-fab.is-rocket .bot-eye-dot { animation: none; transform: none; }
.luigi-fab.is-rocket .bot-flame { opacity: 1; transform: none; animation: bot-flicker .16s steps(2) infinite alternate; }

@keyframes bot-flicker {
    from { scale: 1 .88; }
    to { scale: .94 1.06; }
}

/* ---- Launch: crouch then shoot up with trail ---- */
@keyframes bot-launch {
    0% { transform: translateY(0) scale(1); opacity: 1; }
    16% { transform: translateY(4px) scale(.93, 1.03); opacity: 1; }
    70% { opacity: .96; }
    100% { transform: translateY(-78vh) scale(.3) rotate(-8deg); opacity: 0; }
}
.luigi-fab.is-launch {
    animation: bot-launch .58s cubic-bezier(.45, 0, .85, .45) forwards;
    pointer-events: none;
}

.luigi-fab::after {
    content: "";
    position: absolute; left: 50%; top: 80%;
    width: 6px; height: 32vh; margin-left: -3px;
    border-radius: 3px;
    background: linear-gradient(to bottom,
        rgba(16, 185, 129, .6) 0%, rgba(16, 185, 129, .24) 34%, rgba(16, 185, 129, 0) 100%);
    filter: blur(2px);
    transform: scaleY(0); transform-origin: top center;
    opacity: 0; pointer-events: none;
}
@keyframes bot-trail {
    0% { transform: scaleY(0); opacity: 0; }
    25% { transform: scaleY(.45); opacity: .7; }
    100% { transform: scaleY(1); opacity: 0; }
}
.luigi-fab.is-launch::after { animation: bot-trail .58s ease-out forwards; }

/* ---- Landing: reverse, then parts interpolate back to robot ---- */
@keyframes bot-land {
    0% { transform: translateY(-72vh) scale(.28); opacity: 0; }
    55% { opacity: 1; }
    100% { transform: translateY(0) scale(1); opacity: 1; }
}
.luigi-fab.is-landing {
    animation: bot-land .52s cubic-bezier(.2, .9, .3, 1) both;
}

/* ============ Drawer ============ */
.luigi-drawer {
    position: fixed; right: 20px; bottom: 20px; z-index: 55;
    width: 480px; max-width: calc(100vw - 40px);
    height: min(720px, calc(100vh - 40px));
    display: flex; flex-direction: column;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
    transition: width .18s ease, height .18s ease;
    box-shadow: 0 8px 32px rgba(0, 0, 0, .4);
    color-scheme: dark;
}
.luigi-drawer.expanded {
    width: min(860px, calc(100vw - 40px));
    height: calc(100vh - 48px);
}

/* Scrollbars inside the drawer: dark translucent thumb on transparent track so
   the native light bars of the OS don't cut a white stripe into the panel. */
.luigi-drawer * {
    scrollbar-width: thin;
    scrollbar-color: rgba(148, 163, 184, .3) transparent;
}
.luigi-drawer ::-webkit-scrollbar { width: 10px; height: 10px; }
.luigi-drawer ::-webkit-scrollbar-track { background: transparent; }
.luigi-drawer ::-webkit-scrollbar-thumb {
    background: rgba(148, 163, 184, .28);
    border-radius: 6px;
    border: 2px solid transparent;
    background-clip: content-box;
}
.luigi-drawer ::-webkit-scrollbar-thumb:hover {
    background: rgba(148, 163, 184, .48);
    background-clip: content-box;
}
.luigi-drawer ::-webkit-scrollbar-corner { background: transparent; }

/* ---- Header ---- */
.luigi-head {
    display: flex; align-items: center; gap: 10px;
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
}
.luigi-badge {
    flex: none; width: 26px; height: 26px; border-radius: 8px;
    display: grid; place-items: center;
    background: var(--bg-input); color: var(--green);
}
.luigi-badge .luigi-bot { width: 21px; height: 21px; animation: none; }
.luigi-badge .bot-eye-dot,
.luigi-badge .bot-antenna-dot { animation: none; }

.luigi-title { display: flex; flex-direction: column; line-height: 1.25; }
.luigi-title strong { font-size: 13px; font-weight: 600; color: var(--text); }
.luigi-title span { font-size: 11px; color: var(--text-dim); letter-spacing: .04em; }

.luigi-acts { margin-left: auto; display: flex; gap: 6px; }
.icon-btn {
    display: inline-flex; align-items: center; justify-content: center;
    width: 28px; height: 28px; padding: 0;
    border: 1px solid transparent; border-radius: 6px;
    background: transparent; color: var(--text-dim); cursor: pointer;
    transition: all .15s;
}
.icon-btn:hover { color: var(--text); background: var(--bg-input); }
.icon-btn:disabled { opacity: .35; cursor: not-allowed; }
.icon-btn:disabled:hover { color: var(--text-dim); background: transparent; }
.icon-btn.active {
    color: var(--green);
    background: rgba(16, 185, 129, .12);
    border-color: rgba(16, 185, 129, .35);
}
.icon-btn svg { width: 15px; height: 15px; display: block; }

/* ---- Multi-select action bar ---- */
.select-bar {
    display: flex; align-items: center; gap: 6px;
    padding: 6px 12px;
    border-bottom: 1px solid var(--border);
    background: var(--bg-input);
    font-size: 11.5px; color: var(--text-dim);
}
.select-count { font-weight: 600; color: var(--text); margin-right: 2px; }
.select-spacer { flex: 1; }
.sel-act {
    padding: 3px 9px;
    border: 1px solid var(--border); border-radius: 5px;
    background: var(--bg-card); color: var(--text-dim);
    font-size: 11.5px; font-weight: 500; cursor: pointer;
    transition: all .15s;
}
.sel-act:hover:not(:disabled) { color: var(--text); border-color: var(--accent); }
.sel-act.primary {
    background: var(--green); border-color: var(--green);
    color: #fff; font-weight: 600;
}
.sel-act.primary:hover:not(:disabled) { background: #059669; border-color: #059669; color: #fff; }
.sel-act:disabled { opacity: .4; cursor: not-allowed; }
.icon-btn.has-new { position: relative; color: var(--green); }
.icon-btn.has-new::after {
    content: ""; position: absolute; top: 3px; right: 3px;
    width: 6px; height: 6px; border-radius: 50%;
    background: var(--green);
}

/* ---- Message log ---- */
.luigi-log-wrap {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
}
.luigi-log {
    flex: 1; min-width: 0; overflow-y: auto;
    padding: 12px 18px 12px 12px;
    display: flex; flex-direction: column; gap: 14px;
}

/* Right-edge message minimap: ticks per message + current viewport bar */
.log-minimap {
    position: absolute;
    top: 8px; bottom: 8px; right: 2px;
    width: 14px;
    z-index: 3;
    pointer-events: none;
}
.minimap-viewport {
    position: absolute;
    right: 1px;
    width: 2px;
    min-height: 10px;
    border-radius: 2px;
    background: rgba(148, 163, 184, .22);
    pointer-events: none;
    transition: top .05s linear, height .05s linear;
}
.map-tick {
    position: absolute;
    right: 0;
    width: 14px; height: 8px;
    margin: 0; padding: 0;
    border: 0; background: transparent;
    cursor: pointer;
    pointer-events: auto;
    transform: translateY(-50%);
    display: flex; align-items: center; justify-content: flex-end;
}
.map-tick::after {
    content: "";
    display: block;
    width: 7px; height: 2px;
    border-radius: 1px;
    background: var(--text-dim);
    opacity: .45;
    transition: width .12s ease, opacity .12s ease, background .12s ease;
}
.map-tick.user::after { background: #60a5fa; }
.map-tick.notice::after { background: var(--orange); }
.map-tick.active::after { width: 10px; opacity: 1; }
.map-tick:hover::after { width: 12px; opacity: 1; background: var(--green); }
.luigi-intro {
    font-size: 12px; line-height: 1.8; color: var(--text-dim);
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px;
}
.luigi-intro strong { color: var(--text); }
.luigi-intro .muted { color: var(--text-dim); opacity: .75; }

/* Sample question chips — empty state should offer one-tap starts, not just text */
.intro-samples {
    display: flex; flex-wrap: wrap; gap: 6px;
    margin-top: 10px;
}
.sample-chip {
    padding: 4px 10px;
    font: inherit; font-size: 11.5px;
    color: var(--text-dim);
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 99px;
    cursor: pointer;
    transition: all .15s;
}
.sample-chip:hover {
    color: var(--green);
    border-color: var(--green);
    background: rgba(16, 185, 129, .08);
}

.luigi-msg { position: relative; display: flex; flex-direction: column; gap: 4px; }
.msg-who {
    font-size: 11px; font-weight: 600; color: var(--text-dim);
    display: flex; align-items: baseline; gap: 6px;
}
.msg-time { font-weight: 400; font-size: 10px; opacity: .7; font-variant-numeric: tabular-nums; }
.msg-body {
    font-size: 13px; line-height: 1.7; color: var(--text);
    white-space: pre-wrap; word-break: break-word;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 9px 11px;
    max-width: 92%;
}
/* Assistant replies get a slightly brighter text color than dim labels —
   13px --text-dim on --bg-input is below comfortable reading contrast. */
.luigi-msg.assistant .msg-body { color: #e8edf4; }
.luigi-msg.user .msg-body {
    align-self: flex-end;
    background: rgba(59, 130, 246, .12);
    border-color: rgba(59, 130, 246, .35);
}
.luigi-msg.assistant .msg-body { align-self: flex-start; }

/* ---- Quick copy button on every message ---- */
.msg-copy {
    position: absolute; top: 2px; right: 2px;
    display: inline-flex; align-items: center; justify-content: center;
    width: 20px; height: 20px; padding: 0;
    border: 1px solid transparent; border-radius: 5px;
    background: transparent; color: var(--text-dim);
    cursor: pointer; opacity: .45;
    transition: opacity .15s, color .15s, background .15s, border-color .15s;
}
.msg-copy svg { width: 13px; height: 13px; display: block; }
.luigi-msg:hover .msg-copy, .msg-copy:focus-visible { opacity: 1; }
.msg-copy:hover { color: var(--text); background: var(--bg-card); border-color: var(--border); }
.msg-copy.copied { opacity: 1; color: var(--green); }
.luigi-msg.user .msg-body { padding-right: 30px; }
.luigi-msg.notice .n-head { padding-right: 24px; }

/* ---- Multi-select mode ---- */
.luigi-msg.selectable { padding-left: 24px; cursor: pointer; }
.luigi-msg.selectable.notice { padding-left: 30px; }
.luigi-msg.selectable:hover:not(.notice) .msg-body { border-color: rgba(59, 130, 246, .55); }
.luigi-msg.selectable.selected .msg-body {
    border-color: var(--accent);
    box-shadow: 0 0 0 1px rgba(59, 130, 246, .35);
}
.luigi-msg.selectable.notice:hover { border-color: rgba(59, 130, 246, .55); }
.luigi-msg.selectable.selected.notice { border-color: var(--accent); }
.luigi-msg.selectable .luigi-card { pointer-events: none; }
.luigi-msg.selectable .msg-copy { display: none; }
.msg-check {
    position: absolute; left: 0; top: 3px;
    display: grid; place-items: center;
    width: 16px; height: 16px; padding: 0;
    border: 1.5px solid var(--text-dim); border-radius: 4px;
    background: transparent; color: #fff; cursor: pointer;
    transition: all .12s;
}
.msg-check svg { width: 11px; height: 11px; display: block; }
.msg-check:hover { border-color: var(--accent); }
.msg-check.on { background: var(--accent); border-color: var(--accent); }
.luigi-msg.notice .msg-check { top: 11px; left: 8px; }

/* ---- Toast ---- */
.luigi-toast {
    position: absolute; left: 50%; bottom: 128px;
    transform: translateX(-50%);
    padding: 5px 12px; border-radius: 99px;
    background: rgba(15, 20, 30, .94); color: var(--text);
    border: 1px solid var(--border);
    font-size: 11.5px; white-space: nowrap; z-index: 6;
    pointer-events: none;
    box-shadow: 0 4px 16px rgba(0, 0, 0, .35);
}

/* Typing indicator */
.msg-body.typing { display: flex; gap: 4px; padding: 12px 14px; align-items: center; flex-wrap: wrap; }
.msg-body.typing .dot {
    width: 6px; height: 6px; border-radius: 50%;
    background: var(--text-dim);
    animation: typing-bounce 1.2s ease-in-out infinite;
}
.msg-body.typing .dot:nth-child(2) { animation-delay: .15s; }
.msg-body.typing .dot:nth-child(3) { animation-delay: .3s; }
.typing-status {
    margin-left: 6px; font-size: 11.5px; color: var(--text-dim);
    line-height: 1.5;
}
@keyframes typing-bounce {
    0%, 60%, 100% { transform: translateY(0); opacity: .4; }
    30% { transform: translateY(-4px); opacity: 1; }
}

/* ---- Agent tool trace (collapsible details) ---- */
.agent-trace {
    align-self: stretch;
    margin-top: 2px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg-input);
    font-size: 11.5px;
}
.agent-trace > summary {
    list-style: none;
    display: flex; align-items: center; gap: 6px;
    padding: 6px 10px;
    cursor: pointer;
    user-select: none;
}
.agent-trace > summary::-webkit-details-marker { display: none; }
.agent-trace > summary::before {
    content: "▸"; font-size: 9px; color: var(--text-dim);
    transition: transform .12s ease;
}
.agent-trace[open] > summary::before { transform: rotate(90deg); }
.trace-title { font-weight: 600; color: var(--text-dim); }
.trace-meta { margin-left: auto; font-size: 10.5px; color: var(--text-dim); opacity: .8; }

.agent-steps {
    list-style: none; margin: 0; padding: 4px 10px 8px;
    display: flex; flex-direction: column; gap: 5px;
}
.agent-steps.live { padding: 0 2px 2px; }
.agent-steps li {
    display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap;
    color: var(--text-dim); line-height: 1.55;
}
.step-dot {
    flex: none; width: 6px; height: 6px; border-radius: 50%;
    background: var(--text-dim); opacity: .7; transform: translateY(-1px);
}
.agent-steps li.ok .step-dot { background: var(--green); opacity: 1; }
.agent-steps li.error .step-dot { background: var(--red); opacity: 1; }
.step-label { font-weight: 600; color: var(--text); white-space: nowrap; }
.agent-steps li.error .step-label { color: #f87171; }
.step-time {
    font-size: 10px; color: var(--text-dim); opacity: .75;
    font-variant-numeric: tabular-nums;
}
.step-summary { color: var(--text-dim); word-break: break-word; min-width: 0; }
.agent-steps li.error .step-summary { color: #fca5a5; }

/* ---- Notice cards (errors / hints — not Luigi's words) ---- */
.luigi-msg.notice {
    align-self: stretch;
    padding: 9px 11px 10px;
    border: 1px solid var(--border);
    border-left: 3px solid var(--text-dim);
    border-radius: 8px;
    background: var(--bg-input);
}
.luigi-msg.notice.err { border-left-color: var(--red); background: rgba(239, 68, 68, .08); }
.luigi-msg.notice.ok { border-left-color: var(--green); background: rgba(16, 185, 129, .08); }
.n-head {
    display: flex; align-items: center; gap: 6px;
    margin-bottom: 4px;
    font-size: 11px; font-weight: 600; color: var(--text-dim);
}
.luigi-msg.notice.err .n-head { color: #f87171; }
.n-ico { width: 13px; height: 13px; }
.n-time { margin-left: auto; font-weight: 400; font-variant-numeric: tabular-nums; opacity: .7; }
.n-body {
    font-size: 12.5px; line-height: 1.75; color: var(--text-dim);
    white-space: pre-wrap; word-break: break-word;
}
.luigi-msg.notice.err .n-body { color: #f87171; }
.n-count { margin-top: 4px; font-size: 11px; color: var(--text-dim); opacity: .7; }

/* ---- Confirmation card ---- */
.luigi-card {
    align-self: stretch;
    margin-top: 6px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg-input);
    padding: 12px;
    display: flex; flex-direction: column; gap: 8px;
}
.luigi-card.pending { border-color: var(--orange); }
.c-title { font-size: 13px; font-weight: 700; color: var(--text); }
.c-summary { font-size: 12.5px; line-height: 1.7; color: var(--text-dim); }
.c-impact {
    font-size: 11.5px; color: var(--orange);
    padding: 6px 8px; border-radius: 6px;
    background: rgba(245, 158, 11, .1);
    border: 1px solid rgba(245, 158, 11, .3);
}
.c-actions { display: flex; gap: 8px; margin-top: 4px; }
.btn-confirm {
    padding: 6px 14px; border: 0; border-radius: 6px;
    background: var(--green); color: #fff;
    font-size: 12px; font-weight: 600; cursor: pointer;
    transition: background .15s;
}
.btn-confirm:hover { background: #059669; }
.btn-cancel {
    padding: 6px 14px; border: 1px solid var(--border); border-radius: 6px;
    background: transparent; color: var(--text-dim);
    font-size: 12px; font-weight: 600; cursor: pointer;
    transition: all .15s;
}
.btn-cancel:hover { border-color: var(--red); color: var(--red); }
.c-result { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.state-tag {
    font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 99px;
}
.state-tag.cancelled { background: rgba(136, 153, 170, .15); color: var(--text-dim); }
.state-tag.done { background: rgba(16, 185, 129, .15); color: var(--green); }
.state-tag.error { background: rgba(239, 68, 68, .15); color: var(--red); }
.state-tag.undone { background: rgba(136, 153, 170, .15); color: var(--text-dim); }
.c-note { font-size: 11.5px; color: var(--text-dim); }
.undo-btn { height: 22px; padding: 0 8px; font-size: 11px; }
/* Next-step guidance after a completed action */
.c-next {
    flex-basis: 100%;
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    margin-top: 10px; padding: 9px 11px;
    background: rgba(59, 130, 246, .1);
    border: 1px solid rgba(59, 130, 246, .32);
    border-left: 3px solid var(--accent);
    border-radius: 6px;
}
.c-next-text {
    display: flex; align-items: center; gap: 8px;
    font-size: 11.5px; line-height: 1.5; color: var(--text);
}
.c-next-badge {
    flex-shrink: 0; font-size: 10.5px; font-weight: 700; letter-spacing: .02em;
    color: #fff; background: var(--accent);
    padding: 2px 7px; border-radius: 4px;
}
.btn-next {
    flex-shrink: 0; padding: 5px 12px; border: 0; border-radius: 6px;
    background: var(--accent); color: #fff;
    font-size: 11.5px; font-weight: 600; cursor: pointer;
    transition: background .15s;
}
.btn-next:hover:not(:disabled) { background: var(--accent-hover); }
.btn-next:disabled { opacity: .5; cursor: not-allowed; }
.btn-next:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

/* ---- Composer: one card, input + buttons share one border ---- */
.luigi-foot {
    position: relative;
    padding: 10px 12px 12px;
    border-top: 1px solid var(--border);
}

/* Floating scroll-to-latest button (shown when the log is scrolled up) */
.scroll-down-btn {
    position: absolute;
    right: 20px;
    top: -38px;
    z-index: 4;
    width: 28px; height: 28px; padding: 0;
    display: grid; place-items: center;
    border: 1px solid var(--border);
    border-radius: 50%;
    background: var(--bg-card);
    color: var(--text-dim);
    cursor: pointer;
    box-shadow: 0 2px 10px rgba(0, 0, 0, .35);
    transition: color .15s, border-color .15s, background .15s;
}
.scroll-down-btn:hover {
    color: var(--text);
    border-color: var(--accent);
    background: var(--bg-input);
}
.scroll-down-btn svg { width: 14px; height: 14px; display: block; }

/* ---- Background tasks pill + popover ---- */
.bg-tasks-wrap { position: relative; }
.bg-pill {
    display: inline-flex; align-items: center; gap: 5px;
    margin-bottom: 7px;
    padding: 4px 10px;
    border: 1px solid var(--border);
    border-radius: 99px;
    background: var(--bg-input);
    color: var(--text-dim);
    font-size: 11.5px; font-weight: 500;
    cursor: pointer;
    transition: color .15s, border-color .15s, background .15s;
}
.bg-pill:hover { color: var(--text); border-color: var(--accent); }
.bg-pill.running { color: var(--text); }
.bg-clock { width: 12px; height: 12px; display: block; }
.bg-pill.running .bg-clock { color: var(--green); }
.bg-caret { width: 11px; height: 11px; display: block; opacity: .7; }

.bg-pop {
    position: absolute;
    left: 0; right: 0;
    bottom: calc(100% + 2px);
    z-index: 8;
    max-height: 230px;
    overflow-y: auto;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 10px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, .4);
    padding: 6px;
}
.bg-pop-head {
    font-size: 10.5px; font-weight: 700; letter-spacing: .04em;
    color: var(--text-dim);
    padding: 2px 6px 6px;
}
.bg-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
.bg-item {
    display: flex; align-items: center; gap: 7px;
    padding: 5px 6px;
    border-radius: 6px;
}
.bg-item:hover { background: var(--bg-input); }
.bg-dot { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--text-dim); }
.bg-dot.running { background: var(--green); animation: bg-pulse 1.6s ease-in-out infinite; }
@keyframes bg-pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: .35; }
}
.bg-dot.done { background: var(--green); opacity: .6; }
.bg-dot.error { background: var(--red); }
.bg-info { flex: 1; min-width: 0; }
.bg-title {
    font-size: 12px; color: var(--text);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.bg-meta { font-size: 10.5px; color: var(--text-dim); margin-top: 1px; }
.bg-act {
    flex: none;
    padding: 2px 8px;
    border: 1px solid var(--border); border-radius: 5px;
    background: transparent; color: var(--text-dim);
    font-size: 10.5px; font-weight: 600;
    cursor: pointer;
}
.bg-act:hover { color: var(--text); border-color: var(--accent); }
.bg-act.stop:hover { color: var(--red); border-color: var(--red); }
.luigi-composer {
    display: flex; flex-direction: column;
    padding: 8px 8px 7px;
    border: 1px solid var(--border);
    border-radius: 16px;
    background: var(--bg-card);
    transition: border-color .15s ease, box-shadow .15s ease;
}
/* Focus lights the OUTER frame only — inner textarea clears its own border/shadow */
.luigi-composer:focus-within {
    border-color: var(--green);
    box-shadow: 0 0 0 3px rgba(16, 185, 129, .15);
}
.luigi-composer textarea {
    width: 100%; min-height: 64px; resize: none;
    padding: 8px 8px 4px;
    font: inherit; font-size: 13px; line-height: 1.6; color: var(--text);
    background: transparent;
    border: 0; border-radius: 8px; box-shadow: none; outline: none;
    appearance: none;
    overflow-y: hidden;
}
.luigi-composer textarea:focus,
.luigi-composer textarea:focus-visible {
    outline: none; border: 0; box-shadow: none; background: transparent;
}
.luigi-composer textarea::placeholder { color: var(--text-dim); opacity: .7; }
.luigi-composer textarea:disabled { opacity: .6; }

.luigi-tools { display: flex; align-items: center; gap: 2px; padding-top: 4px; }
.tools-hint {
    font-size: 10.5px; color: var(--text-dim); opacity: .6;
    margin-left: 4px;
}
.send-btn {
    display: inline-flex; align-items: center; justify-content: center;
    width: 30px; height: 30px; flex: none;
    margin-left: auto; padding: 0;
    border: 0; border-radius: 50%;
    background: var(--green); color: #fff; cursor: pointer;
    transition: background .15s ease, opacity .15s ease;
}
.send-btn:hover:not(:disabled) { background: #059669; }
/* Empty input → greyed out, not hidden: fixed position avoids "where did the button go" */
.send-btn:disabled { background: var(--border); color: var(--text-dim); cursor: not-allowed; }
.send-btn.busy { opacity: .6; cursor: progress; }
.send-ico { width: 16px; height: 16px; }

/* ---- Narrow screens: full-screen drawer ---- */
@media (max-width: 720px) {
    .luigi-drawer,
    .luigi-drawer.expanded {
        right: 0; bottom: 0; left: 0; top: 0;
        width: 100%; max-width: none; height: 100%;
        border-radius: 0; border: none;
    }
    .luigi-fab { right: 14px; bottom: 14px; }
}

/* ---- Reduced motion: skip all animations ---- */
@media (prefers-reduced-motion: reduce) {
    .luigi-bot, .bot-eye-dot, .bot-antenna-dot, .bot-flame { animation: none !important; }
    .luigi-fab.is-launch, .luigi-fab.is-landing { animation: none !important; }
    .luigi-fab.is-launch::after { animation: none !important; opacity: 0; }
    .luigi-drawer { transition: none; }
    .msg-body.typing .dot { animation: none; }
}
</style>