原片与跟踪见 [0.51 使用说明](0.51使用说明.md)。多轨精修与待审提案见 [0.50 使用说明](0.50使用说明.md)。精修版本和源工程 revision 独立，使用 layer_inspect 返回的 version 提交 layer_propose。

映序 0.47 的 MiniMax 参数、复审和 CLI 示例见 [使用说明](0.47使用说明.md)。

> **当前 0.51.0**　[跨模型选镜与验证](docs/跨模型选镜与验证-0.25.md)。Core 的 project_inspect 和 Full 或内置的 project_read 都能读取 edit_advice。检查本页和额外插镜的游标，不把素材描述写成已验片。

实拍复核已加入模型设置。可导入同一组素材的两份本地报告，对照逐镜选画、动作连续性、局部 RGB 与分轨量测。具体操作见 docs/实拍复核-0.26.md。


> **0.24.0**　[剪辑判断](docs/剪辑判断-0.24.md)。用 `project_inspect` 的 `edit_advice` 读取逐句画面依据、可选入点、字幕外插镜和配乐段落。先对照候选源画面，保留原稿、口播及现有锁定。

> **0.23.0**　[审片批注与版本对照](docs/审片批注与版本对照-0.23.md)。Core 用 export_verify 的 review_read 读取手动批注及已标记的疑点。picture_start 与 picture_read 仍可逐帧检查导出，分页查询体检结果。

> **0.21.0**　[原稿复核与独立封面](docs/原稿复核与封面-0.21.md)。Core 模式用 project_inspect 读取 summary 和 cut_review，完整工具集用 project_read。修改前检查 cut_locks。单独调整口播避让时保留已编排的分段配乐和音效。

> **此前 0.16.0：42 项 MCP 工具，450 项测试通过。** 新增 `project_handoff` 和网页“复制当前交接单”，汇总真实版本、有效/过期决定与待复查入口；实际 MCP 已验证，只读检查没有改变现有工程或新增模型请求。[项目交接说明](docs/project-handoff-v0.16.md)。下方为此前功能与验收记录。

> **此前 0.15.29：41 项 MCP 工具，437 项测试通过。** 新增 [局部改口播后恢复精剪层](docs/finishing-retime-v0.15.29.md)。镜头索引优先返回校正后的当前字幕，避免标识再次引入旧错字。摘要只返回紧凑状态；文稿、镜头索引与详细数据可以分页查询，避免大项目反复撑满上下文。见 [紧凑工程查询](docs/compact-project-v0.15.27.md)、[导出与识别保护](docs/export-sound-guard-v0.15.26.md)。已通过真实 GLM 的 13 分 16 秒长片执行、完整导出与复制验证；过程中有监督纠错，不代表无人审片或客户商业验收。[实际长片结果](docs/actual-long-film-v0.15.29.md)。

`inspect_frame` 支持主图与最多 4 张真实来源同时对照，以及按原像素局部放大。观察不足时保留未确认，不改变成片。[实物对照](docs/frame-comparison-v0.15.17.md) · [局部观察](docs/source-crop-v0.15.18.md)。

可搜索真实视觉观察、读取下一批镜头并检查原片重复使用。见 [镜头检查与实际范围](docs/storyboard-focus-v0.15.16.md)。以下保留功能演进说明，版本与验收状态以本页顶部为准。

> **0.15.1：36 项 MCP 工具，新增同曲段匹配与实际剪后音轨复核。** `listening_align` 查同一乐句的候选入点；`narration_verify` 重新识别实际精剪口播，结果可分页核对和逐处回听。详见 [试听对齐](docs/listening-alignment-v0.15.1.md) 和 [剪后复核](docs/compiled-narration-verification-v0.15.1.md)。

> **0.15 新增长口播分批编辑：35 项 MCP 工具。** `narration_patch` 支持逐句替换、续接、排序和句后试听；未完成草案不能误导出。见 [分批口播操作](docs/incremental-narration-v0.15.md)。

> **真实模型验收进展：GLM 已完成一条 18.63 秒新片的剪辑、导出与复制，经主 Agent 复查修复首尾淡入淡出错误。** 这是有反馈的真实迭代，尚非商业长片全自动验收。这是早期短片阶段记录；完整耳夹项目已推进至顶部链接的 0.15.29 长片验证结果。[短片验收范围](docs/actual-model-acceptance-v0.14.7.md) · [完整进展](docs/completion-audit.md)。

