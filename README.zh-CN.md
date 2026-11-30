# longshot-mcp（中文速览）

[English README](README.md)

把代码编辑器的**真实像素长截图**做成 CLI 与 MCP 工具。当前支持 VS Code
（以及同一 Electron/Monaco 技术栈的编辑器），Windows 平台；JetBrains 系列在路线图里。

## 快速开始

```bash
uv sync

# 整个文件
uv run longshot capture samples/Sample.java --out artifacts/demo

# 指定行范围
uv run longshot capture samples/Sample.java --from-line 50 --to-line 120

# 只要关键几段，拼成一张图
uv run longshot capture samples/Sample.java --lines "10-45,120-180"
```

## 作为 MCP 使用

```bash
uv run longshot serve
```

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

工具：`capture_code_image`（支持 `lines="10-40,80-120"`）、`restitch_capture`、
`capture_environment`。

## 输出

输出目录包含 `frame_XX.png`、`proof.png`（RGB 拼接图）与 `run.json`
（每帧位置、每处接缝的重叠与校验结果）。

## 已知限制

- 只能向下滚动：采集从起始行开始，已经滚过头的窗口无法回退。
- 使用独立临时 profile：默认无账户、无插件；需要日常外观可加
  `--extensions-dir "%USERPROFILE%\.vscode\extensions"`（账户状态仍不共享）。
- 图片是设备像素（200% 缩放时为 CSS 尺寸的 2 倍）。
- 依赖编辑器内部 DOM 选择器，VS Code 升级可能失效。
- 一次采集期间不要把窗口移到缩放比例不同的显示器。

## 许可

MIT，见 [LICENSE](LICENSE)。技术细节见
[docs/gate0-validation.md](docs/gate0-validation.md)。
