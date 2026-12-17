<script setup lang="ts">
/**
 * YamlWorkspace.vue — YAML layer explorer + editor.
 *
 * Left: directory of the six hw2c YAML layers; the active layer expands its
 * top-level key outline (click to jump to that line in the editor).
 * Right: one CodeMirror editor per layer (kept mounted with v-show so undo
 * history and cursor/scroll survive switching).
 */
import { computed, nextTick, ref } from 'vue'
import YamlEditor from './YamlEditor.vue'

type YamlLayer = 'hardware' | 'task' | 'components' | 'bind' | 'params' | 'pubsub'

interface LayerMeta {
    key: YamlLayer
    file: string
    hint: string
}

const LAYERS: LayerMeta[] = [
    { key: 'hardware', file: 'hardware.yaml', hint: 'MCU / 引脚 / 外设 / 时钟' },
    { key: 'task', file: 'task.yaml', hint: 'FreeRTOS 任务 / 状态机' },
    { key: 'components', file: 'components.yaml', hint: '组件模板' },
    { key: 'bind', file: 'bind.yaml', hint: '中断 / 外设分配 / 路由' },
    { key: 'params', file: 'params.yaml', hint: '参数表' },
    { key: 'pubsub', file: 'pubsub.yaml', hint: '发布 / 订阅主题' },
]

const props = defineProps<{
    layers: Record<YamlLayer, string>
    canDownload?: boolean
}>()

const emit = defineEmits<{
    (e: 'update:layer', layer: YamlLayer, value: string): void
    (e: 'download-yaml'): void
}>()

interface OutlineEntry {
    name: string
    line: number
}

interface EditorApi {
    goToLine(line: number): void
    refresh(): void
}

const active = ref<YamlLayer>('hardware')
const sidebarOpen = ref(true)
const editorApis: Partial<Record<YamlLayer, EditorApi>> = {}

function setEditorRef(key: YamlLayer, el: unknown) {
    editorApis[key] = el ? (el as EditorApi) : undefined
}

/** Top-level mapping keys in document order with 1-based line numbers. */
function parseOutline(text: string): OutlineEntry[] {
    const result: OutlineEntry[] = []
    const seen = new Set<string>()
    const lines = (text || '').split('\n')
    for (let i = 0; i < lines.length; i++) {
        const m = /^([A-Za-z_][\w-]*)\s*:(?:\s|$)/.exec(lines[i])
        if (!m || seen.has(m[1])) continue
        seen.add(m[1])
        result.push({ name: m[1], line: i + 1 })
    }
    return result
}

const outlines = computed<Record<YamlLayer, OutlineEntry[]>>(() => {
    const out = {} as Record<YamlLayer, OutlineEntry[]>
    for (const layer of LAYERS) {
        out[layer.key] = parseOutline(props.layers[layer.key] || '')
    }
    return out
})

const lineCounts = computed<Record<YamlLayer, number>>(() => {
    const out = {} as Record<YamlLayer, number>
    for (const layer of LAYERS) {
        const text = props.layers[layer.key] || ''
        out[layer.key] = text ? text.split('\n').length : 0
    }
    return out
})

const activeMeta = computed(
    () => LAYERS.find(l => l.key === active.value) ?? LAYERS[0],
)

function selectLayer(key: YamlLayer) {
    active.value = key
    void nextTick(() => {
        const api = editorApis[key]
        api?.goToLine(1)
        api?.refresh()
    })
}

function jumpTo(key: YamlLayer, line: number) {
    active.value = key
    void nextTick(() => {
        const api = editorApis[key]
        if (api) {
            api.goToLine(line)
            api.refresh()
        } else {
            requestAnimationFrame(() => {
                const api = editorApis[key]
                api?.goToLine(line)
                api?.refresh()
            })
        }
    })
}

function onEditorUpdate(key: YamlLayer, value: string) {
    emit('update:layer', key, value)
}
</script>

