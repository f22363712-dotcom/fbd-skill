---
name: code-video-generator
description: "Starter code-driven motion graphics specification (MIT Open-Core edition). Guides LLMs to generate deterministic single-file HTML5 Canvas animations with pre-allocated particle pools, delta-time clamping, and basic Web Audio SFX without diffusion video APIs."
---

# 代码驱动型视频生成基础规范 (MIT Open-Core Starter)

> 面向代码级动态视效的 **0→1 入门架构规范**，用确定性前端渲染替代高成本扩散视频模型抽卡。

## 四项基础工程约束

1. **单文件零构建交付**：样式、时间轴与渲染逻辑全部置于单份 `.html` 中，浏览器打开即播。
2. **四维导演拆解**：动手前先锁定「十六进制调色板 + 逐秒分镜头时间轴 + 缓动物理公式 + 自纠偏清单」。
3. **GC 零抖动**：严禁在 `requestAnimationFrame` 主循环里反复创建临时对象或数组，初始化阶段预先分配粒子池。
4. **Delta-Time 帧率解耦**：所有位移乘以 `Math.min(dt, 0.05)`，保证 60Hz 与 120Hz/144Hz 屏幕速度一致；简单音效优先用 Web Audio `AudioContext` 合成。

> **Pro 商业版扩展（SkillPay 买断/订阅）**：如需 **开箱即播可一键导出 60fps `.webm` 母带的 45 秒 SaaS 宣传片完整 HTML 基座模板** 以及 **4 套商业场景分镜配方与拟音参数表**，可使用 SkillPay 上的 `code-video-generator` Pro 版。
