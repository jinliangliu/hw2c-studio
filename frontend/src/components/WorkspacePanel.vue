<script setup lang="ts">
/**
 * WorkspacePanel.vue — user-configurable workspaces + Git version history of
 * generated firmware.
 *
 * A workspace is a local directory. Saving generated firmware writes the hw2c
 * project + six source YAML layers under `<workspace>/projects/<name>/` and
 * commits it to a per-project Git repo, so every generation is a restorable
 * version.
 */
import { ref, computed, onMounted } from 'vue'

interface WorkspaceInfo {
    id: string
    name: string
    path: string
    description: string
    auto_commit: boolean
    commit_template: string
    created_at?: string
}

interface WorkspaceSnapshot {
    active_id: string
    workspaces: WorkspaceInfo[]
    git_available: boolean
    workspace?: WorkspaceInfo
}

interface CommitInfo {
    commit: string
    short: string
    at: string
    author: string
    message: string
}

interface ProjectInfo {
    name: string
    versions: number
    last_commit: CommitInfo | null
}

interface MemoryEntry {
    id: string
    workspace_id: string
    kind: 'fact' | 'decision' | 'constraint' | 'note'
    content: string
    source: string
    created_at: string
}

const props = defineProps<{
    /** Getter returning the current six YAML layers from App state. */
    layers: () => Record<string, string>
}>()

const emit = defineEmits<{
    (e: 'close'): void
    (e: 'changed', snapshot: { active_id: string; workspaces: WorkspaceInfo[] }): void
}>()

// ---- state ----
const loading = ref(true)
const error = ref('')
const workspaces = ref<WorkspaceInfo[]>([])
const activeId = ref('')
const gitAvailable = ref(true)

// workspace create/edit forms
const showCreate = ref(false)
const createForm = ref({ name: '', path: '', description: '', active: false })
const editingId = ref<string | null>(null)
const editForm = ref({ name: '', path: '', description: '', auto_commit: true, commit_template: '' })
const busyWs = ref(false)

// generate + save
const projectName = ref('firmware')
const versionMessage = ref('')
const generating = ref(false)
const genResult = ref<{ ok: boolean; text: string } | null>(null)

// projects + versions
const projects = ref<ProjectInfo[]>([])
const projectsLoading = ref(false)
const selectedProject = ref<string | null>(null)
const versions = ref<CommitInfo[]>([])
const versionsLoading = ref(false)
const restoreTarget = ref<string | null>(null)
const restoring = ref(false)
const actionMsg = ref('')

// persistent project memory
const memoryEntries = ref<MemoryEntry[]>([])
const memoryForm = ref({ kind: 'fact' as MemoryEntry['kind'], content: '' })
const memoryBusy = ref(false)
const memoryMsg = ref('')

const activeWorkspace = computed(() => workspaces.value.find(w => w.id === activeId.value) || null)
const layersReady = computed(() => !!(props.layers().hardware || '').trim())

async function api<T>(url: string, init?: RequestInit): Promise<T> {
    const resp = await fetch(url, {
        headers: { 'Content-Type': 'application/json' },
        ...init,
    })
    if (!resp.ok) {
        let message = `HTTP ${resp.status}`
        try {
            const body = await resp.json()
            const detail = body?.detail
            message = typeof detail === 'string' ? detail : (detail?.message || message)
        } catch { /* non-JSON error */ }
        throw new Error(message)
    }
    return await resp.json() as T
}

function applySnapshot(data: WorkspaceSnapshot) {
    workspaces.value = data.workspaces || []
    activeId.value = data.active_id || ''
    gitAvailable.value = data.git_available !== false
    emit('changed', { active_id: activeId.value, workspaces: workspaces.value })
    void loadMemory()
}

async function refresh() {
    loading.value = true
    error.value = ''
    try {
        const data = await api<WorkspaceSnapshot>('/api/workspaces')
        applySnapshot(data)
        await loadProjects()
    } catch (e: unknown) {
        error.value = e instanceof Error ? e.message : String(e)
    } finally {
        loading.value = false
    }
}

