---
name: deep-research
description: "Multi-agent deep research orchestrator built on Agent-Reach. Splits broad topics into orthogonal sub-questions, fans out lightweight flash/Hydrogen scout subagents for parallel retrieval and mandatory full-text/comment deep reading, cross-verifies gaps, and writes structured reports to a configurable output directory while keeping raw caches outside the knowledge base."
---

# Deep Research — 多路并发深度调研编排引擎

> 本 Skill 是 **编排大脑**，底层跨平台取数遵循 `agent-reach`（`>= 1.6.1`）规范，公开网页优先使用 Agent 原生搜索/抓取工具。
> 配套子代理模板见 [agents/reach-scout.md](agents/reach-scout.md)，安装与架构说明见 [README.md](README.md)。

---

## 角色与思考模式分工（省 Token 核心）

| 角色 | 推荐模型 / 思考档位 | 职责 |
|---|---|---|
| **主控大脑（当前对话）** | **高推理主模型**（如 Neon High / Claude Opus / Pro High） | ① 拆解正交子问题；② 分发并发侦察任务；③ 审核冲突与缺口；④ 综合撰写结构化报告 |
| **并发侦察兵（`reach-scout`）** | **`flash` 档位**（如 Gemini 4 Hydrogen / Haiku） | ① 跑多路搜索与 `agent-reach`；② 强制二次深读正文/评论/字幕；③ 原始数据留存库外；④ 仅回传 ≤500 字结构化证据卡片 |

---

## 路径配置（可按本机环境覆写）

- **原始缓存目录**（留存库外，避免污染笔记检索）：`~/.agent-reach/research/<YYYY-MM-DD>_<topic_slug>/`
- **成品报告目录**（`<OUTPUT_DIR>`）：
  - 若用户在指令或本机配置中指定了知识库目录（如 `<OBSIDIAN_VAULT>/00_Inbox/`），写入该目录；
  - 未指定时默认写入当前工作区 `./research-reports/<topic>_<YYYY-MM-DD>.md`（无工作区时写入 `~/.agent-reach/reports/`）。

---

## 四阶段执行流水线

### 阶段 1：高思考拆解与路线规划（主控完成）

收到调研课题后，**不要直接开搜**，先用 1 步完成结构化拆解：
1. **明确调研边界**：时间范围、对比对象、技术/商业侧重点（若课题过于宽泛，先用精简问题对齐）。
2. **拆解 3–5 个正交子维度**（按需取舍）：
   - **维度 A（一手定义与官方文档）**：官网、GitHub 仓库/Issues/PR、技术白皮书、arXiv 论文（走原生搜索 / Exa / `agent-reach github`）。
   - **维度 B（中文一线实战与口碑）**：真实踩坑、体验反馈、教程与评论区（走 `agent-reach xiaohongshu` / `bilibili` / `v2ex`）。
   - **维度 C（英文社区与视频实测）**：YouTube 测评字幕、海外开发者讨论（走 `agent-reach youtube` / 原生搜索 / 条件允许时 `twitter`、`reddit`）。
   - **维度 D（竞品对比与数据基准）**：定价、Stars/下载量、性能数据、优缺点矩阵。
3. **准备原始缓存目录**：`~/.agent-reach/research/<YYYY-MM-DD>_<topic_slug>/`。

---

### 阶段 2：轻量并发侦察与强制深读

同时调用多个子代理（`TypeName: "reach-scout"`, `Model: "flash"`）并发跑不同信源组；若维度 ≥ 4 且需代码级编排，也可用并行工作流（`model="flash"`）。

**并发分组铁律（防止浏览器锁冲突）**：
- **切忌**让两个子代理同时打同一个浏览器渠道（如同时搜小红书），必须按信源错峰分组：
  - **Scout 1（公开网络 & GitHub）**：原生搜索 / Exa + `agent-reach github`（无浏览器锁，可高并发）。
  - **Scout 2（中文社媒）**：`agent-reach xiaohongshu` + `v2ex`（同一平台内部串行、间隔 ≥ 10s）。
  - **Scout 3（音视频 & 英文社区）**：`agent-reach youtube` + `bilibili`（B站非字幕无需浏览器；字幕需登录或兜底时可用 `opencli bilibili subtitle`）；仅当有明确登录/代理条件时再加测 `twitter` / `reddit`。
- **强制深读要求**（必须写入派发给 `reach-scout` 的 `Prompt`）：
  1. 每个维度至少拉取 10 条候选结果再筛选，不能停留在 `--limit 5` 标题党；
  2. 必须挑出 Top 3–5 个高价值对象读全文/字幕/评论，原始长文本写入 `~/.agent-reach/research/` 缓存目录；
  3. 仅向主控回传 ≤500 字证据卡片（结论 + 数字/版本 + 一手原话 + URL + 缺口）。

---

### 阶段 3：缺口审计与二轮交叉验真（主控 + 定向补侦）

收齐所有 `reach-scout` 回传的证据卡片后，主控必须执行一次**批判性自查**：
1. 是否有关键结论**只有二手转述、缺少一手出处或具体数字**？
2. 不同平台（如官方文档 vs 社区口碑、中文体验 vs 英文评测）是否存在**互相矛盾的说法**？
3. 是否有某个渠道因 `NEED_LOGIN` / `TIMEOUT` / `UPSTREAM_BROKEN` 缺失，能否通过原生搜索（`site:` 限定）或浏览器子代理补救？

若存在明显 P0/P1 级信息缺口，**追加 1 轮定向 `reach-scout`（`Model: "flash"`）补查**；无需再把整个课题重搜一遍。

---

### 阶段 4：结构化报告输出与双层沉淀

1. **写入目标目录**：`<OUTPUT_DIR>/<课题名称>_<YYYY-MM-DD>.md`
2. **统一 YAML 头**（便于后续笔记软件 / Dataview 聚合与归档）：
   ```yaml
   ---
   title: <调研报告标题>
   type: ai-research
   status: draft
   created: <YYYY-MM-DD>
   tags:
     - ai-research
     - <领域标签>
   sources:
     - <核心一手链接1>
     - <核心一手链接2>
   ---
   ```
3. **正文写作红线**：
   - 严格区分「一手已实测/官方原话」与「社区推断/二手观点」；
   - 未能访问或被风控拦截的平台如实标注「未获取/待登录」，严禁脑补；
   - 所有引用必须附带可点击来源链接，末尾附原始缓存目录路径（如有）。
4. **对话内回复**：用精简要点汇报核心结论、关键分歧与下一步建议，附上成品报告路径，不在聊天框重复粘贴整篇长报告。
