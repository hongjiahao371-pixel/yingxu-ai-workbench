# 长片口播分批编辑（0.15）

长文稿不再要求一次发送完整选段清单。`narration_patch` 是第 35 项 MCP 工具，外部 Agent 和内置 full 范围 Agent 使用相同实现。

## 操作

每批带最新 `expected_revision`；先 `dry_run=true` 检查，再实际保存。任何一项失败，整批不保存。

```json
{"project_id":"真实编号","expected_revision":3,"operations":[{"op":"upsert_take","take":{"take_id":"intro-1","sentence_id":"intro-1","source_start":16.32,"source_end":20.52,"gap_after":0.12}}]}
```

- `upsert_take`：完整替换同编号选段，保留原位置；新编号追加。`after_take_id` 指定移到哪句后，空字符串表示开头。
- `remove_take`：移除该句及其句后试听；至少保留一个有效选段。
- `set_inserts`：`after_take_id` 和 `items` 替换这一句后的全部试听；其他句后试听不变。items 不填写 after_take_id，空数组清空该组。
- `reorder_takes`：`take_ids` 必须恰好包含当前全部选段编号一次，防止排序时丢句。

默认保存为未完成草案。读取并核对完整文稿、全部选段与试听位置后，用 `operations:[], finalize:true` 标为完整，之后 `run_job(kind="narration_compile",expected_revision=最新版本)` 生成实际音轨。任何后续修改默认重新变成未完成草案。旧的完整 `narration_plan` 仍兼容。

未完成草案不能编译或导出；新完整方案尚未编译也不能沿用旧音轨导出。旧精剪音轨保留供对照。原始录音或字幕改变后，不能把新选段合并到过期草案。已准备精剪的工程须先 `production_release` 返回源时间线。

## 分页与续接

`narration_read(summary)` 仅返回数量、时长、完成状态与当前性；`draft_takes/draft_inserts/draft_warnings` 分页取回草案。`mapping/cut_reviews` 读取已编译版本。使用 `offset/limit` 和 `next_offset` 遍历。

保存、编译后分别用 `audit,basis=draft/compiled` 做文稿对照。文字不匹配不能直接认定漏句；逐字时间也不等于听过原音。`finalize` 是 Agent 明确表示选段完成，不自动证明正确重录、文稿完整或音频听审通过。

长任务检查点保留草案计数、是否完整及来源是否仍相同，不把整份选段塞回模型上下文。网页保留完整选段编辑界面，并显示分批草案状态；核对后可点「保存完整选段」。

## 验证范围

`tests/test_narration_patch.py` 验证跨批保存、原子失败、版本冲突、来源变更、试听跟随、排序、渲染拦截、范围权限及检查点。130 个受控选段分 10 批保存，实际编译 39 秒音轨并核对首、中、尾样本和分页完整性。

这些受控测试证明工具行为，不代表真实模型已独立剪完商业长片。真实长片独立项目另记验收状态；不能将受控字幕或既有成片时间线作为模型从零剪辑证据。

部署验证：191 项回归通过；前端构建与真实 MCP 通过。独立接口项目 `588670efa33a42c6` 保存两批选段、分页返回第二句、验证未完成草案禁止导出；网页可见未完成状态且生成按钮禁用。四个既有制作项目仍 ready。证据 `validation/narration-v0.15/live.json`。
