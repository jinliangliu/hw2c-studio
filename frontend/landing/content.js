/** Real-shaped content for the landing page: flow console + pomodoro contract. */

export const FLOW_CONSOLE = [
  {
    title: 'STEP 01 · 输入意图',
    code: `> 用户：把这块 STM32 板子配置成番茄时钟

[EDA] 上传 .epro2 / 网表 + BOM
[parser] MCU  STM32G0B1RET6 @ 16 MHz
[parser] PINS PC0=LED, PA0/PD4/PD5=KEY
[parse]  hardware.yaml 已生成（0 conflicts）`,
    note: '设计真源：嘉立创原理图 / 网表 → 六层 YAML 契约',
  },
  {
    title: 'STEP 02 · 可视化编排',
    code: `[YAML] hardware.yaml  ·  LQFP64 引脚复用校验通过
[YAML] task.yaml       ·  + pomodoro_task (prio 5, stack 1024)
[YAML] bind.yaml       ·  PA0/PD4/PD5 EXTI → pomodoro_task
[YAML] components.yaml ·  + pomodoro (25 / 5 / 15 min)
[clock] HSI 16 MHz · FreeRTOS tick 1 kHz`,
    note: '图形编辑与文本编辑双向同步，冲突即时高亮',
  },
  {
    title: 'STEP 03 · Luigi 自检与确认',
    code: `[Luigi] run_validation → 6 层合并 + 交叉校验
        ✓ 0 CRITICAL · 0 ERROR · 0 WARNING
[Luigi] apply_workspace_config 提案已生成
[card]  待确认 · 应用工作区配置
        影响：覆盖 task/components/bind/params/pubsub
[card]  用户确认 → 已执行（支持撤销本次配置）`,
    note: '写操作全部经确认卡闸门，引擎校验通过后才落盘',
  },
  {
    title: 'STEP 04 · 生成固件工程',
    code: `$ parser.cli gen -i hardware.yaml -o pomodoro \\
    --task task.yaml --components components.yaml \\
    --bind bind.yaml --params params.yaml --pubsub pubsub.yaml

[OK] Three-layer merge complete
[OK] Bind cross-reference validation passed
[OK] Pydantic model validation passed
[OK] Generated 48 files · CMakeLists.txt · toolchain.cmake`,
    note: '内联 hw2c 引擎，Generate 后自动跳转应用内工程视图',
  },
  {
    title: 'STEP 05 · 工程视图配置',
    code: `[工程视图] src/main.c · pomodoro.c · event_mgr.c
[编译选项] -O2  -g3  -Wall -Wextra
[编译选项] HW2C_FLOAT_PRINTF=ON · --gc-sections
[宏定义]   USE_HAL_DRIVER · HCLK_FREQ=16000000
[导出]     pomodoro_project.zip（源码 + CMake 工程）`,
    note: '一级视图常驻，切换标签不丢失；修改仅写入导出的 ZIP',
  },
  {
    title: 'STEP 06 · 编译 / 烧录 / 调试',
    code: `$ cmake -B build -DCMAKE_TOOLCHAIN_FILE=toolchain.cmake
$ cmake --build build -j
[build] pomodoro.elf · pomodoro.bin · pomodoro.hex

[flash] dry-run → 回读对拍 → 写入 0x08000000
[debug] pyOCD gdbserver + GDB/MI · 断点 / 运行控制 / SSE 日志`,
    note: '烧录与在线调试由 HW2C_ENABLE_FLASH=1 显式开启',
  },
]

export const POMODORO_PHASES = [
  { key: 'focus', label: '专注', seconds: 25 * 60, color: '#22d3ee' },
  { key: 'short', label: '短休', seconds: 5 * 60, color: '#10b981' },
  { key: 'long',  label: '长休', seconds: 15 * 60, color: '#f59e0b' },
]

