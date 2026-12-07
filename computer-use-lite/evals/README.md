# computer-use-lite 评测体系 (Eval)

本目录存放 `computer-use-lite` 的分阶段评测套件，确保每次优化都有**改造前 vs 改造后**的量化对比与防回归护栏。

## 评测分层

| 层次 | 内容 | 门禁指标 |
| :--- | :--- | :--- |
| **E0 基线与靶场** | [bench_app.py](bench_app.py)（320+ 真实桌面控件、多行输入框、滚动列表、双击/右键区、漂移插入、危险按钮） | 固化改造前耗时与通信次数基线 `reports/baseline.json` |
| **E1 速度与零弹窗** | 查窗口零 Edge 弹窗与进程增量、原生批量缓存读取 COM 次数压降、常驻 MCP 零冷启动、批处理耗时对比 | `windows` 零 `msedge.exe` 新增；普通窗口 `COM <= 10` 次；读取耗时明显下降 |
| **E2 能力与安全边界** | 最小化还原、滚动、双击、右键、取消勾选、中文+换行粘贴与剪贴板无损恢复、批处理第 2 步熔断、内嵌壳/无名图标按需截图 | 全部红线必过，97 项原有单测零退化 |
| **E3 真实软件与 `pass^3`** | 真实桌面上检测 **微信 / Gemini Desktop / Word / Excel** 只读读取耗时与盲区提示，及 Antigravity MCP 三连跑稳定性 | 零转义报错、零弹窗、零误提交 |

## 一键运行

1. **纯逻辑与协议层评测（任意环境可跑，含隔离终端）：**
   ```bash
   python evals/run_eval.py --mode logic
   ```
2. **真实桌面靶场评测（在你自己的 Windows 桌面终端运行）：**
   ```bash
   python evals/run_eval.py --mode desktop
   ```
3. **叠加真实高频软件只读实测（先打开微信、Gemini Desktop、Word、Excel 之一或多个）：**
   ```bash
   python evals/run_eval.py --mode all --real-apps
   ```

报告自动输出到 `evals/reports/latest.md`（若存在 `evals/reports/baseline.json` 会自动生成前后对比表）。
