# 按原始片段编号选段（0.15.4）

真实长片第 24 次请求结束后，独立核对发现：模型报告的“概览与逐字编号错位”不成立，归档的 300 个概览条目与源识别编号、时间、文字一致。错误剪点被字音边界检查拦截，但三个后补选段被模型追加在漏音引入之后。未完成草案未编译，也没有新片交付。

整句选取现在优先调用现有 `narration_patch` 的 `upsert_source_take` 操作，工具数量仍为 36。模型引用真实编号；软件解析源片段首尾时间。局部字音剪切继续使用原来的 `upsert_take`。

1. 读取 `narration_read(section="transcript_overview")`，按 `next_offset` 分页。保存实际返回的 `source_fingerprint`、`transcript_signature`、片段编号和工程版本。
2. 在 `narration_patch` 顶层传上述两个来源凭据与最新 `expected_revision`。每个操作包含 `op="upsert_source_take"`、`take_id`、`sentence_id`、`segment_ids` 和 **必填** `after_take_id`。空字符串放开头，其他值必须是当前草案已有选段编号。批内可引用前一个刚保存的选段。
3. `segment_ids` 必须存在、按原顺序连续且不重复；跨过废片使用多个选段，不以一个大区间掩盖跳过的重录。该操作不接受 `source_start/source_end`。
4. 可选 `text` 修改字幕时必须同时提供 `reason`。原识别文字与实际来源保存在 `draft_sources`，改字幕不会改声音。
5. 保存后用 `draft_takes` 核对顺序，用 `draft_sources` 查来源凭据，用 `draft_warnings` 查剪点与原始时间回跳。回跳可能是有意调序，工具只提示，不擅自排序。
6. 仍需全篇文稿、重录、剪口与试听位置核对，完成后显式 finalize，再编译并运行 `narration_verify`。来源绑定不证明 ASR 准确、不证明最佳一遍、不等于听审。

整批在副本上验证，错误编号、过期凭据、乱序或不连续编号、重复选段与字音内剪口均不会部分写入。手动重新剪同一选段会清除旧编号绑定；来源绑定的选段在编译时重新解析、校验，不沿用已变化来源。

验证包括真实 PCM 输出及型号 BT 尾字、错误输入的原子拒绝、修改字幕保留源证据、手动替换清除旧绑定、明确插入位置和时间回跳提示。未使用任何新付费模型请求验证此功能；真实模型是否正确采用新操作仍需后续有额度的运行。

本轮 24 次的完整实际进度及局限记录：`validation/model-long-v0.15/round-24-audit.json`。61 个选段、122.7333 秒未完成草案；存在漏选区域、错序及字幕误识别，不通过长片质量验收。原 8192 回复长度设置已恢复。


最终验证：226 项回归、前端构建、实际 stdio MCP 检查通过。build `23740c4ab6a08998` 已启动；真实工程的检查仅 dry_run，仍为 r8，未替模型修改草案。四个既有制作工程保持原版本且 ready。证据 `validation/model-long-v0.15/source-selection-mcp.json`。
