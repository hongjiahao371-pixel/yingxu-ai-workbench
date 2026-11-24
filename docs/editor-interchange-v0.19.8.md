# v0.19.8：剪辑软件导入与导出

实机验证及后续修复见 [v0.19.9 客户端验证](editor-clients-v0.19.9.md)。下文的 741 项测试和未验证说明记录 v0.19.8 初次实现；现行客户端范围以新文档与 `editor_formats.client_checks` 为准。

在工作台「工程与验收 → 工程迁移与剪辑软件交接」使用，也可由外部 Agent 通过 MCP 调用。转换在本机后台执行，不操作正在打开的 Premiere、达芬奇或剪映窗口，不调用模型 API。

## 格式范围

| 软件 | 从该软件导入 | 交给该软件继续剪 |
| --- | --- | --- |
| Premiere Pro | 先导出 Final Cut Pro 7 XML，再检查、导入副本 | `timeline.xml`，在 PR 中导入；字幕另导入 SRT |
| DaVinci Resolve | 先导出 FCP 7 XML，再检查、导入副本 | `timeline.xml`，通过导入时间线使用；字幕另导入 SRT |
| 剪映专业版 | 明文 `draft_content.json` 或其目录 | `jianying_draft` 草稿目录，含画面、完整混音与基础字幕 |
| 其他支持 OTIO 的工具 | `.otio` 单个时间线 | `timeline.otio` |

这是交换格式适配，不是直接解析或生成 `.prproj`、`.drp`、`.dra`，也不是 Final Cut Pro X 的 `.fcpxml`。剪映新版本的加密草稿不读取，不尝试解密。未承诺 CapCut 国际版兼容。

## 导出方式

- **原素材与剪点**：引用原始素材、保留顺序和入点，附已经按剪点处理的整轨混音。标识、LUT、调色、增稳、裁剪和打码不会变成目标软件的原生效果，报告会提示这些差异。此模式不是保留外观的交付文件。含代码图形时拒绝输出缺失画面占位，需使用下面的成片模式。
- **保留成片画面**：要求当前工程版本已经有完整成片，并核对文件 SHA-256。将成片按原镜头分段引用，保住调色、标识、图形、打码和字幕，音轨从该成片提取。可以继续调整段落，但这些已经渲染进画面的效果不能单独修改。附带的 SRT 仅为备用，切勿重复叠加字幕。

两种方式都不是可编辑的原始声音分轨。导出目录另存 `captions.srt`、`source-map.json`、`interchange-report.json` 和操作说明。XML 非整帧源入点最多就近调整半个序列帧，逐项记录 requested/actual；不隐藏取整。成片画面模式不重编码画面。

媒体仍引用本机原路径，换机器需要迁移原素材并重新连接。映序完整工程迁移仍使用工程包功能；不是把任意交接目录当作完整素材包。

## 导入检查

导入先检查，再携带本次检查凭据创建新副本。工程、媒体文件状态、字幕内容或选项变化后需要重新检查。原工程文件和工作台当前项目不修改；失败不提交新项目。

可保留：顺序剪点、原片入点、首尾和中间留白、不重叠的画面轨、音频片段起止、剪映及 FCP7 片段固定音量、已验证的 Premiere 立体声声道路由、SRT/剪映字幕文字与时间。音频在本机按时间线混合为浮点 WAV；不做自动响度归一化或限幅。超过 0 dBFS 的混音会提醒。混音及原音频分轨清单保存在副本的 interchange 目录，字幕样式使用工作台设置。

以下情况明确报告并阻止导入：

- 素材缺失、重连目录存在多个同名文件、实际音轨缺失或素材时长不足。
- 视频轨道重叠、嵌套序列、转场、倒放、变速、生成器、禁用轨道/片段。
- 非整数序列帧率，以及超过当前三小时/5000 片段限制的工程。
- 不属于已支持的 Premiere 立体声配对路由的显式 XML 声道选择、声像自动化或多于两个声道的音频；需先在源软件整理为立体声混音，避免错误分配或重复混音。

一般原生视觉/声音效果默认也会阻止导入。只有明确选择「只取剪点，舍弃报告中的原生效果」才允许跳过这些效果；结构性问题仍然阻止导入。默认不把复杂工程静默压平。素材重连只在明确给出的目录搜索，唯一同名素材还会检查可读性和时长，但没有原文件哈希时不能证明内容完全一致。含外部实体、远程下载引用的 XML/工程不处理。

## Agent 调用

1. `editor_formats` 查询能力与限制。
2. 导出用 `editor_handoff(project_id, expected_revision, target, mode)`；target 为 `premiere`、`resolve`、`jianying`、`otio`，mode 为 `source` 或 `finished`。
3. 返回 `job_id` 后查询 `job_status` 到 done，读取实际 `path`、`folder`、`warnings`。不要把任务已提交当作成功。
4. 导入用 `editor_import(project_id, path, dry_run=true)`；可附 `captions_path` 和 `search_roots`。
5. 检查 `can_import`、`issues`、`warnings` 后，同样参数加 `dry_run=false` 和 `inspection_token`。任务成功后读取新的 `project_id`，再让 Agent 编辑该副本。

外部 MCP 可完成导入流程；内置 Agent 的全片范围可导出交接工程，但仍只编辑当前项目，不会自行跳转到导入的新项目。网页可以打开任务返回的导入副本。

## 验证与兼容性

本轮 741 项后端测试、3 项前端测试和网页生产构建通过，其中新增 15 项交换格式测试；没有调用模型 API。

自动验证覆盖真实 24 fps 片源在 30 fps 时间线的剪点往返、中文及特殊字符路径、三种目标格式、字幕、整轨音频采样、音频空隙与偏移、失联和歧义素材、过期检查凭据、原生格式和加密文件拒绝、非整数帧率拒绝、实体注入拒绝，以及真实后台 API 导入副本。另有不由本程序生成的手写 FCP7 XML 夹具，核对带一小时时码的源入点和片尾留白。真实成片模式验证了按镜头分段及不重复添加字幕。

`roundtrip_verified=true` 仅表示文件已通过适配器回读和剪点检查。`application_verified=false` 表示尚未在这三款客户端逐款打开验证；不据此声称所有软件版本或复杂工程都兼容。

格式依据与依赖：

- [Adobe：导出 Final Cut Pro XML](https://helpx.adobe.com/ie/premiere/desktop/render-and-export/export-files/export-a-project-as-a-final-cut-pro-xml-file.html)
- [Blackmagic：DaVinci Resolve Editor’s Guide](https://documents.blackmagicdesign.com/UserManuals/DaVinci-Resolve-20-Editors-Guide.pdf?_v=1757574010000)
- [OpenTimelineIO FCP7 适配器](https://github.com/OpenTimelineIO/otio-fcp-adapter)，固定使用 1.0.0。
- [pyJianYingDraft](https://github.com/GuanYixuan/pyJianYingDraft)，固定使用 0.3.1，仅调用草稿文件生成，不调用其 UI 自动化功能。这是社区格式适配，不是剪映官方接口。
