<script setup lang="ts">
/**
 * FirmwareProjectEditor.vue — an in-app, first-class view for inspecting a
 * generated hw2c project, configuring its CMake build options, and exporting
 * the edited source tree as a zip.
 *
 * It is mounted as a persistent view (kept alive with v-show by the parent),
 * so edits survive switching to other tabs. The `active` prop only drives a
 * CodeMirror re-measure when the view becomes visible again.
 */
import { ref, computed, watch, onBeforeUnmount, nextTick } from 'vue'
import { EditorView, lineNumbers, highlightActiveLine } from '@codemirror/view'
import { EditorState } from '@codemirror/state'
import { cpp } from '@codemirror/lang-cpp'
import { oneDark } from '@codemirror/theme-one-dark'
import {
    unpackProject, packProject, parseBuildOptions, applyBuildOptions, downloadBlob,
    type BuildOptions, type Optimization, type DebugInfo,
} from '../composables/useFirmwareProject'
import FirmwareTreeItem from './FirmwareTreeItem.vue'

const props = defineProps<{
    /** Blob of the generated project zip; null means nothing generated yet. */
    blob: Blob | null
    projectName: string
    mcu?: string
    /** Whether this view is currently visible (drives editor re-measure). */
    active?: boolean
}>()

const emit = defineEmits<{
    (e: 'regenerate'): void
    (e: 'back'): void
}>()

const loading = ref(false)
const loadError = ref('')
const exporting = ref(false)
const applyWarnings = ref<string[]>([])
const confirmRegen = ref(false)
const confirmReset = ref(false)

const files = ref<Map<string, string>>(new Map())
const options = ref<BuildOptions | null>(null)
const initialOptionsJson = ref('')
const selectedPath = ref('')
const searchQuery = ref('')

// CodeMirror
const codeHost = ref<HTMLDivElement | null>(null)
let editor: EditorView | null = null

/* ---- tree -------------------------------------------------------------- */
interface TreeNode {
    name: string
    path: string
    dir: boolean
    children: TreeNode[]
}
function buildTree(paths: string[]): TreeNode[] {
    const root: TreeNode[] = []
    for (const path of [...paths].sort()) {
        const parts = path.split('/')
        let level = root
        let acc = ''
        parts.forEach((part, i) => {
            acc = acc ? acc + '/' + part : part
            let node = level.find(n => n.name === part)
            if (!node) {
                node = { name: part, path: acc, dir: i < parts.length - 1, children: [] }
                level.push(node)
            }
            level = node.children
        })
    }
    const order = (nodes: TreeNode[]): TreeNode[] => {
        nodes.sort((a, b) => (a.dir === b.dir ? a.name.localeCompare(b.name) : a.dir ? -1 : 1))
        nodes.forEach(n => order(n.children))
        return nodes
    }
    return order(root)
}

const tree = computed(() => {
    const q = searchQuery.value.trim().toLowerCase()
    const paths = [...files.value.keys()]
    return buildTree(q ? paths.filter(p => p.toLowerCase().includes(q)) : paths)
})
const selectedContent = computed(() => files.value.get(selectedPath.value) ?? '')
const isDirty = computed(() =>
    options.value !== null && JSON.stringify(options.value) !== initialOptionsJson.value,
)
// Linker script options carry the full CMake path so the select value matches
// what parseBuildOptions reads from CMakeLists.txt.
const linkerCandidates = computed(() =>
    [...files.value.keys()]
        .filter(p => p.endsWith('.ld'))
        .map(p => ({ path: p, value: `\${CMAKE_SOURCE_DIR}/${p}`, label: p })),
)
const totalFiles = computed(() => files.value.size)

