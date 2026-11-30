# longshot-mcp

把代码编辑器的**真实像素长截图**做成一键工具，并通过 MCP 暴露给 Agent。
v0.1 只支持 VS Code（含 Cursor 等 Electron 系编辑器），后续按 §路线图 扩展到
JetBrains 系列。

## 现状

- 引擎：连接 VS Code 渲染进程的 CDP，按视口滚动 Monaco 编辑区，逐帧截图后用
  **Monaco 自身的行几何**算重叠、在空白行带上落接缝，拼成一张 RGB 长图。
- 不注入鼠标/键盘事件：滚动靠 JS 赋值 `scrollTop`。
- 不改动你正在用的 VS Code：截图在一个临时 profile 的独立窗口里完成，结束即关闭。
- 每帧像素一致性可校验（`run.json` 里 `score_at_dom_k` 通常在 0.03–1.2，接缝处
  相邻行差值 0.0），成品高度与 `行数 × 行高` 的偏差通常为 0.0%。

## 安装

```bash
uv sync
```

需要本机装有 VS Code。若 `Code.exe` 不在默认位置，用 `--code-exe` 或环境变量
`LONGSHOT_CODE_EXE` 指定。

## CLI

```bash
# 整个文件
uv run longshot capture samples/Sample.java --out artifacts/demo

# 第 50–120 行
uv run longshot capture samples/Sample.java --from-line 50 --to-line 120 --out artifacts/range

# 想保留窗口排查（结束后不自动关闭）
uv run longshot capture samples/Sample.java --keep-window

# 复用你已有的扩展目录（主题/语言支持接近日常；账户仍不共享）
uv run longshot capture samples/Sample.java \
  --extensions-dir "%USERPROFILE%\.vscode\extensions"
```

输出目录包含 `frame_XX.png`、`proof.png`、`run.json`（每帧位置、重叠、接缝、校验项）。

## MCP

stdio 传输，服务器启动命令：

```bash
uv run longshot serve
```

客户端配置示例（ZCode / Claude Code 等）：

```json
{
  "mcpServers": {
    "longshot": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/longshot-mcp", "longshot", "serve"]
    }
  }
}
```

工具：

| 工具 | 用途 |
|---|---|
| `capture_code_image(file, from_line, to_line, output_dir, keep_window, extensions_dir)` | 采集并拼接，返回 proof 路径与校验结果 |
| `restitch_capture(out_dir)` | 用已有帧重出 `proof.png`，不再动编辑器 |
| `capture_environment()` | 报告 Code.exe 路径、profile 位置与是否已初始化 |

## 工作原理

1. 用 `--user-data-dir=<临时 profile> --remote-debugging-port=<空闲端口>` 启动独立窗口，
   并通过 `--goto file:line:1` 定位到起始行。
2. 临时 profile 的 `settings.json` 写入固定项：关平滑滚动、关 sticky scroll、
   关错误装饰（避免红波浪线进图）、关自动更新（防止 `vscode-updating` 互斥体阻塞启动）。
3. `Runtime.callFunctionOn` 赋值 `scrollTop` 滚动；每次截图前隐藏通知与 sticky 浮层。
4. Monaco 的 `scrollTop` 只进不出且读回恒为 0，位置以 `.lines-content` 的内联 `top`
   为准（与行号栏相互校验）。
5. 重叠由位置差精确得出，像素比对只做交叉验证；接缝落在重叠区最暗的行带，不切字形。
6. 结束时按 `--user-data-dir` 精确匹配并关闭本工具的窗口，不碰你已有的进程。

## 已知限制

- **只能向下滚**：每次采集从起始行开始；若窗口已被滚到更后面会直接报错。
- **临时 profile 无账户、无插件**：这是「不碰用户进程」的代价；可用
  `--extensions-dir` 复用扩展目录，账户状态不共享。
- 截图是**设备像素**（200% 缩放时是 CSS 尺寸的 2 倍），工具按实测比例换算。
- 依赖 Monaco 内部选择器（`.monaco-editor`、`.lines-content`、`.overflow-guard`），
  VS Code 升级可能变化；已内置行号栏回退路径。
- 一次采集期间窗口不要跨显示器移动（缩放变化会改变窗口尺寸）。
- 未验证「最小化」窗口的截图行为；被遮挡时可以正常截取。

## 路线图

- **JetBrains（IDEA/PyCharm）**：Swing + JCEF，不走 CDP。计划用 UI Automation 读滚动
  位置与内容边界、`PrintWindow` 取像素，复用本项目的重叠/接缝算法。
- **通用 Win32**：同一原生路线（UIA `ScrollPattern` + `PrintWindow`）。
- **兜底**：对未适配的窗口，可由用户用 ShareX 的滚动截图完成，本工具只负责收图、
  校验与归档（ShareX 22.5 的滚动截图是 GUI 交互，没有命令行入口）。

## 目录

```
src/longshot/
  cdp.py      # CDP 客户端（仅环回地址、禁重定向）
  stitch.py   # 重叠估计与 RGB 拼接
  vscode.py   # 会话启动/关闭、滚动采集、校验
  cli.py      # longshot capture | serve
  server.py   # MCP 工具
samples/      # 180 行、每 10 行一个 MARKER 的验证样例
scripts/gate0_capture.py  # Gate 0 原型（保留作对照）
artifacts/    # 输出（git 忽略）
```

## 许可

MIT，见 `LICENSE`。
