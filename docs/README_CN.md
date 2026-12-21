# FBD Skill 集合

Claude Code 技能（Skill）集合仓库，包含一系列增强 Claude Code 能力的专用工具包。

> [English version →](../README.md)

## 架构概览

本仓库采用 **路由层 → 执行层** 双层架构：

```
project-compass (路由层) — 识别阶段 → 路由到最佳技能
    │
    ├── sop-creator        — 确定性状态机 SOP 生成器
    ├── actor-reader       — ACTOR 五步阅读框架
    ├── socratic-discuss   — 苏格拉底式讨论伴侣
    ├── skill-review       — 八维技能质量审查器
    ├── postmortem-note    — 故障修复复盘笔记生成器
    ├── repo-steward       — 基于证据的仓库复盘与异议
    ├── human-elite-english — 真人、克制、专业的英文文案 TDD
    ├── project-challenge-lab — 项目质疑、受控实验与个性化首段制作
    ├── gate               — 交付闸门：决定清单、出局排序与溯源回填
    ├── recall-loop        — 检索练习 + 间隔重复 + 限时模拟考
    ├── memory-dreaming    — 文件系统渐进式活记忆 + 带外 Dreaming 整理与晋升
    ├── deep-research      — 多平台并发深度调研编排器（Agent-Reach + 轻量侦察兵）
    ├── ui-taste-elevation — UI 审美品位基础规范（MIT 入门版；多主题与盲审 Pro 版见 SkillPay）
    ├── code-video-generator — 代码驱动动态视频基础规范（MIT 入门版；完整 60fps 母带模板 Pro 版见 SkillPay）
    ├── computer-use-lite  — Windows 原生桌面双引擎 MCP & CLI（UIA 缓存 + WinRT OCR 视觉 + V3 本地毫秒级闭环）
    ├── gemini             — Antigravity 本地手脚 + Gemini App MCP 重算力大脑（双模型交叉盲审/架构/安全）
    ├── gemini-research    — Antigravity 采集 + Gemini App MCP 深度调研与 NotebookLM 综合
    └── ...                — 路由到外部技能（grill-me、tdd、diagnose 等）
```

## 技能清单

