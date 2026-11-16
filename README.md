# 映序 · AI Agent 剪辑工作台

面向 AI Agent 的本地视频剪辑工具。用户提供文稿、口播和素材路径，Agent 通过结构化工具选段、编排镜头、设置调色与图形、处理试听和混音、导出并检查结果。网页用于查看工程、调整要求和接续任务。

当前版本 **0.19.4**，提供 **69 项 MCP 工具**，后端 652 项与前端 3 项测试通过。回归覆盖真实音视频渲染、迁移后再导出、批注定位，以及真实 MCP 进程到后台服务的编辑与交接流程；包含强制 CPU、自动编码选择与本机 NVIDIA 路径验证。最新检查结果见版本文档。

已在实际 ZCode 3.18.2 会话中用 GLM-5.3-Flash 完成独立测试工程的读取、编辑及 10 秒视频导出；内置 Agent 也在多次开发协助下完成了 12 分 04 秒的真实素材全片导出，文件检查通过，但句序、字幕与镜头对应仍有未解决问题。详见 [实际模型验证与限制](docs/model-validation-v0.19.2.md)、[Agent 接入](docs/agent-setup.md)。项目是可用的本地源码版本，尚不能把“工具链跑通”表述为“无人监督产出合格长片”；其余功能仍结合合成素材和模拟模型测试，未进行模型效果排名。

0.19.4 在该长片的独立副本完成开发者协助的真实返修：调整两处句序、替换四处错用画面、修改 72 条显示字幕，并导出检查四段当前预览。全部 83 段保留口播逐样本相同、17 段试听及原工程未变；仍有原音差异待核实，未验收全片。具体证据与局限见 [本轮返修验证](docs/automatic-repair-v0.19.4.md)。

## 能做什么

- 导入 DOCX / TXT 文稿、口播、字幕和本地或 NAS 素材路径。
- 口播识别、按源片段选取重录、明确插入位置、保留来源与剪点依据。
- 实际剪后口播分段复核，按音频内容复用未变区间；重复候选可直接定位和回听。
- 渲染前按文稿定位口播错序、型号拼写、中文短语差异和画面描述冲突；给出稳定选段、字幕/镜头编号与抽帧位置，供 Agent 核对后返修。修正型号后再次检查画面对应，避免旧错字掩盖错用素材。
- 已精剪口播改序后沿用对应镜头、调色、标识和音效；只替换镜头内错误画面，保留声音时钟。
- 参考片分析、素材运动分析、实物抽帧对照、镜头编排与局部修改。
- Log LUT 还原、逐素材调色、增稳、稳定双行标识与代码图形。
- 试听对齐、配乐及音效编排、试听区间避让、完整导出与文件检查。
- 可视化标识编辑：实际调色增稳底片、拖动对齐、字号/颜色/动画、手动修改保护。
- 原尺寸标识重复渲染、静止期稳定性和重叠检查。
- 产品参数对比、信号分支、报告滑入放大与黄色重点标记组件；使用真实图片或实拍帧。
- OpenFilm CC0 声音目录：搜索、试听、按需下载，支持把真实音效编排到时间线。
- 整段导出逐帧缩小检查，定位闪帧、画面突变、长静止和近黑候选。
- 精剪最终合成按镜头保留已校验结果，中途取消后可复用，改动的镜头重新渲染。
- 工程版本检查、任务恢复、持久工作决定、问题复查和项目交接。
- 内置模型执行器与外部 stdio MCP 共用工具和校验。
- 实际试编码与 CPU 回退，设置页和 Agent 可检查编码能力、滤镜及缺失字体。
- 成片时间与区域批注绑定实际镜头和口播选段，支持 Agent 局部返修、版本差异、双播放器对照与撤回。
- 六轨时间线查看，编辑配乐与音效的位置、增益及淡入淡出，生成实际混音预览。
- 从已确认镜头保存风格包，预览后应用到指定镜头，保留文字、位置、LUT 与人工保护。
- 冻结真实编辑任务的起始和目标版本，在副本重放并比较实际结果与模型用量。
- 带 SHA-256 校验的工程打包、素材重连与副本导入；OTIO 原片剪点和完整混音交接。

## 环境要求

