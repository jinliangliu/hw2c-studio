<script setup lang="ts">
/**
 * DebugConsole — front-end for /api/debug (pyOCD GDB server + GDB/MI).
 *
 * Hardware access stays server-side. This component only issues explicit
 * user-triggered requests, streams logs/state over SSE, and polls status.
 */
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'

interface Breakpoint {
    breakpoint_id: string
    address: string
    condition?: string | null
    status: string
    note: string
    number: string
    location: string
    gdb_addr: string
    hits: number
}

interface DebugStatus {
    session_id: string
    target: string
    firmware_path?: string | null
    port: number
    status: string
    error: string
    mi_attached: boolean
    cpu_state: string
    program_counter?: string | null
    func?: string | null
    stop_reason?: string | null
    breakpoints: Breakpoint[]
    log_tail: string[]
}

interface SessionStart {
    session_id: string
    target?: string
    status: string
    message: string
    port: number
    mi_attached: boolean
}

interface Probe {
    index: number
    description: string
    uid?: string
}

interface LogLine {
    at: string
    source: string
    text: string
}

const props = defineProps<{ open: boolean; externalSession?: SessionStart | null }>()
const emit = defineEmits<{
    (e: 'close'): void
    (e: 'session-change', session: SessionStart | null): void
    (e: 'status-change', status: DebugStatus | null): void
}>()

class ApiError extends Error {
    readonly status: number
    readonly code: string

    constructor(message: string, status: number, code: string) {
        super(message)
        this.status = status
        this.code = code
    }
}

const TARGET_RE = /^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$/
const ADDRESS_RE = /^(0[xX][0-9a-fA-F]{1,16}|[A-Za-z_][A-Za-z0-9_]{0,127})$/
const MAX_LOGS = 200

const enabled = ref(false)
const checked = ref(false)
const probes = ref<Probe[]>([])
const target = ref('')
const elfPath = ref('')
const confirm = ref(false)
const formErrors = reactive({ target: '', confirm: '' })
const serverError = ref('')
const errorCode = ref('')
const announcement = ref('')
const starting = ref(false)
const busyAction = ref('')
const session = ref<SessionStart | null>(null)
const status = ref<DebugStatus | null>(null)
const logs = ref<LogLine[]>([])
const breakpointAddress = ref('')
const breakpointCondition = ref('')
const breakpointError = ref('')
const streamState = ref<'idle' | 'live' | 'disconnected'>('idle')

const targetInput = ref<HTMLInputElement | null>(null)
const bpAddressInput = ref<HTMLInputElement | null>(null)
let stream: EventSource | null = null
let pollTimer: number | undefined

const canControl = computed(() => !!session.value && status.value?.status === 'running')
const hasSession = computed(() => !!session.value && !!status.value)
const cpuLabel = computed(() => {
    const state = status.value?.cpu_state || 'unknown'
    return state === 'halted' ? '暂停' : state === 'running' ? '运行' : '未知'
})

const STOP_REASONS: Record<string, string> = {
    'breakpoint-hit': '断点命中',
    'end-stepping-range': '单步结束',
    'function-finished': '函数返回',
    'signal-received': '收到信号',
    'exited-normally': '正常退出',
    'exited-signalled': '异常退出',
}

const stopLabel = computed(() => {
    const raw = status.value?.stop_reason || ''
    return raw ? (STOP_REASONS[raw] || raw) : '—'
})

const hitBreakpoint = computed(() => {
    if (status.value?.stop_reason !== 'breakpoint-hit') return null
    return (status.value?.breakpoints || []).find(bp => bp.hits > 0) || null
})

const hitDetail = computed(() => {
    const bp = hitBreakpoint.value
    if (!bp) return ''
    return bp.location && bp.location !== bp.address
        ? `${bp.address}（${bp.location}）`
        : bp.address
})

const errorHint = computed(() => {
    if (errorCode.value === 'E_DEBUG_DISABLED' || errorCode.value === 'E_FORBIDDEN') {
        return '请由管理员设置 HW2C_ENABLE_FLASH=1 并重启后端。'
    }
    if (['E_PROBE', 'E_NOT_FOUND', 'E_GDB_UNAVAILABLE', 'E_TIMEOUT'].includes(errorCode.value)) {
        return '请检查探针连接、驱动与 gdbserver 启动日志，再重新建立会话。'
    }
    return ''
})

