/** Landing page orchestration: 3D stage, scroll narrative, flow console, demo. */
import { createStage } from './scene.js'
import { createPomodoroDemo } from './pomodoro.js'
import { FLOW_CONSOLE } from './content.js'

const stage = createStage(document.getElementById('stage'))
const notice = document.getElementById('webgl-notice')
if (document.body.classList.contains('no-webgl') && notice) notice.hidden = false

/* --- reveal on scroll (compositor-friendly, reduced motion respected) --- */
const revealObserver = new IntersectionObserver((entries) => {
  entries.forEach(e => {
    if (e.isIntersecting) {
      e.target.classList.add('in')
      revealObserver.unobserve(e.target)
    }
  })
}, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' })
document.querySelectorAll('.reveal').forEach(el => revealObserver.observe(el))
// Ensure content above the fold is visible immediately even without motion
document.querySelectorAll('.hero .reveal').forEach(el => el.classList.add('in'))

/* --- scroll phase → 3D camera / tint --- */
const sections = [...document.querySelectorAll('section[data-phase]')]
const phaseObserver = new IntersectionObserver((entries) => {
  let best = null
  for (const e of entries) {
    if (e.isIntersecting && (!best || e.intersectionRatio > best.intersectionRatio)) best = e
  }
  if (best) stage.setPhase(best.target.dataset.phase)
}, { threshold: [0.15, 0.35, 0.55, 0.75] })
sections.forEach(s => phaseObserver.observe(s))

/* --- feature cards → 3D focus --- */
const FOCUS_LABELS = {
  pins: '当前视角：LQFP64 引脚矩阵',
  tasks: '当前视角：FreeRTOS 任务环',
  luigi: '当前视角：Luigi 校验与确认闸门',
  project: '当前视角：CMake 固件工程',
  eda: '当前视角：EDA 原理图导入',
  debug: '当前视角：GDB/MI 调试通道',
}
const focusBadge = document.getElementById('focus-badge')
const featureCards = [...document.querySelectorAll('.feature-card')]
featureCards.forEach(card => card.addEventListener('click', () => {
  featureCards.forEach(c => c.classList.toggle('active', c === card))
  stage.setFocus(card.dataset.focus)
  if (focusBadge) focusBadge.textContent = FOCUS_LABELS[card.dataset.focus] || '当前视角：芯片总览'
}))

/* --- flow steps → console + 3D phase --- */
const flowSteps = [...document.querySelectorAll('.flow-step')]
const consoleTitle = document.getElementById('flow-console-title')
const consoleCode = document.getElementById('flow-console-code')
const consoleNote = document.getElementById('flow-console-note')
function selectStep(i) {
  const item = FLOW_CONSOLE[i]
  if (!item) return
  flowSteps.forEach(s => s.classList.toggle('active', Number(s.dataset.step) === i))
  if (consoleTitle) consoleTitle.textContent = item.title
  if (consoleCode) consoleCode.textContent = item.code
  if (consoleNote) consoleNote.textContent = item.note
  const phase = ['hero', 'eda', 'luigi', 'flow', 'project', 'debug'][i]
  stage.setPhase(phase)
}
flowSteps.forEach(step => step.addEventListener('click', () => selectStep(Number(step.dataset.step))))
selectStep(0)

/* --- pomodoro interactive demo --- */
createPomodoroDemo({
  stage,
  onPhaseChange: (phaseKey) => stage.setPomodoroPhase?.(phaseKey),
})

/* --- global motion toggle (WCAG 2.2.2 pause control) --- */
const motionToggle = document.getElementById('motion-toggle')
const glyph = motionToggle?.querySelector('.pause-glyph')
let motionPaused = stage.isPaused?.() ?? false
function applyMotionState() {
  document.body.classList.toggle('paused', motionPaused)
  stage.setPaused(motionPaused)
  if (motionToggle) {
    motionToggle.setAttribute('aria-label', motionPaused ? '恢复 3D 动效' : '暂停 3D 动效')
    motionToggle.setAttribute('aria-pressed', String(motionPaused))
  }
  if (glyph) glyph.textContent = motionPaused ? '▶' : '❚❚'
}
motionToggle?.addEventListener('click', () => {
  motionPaused = !motionPaused
  applyMotionState()
})
applyMotionState()

/* --- mobile nav --- */
const navToggle = document.getElementById('nav-toggle')
const mobileNav = document.getElementById('topnav-mobile')
const mobileBackdrop = document.getElementById('mobile-backdrop')
function closeMobileNav() {
  if (!mobileNav) return
  mobileNav.hidden = true
  if (mobileBackdrop) mobileBackdrop.hidden = true
  navToggle?.setAttribute('aria-expanded', 'false')
  navToggle?.setAttribute('aria-label', '展开菜单')
  navToggle.textContent = '☰'
}
navToggle?.addEventListener('click', () => {
  const open = mobileNav.hidden
  mobileNav.hidden = !open
  if (mobileBackdrop) mobileBackdrop.hidden = !open
  navToggle.setAttribute('aria-expanded', String(open))
  navToggle.setAttribute('aria-label', open ? '收起菜单' : '展开菜单')
  navToggle.textContent = open ? '×' : '☰'
})
mobileBackdrop?.addEventListener('click', closeMobileNav)
document.addEventListener('click', (e) => {
  if (!mobileNav || mobileNav.hidden) return
  if (!mobileNav.contains(e.target) && !navToggle?.contains(e.target)) closeMobileNav()
})
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeMobileNav() })
mobileNav?.querySelectorAll('a').forEach(a => a.addEventListener('click', closeMobileNav))
