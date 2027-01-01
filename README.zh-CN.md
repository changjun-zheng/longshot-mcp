# longshot-mcp（中文速览）

[English README](README.md)

把代码编辑器的**真实像素长截图**做成 CLI 与 MCP 工具。当前支持 VS Code
（以及同一 Electron/Monaco 技术栈的编辑器），Windows 平台；JetBrains 系列暂不支持。

## 快速开始

```bash
uv sync

# 整个文件
uv run longshot capture samples/Sample.java --out artifacts/demo

# 指定行范围
uv run longshot capture samples/Sample.java --from-line 50 --to-line 120

# 只要关键几段，拼成一张图
uv run longshot capture samples/Sample.java --lines "10-45,120-180"

# 在项目工作区中打开并截图（自动收起侧边栏，保持编辑器全宽）
uv run longshot capture src/main/java/com/example/order/service/OrderService.java \
  --project . --out artifacts/order-service --strict

# 复用日常 VS Code 的插件目录和主题/字号（独立 profile，不共享账号登录）
uv run longshot capture src/main/java/com/example/order/service/OrderService.java \
  --project . --use-daily-setup --window-size 1400x800 --out artifacts/order-service --strict
```

离线命令不需要启动 VS Code，stdout 输出 JSON，`ok` 为 true 时退出码 0，否则 1：

```bash
# 离线审计已保存的采集目录：帧文件、proof.png、布局与校验结果
uv run longshot verify artifacts/demo

# 仅凭帧文件重建 proof.png 与 overlaps（目录移动后同样可用）
uv run longshot restitch artifacts/demo

# 查看版本
uv run longshot --version

# 在项目里查找类/方法所在文件与行号（只读检索，供截图前定位）
uv run longshot search . "createOrder" --file-pattern "*.java"
```

命令一览：`capture`、`search`、`verify`、`restitch`、`serve`、`--version`。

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

工具：`capture_code_image`（支持 `lines="10-40,80-120"`、`project_dir`）、
`search_project_code`、`read_project_file`、`verify_capture`、`restitch_capture`、
`capture_environment`。

- `capture_code_image` 默认返回精简摘要：`ok`、`proof`、`size_px`、覆盖到的行号、
  每段覆盖情况（`coverage_complete` / `covered_to_line` / `stop_reason`）、
  `problems`、`seams_verified`、`notes`；传 `include_details=true` 才附带逐帧与
  接缝明细，完整记录始终写入 `run.json`。传 `project_dir`（CLI 为 `--project`）
  会在对应项目工作区中打开文件，自动隐藏右侧辅助栏并收起资源管理器侧边栏，保持
  编辑器全宽；传 `use_daily_setup=true`（CLI 为 `--use-daily-setup`）会自动探测
  日常 VS Code 插件目录，并从用户 `settings.json` 只读取 `workbench.colorTheme`
  和 `editor.fontSize`（支持 JSONC 注释/尾逗号），显式参数优先；仍使用临时
  profile，不共享账号登录。`run.json` 的 `options.project_dir` 会记录项目目录。
- 每次采集会独占采集窗口，并发调用自动排队；默认输出目录
  `~/.longshot/captures/<timestamp>` 自动去重。
- `restitch_capture` 仅凭 `run.json` 与帧文件按区间重建 `proof.png`（与原图逐像素
  一致）；目录移动后可按捕获目录内的同名帧文件定位，缺帧或不可读时返回
  `{"ok": false, "error": ...}` 而不抛异常。
- `verify_capture`（对应 CLI `longshot verify <out_dir>`）离线审计采集目录，返回
  `{ok, directory, proof, checks, problems}`，`checks` 依次检查 `record`、`frames`、
  `frame_images`、`proof`、`layout`、`verification` 六项。
- 每个工具参数都在 schema 里带说明，服务器还发布了标题、简介与 instructions，
  便于 Codex 等把 MCP 服务器显示为延迟工具命名空间的客户端描述它。
- `search_project_code` 在本地项目里做只读文本检索（忽略 `.git`、`node_modules`、
  `target`、`build` 等目录），按文件分组返回相对/绝对路径、1 起始行号与上下文；
  `read_project_file` 可按行号读取项目内源码（最多 400 行/次，限制在 `project_dir`
  内），Agent 确认方法边界后再调用 `capture_code_image`。

## 输出

输出目录包含 `frame_XX.png`、`proof.png`（RGB 拼接图）与 `run.json`
（每帧位置、每处接缝的重叠与校验结果）。

校验字段：`regions[]`（每段的起止行、帧数、尺寸、高度偏差、`coverage_complete`、
`covered_to_line`、`stop_reason`）、`all_frames_visible_content`、
`seams_verified`、`content.line_numbers_continuous`、`content.text_matches` 与
`problems[]`（所有失败项的汇总，`--strict` 时非空即失败）。

窗口尺寸：`--window-size` 默认 `1200x800`，启动后用 Win32 `SetWindowPos`（按显示器
DPI 换算）调整窗口本身，而不是依赖 VS Code 已移除的 `window.newWindowWidth/Height`
设置；`none` 交给 VS Code 决定。`run.json` 记录请求尺寸、实际尺寸与视口尺寸。

## 已知限制

- 项目搜索是字面文本匹配（不是正则或语法树索引），并会跳过超过 2MB 的文件，定位代码后交给
  `capture` 截图用。
- 依赖编辑器内部 DOM 选择器，VS Code 升级可能失效（已在 VS Code 1.148 与 1.151 验证）。
- 只能向下滚动：采集从起始行开始，已经滚过头的窗口无法回退。
- 使用独立临时 profile：默认无账户、无插件；需要日常外观可加
  `--extensions-dir "%USERPROFILE%\.vscode\extensions"`（账户状态仍不共享）。
- 图片是设备像素（200% 缩放时为 CSS 尺寸的 2 倍）。
- 依赖编辑器内部 DOM 选择器，VS Code 升级可能失效。
- 一次采集期间不要把窗口移到缩放比例不同的显示器。

## 许可

MIT，见 [LICENSE](LICENSE)。技术细节见
[docs/gate0-validation.md](docs/gate0-validation.md)。