- Windows 10 / 11；当前密钥存储使用 Windows DPAPI，启动器也按 Windows 实现。
- Python 3.11+；当前实机验证使用 Python 3.14。
- `ffmpeg`、`ffprobe` 位于 PATH，精剪功能需要 `libass`、`vidstab` 等组件。
- 视频编码会实际试运行 NVIDIA `h264_nvenc`；不可用时自动选择 `libx264` CPU 路径。CPU 路径也支持精剪、LUT、增稳、图形与声音合成，速度取决于电脑性能。
- 字体：Arial、微软雅黑；精剪图形还使用系统字体目录中的 `HarmonyOS_Sans_SC_Bold.ttf` 和 `HarmonyOS_Sans_SC_Regular.ttf`。仓库不分发字体。
- Node.js 22.12+ 和 npm，用于首次构建网页；构建后日常启动不需要 Node 进程。

模型权重、LUT 和项目素材需要自行准备。faster-whisper 模型首次使用可能需要下载；内置声音库只随源码提供目录，试听或加入时从 OpenFilm 下载选定音频，也可使用自己的配乐。

## 安装与启动

在 PowerShell 中：

```powershell
git clone https://github.com/hongjiahao371-pixel/yingxu-ai-workbench.git
cd yingxu-ai-workbench
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
.\.venv\Scripts\python.exe -X utf8 launch.py
```

界面地址为 <http://127.0.0.1:8767/>。后续也可以双击 `打开工作台.cmd`。新安装会创建空的本地数据库，不包含已有客户工程。

在“模型与引擎设置”填写自己的 API 服务地址、模型名称和密钥。内置 Agent 支持工具调用兼容的服务，实际验证过智谱 `glm-5.3-flash`；其他服务仍需核对工具调用及图片支持情况。

如需可选的本地声音候选分析：

```powershell
.\.venv\Scripts\python.exe -X utf8 setup_audio_engine.py
```

该脚本单独下载固定版本的 CLAP 权重并校验 SHA-256。来源见 [声音引擎来源](声音引擎来源.txt)。

## 连接 ZCode 等 AI Agent

ZCode 可在工作台安装目录运行 `python -X utf8 connect_agent.py --apply --check` 自动连接并检查；保留其他设置并备份原配置。也可使用 [ZCode 配置示例](examples/zcode.json)。其他宿主使用 [通用 MCP 配置示例](examples/mcp.json)，把两个路径改为实际安装路径。桥接程序会连接本机工作台；未启动时可以启动工作台。完整说明见 [Agent 接入](docs/agent-setup.md)。

外部 Agent 的模型凭证由它自己的宿主管理；只有使用工作台内置 Agent 时，才会使用工作台配置的模型 API。

建议先让 Agent 读取 `agent_capabilities`、列出项目、读取 `project_handoff` 和编辑规则，确认要修改的工程及范围，再执行任务。内置 Agent 也可按范围应用风格包；全片任务支持打包与 OTIO 交接，并等待文件实际完成。详细步骤见 [Agent 接入说明](docs/agent-setup.md)。

## 开发与验证

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest tests -q
```

测试使用隔离的数据目录，包含真实音视频合成、导出及版本约束检查，需要上面列出的媒体环境。它不会替你执行付费模型验收。

前端开发可在 `frontend/` 中运行 `npm run dev`，API 代理到本机 8767 端口；后端需要单独启动。前端发布构建输出在 `web/`，不纳入版本控制。

[自动返修与精剪保留](docs/automatic-repair-v0.19.4.md) · [文稿与画面对应检查](docs/content-audit-v0.19.3.md) · [本机导出环境与 CPU 路径](docs/render-engine-v0.19.2.md) · [分轨返修、风格复用与工程验收](docs/studio-workflows-v0.19.md) · [组件、声音与导出检查](docs/creative-pipeline-v0.18.md) · [画面编辑与 OpenFilm 借鉴记录](docs/visual-editor-v0.17.md) · [工程结构与执行约束](docs/architecture.md) · [项目交接单](docs/project-handoff-v0.16.md)

## 仓库边界

仓库仅包含源码、样式预设、测试、启动文件和通用文档。不包含 `data/`、客户文稿/口播/素材、成片、API 密钥、运行日志、模型权重、字体、LUT 或本机专用连接配置。

Concat 为可选的独立外部工具，工作台通过其接口连接；本仓库未包含 Concat 源码或安装程序。OpenFilm 声音目录及下载音频的来源、CC0 许可见 [库声明](licenses/OpenFilm-library.md)，不代表 OpenFilm 软件整体采用 CC0。各第三方依赖适用其自身许可证。当前仓库未选择开源许可证。
