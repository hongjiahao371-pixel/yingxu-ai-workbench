# 在真实耳夹横评上复跑自动返修

用保留缺陷的 r93 工程作为起点，将同工程已经按原音和实拍核实的 r132 导出作为参考。每次运行都会建立一份独立数据库。模型和规则可以先筛查当前工程，最终选择的参考版需要由操作者指定。

## 实际改了哪些地方

| 检查项目 | 工作台从旧版发现的情况 | 在完整成片中的处理 |
| --- | --- | --- |
| 字幕分句 | 12 个选段存在拆词、连续长句等问题 | T03、T08、T72、T77 单凭文稿和剪后字音重新分句。其余 8 段从参考版恢复，同一选段的显示文字逐字核对 |
| 重录 | 3 个选段的字音时长异常，分别涉及“换上”、户外车流段和总结里的“第二” | 复用原音短窗口已经核实的剪点，去掉 5 次失败起句。重新编译的整条口播与参考版 36,020,800 个立体声采样帧完全相同 |
| 自定义 EQ | SE、Ultra 的功能介绍，以及 SE 的选购总结共 3 处缺少匹配的控件证据 | 06:07.833、06:48.367、10:11.100 换成对应型号的 EQ 调节动画，画面注明示意、非 APP 实录及非实测频响 |
| 会议录音 | 与参考时间线对比发现 10:34.700 的画面差异 | 使用会议录音页。中间版本虽换对了画面，却丢了“APP 功能页示意”。修好工作台后重新完整导出，并用同一检查确认旧文件会报错 |

## 从实际 MP4 验证

最终文件为 1920 × 1080、30 fps，片长 12:30.433，含 163 个镜头、229 条字幕。163 个镜头均复用经过来源、帧长和哈希核实的调色底片，重新叠加当前字幕和图形。旧成片合成镜头复用数为零。

- 全部 22,513 帧可解码。取出 232 个不同位置的实际画面，包括每个镜头的代表帧、返修字幕和演示画面的首中尾。针对 15 个演示及相邻转场帧，另将字幕区域以外的画面按小区域与核实版比较，检查遗漏的小字标识或画面变化。
- 四个长静止提示分别落在 X Clip 漏音、Q2 云试听、SE 开杜比试听、Ultra 云试听的固定机位。起止帧有对应的画面标识，时间对得上试听段。17 段实录各 10 秒，这些区间内旁白、配乐和音效均静音。
- 最终 AAC 音轨与核实版逐包一致。重新识别 94 个精剪口播窗口，未复用旧识别窗口，重复候选为零。剪后识别文字与字幕仍有 158 个逐字差异提示，包含型号和近音词。源文稿的“搜完一圈”在本轮被识别成“送来一圈”。需要判断原句时应回到原音。响度和重复候选检查不构成人工通听。
- 成片 SHA-256 为 `86fe3359681558a352aeee542bae9c7d1ed857519576c2918f724f80e3f22ac0`。

## 从工作台运行

外部 Agent 可用 `editorial_screen` 从当前精剪口播和镜头描述检查问题，用 `caption_segment_read` 查询独立分句及字音依据。能复用核实版本时，`reviewed_repair_plan` 给出原音操作，`reviewed_layer_apply` 按选段和镜头恢复指定层。操作前核验同工程原音、时间线和完整导出凭据，保存前检查版本。含隐私遮挡、受保护或实录试听的镜头需要保留已有保护。

以下 PowerShell 命令在本机仓库根目录运行。原始媒体和历史核实版的本地文件需可读取。两个脚本均可通过 `--help` 查看参数。第一个脚本生成独立工程及完整 MP4，第二个脚本检查该文件并生成 `acceptance.json` 与回看帧。

```powershell
$referenceCut = 'validation/quality-v01924/final/project.json'
$replayFolder = 'validation/earclip-replay'
python examples/recover_reviewed_cut.py `
  --candidate validation/quality-v01924/before.json --reference $referenceCut `
  --source-reviews validation/quality-v01924/data/projects/254232d9357b43a0/source_reviews `
  --asr validation/quality-v01923-retry/data/projects/254232d9357b43a0/narration_verification.json `
  --reuse-bases --include-reference-pictures --output $replayFolder
if ($LASTEXITCODE) { throw '完整导出未成功' }
$run = Get-ChildItem -LiteralPath $replayFolder -Directory -Filter 'reviewed-cut-*' |
  Sort-Object CreationTime -Descending | Select-Object -First 1
python examples/verify_reviewed_cut.py --result (Join-Path $run.FullName 'result.json') --reference $referenceCut
```

去掉 `--asr` 可从剪后音轨重新识别旧版。去掉 `--reuse-bases` 可重新处理画面底片。保留 `--include-reference-pictures` 用于恢复这次已核实的会议录音等镜头，全新的片子仍要查看实际素材并选择镜头。本次验证了在有已核实剪点和画面的老工程上自动返修，对全新工程的镜头选择、听感、剪辑节奏仍需独立审片。
