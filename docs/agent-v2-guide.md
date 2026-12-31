# 映序 · 通用 Agent 剪辑工作台使用指南（Core v2 / 0.25.0）

Core 的 project_inspect 和 Full 及内置的 project_read 共用同一份简明选镜数据，按实际返回游标翻页。CLI 的 --save-media 会保存多帧组图。见[跨模型选镜与验证](跨模型选镜与验证-0.25.md)。

用 `project_inspect(project_id, section="edit_advice", offset=0, limit=20)` 读取逐句选镜、主体出场和分段配乐建议。可用 `query="NAS，私有云"` 限定同一主体和别称。字幕行和单独核对的插镜分别在 `items` 与 `extra_checks`，分页时两组共用偏移量，翻至两组都结束。先核实画面再决定是否修改。详见[剪辑判断](剪辑判断-0.24.md)。

用 `export_verify(action=review_read, project_id, export_id, offset=0, limit=30)` 读取导出视频的手动批注和已标记的体检项。先看版本与时间线偏移。批注只作为审片资料。详见[审片批注与版本对照](审片批注与版本对照-0.23.md)。

对工作台导出的视频使用 `export_verify(action=picture_start)` 启动画面体检，通过 `export_verify(action=picture_read)` 分页查看疑点。详见[画面体检与单镜头试修](画面体检与单镜头试修-0.22.md)。

先读取 `project_inspect(section=summary)` 的 `cut_locks`，再按需读取 `project_inspect(section=cut_review)`。时间码用于复核。文字差异不足以确认口误。详见[原稿复核、固定字幕与封面](原稿复核与封面-0.21.md)。

从 **0.20.0** 开始，`agent_mcp.py` 默认以 **`--toolset core`** 模式启动，面向任意外部 AI Agent（Claude Code、Antigravity、Cursor、ZCode 等）提供 **15 个高内聚、正交的通用视频剪辑工具**，覆盖 Vlog、访谈、教程、竖屏短视频、混剪、数码评测等任意视频类型，同时把工具 Schema 体积压缩约 80%。

原有 89 项专业/垂类工具完全保留：既可以通过核心工具 `tool_pack` 按需调用，也可以在 MCP 启动参数中传入 `--toolset full` 切回传统全量模式。

## 1. MCP 接入配置

```json
{
  "mcpServers": {
    "yingxu-workbench": {
      "command": "python",
      "args": ["-X", "utf8", "<工作台目录>/agent_mcp.py", "--toolset", "core"],
      "env": { "PYTHONUTF8": "1" }
    }
  }
}
```

ZCode 用户可直接运行：

```powershell
python -X utf8 connect_agent.py --apply --check
```

## 2. 15 项通用核心工具一览