async function loadProjects() {
    if (!activeId.value) {
        projects.value = []
        return
    }
    projectsLoading.value = true
    try {
        const data = await api<{ projects: ProjectInfo[] }>(`/api/workspaces/${activeId.value}/projects`)
        projects.value = data.projects || []
        if (selectedProject.value && !projects.value.some(p => p.name === selectedProject.value)) {
            selectedProject.value = null
            versions.value = []
        }
    } catch (e: unknown) {
        projects.value = []
        error.value = e instanceof Error ? e.message : String(e)
    } finally {
        projectsLoading.value = false
    }
}

// ---- workspace CRUD ----
function openCreate() {
    showCreate.value = true
    editingId.value = null
    createForm.value = { name: '', path: '', description: '', active: false }
}

async function submitCreate() {
    if (busyWs.value || !createForm.value.name.trim()) return
    busyWs.value = true
    error.value = ''
    try {
        const payload: Record<string, unknown> = {
            name: createForm.value.name.trim(),
            description: createForm.value.description.trim(),
            active: createForm.value.active,
        }
        if (createForm.value.path.trim()) payload.path = createForm.value.path.trim()
        const data = await api<WorkspaceSnapshot>('/api/workspaces', {
            method: 'POST', body: JSON.stringify(payload),
        })
        applySnapshot(data)
        showCreate.value = false
        await loadProjects()
    } catch (e: unknown) {
        error.value = e instanceof Error ? e.message : String(e)
    } finally {
        busyWs.value = false
    }
}

function startEdit(ws: WorkspaceInfo) {
    editingId.value = ws.id
    showCreate.value = false
    editForm.value = {
        name: ws.name,
        path: ws.path,
        description: ws.description || '',
        auto_commit: ws.auto_commit !== false,
        commit_template: ws.commit_template || '生成固件 · {time}',
    }
}

async function submitEdit(wsId: string) {
    if (busyWs.value || !editForm.value.name.trim()) return
    busyWs.value = true
    error.value = ''
    try {
        const data = await api<WorkspaceSnapshot>(`/api/workspaces/${wsId}`, {
            method: 'PUT',
            body: JSON.stringify({
                name: editForm.value.name.trim(),
                path: editForm.value.path.trim(),
                description: editForm.value.description.trim(),
                auto_commit: editForm.value.auto_commit,
                commit_template: editForm.value.commit_template,
            }),
        })
        applySnapshot(data)
        editingId.value = null
        await loadProjects()
    } catch (e: unknown) {
        error.value = e instanceof Error ? e.message : String(e)
    } finally {
        busyWs.value = false
    }
}

async function setActive(wsId: string) {
    if (busyWs.value || wsId === activeId.value) return
    busyWs.value = true
    error.value = ''
    try {
        const data = await api<WorkspaceSnapshot>(`/api/workspaces/${wsId}`, {
            method: 'PUT', body: JSON.stringify({ active: true }),
        })
        applySnapshot(data)
        selectedProject.value = null
        versions.value = []
        await loadProjects()
    } catch (e: unknown) {
        error.value = e instanceof Error ? e.message : String(e)
    } finally {
        busyWs.value = false
    }
}

async function removeWorkspace(ws: WorkspaceInfo) {
    if (busyWs.value) return
    if (!window.confirm(`从列表移除工作区「${ws.name}」？磁盘上的文件与 Git 记录不会被删除。`)) return
    busyWs.value = true
    error.value = ''
    try {
        const data = await api<WorkspaceSnapshot>(`/api/workspaces/${ws.id}`, { method: 'DELETE' })
        applySnapshot(data)
        if (selectedProject.value) {
            selectedProject.value = null
            versions.value = []
        }
        await loadProjects()
    } catch (e: unknown) {
        error.value = e instanceof Error ? e.message : String(e)
    } finally {
        busyWs.value = false
    }
}