> **0.14 更新：长任务续编、完整工具结果取回、参考片分页与抽帧。** MCP 共 34 项工具；新增 `agent_history_read/reference_read`。详见 [长任务与参考证据](docs/agent-continuation-v0.14.md)、[交付与复查](docs/delivery-v0.13.md) 与 [完成情况审计](docs/completion-audit.md)。

0.14.5 修正 59.94fps 源片到 30fps 时间线的帧数边界，并在长任务上下文整理时保留真实素材编号。实际渲染仍核验完整帧数；不循环或定格补齐短素材。见 [帧数与上下文修正](docs/frame-coverage-v0.14.5.md)。

> **0.11 更新：静态图、可编辑示意动画、增稳后打码进入精剪时间线。** MCP 共 26 项工具。新增 `graphic_create`，`production_edit` 支持 `redactions`；详见 [图形与打码流程](docs/native-media-v0.11.md)。

> **0.10 更新：新项目已能从工作台时间线直接准备精剪。** 新增 production_preflight / production_release 和 production_prepare 本地任务，外部 MCP 共 25 项工具。请先读 [新片完整流程](docs/native-project-v0.10.md)。旧项目仍支持 [导入制作计划](docs/production-plan-v1.md)。

# 映序工作台：AI Agent 接入（0.16.0）

内置 Agent 可明确选择「不设请求次数上限」，开始与继续任务均支持；取消次数上限后仍保留手动停止、接口失败和连续工具失败停止。[连续模式](docs/continuous-mode-v0.15.5.md)。

0.15.14 为既有口播增加只移动和只校字操作，保留已确认的剪点与局部复核绑定，避免重传选段造成回退。[保留剪点的修订](docs/preserve-cuts-v0.15.14.md)。

0.15.13 新增可按关键词检索的素材与已选口播简洁索引，避免大页探测数据挤占上下文；原始详细证据仍可按索引取回。[索引与实际验证](docs/compact-indices-v0.15.13.md)。

0.15.12显式提示局部识别的异常长字音，识别冲突时取更短、互不重叠的原音窗口复核，防止把漏识别的重录误认为慢读；另说明镜头单元重复展示跨镜头字幕不等于声音重复。[实际例子与边界](docs/asr-conflicts-v0.15.12.md)。

0.15.11 为 Windows 短暂文件占用增加本地原子保存重试，不重试付费请求或剪辑操作。[任务记录保存](docs/state-save-v0.15.11.md)。

0.15.10 增加 `narration_read(section="take_context",take_id,review_id,start,seconds)`，把单个问题的当前选段、邻段和精确字音一起返回。上下文整理保留已存在的局部复核索引，避免反复重查整批。每次读一个问题后立即保存小批修订。[局部修订](docs/focused-repair-v0.15.10.md)。

0.15.9 增加局部原音重新识别和来源绑定剪点，不覆盖原始识别。[局部复核](docs/local-source-review-v0.15.9.md)。0.15.7 修复执行队列清空历史工具调用的问题；旧记录仅凭执行日志恢复，不重放。[修复证据](docs/tool-history-v0.15.7.md)。

0.15.6 新增连续 Agent 推理强度设置，并记录每次实际输出预算与档位；默认不传额外参数。当前 GLM 长片验收采用 low、单次输出预算 8192，服务商额度与任务请求次数分别记录。[实际证据与设置范围](docs/reasoning-effort-v0.15.6.md)。

0.15.4 整句优先按原始片段编号选取，软件读取剪点；显式指定插入位置，并提示原始时间回跳。[操作与本轮真实结果](docs/source-selection-v0.15.4.md)。

0.15.3  内置 Agent 改为逐段接收模型回复，完整结束后才执行工具；中断不自动重试，不把缺失用量记为零。[长回复接收与验证](docs/agent-streaming-v0.15.3.md)。

0.15.2 新增 `narration_read(section="transcript_overview")`：先取完整句段概览，按需读取局部逐字时间，分批保存后继续下一批。实际长片验证发现的反复读取问题与修正范围见 [长口播读取说明](docs/narration-overview-v0.15.2.md)。

0.14.4 收紧单帧观察范围，区分原素材与已渲染画面；口播计划增加原始首尾字及疑似漏首／尾字提示，防止校正字幕掩盖实际剪点问题。[实际案例与限制](docs/frame-and-word-evidence-v0.14.4.md)。

