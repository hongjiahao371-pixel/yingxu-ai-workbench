# 映序 Core v2 常用工具 JSON 参数速查

> Windows PowerShell 建议把 JSON 写入文件后通过 `--file` 传入：
> ```powershell
> $env:AICUT_DATA_DIR="C:\path\to\isolated_data"
> python -X utf8 "$env:LOCALAPPDATA\Programs\Yingxu\0.47\yingxu_cli.py" --direct call <tool_name> --file <args.json> [--wait] [--save-media <out_dir>]
> ```

## 1. 创建工程（`project_manage`）

### 4K 横屏商业评测 / 口播片
```json
{
  "action": "create",
  "name": "新片_4K评测",
  "preset": "16:9_4k",
  "fps": 30,
  "fit_mode": "cover",
  "audio_mode": "narration",
  "export_quality": "standard",
  "color_grade": { "preset": "clean_bright" },
  "caption_style": {
    "preset": "clean",
    "position": "bottom",
    "font": "bold",
    "font_size": 44,
    "strip_punctuation": true
  }
}
```

### 9:16 竖屏短视频（保留实拍原声）
```json
{
  "action": "create",
  "name": "竖屏短视频",
  "preset": "9:16_1080p",
  "fps": 60,
  "fit_mode": "cover",
  "audio_mode": "timeline",
  "export_quality": "standard",
  "color_grade": { "preset": "studio_punch" },
  "caption_style": {
    "preset": "card",
    "position": "lower_third",
    "bg_opacity": 0.75
  }
}
```

## 2. 高速导入（`media_import`）
```json
{
  "project_id": "<pid>",
  "paths": ["Y:\\新项目素材"],
  "fast_scan": true
}
```

## 3. 全库看片与灰片诊断（`media_inspect`）
```json
{ "project_id": "<pid>", "mode": "library_sheet", "offset": 0, "limit": 16 }
```
```json
{ "project_id": "<pid>", "mode": "color_check", "asset_id": "<aid>", "seconds": 2.0 }
```
```json
{ "project_id": "<pid>", "mode": "contact_sheet", "asset_id": "<aid>", "frames": 6, "columns": 3 }
```
```json
{ "project_id": "<pid>", "mode": "transcribe", "asset_id": "<audio_aid>" }
```

## 4. 自动紧致口播 + 配乐避让 + 音效点（`audio_edit`）
```json
{
  "project_id": "<pid>",
  "expected_revision": 1,
  "audio_mode": "narration",
  "narration_asset_id": "<audio_aid>",
  "narration_ranges": [[0.0, 35.0]],
  "tighten_narration": {
    "enabled": true,
    "threshold_db": -38.0,
    "min_silence": 0.22,
    "keep_gap": 0.08,
    "padding": 0.045
  },
  "music_asset_id": "<bgm_aid>",
  "music_db": -25,
  "ducking": "voice_priority",
  "cues": [
    { "scene_id": "<sid>", "offset": 0.0, "type": "whoosh", "gain_db": -18, "reason": "开篇入画" }
  ]
}
```

## 5. 编排时间线（`timeline_edit`）
```json
{
  "project_id": "<pid>",
  "expected_revision": 2,
  "dry_run": false,
  "operations": [
    {
      "op": "replace_all",
      "clips": [
        {
          "asset_id": "<aid1>",
          "source_in": 1.0,
          "duration": 3.2,
          "motion": { "kind": "zoom_in", "amount": 0.06 }
        },
        {
          "asset_id": "<aid2>",
          "source_in": 4.5,
          "duration": 2.8,
          "speed": 1.0,
          "audio_enabled": false,
          "transition_out": { "type": "fade_black", "duration": 0.6 }
        }
      ]
    }
  ]
}
```

## 6. 单镜头 S-Log3 还原 + 聚光 + 文字后置（`overlay_edit`）
```json
{
  "project_id": "<pid>",
  "expected_revision": 3,
  "scene_id": "<sid>",
  "color_grade": {
    "log_profile": "slog3",
    "exposure": 0.14,
    "contrast": 0.18,
    "shadows": 0.04,
    "highlights": 0.14,
    "whites": 0.18,
    "blacks": -0.04,
    "vibrance": 0.14,
    "sharpen": 0.32
  },
  "lighting": {
    "brightness_keyframes": [{ "t": 0.0, "value": 0.22 }, { "t": 0.65, "value": 1.0 }],
    "spotlight": { "side": "left", "dim_other": 0.24, "start": 0.0, "end": 5.0, "fade": 0.25 },
    "vignette": 0.14
  },
  "hero_titles": [
    {
      "text": "RK3588C",
      "x": 0.31,
      "y": 0.20,
      "size": 1.9,
      "font": "bold",
      "color": "#FFFFFF",
      "opacity": 0.94,
      "glow": 0.35,
      "animation": "blur_in",
      "behind_subject": true
    }
  ]
}
```

> 可用 `color_grade.preset`：`none` / `neutral_rec709` / `clean_bright` / `studio_punch` / `cinematic_warm` / `filmic_soft`
> 可用 `color_grade.log_profile`：`auto` / `none` / `slog3` / `dlog_m` / `dlog` / `apple_log` / `flat_auto`

## 7. 渲染（`render_video`）
```json
{ "project_id": "<pid>", "mode": "preview", "quality": "draft", "start": 0, "seconds": 10 }
```
```json
{ "project_id": "<pid>", "mode": "export", "quality": "standard" }
```

## 8. 抽帧核验（`media_inspect`，注意 `mode` 与 `render_video` 同名易混）
```json
{ "project_id": "<pid>", "mode": "contact_sheet", "export_id": "<eid>", "frames": 12, "columns": 4 }
```

## 9. 交付（`export_verify`）
```json
{ "project_id": "<pid>", "action": "check", "export_id": "<eid>" }
```
```json
{ "project_id": "<pid>", "action": "deliver", "export_id": "<eid>", "destination": "C:\\output\\dir" }
```

## 10. 导出交接工程（`editor_exchange`）
```json
{ "project_id": "<pid>", "expected_revision": 4, "action": "export", "target": "jianying", "mode": "source", "audio_layout": "stems" }
```
> `target` 可选 `jianying` / `premiere` / `resolve` / `otio`；`mode` 可选 `source` / `finished`。

## 11. 轮询任务与读取状态
```json
{ "project_id": "<pid>", "action": "status", "job_id": "<jid>" }
```
```json
{ "project_id": "<pid>", "section": "timeline", "offset": 0, "limit": 50 }
```
> `job_manage` 的 `action` 可选 `status` / `list` / `cancel`；`project_inspect` 的 `section` 可选 `summary` / `assets` / `timeline` / `captions` / `audio` / `exports` / `versions` / `quality`。

## 12. 内置音乐与音效库（`audio_library`）
```json
{ "project_id": "<pid>", "action": "search", "kind": "music", "query": "轻快", "min_seconds": 30, "max_seconds": 120 }
```
> `kind` 可选 `all` / `music` / `sfx`；先 `search` 找到 `library_id`，再 `action="audition"` 试听、`action="import"` 导入工程。
