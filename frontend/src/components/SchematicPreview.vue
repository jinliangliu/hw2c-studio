<script setup lang="ts">
/**
 * SchematicPreview.vue — read-only SVG preview of an EasyEDA Pro schematic.
 *
 * Renders the flattened scene produced by the backend (`schematic` field of
 * /api/parse for .epro2 uploads): symbol graphics, pins, wires and net
 * labels in sheet coordinates. Supports wheel zoom, drag pan and fit.
 */
import { computed, ref, watch } from 'vue'
import type { SchematicScene } from '../api'

const props = defineProps<{
    scene: SchematicScene
}>()

interface ViewBox { x: number; y: number; w: number; h: number }

const PAD = 60
const view = ref<ViewBox>({ x: 0, y: 0, w: 100, h: 100 })
const dragging = ref(false)
const stageRef = ref<HTMLElement | null>(null)

function fit() {
    const b = props.scene.bounds
    const w = Math.max(b.maxX - b.minX, 1) + PAD * 2
    const h = Math.max(b.maxY - b.minY, 1) + PAD * 2
    view.value = { x: b.minX - PAD, y: b.minY - PAD, w, h }
}

watch(() => props.scene, fit, { immediate: true })

const viewBoxAttr = computed(
    () => `${view.value.x} ${view.value.y} ${view.value.w} ${view.value.h}`,
)

function zoomAt(factor: number, cx?: number, cy?: number) {
    const v = view.value
    const px = cx ?? v.x + v.w / 2
    const py = cy ?? v.y + v.h / 2
    const w = Math.min(Math.max(v.w / factor, 20), 40000)
    const scale = w / v.w
    view.value = {
        x: px - (px - v.x) * scale,
        y: py - (py - v.y) * scale,
        w,
        h: v.h * scale,
    }
}

function zoomBy(factor: number) {
    zoomAt(factor)
}

/** Sheet units per CSS pixel for the current viewBox + stage size. */
function unitsPerPixel(el: HTMLElement): number {
    const rect = el.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return 1
    const k = Math.min(rect.width / view.value.w, rect.height / view.value.h)
    return k > 0 ? 1 / k : 1
}

function onWheel(e: WheelEvent) {
    const el = stageRef.value
    if (!el) return
    const rect = el.getBoundingClientRect()
    const v = view.value
    const k = Math.min(rect.width / v.w, rect.height / v.h)
    if (k <= 0) return
    const ox = (rect.width - v.w * k) / 2
    const oy = (rect.height - v.h * k) / 2
    const cx = v.x + (e.clientX - rect.left - ox) / k
    const cy = v.y + (e.clientY - rect.top - oy) / k
    zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, cx, cy)
}

const dragStart = ref<{ px: number; py: number; vx: number; vy: number } | null>(null)

function onPointerDown(e: PointerEvent) {
    if (e.button !== 0 || !stageRef.value) return
    stageRef.value.setPointerCapture(e.pointerId)
    dragStart.value = { px: e.clientX, py: e.clientY, vx: view.value.x, vy: view.value.y }
    dragging.value = true
}

function onPointerMove(e: PointerEvent) {
    const d = dragStart.value
    const el = stageRef.value
    if (!d || !el) return
    const upp = unitsPerPixel(el)
    view.value = {
        ...view.value,
        x: d.vx - (e.clientX - d.px) * upp,
        y: d.vy - (e.clientY - d.py) * upp,
    }
}

function onPointerUp(e: PointerEvent) {
    dragStart.value = null
    dragging.value = false
    if (stageRef.value?.hasPointerCapture(e.pointerId)) {
        stageRef.value.releasePointerCapture(e.pointerId)
    }
}

function ptsAttr(pts: number[][]): string {
    return pts.map(p => `${p[0]},${p[1]}`).join(' ')
}

function textTransform(rot: number, x: number, y: number): string | undefined {
    return rot ? `rotate(${rot} ${x} ${y})` : undefined
}

const title = computed(() => props.scene.title || 'Schematic')
</script>

