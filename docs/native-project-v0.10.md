> 后续 0.11 已接入静态图、示意动画与增稳后打码，详见 [新增媒体能力](native-media-v0.11.md)。下文保留 0.10 的流程与历史边界。

# 从新项目直接精剪（0.10）

工作台现在能把自己的口播选段、镜头编排与声音设置编译为原生精剪计划。Agent 不必另写某条片子的 Python 渲染程序，也不必先有旧项目的制作目录。旧项目仍可用 `production_attach` 接入。

## 外部 Agent 的操作顺序

1. `workbench_status` 检查 `version`、`build_id`、`restart_required`；`project_create` 返回 `project_id`，不是 `id`。
2. `project_edit(scope=full)` 设置素材目录、文稿、原始口播与音乐，`run_job(scan)` 扫描。读取真实素材编号后配置每个 Log 素材的 LUT。这个步骤不猜测 LUT，也不把相机名称当作色彩空间。
3. `run_job(transcribe)` 本机识别原始口播，或导入已核对的 `source_captions`。通过 `narration_read`、`narration_audition` 判断重录与剪点，`narration_plan` 保留完整正确选段并安排句后试听。
4. `run_job(narration_compile,expected_revision=最新版本)` 实际裁切并生成时间映射。试听独占完整 10 秒；不能仅修改字幕掩盖音轨中的重复。
5. `storyboard_read(units/candidates)`、`inspect_frame` 查看实际画面，分批 `storyboard_assign`，完整后 `storyboard_apply`。每次写入先 `dry_run`，再使用同一版本正式提交。
6. `project_edit` 配置逐镜头曝光、饱和度、降噪、增稳与比例坐标标识。配置音乐、音效和试听增益。文字、颜色和素材入点必须依据实际画面选择。
7. `production_preflight` 返回 `can_prepare`、问题清单和依赖。通过后 `run_job(kind=production_prepare,expected_revision=最新版本)`，用 `job_status` 等待完成。这个任务只使用本地媒体处理，不调用模型。
8. `production_read` 确认原生计划已准备；用 `production_edit` 精修，再 `preview`、`render`。完整输出验证帧数、全部解码、冻结 AAC 音轨逐包一致及文件摘要。
9. 用导出记录对应的 `inspect_frame` 审核，回听实际声音；`deliver_export` 将完整导出复制到用户指定文件夹。自动检查通过不等于已通过审美或听感验收。

所有任务都返回 `job_id`；失败时检查原因，不能盲目重复提交。修改必须带最新 `expected_revision`。页面「精剪规范与 Agent」也可执行第 7–8 步。

## 两种修订

**只改标识或颜色：** 使用 `production_edit`，导出继续复制当前冻结音轨。`labels` 为原生项目的整组标识数组，支持多产品、独立位置与显示时间；`[]` 清空。例子中的编号必须替换为真实 `scene_id`。

```json
{"project_id":"项目编号","expected_revision":12,"changes":[{"kind":"labels","id":"镜头编号","value":[{"primary":"MR4","secondary":"42 W","x":0.30,"y":0.08,"on_light":true,"emphasis":false,"start":0.15,"end":3},{"primary":"MR4BT","secondary":"80 W","x":0.70,"y":0.08,"on_light":true,"emphasis":true,"start":0.30,"end":3}]}]}
```

`x` 是画幅宽度比例的中心，`y` 是字顶高度比例；`start/end` 是镜头内秒数。旧 `label` 接口使用 1920×1080 像素坐标，不能混用。

**改口播、素材编排或混音：** `production_release(dry_run=true)` 检查，正式返回源时间线后再编辑，重新 `production_preflight → production_prepare`。该入口只适用于工作台原生项目，保留已有导出、恢复版本、精修调色与试听标题。旧导入项目用历史版本恢复。返回后不把旧音轨误称为新混音。

## 制作行为

- 新片使用 `neutral` 处理族：已选 LUT、白平衡增益、中间调、亮度、饱和度和可选降噪；不会强套耳夹旧项目的专用曲线。`profile` 不是自动识别相机的结果。
- 相邻镜头只有来源、入点、裁切和调色连续一致时才共用增稳底片，避免同一段运动被各自裁切后抽动。
- 标识在增稳完成后按固定字形合成；字幕按整数帧的半开区间切换，保留字幕屏蔽区间。
- 独立口播模式下，试听窗口静音口播、BGM 和音效，试听仅应用明确指定的统一增益及 3 ms 边缘处理。不会自动 EQ、压缩或逐个归一化来制造音质差异。
- 生成并冻结本次 AAC 混音；后续完整导出逐包复制。局部预览为精确截取会重新编码音轨。
- 原片使用路径、大小和修改时间检查变化；混音、LUT、字体额外核对 SHA-256。取消、依赖变化、版本冲突不登记部分成片。
- 后台 `build_id` 标识实际载入的代码；程序文件已更新而后台尚未重启时，新任务会阻止并提示重启。已有任务可先完成，不能把磁盘代码版本当作正在运行的版本。

## 当前边界

原生精剪入口支持 1920×1080、30 fps、实拍视频与整段 10 秒试听。含静态图、代码画面或隐私遮挡的源时间线暂时阻止迁移，避免输出时静默丢失效果。这些能力需要后续补入同一引擎；本版不宣称已支持全部旧项目图形或所有剪辑功能。

本地自动处理可以复现明确的选择与参数。哪一遍口播最好、镜头是否服务叙述、调色是否自然、配乐是否合适，仍是 Agent 与审阅者需要作出的判断。