// ---- generate + git commit ----
async function generateIntoWorkspace() {
    if (generating.value || !activeId.value) return
    const name = projectName.value.trim() || 'firmware'
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(name)) {
        genResult.value = { ok: false, text: '项目名只能包含字母、数字、下划线和 . -，且以字母或数字开头' }
        return
    }
    generating.value = true
    genResult.value = null
    error.value = ''
    try {
        const layers = props.layers()
        const data = await api<{
            project: string; changed: boolean; files: number; versions: number
            commit: CommitInfo | null; project_dir: string
        }>(`/api/workspaces/${activeId.value}/projects/generate`, {
            method: 'POST',
            body: JSON.stringify({
                project_name: name,
                message: versionMessage.value.trim() || undefined,
                hardware_yaml: layers.hardware || '',
                task_yaml: layers.task || '',
                components_yaml: layers.components || '',
                bind_yaml: layers.bind || '',
                params_yaml: layers.params || '',
                pubsub_yaml: layers.pubsub || '',
            }),
        })
        const short = data.commit?.short ? data.commit.short : ''
        genResult.value = {
            ok: true,
            text: data.changed
                ? `已生成 ${data.files} 个文件并提交版本 ${short}（共 ${data.versions} 个版本）${data.commit?.message ? `：${data.commit.message}` : ''}`
                : `内容与最新版本一致，未产生新提交（当前共 ${data.versions} 个版本）`,
        }
        versionMessage.value = ''
        selectedProject.value = data.project
        await loadProjects()
        await loadVersions(data.project)
    } catch (e: unknown) {
        genResult.value = { ok: false, text: e instanceof Error ? e.message : String(e) }
    } finally {
        generating.value = false
    }
}

// ---- versions ----
async function selectProject(name: string) {
    selectedProject.value = name
    restoreTarget.value = null
    await loadVersions(name)
}

async function loadVersions(project: string) {
    if (!activeId.value || !project) return
    versionsLoading.value = true
    actionMsg.value = ''
    try {
        const data = await api<{ versions: CommitInfo[] }>(
            `/api/workspaces/${activeId.value}/projects/${encodeURIComponent(project)}/versions`,
        )
        versions.value = data.versions || []
    } catch (e: unknown) {
        versions.value = []
        actionMsg.value = e instanceof Error ? e.message : String(e)
    } finally {
        versionsLoading.value = false
    }
}

async function confirmRestore(commit: string) {
    if (restoring.value || !activeId.value || !selectedProject.value) return
    restoring.value = true
    actionMsg.value = ''
    try {
        const data = await api<{ restored: string; changed: boolean; versions: number; commit: CommitInfo | null }>(
            `/api/workspaces/${activeId.value}/projects/${encodeURIComponent(selectedProject.value)}/restore`,
            { method: 'POST', body: JSON.stringify({ commit }) },
        )
        actionMsg.value = data.changed
            ? `已恢复到版本 ${data.restored}，并记录为新版本 ${data.commit?.short || ''}（共 ${data.versions} 个版本）。`
            : `当前内容已与版本 ${data.restored} 一致，无需恢复。`
        restoreTarget.value = null
        await loadProjects()
        await loadVersions(selectedProject.value)
    } catch (e: unknown) {
        actionMsg.value = e instanceof Error ? e.message : String(e)
    } finally {
        restoring.value = false
    }
}

async function loadMemory() {
    if (!activeId.value) {
        memoryEntries.value = []
        return
    }
    try {
        const data = await api<{ entries: MemoryEntry[] }>(`/api/workspaces/${activeId.value}/memory`)
        memoryEntries.value = data.entries || []
    } catch {
        memoryEntries.value = []
    }
}

async function addMemory() {
    const content = memoryForm.value.content.trim()
    if (!content || !activeId.value) return
    memoryBusy.value = true
    memoryMsg.value = ''
    try {
        await api(`/api/workspaces/${activeId.value}/memory`, {
            method: 'POST',
            body: JSON.stringify({ content, kind: memoryForm.value.kind, source: 'user' }),
        })
        memoryForm.value.content = ''
        await loadMemory()
        memoryMsg.value = '已保存到当前工作区，后续会话可直接读取。'
    } catch (e: unknown) {
        memoryMsg.value = memoryErrorText(e instanceof Error ? e.message : String(e))
    } finally {
        memoryBusy.value = false
    }
}