0.14.3 修正真实模型验收发现的输出预算不一致：内置 Agent 使用已保存的单次输出预算，失败回复也保留服务商用量；没有返回的部分标为未知。截断工具指令仍不执行，也不自动重试。详见 [修正与验收记录](docs/model-budget-v0.14.3.md)。

0.14.2 补齐内置 Agent 的整片导出与指定目录交付：仅标识或仅调色任务也可完整渲染，修改范围仍受限制。开始或继续任务时可填写 `delivery_directory`，执行器只允许复制到这个目录；未指定时不向模型开放复制工具。详见 [内置 Agent 导出与交付](docs/agent-delivery-v0.14.2.md)。

0.14.1 新增口播核对：保存选段后调用 `narration_read(section="audit", basis="draft")`，编译后使用 `basis="compiled"`；按返回的 `next_offset` 逐页读取。完整选段文字重复不能通过更换句子编号绕过；有意重复需明确理由。文稿未匹配项只提示核对原音，不能改字幕伪装补回语音。详见 [口播对照说明](docs/narration-audit-v0.14.1.md)。

工作台提供真实的本地剪辑工具。Agent 负责理解文稿、查看素材和决定修改，工作台负责保存工程、检查、渲染和交付。不同模型可以调用同一组工具，但工具接口不会自动让不同模型具备相同的审美与听辨能力。

## 新片镜头编排（0.8）

新增「镜头编排」页面与 `storyboard_read / storyboard_assign / storyboard_apply` 三个工具，外部 MCP 共 20 项工具。内置 Agent 只有在「完整剪辑」范围才能保存编排和组装，其他范围可读取。

流程：先扫描真实素材，识别并精剪口播，或导入准确字幕 → `storyboard_read(section="units")` 读取单元 → `storyboard_read(section="candidates", unit_id="返回的编号")` 查看候选 → 必要时 `inspect_frame` 核对 → 分批 `storyboard_assign` 保存 → 完整后 `storyboard_apply(dry_run=true)` 检查 → 实际写入 → `run_job(kind="preview")` 预览。

网页可以完成同样操作，也可点击「交给 Agent 编排」预填目标；这个按钮不会立即产生付费请求。仍需在 Agent 页选择范围、请求次数和是否发送抽帧，再开始执行。

每个单元来自工程内准确的口播时间，画面时长为整数帧，试听窗口不被常规镜头节奏拆开。10 秒试听保留为一整个单元。无口播时间或只有估算字幕时，编排不会按字数猜时长。该步骤不会改变口播、试听录音、字幕和混音设置。

候选是本地文字匹配与时长筛选，不是视觉模型完成的选片。没有文字匹配、视觉解读、足够长素材时会明确提示；不自动拿任意素材填洞。Agent 在开启视觉权限后成功解读的实际抽帧，会记录素材指纹、时刻、模型和运行编号；同文件的后续编排可复用观察，文件变化后不沿用旧观察。单帧记录不能冒充整段审核，外部 Agent 的原生图片查看也不会自动记为内置视觉模型的观察。

保存示例（编号取自真实返回值）：

```json
{"project_id":"实际项目编号","expected_revision":3,"assignments":[{"unit_id":"u0001","asset_id":"实际素材编号","source_in":2.5,"reason":"背部接口特写对应连接方式的这句口播"}]}
```

`storyboard_assign` 支持部分保存、`dry_run`、`remove` 列表；返回 `can_apply=false` 可能仅因其他单元未分配，不妨碍这批有效选片保存。一次失败不会部分写入。每次修改必须使用最新 `expected_revision`。

`storyboard_apply` 要求全部单元已分配、素材存在且未变化、入点和时长不过界。已有时间线需要 `replace_existing=true`；有锁定镜头仍拒绝整体替换。口播/试听/镜头节奏改变或时间线被其他操作修改后，旧方案必须 `storyboard_assign(reset=true,assignments=[])` 重新编排。重新编排仅清空草案，当前时间线保留到新方案完整并写入，历史版本可恢复。已写入的方案不会重复追加镜头。

当前每个单元使用一段画面，还不支持在同一单元内任意分割、叠加多机位。局部修改已有成片仍使用 `project_edit`；声音设计、调色审美、最佳重录判断和最终审片并未因这一页自动完成。