| 技能 | 说明 |
|------|------|
| [project-compass](../project-compass/SKILL.md) | 项目导航仪 — 路由到最适合当前阶段的下一个技能 |
| [sop-creator](../sop-creator/SKILL.md) | 确定性状态机 SOP 生成器 — 将概率性 AI 转化为可靠的自动化流水线 |
| [actor-reader](../actor-reader/SKILL.md) | ACTOR 五步阅读框架 — 将 AI 作为阅读教练，深度内化书籍与长文 |
| [socratic-discuss](../socratic-discuss/SKILL.md) | 苏格拉底式讨论伴侣 — 通过结构化对话帮助深度内化知识 |
| [skill-review](../skill-review/SKILL.md) | 元技能审查器 — 八维评分审查技能质量，输出可执行改进建议 |
| [postmortem-note](../postmortem-note/SKILL.md) | 故障修复复盘笔记 — 将非平凡修复沉淀为可检索的知识资产 |
| [repo-steward](../repo-steward/SKILL.md) | 安静的仓库管家 — 重建决策历史、发现矛盾，只提出会改变行动的问题 |
| [human-elite-english](../human-elite-english/SKILL.md) | 英文文案写作与审核 — 用九项 TDD 和确定性脚本检查真人感、专业判断与发布适配性 |
| [article](../article/SKILL.md) | 文章写作工作流 — 从素材、讨论、大纲、草稿到 TDD 检查与最终成品 |
| [project-challenge-lab](../project-challenge-lab/SKILL.md) | 项目质疑实验室 — 用基线和匿名评审检验候选方法，再把有证据的结果拆成个性化首段制作 |
| [gate](../gate/SKILL.md) | 交付闸门 — 把 agent 的产出翻译成必须由人拍板的决定清单，按出局杀伤力排序，并回收决定的历史来源 |
| [recall-loop](../recall-loop/SKILL.md) | 检索式学习闭环 — 间隔重复排期、苏格拉底追问与限时模拟考；只出题，绝不生成总结 |
| [memory-dreaming](../memory-dreaming/SKILL.md) | 文件系统渐进式记忆与带外整理 — 维护按需读取的项目活记忆，定期去腐烂并将高频踩坑晋升为代码门禁或技能 |
| [deep-research](../deep-research/SKILL.md) | 多平台深度调研编排器 — 高思考拆解子维度，并发调度轻量侦察兵深读网页与社媒，交叉验真并输出结构化报告 |
| [ui-taste-elevation](../ui-taste-elevation/SKILL.md) | UI 审美品位基础规范 — CRAP 四大原则、8pt 留白语法与去 AI 味基础约束（Pro 版含多主题 Token 与盲审门禁） |
| [code-video-generator](../code-video-generator/SKILL.md) | 代码驱动型视频基础规范 — 单文件 HTML5 Canvas 零 GC 与帧率解耦动画架构（Pro 版含可导出 60fps 母带模板） |
| [computer-use-lite](../computer-use-lite/SKILL.md) | Windows 原生桌面双引擎控制工具 — 缓存 UIA 控件树、WinRT OCR 视觉、点击前后台探测与本地毫秒级小脑闭环 `vision_fast_run`（含完整 MCP 源码，[使用文档](../computer-use-lite/README.md)） |
| [gemini](../gemini/SKILL.md) | 工程主路由技能 — Antigravity 负责本地读写改测与抓页，`gemini-app` MCP 负责双模型交叉盲审、架构裁决、安全审计与视觉走查 |
| [gemini-research](../gemini-research/SKILL.md) | 调研主路由技能 — 通过 `gemini-app` MCP 承担 Deep Research、Google Search 交叉综合、NotebookLM 问答与本地采集资料综合 |

## 安装

把仓库克隆到任意目录，再运行安装器。安装器会把每个技能放到 Claude Code 约定的 `~/.claude/skills/<skill-name>/SKILL.md` 路径。

```bash
git clone https://github.com/f22363712-dotcom/fbd-skill.git
cd fbd-skill
python scripts/install_skills.py
```

仓库更新后执行：

```bash
git pull
python scripts/install_skills.py --update
```

只安装本视频介绍的两个技能：

```bash
python scripts/install_skills.py --skills project-compass,repo-steward
```

`project-compass` 还包含 15 个外部路由目标，它们没有随仓库提供。目标未安装时，路由器会明确报告依赖缺失并给出替代选项。准确清单保存在 [`skill_catalog.json`](../skill_catalog.json)。

## 全局规则包（`rules/` — 非 Skill 的跨任务常驻总则）

与按需触发的 Skill 不同，[`rules/`](../rules/README.md) 提供一份精简（`< 4 KB`）的跨任务工程底线，专门治“不调研就拍脑袋、前端一笔带过、卡壳原地死磕不换思路”：

通过注释起止标记安全合并安装（绝不覆盖你原有的个人配置，支持幂等升级和 `--uninstall` 干净卸载）：

```bash
python scripts/install_rules.py --client claude        # ~/.claude/CLAUDE.md
python scripts/install_rules.py --client claude-rules  # ~/.claude/rules/fbd-agent-constitution.md
python scripts/install_rules.py --client gemini        # ~/.gemini/GEMINI.md
python scripts/install_rules.py --client agents        # ./AGENTS.md
```

## 使用

在 Claude Code 中通过斜杠命令调用各技能：