function now(): string {
    return new Date().toLocaleTimeString('zh-CN', { hour12: false })
}

function pushLog(text: string, source = 'gdb') {
    if (!text) return
    logs.value.push({ at: now(), source, text })
    if (logs.value.length > MAX_LOGS) logs.value = logs.value.slice(-MAX_LOGS)
}

function say(message: string) {
    announcement.value = message
}

function extractError(value: unknown, fallback: string): ApiError {
    let message = fallback
    let code = ''
    if (value && typeof value === 'object') {
        const detail = (value as { detail?: unknown }).detail
        if (detail && typeof detail === 'object') {
            const d = detail as { message?: unknown; code?: unknown }
            if (typeof d.message === 'string') message = d.message
            if (typeof d.code === 'string') code = d.code
        } else if (typeof detail === 'string') {
            message = detail
        }
    }
    return new ApiError(message, 0, code)
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
    let response: Response
    try {
        response = await fetch(path, {
            ...init,
            headers: init?.body
                ? { 'Content-Type': 'application/json', ...(init.headers || {}) }
                : init?.headers,
        })
    } catch {
        throw new ApiError('无法连接调试服务，请检查后端是否已启动。', 0, 'E_NETWORK')
    }
    if (!response.ok) {
        let payload: unknown = null
        try {
            payload = await response.json()
        } catch { /* non-JSON error body */ }
        const err = extractError(payload, `请求失败（HTTP ${response.status}）`)
        throw new ApiError(err.message, response.status, err.code)
    }
    return await response.json() as T
}

function clearError() {
    serverError.value = ''
    errorCode.value = ''
}

function reportError(error: unknown, prefix = '操作失败') {
    const apiError = error instanceof ApiError
        ? error
        : extractError(null, error instanceof Error ? error.message : String(error))
    serverError.value = `${prefix}：${apiError.message}`
    errorCode.value = apiError.code
    pushLog(`${prefix}：${apiError.message}`, 'studio')
}

async function checkEnabled() {
    try {
        const data = await api<{ probes?: Probe[] }>('/api/debug/probes')
        enabled.value = true
        probes.value = Array.isArray(data.probes) ? data.probes : []
        checked.value = true
    } catch (error) {
        const apiError = error instanceof ApiError ? error : extractError(null, String(error))
        checked.value = true
        if (apiError.status === 403 || apiError.code === 'E_DEBUG_DISABLED' || apiError.code === 'E_FORBIDDEN') {
            enabled.value = false
            clearError()
        } else {
            enabled.value = true
            reportError(error, '枚举探针失败')
        }
    }
}

function validateStart(): boolean {
    formErrors.target = TARGET_RE.test(target.value.trim()) ? '' : '请输入有效的 pyOCD 目标名（字母、数字、点、下划线或连字符）。'
    formErrors.confirm = confirm.value ? '' : '连接目标板前必须显式确认。'
    if (formErrors.target) void targetInput.value?.focus()
    return !formErrors.target && !formErrors.confirm
}

async function startSession() {
    clearError()
    if (!enabled.value || session.value) return
    if (!validateStart()) return
    starting.value = true
    try {
        const created = await api<SessionStart>('/api/debug/session', {
            method: 'POST',
            body: JSON.stringify({
                target: target.value.trim(),
                firmware_path: elfPath.value.trim() || undefined,
                confirm: true,
            }),
        })
        session.value = created
        emit('session-change', created)
        logs.value = []
        pushLog(created.message, 'studio')
        await refreshStatus()
        connectStream()
        startPolling()
        say(`调试会话已连接：${created.message}`)
    } catch (error) {
        reportError(error, '启动会话失败')
    } finally {
        starting.value = false
    }
}

