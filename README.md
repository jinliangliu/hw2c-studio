# HW2C Studio

**hw2c 引擎的可视化配置前端** —— 上传 EDA 网表/BOM，图形化编排 MCU 引脚、时钟、FreeRTOS 任务与软硬绑定，一键生成可编译固件。内置助手 **Luigi** 支持自然语言问答与动作提议。

[![Vue](https://img.shields.io/badge/Vue-3.5-blue.svg)](https://vuejs.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-teal.svg)](https://fastapi.tiangolo.com)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

---

## 架构

```mermaid
flowchart LR
    subgraph UI["前端 Vue 3"]
        W["7-Tab 工作区<br>Chip / Clock / Bank / Tasks / Bind / Behavior / YAML"]
        L["Luigi 助手面板<br>问答 + 确认卡"]
        M["插件市场<br>模块 / 驱动 / 业务"]
    end

    subgraph API["FastAPI 后端"]
        P["/api/parse"]
        G["/api/generate"]
        A["/api/assistant/chat"]
        MK["/api/marketplace"]
        H["/api/health<br>引擎状态"]
    end

    subgraph ENG["hw2c 引擎（源码内联在 hw2c/）"]
        PAR["parser<br>网表 → 六层 YAML"]
        GEN["generator<br>YAML → 固件工程"]
    end

    UI --> API --> ENG
    GEN -.->|"固件 ZIP"| UI
```

> **hw2c 引擎源码已内联在本仓库 `hw2c/` 目录**（普通文件快照，不使用 git submodule，也不在此仓库内单独管理 hw2c 历史）。克隆 hw2c-studio 即同时获得引擎，无需另行克隆；启动时自动检测引擎与工具链，缺失时顶栏徽标变红并给出引导。
>
> 同步上游 hw2c 更新：`python scripts/sync_hw2c.py`（默认读取同级 `../hw2c`，`--src` 可指定路径），脚本只拷贝运行所需源码与资源（`parser/`、`generator/`、`models/`、`templates/`、`static/`、`tools/`、`tests/`、`examples/`、`docs/` 及元数据），跳过 `output/`、`build/`、缓存与上游 `.git`，并自动对 `hw2c/docs` 脱敏（本机用户路径、串口设备序列号）。引擎查找顺序：`HW2C_ROOT` 环境变量 → 仓库内 `hw2c/` → 同级 `../hw2c`。后续 hw2c 与 hw2c-studio 的维护统一在本仓库进行。

## 核心能力

| 能力 | 说明 |
|------|------|
| **可视化配置** | LQFP64 封装预览、引脚冲突实时校验、时钟树 / PLL 编辑、Flash 双 Bank 分区 |
| **任务编排** | FreeRTOS 任务 CRUD、全局事件任务分发器、状态机行为建模、HW↔SW 绑定图 |
| **六层 YAML** | hardware / task / components / bind / params / pubsub 逐层编辑，Ctrl+S 下载、Ctrl+G 生成 |
| **Luigi 助手** | 读工作区（引脚 / 外设 / 任务 / 校验 / 六层 YAML / 项目记忆 / 调试状态）答配置问题；可提出工作区配置改动、生成 / 编译 / 烧录固件；可调用 `parse_eda_source` 重新解析上传的 EDA 工程、`run_validation` / `run_build` 自检并自动修正、`get_debug_status` / `get_debug_logs` / `get_build_logs` / `capture_serial` 分析运行日志、`start_debug_session` / `debug_breakpoint` / `debug_control` 控制调试会话（均需确认卡）、`remember_project_fact` 写入持久项目记忆；确认卡闸门后才执行，配置卡片支持「撤销本次配置」；支持 OpenAI 兼容大模型（含 DeepSeek 预设） |
| **插件市场** | 内置 hw2c examples 插件库（模块 / 驱动 / 业务分类），按需加载到工作区 |
| **引擎检测** | hw2c 仓库、Python、ARM 工具链、pyOCD 状态巡检 + 安装引导 |
| **嘉立创工程导入** | 直接上传 EasyEDA Pro `.epro2`，从原理图几何重建网表并生成硬件模型；Schematic 标签页提供 SVG 原理图预览（滚轮缩放、拖拽平移） |

## 路线图

```mermaid
timeline
    section 已交付
        可视化工作区 : 7-Tab 配置 + 引脚校验 + 绑定图
        固件生成链路 : 六层 YAML → hw2c gen → ZIP
        Luigi 助手 : 规则引擎 + LLM 工具调用 + 确认卡
        引擎检测 : 依赖巡检 + 安装引导
        插件市场 : 内置 examples + 本地扩展目录
        编译 / 烧录 : 异步构建轮询 + 烧录计划与回读校验
        在线调试 : pyOCD GDB server + GDB/MI 客户端（断点 / 运行控制 / PC）
        调试控制台 : 前端会话 / 断点 / 运行控制 / SSE 日志
        外网导入 : 链接探测 → 确认卡 → 临时目录下载解压 → 六层 YAML 载入
        嘉立创工程导入 : .epro2 直接解析 + 原理图 SVG 预览（缩放 / 平移）
    section 规划中
        RTT 控制台 : 目标端 RTT 缓冲解析
        代码生成建议 : LLM 基于 hw2c 契约生成或更新代码
```

## 快速开始

前置：Python 3.10+、Node.js 18+（hw2c 引擎已内联在仓库 `hw2c/`，克隆即用；可用 `HW2C_ROOT` 显式覆盖）。

```bash
# 后端（开发）
cd backend && pip install -r requirements.txt
uvicorn app:app --reload --port 8000

# 前端
cd frontend && npm install && npm run dev
# 打开 http://localhost:5173/hw2c-studio/（Vite base 为 /hw2c-studio/）
# /api 代理默认指向 http://127.0.0.1:6000（部署脚本端口），
# 后端在其它端口时：VITE_API_PROXY_TARGET=http://127.0.0.1:6001 npm run dev
```

### Windows 一键启动

双击 `scripts\start_studio.bat`（或在终端执行）：自动检查/创建 `backend\.venv` 与 `frontend\node_modules`、结束占用端口的旧实例、分别在新的控制台窗口启动后端（默认 `6001`）与前端（`5173`），健康检查通过后自动打开 http://localhost:5173/hw2c-studio/ 。

- 自定义后端端口：`scripts\start_studio.bat start 6002`
- 停止服务：`scripts\stop_studio.bat`（或关闭后端/前端两个控制台窗口）

### 后端部署（端口 6000）

```bash
scripts/deploy_backend.sh start      # 建/复用 backend/.venv、装依赖、后台启动 :6000 并做健康检查
scripts/deploy_backend.sh status     # 进程 + /api/health
scripts/deploy_backend.sh restart    # 重启
scripts/deploy_backend.sh stop       # 停止
scripts/deploy_backend.sh run        # 前台运行（供 systemd / docker 使用）
```

- `--port` / `--host` / `--workers`（默认 1：调试会话与 LLM 配置在进程内存，多 worker 会丢状态）；`--reinstall` 强制装依赖
- 启动前校验 hw2c 引擎目录（`HW2C_ROOT` → 仓库内 `hw2c/` → 同级 `../hw2c`），缺失时给出获取/同步方式并退出；`ALLOW_MISSING_ENGINE=1` 可强行启动
- 运行期文件：`backend/.run/backend.pid`、`backend/.run/backend.log`（已 gitignore）
- 烧录 / 在线调试仍需 `HW2C_ENABLE_FLASH=1` 显式开启

工作流：上传网表 + BOM → 预览 MCU 与拓扑 → 配置时钟 / 分区 / 任务 / 绑定 → YAML 复核 → 生成固件 ZIP。

## API 一览

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/parse` | 上传网表 + BOM（或嘉立创 EDA `.epro2` 工程），返回结构化数据、六层 YAML；`.epro2` 额外返回 `schematic` 场景 |
| POST | `/api/generate` | 提交六层 YAML，返回固件工程 ZIP |
| POST | `/api/assistant/chat` | Luigi 对话（规则引擎 / LLM + 工具调用） |
| GET·PUT·DELETE | `/api/assistant/config` | 服务端 LLM 配置（api_key 只写不读） |
| GET | `/api/marketplace/plugins` | 插件列表 / 详情 / 加载 |
| GET·POST·DELETE | `/api/marketplace/dirs` | 本地插件目录管理 |
| POST | `/api/build` | 提交异步构建，返回 request_id |
| GET | `/api/build/{id}` | 构建状态与产物清单 |
| POST | `/api/flash/plan` · `/api/flash` | 烧录计划（dry-run）与写入（需 confirm） |
| POST | `/api/debug/session` | 启动 GDB server 并挂接 GDB/MI（需 confirm） |
| POST | `/api/debug/session/{id}/continue` · `/interrupt` | 运行 / 暂停目标 |
| POST·DELETE | `/api/debug/breakpoint` | 通过 GDB/MI 下断点 / 删除断点 |
| GET | `/api/debug/session/{id}/status` | CPU 状态、PC 与断点命中 |
| GET | `/api/debug/stream/{id}` | 调试日志与状态事件 SSE 流 |
| POST | `/api/eda/sources` | 保存上传的 EDA 源文件（供 Luigi 重新解析） |
| GET | `/api/eda/sources` | 列出已保存的 EDA 源文件 |
| GET | `/api/workspaces/{id}/memory` | 读取工作区级持久项目记忆 |
| POST | `/api/workspaces/{id}/memory` | 新增项目记忆条目 |
| DELETE | `/api/workspaces/{id}/memory/{entry_id}` | 删除项目记忆条目 |
| POST | `/api/import/probe` | 探测外网链接是否为 hw2c 工程文件（SSRF 防护） |
| POST | `/api/import/url` | 确认后下载到临时目录并返回 YAML 层（需 confirm） |
| GET | `/api/health` | 健康检查 + 引擎依赖状态 |

## 本地 MCP Connector（WorkBuddy）

`connector/local` 以本地 stdio 进程运行（无网络端口），提供解析 / 校验 / 示例资源与异步 `generate_firmware` 流程。烧录类工具默认不注册，需 `install.py --enable-flash` 显式开启，且执行需 `confirm: true` 闸门 + 写前写后回读对拍。契约守护：`backend/tests/test_mcp_contract.py`。

---

详细交互补全规划见 [docs/ui-gap-fix-plan.md](docs/ui-gap-fix-plan.md)。