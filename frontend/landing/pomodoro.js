/**
 * Interactive Pomodoro firmware simulator.
 * Mirrors the real hw2c contract used in the Studio demo:
 *   PA0/KEY1 start-stop · PD4/KEY2 reset · PD5/WKUP skip
 *   pomodoro_task (prio 5) · pomodoro_state / pomodoro_remaining topics
 */
import { POMODORO_PHASES, POMODORO_LAYERS, luigiDialog } from './content.js'

const CIRC = 2 * Math.PI * 96

function fmt(sec) {
  const s = Math.max(0, Math.ceil(sec))
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

export function createPomodoroDemo({ stage, onPhaseChange }) {
  const els = {
    ring: document.getElementById('timer-ring'),
    progress: document.getElementById('ring-progress'),
    phase: document.getElementById('timer-phase'),
    time: document.getElementById('timer-time'),
    cycle: document.getElementById('timer-cycle'),
    log: document.getElementById('signal-log'),
    body: document.getElementById('contract-body'),
    speed: document.getElementById('demo-speed'),
    pause: document.getElementById('demo-pause'),
    keys: [...document.querySelectorAll('.hw-key')],
    tabs: [...document.querySelectorAll('.tab-row .tab')],
  }

  let phaseIndex = 0
  let cycle = 1
  let remaining = POMODORO_PHASES[0].seconds
  let running = true
  let demoPaused = false
  let speed = Number(els.speed?.value || 60)
  let activeLayer = 'luigi'
  let cardState = 'pending' // pending -> done | cancelled, mirrors Luigi confirmation gate
  let lastRenderedSecond = -1

  function phase() { return POMODORO_PHASES[phaseIndex] }
  function topicState() {
    return ['FOCUS', 'SHORT_BREAK', 'LONG_BREAK'][phaseIndex]
  }
  function stamp() {
    const d = new Date()
    return [d.getHours(), d.getMinutes(), d.getSeconds()].map(n => String(n).padStart(2, '0')).join(':')
  }
  function log(msg) {
    if (!els.log) return
    const line = document.createElement('div')
    line.innerHTML = `<b>[${stamp()}]</b> ${msg}`
    els.log.prepend(line)
    while (els.log.children.length > 6) els.log.lastElementChild.remove()
  }

  function renderContract() {
    if (!els.body) return
    if (activeLayer === 'luigi') {
      els.body.innerHTML = luigiDialog({
        confirmed: cardState === 'done',
        cancelled: cardState === 'cancelled',
        phaseLabel: phase().label,
        clock: fmt(remaining),
        topicState: topicState(),
        remainingMs: Math.round(remaining * 1000),
      })
      els.body.querySelectorAll('[data-demo-card]').forEach(btn => {
        btn.addEventListener('click', () => {
          const act = btn.dataset.demoCard
          if (act === 'confirm') {
            cardState = 'done'
            log('[Luigi] 确认卡已确认 → 已应用 5 层 YAML，引擎校验 0 issue')
            stage?.pulseSignal('LED')
          } else if (act === 'cancel') {
            cardState = 'cancelled'
            log('[Luigi] 确认卡已取消 → 未执行任何操作')
          } else if (act === 'reset') {
            cardState = 'pending'
            log('[Luigi] 重新发起 apply_workspace_config 提案')
          } else if (act === 'generate') {
            log('[Generate] 调用 hw2c gen → 工程视图已打开（可配置编译选项并导出）')
            document.getElementById('project')?.scrollIntoView({ behavior: 'smooth' })
          }
          render(true)
        })
      })
    } else {
      const code = (POMODORO_LAYERS[activeLayer] || '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
      els.body.innerHTML = `<pre><code>${code}</code></pre>`
    }
  }

  function render(force = false) {
    const p = phase()
    const sec = Math.ceil(remaining)
    if (!force && sec === lastRenderedSecond) return
    lastRenderedSecond = sec
    if (els.time) els.time.textContent = fmt(remaining)
    if (els.phase) els.phase.textContent = p.label
    if (els.cycle) els.cycle.textContent = `第 ${cycle} / 4 轮`
    if (els.ring) els.ring.dataset.phase = p.key
    if (els.progress) {
      els.progress.style.strokeDasharray = String(CIRC)
      els.progress.style.strokeDashoffset = String(CIRC * (1 - remaining / p.seconds))
    }
    if (onPhaseChange) onPhaseChange(p.key)
    renderContract()
  }

  function advance(reason) {
    if (phaseIndex === 0) {
      // Focus finished → short break for cycles 1..3, long break after 4th
      if (cycle >= 4) {
        phaseIndex = 2
        cycle = 1
      } else {
        phaseIndex = 1
      }
    } else {
      phaseIndex = 0
      if (reason === 'WKUP' && phaseIndex === 0) cycle = Math.min(cycle + 1, 4)
    }
    remaining = phase().seconds
    log(`${reason} → EXTI → pomodoro_task → publish pomodoro_state=${topicState()} · remaining=${Math.round(remaining * 1000)}ms`)
    if (stage) stage.pulseSignal('LED')
    render(true)
  }

  function pressKey(key) {
    stage?.pulseSignal(key)
    const btn = els.keys.find(b => b.dataset.key === key)
    if (btn) {
      btn.classList.add('pressed')
      setTimeout(() => btn.classList.remove('pressed'), 220)
    }
    if (key === 'KEY1') {
      running = !running
      log(`KEY1(PA0) ↓ → EXTI_RISING → pomodoro_task → ${running ? 'START' : 'PAUSE'} · pomodoro_state=${running ? topicState() : 'IDLE'}`)
    } else if (key === 'KEY2') {
      remaining = phase().seconds
      log(`KEY2(PD4) ↓ → EXTI_RISING → pomodoro_task → RESET · pomodoro_remaining=${Math.round(remaining * 1000)}ms`)
    } else if (key === 'WKUP') {
      log(`WKUP(PD5) ↓ → EXTI_RISING → pomodoro_task → SKIP_PHASE`)
      advance('WKUP')
    }
    render(true)
  }

  els.keys.forEach(b => b.addEventListener('click', () => pressKey(b.dataset.key)))
  els.tabs.forEach(t => t.addEventListener('click', () => {
    activeLayer = t.dataset.layer
    els.tabs.forEach(x => {
      const on = x === t
      x.classList.toggle('active', on)
      x.setAttribute('aria-selected', String(on))
    })
    renderContract()
  }))
  els.speed?.addEventListener('change', () => { speed = Number(els.speed.value) })
  els.pause?.addEventListener('click', () => {
    demoPaused = !demoPaused
    els.pause.textContent = demoPaused ? '继续演示' : '暂停演示'
  })

  log('固件启动 · pomodoro_task 就绪 · 主题 pomodoro_state / pomodoro_remaining 已发布')
  render(true)

  let last = performance.now()
  function tick(now) {
    requestAnimationFrame(tick)
    const dt = Math.min((now - last) / 1000, 0.25)
    last = now
    if (demoPaused || !running) return
    remaining -= dt * speed
    if (remaining <= 0) advance('TICK')
    else render()
  }
  requestAnimationFrame(tick)

  return { pressKey, isPaused: () => demoPaused }
}
