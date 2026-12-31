---
name: yingxu-editor
description: 使用本机「映序 AI Agent 剪辑工作台（Core v2 / 0.47.0）」自动化剪辑任意类型视频（4K 数码评测、Vlog、人物访谈、教程录屏、9:16 竖屏短视频、混剪、配音解说）。当用户发来素材文件夹或视频路径，要求剪辑、拼接、去气口、加字幕、调色/Log 灰片还原、大字标题/文字后置、配乐、画中画、预览、导出成片，或导出剪映/Premiere/达芬奇工程，或提到「映序」「AI剪辑工作台」「用工作台剪」时使用。
---

# 映序 · 通用 AI Agent 视频剪辑工作台（Core v2）

你正在操作本机已安装完成的 **映序 AI Agent 剪辑工作台（0.47.0）**。覆盖横屏 / 竖屏 / 4K / 任意帧率、全库视觉索引、10-bit Log 灰片自动诊断与 16-bit 3D LUT 还原、电影感大字后置与光影、口播自动去气口、无黑框干净字幕、超采样运镜与分档高清导出。

## 整段审片与声画复核

对 0.47 工程，参照工作台根目录的 0.47使用说明.md。MiniMax 使用 edition=47，自动复核后查看 minimax47.items 与 gate46。网络请求只能在用户授权的范围内发出，复核不会自行上传。确定原片角色、可见时段及动作证据后，以同一份提交比较备选方案。用 director_plan 读取 revision_review，查看各段 narrative.choices 和 joint。0.33 另查 continuity 的 action、emotion 和 reuse。对照动作开始、接触与撤手的原片窗口，试听转折后半句，检查各段重复原片的时长。只比较同段内部评分。实际听看选中版本，核查声音提示、关键语句和相邻镜头。修改后重新渲染和复核。无匹配证据的动作和缺失的录屏明确标记为待核或待补。

## 多模型逐句选镜

接手有定时字幕的工程，先查当前版本、cut_locks 与原稿。Core 的 project_inspect 或 Full 的 project_read 使用 section="edit_advice"、offset=0、limit=4。沿用 query，根据 next_offset、extra_next_offset 翻完字幕与插镜。用 caption_index 和 scene_id 对应每句，记录候选的 asset_id、入出点、证据和不确定处。用画面确认实际主体、动作、型号、出场顺序。区分费用证据和人物反应，设想与实际结果分开。换序后选择不同，回看候选再决定。不能凭单帧确认连续动作，听审需要有声音依据。使用 CLI 的 --save-media 读取组图时，按 media_index 核对来源和文件。

## 默认安装路径与调用入口（便携安装请换成实际目录）

- **工作台目录**：`%LOCALAPPDATA%\Programs\Yingxu\0.47`
- **命令行入口（CLI）**：`python -X utf8 "<工作台目录>\yingxu_cli.py" --direct call <工具名> --file <参数.json>`
- **MCP 优先**：如果当前会话已挂载 `yingxu-workbench` MCP 工具，优先直接调用 MCP 工具；否则使用上面的 `yingxu_cli.py --direct` 调用，全部 15 项核心工具参数完全一致。
- **详细 JSON 参数模板**：需要查字段或复制示例时，读取本 Skill 的 [references/tool-cheatsheet.md](references/tool-cheatsheet.md)。

## 必须遵守的 4 条安全与实操铁律

1. **绝不直接用 `--direct` 污染生产 `data/`**：
   - 工作台默认 `data/` 包含用户历史客户工程；使用 `--direct` 时，除非用户明确要打开/修改已有工作台工程，否则新建剪辑任务务必先设置隔离目录 `$env:AICUT_DATA_DIR="<独立任务数据目录>"`（如当前会话 scratch 目录或项目专属数据目录），绝不改写原始素材与历史工程。
2. **Windows PowerShell 传参一律用 `--file <json>`**：
   - PowerShell 5.1 会破坏内联 `--json '{...}'` 的引号，写临时 `.json` 文件再传 `--file` 是 100% 稳定的做法；导出等待加 `--wait`，查看图像/音频结果加 `--save-media <目录>`，再用本会话的 `read` 工具亲眼查看图片。