## 直接在工作台运行 Agent（0.7）

现在有两种入口：工作台内「AI Agent」页面使用已保存的模型 API 连续执行；外部 Agent 仍可通过下方 MCP 操作同一组工具。

先在「文稿与声音」配置脚本、原始口播和素材目录，按需要设置音乐与 LUT。进入「AI Agent」填写具体目标，选择完整剪辑、仅标识、仅颜色、仅声音设置或只检查，设定本轮模型请求上限，再点击「开始连续执行」。后台会把真实工具结果回传给模型，让模型继续决定下一步。工具参数和修改范围由服务端校验，每次实际修改保留历史版本。

默认最多 8 次模型请求，可选择 1–32 次，也可明确勾选「不设请求次数上限」；视觉解读也计数。每次输出使用「模型与引擎设置」里的单次输出预算（默认 4000 tokens，可配置 256–64000），实际费用取决于服务商和上下文，次数不是金额上限或账户余额。有限模式次数用完会停止新请求并保留修改；可补充要求、追加次数或取消上限后继续。不限次数模式继续任务时沿用该模式。服务端失败或超时不会自动重试；正在返回的请求可能已经计费。

执行记录展示每次模型请求、工具调用、错误、工程版本和服务商返回的用量。点击「停止后续执行」会阻止后续工具调用，并取消正在运行的本地子任务；正在返回的模型请求可能无法撤回。恢复时撤销未执行的旧指令并要求读取最新工程，不自动重放状态不明的修改。服务重启后的任务标为中断，需要手动继续。执行期间该项目的手动写入和另一轮 Agent 被阻止，避免相互覆盖。

「允许发送素材抽帧」默认关闭。启用后，`inspect_frame` 提取真实画面并使用配置的视觉模型解读，该模型需要支持图片输入；纯文字模型不能据此声称看过画面。关闭时只提取画面供人查看，返回明确的未审阅说明。语音片段暂未发送给模型，Agent 不具有音频听辨证据，请在口播精剪页回听。

内置执行器仅操作当前项目，不提供命令行、任意代码、外部发布或任意路径访问工具。文件来源、还原 LUT 由用户在项目设置中预先选择；Agent 不能自行解除锁定镜头。内置流程不启动额外的 AI plan/understand/revise/sound_design 等任务，避免绕过次数预算；它自己通过结构化工具编排修改。声音范围支持配乐/音效增益、显式音效点位、分段选曲和重新混音；音频感知与审美仍需实际回听。完整剪辑范围可调用本地扫描、识别、运动分析、口播精剪、渲染与 Concat 等任务。

模型结束一轮后显示「待验收」，不等于已经全片观看、听审或达到商业交付质量。成功的抽帧、工具检查、生成预览，分别只证明对应步骤完成。

开始任务可填写「成片保存目录」，必须是本机或共享盘的完整目录。继续任务时沿用已保存目录，也可修改或清空。只检查任务不提供交付；其他范围在完成当前完整导出且检查通过后可以复制，仍不能修改范围之外的内容。留空时只保留工作台内部导出，模型不能自己选择保存目录；已有文件不覆盖。

本机接口：`GET/POST /api/projects/{pid}/agent-runs`；`POST /api/agent/runs/{rid}/stop`；`POST /api/agent/runs/{rid}/resume`（`additional_requests` 或 `request_limit: null`，可选 `instruction/delivery_directory`）。开始请求填写 `instruction/scope/request_limit/allow_vision`，其中 `request_limit: null` 明确开启不限次数，可选 `delivery_directory`；继续接口不传目录则保留，传空字符串则关闭复制。所有写请求沿用 `X-Workbench: 1` 和仅本机访问限制。只读记录不返回模型密钥或私有对话上下文。

## 打开与连接

1. 双击本目录的 `打开工作台.cmd`，浏览器会自动打开工作台地址（默认 `http://127.0.0.1:9283/`，端口被系统保留时自动改用可用端口，实际地址见启动输出或 `data/server.port`）。
2. 进入「精剪规范与 Agent」，点击「复制 Agent 连接配置」。
3. 将配置加入支持本地 stdio MCP 的 Agent 客户端。配置只包含本机 Python 与桥接脚本路径，不含模型密钥。本机也有 `Agent连接配置.json` 副本。
4. 客户端调用 `workbench_status`，当前应返回版本 0.16.0，且 `restart_required=false`；再通过 MCP `tools/list` 确认 42 个工具。工具数量以实际列表为准，不从历史更新说明推断。