/* ---- editor ------------------------------------------------------------ */
function createEditor() {
    if (!codeHost.value) return
    const state = EditorState.create({
        doc: selectedContent.value,
        extensions: [
            lineNumbers(),
            highlightActiveLine(),
            cpp(),
            oneDark,
            EditorState.readOnly.of(true),
            EditorView.editable.of(false),
            EditorView.theme({
                '&': { height: '100%' },
                '.cm-scroller': { overflow: 'auto', fontFamily: '"Cascadia Code", "Fira Code", monospace', fontSize: '12.5px' },
                '.cm-gutters': { backgroundColor: '#1a1f2e', borderRight: '1px solid #2d3748', color: '#556' },
            }),
        ],
    })
    editor = new EditorView({ state, parent: codeHost.value })
}

function syncEditor() {
    if (!editor) return
    if (editor.state.doc.toString() === selectedContent.value) return
    editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: selectedContent.value } })
}

watch(selectedContent, () => nextTick(syncEditor))

function selectFile(path: string) {
    if (!files.value.has(path)) return
    selectedPath.value = path
}

/* ---- lifecycle --------------------------------------------------------- */
async function load() {
    loadError.value = ''
    applyWarnings.value = []
    if (!props.blob) {
        loadError.value = '还没有生成的工程。请先在顶部点击 Generate 生成代码工程。'
        return
    }
    loading.value = true
    try {
        const parsed = await unpackProject(props.blob)
        files.value = parsed
        const opts = parseBuildOptions(parsed)
        options.value = opts
        initialOptionsJson.value = JSON.stringify(opts)
        selectedPath.value = parsed.has('src/main.c') ? 'src/main.c' : ([...parsed.keys()][0] ?? '')
        // The editor host lives behind a v-else that only mounts after loading
        // flips false. Wait two frames so the ref is attached before creating.
        await nextTick()
        requestAnimationFrame(() => requestAnimationFrame(() => {
            if (!editor && codeHost.value) createEditor()
            else editor?.requestMeasure()
        }))
    } catch (e: any) {
        loadError.value = '工程解压失败：' + (e?.message || String(e))
    } finally {
        loading.value = false
    }
}

// Load on mount (blob may already exist) and whenever a new blob arrives.
watch(() => props.blob, (b) => { if (b) load() }, { immediate: true })
// Re-measure CodeMirror when the view becomes visible after being hidden.
watch(() => props.active, (isActive) => {
    if (isActive) requestAnimationFrame(() => editor?.requestMeasure())
})

onBeforeUnmount(() => {
    editor?.destroy()
    editor = null
})

/* ---- options ----------------------------------------------------------- */
function setOpt<K extends keyof BuildOptions>(key: K, value: BuildOptions[K]) {
    if (!options.value) return
    options.value = { ...options.value, [key]: value }
    applyNow()
}

function applyNow() {
    if (!options.value) return
    const result = applyBuildOptions(files.value, options.value)
    files.value = result.files
    applyWarnings.value = result.warnings
}

function setDefinitionsText(text: string) {
    const defs = text.split('\n').map(s => s.trim()).filter(Boolean)
    setOpt('definitions', defs)
}

/** Discard pending edits and restore the options parsed from the generated project. */
function resetOptions() {
    if (!initialOptionsJson.value) return
    if (!confirmReset.value) { confirmReset.value = true; return }
    options.value = JSON.parse(initialOptionsJson.value) as BuildOptions
    applyNow()
    confirmReset.value = false
}

/** Ask before regenerating when there are un-exported edits. */
function requestRegenerate() {
    if (isDirty.value) {
        confirmRegen.value = true
        return
    }
    emit('regenerate')
}
function confirmRegenerate() {
    confirmRegen.value = false
    emit('regenerate')
}

/* ---- export ------------------------------------------------------------ */
async function exportZip() {
    exporting.value = true
    applyWarnings.value = []
    try {
        applyNow()
        const blob = await packProject(files.value)
        downloadBlob(blob, `${props.projectName || 'firmware'}_project.zip`)
    } catch (e: any) {
        applyWarnings.value = ['导出失败：' + (e?.message || String(e))]
    } finally {
        exporting.value = false
    }
}
</script>