- `/project-compass` — 项目导航，路由到正确技能
- `/sop-creator` — 生成 SOP 工作流
- `/actor-reader` — 启动 ACTOR 阅读框架
- `/socratic-discuss` — 启动苏格拉底式讨论
- `/skill-review` — 审查 skill 质量
- `/postmortem-note` — 复杂修复后写复盘笔记
- `/repo-steward` — 复盘仓库历史、证据与继续/停止信号
- `/human-elite-english` — 写作或审核可发布的英文文案
- `/project-challenge-lab` — 质疑项目方向，做受控对照，再决定个性化首段制作
- `/memory-dreaming` — 初始化项目渐进式活记忆或执行带外 Dreaming 整理（晋升/新增/合并/去腐烂）
- `/deep-research` — 多平台并发深度调研（高思考拆解 + flash 侦察兵深读 + 交叉验真 + 结构化报告）
- `/ui-taste-elevation` — 按 CRAP 与 8pt 栅格基础规范审查或重构前端 UI
- `/code-video-generator` — 按零 GC 与帧率解耦规范生成单文件 HTML5 动态视频
- `/computer-use-lite` — 通过本地常驻 UIA + WinRT OCR MCP 服务安全控制 Windows 原生桌面软件
- `/gemini` — 本地手脚收集改测 + `gemini-app` MCP 承担重算力工程分析与盲审
- `/gemini-research` — 通过 `gemini-app` MCP 执行 Deep Research、带来源网页综合与 NotebookLM 联合调研

## 项目结构

```
fbd-skill/
├── skill_catalog.json         # 内置技能与外部路由目标
├── rules/                     # 可跨端安装的常驻工程总则（中/英，非 Skill）
├── scripts/                   # 技能与规则安装器及目录检查器
├── tests/                     # 目录和安装检查
├── docs/
│   └── README_CN.md           # 中文文档
├── sop-creator/
│   ├── SKILL.md
│   ├── scripts/
│   ├── assets/
│   └── references/
├── project-compass/           # 项目导航仪（路由层）
│   └── SKILL.md
├── actor-reader/              # ACTOR 阅读框架
│   ├── SKILL.md
│   └── references/
├── socratic-discuss/          # 苏格拉底讨论伴侣
│   ├── SKILL.md
│   └── references/
├── skill-review/              # 元技能审查器
│   ├── SKILL.md
│   └── RUBRIC.md
├── postmortem-note/           # 复盘笔记生成器
│   ├── SKILL.md
│   └── TEMPLATE.md
├── repo-steward/              # 基于证据的仓库复盘
│   ├── SKILL.md
│   ├── agents/openai.yaml
│   └── references/evidence-cards.md
├── human-elite-english/       # 真人、克制、专业的英文文案 TDD
│   ├── SKILL.md
│   ├── references/tdd-rubric.md
│   ├── scripts/check_english.py
│   └── EXAMPLES.md
├── project-challenge-lab/     # 项目质疑与受控实验
│   ├── SKILL.md
│   ├── agents/openai.yaml
│   └── references/evaluation-rubric.md
├── README.md                  # 英文说明（GitHub 默认首页）
└── ARCHITECTURE.md            # 架构文档
```

## 架构借鉴而非全部安装

本仓库的**核心价值在于路由架构和技能设计模式**，而非让您安装所有依赖。

`project-compass` 指向多种下游技能。仓库提供十一个技能，另外十五个路由目标需要单独安装。您可以：

- **内置安装** — 用仓库安装器安装十一个自带技能
- **选择性借鉴** — 仅采用架构理念，根据自身需求实现或替换其中部分技能
- **二次开发** — 修改 `project-compass/SKILL.md` 的路由表，只保留或替换您需要的路线

本仓库自带以下技能可直接使用：
- `project-compass` — 路由导航
- `sop-creator` — SOP 生成
- `actor-reader` — ACTOR 阅读框架
- `socratic-discuss` — 苏格拉底讨论
- `skill-review` — 技能审查
- `postmortem-note` — 复盘笔记
- `repo-steward` — 仓库复盘与决策异议
- `human-elite-english` — 英文文案真人感与专业判断 TDD
- `project-challenge-lab` — 项目质疑、受控实验与个性化首段制作

## 许可

[MIT](../LICENSE)