桥接程序为 `agent_mcp.py`，只连接本机工作台。默认服务尚未启动时会调用本机启动器；更换目录或电脑后，应重新生成连接配置。它不会自动替用户更改任意 Agent 客户端设置。

已保存的智谱配置继续可用。外部 Agent 的推理费用由其客户端决定；工作台内的模型任务使用工作台设置的 API。扫描、检查、渲染和复制交付不请求语言模型。`understand`、AI `plan`、`revise`、参考解读和声音设计等任务可能调用已配置服务商；开始前由 Agent 明确这次任务范围，不因失败盲目反复请求。

## 工具与最短流程

0.5.1 新增三项只读工具（0.8 外部 MCP 共 20 项）：`production_recipe_list` 列出已冻结的完整制作配方；`production_recipe_read` 按 summary/scenes/audio/dependencies/files 分页读取，source 按 file_id 读取原脚本；`production_recipe_verify` 按批次核对依赖存在性、大小和已有哈希。默认不执行资料内脚本，也不自动套用到新项目。

继续漫步者 V7 时，先读取 `recipe_id="edifier-v7"`，尤其是 baseline 和 audio。它的锁定底片、实际 graphics.py 与 V6 编码音轨比通用样式默认值更准确。完整配方及单镜头复现说明位于 `data/recipes/edifier-v7/开始阅读.md`。风格 Skill、可复用工具、这条片子的实际制作参数是三份互补资料。

| 工具 | 用途 |
| --- | --- |
| `workbench_status` | 版本、项目、当前模型名称；不返回密钥 |
| `agent_history_read` | 分页读取任务要求、工具参数/完整结果和上下文归档 |
| `reference_read` | 分页读取候选镜头、深度解读及来源绑定的单帧观察 |
| `project_create` | 创建空工程 |
| `project_read` | 分页读取素材、镜头、字幕、选段或制作规则 |
| `project_edit` | 按范围原子修改，可先 dry_run，保存可恢复版本 |
| `sound_read` | 读取已应用声音方案、可选音频、参考数值与声音候选 |
| `sound_plan` | 直接编排音效和分段配乐，试听保护、版本检查、可恢复 |
| `sound_audition` | 返回素材、参考、音效或导出混音的真实 WAV 与实测电平 |
| `graphic_create` | 创建可编辑的参数对比或信号流程示意素材 |
| `production_preflight` | 检查新项目能否从当前时间线准备精剪 |
| `production_release` | 保留历史与调色，返回源时间线修改口播、编排和声音 |
| `production_attach` | 核对并接入同版精剪计划，不执行外部脚本 |
| `production_read` | 读取实际参与渲染的标识、调色、增稳和依赖 |
| `production_edit` | 修改已接入项目的双行标识、试听标题和素材调色 |
| `production_recipe_list` | 列出只读历史制作配方 |
| `production_recipe_read` | 分页读取历史配方及项目资料 |
| `production_recipe_verify` | 检查历史资料及其依赖文件 |
| `storyboard_read` | 读取口播单元、缺口和候选实拍 |
| `storyboard_assign` | 分批保存选片、入点与理由 |
| `storyboard_apply` | 检查完整编排并组装真实时间线 |
| `quality_check` | 检查工程结构和已登记的精剪规则 |
| `run_job` | 启动扫描、识别、口播实际裁切、分析、预览、渲染或 Concat 任务 |
| `narration_read` | 读取原始字幕、重录候选、选段计划和来源映射 |
| `narration_plan` | 检查并保存原片选段与句后试听插入计划 |
| `narration_patch` | 分批保存、替换、排序长口播选段；未完成草案不能编译 |
| `narration_audition` | 返回原片或精剪音轨的真实短音频，使用 MCP 原生 audio 内容 |
| `listening_align` | 在同曲录音中搜索同一乐句候选；不改增益或时间线，弱匹配不认定成功 |
| `job_status` | 查询任务状态，不重复启动任务 |
| `cancel_job` | 取消运行任务 |
| `project_restore` | 恢复已有版本，同时备份当前工程 |
| `inspect_frame` | 返回工程内真实媒体指定时刻的图片 |
| `workflow_read` | 读取当前阶段、待办、问题与复查依据、交付记录 |
| `review_update` | 登记问题；用当前版本实际抽帧/音频和结论记录局部复查 |
| `delivery_check` | 核对完整成片版本、文件哈希、解码报告与未解决问题 |
| `deliver_export` | 检查通过后复制当前完整成片，保留重名文件并复核哈希 |