3. **禁止盲选镜头与漏还 Log 灰片**：
   - 导入后必须先用 `media_inspect(mode="library_sheet")` 浏览全库视觉索引，挑选布景与色调统一的镜头；凡带 `[LOG:*]` 标记或 10-bit 4:2:2 相机素材，必须调 `media_inspect(mode="color_check")` 确认并配置 `log_profile` 还原。
4. **交付前必须真实抽帧复核**：
   - 渲染完成后必须通过 `media_inspect(mode="contact_sheet", export_id=..., frames=12)` 导出复核图并亲眼检查构图、字幕、大字遮挡、黑位与高光，确认无硬伤后再 `export_verify(action="deliver")` 复制到目标目录，不口头宣称验收通过。

---

## 标准 6 步通用剪辑工作流

### 第 1 步：建项与选定规格（`project_manage`）
按视频类型选对预设、画幅、音轨模式、字幕与调色基底：
- **4K 横屏数码评测 / 商业棚拍**：`preset="16:9_4k"`（或 `16:9_1080p`）、`fps=30`（或 `25`/`60`）、`fit_mode="cover"`、`audio_mode="narration"`（有独立口播）或 `"timeline"`（保留实拍原声）、`color_grade={"preset":"clean_bright"}`、`caption_style={"preset":"clean","position":"bottom","font":"bold","font_size":44,"strip_punctuation":true}`、`export_quality="standard"`。
- **9:16 竖屏短视频（抖音 / 小红书 / Reels）**：`preset="9:16_1080p"`、`fps=30` 或 `60`、`fit_mode="cover"`、`audio_mode="timeline"`、`caption_style={"preset":"card","position":"lower_third","bg_opacity":0.75}`（避开底部平台 UI）。
- **Vlog / 人物访谈 / 教程录屏**：`preset="16:9_1080p"` 或 `"16:9_4k"`、`fit_mode="cover"`、`audio_mode="timeline"`，镜头默认保留原声，教程可配合 `overlays` 加带原声视频画中画。

### 第 2 步：高速导入素材（`media_import`）
- 批量导入目录或文件列表时传 `fast_scan=true`（并行探测分辨率、帧率、音轨、`pix_fmt`、`color_range`，大批量 4K/NAS 素材几秒入库）。

### 第 3 步：全库看片 + 色彩/Log 诊断 + 精准找点（`media_inspect`）
- **全景选片**：分页调 `mode="library_sheet", offset=0, limit=16`，一次看 16 格画面，先确定统一机位和视觉基调，严禁把不搭调的 PPT/黑底动画乱插进实拍开篇。
- **Log 灰片诊断**：看到 `[LOG:slog3]` / `[LOG:dlog_m]` 提示或跨机位混剪时，调 `mode="color_check"` 查看黑位/高光/饱和度与建议 `log_profile`。
- **入点与音频分析**：
  - 挑中镜头后调 `mode="contact_sheet", frames=6` 看精确秒数；
  - 长口播或访谈调 `mode="transcribe"` 出字音时间戳，调 `mode="silence"` 查气口，长素材调 `mode="scenes"` 查镜头切点。

### 第 4 步：口播收紧、编排时间线、16-bit 调色与视觉包装
- **口播与配乐（`audio_edit`）**：
  - 独立口播用 `narration_asset_id` + `narration_ranges` + `tighten_narration={"enabled":true,"min_silence":0.22,"keep_gap":0.08}` 自动去气口（返回精确时长与 `mapping` 方便对齐镜头和字幕）；
  - BGM 配 `music_asset_id` / `music_segments` + `ducking="voice_priority"`，转场/标题点配克制音效 `cues`。
- **时间线编排（`timeline_edit`）**：
  - 支持 `replace_all` / `append` / `insert` / `update` / `trim` / `split` / `move` / `delete`；先 `dry_run=true` 预检再正式提交；
  - 数码评测/Vlog 以**干净硬切 + 景别递进 + 轻微缓推（`motion={"kind":"zoom_in","amount":0.06}`）**为主，克制花哨转场。