<template>
    <div class="fw-editor">
        <div class="fw-head">
            <div class="fw-title-wrap">
                <h1 class="fw-title">固件工程</h1>
                <span class="fw-sub">
                    <template v-if="files.size">
                        {{ projectName || 'firmware' }}<template v-if="mcu"> · {{ mcu }}</template> · {{ totalFiles }} 文件
                    </template>
                    <template v-else>管理生成的固件代码工程、编译选项与导出</template>
                </span>
            </div>
            <div class="fw-head-actions">
                <button type="button" class="fw-btn fw-btn-ghost" @click="emit('back')" title="返回配置工作区">
                    ← 返回配置
                </button>
                <button
                    type="button"
                    class="fw-btn fw-btn-ghost"
                    :disabled="!files.size"
                    @click="requestRegenerate"
                    title="重新生成工程"
                >
                    ↻ 重新生成
                </button>
                <button
                    type="button"
                    class="fw-btn fw-btn-primary"
                    :class="{ 'has-dirty': isDirty }"
                    :disabled="loading || exporting || !!loadError || !files.size"
                    :title="loadError ? '工程未载入，无法导出' : (isDirty ? '有未导出的修改，点击导出后写入 ZIP' : '导出工程源码 ZIP')"
                    @click="exportZip"
                >
                    <span v-if="exporting" class="fw-spinner"></span>
                    {{ exporting ? '导出中…' : (isDirty ? '导出工程 ZIP ●' : '导出工程 ZIP') }}
                </button>
            </div>
        </div>

        <div v-if="confirmRegen" class="fw-confirm" role="alertdialog" aria-label="确认重新生成">
            <span>有尚未导出的编译选项修改。重新生成将丢弃这些修改，是否继续？</span>
            <button type="button" class="fw-btn fw-btn-ghost" @click="confirmRegen = false">取消</button>
            <button type="button" class="fw-btn fw-btn-danger" @click="confirmRegenerate">放弃修改并重新生成</button>
        </div>

        <div v-if="loadError" class="fw-error" role="alert">
            <div class="fw-error-text">
                <span>{{ loadError }}</span>
                <small>生成后可在此持续管理工程源码与编译选项。</small>
            </div>
        </div>

        <div v-else-if="loading" class="fw-loading">
            <span class="fw-spinner"></span> 正在载入工程…
        </div>

        <div v-else-if="!files.size" class="fw-empty">
            <div class="fw-empty-icon" aria-hidden="true">📦</div>
            <div class="fw-empty-title">还没有固件工程</div>
            <p>先在配置工作区加载硬件网表或 YAML，再点击顶部 <b>Generate</b> 生成代码工程。生成后会自动跳转到这里，可随时查看源码、配置编译选项并导出。</p>
            <button type="button" class="fw-btn fw-btn-primary" @click="requestRegenerate">生成固件工程</button>
        </div>

        <div v-else class="fw-body">
            <!-- File tree -->
            <aside class="fw-tree" aria-label="工程文件树">
                <div class="fw-pane-title">工程文件 · {{ totalFiles }}</div>
                <div class="fw-tree-search">
                    <input
                        v-model="searchQuery"
                        type="search"
                        placeholder="筛选文件名…"
                        aria-label="筛选工程文件"
                        spellcheck="false"
                    />
                </div>
                <ul class="fw-tree-list">
                    <li v-for="node in tree" :key="node.path">
                        <FirmwareTreeItem :node="node" :selected="selectedPath" @select="selectFile" />
                    </li>
                    <li v-if="searchQuery && tree.length === 0" class="fw-tree-empty">无匹配文件</li>
                </ul>
            </aside>

            <!-- Code preview -->
            <section class="fw-code" aria-label="代码预览">
                <div class="fw-code-bar">
                    <span class="fw-code-path">{{ selectedPath || '未选择文件' }}</span>
                    <span class="fw-code-ro">只读预览 · 长行可横向滚动</span>
                </div>
                <div ref="codeHost" class="fw-code-host"></div>
            </section>

            <!-- Build options -->
            <aside class="fw-options" aria-label="编译选项">
                <div class="fw-pane-title">
                    编译选项
                    <span v-if="isDirty" class="fw-dirty-dot" title="有未导出的修改">●</span>
                </div>

                <div class="fw-opt-scroll">
                    <fieldset class="fw-group">
                        <legend>Project</legend>
                        <div class="fw-kv"><span>项目名</span><b>{{ projectName || 'firmware' }}</b></div>
                        <div class="fw-kv"><span>工具链</span><b>ARM GCC / Ninja</b></div>
                        <div class="fw-kv"><span>芯片</span><b>{{ mcu || '—' }}</b></div>
                    </fieldset>

                    <fieldset class="fw-group">
                        <legend>Optimization &amp; Debug</legend>
                        <label class="fw-field">
                            <span>优化级别</span>
                            <select :value="options?.optimization" @change="setOpt('optimization', ($event.target as HTMLSelectElement).value as Optimization)">
                                <option value="-O0">-O0（不优化）</option>
                                <option value="-Og">-Og（调试优化）</option>
                                <option value="-O1">-O1</option>
                                <option value="-O2">-O2</option>
                                <option value="-O3">-O3</option>
                                <option value="-Os">-Os（体积）</option>
                            </select>
                        </label>
                        <label class="fw-field">
                            <span>调试信息</span>
                            <select :value="options?.debugInfo" @change="setOpt('debugInfo', ($event.target as HTMLSelectElement).value as DebugInfo)">
                                <option value="-g0">-g0（无）</option>
                                <option value="-g">-g</option>
                                <option value="-g3">-g3（完整）</option>
                            </select>
                        </label>
                        <label class="fw-check">
                            <input type="checkbox" :checked="options?.warnings" @change="setOpt('warnings', ($event.target as HTMLInputElement).checked)" />
                            <span>警告（-Wall -Wextra）</span>
                        </label>
                    </fieldset>

                    <fieldset class="fw-group">
                        <legend>Linking</legend>
                        <label class="fw-check">
                            <input type="checkbox" :checked="options?.floatPrintf" @change="setOpt('floatPrintf', ($event.target as HTMLInputElement).checked)" />
                            <span>浮点 printf/scanf（+6–10 KB）</span>
                        </label>
                        <label class="fw-check">
                            <input type="checkbox" :checked="options?.lto" @change="setOpt('lto', ($event.target as HTMLInputElement).checked)" />
                            <span>链接时优化 -flto</span>
                        </label>
                        <label class="fw-check">
                            <input type="checkbox" :checked="options?.gcSections" @change="setOpt('gcSections', ($event.target as HTMLInputElement).checked)" />
                            <span>段回收 --gc-sections</span>
                        </label>
                        <label class="fw-field">
                            <span>链接脚本</span>
                            <select :value="options?.linkerScript" @change="setOpt('linkerScript', ($event.target as HTMLSelectElement).value)">
                                <option v-for="ld in linkerCandidates" :key="ld.path" :value="ld.value">{{ ld.label }}</option>
                                <option v-if="!linkerCandidates.length" value="">（无 .ld 文件）</option>
                            </select>
                        </label>
                    </fieldset>

                    <fieldset class="fw-group">
                        <legend>Preprocessor Definitions</legend>
                        <label class="fw-field">
                            <span>宏定义（每行一个，长行可横向滚动）</span>
                            <textarea
                                class="fw-defs"
                                :value="options?.definitions.join('\n') || ''"
                                rows="7"
                                wrap="off"
                                spellcheck="false"
                                @change="setDefinitionsText(($event.target as HTMLTextAreaElement).value)"
                            ></textarea>
                        </label>
                    </fieldset>

                    <div v-if="applyWarnings.length" class="fw-warn">
                        <div v-for="(w, i) in applyWarnings" :key="i">⚠ {{ w }}</div>
                    </div>
                </div>

                <div class="fw-opt-foot">
                    <button
                        type="button"
                        :class="['fw-btn', confirmReset ? 'fw-btn-danger' : 'fw-btn-ghost']"
                        :disabled="!isDirty"
                        @click="resetOptions"
                    >{{ confirmReset ? '确认重置？' : '重置修改' }}</button>
                    <span class="fw-hint">修改仅在导出时写入 ZIP；切换标签不会丢失</span>
                </div>
            </aside>
        </div>
    </div>