<template>
    <div class="yaml-workspace">
        <!-- Directory / outline sidebar -->
        <aside class="yaml-sidebar" :class="{ collapsed: !sidebarOpen }">
            <div class="yaml-sidebar-head">
                <span>目录</span>
                <button
                    class="sidebar-toggle"
                    type="button"
                    :title="sidebarOpen ? '收起目录' : '展开目录'"
                    @click="sidebarOpen = !sidebarOpen"
                >{{ sidebarOpen ? '«' : '»' }}</button>
            </div>
            <nav v-show="sidebarOpen" class="yaml-tree" aria-label="YAML 目录">
                <div v-for="layer in LAYERS" :key="layer.key" class="tree-group">
                    <button
                        type="button"
                        class="tree-file"
                        :class="{ active: active === layer.key, empty: !lineCounts[layer.key] }"
                        :title="layer.hint"
                        @click="selectLayer(layer.key)"
                    >
                        <span class="tree-caret">{{ active === layer.key ? '▾' : '▸' }}</span>
                        <span class="tree-file-name">{{ layer.file }}</span>
                        <span class="tree-file-count">{{ lineCounts[layer.key] || '空' }}</span>
                    </button>
                    <div v-if="active === layer.key" class="tree-keys">
                        <button
                            v-for="entry in outlines[layer.key]"
                            :key="entry.name"
                            type="button"
                            class="tree-key"
                            @click="jumpTo(layer.key, entry.line)"
                        >
                            <span class="tree-key-name">{{ entry.name }}</span>
                            <span class="tree-key-line">{{ entry.line }}</span>
                        </button>
                        <div v-if="!outlines[layer.key].length" class="tree-empty">（无可定位的顶层键）</div>
                    </div>
                </div>
            </nav>
        </aside>

        <!-- Editor area -->
        <div class="yaml-editor-pane">
            <div class="yaml-editor-head">
                <button
                    v-if="!sidebarOpen"
                    class="sidebar-toggle open-inline"
                    type="button"
                    title="展开目录"
                    @click="sidebarOpen = true"
                >目录 »</button>
                <span class="yaml-active-file">{{ activeMeta.file }}</span>
                <span class="yaml-active-hint">{{ activeMeta.hint }}</span>
                <span class="yaml-active-stats">{{ outlines[active].length }} 项 · {{ lineCounts[active] }} 行</span>
                <button
                    v-if="canDownload"
                    type="button"
                    class="yaml-download-btn"
                    title="下载 hardware.yaml (Ctrl+S)"
                    @click="emit('download-yaml')"
                >下载 YAML</button>
            </div>
            <div class="yaml-editors">
                <!--
                  Visibility is driven by the `active` class rather than v-show:
                  v-for wrappers with patchFlag 0 are skipped by Vue's block-tree
                  fast path (only the child editors get patched), so v-show never
                  fires when `active` changes. A dynamic class binding puts the
                  wrapper into the fragment's dynamicChildren and patches it.
                -->
                <div
                    v-for="layer in LAYERS"
                    :key="layer.key"
                    class="yaml-editor-slot"
                    :class="{ 'slot-active': active === layer.key }"
                >
                    <YamlEditor
                        :ref="(el) => setEditorRef(layer.key, el)"
                        :model-value="layers[layer.key]"
                        @update:model-value="(v: string) => onEditorUpdate(layer.key, v)"
                    />
                </div>
            </div>
        </div>
    </div>
</template>

<style scoped>
.yaml-workspace {
    display: flex;
    flex: 1;
    height: calc(100vh - 300px);
    min-height: 460px;
    max-height: 860px;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    overflow: hidden;
    background: var(--bg-card);
}

.yaml-sidebar {
    display: flex;
    flex-direction: column;
    width: 218px;
    min-width: 218px;
    border-right: 1px solid var(--border);
    background: var(--bg-input);
    transition: width 0.15s ease, min-width 0.15s ease;
}
.yaml-sidebar.collapsed {
    width: 34px;
    min-width: 34px;
    border-right: 1px solid var(--border);
}