| 阶段 | 工具名 | 用途 |
| --- | --- | --- |
| 环境与工程 | `workbench_status` | 查看服务版本、工程列表与 FFmpeg/GPU 编码就绪状态 |
| | `project_manage` | 创建/配置工程（画幅预设 `16:9_1080p` / `9:16_1080p` / `16:9_4k` / `1:1_1080p` / `4:5_1080p` 或自定义宽高、帧率 `1–120fps`、`fit_mode=cover/contain`、`audio_mode=timeline/narration/mixed`、全局 10-bit 色彩分级 `color_grade`、默认导出画质 `export_quality`）、版本回滚与变更对比 |
| | `project_inspect` | 紧凑分页读取 `summary` / `assets` / `timeline` / `captions` / `audio` / `exports` / `versions` / `quality` |
| 导入与感知 | `media_import` | 直接导入本地文件列表或目录，支持 `fast_scan=true` 并行高速入库 |
| | `media_inspect` | `library_sheet`（全素材库 16 格全景索引图并自动标记 `[LOG:*]` 疑似灰片）、`color_check`（10-bit/影调/饱和度与灰片诊断）、`contact_sheet`（带时间戳的多帧拼图）、`frame`（高清单帧/裁切放大）、`audio`、`transcribe`、`scenes`、`silence` |
| 时间线编辑 | `timeline_edit` | 原子事务操作：`append` / `insert` / `update` / `trim` / `split` / `move` / `delete` / `replace_all`；支持原声开关与音量、变速（`0.25–4.0x`）、画幅适配与缩放、超采样 Ken Burns 动态运镜（`motion`）、关键帧光影与聚光（`lighting`）、大字标题（`hero_titles`）、10-bit 色彩分级与 Log 还原（`color_grade`）、转场与增稳 |
| 叠层与字幕 | `overlay_edit` | 管理大字标题与前景抠像文字后置（`hero_titles`）、关键帧光影与聚光（`lighting`）、单镜头 10-bit 二级调色与 Log/LUT 还原（`color_grade`）、双行标注（`labels`）、画中画（`overlays`）与马赛克（`mosaic`） |
| | `caption_edit` | `replace` / `upsert` / `delete` / `clear` / `import_srt` / `auto_transcribe`；配合工程 `caption_style` 支持 `clean`（无黑框柔和投影去标点）/`classic`/`card`/`highlight` 预设 |
| 音频与配乐 | `audio_edit` | 配置音轨模式、独立口播路径/裁剪区间与自动去气口收紧（`tighten_narration`）、单曲/分段 BGM、自动避让（`ducking`）、音效点（`cues`）、全局增益与批量镜头原声（`clip_audio`） |
| | `audio_library` | 检索、试听并导入内置 CC0 音乐与音效库 |
| 渲染与交付 | `render_video` | 提交 `preview` 或 `export` 任务；支持 `quality` 清晰度档位（`draft` / `standard` / `high` / `master`，中间底片近无损缓存 + Lanczos 缩放 + 运镜超采样） |
| | `job_manage` | 查询 `status`、列出 `list` 或取消 `cancel` 后台任务 |
| | `export_verify` | `check`（哈希与解码校验）、`scan_start` / `scan_read`（异常帧扫描）、`deliver`（安全复制交付） |
| 交接与扩展 | `editor_exchange` | 与 Premiere / 达芬奇 XML、剪映明文草稿、OTIO 互导 |
| | `tool_pack` | 按需 `list` / `describe` / `call` 原有高级/垂类扩展包（`narration`、`finishing`、`review`、`style`、`transfer`） |

## 3. 典型通用剪辑工作流

1. **建项**：`project_manage(action="create", name="东京旅行 Vlog", preset="9:16_1080p", fps=60, fit_mode="cover", audio_mode="timeline")`
2. **导入**：`media_import(project_id=..., paths=["D:/footage/day1"])`
3. **低成本看素材**：`media_inspect(project_id=..., mode="contact_sheet", asset_id=..., frames=9)`，一张图看清整段素材节奏与秒数；需要听对话再调 `mode="transcribe"` 或 `mode="audio"`。
4. **编排与精修**：`timeline_edit` 批量 `append` / `split` / `trim` / `move`，开启原声 `audio_enabled=true`，添加 `transition_in={"type":"dissolve","duration":0.4}` 或变速 `speed=1.5`；用 `overlay_edit` 加标题或画中画，用 `caption_edit` 加字幕，用 `audio_edit` 配 BGM。
5. **预览与复核**：`render_video(mode="preview", start=0, seconds=10)` → `job_manage(action="status")` → `media_inspect(mode="contact_sheet", export_id=...)` 实际看成片效果。
6. **导出与交付**：`render_video(mode="export")` → `export_verify(action="check")` → `export_verify(action="deliver", destination=...)`。

## 4. 终端 CLI 与 Agent Skill

- **CLI 命令行模式（适合无 MCP 或脚本化 Agent）**：
  ```powershell
  python -X utf8 yingxu_cli.py --direct tools
  python -X utf8 yingxu_cli.py --direct call media_inspect --json '{"project_id":"...","mode":"contact_sheet","asset_id":"..."}' --save-media ./frames
  python -X utf8 yingxu_cli.py --direct call render_video --json '{"project_id":"...","mode":"export"}' --wait
  ```
- **Agent Skill**：将 `skills/yingxu-editor/` 复制或链接到宿主的 Skills 目录，Agent 即可自动掌握完整通用剪辑流程。
