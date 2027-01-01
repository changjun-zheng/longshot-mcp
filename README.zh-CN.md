# longshot-mcp

[English](README.md) | 简体中文

一个基于 Model Context Protocol（MCP）的工具，用于为代码编辑器拍摄**真实像素长截图**——可以截取整个文件，也可以只截取你关心的若干行段。

当前支持：Windows 上的 **VS Code**（以及同一 Electron/Monaco 技术栈的编辑器）。暂不支持 JetBrains 系列 IDE。

- [概览](#概览)
- [功能特性](#功能特性)
- [环境要求](#环境要求)
- [安装](#安装)
- [CLI 用法](#cli-用法)
- [MCP 用法](#mcp-用法)
- [日常 VS Code 环境模式](#日常-vs-code-环境模式)
- [输出](#输出)
- [工作原理](#工作原理)
- [已知限制](#已知限制)
- [路线图](#路线图)
- [贡献](#贡献)
- [许可证](#许可证)

## 概览

代码截图通常用于代码评审、Pull Request、报告或课程作业。用语法高亮器重新渲染源码虽然能得到漂亮的图片，却**不是**编辑器实际显示的内容。本工具直接捕获编辑器窗口本身，通过 Chrome DevTools Protocol 按视口逐屏滚动，再把各帧拼接成一张完整长图，不重复也不缺失任何代码行。

## 功能特性

- **真实像素**：每一帧都来自 `Page.captureScreenshot`，而不是重新渲染。行号、主题、字体和语法配色都与编辑器实际显示一致。
- **整文件或指定行段**：支持 `--from-line/--to-line`，也支持把多个不连续的行段拼成一张图（`--lines "10-40,80-120,150-"`）。
- **确定性拼接**：帧间重叠来自编辑器自身的滚动几何，并通过像素比对确认；接缝切在空白行上，不会把字形从中间截断。
- **内置校验**：每次运行都会在 `run.json` 中报告每段覆盖情况（`coverage_complete`、`covered_to_line`、`stop_reason`）、全黑帧检测和逐接缝确认；`problems[]` 汇总所有会导致严格模式失败的问题。
- **离线审计**：`longshot verify <out_dir>`（以及 MCP 工具 `verify_capture`）无需启动编辑器即可审计已保存的截图目录；`longshot restitch <out_dir>` 即使目录被移动也能仅凭帧文件重建 `proof.png`。
- **确定性窗口尺寸**：在截第一帧之前通过 Win32 `SetWindowPos` 调整窗口本身，因此即使 VS Code 移除了旧窗口尺寸设置，多次运行的图片宽度也保持一致。
- **项目感知采集**：传入 `--project <folder>`（或 MCP `project_dir`）即可在项目工作区中打开文件。右侧 Chat/Agents 辅助栏会保持隐藏，左侧资源管理器侧边栏自动收起，使项目截图与单文件截图拥有同样的全宽编辑器。
- **面向 Agent 的项目代码导航**：`longshot search <project> <query>`（以及 MCP 工具 `search_project_code`）会在源码文件中做字面文本检索，跳过隐藏目录、版本控制目录和构建目录，按文件分组返回 1 起始行号与上下文。MCP 工具 `read_project_file` 可按行号读取项目内源码，让 Agent 在决定 `lines` 行段前确认精确的方法边界。
- **日常 VS Code 环境模式（可选）**：`--use-daily-setup`（MCP `use_daily_setup`）会自动探测你的日常插件目录，并只从 `settings.json` 读取 `workbench.colorTheme` 和 `editor.fontSize`（支持 JSONC 注释和尾逗号）。显式传入的 `--extensions-dir`、`--theme`、`--font-size` 会覆盖自动探测值。截图仍使用临时 profile，因此你正在使用的编辑器和账号登录状态保持隔离；悬停提示/Git blame 弹窗和滚动条保持隐藏，保证接缝稳定。
- **非侵入式**：使用独立临时 profile 和独立窗口，采集结束后只关闭自己创建的窗口，不会触碰你正在使用的编辑器，也不会向系统发送任何 OS 级合成鼠标或键盘输入（项目模式仅在隔离的采集窗口内通过 DevTools 连接收起它自己的侧边栏）。
- **双入口**：面向人类的 CLI 与面向 Agent 的 MCP 服务器。

## 环境要求

| | |
|---|---|
| 操作系统 | Windows 10/11（在 10.0.26200 上开发和测试） |
| 编辑器 | VS Code 1.148 与 1.151（已验证；其他版本可能需要更新选择器） |
| Python | 3.11+ |
| 工具链 | [uv](https://docs.astral.sh/uv/) |

## 安装

推荐将其安装为独立工具：

```bash
# 从本地仓库安装
uv tool install .

# 或直接从 GitHub 仓库安装（尚未发布到 PyPI）
uv tool install "longshot-mcp @ git+https://github.com/changjun-zheng/longshot-mcp"
```

安装后即可在任意目录运行 `longshot`，包含 `capture`、`search`、`restitch`、`verify` 和 `serve` 子命令。

开发时也可以直接在仓库内运行：

```bash
git clone https://github.com/changjun-zheng/longshot-mcp.git
cd longshot-mcp
uv sync --group dev
uv run longshot capture samples/Sample.java --out artifacts/check --strict
```

`Code.exe` 会从 `LOCALAPPDATA`、`PROGRAMFILES` 或其他磁盘上的用户级安装目录自动探测。若找不到，请传入 `--code-exe` 或设置环境变量 `LONGSHOT_CODE_EXE`。

作为 MCP 服务器使用时，把客户端指向已安装的 `longshot` 即可：

```json
{
  "mcpServers": {
    "longshot": { "command": "longshot", "args": ["serve"] }
  }
}
```

## CLI 用法

```bash
# 整个文件
uv run longshot capture samples/Sample.java --out artifacts/demo

# 指定行范围
uv run longshot capture samples/Sample.java --from-line 50 --to-line 120

# 只截取关键几段，拼成一张图
uv run longshot capture samples/Sample.java --lines "10-45,120-180"

# 在项目工作区中打开文件（侧边栏自动收起）
uv run longshot capture src/main/java/com/example/order/service/OrderService.java \
  --project . --out artifacts/order-service --strict

# 复用日常 VS Code 插件、主题和字号（账号保持隔离）
uv run longshot capture src/main/java/com/example/order/service/OrderService.java \
  --project . --use-daily-setup --window-size 1400x800 --out artifacts/order-service --strict

# 复用指定的插件目录
uv run longshot capture samples/Sample.java --extensions-dir "%USERPROFILE%\.vscode\extensions"

# 保留窗口以便检查
uv run longshot capture samples/Sample.java --keep-window
```

离线命令不需要启动 VS Code，stdout 输出 JSON；`ok` 为 true 时退出码为 0，否则为 1：

```bash
# 离线审计已保存的采集目录：帧文件、proof.png、布局与校验结果
uv run longshot verify artifacts/demo

# 仅凭帧文件重建 proof.png 与 overlaps（目录移动后同样可用）
uv run longshot restitch artifacts/demo

# 查看版本
uv run longshot --version

# 截图前在项目里查找类或方法所在文件与行号（只读）
uv run longshot search . "createOrder" --file-pattern "*.java"
```

| 命令 | 作用 |
|---|---|
| `longshot capture <file> [options]` | 在隔离的 VS Code 窗口中采集一个文件 |
| `longshot search <project> <query>` | 在项目源码中查找字面文本；输出按文件分组、带 1 起始行号的 JSON |
| `longshot verify <out_dir>` | 审计已保存的采集目录；stdout 输出 JSON，通过时退出码 0 |
| `longshot restitch <out_dir>` | 仅凭 `<out_dir>` 中的帧文件重建 `proof.png`；stdout 输出 JSON，成功时退出码 0 |
| `longshot serve` | 通过 stdio 运行 MCP 服务器 |
| `longshot --version` | 打印版本 |

`longshot capture` 选项：

| 选项 | 默认值 | 含义 |
|---|---|---|
| `--from-line`, `--to-line` | `1`，文件末尾 | 闭区间行范围 |
| `--lines` | – | 以逗号分隔的行段，例如 `10-40,80-120,150-`；会覆盖上面两个选项 |
| `--out` | `artifacts/longshot/<timestamp>` | 输出目录 |
| `--project` | – | 作为 VS Code 工作区打开的项目目录；会隐藏辅助侧栏并收起资源管理器侧边栏，保持编辑器全宽 |
| `--profile` | `%TEMP%\longshot-mcp\profile` | 临时采集窗口使用的 profile 目录 |
| `--port` | 首个空闲的 `9334+` | DevTools 端口 |
| `--code-exe` | 自动探测 | `Code.exe` 路径 |
| `--extensions-dir` | – | 复用指定插件目录，而不是使用 `--disable-extensions` |
| `--use-daily-setup` | 关闭 | 自动探测日常插件目录，并从 VS Code `settings.json` 读取主题与字号；显式选项优先，不共享账号登录 |
| `--keep-window` | 关闭 | 采集结束后不关闭窗口 |
| `--theme` | 编辑器默认 | 采集窗口配色主题，例如 `"Default Light+"` |
| `--font-size` | 编辑器默认 | 采集窗口字号 |
| `--line-numbers` / `--no-line-numbers` | 开启 | 图片是否保留行号栏 |
| `--minimap` / `--no-minimap` | 开启 | 窗口是否显示 minimap（无论如何都会被裁掉） |
| `--window-size` | `1200x800` | 可复现的采集窗口尺寸（通过 Win32 `SetWindowPos` 调整，感知 DPI）；`none` 交给 VS Code 决定 |
| `--settle` | `0.4` | 每帧截图前等待的秒数 |
| `--overlap` | `80` | 相邻帧之间的 CSS 像素重叠量 |
| `--strict` | 关闭 | 覆盖范围、接缝或高度校验不通过时让本次运行失败 |

`longshot search` 选项：

| 选项 | 默认值 | 含义 |
|---|---|---|
| `--file-pattern` | 所有文本文件 | 逗号分隔的 glob 过滤，例如 `"*.java,*.kt"` 或 `"**/*Service.java"` |
| `--max-results` | `50` | 最多返回的匹配数（限幅 1..200） |
| `--context` | `2` | 每个匹配前后返回的上下文行数（限幅 0..5） |
| `--case-sensitive` | 关闭 | 是否区分大小写 |

`--strict` 会把单次运行的校验结果转换为退出码：覆盖不全、全黑帧、接缝无法验证或高度偏差超过 0.5% 都会让命令失败，但仍会写出 `proof.png` 和 `run.json` 供检查。

## MCP 用法

服务器通过 stdio 提供 MCP 协议：

```bash
uv run longshot serve
```

通过 MCP 发起的采集默认输出到 `~/.longshot/captures/<timestamp>`，而不是相对于服务器工作目录的路径（客户端启动的进程工作目录并不确定）；即使两次调用落在同一秒内，目录名也会保持唯一。每采集一帧会上报一次进度；取消请求会在帧与帧之间停止采集并关闭窗口。

采集调用会串行执行（共用同一个采集 profile），因此第二次采集会等待前一个窗口关闭。`capture_code_image` 默认返回精简摘要——`ok`、`proof`、`size_px`、覆盖到的行、每段覆盖情况、`problems`、`seams_verified`、`notes`——对 Agent 来说通常只有几百个 token。传入 `include_details=true` 可内联返回逐帧和逐接缝记录；完整记录始终写入 `run.json`。传入 `project_dir` 会在本地项目工作区中打开文件，并收起侧边栏以保持编辑器全宽。传入 `use_daily_setup=true` 会在临时 profile 中复用本地用户的日常插件、主题与字号，但不共享其账号登录状态。所有参数都带有 schema 说明，服务器还发布了标题、描述和 instructions，方便 Codex 等把 MCP 服务器显示为延迟工具命名空间的客户端描述它。

一个典型的项目作业 Agent 工作流：

1. 调用 `search_project_code(project_dir, query)` 定位类或方法及其行号。
2. 需要精确方法边界时，调用 `read_project_file(project_dir, file, start_line, end_line)`。
3. 调用 `capture_code_image(file, project_dir, lines, strict=true, use_daily_setup=true)`，从真实 VS Code 窗口中只截取选定的代码行段。
4. 调用 `verify_capture(out_dir)` 离线审计保存的帧文件、`proof.png`、布局与校验记录。

客户端配置（已作为工具安装——参见[安装](#安装)）：

```json
{
  "mcpServers": {
    "longshot": { "command": "longshot", "args": ["serve"] }
  }
}
```

如果尚未安装为独立工具，也可以在仓库内运行：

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

| 工具 | 用途 |
|---|---|
| `capture_code_image` | 截取一个文件（或通过 `lines="10-40,80-120"` 只截指定行段），返回 proof 路径和校验结果；`project_dir` 在项目工作区中打开文件，`use_daily_setup=true` 复用日常插件/主题/字号，`include_details=true` 附带逐帧与逐接缝记录 |
| `search_project_code` | 在项目中进行只读字面文本检索（`query`，可选 `file_pattern`、`max_results`、`context_lines`、`case_sensitive`），按文件分组返回 1 起始行号与上下文 |
| `read_project_file` | 读取项目内文件的带行号源码（`start_line`、`end_line`、`max_lines` 最多 400 行），让 Agent 在选定截图行段前确认精确的方法边界 |
| `verify_capture` | 离线审计已保存的采集目录（`out_dir`），返回 `{ok, directory, proof, checks, problems}` |
| `restitch_capture` | 仅凭帧文件重建之前运行的 `proof.png`（目录不可读时返回 `{"ok": false, "error": ...}`） |
| `capture_environment` | 报告探测到的编辑器可执行文件与 profile 路径 |

## 日常 VS Code 环境模式

`--use-daily-setup`（CLI）和 `use_daily_setup=true`（MCP）让采集窗口更接近你的日常 VS Code，同时不触碰正在使用的编辑器、也不共享账号会话：

- **插件**：自动探测 `%USERPROFILE%\.vscode\extensions`。如果该目录不存在，则保持禁用插件，并在运行 notes 中说明。显式传入 `--extensions-dir` / `extensions_dir` 会覆盖自动探测结果。
- **外观**：只从 `%APPDATA%\Code\User\settings.json` 读取 `workbench.colorTheme` 和 `editor.fontSize`（字号限制在 6..72）。支持 JSONC 行注释、块注释和尾逗号。显式传入 `--theme`、`--font-size` / `theme`、`font_size` 时以显式值为准。
- **隔离**：采集仍然使用临时 `--user-data-dir`；账号登录、插件登录态、代码片段、快捷键和工作区状态都不会共享。
- **稳定像素**：临时 profile 会禁用编辑器悬停提示、Git blame 悬停、CodeLens、代码折叠、自动换行、内联提示和滚动条，避免插件弹窗遮挡代码或污染采集过程中的接缝校验。
- **诊断信息**：`run.json` 的 notes 会记录探测到的插件目录和外观值，`options` 会记录解析后的 `extensions_dir`、`use_daily_setup`、`theme` 与 `font_size`。
- **大字号**：如果日常字号较大，建议传入更宽的窗口，例如 `--window-size 1400x800` / `window_size="1400x800"`，避免长代码行在右侧被裁切。

## 输出

```
artifacts/longshot/<timestamp>/
  frame_00.png ...   # 每帧一个视口，设备像素
  proof.png          # 拼接后的 RGB 长图
  run.json           # 选项、逐帧与逐接缝元数据、校验结果
```

`run.json` 会记录每一帧的滚动位置、首个可见行、裁剪矩形和稳定化差值；以及每处接缝的几何重叠、像素验证重叠和两者是否一致。在项目模式打开项目目录时会记录 `options.project_dir`；`options.use_daily_setup`、`options.extensions_dir`、`options.theme` 和 `options.font_size` 记录解析后的日常环境值。

### 校验字段

每次运行都会在 `run.json` 的 `verification` 下报告检查结果：

| 字段 | 含义 |
|---|---|
| `regions[]` | 每段范围：`from_line`、`to_line`、`frames`、`size_px`、`height_deviation_pct`、`coverage_complete`、`covered_to_line`、`stop_reason`（高度偏差达到或超过 0.5% 视为问题） |
| `all_frames_visible_content` | 没有全黑/空白帧 |
| `seams_verified` | 每处接缝都在抗锯齿噪声范围内对齐（深色主题约 0.05，浅色主题约 0.5） |
| `content.line_numbers_continuous` | 每帧的行号与滚动位置一致，可发现跳帧或重复帧 |
| `content.text_matches` | 每帧首个可见行以及最后一帧的最后一个可见行与磁盘文件内容一致 |
| `problems[]` | 所有失败项；`--strict` 会在非空时返回失败退出码，但仍会写出 `proof.png` 和 `run.json` |

`stop_reason` 表示某段采集循环结束的原因：`covered`（已到达请求的行）、`bottom`（文件末尾）、`max_frames`、`scroll_failed`、`no_movement` 或 `target_reached`。如果循环在到达 `to_line` 或文件末尾之前停止，`coverage_complete` 为 false，`covered_to_line` 是裁剪结果实际包含的最后一行——因此请求的行超出文件末尾时会在 `problems[]` 中出现 `coverage stopped at line N < requested M`。

文本比对会忽略首尾空白，因为编辑器把缩进绘制为不换行空格；比对前 300 个字符，足以发现错误或错位的行。

### 离线审计

`longshot verify <out_dir>`（或 MCP 工具 `verify_capture`）无需打开 VS Code 即可检查已保存的采集目录，返回 `{ok, directory, proof, checks, problems}`。`checks` 中的每一项包含 `name`、`ok` 和可选的 `detail`：

| 检查项 | 通过条件 |
|---|---|
| `record` | `run.json` 存在且能解析为 JSON 对象 |
| `frames` | 至少记录了一帧 |
| `frame_images` | 每帧都存在（记录中的路径，或采集目录内的同名文件）且像素尺寸与记录一致 |
| `proof` | `proof.png` 存在、可打开，且尺寸与记录的 `size_px` 一致 |
| `layout` | 记录的 proof 高度等于各段高度之和加上段间 `12 px × scale` 的间隙 |
| `verification` | `verification.problems[]` 为空，且根据已保存的覆盖/内容标记重算的问题列表也为空 |

`longshot restitch <out_dir>` 和 `restitch_capture` 使用同样的可移植方式定位帧文件，因此采集目录被移动或复制到另一台机器后仍可重建；缺帧或不可读时返回 `{"ok": false, "error": ...}` 而不是抛出异常。

## 工作原理

1. 以 `--user-data-dir=<throwaway> --remote-debugging-port=<free>` 启动 VS Code，并传入 `--goto <file>:<line>:1`；项目模式下在 `--goto` 之后追加工作区目录。临时 profile 会保持 Chat/Agents 辅助栏隐藏；左侧资源管理器侧边栏仅在确实可见时通过点击 VS Code 标题栏的切换按钮收起（不依赖键位映射扩展），并在窗口缩放后和每一帧前重新检查；如果无法收起，本次运行会失败。
2. 在临时 profile 中固定设置：关闭平滑滚动、粘性滚动、校验装饰、自动更新，以及代码折叠、自动换行、内联提示、CodeLens、悬停提示和滚动条；同时关闭 Git 装饰与 Git blame 悬停，使加载日常插件时像素仍然稳定。`--use-daily-setup` 只从用户 `settings.json` 读取日常主题和字号，并把日常插件目录传给 VS Code。
3. 用 Win32 `SetWindowPos`（感知每显示器 DPI）把新窗口调整到请求的尺寸。VS Code 1.151 移除了 `window.newWindowWidth` / `window.newWindowHeight`，并继承上一次的窗口几何，因此必须直接调整窗口本身；`run.json` 记录请求尺寸、实际外框尺寸和最终视口尺寸。
4. 通过 `Runtime.callFunctionOn` 给 `scrollTop` 赋值实现滚动，再用 `Page.captureScreenshot` 捕获编辑区。
5. 根据编辑器自身几何（`.lines-content` 偏移，并用行号栏交叉校验）推算重叠，与像素比对验证后拼接 RGB 帧。`restitch_capture` 只依赖 `run.json` 和已保存的帧文件重复这一步。
6. 根据 `--user-data-dir` 只关闭本次运行创建的窗口。

这些选择背后的原因（包括促使我们这样做的编辑器问题）记录在 [docs/gate0-validation.md](docs/gate0-validation.md) 中。

## 已知限制

- **只能向下滚动。** 采集从请求的起始行开始；如果编辑器已经滚动到更靠后的位置，无法回退。
- **项目搜索是字面匹配。** `search` / `search_project_code` 匹配字面文本（不是正则或语法树索引），并跳过超过 2 MB 的文件；它用于在截图前定位代码，而不是替代 IDE 索引。
- **窗口使用临时 profile。** 默认没有登录账号，也没有插件。`--extensions-dir` 会复用插件但保持 profile 隔离；`--use-daily-setup` 会自动探测插件目录并读取用户设置中的主题/字号，但账号状态、代码片段、快捷键和其他设置仍不会共享。日常字号较大时可能需要更宽的 `--window-size`（例如 `1400x800`）避免长行被裁切；加载大量插件也可能增加启动时间。
- **插件界面会被刻意抑制。** 采集 profile 会禁用悬停提示、Git blame 弹窗和编辑器滚动条，避免遮挡代码或破坏接缝校验。
- **设备像素。** 在 200% 缩放的显示器上，图片尺寸是 CSS 尺寸的两倍；缩放比会在每次运行时实测。
- **依赖编辑器内部 DOM。** `.lines-content`、`.overflow-guard` 等选择器不是公开 API；VS Code 升级可能导致失效。虽然存在基于行号栏的备用方案，但尚未在较新版本上验证。
- **一次采集只适配一个显示器。** 采集期间把窗口移到缩放比例不同的显示器会改变视口尺寸。
- **窗口尺寸调整依赖 Win32。** `--window-size` 通过 `SetWindowPos` 调整启动的窗口，因此需要交互式桌面会话；`--window-size none` 会跳过尺寸调整，由 VS Code 决定窗口大小。
- **被其他窗口遮挡的采集窗口可以正常截图；最小化窗口尚未测试。**

## 路线图

- **JetBrains IDE**（IDEA、PyCharm）：短期内不计划支持。从外部绕过的路线已经实测不可行——详情见 [docs/native-platform-notes.md](docs/native-platform-notes.md)。可行的插件设计方案记录在 [docs/jetbrains-plugin-plan.md](docs/jetbrains-plugin-plan.md)，但尚未实现。
- **通用 Win32**：复用 `PrintWindow` 捕获，并结合基于无障碍接口的滚动位置。
- **不支持窗口的兜底方案**：手动滚动截图（ShareX 是一种选择），由本工具负责校验与归档。

## 贡献

欢迎提交 Issue 和 Pull Request。请保持改动聚焦，并在提交补丁前验证整条流水线：

```bash
uv sync --group dev
uv run ruff check src tests scripts
uv run pytest -q
uv run longshot capture samples/Sample.java --out artifacts/check --strict
```

`samples/Sample.java` 包含 18 个标记（`// MARKER_010` … `// MARKER_180`）；正确的 `proof.png` 应当按顺序且仅出现一次每个标记。CI 会在每次 push 和 pull request 时运行 lint 与单元测试；实际采集不放进 CI，因为它需要安装了 VS Code 的桌面会话。

实用约定：

- 每个逻辑改动单独提交；
- 不要把机器相关路径和凭据写进代码、测试和文档；
- 在提交说明中写清实际验证过的是哪条采集路径。

## 许可证

MIT，见 [LICENSE](LICENSE)。

## 致谢

- [Chrome DevTools Protocol](https://chromedevtools.github.io/devtools-protocol/) 文档中关于 `Page.captureScreenshot` 和 `Runtime.callFunctionOn` 的说明。
- [ShareX](https://github.com/ShareX/ShareX) —— 优秀的开源截图工具；本项目不打包也不链接它，但它的滚动截图功能可以作为暂不支持编辑器的合理手动兜底方案。

本仓库未复制任何第三方源代码。