</template>

<style scoped>
.fw-editor {
    --bg-hover: #2b3444;
    display: flex;
    flex-direction: column;
    width: 100%;
    height: 100%;
    min-height: 0;
    background: var(--bg-card);
    color: var(--text);
    overflow: hidden;
}

.fw-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: 1rem; padding: 0.85rem 1.2rem;
    border-bottom: 1px solid var(--border); flex-shrink: 0;
}
.fw-title-wrap { display: flex; flex-direction: column; gap: 0.2rem; min-width: 0; }
.fw-title { font-size: 1.15rem; margin: 0; }
.fw-sub { font-size: 0.78rem; color: var(--text-dim); }
.fw-head-actions { display: flex; gap: 0.5rem; flex-shrink: 0; }

.fw-btn {
    font: inherit; font-size: 0.85rem; padding: 0.45rem 0.9rem;
    border-radius: 6px; cursor: pointer; border: 1px solid var(--border);
    background: var(--bg-input); color: var(--text);
    display: inline-flex; align-items: center; gap: 0.4rem;
}
.fw-btn:hover:not(:disabled) { border-color: var(--accent); }
.fw-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.fw-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.fw-btn-primary { background: var(--accent); border-color: var(--accent); color: #fff; }
.fw-btn-primary:hover:not(:disabled) { background: var(--accent-hover); }
.fw-btn-ghost { background: transparent; }
.fw-btn-danger { background: var(--red); border-color: var(--red); color: #fff; }
.fw-btn-primary.has-dirty { box-shadow: 0 0 0 1px var(--orange); }

.fw-spinner {
    width: 13px; height: 13px; border-radius: 50%;
    border: 2px solid currentColor; border-top-color: transparent;
    animation: fw-spin 0.7s linear infinite; display: inline-block;
}
@keyframes fw-spin { to { transform: rotate(360deg); } }

.fw-confirm {
    display: flex; align-items: center; gap: 0.75rem; flex-shrink: 0;
    padding: 0.6rem 1.2rem; background: rgba(245, 158, 11, 0.12);
    border-bottom: 1px solid var(--orange); font-size: 0.85rem;
}
.fw-confirm span { flex: 1; }
.fw-error {
    display: flex; align-items: center; justify-content: space-between; gap: 1rem;
    padding: 1rem 1.2rem; color: var(--red); font-size: 0.9rem;
}
.fw-error-text { display: flex; flex-direction: column; gap: 0.35rem; }
.fw-error-text small { color: var(--text-dim); font-size: 0.82rem; }
.fw-loading {
    flex: 1; display: flex; align-items: center; justify-content: center;
    gap: 0.6rem; color: var(--text-dim);
}
.fw-empty {
    flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 0.9rem; text-align: center; padding: 2rem; color: var(--text-dim);
}
.fw-empty-icon { font-size: 2.6rem; opacity: 0.75; }
.fw-empty-title { font-size: 1.25rem; font-weight: 600; color: var(--text); }
.fw-empty p { max-width: 400px; line-height: 1.6; font-size: 0.9rem; }
.fw-empty p b { color: var(--accent); }
.fw-empty-actions { display: flex; gap: 0.6rem; }

.fw-body { flex: 1; display: grid; grid-template-columns: 250px 1fr 300px; min-height: 0; }
.fw-tree, .fw-options { background: var(--bg); min-height: 0; display: flex; flex-direction: column; }
.fw-tree { border-right: 1px solid var(--border); }
.fw-options { border-left: 1px solid var(--border); }
.fw-pane-title {
    padding: 0.6rem 0.8rem; font-size: 0.8rem; font-weight: 600;
    color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.05em;
    border-bottom: 1px solid var(--border); display: flex; align-items: center; gap: 0.4rem;
}
.fw-dirty-dot { color: var(--orange); font-size: 0.7rem; }

.fw-tree-search { padding: 0.5rem 0.6rem; border-bottom: 1px solid var(--border); }
.fw-tree-search input {
    width: 100%; font: inherit; font-size: 0.8rem; padding: 0.35rem 0.5rem;
    background: var(--bg-input); color: var(--text);
    border: 1px solid var(--border); border-radius: 5px;
}
.fw-tree-search input:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.fw-tree-list, .fw-tree-children { list-style: none; margin: 0; padding: 0; }
.fw-tree-list { flex: 1; overflow: auto; padding: 0.4rem 0; }
.fw-tree-empty { padding: 0.6rem; font-size: 0.8rem; color: var(--text-dim); }

.fw-code { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.fw-code-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 1rem;
    padding: 0.45rem 0.8rem; border-bottom: 1px solid var(--border); font-size: 0.8rem;
}
.fw-code-path { color: var(--text); font-family: monospace; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fw-code-ro { color: var(--text); opacity: 0.85; flex-shrink: 0; }
.fw-code-host { flex: 1; min-height: 0; overflow: hidden; }
.fw-code-host :deep(.cm-editor) { height: 100%; }

.fw-opt-scroll { flex: 1; overflow: auto; padding: 0.6rem; display: flex; flex-direction: column; gap: 0.7rem; }
.fw-group {
    border: 1px solid var(--border); border-radius: 6px; padding: 0.55rem 0.7rem 0.7rem;
    margin: 0; display: flex; flex-direction: column; gap: 0.5rem;
}
.fw-group legend { font-size: 0.78rem; font-weight: 600; color: var(--accent); padding: 0 0.3rem; }
.fw-kv { display: flex; justify-content: space-between; gap: 0.6rem; font-size: 0.8rem; }
.fw-kv span { color: var(--text-dim); }
.fw-kv b { font-weight: 500; text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fw-field { display: flex; flex-direction: column; gap: 0.25rem; font-size: 0.8rem; }
.fw-field > span { color: var(--text-dim); }
.fw-field select, .fw-field textarea {
    font: inherit; font-size: 0.82rem; width: 100%;
    background: var(--bg-input); color: var(--text);
    border: 1px solid var(--border); border-radius: 5px; padding: 0.35rem 0.45rem;
}
.fw-field textarea { resize: vertical; font-family: monospace; line-height: 1.45; }
.fw-field textarea.fw-defs { white-space: pre; overflow-x: auto; overflow-wrap: normal; }
.fw-field select:focus-visible, .fw-field textarea:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.fw-check { display: flex; align-items: center; gap: 0.5rem; font-size: 0.8rem; cursor: pointer; }
.fw-check input { accent-color: var(--accent); }
.fw-warn {
    font-size: 0.78rem; color: var(--orange); background: rgba(245, 158, 11, 0.1);
    border: 1px solid var(--orange); border-radius: 5px; padding: 0.5rem 0.6rem;
    display: flex; flex-direction: column; gap: 0.25rem;
}
.fw-opt-foot {
    border-top: 1px solid var(--border); padding: 0.5rem 0.6rem;
    display: flex; align-items: center; gap: 0.5rem; font-size: 0.75rem;
}
.fw-opt-foot .fw-btn { white-space: nowrap; flex-shrink: 0; padding: 0.4rem 0.7rem; }
.fw-hint { color: var(--text); opacity: 0.9; line-height: 1.35; font-size: 0.78rem; }

@media (max-width: 1100px) {
    .fw-body { grid-template-columns: 160px 1fr 240px; }
}
</style>
