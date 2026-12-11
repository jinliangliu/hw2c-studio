# UI Gap Fix Plan: HW2C Studio 前端交互能力补全

> 状态：Phase 1–5 已交付 | 仓库：hw2c-studio | 更新：2026-12-11

## 背景

后端能力（ConstraintEngine、BehaviorModel、SleepModel、AF_TABLE）曾完整实现但前端交互缺失，用户只能"查看"解析结果。本规划分五个 Phase 补全，**现已全部落地**。

## 问题矩阵与完成状态

| # | 问题 | 严重度 | 解决方案 | 状态 |
|---|------|:--:|------|:--:|
| G1 | 无状态机可视化编辑器 | 🔴 核心 | Behavior Tab + StateMachineEditor.vue | ✅ 已交付 |
| G2 | 无引脚拖拽/选择分配 | 🔴 核心 | PinChip 点击 → PinAfSelector 弹出分配 | ✅ 已交付 |
| G3 | 任务编排参数不足 | 🟡 增强 | TaskAllocator 扩展 entry/period/type + 事件任务 | ✅ 已交付 |
| G4 | 无低功耗策略面板 | 🟡 增强 | SleepConfig.vue（STOP 模式/调压器/唤醒源） | ✅ 已交付 |
| G5 | 无实时校验反馈 | 🔴 核心 | ConstraintEngine 接入 PinChip + 冲突高亮 + 汇总角标 | ✅ 已交付 |

## 交付后的增量能力（本规划之外）

| 能力 | 组件 | 说明 |
|------|------|------|
| Luigi 助手 | LuigiPanel.vue | 悬浮球 + 抽屉 + 确认卡，规则引擎问答与动作提议 |
| 插件市场 | MarketplacePanel.vue | hw2c examples 浏览、分类、加载到工作区 |
| 引擎检测 | 顶栏徽标 | 依赖巡检 + 缺失引导卡片 |

## 遗留增强（后续迭代）

- 引脚拖拽到外设（G2 的可选增强，当前为点击式分配）
- TaskGraph 直接编辑（当前经 TaskAllocator 表单）
- 状态机变量与类型面板（Behavior Tab 已可用，变量编辑待补）

## 不做的事情

- 前端直连硬件 / PLC（安全边界：控制必须经后端网关）
- 浏览器内编译固件（编译在本地后端调用 hw2c generator 子进程完成）
- 绕过六层 YAML 契约的私有配置格式