async function refreshStatus(silent = true) {
    if (!session.value) return
    try {
        const data = await api<DebugStatus>(`/api/debug/session/${encodeURIComponent(session.value.session_id)}/status`)
        status.value = data
        emit('status-change', data)
        if (!logs.value.length && Array.isArray(data.log_tail)) {
            data.log_tail.forEach(line => pushLog(line, 'pyocd'))
        }
        if (data.status === 'stopped' || data.status === 'failed') {
            disconnectStream()
            stopPolling()
        }
    } catch (error) {
        if (!silent) reportError(error, '读取状态失败')
        else if (error instanceof ApiError && error.status === 404) {
            disconnectStream()
            stopPolling()
            session.value = null
            status.value = null
            emit('session-change', null)
            emit('status-change', null)
            reportError(error, '会话已失效')
        }
    }
}

function connectStream() {
    if (!session.value || typeof EventSource === 'undefined') return
    disconnectStream()
    streamState.value = 'live'
    stream = new EventSource(`/api/debug/stream/${encodeURIComponent(session.value.session_id)}`)
    stream.addEventListener('connected', () => {
        streamState.value = 'live'
        void refreshStatus()
    })
    stream.addEventListener('log', event => {
        try {
            const data = JSON.parse((event as MessageEvent).data) as { line?: string; source?: string }
            pushLog(String(data.line || ''), data.source || 'gdb')
        } catch { /* ignore malformed stream item */ }
    })
    for (const name of ['stopped', 'running', 'mi-exited', 'thread-selected', 'thread-created', 'thread-exited']) {
        stream.addEventListener(name, event => {
            const raw = (event as MessageEvent).data || '{}'
            pushLog(`${name}: ${raw.slice(0, 240)}`, 'mi')
            void refreshStatus()
        })
    }
    stream.addEventListener('exit', () => {
        disconnectStream()
        stopPolling()
        void refreshStatus()
    })
    stream.addEventListener('error', () => {
        streamState.value = 'disconnected'
        disconnectStream()
        say('实时日志流已断开，已切换为状态轮询。')
    })
}

function disconnectStream() {
    stream?.close()
    stream = null
    if (streamState.value === 'live') streamState.value = 'disconnected'
}

function startPolling() {
    stopPolling()
    pollTimer = window.setInterval(() => void refreshStatus(), 1500)
}

function stopPolling() {
    if (pollTimer !== undefined) {
        window.clearInterval(pollTimer)
        pollTimer = undefined
    }
}

async function action(path: string, label: string) {
    if (!session.value || !canControl.value) return
    clearError()
    busyAction.value = label
    try {
        await api(`/api/debug/session/${encodeURIComponent(session.value.session_id)}/${path}`, { method: 'POST' })
        await refreshStatus(false)
        say(`${label}已执行。`)
    } catch (error) {
        reportError(error, `${label}失败`)
    } finally {
        busyAction.value = ''
    }
}

async function stopSession() {
    if (!session.value) return
    clearError()
    busyAction.value = '停止'
    try {
        await api(`/api/debug/session/${encodeURIComponent(session.value.session_id)}/stop`, { method: 'POST' })
        disconnectStream()
        stopPolling()
        session.value = null
        status.value = null
        emit('session-change', null)
        emit('status-change', null)
        streamState.value = 'idle'
        say('调试会话已停止。')
    } catch (error) {
        reportError(error, '停止会话失败')
    } finally {
        busyAction.value = ''
    }
}

function validateBreakpoint(): boolean {
    breakpointError.value = ADDRESS_RE.test(breakpointAddress.value.trim())
        ? ''
        : '请输入 0x 开头的十六进制地址或 C 符号名。'
    if (breakpointError.value) void bpAddressInput.value?.focus()
    return !breakpointError.value
}

async function addBreakpoint() {
    if (!session.value || !validateBreakpoint()) return
    clearError()
    busyAction.value = '添加断点'
    try {
        await api<Breakpoint>('/api/debug/breakpoint', {
            method: 'POST',
            body: JSON.stringify({
                session_id: session.value.session_id,
                address: breakpointAddress.value.trim(),
                condition: breakpointCondition.value.trim() || undefined,
            }),
        })
        breakpointAddress.value = ''
        breakpointCondition.value = ''
        await refreshStatus(false)
        say('断点已添加。')
    } catch (error) {
        reportError(error, '添加断点失败')
    } finally {
        busyAction.value = ''
    }
}