推荐：读取项目和 `editing_rules` → 查看素材与相关时刻 → 提交 `dry_run` → 无错误再提交同一修改 → 结构检查 → 生成受影响片段预览 → 查看/回听 → 完整渲染 → 查询完成 → 复制到用户指定的「成片」文件夹。

已接入 production 计划的项目改用 `production_edit`，下方通用 `project_edit` 的修改示例仅适用于未接入项目。两者的坐标和能力不同，不可混用。内置 Agent 的修改范围、预算、版本保护和取消机制同样适用。

新项目先用 `set_project` 设置文稿路径、素材根目录、口播路径，再执行 `scan`，从扫描结果读取真实素材编号，不能编造素材或视频内容。项目摘要包含当前版本和历史版本；每次修改前读取最新 `revision`。异步任务返回 `job_id`，后续查询它，不要重复提交渲染。

完整工具参数由 `tools/list` 提供，工程字段例子由 `project_read(section="editing_rules")` 提供。以下仅说明典型请求，示例编号需替换成真实返回值。

```json
{
  "project_id": "实际项目编号",
  "expected_revision": 3,
  "scope": "labels",
  "dry_run": true,
  "operations": [{
    "op": "update_scene",
    "scene_id": "实际镜头编号",
    "patch": {
      "title": "",
      "labels": [{
        "primary": "MR4BT",
        "secondary": "4.5 英寸",
        "x": 0.62,
        "y": 0.04,
        "on_light": true,
        "emphasis": true,
        "start": 0,
        "end": 3
      }]
    }
  }]
}
```

`x` 是文字水平中心占画幅宽度的比例，`y` 是第一行顶部占高度的比例，时间是镜头内秒数。先看实际画面再定位；固定坐标不等于已经自动追踪产品。长文字应精简或拆成另一处信息，不挤进产品上方。1080p 默认两行 44/40 px，其他尺寸等比缩放；本机使用可用的粗体中文字体。

## 只改用户指定的部分

- `labels`：只改镜头标识和旧标题，保留原自动音效触发依据。
- `color`：只改基础曝光、饱和度、降噪、增稳和素材 LUT / Log 标记。
- `audio`：只改独立口播模式的配乐文件、配乐和音效增益、自动音效开关。
- `full`：允许配置项目、替换时间线、更新口播选段和试听记录等更广修改。

版本冲突或镜头锁定会拒绝修改；一次操作中任意项不合法，不保存其余项。`dry_run` 不生成新版本。范围约束针对 `project_edit`；不要用另一个 `revise` 或重新生成方案任务绕过用户的局部修改要求。

## 口播、试听和颜色的真实范围

**口播选段：现在会真正裁切。** 先保存原始口播路径，执行本地 `transcribe`，或通过 `full/set_project/source_captions` 导入与原文件对齐的字幕（`start/end/text`，可带逐字 `words: [{start,end,text}]`）。识别原文件不会覆盖已有精剪成片字幕。`narration_read(section="duplicates")` 只给出相似候选，Agent 仍须核对哪遍完整、正确。

按下面的顺序操作：

