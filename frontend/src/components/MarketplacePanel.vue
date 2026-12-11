<script setup lang="ts">
/**
 * Marketplace panel for browsing and loading hw2c plugins.
 */
import { ref, onMounted } from 'vue'

interface Plugin {
  name: string
  category: string
  description: string
  mcu: string
  pins: number
  peripherals: number
  layers: string[]
}

interface PluginDetail {
  name: string
  hardware?: string
  task?: string
  components?: string
  bind?: string
  params?: string
  pubsub?: string
}

const plugins = ref<Plugin[]>([])
const categories = ref<Record<string, string[]>>({})
const selectedPlugin = ref<Plugin | null>(null)
const pluginDetail = ref<PluginDetail | null>(null)
const loading = ref(false)
const error = ref('')
const showDetail = ref(false)

const API_BASE = '/api/marketplace'

async function loadPlugins() {
  loading.value = true
  error.value = ''
  try {
    const resp = await fetch(`${API_BASE}/plugins`)
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const data = await resp.json()
    plugins.value = data.plugins || []
    categories.value = data.categories || {}
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function selectPlugin(plugin: Plugin) {
  selectedPlugin.value = plugin
  loading.value = true
  error.value = ''
  try {
    const resp = await fetch(`${API_BASE}/plugins/${plugin.name}`)
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    pluginDetail.value = await resp.json()
    showDetail.value = true
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function loadPluginToWorkspace(plugin: Plugin) {
  if (!confirm(`Load plugin "${plugin.name}" into workspace? This will merge its YAML layers.`)) {
    return
  }
  loading.value = true
  error.value = ''
  try {
    const resp = await fetch(`${API_BASE}/plugins/${plugin.name}/load`, {
      method: 'POST',
    })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const data = await resp.json()
    // Emit event for parent to handle merging
    emit('load-plugin', { name: plugin.name, layers: data.layers })
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

function closeDetail() {
  showDetail.value = false
  selectedPlugin.value = null
  pluginDetail.value = null
}

const emit = defineEmits<{
  'load-plugin': [payload: { name: string; layers: Record<string, string> }]
}>()

onMounted(() => {
  loadPlugins()
})
</script>

<template>
  <div class="marketplace-panel">
    <div class="marketplace-header">
      <h2>Plugin Marketplace</h2>
      <button class="refresh-btn" @click="loadPlugins" :disabled="loading">
        ⟳ Refresh
      </button>
    </div>

    <div v-if="error" class="error-box">{{ error }}</div>

    <div v-if="loading && !plugins.length" class="loading-state">
      Loading plugins...
    </div>

    <div v-else class="marketplace-content">
      <!-- Category filter -->
      <div class="category-filter">
        <button
          v-for="(names, cat) in categories"
          :key="cat"
          class="category-btn"
          :class="{ active: !selectedCategory || selectedCategory === cat }"
          @click="selectedCategory = selectedCategory === cat ? '' : cat"
        >
          {{ cat }} ({{ names.length }})
        </button>
        <button
          class="category-btn"
          :class="{ active: !selectedCategory }"
          @click="selectedCategory = ''"
        >
          All ({{ plugins.length }})
        </button>
      </div>

      <!-- Plugin grid -->
      <div class="plugin-grid">
        <div
          v-for="plugin in plugins.filter(p => !selectedCategory || p.category === selectedCategory)"
          :key="plugin.name"
          class="plugin-card"
          @click="selectPlugin(plugin)"
        >
          <div class="plugin-header">
            <span class="plugin-category" :class="plugin.category">
              {{ plugin.category }}
            </span>
            <span class="plugin-mcu">{{ plugin.mcu }}</span>
          </div>
          <h3 class="plugin-name">{{ plugin.name }}</h3>
          <p class="plugin-desc">{{ plugin.description }}</p>
          <div class="plugin-meta">
            <span>{{ plugin.pins }} pins</span>
            <span>{{ plugin.peripherals }} peripherals</span>
            <span>{{ plugin.layers.length }} layers</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Plugin detail modal -->
    <div v-if="showDetail && selectedPlugin" class="detail-modal" @click.self="closeDetail">
      <div class="detail-content">
        <div class="detail-header">
          <h3>{{ selectedPlugin.name }}</h3>
          <button class="close-btn" @click="closeDetail">&times;</button>
        </div>
        <div class="detail-body">
          <div v-if="pluginDetail" class="yaml-preview">
            <div v-for="layer in selectedPlugin.layers" :key="layer" class="yaml-section">
              <h4>{{ layer }}.yaml</h4>
              <pre><code>{{ pluginDetail[layer as keyof PluginDetail] || '(not available)' }}</code></pre>
            </div>
          </div>
          <div v-else class="loading-state">Loading plugin details...</div>
        </div>
        <div class="detail-footer">
          <button class="load-btn" @click="loadPluginToWorkspace(selectedPlugin)" :disabled="loading">
            Load to Workspace
          </button>
          <button class="cancel-btn" @click="closeDetail">Cancel</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.marketplace-panel {
  padding: 1rem;
  max-width: 1200px;
  margin: 0 auto;
}

.marketplace-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 1rem;
}

.marketplace-header h2 {
  margin: 0;
  font-size: 1.5rem;
  color: var(--text);
}

.refresh-btn {
  padding: 0.5rem 1rem;
  background: var(--bg-input);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  cursor: pointer;
  font-size: 0.85rem;
}

.refresh-btn:hover:not(:disabled) {
  background: var(--bg-hover);
}

.refresh-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.error-box {
  background: rgba(239, 68, 68, 0.1);
  border: 1px solid rgba(239, 68, 68, 0.3);
  border-radius: 4px;
  padding: 0.75rem;
  margin-bottom: 1rem;
  color: #ef4444;
  font-size: 0.85rem;
}

.loading-state {
  text-align: center;
  padding: 2rem;
  color: var(--text-dim);
}

.category-filter {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 1rem;
  flex-wrap: wrap;
}

.category-btn {
  padding: 0.4rem 0.8rem;
  background: var(--bg-input);
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--text-dim);
  cursor: pointer;
  font-size: 0.8rem;
  transition: all 0.2s;
}

.category-btn:hover {
  background: var(--bg-hover);
}

.category-btn.active {
  background: var(--accent);
  color: white;
  border-color: var(--accent);
}

.plugin-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 1rem;
}

.plugin-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 1rem;
  cursor: pointer;
  transition: all 0.2s;
}

.plugin-card:hover {
  border-color: var(--accent);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.2);
  transform: translateY(-2px);
}

.plugin-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 0.5rem;
}