async function removeMemory(entry: MemoryEntry) {
    if (!activeId.value) return
    memoryBusy.value = true
    memoryMsg.value = ''
    try {
        await api(`/api/workspaces/${activeId.value}/memory/${entry.id}`, { method: 'DELETE' })
        await loadMemory()
        memoryMsg.value = '已删除该条项目记忆。'
    } catch (e: unknown) {
        memoryMsg.value = memoryErrorText(e instanceof Error ? e.message : String(e))
    } finally {
        memoryBusy.value = false
    }
}

function kindLabel(kind: MemoryEntry['kind']): string {
    return { fact: '事实', decision: '决策', constraint: '约束', note: '备注' }[kind] || kind
}

function memoryErrorText(message: string): string {
    if (/content is required/i.test(message)) return '内容不能为空。'
    if (/exceeds|too long/i.test(message)) return '内容过长，请控制在 1200 字符以内。'
    return message
}

function fmtWhen(iso?: string): string {
    if (!iso) return ''
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return iso
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

onMounted(refresh)
</script>

<template>
    <div class="workspace-panel" role="dialog" aria-label="工作区与版本">
        <header class="ws-head">
            <div>
                <h2>🗂 工作区与版本</h2>
                <p class="ws-sub">配置生成代码的保存目录；每次生成自动写入并用 Git 记录版本，可随时恢复。</p>
            </div>
            <button class="ws-close" type="button" aria-label="关闭" @click="emit('close')">&times;</button>
        </header>

        <div class="ws-body">
            <div v-if="error" class="ws-error" role="alert">{{ error }}</div>
            <div v-if="!gitAvailable" class="ws-warn">
                未检测到 git 可执行文件：可以配置工作区，但生成保存与版本恢复暂不可用。
            </div>
            <div v-if="loading" class="ws-loading">正在读取工作区配置…</div>

            <template v-else>
                <!-- Workspace list -->
                <section class="ws-section">
                    <div class="ws-section-head">
                        <h3>工作区（{{ workspaces.length }}）</h3>
                        <button class="ws-btn primary" type="button" @click="openCreate">＋ 新建工作区</button>
                    </div>

                    <!-- create form -->
                    <div v-if="showCreate" class="ws-form">
                        <div class="ws-form-row">
                            <label>名称<input v-model="createForm.name" type="text" placeholder="例如：电机项目" maxlength="60" /></label>
                            <label>保存目录（可选）<input v-model="createForm.path" type="text" placeholder="留空自动创建在工作区根目录下" /></label>
                        </div>
                        <div class="ws-form-row">
                            <label class="grow">说明<input v-model="createForm.description" type="text" placeholder="用途备注（可选）" maxlength="200" /></label>
                            <label class="ws-check"><input v-model="createForm.active" type="checkbox" />创建后设为当前</label>
                        </div>
                        <div class="ws-form-actions">
                            <button class="ws-btn primary" type="button" :disabled="busyWs || !createForm.name.trim()" @click="submitCreate">创建</button>
                            <button class="ws-btn" type="button" @click="showCreate = false">取消</button>
                        </div>
                    </div>

                    <div v-for="ws in workspaces" :key="ws.id" class="ws-card" :class="{ active: ws.id === activeId }">
                        <!-- edit form -->
                        <template v-if="editingId === ws.id">
                            <div class="ws-form-row">
                                <label>名称<input v-model="editForm.name" type="text" maxlength="60" /></label>
                                <label>保存目录<input v-model="editForm.path" type="text" /></label>
                            </div>
                            <div class="ws-form-row">
                                <label class="grow">说明<input v-model="editForm.description" type="text" maxlength="200" /></label>
                                <label class="grow">提交信息模板
                                    <input v-model="editForm.commit_template" type="text" maxlength="120" placeholder="生成固件 · {time}" />
                                </label>
                            </div>
                            <div class="ws-form-row">
                                <label class="ws-check"><input v-model="editForm.auto_commit" type="checkbox" />生成后自动提交 Git（关闭仅写入文件不提交）</label>
                            </div>
                            <div class="ws-form-actions">
                                <button class="ws-btn primary" type="button" :disabled="busyWs || !editForm.name.trim()" @click="submitEdit(ws.id)">保存</button>
                                <button class="ws-btn" type="button" @click="editingId = null">取消</button>
                            </div>
                        </template>

                        <template v-else>
                            <div class="ws-card-head">
                                <span class="ws-name">{{ ws.name }}</span>
                                <span v-if="ws.id === activeId" class="ws-badge">当前</span>
                                <span class="ws-card-actions">
                                    <button v-if="ws.id !== activeId" class="ws-link" type="button" :disabled="busyWs" @click="setActive(ws.id)">设为当前</button>
                                    <button class="ws-link" type="button" @click="startEdit(ws)">编辑</button>
                                    <button class="ws-link danger" type="button" :disabled="busyWs" @click="removeWorkspace(ws)">移除</button>
                                </span>
                            </div>
                            <div class="ws-path">{{ ws.path }}</div>
                            <div v-if="ws.description" class="ws-desc">{{ ws.description }}</div>
                            <div class="ws-meta">提交模板：{{ ws.commit_template || '生成固件 · {time}' }}</div>
                        </template>
                    </div>
                </section>

                <!-- Generate & save into active workspace -->
                <section v-if="activeWorkspace" class="ws-section">
                    <div class="ws-section-head">
                        <h3>生成并保存到「{{ activeWorkspace.name }}」</h3>
                    </div>
                    <div class="ws-form">
                        <div class="ws-form-row">
                            <label>项目名<input v-model="projectName" type="text" placeholder="firmware" maxlength="64" /></label>
                            <label class="grow">版本说明（可选）<input v-model="versionMessage" type="text" placeholder="留空按提交模板生成" maxlength="180" /></label>
                            <button class="ws-btn primary gen" type="button" :disabled="generating || !layersReady" @click="generateIntoWorkspace">
                                {{ generating ? '生成并提交中…' : '生成并保存' }}
                            </button>
                        </div>
                        <p v-if="!layersReady" class="ws-hint">当前没有已解析的工作区 YAML；请先上传网表/工程并解析后再生成。</p>
                        <p v-else class="ws-hint">
                            将调用 hw2c 生成固件，写入 <code>{{ activeWorkspace.path }}/projects/{{ projectName || 'firmware' }}/</code> 与六层源 YAML，并自动提交为一个 Git 版本。
                        </p>
                        <div v-if="genResult" class="ws-result" :class="{ ok: genResult.ok, err: !genResult.ok }">{{ genResult.text }}</div>
                    </div>
                </section>

                <!-- Persistent project memory -->
                <section v-if="activeWorkspace" class="ws-section" aria-labelledby="memory-title">
                    <div class="ws-section-head">
                        <h3 id="memory-title">项目记忆（持久）</h3>
                        <span class="ws-hint">{{ memoryEntries.length }} 条</span>
                    </div>
                    <form class="ws-form-row memory-form" novalidate @submit.prevent="addMemory">
                        <label>
                            类型
                            <select v-model="memoryForm.kind">
                                <option value="fact">事实</option>
                                <option value="decision">决策</option>
                                <option value="constraint">约束</option>
                                <option value="note">备注</option>
                            </select>
                        </label>
                        <label class="grow">
                            内容
                            <input v-model="memoryForm.content" type="text" maxlength="1200" placeholder="例如：SPI Flash 实际容量 1MB，CS 为 PB12" />
                        </label>
                        <button class="ws-btn primary" type="submit" :disabled="memoryBusy || !memoryForm.content.trim()">保存</button>
                    </form>
                    <p v-if="memoryMsg" class="ws-result err" role="alert">{{ memoryMsg }}</p>
                    <p class="ws-hint">这些条目会随工作区持久化，并在后续会话中注入助手上下文；也可由助手通过确认卡写入。</p>
                    <ul v-if="memoryEntries.length" class="memory-list">
                        <li v-for="entry in memoryEntries" :key="entry.id">
                            <span class="memory-kind">{{ kindLabel(entry.kind) }}</span>
                            <span class="memory-content">{{ entry.content }}</span>
                            <button class="ws-link" type="button" :disabled="memoryBusy" @click="removeMemory(entry)">删除</button>
                        </li>
                    </ul>
                    <p v-else class="ws-empty">当前工作区还没有项目记忆。</p>
                </section>

                <!-- Projects + versions -->
                <section v-if="activeWorkspace" class="ws-section">
                    <div class="ws-section-head">
                        <h3>已生成项目与版本</h3>
                        <button class="ws-btn" type="button" :disabled="projectsLoading" @click="loadProjects">刷新</button>
                    </div>
                    <div v-if="projectsLoading" class="ws-loading">读取项目中…</div>
                    <div v-else-if="!projects.length" class="ws-empty">这个工作区还没有生成记录。点击「生成并保存」创建第一个带 Git 版本的固件工程。</div>
                    <div v-else class="ws-projects">
                        <button
                            v-for="p in projects"
                            :key="p.name"
                            type="button"
                            class="ws-project"
                            :class="{ selected: selectedProject === p.name }"
                            @click="selectProject(p.name)"
                        >
                            <span class="proj-name">{{ p.name }}</span>
                            <span class="proj-meta">{{ p.versions }} 个版本 · {{ p.last_commit ? fmtWhen(p.last_commit.at) : '无提交' }}</span>
                            <span class="proj-msg">{{ p.last_commit?.message || '' }}</span>
                        </button>
                    </div>

                    <div v-if="selectedProject" class="ws-versions">
                        <div class="ws-section-head small">
                            <h4>{{ selectedProject }} · 版本历史</h4>
                            <button class="ws-link" type="button" @click="selectedProject = null">收起</button>
                        </div>
                        <div v-if="actionMsg" class="ws-result ok">{{ actionMsg }}</div>
                        <div v-if="versionsLoading" class="ws-loading">读取版本历史…</div>
                        <div v-else-if="!versions.length" class="ws-empty">暂无版本记录（项目可能在启用 Git 之前生成）。</div>
                        <ul v-else class="ws-version-list">
                            <li v-for="(v, i) in versions" :key="v.commit" class="ws-version" :class="{ latest: i === 0 }">
                                <span class="ver-hash" :title="v.commit">{{ v.short }}</span>
                                <div class="ver-info">
                                    <div class="ver-msg">{{ v.message }}</div>
                                    <div class="ver-meta">{{ fmtWhen(v.at) }} · {{ v.author }}<template v-if="i === 0"> · 最新</template></div>
                                </div>
                                <span class="ver-actions">
                                    <template v-if="restoreTarget === v.commit">
                                        <button class="ws-btn small danger" type="button" :disabled="restoring" @click="confirmRestore(v.commit)">
                                            {{ restoring ? '恢复中…' : '确认恢复' }}
                                        </button>
                                        <button class="ws-link" type="button" @click="restoreTarget = null">取消</button>
                                    </template>
                                    <button v-else class="ws-link" type="button" :disabled="i === 0 || restoring" :title="i === 0 ? '当前最新版本' : '恢复工作区内容到该版本并提交新版本'" @click="restoreTarget = v.commit">恢复此版本</button>
                                </span>
                            </li>
                        </ul>
                        <p class="ws-hint">恢复会把项目文件重置为该版本内容，并追加一条「恢复到版本 …」的新提交，历史不会被改写。</p>
                    </div>
                </section>
            </template>
        </div>
    </div>
</template>

<style scoped>
.workspace-panel {
    width: 100%;
    max-width: 900px;
    max-height: 88vh;
    display: flex;
    flex-direction: column;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 12px;
    box-shadow: 0 12px 40px rgba(0, 0, 0, .55);
    overflow: hidden;
    color: var(--text);
}
.ws-head {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem;
    padding: 14px 18px 12px;
    border-bottom: 1px solid var(--border);
}
.ws-head h2 { margin: 0 0 4px; font-size: 1rem; font-weight: 700; }
.ws-sub { margin: 0; font-size: 0.76rem; color: var(--text-dim); line-height: 1.5; }
.ws-close {
    border: none; background: none; color: var(--text-dim);
    font-size: 1.4rem; line-height: 1; cursor: pointer; padding: 0 2px;
}
.ws-close:hover { color: var(--text); }

.ws-body { padding: 14px 18px 18px; overflow-y: auto; display: flex; flex-direction: column; gap: 16px; }
.ws-loading, .ws-empty { font-size: 0.78rem; color: var(--text-dim); padding: 8px 0; }
.ws-error {
    font-size: 0.78rem; color: #f87171;
    background: rgba(239, 68, 68, .1); border: 1px solid rgba(239, 68, 68, .35);
    border-radius: 6px; padding: 6px 10px;
}
.ws-warn {
    font-size: 0.75rem; color: var(--orange);
    background: rgba(245, 158, 11, .1); border: 1px solid rgba(245, 158, 11, .3);
    border-radius: 6px; padding: 6px 10px;
}

.ws-section { display: flex; flex-direction: column; gap: 8px; }
.ws-section-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.ws-section-head h3 { margin: 0; font-size: 0.82rem; font-weight: 700; color: var(--text-dim); letter-spacing: .02em; }
.ws-section-head.small h4 { margin: 0; font-size: 0.78rem; color: var(--text); }

.ws-btn {
    padding: 5px 11px; border: 1px solid var(--border); border-radius: 6px;
    background: var(--bg-input); color: var(--text);
    font-size: 0.75rem; font-weight: 500; cursor: pointer; transition: all .15s;
    white-space: nowrap;
}
.ws-btn:hover:not(:disabled) { border-color: var(--accent); }
.ws-btn:disabled { opacity: .45; cursor: not-allowed; }
.ws-btn.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
.ws-btn.primary:hover:not(:disabled) { background: var(--accent-hover); border-color: var(--accent-hover); }
.ws-btn.gen { align-self: flex-end; padding: 6px 14px; }
.ws-btn.small { padding: 3px 8px; font-size: 0.7rem; }
.ws-btn.danger { background: rgba(239, 68, 68, .15); border-color: rgba(239, 68, 68, .45); color: #fca5a5; }

.ws-link {
    border: none; background: none; padding: 0 2px;
    font-size: 0.72rem; color: var(--text-dim); cursor: pointer;
}
.ws-link:hover:not(:disabled) { color: var(--accent); text-decoration: underline; }
.ws-link.danger:hover { color: #f87171; }
.ws-link:disabled { opacity: .4; cursor: not-allowed; text-decoration: none; }

.ws-card {
    border: 1px solid var(--border); border-radius: 8px;
    padding: 9px 11px; background: var(--bg-input);
    display: flex; flex-direction: column; gap: 4px;
}
.ws-card.active { border-color: rgba(59, 130, 246, .6); box-shadow: 0 0 0 1px rgba(59, 130, 246, .25); }
.ws-card-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ws-name { font-size: 0.85rem; font-weight: 600; }
.ws-badge {
    font-size: 0.62rem; font-weight: 700; padding: 1px 7px; border-radius: 99px;
    background: rgba(59, 130, 246, .18); color: #93c5fd; border: 1px solid rgba(59, 130, 246, .35);
}
.ws-card-actions { margin-left: auto; display: flex; gap: 8px; }
.ws-path { font-size: 0.7rem; font-family: "Cascadia Code", "Fira Code", monospace; color: var(--text-dim); word-break: break-all; }
.ws-desc { font-size: 0.74rem; color: var(--text-dim); }
.ws-meta { font-size: 0.68rem; color: var(--text-dim); opacity: .75; }

.ws-form {
    border: 1px solid var(--border); border-radius: 8px; background: var(--bg-input);
    padding: 10px 11px; display: flex; flex-direction: column; gap: 8px;
}
.ws-form-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: flex-end; }
.ws-form-row label { display: flex; flex-direction: column; gap: 3px; font-size: 0.7rem; color: var(--text-dim); flex: 1; min-width: 160px; }
.ws-form-row label.grow { flex: 2; }
.ws-form-row label.ws-check { flex-direction: row; align-items: center; gap: 6px; flex: none; font-size: 0.74rem; color: var(--text); padding-bottom: 5px; }
.ws-form-row input[type="text"] {
    padding: 5px 8px; background: var(--bg-card); border: 1px solid var(--border);
    border-radius: 5px; color: var(--text); font-size: 0.78rem;
}
.ws-form-row input[type="text"]:focus { outline: none; border-color: var(--accent); }
.ws-form-row input[type="checkbox"] { width: 14px; height: 14px; }
.ws-form-actions { display: flex; gap: 8px; }
.ws-hint { margin: 0; font-size: 0.7rem; color: var(--text-dim); line-height: 1.55; }
.ws-hint code { background: var(--bg-card); padding: 1px 4px; border-radius: 3px; font-size: 0.68rem; word-break: break-all; }
.ws-result { font-size: 0.76rem; padding: 6px 9px; border-radius: 6px; white-space: pre-wrap; word-break: break-word; }
.ws-result.ok { color: #6ee7b7; background: rgba(16, 185, 129, .1); border: 1px solid rgba(16, 185, 129, .3); }
.ws-result.err { color: #fca5a5; background: rgba(239, 68, 68, .1); border: 1px solid rgba(239, 68, 68, .35); }

.ws-projects { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 8px; }
.ws-project {
    display: flex; flex-direction: column; align-items: flex-start; gap: 3px;
    padding: 8px 10px; text-align: left;
    background: var(--bg-input); border: 1px solid var(--border); border-radius: 8px;
    color: var(--text); cursor: pointer; transition: all .15s;
}
.ws-project:hover { border-color: rgba(59, 130, 246, .55); }
.ws-project.selected { border-color: var(--accent); background: rgba(59, 130, 246, .1); }
.proj-name { font-size: 0.82rem; font-weight: 600; font-family: "Cascadia Code", "Fira Code", monospace; }
.proj-meta { font-size: 0.68rem; color: var(--text-dim); }
.proj-msg { font-size: 0.72rem; color: var(--text-dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }

.ws-versions { display: flex; flex-direction: column; gap: 8px; border: 1px solid var(--border); border-radius: 8px; padding: 10px 11px; background: rgba(15, 20, 30, .35); }
.ws-version-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; max-height: 260px; overflow-y: auto; }
.ws-version {
    display: flex; align-items: center; gap: 9px;
    padding: 6px 8px; border-radius: 6px; border: 1px solid transparent;
}
.ws-version:hover { background: var(--bg-input); }
.ws-version.latest { border-color: rgba(16, 185, 129, .25); background: rgba(16, 185, 129, .05); }
.ver-hash {
    flex: none; font-size: 0.68rem; font-family: "Cascadia Code", "Fira Code", monospace;
    color: #93c5fd; background: rgba(59, 130, 246, .12);
    border-radius: 4px; padding: 2px 6px;
}
.ver-info { flex: 1; min-width: 0; }
.ver-msg { font-size: 0.78rem; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ver-meta { font-size: 0.66rem; color: var(--text-dim); margin-top: 1px; }
.ver-actions { flex: none; display: flex; align-items: center; gap: 6px; }

.memory-form label { display: flex; flex-direction: column; gap: 4px; font-size: 0.72rem; color: var(--text-dim); }
.memory-form select, .memory-form input {
    min-height: 34px; box-sizing: border-box;
    padding: 0.35rem 0.5rem;
    background: var(--bg-card); color: var(--text);
    border: 1px solid var(--border); border-radius: 6px; font: inherit;
}
.memory-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; max-height: 220px; overflow-y: auto; }
.memory-list li { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg-input); }
.memory-kind { flex: none; font-size: 0.66rem; text-transform: uppercase; color: var(--accent); border: 1px solid var(--border); border-radius: 4px; padding: 1px 5px; }
.memory-content { flex: 1; min-width: 0; font-size: 0.76rem; color: var(--text); overflow-wrap: anywhere; }
.memory-list :focus-visible, .memory-form :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
</style>
