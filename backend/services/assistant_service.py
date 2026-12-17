"""Luigi assistant service for HW2C Studio.

Rule-driven conversational assistant ported from the personal-agent-platform
"构建助手" (Studio Assistant) design. Luigi reads the current workspace
snapshot the frontend sends with each message and answers configuration
questions, diagnoses constraint problems, and proposes concrete actions
(generate firmware / download YAML).

Design constraints (mirrors the original assistant's safety model):

- Luigi never executes anything by itself. Every action is a *proposal*;
  the frontend renders a confirmation card and only runs the action after
  the user confirms.
- Luigi cannot modify the workspace directly. It can only read the snapshot
  and propose actions.
- Out-of-scope requests (flashing hardware, editing project code, shell)
  are refused with a pointer to where the user can do it.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Action vocabulary (closed set — Luigi can only propose these)
# ---------------------------------------------------------------------------
ACTION_GENERATE = "generate_firmware"
ACTION_DOWNLOAD_YAML = "download_yaml"
ACTION_COMPILE = "compile_project"
ACTION_FLASH = "flash_firmware"

KNOWN_ACTIONS = (ACTION_GENERATE, ACTION_DOWNLOAD_YAML, ACTION_COMPILE, ACTION_FLASH)


# ---------------------------------------------------------------------------
# Workspace snapshot helpers (read-only)
# ---------------------------------------------------------------------------
def _snap_get(snap: Dict[str, Any], key: str, default: Any = None) -> Any:
    val = snap.get(key)
    return default if val is None else val


def _count_summary(snap: Dict[str, Any]) -> Dict[str, Any]:
    pins = _snap_get(snap, "pins", []) or []
    peripherals = _snap_get(snap, "peripherals", []) or []
    tasks = _snap_get(snap, "tasks", []) or []
    return {
        "pins": len(pins),
        "peripherals": len(peripherals),
        "tasks": len(tasks),
        "interrupts": len(_snap_get(snap, "interrupts", []) or []),
        "routings": len(_snap_get(snap, "routings", []) or []),
    }


def _mcu_summary(snap: Dict[str, Any]) -> Optional[str]:
    mcu = _snap_get(snap, "mcu") or {}
    part = mcu.get("part")
    if not part:
        return None
    core = mcu.get("core", "")
    mhz = mcu.get("core_clock_mhz", "")
    flash = mcu.get("flash_kb", "")
    ram = mcu.get("ram_kb", "")
    bits = [f"MCU {part}"]
    if core:
        bits.append(f"核心 {core}")
    if mhz:
        bits.append(f"{mhz} MHz")
    if flash:
        bits.append(f"Flash {flash} KB")
    if ram:
        bits.append(f"RAM {ram} KB")
    return "，".join(bits)


# ---------------------------------------------------------------------------
# Intent detection
# ---------------------------------------------------------------------------
_INTENT_PATTERNS: List[tuple[str, re.Pattern[str]]] = [
    ("generate", re.compile(r"(生成|编译|构建|出固件|固件|generate|build|compile)", re.I)),
    ("download_yaml", re.compile(r"(下载|导出|保存).{0,6}(yaml|yml|配置)|download.{0,10}yaml", re.I)),
    ("mcu", re.compile(r"(mcu|芯片|主控|型号|part|核|主频|flash|ram|内存)", re.I)),
    ("pins", re.compile(r"(引脚|管脚|pin|gpio|exti|af|复用)", re.I)),
    ("peripherals", re.compile(r"(外设|peripheral|i2c|spi|uart|rtc|adc|总线|bus)", re.I)),
    ("tasks", re.compile(r"(任务|task|freertos|优先级|priority|栈|stack|堆|heap|event)", re.I)),
    ("bind", re.compile(r"(绑定|bind|中断|interrupt|路由|routing|接线)", re.I)),
    ("clock", re.compile(r"(时钟|clock|pll|sysclk|晶振|hse|hsi|分频|prescaler)", re.I)),
    ("bank", re.compile(r"(flash.{0,4}(分区|partition)|bank|boot|双bank|dual)", re.I)),
    ("behavior", re.compile(r"(状态机|behavior|state machine|状态)", re.I)),
    ("conflicts", re.compile(r"(冲突|conflict|校验|validate|报错|错误|warning|告警)", re.I)),
    ("help", re.compile(r"(怎么用|帮助|help|能做什么|你会什么|介绍|功能)", re.I)),
]

# Out-of-scope keywords — refused with a pointer (never executed, never proposed).
_OUT_OF_SCOPE_PATTERNS: List[tuple[str, re.Pattern[str]]] = [
    ("flash", re.compile(r"(烧录|flash.{0,6}(固件|芯片|mcu)|pyocd|下载器|probe|jlink|stlink)", re.I)),
    ("shell", re.compile(r"(shell|终端|命令行|执行命令|运行脚本|subprocess|os\.system)", re.I)),
    ("code", re.compile(r"(改.{0,4}(代码|源码|仓库)|修改.{0,4}(代码|源码)|git\s|提交代码|push)", re.I)),
    ("network", re.compile(r"(连.{0,4}( plc|scada|modbus|tcp)|直连.{0,4}(设备|plc))", re.I)),
]


def _detect_intents(text: str) -> List[str]:
    found: List[str] = []
    for name, pat in _INTENT_PATTERNS:
        if pat.search(text) and name not in found:
            found.append(name)
    return found


def _detect_out_of_scope(text: str) -> Optional[str]:
    for name, pat in _OUT_OF_SCOPE_PATTERNS:
        if pat.search(text):
            return name
    return None


# ---------------------------------------------------------------------------
# Answer builders
# ---------------------------------------------------------------------------
def _answer_help(snap: Dict[str, Any]) -> str:
    has_workspace = bool(_snap_get(snap, "mcu"))
    lines = [
        "我是 Luigi，HW2C Studio 的内置助手。我能做的：",
        "1. 回答当前工作区的问题：MCU 资源、引脚、外设、任务、绑定、时钟、Flash 分区；",
        "2. 诊断约束冲突与告警；",
        "3. 提议执行动作：生成固件、下载 hardware.yaml——执行前会弹确认卡，你确认才生效；",
        "4. 导入外网工程：直接发 .zip / .yaml 链接，我访问确认后会先问你是否导入，确认后才下载到临时目录并读取六层 YAML。",
    ]
    if not has_workspace:
        lines.append("当前还没有解析任何工程：先上传 EDA 网表（.enet/.xml）和 BOM（.csv），我就能读到你配置的一切。")
    else:
        lines.append("当前工作区我已读取，直接问就行，例如「有哪些任务」「有没有引脚冲突」。")
    lines.append("我做不了：烧录硬件、改项目代码、连接 PLC——这些超出平台边界，我会拒绝并指路。")
    return "\n".join(lines)


def _answer_mcu(snap: Dict[str, Any]) -> str:
    summary = _mcu_summary(snap)
    if not summary:
        return "工作区里还没有 MCU 信息。上传网表后我就能读到你选的芯片型号、主频、Flash/RAM 与双 Bank 配置。"
    mcu = _snap_get(snap, "mcu") or {}
    extra = []
    if mcu.get("dual_bank"):
        extra.append("支持双 Bank（BOOT1/APP/BOOT2 分区在 Bank 页配置）")
    return f"{summary}。" + ("；".join(extra) if extra else "") + " 点左栏 MCU 型号可以打开数据手册。"


def _answer_pins(snap: Dict[str, Any]) -> str:
    pins = _snap_get(snap, "pins", []) or []
    if not pins:
        return "还没有引脚数据。上传网表后，Chip 页会列出全部引脚，点引脚可以分配复用功能。"
    assigned = [p for p in pins if p.get("function") and p.get("function") != "GPIO_Input"]
    exti = [p for p in pins if p.get("exti")]
    parts = [f"共 {len(pins)} 个引脚，其中 {len(assigned)} 个已分配非默认功能，{len(exti)} 个支持 EXTI。"]
    if assigned:
        sample = ", ".join(f"{p.get('id')}→{p.get('function')}" for p in assigned[:5])
        parts.append(f"示例：{sample}" + ("…" if len(assigned) > 5 else ""))
    return " ".join(parts)


def _answer_peripherals(snap: Dict[str, Any]) -> str:
    peris = _snap_get(snap, "peripherals", []) or []
    if not peris:
        return "还没有外设数据。上传网表后，Chip 页会按总线（I2C/SPI/UART）列出外设。"
    by_type: Dict[str, int] = {}
    for p in peris:
        t = p.get("type", "unknown")
        by_type[t] = by_type.get(t, 0) + 1
    dist = ", ".join(f"{k}×{v}" for k, v in sorted(by_type.items()))
    return f"共 {len(peris)} 个外设：{dist}。在 Chip 页点外设名可以展开配置面板。"


def _answer_tasks(snap: Dict[str, Any]) -> str:
    tasks = _snap_get(snap, "tasks", []) or []
    event_task = _snap_get(snap, "event_task") or {}
    project = _snap_get(snap, "project") or {}
    if not tasks:
        return "还没有 FreeRTOS 任务。在 Tasks 页可以增删任务、设优先级与栈大小。"
    lines = [f"共 {len(tasks)} 个任务："]
    for t in tasks[:8]:
        lines.append(f"  - {t.get('name', '?')}（优先级 {t.get('priority', '?')}，栈 {t.get('stack_size', '?')}）")
    if len(tasks) > 8:
        lines.append(f"  - …另有 {len(tasks) - 8} 个")
    if event_task.get("name"):
        lines.append(f"全局事件任务：{event_task['name']}（队列深度 {event_task.get('queue_depth', '?')}）")
    heap = project.get("heap_size")
    if heap:
        lines.append(f"堆大小：{heap} 字节")
    return "\n".join(lines)


def _answer_bind(snap: Dict[str, Any]) -> str:
    counts = _count_summary(snap)
    interrupts = _snap_get(snap, "interrupts", []) or []
    routings = _snap_get(snap, "routings", []) or []
    if not interrupts and not routings:
        return "还没有绑定关系。在 Bind 页可以画 EXTI→任务、外设→任务、任务→任务三类连接。"
    lines = [f"绑定概况：中断绑定 {counts['interrupts']} 条，任务路由 {counts['routings']} 条。"]
    for i in interrupts[:5]:
        lines.append(f"  - {i.get('pin', '?')} → {i.get('task', '?')}（{i.get('event', '?')}）")
    for r in routings[:5]:
        lines.append(f"  - {r.get('from', '?')} → {r.get('to', '?')}（{r.get('signal', '?')}）")
    return "\n".join(lines)


def _answer_clock(snap: Dict[str, Any]) -> str:
    clock = _snap_get(snap, "clock") or {}
    if not clock:
        return "还没有时钟数据。上传网表后，Clock 页可以编辑时钟树：HSI/HSE/PLL、SYSCLK 与 APB 分频。"
    sysclk = clock.get("sysclk") or {}
    pll = clock.get("pll") or {}
    parts = [f"SYSCLK 来源 {sysclk.get('source', '?')}，频率 {sysclk.get('frequency_hz', '?')} Hz"]
    if pll:
        parts.append(f"PLL：源 {pll.get('source', '?')}，M={pll.get('m', '?')} N={pll.get('n', '?')} R={pll.get('r', '?')}")
    apb = clock.get("apb") or {}
    if apb.get("prescaler"):
        parts.append(f"APB 分频 {apb['prescaler']}")
    return "；".join(parts) + "。在 Clock 页可以直接改。"


def _answer_bank(snap: Dict[str, Any]) -> str:
    mcu = _snap_get(snap, "mcu") or {}
    partitions = _snap_get(snap, "flash_partitions") or []
    if not mcu.get("flash_kb"):
        return "还没有 Flash 信息。上传网表后，Bank 页会显示分区布局。"
    lines = [f"Flash 共 {mcu['flash_kb']} KB" + ("，双 Bank" if mcu.get("dual_bank") else "，单 Bank") + "。"]
    if partitions:
        lines.append("当前分区：")
        for p in partitions[:8]:
            lines.append(f"  - {p.get('name', '?')}：{p.get('start', '?')} ~ {p.get('end', '?')}")
    else:
        lines.append("还没有自定义分区，Bank 页会给出 BOOT1/APP/BOOT2 默认布局。")
    return "\n".join(lines)


def _answer_behavior(snap: Dict[str, Any]) -> str:
    behavior = _snap_get(snap, "behavior") or {}
    states = behavior.get("states") or []
    if not states:
        return "还没有状态机。在 Behavior 页可以为任务建模：初始状态 + 状态 + 迁移事件。"
    lines = [f"状态机：初始 {behavior.get('initial_state', '?')}，共 {len(states)} 个状态："]
    for s in states[:8]:
        trans = s.get("transitions") or []
        tdesc = ", ".join(f"{t.get('event', '?')}→{t.get('target', '?')}" for t in trans[:3])
        lines.append(f"  - {s.get('name', '?')}" + (f"（{tdesc}）" if tdesc else ""))
    return "\n".join(lines)


def _answer_conflicts(snap: Dict[str, Any]) -> str:
    issues = _snap_get(snap, "validation_issues") or []
    errors = [i for i in issues if i.get("severity") == "error"]
    warns = [i for i in issues if i.get("severity") == "warning"]
    if not issues:
        return "引脚编辑器未检测到冲突（前端启发式提示；引擎级校验以 run_validation 为准）。"
    lines = [f"引脚编辑器提示：{len(errors)} 个冲突，{len(warns)} 个告警（前端启发式，非引擎校验）。"]
    for i in (errors + warns)[:6]:
        pins = ", ".join(i.get("pins", []))
        lines.append(f"  - [{i.get('severity', '?')}] {i.get('message', '?')}" + (f"（{pins}）" if pins else ""))
    if len(errors) + len(warns) > 6:
        lines.append(f"  - …另有 {len(errors) + len(warns) - 6} 条，Chip 页徽标可看全部")
    return "\n".join(lines)


def _answer_workspace_overview(snap: Dict[str, Any]) -> str:
    counts = _count_summary(snap)
    mcu = _mcu_summary(snap)
    if not mcu:
        return _answer_help(snap)
    parts = [mcu]
    parts.append(f"引脚 {counts['pins']}、外设 {counts['peripherals']}、任务 {counts['tasks']}")
    parts.append(f"绑定：中断 {counts['interrupts']} 条、路由 {counts['routings']} 条")
    project = _snap_get(snap, "project") or {}
    if project.get("name"):
        parts.append(f"项目「{project['name']}」v{project.get('version', '?')}")
    return "当前工作区：" + "；".join(parts) + "。想深入哪一块，直接问。"


# ---------------------------------------------------------------------------
# Action proposal detection
# ---------------------------------------------------------------------------
def _detect_action_proposal(text: str, snap: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Detect whether the user asks Luigi to *perform* an action.

    Returns a proposal dict {action, label, summary} or None.
    Execution always requires frontend confirmation — Luigi only proposes.
    """
    has_workspace = bool(_snap_get(snap, "mcu"))

    if re.search(r"(生成|编译|构建).{0,8}(固件|工程|zip)|generate", text, re.I):
        if not has_workspace:
            return None
        return {
            "action": ACTION_GENERATE,
            "label": "生成固件 ZIP",
            "summary": "用当前六层 YAML（hardware/task/components/bind/params/pubsub）调用 hw2c 生成固件工程并下载 ZIP。",
        }

    if re.search(r"下载.{0,6}yaml|导出.{0,6}yaml|保存.{0,6}yaml|download.{0,10}yaml", text, re.I):
        if not has_workspace:
            return None
        return {
            "action": ACTION_DOWNLOAD_YAML,
            "label": "下载 hardware.yaml",
            "summary": "把当前 hardware.yaml 作为文件下载到本地。",
        }

    # Compile project (build firmware without downloading ZIP)
    if re.search(r"(编译|构建|compile|build).{0,8}(项目|工程|project)|编译一下|构建一下", text, re.I):
        if not has_workspace:
            return None
        return {
            "action": ACTION_COMPILE,
            "label": "编译项目",
            "summary": "调用 hw2c 生成器编译当前工程，生成可烧录的固件镜像（.elf/.bin/.hex）。编译需要本地安装 arm-none-eabi-gcc、cmake、ninja 工具链。",
        }

    # Flash firmware to target device
    if re.search(r"(烧录|flash|下载).{0,8}(固件|firmware|芯片|mcu|目标板|板子)|烧一下|写入.{0,4}芯片", text, re.I):
        if not has_workspace:
            return None
        return {
            "action": ACTION_FLASH,
            "label": "烧录固件到目标板",
            "summary": "使用 pyOCD 将编译好的固件烧录到连接的 STM32 目标板。烧录前会显示计划（地址、大小、SHA256），确认后执行，烧录后会回读校验。需要本地连接调试器（ST-Link/DAPLink）并安装 pyOCD。",
        }

    return None


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------
def handle_message(message: str, workspace: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Handle one user message.

    Returns:
        {
          "reply": str,                 # Luigi's answer
          "proposal": dict | None,      # action proposal needing confirmation
          "out_of_scope": str | None,   # refusal category
        }
    """
    snap = workspace or {}
    text = (message or "").strip()
    if not text:
        return {"reply": "想问什么，直接说。", "proposal": None, "out_of_scope": None}

    # 1. Out-of-scope refusal takes priority (never propose anything).
    oob = _detect_out_of_scope(text)
    if oob:
        refusals = {
            "flash": "烧录硬件不在我的能力范围内——Luigi 只操作 Studio 内的配置，不碰烧录器与目标板。需要烧录时请用 WorkBuddy 的本地 MCP Connector（`connector/local`，需显式 `--enable-flash`），它带 confirm 闸门与回读校验。",
            "shell": "执行命令 / 改项目代码不在我的职责内。代码变更走仓库提交流程；我是 Studio 内的配置助手，不写文件、不跑 shell。",
            "code": "我不能修改项目代码或仓库。我是配置助手：能读工作区、回答问题、提议生成固件或下载 YAML。代码层面的改动请走开发流程。",
            "network": "我不能直连 PLC / SCADA 或任何设备。控制链路必须经后端网关鉴权，浏览器直连设备是被禁止的。",
        }
        return {"reply": refusals.get(oob, "这超出我的职责范围。"), "proposal": None, "out_of_scope": oob}

    # 2. Action proposal (generate / download) — needs confirmation.
    proposal = _detect_action_proposal(text, snap)
    if proposal:
        return {
            "reply": f"我可以{proposal['label']}。{proposal['summary']} 请在下方确认卡片中确认后执行。",
            "proposal": proposal,
            "out_of_scope": None,
        }

    # 3. Question answering by intent.
    intents = _detect_intents(text)
    if not intents or intents == ["help"]:
        return {"reply": _answer_help(snap), "proposal": None, "out_of_scope": None}

    # Priority: conflicts > specific topics > overview
    answers: List[str] = []
    if "conflicts" in intents:
        answers.append(_answer_conflicts(snap))
    if "mcu" in intents:
        answers.append(_answer_mcu(snap))
    if "pins" in intents:
        answers.append(_answer_pins(snap))
    if "peripherals" in intents:
        answers.append(_answer_peripherals(snap))
    if "tasks" in intents:
        answers.append(_answer_tasks(snap))
    if "bind" in intents:
        answers.append(_answer_bind(snap))
    if "clock" in intents:
        answers.append(_answer_clock(snap))
    if "bank" in intents:
        answers.append(_answer_bank(snap))
    if "behavior" in intents:
        answers.append(_answer_behavior(snap))

    # Filter out "no data" answers if we have a workspace and nothing specific matched
    if not answers:
        answers.append(_answer_workspace_overview(snap))

    return {"reply": "\n\n".join(answers), "proposal": None, "out_of_scope": None}