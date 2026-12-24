# HW2C Studio

**从硬件描述到可编译固件** —— 上传嘉立创 EDA 工程或网表/BOM，可视化编排 MCU 引脚、时钟、FreeRTOS 任务与软硬绑定，一键生成完整 CMake 固件工程，并在应用内持续管理源码与编译选项。内置智能体 **Luigi** 协助自检、修复与配置。

[![Vue](https://img.shields.io/badge/Vue-3.5-blue.svg)](https://vuejs.org)
[![Three.js](https://img.shields.io/badge/Three.js-blue.svg)](https://threejs.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-teal.svg)](https://fastapi.tiangolo.com)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

## 主页与入口

| 入口 | 地址 |
|------|------|
| **交互式动态主页**（Three.js · 番茄时钟全过程演示） | https://jinliangliu.github.io/hw2c-studio/ |
| **番茄时钟演示**（直接跳转演示区） | https://jinliangliu.github.io/hw2c-studio/#pomodoro |
| **Studio 工作台**（本地启动后） | http://localhost:5173/hw2c-studio/studio.html |

## 核心特性

- **可视化硬件配置**：LQFP64 封装预览、引脚复用冲突实时校验、时钟树 / PLL 编辑、Flash 双 Bank 分区
- **任务与状态机编排**：FreeRTOS 任务 CRUD、全局事件分发、行为状态机、HW↔SW 绑定图
- **六层 YAML 契约**：`hardware / task / components / bind / params / pubsub` 图形与文本双向同步，引擎权威校验
- **Luigi 智能体**：读懂工作区与 EDA 源，调用校验、自检修复、日志分析与调试工具；所有写操作经确认卡闸门且可撤销
- **固件工程视图**：Generate 后进入应用内一级视图，浏览源码、配置 `-O/-g`、宏定义与链接脚本，导出工程 ZIP
- **嘉立创工程直读**：直接上传 `.epro2`，从原理图几何重建网表并提供 SVG 预览（缩放 / 平移）
- **编译 · 烧录 · 在线调试**：异步构建与产物清单、烧录前回读对拍、pyOCD GDB server + GDB/MI（断点 / 运行控制 / SSE 日志）

## 示例入口

- **番茄时钟（交互式演示）**：主页 [演示区](https://jinliangliu.github.io/hw2c-studio/#pomodoro) 展示从一句话需求到 `pomodoro_task`、25/5/15 分钟阶段、KEY1/KEY2/WKUP 按键绑定、`pomodoro_state` / `pomodoro_remaining` 主题与 Luigi 确认卡的完整链路，支持按键、倒计时、YAML 层实时联动。
- **内置工程示例**：仓库 [`hw2c/examples/`](hw2c/examples/) 提供 `base`、`knob_demo`、`pwm_demo`、`modbus_demo`、`mpu6050_demo`、`spi_flash_demo`、`fota_demo`、`thermo_pid_ctrl_demo`、`solenoid_valve_pid_ctrl_demo`、`mhde_mainboard`，可在插件市场按需加载到工作台。
- **快速体验番茄时钟**：启动工作台后，在 Luigi 对话中输入「把工程配置成番茄时钟」，确认配置提案后点击 Generate。

## 快速开始

hw2c 引擎源码已内联在本仓库 `hw2c/` 目录，克隆即用，无需另行克隆。前置：Python 3.10+、Node.js 18+。

**Windows 一键启动**：双击 `scripts\start_studio.bat`，自动准备环境、启动后端（默认 `6001`）与前端（`5173`），并打开工作台 http://localhost:5173/hw2c-studio/studio.html 。主页位于 http://localhost:5173/hw2c-studio/ 。停止服务运行 `scripts\stop_studio.bat`。

**手动启动**：

```bash
cd backend && pip install -r requirements.txt && uvicorn app:app --reload --port 6001
cd frontend && npm install && npm run dev
```

> 烧录与在线调试需在启动后端前显式设置 `HW2C_ENABLE_FLASH=1`（`start_studio.bat` 已默认开启）。

详细规划见 [docs/ui-gap-fix-plan.md](docs/ui-gap-fix-plan.md)。