<template>
    <div class="panel schematic-panel">
        <div class="panel-title-row">
            <span class="panel-title">Schematic · {{ title }}</span>
            <span class="sch-tools">
                <span class="sch-stats" v-if="scene.stats">
                    {{ scene.stats.components }} parts · {{ scene.stats.nets }} nets
                </span>
                <button class="sch-btn" title="Zoom in" @click="zoomBy(1.25)">+</button>
                <button class="sch-btn" title="Zoom out" @click="zoomBy(1 / 1.25)">−</button>
                <button class="sch-btn" title="Fit to view" @click="fit">Fit</button>
            </span>
        </div>

        <div
            ref="stageRef"
            class="sch-stage"
            :class="{ dragging }"
            @wheel.prevent="onWheel"
            @pointerdown="onPointerDown"
            @pointermove="onPointerMove"
            @pointerup="onPointerUp"
            @pointercancel="onPointerUp"
        >
            <svg :viewBox="viewBoxAttr" preserveAspectRatio="xMidYMid meet" class="sch-svg">
                <!-- Wires -->
                <g class="sch-wires">
                    <template v-for="(w, wi) in scene.wires" :key="'w' + wi">
                        <line
                            v-for="(s, si) in w.segs"
                            :key="si"
                            :x1="s[0]" :y1="s[1]" :x2="s[2]" :y2="s[3]"
                            class="sch-wire"
                        />
                    </template>
                </g>

                <!-- Components -->
                <g
                    v-for="(comp, ci) in scene.components"
                    :key="'c' + ci"
                    class="sch-comp"
                    :class="{ 'sch-power': !!comp.power }"
                >
                    <title>{{ comp.ref ? `${comp.ref} — ${comp.value}` : comp.power || comp.value }}</title>
                    <template v-for="(p, pi) in comp.prims" :key="pi">
                        <polygon
                            v-if="p.t === 'poly' && p.closed"
                            :points="ptsAttr(p.pts)"
                            class="sch-shape"
                            :class="{ filled: p.fill }"
                        />
                        <polyline
                            v-else-if="p.t === 'poly'"
                            :points="ptsAttr(p.pts)"
                            class="sch-shape"
                        />
                        <rect
                            v-else-if="p.t === 'rect'"
                            :x="p.x" :y="p.y" :width="p.w" :height="p.h"
                            class="sch-shape"
                        />
                        <circle
                            v-else-if="p.t === 'circle'"
                            :cx="p.cx" :cy="p.cy" :r="p.r"
                            class="sch-shape"
                            :class="{ filled: p.r <= 2.2 }"
                        />
                        <line
                            v-else-if="p.t === 'line'"
                            :x1="p.x1" :y1="p.y1" :x2="p.x2" :y2="p.y2"
                            class="sch-pin"
                        />
                    </template>
                    <text
                        v-for="(t, ti) in comp.texts"
                        :key="'t' + ti"
                        :x="t.x" :y="t.y"
                        :font-size="t.size"
                        :text-anchor="t.anchor"
                        :transform="textTransform(t.rot, t.x, t.y)"
                        class="sch-text"
                    >{{ t.text }}</text>
                </g>

                <!-- Net labels -->
                <g class="sch-labels">
                    <text
                        v-for="(lbl, li) in scene.labels"
                        :key="'l' + li"
                        :x="lbl.x" :y="lbl.y"
                        :font-size="lbl.size"
                        :transform="textTransform(lbl.rot, lbl.x, lbl.y)"
                        class="sch-net"
                    >{{ lbl.text }}</text>
                </g>
            </svg>
        </div>

        <p v-if="scene.notes?.length" class="sch-notes">
            {{ scene.notes.join('; ') }}
        </p>
        <p class="sch-hint">Wheel to zoom · drag to pan · hover a part for its reference</p>
    </div>
</template>

<style scoped>
.schematic-panel {
    display: flex;
    flex-direction: column;
    min-height: 0;
}

.panel-title-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.5rem;
    gap: 0.5rem;
    flex-wrap: wrap;
}
.panel-title-row .panel-title { margin-bottom: 0; }

.sch-tools {
    display: flex;
    align-items: center;
    gap: 0.25rem;
}

.sch-stats {
    font-size: 0.65rem;
    color: var(--text-dim);
    margin-right: 0.4rem;
}

.sch-btn {
    min-width: 26px;
    height: 24px;
    padding: 0 8px;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: transparent;
    color: var(--text);
    font-size: 0.72rem;
    cursor: pointer;
}
.sch-btn:hover {
    border-color: #3b82f6;
    color: #60a5fa;
}

.sch-stage {
    position: relative;
    height: 560px;
    background: #f7f4ea;
    border: 1px solid var(--border);
    border-radius: 6px;
    overflow: hidden;
    cursor: grab;
    touch-action: none;
    user-select: none;
}
.sch-stage.dragging { cursor: grabbing; }

.sch-svg {
    width: 100%;
    height: 100%;
    display: block;
}

.sch-wire {
    stroke: #1f8a4c;
    stroke-width: 1.3;
    fill: none;
    vector-effect: non-scaling-stroke;
}

.sch-shape {
    fill: none;
    stroke: #8f1d1d;
    stroke-width: 1.2;
    vector-effect: non-scaling-stroke;
}
.sch-shape.filled {
    fill: #8f1d1d;
}

.sch-pin {
    stroke: #8f1d1d;
    stroke-width: 1.1;
    vector-effect: non-scaling-stroke;
}
.sch-power .sch-pin { stroke: #9a6a00; }

.sch-text {
    fill: #2b2b2b;
    font-family: 'Noto Sans SC', 'Segoe UI', Arial, sans-serif;
    pointer-events: none;
}
.sch-power .sch-text { fill: #9a6a00; }

.sch-net {
    fill: #0f7a3c;
    font-family: 'Noto Sans SC', 'Segoe UI', Arial, sans-serif;
    font-weight: 600;
    pointer-events: none;
}

.sch-comp:hover .sch-shape,
.sch-comp:hover .sch-pin {
    stroke: #2563eb;
}

.sch-notes {
    margin: 0.4rem 0 0;
    font-size: 0.68rem;
    color: #f59e0b;
}

.sch-hint {
    margin: 0.4rem 0 0;
    font-size: 0.65rem;
    color: var(--text-dim);
}
</style>