export const POMODORO_LAYERS = {
  task: `# task.yaml — 由 Luigi 提案并确认
project:
  name: pomodoro
  version: "1.0.0"
event_task:
  name: event_task
  entry: vEventTask
  priority: 3
  stack_size: 1024
  queue_depth: 32
app_tasks:
  - name: pomodoro_task
    priority: 5
    stack_size: 1024
behavior:
  initial_state: IDLE
  states:
    - name: IDLE
      transitions:
        - event: BUTTON_SHORT_PRESS
          target: FOCUS
          actions: [ "publish pomodoro_state" ]`,

  components: `# components.yaml — 番茄时钟业务组件
components:
  - name: pomodoro
    type: PomodoroTimer
    config:
      work_ms: 1500000       # 25 min
      short_break_ms: 300000 # 5 min
      long_break_ms: 900000  # 15 min
      cycles_before_long_break: 4`,

  bind: `# bind.yaml — 按键中断 → FreeRTOS 任务
bindings:
  - source: PA0
    signal: EXTI_RISING
    event: KEY1_START_STOP
    target: pomodoro_task
  - source: PD4
    signal: EXTI_RISING
    event: KEY2_RESET
    target: pomodoro_task
  - source: PD5
    signal: EXTI_RISING
    event: WKUP_SKIP_PHASE
    target: pomodoro_task
  - source: pomodoro_task
    event: PHASE_CHANGED
    target: PC0`,

  params: `# params.yaml — 可调运行参数
params:
  work_ms: 1500000
  short_break_ms: 300000
  long_break_ms: 900000
  cycles_before_long_break: 4
  tick_ms: 500`,

  pubsub: `# pubsub.yaml — 发布订阅主题
topics:
  - name: pomodoro_state
    type: enum
    values: [IDLE, FOCUS, SHORT_BREAK, LONG_BREAK]
  - name: pomodoro_remaining
    type: uint32
    unit: ms`,
}

export function luigiDialog(state) {
  const confirmed = state.confirmed !== false
  const cancelled = state.cancelled === true
  const header = cancelled
    ? '<div class="dc-title cancelled">已取消 · 应用工作区配置</div>未执行任何操作，工作区保持不变。'
    : confirmed
      ? '<div class="dc-title">已执行 · 应用工作区配置</div>新增 <code>pomodoro_task</code>（prio 5 / stack 1024）、<code>pomodoro</code> 组件与三个按键绑定；hardware.yaml 保持不变。'
      : '<div class="dc-title pending">待确认 · 应用工作区配置</div>将覆盖 task / components / bind / params / pubsub.yaml 并重载模型；hardware.yaml 保持不变，支持「撤销本次配置」。'

  const action = cancelled
    ? '<div class="dc-actions"><button type="button" class="dc-btn" data-demo-card="reset">重新发起提案</button></div>'
    : confirmed
      ? `<div class="dc-done">✓ 已应用 5 层 YAML 并重载模型（0 个警告）</div>
         <div class="dc-next">当前固件状态：<code>${state.phaseLabel}</code> · 剩余 <code>${state.clock}</code> · <code>pomodoro_state=${state.topicState}</code> / <code>pomodoro_remaining=${state.remainingMs}</code> ms</div>
         <div class="dc-actions"><button type="button" class="dc-btn primary" data-demo-card="generate">下一步：生成固件 →</button><button type="button" class="dc-btn" data-demo-card="reset">撤销本次配置</button></div>`
      : '<div class="dc-actions"><button type="button" class="dc-btn primary" data-demo-card="confirm">确认执行</button><button type="button" class="dc-btn" data-demo-card="cancel">取消</button></div>'

  return `
<div class="dialog-bubble user"><div class="who">你</div>把这块 STM32 板子配置成番茄时钟：25 分钟专注、5 分钟短休、4 轮后 15 分钟长休，KEY1 启停、KEY2 复位、WKUP 跳过阶段。</div>
<div class="dialog-bubble bot"><div class="who">Luigi</div>已读取工作区：PC0=LED，PA0 / PD4 / PD5 可用作 EXTI 按键。校验通过（5 个覆盖层 + hardware 合并，0 issue）。提交配置：</div>
<div class="dialog-card ${confirmed && !cancelled ? 'done' : ''}">
  ${header}
  ${action}
</div>`
}