.yaml-sidebar-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 5px 6px 5px 10px;
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    color: var(--text-dim);
    border-bottom: 1px solid var(--border);
}
.yaml-sidebar.collapsed .yaml-sidebar-head > span {
    display: none;
}

.sidebar-toggle {
    border: none;
    background: transparent;
    color: var(--text-dim);
    cursor: pointer;
    font-size: 0.78rem;
    line-height: 1;
    padding: 2px 4px;
    border-radius: 3px;
}
.sidebar-toggle:hover {
    color: #60a5fa;
    background: rgba(59, 130, 246, 0.12);
}
.sidebar-toggle.open-inline {
    font-size: 0.68rem;
    padding: 2px 6px;
    border: 1px solid var(--border);
}

.yaml-tree {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: 6px 4px 10px;
}

.tree-file {
    display: flex;
    align-items: center;
    gap: 5px;
    width: 100%;
    padding: 4px 6px;
    border: none;
    border-radius: 4px;
    background: transparent;
    color: var(--text);
    font-size: 0.72rem;
    font-family: "Cascadia Code", "Fira Code", monospace;
    cursor: pointer;
    text-align: left;
}
.tree-file:hover {
    background: rgba(148, 163, 184, 0.12);
}
.tree-file.active {
    background: rgba(59, 130, 246, 0.16);
    color: #93c5fd;
}
.tree-file.empty .tree-file-name {
    opacity: 0.5;
}
.tree-caret {
    width: 10px;
    color: var(--text-dim);
    font-size: 0.6rem;
}
.tree-file-name {
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.tree-file-count {
    font-size: 0.6rem;
    color: var(--text-dim);
}

.tree-keys {
    display: flex;
    flex-direction: column;
    gap: 1px;
    margin: 2px 0 6px 14px;
    padding-left: 6px;
    border-left: 1px solid var(--border);
}
.tree-key {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    width: 100%;
    padding: 2px 6px;
    border: none;
    border-radius: 3px;
    background: transparent;
    color: var(--text-dim);
    font-size: 0.68rem;
    font-family: "Cascadia Code", "Fira Code", monospace;
    cursor: pointer;
    text-align: left;
}
.tree-key:hover {
    color: #93c5fd;
    background: rgba(59, 130, 246, 0.1);
}
.tree-key-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.tree-key-line {
    font-size: 0.58rem;
    opacity: 0.65;
}
.tree-empty {
    padding: 3px 6px;
    font-size: 0.65rem;
    color: var(--text-dim);
    opacity: 0.75;
}

.yaml-editor-pane {
    display: flex;
    flex-direction: column;
    flex: 1;
    min-width: 0;
    min-height: 0;
}

.yaml-editor-head {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 4px 10px;
    background: var(--bg-input);
    border-bottom: 1px solid var(--border);
    font-size: 0.68rem;
    color: var(--text-dim);
    min-height: 28px;
}
.yaml-active-file {
    font-family: "Cascadia Code", "Fira Code", monospace;
    font-weight: 700;
    color: var(--text);
}
.yaml-active-hint {
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.yaml-active-stats {
    white-space: nowrap;
    opacity: 0.8;
}
.yaml-download-btn {
    padding: 2px 8px;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: var(--bg-card);
    color: var(--text-dim);
    font-size: 0.65rem;
    font-weight: 600;
    line-height: 1.4;
    cursor: pointer;
    white-space: nowrap;
    transition: background 0.15s, color 0.15s, border-color 0.15s;
}
.yaml-download-btn:hover {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
}

.yaml-editors {
    position: relative;
    flex: 1;
    min-height: 0;
}
.yaml-editor-slot {
    position: absolute;
    inset: 0;
    display: none;
    flex-direction: column;
}
.yaml-editor-slot.slot-active {
    display: flex;
}
</style>