1. 读取 `narration_read(section="summary")`。长口播先分页读取 `section="transcript_overview"`，取得完整句段文字、原始时间和 `index`；每批核对后先保存选段，再按 `next_offset` 继续。需要局部断句时用 `section="transcript", offset=index, limit=1` 读取该句逐字时间。核对候选录音可调用 `narration_audition(source="original", start=原片秒数, seconds=最多30秒)`；返回实际 MP3 不代表调用方具有听觉能力。
2. 短口播可用 `narration_plan(dry_run=true)` 检查完整选段和试听，再以同一版本号保存。长口播使用 `narration_patch` 分批保存，读完全文并核对全部选段后才 finalize；未完成草案不能编译。每个 take 填 `take_id/sentence_id/source_start/source_end`，时间都指原文件；`gap_after` 默认 0.12 秒。相同语义的重录使用相同 `sentence_id`，禁止无说明地保留多遍。参数见 [分批口播操作](docs/incremental-narration-v0.15.md)，每次保存后使用返回的新版本号。
3. 调用 `run_job(kind="narration_compile", expected_revision=保存后最新版本)`，用 `job_status` 查询；这一步才会实际生成 48kHz 双声道音轨。保留 1.0× 语速，只对安静剪点做最多 3ms 边缘淡化；仍有字音的剪点不会强行消音，必须回听。
4. 读取 `narration_read(section="mapping")`，检查原片到成片的时间对应、字幕和试听位置，并通过 `narration_audition(source="compiled",...)` 核对剪点。生成音轨为试听预留静音；实际试听在完整混音时加入。
5. 执行 `run_job(kind="narration_verify")`，等该 job 完成后，分页读取 `narration_read(section="verification_issues")` 和 `section="verification_script"`；这是对实际生成音轨的再次识别。差异与未匹配项需核对，不直接认定漏句，也不能通过改字幕掩盖真实断字。没有音频感知时明确记录未听审。
6. 按新的成片时间安排画面和标识，再预览、回听、完整导出。原始口播始终保留；每次保存和编译都有可恢复版本。

已知逐字时间内的剪点会被拦截，包括型号尾字。没有逐字时间时不能承诺字音保护；若截断无逐字对齐的字幕，需要调整选段或提供已核对的 `text`。原始文件、试听来源、选段映射或精剪音轨改变后，旧编译不能继续冒充有效结果。旧 `set_takes` 仍只登记台账；不要用它替代新流程。

```json
{
  "project_id": "实际项目编号",
  "expected_revision": 3,
  "dry_run": true,
  "takes": [
    {"take_id":"retake-2","sentence_id":"intro-1","source_start":8.2,"source_end":12.6,"gap_after":0.12},
    {"take_id":"take-3","sentence_id":"intro-2","source_start":15.0,"source_end":19.4,"gap_after":0.12}
  ],
  "inserts": [
    {"after_take_id":"retake-2","asset_id":"实际录音素材编号","source_in":15,"duration":10,"product":"MR4","group":"同乐句对比","gain_db":0}
  ]
}
```

**试听：先插入时间，再混入实录。** 新 `narration_plan.inserts` 每项按 `after_take_id` 指定插在某句后面，默认每款 10 秒；后续口播与字幕自动顺延。必须填写真实素材 ID、产品和有效录音起点；录音不足所选长度会拦截。试听期间旁白、BGM 和音效全部静音。采用 48kHz 双声道、标量增益和 3ms 边缘淡化，不做试听 EQ/降噪/压缩；单声道直接复制到左右声道。

同组同一乐句可用 listening_align 搜索数值候选，仍需 Agent/人核对；静音、弱匹配和歧义不会标成对齐成功。旧 `set_listening` 是已有时间线上的绝对时间窗口，不能自动延长口播；已编译项目应修改 `narration_plan` 并重新生成。完整混音模式保留既有混音，不适用此口播精剪功能。

已有画面时必须显式设置 `reset_timeline=true` 才能编译新的口播安排：旧时间线保留在历史版本，当前画面会清空，之后按新节奏重新安排。锁定镜头会阻止整体重排。只改标识或调色时不应重新编译声音。

**调色**：确认 D-Log / D-Log2 与对应 LUT 后再逐镜头调整。现有曝光/饱和度/轻度降噪/增稳属于基础处理，不是自动专业调色。套 LUT 不能代替检查白平衡、阴影、灯光和不同机位的一致性。

## Concat 与交付

`run_job(kind="concat")` 通过本机安装的 Concat 创建工程。新双行标识烘焙到处理后的镜头中，确保外观一致；字幕与混音保留独立层。标识在 Concat 中不是可编辑文字层，需回工作台修改后重建。结构化工程在 `workbench-source.json` 保留。每个新 Concat 工程有自己的混音文件。

新加的跟踪马赛克暂不转成 Concat 遮罩，此类工程需由工作台直接渲染；不能输出未遮挡版本充当完成。原素材已烘焙的马赛克不受影响。

`deliver_export` 只复制当前工程版本的完整成片，不会重新渲染。旧导出、预览、哈希变化、缺少解码报告或还有未复查问题时拒绝复制。历史文件仍可预览和下载。复制不覆盖已有文件，附 SHA-256 与版本检查记录；这不代表全片审美、听感或客户验收通过。具体步骤见 [交付与复查](docs/delivery-v0.13.md)。