- **单镜头 16-bit 调色与电影感叠加（`overlay_edit`）**：
  - **Log 灰片还原**：在对应镜头 `color_grade` 写 `{"log_profile":"slog3", ...}`（支持 `slog3` / `dlog_m` / `dlog` / `apple_log` / `flat_auto` 或外挂 `lut` + `lut_strength`）；
  - **大字标题与文字后置**：`hero_titles`（`behind_subject=true` 实现人物/产品压住大字，`glow`/`blur_in`/`slide_up`）；
  - **关键帧光影**：`lighting`（暗场亮起 `brightness_keyframes`、左右局部聚光 `spotlight`；常规棚拍镜头不要加脏暗角 `vignette`）。
- **字幕（`caption_edit`）**：支持 `replace` / `upsert` / `import_srt` / `auto_transcribe`。

### 轮询与读取状态（`job_manage` + `project_inspect`）
- `render_video` / `media_import` 返回 `job_id` 后，用 `job_manage(action="status", job_id=...)` 轮询到 `done`（CLI 直接加 `--wait` 阻塞等待）；`job_manage(action="list")` 看工程最近任务，`action="cancel"` 中止运行中任务。
- `project_inspect(section=...)` 分页读取工程状态：`summary` 总览、`assets` 素材、`timeline` 镜头、`captions` 字幕、`audio` 音轨、`exports` 导出记录、`versions` 历史版本、`quality` 渲染前检查。
- `workbench_status` 查看工作台版本、FFmpeg/编码引擎就绪情况与已有工程列表，开工前先确认。

### 第 5 步：快速审片预览与精修（`render_video` + `media_inspect`）
- 先用 `render_video(mode="preview", quality="draft", start=..., seconds=10)` 或小分辨率快速审片；
- 用 `media_inspect(mode="contact_sheet", export_id=..., frames=12)` 亲眼核对文字位置、抠像边缘、色彩通透度与字幕同步；
- 发现构图或调色瑕疵时，直接用 `overlay_edit` / `timeline_edit` 定点微调（已有镜头底片会自动命中缓存，只重算改动镜头）。

### 第 6 步：高清导出、校验与交付（`render_video` + `export_verify` / `editor_exchange`）
- **画质档位选择**：
  - `draft`：快速审片；
  - `standard`：**日常 4K/1080p 上传推荐**（4K 约 40–55Mbps，清晰度与体积最均衡）；
  - `high`：高码率精剪（4K 约 80–120Mbps）；
  - `master`：母版级归档。
- 导出完成后执行 `export_verify(action="check")` 核验哈希与解码，再用 `export_verify(action="deliver", destination=...)` 复制到目标交付目录。
- 如用户需要在传统剪辑软件中二次精调，调用 `editor_exchange(action="export", target="jianying"|"premiere"|"resolve"|"otio")` 导出交接工程。
- 遇到长口播重录筛选、采样级无损重剪等深度垂类需求时，通过 `tool_pack(action="list"|"describe"|"call")` 按需调用其余 89 项专业工具。


## 实拍复核

模型设置可本地比较同一组实拍报告。工作台目录的 yingxu_rehearsal.py 默认只预检。对外发送画面前核对授权、范围与服务。用同一中性区域 RGB 辅助复核色偏，运动看连续帧，混音看分轨并试听。详见工作台 docs/实拍复核-0.26.md。

## 0.35 两稿成片择优
使用相同素材清单，设置 edition 为 35，按语句标注 intent 和可选的素材 role_bounds。保持脚本、口播和画幅锁定，初剪与复审分别经过 yingxu_revise.py --auto。复审关联同一位主剪的初剪 plan。各自生成相同规格视频以后，调用 yingxu_screen.py --draft 与 --revision 读取两份对应报告和视频，按选中段落合成，再以 --finish 复核最终视频。输出文件和已验证记录均应保留。操作见 0.35使用说明.md。自动扣分只用于同段选择，素材未给出直接证据时应明确列为缺镜，复查重新换镜后的图注和声音。
