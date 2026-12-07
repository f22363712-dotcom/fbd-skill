# computer-use-lite (V4)

面向 **Windows 10 / 11 原生桌面软件控制** 的轻量级、高安全、低延迟本地 MCP 服务与 CLI 工具。不用 GPU、不依赖外部 OCR 二进制、不篡改原生剪贴板，专为微信、办公软件、Windows 系统应用与 Electron 套壳桌面软件设计。

详细工具说明见 [SKILL.md](SKILL.md)，分层评测体系见 [evals/README.md](evals/README.md)。

---

## 三引擎混合架构

1. **引擎 1（V1/V4 结构树通道：UIA + 短时句柄缓存 + 单点回读验真）**
   - 适合 Windows 设置、Office/WPS、WinForms/WPF 等标准原生控件软件。
   - 通过短时句柄缓存与单点回读验真（`fill` / `check` / `uncheck` / `select`），无需二次整树扫描即可完成百毫秒级后台操作。
2. **引擎 2（V2 视觉与本地 WinRT OCR + 点击前后台控件探测）**
   - 适合 **微信、Gemini Desktop、剪映、安卓模拟器** 等自绘或网页套壳软件。
   - 调用 Windows 系统内置 `zh-Hans-CN` + `en-US` WinRT OCR 引擎与高分屏坐标换算；点击前先按坐标探测同进程后台 UIA 控件，可后台触发则零抢占静默执行，否则走高危拦截、短借前台并立即归还原窗口与原鼠标位置。
3. **引擎 3（V3 本地毫秒级小脑闭环 `vision_fast_run`）**
   - 把“多步菜单展开 + 基于文字锚点的相对偏移点击 + 局部零压缩 BMP ROI 极速 OCR + 动态像素收敛等待 + 配方 ROI 缓存”全部下沉到本地一次执行。
   - 多步界面操作只需 1 次大模型工具调用与极短窗口借用。

---

## 安全与免打扰设计

- **只读看图 0 弹窗**：`list_windows`、`read_window`、`screenshot_window`、`vision_observe` 默认全程后台完成，不抢夺你的键鼠焦点。
- **敏感应用黑名单**：密码管理器（`1Password.exe`、`Bitwarden.exe`、`KeePassXC.exe`）、锁屏（`LockApp.exe`）与系统 UAC/凭证弹窗一律拒绝访问（`denied_sensitive_app`）。
- **双通道高危拦截**：UIA `[DANGER]` 控件与 OCR 识别出的高危按钮（提交、发送、删除、支付、确认等，含周围 8px 缓冲区）在未显式确认时一律拦截。
- **患者停手等待与状态归还**：触发真实视觉点击前若检测到你正在操作键鼠，会静默等待你停手 1.5 秒再接管，操作完立刻归还原窗口焦点、原鼠标坐标与原剪贴板内容。

---

## 环境要求

- **操作系统**：Windows 10 / 11（利用系统自带 WinRT OCR，无需 GPU 或安装额外 OCR 工具）
- **Python**：`>= 3.11`

---

## 3 分钟快速上手

### 1. 获取代码并安装 Skill 文档（可选）

```powershell
git clone https://github.com/f22363712-dotcom/fbd-skill.git
Set-Location .\fbd-skill
# 可选：将 SKILL.md 安装到你的客户端技能目录（默认 ~/.claude/skills，或通过 --target 指定）
python .\scripts\install_skills.py --skills computer-use-lite
```

### 2. 安装 Python 依赖

核心桌面控制与 MCP 服务只需 4 个包：

```powershell
pip install uiautomation comtypes pillow mcp
```

> 如需运行遗留 Web CLI 或含浏览器测试的完整套件，再额外安装：`pip install playwright`

### 3. 注册为本地 MCP 服务

将下面配置添加到你的 AI 客户端 MCP 配置文件中（例如 Antigravity 的 `~/.gemini/config/mcp_config.json`、Claude Code 或 Cursor），把 `<YOUR_PATH>` 替换为实际的仓库所在目录：

```json
{
  "mcpServers": {
    "computer-use-lite": {
      "command": "python",
      "args": ["-m", "cu.mcp_server"],
      "cwd": "<YOUR_PATH>/fbd-skill/computer-use-lite"
    }
  }
}
```

> 若系统中有多个 Python 版本，建议把 `"command"` 改为绝对路径（例如 `"C:\\Python312\\python.exe"` 或虚拟环境中的 `python.exe`）。

### 4. 运行自检与评测

```powershell
Set-Location .\computer-use-lite

# 单元测试（需先 pip install pytest，含 web 测试时另需 playwright）
python -m pytest tests -q

# 纯逻辑、本地 WinRT OCR 与 MCP stdio 握手评测
python evals/run_eval.py --mode logic

# 在真实桌面打开靶场窗口做实机端到端评测
python evals/run_eval.py --mode desktop
```