async function removeBreakpoint(bp: Breakpoint) {
    if (!session.value) return
    clearError()
    try {
        await api(`/api/debug/breakpoint/${encodeURIComponent(bp.breakpoint_id)}?session_id=${encodeURIComponent(session.value.session_id)}`, { method: 'DELETE' })
        await refreshStatus(false)
        say('断点已删除。')
    } catch (error) {
        reportError(error, '删除断点失败')
    }
}

onMounted(() => void checkEnabled())

watch(() => props.open, async open => {
    if (open) {
        await nextTick()
        if (!session.value) targetInput.value?.focus()
        if (session.value) {
            connectStream()
            startPolling()
        }
    } else {
        disconnectStream()
        stopPolling()
    }
})

// A session started by Luigi arrives through props; adopt it and start streaming.
watch(() => props.externalSession, async incoming => {
    if (!incoming || incoming.session_id === session.value?.session_id) return
    session.value = incoming
    target.value = incoming.target || target.value
    logs.value = []
    await refreshStatus()
    connectStream()
    startPolling()
}, { immediate: true })

onUnmounted(() => {
    disconnectStream()
    stopPolling()
})
</script>

<template>
    <div class="debug-console" role="dialog" aria-modal="true" aria-labelledby="debug-console-title" @keydown.esc.stop="emit('close')">
        <div class="debug-console__head">
            <h2 id="debug-console-title">Online Debug</h2>
            <span class="debug-state" :class="{ ready: enabled }">
                {{ !checked ? '检测中' : enabled ? '能力可用' : '调试未启用' }}
            </span>
            <button type="button" class="debug-close" aria-label="关闭调试控制台" @click="emit('close')">×</button>
        </div>

        <div class="debug-console__body">
            <p v-if="!checked" class="debug-note">正在检测本机调试能力…</p>
            <p v-else-if="!enabled" class="debug-alert" role="alert">
                调试通道未启用。需设置 <code>HW2C_ENABLE_FLASH=1</code> 并重启后端；此开关同时保护烧录与调试会话。
            </p>
            <div v-if="serverError" class="debug-alert" role="alert">
                <div>{{ serverError }}</div>
                <div v-if="errorHint" class="debug-help">{{ errorHint }}</div>
            </div>
            <p class="debug-live" role="status" aria-live="polite">{{ announcement }}</p>

            <div class="debug-grid">
                <section class="debug-card" aria-labelledby="dbg-session-title">
                    <h3 id="dbg-session-title">会话</h3>
                    <form novalidate @submit.prevent="startSession">
                        <label for="dbg-target">目标芯片 <span aria-hidden="true">*</span></label>
                        <input
                            id="dbg-target"
                            ref="targetInput"
                            v-model="target"
                            name="target"
                            autocomplete="off"
                            autocapitalize="none"
                            spellcheck="false"
                            placeholder="例如 stm32g0b1ret6"
                            :aria-invalid="!!formErrors.target"
                            :aria-describedby="formErrors.target ? 'dbg-target-error' : 'dbg-target-help'"
                            :disabled="!enabled || !!session"
                            @input="formErrors.target = ''"
                            @blur="formErrors.target = target.trim() && TARGET_RE.test(target.trim()) ? '' : '请输入有效的 pyOCD 目标名。'"
                        />
                        <p id="dbg-target-help" class="debug-help">pyOCD target 名称。</p>
                        <p v-if="formErrors.target" id="dbg-target-error" class="debug-error">{{ formErrors.target }}</p>

                        <label for="dbg-elf">ELF 路径（可选）</label>
                        <input
                            id="dbg-elf"
                            v-model="elfPath"
                            name="firmware_path"
                            autocomplete="off"
                            spellcheck="false"
                            placeholder="用于加载符号，不执行烧录"
                            :disabled="!enabled || !!session"
                        />

                        <label class="debug-check" for="dbg-confirm">
                            <input id="dbg-confirm" v-model="confirm" name="confirm" type="checkbox" :disabled="!enabled || !!session" />
                            <span>我确认连接目标板（将启动 gdbserver）</span>
                        </label>
                        <p v-if="formErrors.confirm" class="debug-error">{{ formErrors.confirm }}</p>

                        <div class="debug-actions">
                            <button type="submit" :class="{ 'debug-primary': !session && enabled }" :disabled="!enabled || !!session || starting">
                                {{ starting ? '正在连接…' : session ? '会话已连接' : serverError ? '重试连接' : '启动会话' }}
                            </button>
                            <progress v-if="starting" class="debug-spinner" aria-label="正在启动调试会话"></progress>
                        </div>
                    </form>

                    <div v-if="probes.length" class="debug-probes">
                        <h4>本机探针</h4>
                        <ul>
                            <li v-for="p in probes" :key="p.index">{{ p.description }} <span v-if="p.uid">· {{ p.uid }}</span></li>
                        </ul>
                    </div>
                </section>

                <section class="debug-card" aria-labelledby="dbg-state-title">
                    <h3 id="dbg-state-title">运行状态</h3>
                    <dl v-if="hasSession" class="debug-facts">
                        <dt>会话</dt><dd class="debug-mono">{{ status?.session_id }}</dd>
                        <dt>GDB 端口</dt><dd>127.0.0.1:{{ status?.port }}</dd>
                        <dt>MI 客户端</dt><dd>{{ status?.mi_attached ? '已连接' : '未连接（断点仅记录）' }}</dd>
                        <dt>CPU</dt><dd><span class="debug-pill" :class="status?.cpu_state">{{ cpuLabel }}</span></dd>
                        <dt>PC</dt><dd class="debug-mono">{{ status?.program_counter || '—' }}</dd>
                        <dt>函数</dt><dd class="debug-mono">{{ status?.func || '—' }}</dd>
                        <dt>停止原因</dt><dd :title="status?.stop_reason || ''">{{ stopLabel }}<span v-if="hitDetail" class="debug-help"> · {{ hitDetail }}</span></dd>
                        <dt>实时流</dt><dd>{{ streamState === 'live' ? '已连接' : streamState === 'disconnected' ? '已断开（轮询中）' : '未启动' }}</dd>
                    </dl>
                    <p v-else class="debug-note">尚未连接调试会话。</p>

                    <div class="debug-actions" role="group" aria-label="执行控制">
                        <button type="button" :class="{ 'debug-primary': status?.cpu_state === 'halted' }" :aria-disabled="!canControl || status?.cpu_state === 'running'" @click="action('continue', '继续')">继续</button>
                        <button type="button" :class="{ 'debug-primary': status?.cpu_state === 'running' }" :aria-disabled="!canControl || status?.cpu_state === 'halted'" @click="action('interrupt', '暂停')">暂停</button>
                        <button type="button" :class="{ 'debug-danger': !!session }" :aria-disabled="!session" @click="stopSession">停止会话</button>
                        <span v-if="busyAction" class="debug-help">{{ busyAction }}中…</span>
                    </div>
                </section>

                <section class="debug-card" aria-labelledby="dbg-breakpoint-title">
                    <h3 id="dbg-breakpoint-title">断点</h3>
                    <form novalidate @submit.prevent="addBreakpoint">
                        <label for="dbg-bp-address">地址或符号 <span aria-hidden="true">*</span></label>
                        <input
                            id="dbg-bp-address"
                            ref="bpAddressInput"
                            v-model="breakpointAddress"
                            name="address"
                            autocomplete="off"
                            autocapitalize="none"
                            spellcheck="false"
                            placeholder="0x08001234 或 main"
                            :class="{ 'debug-invalid': !!breakpointError }"
                            :aria-invalid="!!breakpointError"
                            :aria-describedby="breakpointError ? 'dbg-bp-error' : undefined"
                            :disabled="!session"
                            @input="breakpointError = ''"
                        />
                        <p v-if="breakpointError" id="dbg-bp-error" class="debug-error">{{ breakpointError }}</p>
                        <label for="dbg-bp-condition">条件（可选）</label>
                        <input id="dbg-bp-condition" v-model="breakpointCondition" name="condition" autocomplete="off" placeholder="C 表达式，例如 counter > 10" :disabled="!session" />
                        <div class="debug-actions">
                            <button type="submit" :class="{ 'debug-primary': !!session && ADDRESS_RE.test(breakpointAddress.trim()) }" :aria-disabled="!session || !breakpointAddress.trim()">添加断点</button>
                        </div>
                        <p v-if="!breakpointAddress.trim()" class="debug-help">输入地址或符号后可添加断点。</p>
                    </form>
                    <p v-if="!status?.breakpoints?.length" class="debug-note">当前没有断点。</p>
                    <ul v-else class="debug-bp-list">
                        <li v-for="bp in status.breakpoints" :key="bp.breakpoint_id" :class="{ hit: hitBreakpoint?.breakpoint_id === bp.breakpoint_id }">
                            <div>
                                <span class="debug-mono">{{ bp.address }}</span>
                                <span class="debug-pill" :class="bp.status">{{ bp.status === 'inserted' ? '已生效' : '仅记录' }}</span>
                                <span v-if="bp.condition" class="debug-help">条件：{{ bp.condition }}</span>
                            </div>
                            <div class="debug-help">
                                {{ bp.status === 'inserted' ? `已插入 GDB 断点 #${bp.number || '—'}` : '仅记录，未插入 GDB' }}
                                <span v-if="bp.location"> · {{ bp.location }}</span>
                                <span v-if="bp.hits"> · 命中 {{ bp.hits }} 次</span>
                            </div>
                            <button type="button" :aria-disabled="!session" @click="removeBreakpoint(bp)">删除</button>
                        </li>
                    </ul>
                </section>

                <section class="debug-card debug-log" aria-labelledby="dbg-log-title">
                    <h3 id="dbg-log-title">调试日志 <span class="debug-help">（最近 {{ logs.length }} 条）</span></h3>
                    <ol v-if="logs.length" class="debug-log-list">
                        <li v-for="(line, i) in logs" :key="i">
                            <span class="debug-mono">{{ line.at }}</span>
                            <span class="debug-source">{{ line.source }}</span>
                            <span>{{ line.text }}</span>
                        </li>
                    </ol>
                    <p v-else class="debug-note">启动会话后将显示 gdbserver 与 GDB/MI 输出。</p>
                </section>
            </div>
        </div>
    </div>
