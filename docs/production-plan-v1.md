# 可执行制作计划（0.9）

此接口补足过去“工作台内保存时间线、工作台外渲染”的缺口。基础素材扫描、口播编排、分镜和通用渲染沿用已有工具。精剪计划是固定、可审计的声明数据；不是导入任意 Python 的执行器。

## Agent 工作流

1. `project_read(summary)` 与 `production_read(summary)`：确认工程 revision 和当前引擎。
2. 未接入时，先把同版素材、镜头及字幕导入工作台，再 `production_attach(project_id, expected_revision, folder, dry_run=true)`。通过后去掉 dry_run。`reuse_bases=true` 可登记该目录的 bases/NNN.mp4；逐文件 SHA-256 和帧数核验后才能沿用。底片的画面与调色来自该资料目录，不把文件校验说成视觉验收。
3. `production_read(scenes/assets/continuity_groups/dependencies)` 分页读取真实参数。`inspect_frame` 核对画面。
4. `production_edit` 带最新 revision，先 dry_run。支持 label、test_title、grade。已接入项目不能通过通用 `project_edit` 绕开生产参数。
5. `run_job(kind=preview, start, seconds)` 检查局部；`rebuild_bases=true` 不沿用任何底片缓存，重新还原与增稳。
6. `run_job(kind=render)` → `job_status`。任务注册完成导出之前检查依赖、项目版本、完整解码、精确帧数和 AAC 数据一致性；取消/失败不登记可交付结果。
7. `deliver_export` 复制已完成的完整输出到成片目录。原版保留。

内置 Agent 的 inspect/labels/color/full 范围继续生效：labels 不能调用 grade，color 不能改标识或试听标题；只读任务没有修改工具。内置 Agent 不自行接入任意路径，用户先选制作资料。外部 MCP Agent 可以调用 production_attach。

## 字段

原生入口为目录中的 `production.json`，UTF-8 JSON。顶层：

- engine：`review-finishing-v1`；width=1920、height=1080、fps=30。
- total_frames：正整数，当前上限一小时。
- assets：以制作素材编号为键，每项 id/path/duration/width/height/grade。path 必须已登记到当前工程素材。
- grade：profile 为 dlog2/test/standard；rgb_gains 为三个 0.5–2 的数值；midtone_delta 为 -0.2–0.2；saturation 为 0–2；stabilization 为 none/vidstab/subpixel。profile 是已校准的本项目处理族，不能凭相机名称对新项目盲套。
- scenes：连续且从零开始的 index/start_frame/end_frame；对应 start/end 秒；asset、source_in、kind（footage/listening/test_intro）。每个 listening 为 300 帧。可带 crop=[w,h,x,y]。
- label：primary、secondary、x、y、on_light、style。坐标是 1920×1080 中的像素，x 为水平中心，y 为主行位置；style 为 fade/reveal。字形固定，动画仅改变透明度或揭示遮罩。不要把比例坐标传给这一接口。
- listening/test_intro：group 为 bass/vocal/music/dolby/outdoor/call/leak；title 为副标题；listening 带 product。当前试听布局来自耳夹项目。
- continuity_groups：id、scenes（相邻镜头编号）、asset、source_in、start_frame、end_frame。每个成员 scene 带 base_group 和 base_start_frame，入点与偏移必须连续且裁切一致。
- captions：start/end/text；需与工作台当前字幕完全一致。渲染按整数帧的左闭右开区间切换，容忍浮点舍入误差，真实的同帧重叠会被拒绝。
- audio：与全片等长的 AAC 独立混音路径；完整导出逐包复制。任意片段预览为了精确截取重新编码声音。
- lut：本机 .cube 路径；credit 为输出文件的音画授权说明。

`production_attach` 会重新计算 dependencies 和 reused_bases，忽略输入中伪造的缓存登记。旧耳夹 V3 格式的时间线、grade_params、LUT、混音由内置适配器转换；不会 import/exec 其目录内脚本。

## 修订例子

```json
{"project_id":"真实项目ID","expected_revision":8,"dry_run":true,"changes":[{"kind":"label","id":"EC004","value":{"primary":"Comfo Clip Q2","secondary":"约 ¥300+","x":960,"y":100,"on_light":false,"style":"fade"}}]}
```

grade 的 id 是 `production_read(assets)` 给出的制作素材编号，不是工作台素材编号。更改会使使用该素材的底片失效，包括连续镜头组。

## 检查与限制

大体积原素材用路径、大小和修改时间检测变化；声音、LUT、字体及沿用底片额外校验 SHA-256。不是宣称对原始媒体全部进行了密码学内容核验。

任务中的 `quality.json` 记录具体制作计划摘要、导出版本、各镜头底片来源（existing_base/cache/built_from_source）、全部帧数、完整解码、全片 AAC 一致性与最终文件 SHA-256。preview 的 AAC 一致性为 null，不能当成全片保真证据。

这个版本是 Windows 本机制作流程；尚不是跨平台打包软件，也不包含所有旧项目的图形类型。新片的正确选段、画面语义、配乐审美与最终审听仍需要 Agent 判断和人工审阅。