## 历次验证与尚未完成

0.8：85 项完整测试通过（20.17 秒）。新增 11 项镜头编排测试，包含真实精剪音轨 → 10 秒试听 → 镜头分配 → 完整视频渲染，以及部分保存、原子失败、素材/口播过期、锁定、范围限制、可恢复版本与内置工具循环。模型循环使用可控响应验证工具行为，本轮没有调用真实付费模型。

在独立「镜头编排 · 漫步者流程验证」工程实际保存了 5 个单元并组装 26.87 秒时间线，其中试听单元为 300 帧（10 秒）；沿用先前验证的真实口播与实录音轨，未改动其映射。网页完成最后一段的选片保存、组装、15 秒预览导出，浏览器播放到结尾；候选播放器加载真实视频。MCP 实际桥接返回 20 个工具并成功读取该编排。原有 6 个工程数据核对未变化。

0.7 的完整测试共 74 项通过。新增连续执行、真实工具结果回传、范围/项目隔离、次数上限、停止恢复、手动写入保护、重启记录、实际预览渲染和视觉请求计数等测试。

使用本机配置的智谱 `glm-5.3-flash` 做了 4 次真实 API 请求，在独立工程中实际读取规则与镜头、写入产品标识、执行质量检查，并生成 3 秒预览。达到预设上限后停止，没有追加付费请求。服务商返回的累计用量为 21,860 tokens。验证时发现静态图片使用非零时间抽帧失败，现已修复；修复后相关 17 项测试与实际本机抽帧复核通过。原始失败记录保留，没有改成成功记录。

网页验证了范围快捷选项、真实执行记录、请求计数、继续入口和导出链接；页面无控制台错误。0.6 的真实音频精剪和 10 秒试听验证继续保留。

这仍不等于最佳重录、完整镜头审美和全片听审可以无人验收。原有成片、原始素材和模型配置均未更改。新验证工程仅验证 Agent 执行，不是新客户成片。

协议依据：[MCP 本地传输](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)、[工具接口](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)、[生命周期](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle)。

原生模型工具循环实现依据：[智谱工具调用官方文档](https://docs.bigmodel.cn/cn/guide/capabilities/function-calling)。


局部原音复查：当旧识别出现持续数秒的单字或漏记重录，按 [局部复查说明](docs/local-source-review-v0.15.9.md) 使用本地识别证据。先查原音再剪，不能只改字幕。原始字音候选检查见 [源音检查](docs/source-audit-v0.15.8.md)。


### 长任务接续与工作记录（0.15.15）

通过 `progress_read(project_id)` 读取当前阶段决定，按 `key` 或 `phase` 定位。完成局部处理（包含决定暂时保留）后，使用 `progress_record` 保存决定、实际依据、下一步与关联的 `take_ids` / `asset_ids`。选段或来源发生变化会让该记录过期；无关联的 planned 记录只表示待办。记录不能关闭问题或使交付通过，不能把 ASR 候选称为已经听审。

记录随模型上下文整理保留，也可由另一个获授权的 Agent 接续。同 key 更新会保留旧记录。试听与画面等内容仍必须实际保存到剪辑工程，不能用笔记声称完成。`narration_patch` 的模型内联结果保留修改结果、警告数量与完整日志入口，避免每次重复附上全局字音数组；必要时读 `draft_warnings` 或 `agent_history_read`。

实际整片验收仍在进行。当前 GLM 配置恢复 low / 8192；没有请求次数上限。高推理强度试验未解决重复查阅，不能把增加推理预算当作完成质量的保证。

## 0.35 两稿成片择优
使用相同素材清单，设置 edition 为 35，按语句标注 intent 和可选的素材 role_bounds。保持脚本、口播和画幅锁定，初剪与复审分别经过 yingxu_revise.py --auto。复审关联同一位主剪的初剪 plan。各自生成相同规格视频以后，调用 yingxu_screen.py --draft 与 --revision 读取两份对应报告和视频，按选中段落合成，再以 --finish 复核最终视频。输出文件和已验证记录均应保留。操作见 0.35使用说明.md。自动扣分只用于同段选择，素材未给出直接证据时应明确列为缺镜，复查重新换镜后的图注和声音。