</template>

<style scoped>
.debug-console {
    display: flex;
    flex-direction: column;
    max-height: 88vh;
    color: var(--text);
}
.debug-console__head {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.9rem 1.25rem;
    border-bottom: 1px solid var(--border);
}
.debug-console__head h2 { margin: 0; font-size: 1.15rem; }
.debug-state {
    padding: 0.15rem 0.5rem;
    border: 1px solid var(--border);
    border-radius: 999px;
    font-size: 0.75rem;
    color: var(--text-dim);
}
.debug-state.ready { color: var(--green); border-color: var(--green); }
.debug-close {
    margin-inline-start: auto;
    min-width: 32px; min-height: 32px;
    background: transparent; border: 1px solid var(--border);
    border-radius: 6px; color: var(--text-dim); font-size: 1.25rem; cursor: pointer;
}
.debug-console__body { padding: 1rem 1.25rem 1.5rem; overflow-y: auto; scrollbar-width: thin; scrollbar-color: rgba(148, 163, 184, .4) transparent; }
.debug-console__body::-webkit-scrollbar { width: 10px; }
.debug-console__body::-webkit-scrollbar-track { background: transparent; }
.debug-console__body::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, .3); border-radius: 6px; }
.debug-console__body::-webkit-scrollbar-thumb:hover { background: rgba(148, 163, 184, .5); }
.debug-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem; }
.debug-card {
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 0.9rem 1rem;
    min-width: 0;
}
.debug-card h3 { margin: 0 0 0.75rem; font-size: 0.95rem; }
.debug-card h4 { margin: 0.75rem 0 0.35rem; font-size: 0.85rem; }
.debug-card label { display: block; margin-block: 0.6rem 0.25rem; font-size: 0.8rem; color: var(--text-dim); }
.debug-card input[type="text"], .debug-card input:not([type]) {
    width: 100%; min-height: 38px; box-sizing: border-box;
    padding: 0.45rem 0.6rem;
    background: var(--bg-card); color: var(--text);
    border: 1px solid var(--border); border-radius: 5px;
    font: inherit;
}
.debug-check { display: flex !important; align-items: flex-start; gap: 0.5rem; line-height: 1.4; }
.debug-check input { margin-top: 0.2rem; accent-color: var(--green); }
.debug-help { font-size: 0.75rem; color: var(--text-dim); margin: 0.2rem 0; }
.debug-error { font-size: 0.75rem; color: var(--red); margin: 0.2rem 0; }
.debug-alert { padding: 0.6rem 0.8rem; border: 1px solid var(--red); border-radius: 6px; background: rgba(239, 68, 68, 0.1); color: var(--text); font-size: 0.85rem; }
.debug-note { font-size: 0.8rem; color: var(--text-dim); }
.debug-live { min-height: 1.1rem; margin: 0.4rem 0; font-size: 0.8rem; color: var(--green); }
.debug-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; margin-top: 0.8rem; }
.debug-actions button {
    min-height: 34px; padding: 0.4rem 0.8rem;
    border: 1px solid var(--border); border-radius: 5px;
    background: var(--bg-card); color: var(--text); cursor: pointer;
}
.debug-actions button[aria-disabled="true"] { opacity: 0.45; cursor: not-allowed; }
.debug-actions .debug-primary { background: var(--green); border-color: var(--green); color: #fff; }
.debug-actions .debug-danger { color: var(--red); border-color: var(--red); }
.debug-actions button:disabled { opacity: 0.45; cursor: not-allowed; }
.debug-spinner { width: 20px; height: 20px; accent-color: var(--green); }
.debug-facts { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 0.3rem 0.6rem; margin: 0; font-size: 0.8rem; }
.debug-facts dt { color: var(--text-dim); }
.debug-facts dd { margin: 0; overflow-wrap: anywhere; }
.debug-mono { font-family: Consolas, Monaco, monospace; font-size: 0.8rem; }
.debug-pill { font-size: 0.7rem; padding: 0.1rem 0.4rem; border-radius: 999px; border: 1px solid var(--border); color: var(--text-dim); }
.debug-pill.halted { color: var(--text-dim); border-color: var(--border); }
.debug-pill.inserted, .debug-pill.running { color: var(--green); border-color: var(--green); }
.debug-pill.pending, .debug-pill.failed { color: var(--red); border-color: var(--red); }
.debug-bp-list, .debug-probes ul, .debug-log-list { list-style: none; margin: 0.5rem 0 0; padding: 0; }
.debug-bp-list { max-height: 260px; overflow-y: auto; scrollbar-width: thin; scrollbar-color: rgba(148, 163, 184, .4) transparent; }
.debug-bp-list::-webkit-scrollbar { width: 8px; }
.debug-bp-list::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, .3); border-radius: 6px; }
.debug-bp-list li, .debug-log-list li { padding: 0.4rem 0; border-top: 1px solid var(--border); font-size: 0.8rem; }
.debug-bp-list li button { min-height: 28px; margin-top: 0.3rem; padding: 0.2rem 0.6rem; border: 1px solid var(--border); border-radius: 5px; background: var(--bg-card); color: var(--text); cursor: pointer; }
.debug-probes li { font-size: 0.78rem; padding: 0.15rem 0; }
.debug-source { color: var(--accent); margin-inline: 0.4rem; }
.debug-log-list { max-height: 260px; overflow-y: auto; }
.debug-bp-list li.hit { border-inline-start: 3px solid var(--green); padding-inline-start: 0.5rem; }
.debug-card input.debug-invalid { border-color: var(--red); }
.debug-card input:disabled { opacity: 0.5; cursor: not-allowed; }
.debug-card :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
@media (max-width: 760px) {
    .debug-grid { grid-template-columns: 1fr; }
    .debug-log { grid-column: auto; }
}
@media (prefers-reduced-motion: reduce) {
    .debug-spinner { accent-color: var(--text-dim); }
}
</style>