.plugin-category {
  padding: 0.2rem 0.5rem;
  border-radius: 8px;
  font-size: 0.7rem;
  font-weight: 500;
  text-transform: uppercase;
}

.plugin-category.module {
  background: rgba(59, 130, 246, 0.15);
  color: #3b82f6;
}

.plugin-category.driver {
  background: rgba(168, 85, 247, 0.15);
  color: #a855f7;
}

.plugin-category.business {
  background: rgba(16, 185, 129, 0.15);
  color: #10b981;
}

.plugin-category.other {
  background: rgba(156, 163, 175, 0.15);
  color: #9ca3af;
}

.plugin-mcu {
  font-size: 0.75rem;
  color: var(--text-dim);
}

.plugin-name {
  margin: 0 0 0.5rem 0;
  font-size: 1.1rem;
  color: var(--text);
}

.plugin-desc {
  margin: 0 0 0.75rem 0;
  font-size: 0.85rem;
  color: var(--text-dim);
  line-height: 1.4;
}

.plugin-meta {
  display: flex;
  gap: 1rem;
  font-size: 0.75rem;
  color: var(--text-dim);
}

/* Detail modal */
.detail-modal {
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
}

.detail-content {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 8px;
  max-width: 900px;
  max-height: 80vh;
  width: 90%;
  display: flex;
  flex-direction: column;
}

.detail-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 1rem;
  border-bottom: 1px solid var(--border);
}

.detail-header h3 {
  margin: 0;
  font-size: 1.25rem;
  color: var(--text);
}

.close-btn {
  background: none;
  border: none;
  font-size: 1.5rem;
  color: var(--text-dim);
  cursor: pointer;
  padding: 0;
  line-height: 1;
}

.close-btn:hover {
  color: var(--text);
}

.detail-body {
  flex: 1;
  overflow-y: auto;
  padding: 1rem;
}

.yaml-section {
  margin-bottom: 1rem;
}

.yaml-section h4 {
  margin: 0 0 0.5rem 0;
  font-size: 0.9rem;
  color: var(--text);
  font-weight: 600;
}

.yaml-section pre {
  background: var(--bg-input);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 0.75rem;
  overflow-x: auto;
  margin: 0;
}

.yaml-section code {
  font-family: 'Consolas', 'Monaco', monospace;
  font-size: 0.75rem;
  color: var(--text);
  white-space: pre-wrap;
}

.detail-footer {
  display: flex;
  gap: 0.5rem;
  padding: 1rem;
  border-top: 1px solid var(--border);
  justify-content: flex-end;
}

.load-btn {
  padding: 0.5rem 1rem;
  background: var(--accent);
  border: none;
  border-radius: 4px;
  color: white;
  cursor: pointer;
  font-size: 0.85rem;
  font-weight: 500;
}

.load-btn:hover:not(:disabled) {
  opacity: 0.9;
}

.load-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.cancel-btn {
  padding: 0.5rem 1rem;
  background: var(--bg-input);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text);
  cursor: pointer;
  font-size: 0.85rem;
}

.cancel-btn:hover {
  background: var(--bg-hover);
}
</style>