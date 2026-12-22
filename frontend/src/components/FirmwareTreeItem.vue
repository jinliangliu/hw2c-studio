<script setup lang="ts">
/** Recursive tree node for the firmware project file tree. */
interface TreeNode {
    name: string
    path: string
    dir: boolean
    children: TreeNode[]
}
const props = defineProps<{
    node: TreeNode
    selected: string
}>()
const emit = defineEmits<{ (e: 'select', path: string): void }>()
</script>

<script lang="ts">
import { defineComponent, type PropType } from 'vue'
interface TreeNode {
    name: string
    path: string
    dir: boolean
    children: TreeNode[]
}
export default defineComponent({
    name: 'FirmwareTreeItem',
    props: {
        node: { type: Object as PropType<TreeNode>, required: true },
        selected: { type: String, default: '' },
    },
    emits: ['select'],
    data() {
        return { expanded: true as boolean }
    },
    methods: {
        onActivate() {
            if (this.node.dir) this.expanded = !this.expanded
            else this.$emit('select', this.node.path)
        },
        onSelect(path: string) {
            this.$emit('select', path)
        },
    },
})
</script>

<template>
    <div class="fw-tree-node">
        <button
            type="button"
            class="fw-tree-row"
            :class="{ 'is-selected': selected === node.path, 'is-dir': node.dir }"
            :aria-expanded="node.dir ? expanded : undefined"
            :title="node.path"
            @click="onActivate"
        >
            <span class="fw-tree-caret">{{ node.dir ? (expanded ? '▾' : '▸') : '·' }}</span>
            <span>{{ node.name }}</span>
        </button>
        <ul v-if="node.dir && expanded" class="fw-tree-children">
            <li v-for="child in node.children" :key="child.path">
                <FirmwareTreeItem :node="child" :selected="selected" @select="onSelect" />
            </li>
        </ul>
    </div>
</template>

<style scoped>
.fw-tree-row { --bg-hover: #2b3444; }
.fw-tree-children { list-style: none; margin: 0; padding-left: 0.6rem; }
.fw-tree-row {
    width: 100%; text-align: left; font: inherit; font-size: 0.82rem;
    padding: 0.22rem 0.6rem; border: 0; background: transparent; color: var(--text);
    cursor: pointer; display: flex; gap: 0.35rem; align-items: center;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.fw-tree-row:hover { background: var(--bg-hover); }
.fw-tree-row.is-selected { background: var(--accent); color: #fff; }
.fw-tree-caret { opacity: 0.6; width: 0.8rem; flex-shrink: 0; }
.fw-tree-row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
</style>
