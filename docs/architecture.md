# 工程结构与执行约束

## 组成

| 位置 | 职责 |
| --- | --- |
| `frontend/src/` | React 网页、工程查看、内置 Agent 控制与交接入口 |
| `backend/server.py` | 本机 HTTP 服务及任务接口 |
| `backend/core.py` | SQLite 工程、版本、设置、原子文件写入与 DPAPI 密钥存储 |
| `backend/agent_api.py` | MCP 与内置 Agent 共用的工具 schema 和执行入口 |
| `backend/agent_runner.py` | 模型调用、工具循环、范围约束与恢复 |
| `backend/agent_history.py` / `agent_progress.py` | 任务要求、完整工具记录及有来源绑定的工作决定 |
| `backend/narration*.py` | 口播草案、来源选段、剪点检查、编译和复核 |
| `backend/storyboard*.py` | 镜头候选、编排、局部查询与调序 |
| `backend/production*.py` | 原生制作计划、图形、调色、增稳和渲染 |
| `backend/visual_editor.py` / `frontend/src/VisualEditor.jsx` | 实际底片排版、固定字形预览、人工标识保护与重复渲染检查 |
| `backend/sound*.py` / `listening_alignment.py` | 配乐、音效、试听与对齐 |
| `backend/delivery.py` / `project_handoff.py` | 导出检查、问题复查、复制与只读交接 |
| `backend/timeline_view.py` / `frontend/src/TimelineStudio.jsx` | 统一分轨视图、导出批注锚点、版本对照与真实预览 |
| `backend/style_packs.py` / `edit_evaluations.py` | 风格复用、真实编辑案例冻结与隔离重放 |
| `backend/project_transfer.py` / `frontend/src/ProjectTools.jsx` | 工程包、哈希重连、副本导入与 OTIO 交接 |
| `agent_mcp.py` | stdio MCP 桥接，复用正在运行的本地服务 |
| `presets/` | 通用文字与画面样式预设 |
| `tests/` | 隔离工程的单元及媒体集成测试 |

## Harness 中的约束

Agent 不是自由执行任意脚本的渲染器。它使用带 schema 的结构化工具；工程修改带版本号，来源选段带指纹和编号，长任务有持久状态、完整回执和取消/恢复路径。导出检查按实际文件记录，不能用模型的一句“完成”替代。

制作流程中，图形层、混音、试听、字幕和镜头都有各自的关联检查。局部改动应通过相应接口使缓存或旧依据失效，不要直接改数据库或 JSON 后声称检查仍有效。

从 v0.17 开始，人工保存的标识受到工程持久层保护。Agent 修改、旧版整工程保存及精剪计划编辑都必须保留这些决定；过期版本不能覆盖新版本。详见 [画面与标识](visual-editor-v0.17.md)。

v0.18 的图形组件冻结真实素材帧并纳入制作依赖；声音目录与按需下载分离，真实音效沿用试听避让和混音依赖约束。原生精剪的最终合成片段只有通过校验才登记复用，缓存绑定后端版本、画面参数和依赖。导出异常扫描单独保存文件绑定的候选，不修改工程，也不把自动检测当作人工验收。详见 [组件、声音与导出检查](creative-pipeline-v0.18.md)。

## 开发注意

v0.19 的批注绑定导出时的工程快照和稳定镜头编号，返修不会仅按旧秒数猜位置。局部标识与调色修改限制在批注绑定范围；风格包沿用版本提交和人工保护。迁移后只为哈希相同的媒体刷新路径指纹，历史验收不继承。任务案例保存起始和目标快照，在副本执行、按实际工程与文件验收，不把参数相同当作审美通过。详见 [分轨返修、风格复用与工程验收](studio-workflows-v0.19.md)。

`backend.server` 在导入时初始化数据库并恢复运行状态。不要在连接生产 `data/` 的脚本中随意导入它。测试的 `tests/conftest.py` 会在导入前设置临时 `AICUT_DATA_DIR`；新测试应沿用这套隔离方式。

修改后端、重启服务前先确认没有 Agent 或媒体任务正在运行。后台提供版本与源文件指纹检查；若提示需要重启，应等任务结束后重启。

默认 `data/` 位于安装目录。它包含客户项目、缓存、日志、导出和加密密钥，不属于源码仓库。复制程序到新电脑后，需要重新配置模型、媒体路径、字体和 LUT。
