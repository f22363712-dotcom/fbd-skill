---
name: computer-use-lite
description: "Windows 原生桌面双引擎控制工具（常驻本地 MCP + CLI 兼容）——优先使用高速系统批量缓存 UIA 控件树与内容指纹 ref；遇微信、Gemini Desktop、剪映、安卓模拟器等自绘/内嵌外壳软件时，无缝切换至 V2 本地 WinRT 中英文 OCR + 编号视觉快照 + 局部放大镜 + 高分屏受控操作（含位移遮挡校验、高危文字拦截、无损剪贴板恢复与像素差异验真）。网页任务请直接使用 Antigravity 内置 browser 子代理或 Playwright，不主动拉起额外 Edge。"
---

# computer-use-lite (V4 混合加速 + 双引擎)

专注 **Windows 原生桌面软件控制** 的安全多引擎工具：
- **引擎 1（首选：UIA 结构树 + 句柄缓存/单点验真）**：适合系统设置、Office/WPS、WinForms/WPF 等标准控件软件，零屏幕缩放误差、短时句柄缓存配合单点回读验真（百毫秒级纯后台填表/勾选，免二次整树扫描）。
- **引擎 2（兜底：V2 视觉与本地 WinRT OCR + 后台控件探测）**：适合 **微信 (`Weixin.exe`)、Gemini Desktop (`Gemini.exe`)、剪映 (`JianyingPro.exe`)、MuMu 模拟器** 等自绘/网页套壳软件。点击前先按坐标探测同进程后台 UIA 控件，可后台触发则零抢占静默执行；否则走高分屏坐标换算、等停手短借前台并归还与像素差异诚实验真。
- **引擎 3（V3 本地毫秒级小脑闭环 `vision_fast_run`）**：把「多步菜单展开 + 相对图标偏移点击 + 局部零压缩 BMP ROI 极速 OCR + 动态像素收敛（替代死等 sleep）+ 菜单配方 ROI 缓存」全部下沉到本地一次执行，多步界面流程只需 1 次大模型调用与极短借用。

## 14 个常驻本地 MCP 工具

作为常驻本地 MCP 服务注册（服务名 `computer-use-lite`，完整安装与 MCP 配置见 [README.md](README.md)）：

### 结构树与窗口通道（UIA / 原生进程）
1. `list_windows()` — 枚举 Windows 原生窗口（不启动浏览器），返回 `hwnd:<id>`、进程名、最小化状态与盲区提示。
2. `restore_window(target)` — 一键还原最小化窗口并置顶。
3. `launch_app(app, wait_sec=10.0)` — 按常见软件名/中文别名（如 `Gemini`、`微信`、`Word`、`Excel`、`Obsidian`）或 `.exe` 路径启动桌面应用；若已在运行则直接唤醒置顶、不重复启动，同样受敏感安全应用黑名单拦截。
4. `read_window(target, filter="", depth=20, max_nodes=400)` — 批量缓存读取界面控件树与 `ref`。
5. `act_element(target, ref, do, value=None, confirm=None)` — 单步操作并验真（`click/fill/focus/select/check/uncheck/double_click/right_click/scroll`）。
6. `act_batch(target, steps)` — 连续执行多步动作，遇到元素漂移或未确认 `[DANGER]` 立即熔断停手。
7. `send_keys(target, send)` — 发送快捷键/按键（焦点在密码框或危险按钮时自动拦截）。
8. `screenshot_window(target, max_width=1280, bring_to_front=False)` — 默认纯后台静默抓取单窗局部截图（不抢前台），返回 PNG 路径。
9. `eval_stats()` — 查看最近一次读取的 COM 调用次数与服务状态。

### V2 视觉与 OCR 通道（自绘/套壳软件专用 + 分层免打扰）
10. `vision_observe(target, ocr=True, annotate=True, max_width=1280, bring_to_front=False)` — 默认纯后台静默抓取单窗画面（不弹窗、不动鼠标），调用 Windows 原生 `zh-Hans-CN` + `en-US` OCR 识别文字与位置、标出高危词 `danger=true`，返回 `screenshot_id` 与结构化可点元素列表。
11. `vision_zoom(screenshot_id, x0, y0, x1, y1)` — 基于原图分辨率无损放大裁切指定区域（用于小图标、密集工具栏或极小文字）。
12. `vision_act(screenshot_id, do, x=None, y=None, ocr_id=None, to_x=None, to_y=None, value=None, confirm=None, restore_context=True, idle_grace_ms=1500, max_idle_wait_ms=60000)` — 绑定 `screenshot_id` 执行视觉操作；若用户正在操作键鼠则静默耐心等待（最长 60 秒），用户停手满 1.5s 后自动执行并归还原窗口与原鼠标位置，绝不轻易退出打断流程。
13. `vision_act_batch(screenshot_id, steps, restore_context=True, idle_grace_ms=1500, max_idle_wait_ms=60000)` — 把多步连续视觉点击/输入/按键/等待打包进一次极短借用中执行并统一归还原窗口与鼠标，同样支持最长 60 秒耐心等待用户停手。
14. `vision_fast_run(target, steps, restore_context=True, idle_grace_ms=1500, max_idle_wait_ms=60000, default_timeout_ms=2500, recipe_cache=True)` — **V3 本地毫秒级小脑闭环**：单次调用即可本地完成多步 `click_text` / `double_click_text` / `right_click_text` / `click_relative`（基于文字锚点定位无字图标如 `+`）/ `wait_text` / `type_text` / `keys` / `scroll` / `wait`；自动用零压缩 BMP 局部 ROI OCR + 配方缓存把识别压到几十毫秒，并用 20~25ms 动态视觉收敛替代死等；纯 `wait_text`/`wait` 计划 100% 后台静默执行，交互步骤全程仅借用前台一次并在 `finally` 瞬间归还原窗口与鼠标；遇未确认 `[DANGER]`、越界或超时毫秒级熔断并将诊断现场交还上层模型接管。

## 分层免打扰与安全红线

1. **零抢占原则**：只读看图/截屏默认全程后台完成（0 弹窗、0 动鼠标）；常规软件优先走 UIA 直控，网页任务优先走内置 `browser` 子代理；仅在必须触发自绘软件真实点击前静默耐心等待用户停手（最长 60 秒，停手 1.5s 即自动接上，操作完立刻归还原窗口与原鼠标；最小化窗口直接诚实报错 `window_minimized`，绝不私自强弹）。
2. **禁止自动化敏感应用**：密码管理器（`1Password.exe`、`Bitwarden.exe`、`KeePassXC.exe`）、锁屏（`LockApp.exe`）与系统 UAC/凭证窗（`CredentialUIBroker.exe`、`consent.exe`）一律拒绝访问 (`denied_sensitive_app`)。
3. **双通道高危拦截**：UIA `[DANGER]` 控件与 OCR 识别出的高危按钮（提交/发送/删除/支付/确认等，即使以坐标落在其周围 8px 内）在未传 `confirm` 时一律拦截。
4. **快照防过期**：目标窗口移动、缩放或被其他窗口遮挡时，旧 `screenshot_id` 立即作废（`window_moved_or_resized` / `target_occluded`）。
5. **无损剪贴板**：`fill` 回退与 `vision_act(do="type_at")` 均自动备份并原样恢复原剪贴板文本。

## Eval 评测

```bash
python -m pytest tests -x -q                      # 全量单元测试（V1 + V2）
python evals/run_eval.py --mode logic             # 纯逻辑、WinRT OCR 与 MCP 握手评测
python evals/run_eval.py --mode desktop --real-apps  # 真机桌面靶场 + 真实软件只读评测
```
