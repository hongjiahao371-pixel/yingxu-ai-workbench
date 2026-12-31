"""Agent-first universal editing toolset (v2).

Provides 15 concise, orthogonal tools that cover any video genre (vlogs,
interviews, tutorials, short-form vertical videos, montages, reviews) while
preserving revision locking, dry-run validation, snapshots, and on-demand access
to all legacy/specialized workbench tools via `tool_pack`.
"""
from __future__ import annotations

import copy
import json
import math
from itertools import islice
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from . import (
    agent_api,
    core,
    cut_safety,
    delivery,
    editorial,
    media,
    media_inspect,
    runtime,
    sound_tools,
)

PRESETS: dict[str, tuple[int, int]] = {
    '16:9_1080p': (1920, 1080),
    '16:9_4k': (3840, 2160),
    '9:16_1080p': (1080, 1920),
    '9:16_4k': (2160, 3840),
    '1:1_1080p': (1080, 1080),
    '4:5_1080p': (1080, 1350),
    '16:9_720p': (1280, 720),
}

PACKS: dict[str, tuple[str, list[str]]] = {
    'narration': (
        '长口播选段、重录修复、采样级无损重剪与字幕字音重排',
        [
            'narration_read', 'narration_plan', 'narration_patch', 'narration_audition',
            'captions_refine', 'captions_rebuild_take', 'caption_segment_read', 'caption_segment_apply',
            'finishing_retime', 'finishing_reconform', 'finishing_reorder', 'listening_align',
        ],
    ),
    'finishing': (
        '多轨精修、待审改动、原生精剪计划、图形组件、标注检查与局部换镜',
        [
            'layer_inspect', 'layer_propose', 'production_preflight', 'production_release', 'production_attach',
            'production_read', 'production_edit', 'shot_replace_range',
            'visual_read', 'visual_edit', 'visual_check',
            'graphic_catalog', 'graphic_preview', 'graphic_create',
            'storyboard_read', 'storyboard_assign', 'storyboard_retime', 'storyboard_apply',
        ],
    ),
    'review': (
        '逐镜头多帧审阅、原片控件搜索、问题队列与文稿核对',
        [
            'source_read', 'source_inspect', 'source_record',
            'shot_candidate_read', 'shot_candidate_inspect', 'shot_candidate_record',
            'director_plan', 'director_inspect', 'director_review', 'director_preview', 'director_repair',
            'sequence_read', 'sequence_inspect', 'sequence_record',
            'diagnostic_read', 'diagnostic_update', 'content_audit',
            'editorial_screen', 'reviewed_repair_plan', 'reviewed_layer_apply',
            'workflow_read', 'review_context', 'review_update',
            'progress_read', 'progress_record', 'project_handoff', 'agent_history_read',
        ],
    ),
    'style': (
        '风格包复用、参考片分析与冻结制作配方',
        [
            'style_pack_list', 'style_pack_capture', 'style_pack_apply',
            'reference_read', 'production_recipe_list', 'production_recipe_read', 'production_recipe_verify',
        ],
    ),
    'transfer': (
        '工程完整迁移包、旧版试验评估案例与自由底层编辑',
        [
            'project_package', 'project_import_package',
            'evaluation_list', 'evaluation_capture', 'evaluation_trial', 'evaluation_check',
            'project_read', 'project_edit', 'timeline_read', 'sound_read', 'sound_plan', 'sound_audition',
            'run_job', 'quality_check', 'inspect_frame',
        ],
    ),
}

S = {'type': 'string'}
N = {'type': 'number'}
I = {'type': 'integer', 'minimum': 0}
B = {'type': 'boolean'}
PID = {'project_id': S}
REV = {**PID, 'expected_revision': I}
CROP = {'type': 'array', 'minItems': 4, 'maxItems': 4, 'items': {'type': 'number', 'minimum': 0, 'maximum': 1}}


def _obj(props: dict[str, Any], req: tuple[str, ...] = ()) -> dict[str, Any]:
    return {'type': 'object', 'properties': props, 'required': list(req), 'additionalProperties': False}


def _tool(name: str, desc: str, props: dict[str, Any], req: tuple[str, ...] = (), read: bool = False) -> dict[str, Any]:
    return {
        'name': name,
        'description': desc,
        'inputSchema': _obj(props, req),
        'annotations': {'readOnlyHint': read, 'destructiveHint': False, 'openWorldHint': name in ('render_video', 'audio_library', 'editor_exchange')},
    }


TRANSITION = _obj({
    'type': {'enum': ['none', 'dissolve', 'fade_black', 'wipe_left', 'slide_left']},
    'duration': {'type': 'number', 'minimum': 0.05, 'maximum': 2.0},
}, ('type',))

TRANSITION_OUT = _obj({
    'type': {'enum': ['none', 'fade_black']},
    'duration': {'type': 'number', 'minimum': 0.05, 'maximum': 2.0},
}, ('type',))

MOTION = _obj({
    'kind': {'enum': ['none', 'zoom_in', 'zoom_out', 'pan_left', 'pan_right']},
    'amount': {'type': 'number', 'minimum': 0.02, 'maximum': 0.5},
}, ('kind',))

CAPTION_STYLE = _obj({
    'preset': {'enum': ['clean', 'classic', 'card', 'highlight']},
    'position': {'enum': ['bottom', 'lower_third', 'center', 'top']},
    'y': {'type': 'number', 'minimum': 0.05, 'maximum': 0.95},
    'color': {'type': 'string', 'pattern': '^#[0-9a-fA-F]{6}$'},
    'bg_opacity': {'type': 'number', 'minimum': 0, 'maximum': 1},
    'font': {'enum': ['bold', 'regular', 'serif']},
    'font_size': {'type': 'number', 'minimum': 18, 'maximum': 120},
    'strip_punctuation': B,
    'fixed_baseline': B,
    'highlight_words': {'type':'array', 'items':{'type':'string','minLength':1,'maxLength':64},'maxItems':64},
})

LIGHTING = _obj({
    'contrast': {'type': 'number', 'minimum': 0.4, 'maximum': 2.0},
    'warmth': {'type': 'number', 'minimum': -0.5, 'maximum': 0.5},
    'vignette': {'type': 'number', 'minimum': 0.0, 'maximum': 1.0},
    'brightness_keyframes': {
        'type': 'array',
        'minItems': 1,
        'maxItems': 16,
        'items': _obj({
            't': {'type': 'number', 'minimum': 0},
            'value': {'type': 'number', 'minimum': 0.0, 'maximum': 2.5},
        }, ('t', 'value')),
    },
    'spotlight': _obj({
        'side': {'enum': ['none', 'left', 'right', 'center']},
        'dim_other': {'type': 'number', 'minimum': 0.05, 'maximum': 0.95},
        'start': {'type': 'number', 'minimum': 0},
        'end': {'type': 'number', 'exclusiveMinimum': 0},
        'fade': {'type': 'number', 'minimum': 0.05, 'maximum': 2.0},
    }, ('side',)),
})

COLOR_GRADE = _obj({
    'preset': {'enum': ['none', 'neutral_rec709', 'clean_bright', 'studio_punch', 'cinematic_warm', 'filmic_soft']},
    'log_profile': {'enum': ['auto', 'none', 'slog3', 'dlog_m', 'dlog', 'apple_log', 'flat_auto']},
    'lut': S,
    'lut_strength': {'type': 'number', 'minimum': 0.0, 'maximum': 1.0},
    'exposure': {'type': 'number', 'minimum': -2.0, 'maximum': 2.0},
    'contrast': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'highlights': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'shadows': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'whites': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'blacks': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'temp': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'tint': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'vibrance': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'saturation': {'type': 'number', 'minimum': -1.0, 'maximum': 1.0},
    'sharpen': {'type': 'number', 'minimum': 0.0, 'maximum': 1.0},
})

HERO_TITLE = _obj({
    'text': {'type': 'string', 'minLength': 1, 'maxLength': 60},
    'subtitle': {'type': 'string', 'maxLength': 80},
    'x': {'type': 'number', 'minimum': 0.0, 'maximum': 1.0},
    'y': {'type': 'number', 'minimum': 0.0, 'maximum': 1.0},
    'size': {'type': 'number', 'minimum': 0.6, 'maximum': 4.5},
    'font': {'enum': ['bold', 'regular', 'serif']},
    'color': {'type': 'string', 'pattern': '^#[0-9a-fA-F]{6}$'},
    'opacity': {'type': 'number', 'minimum': 0.05, 'maximum': 1.0},
    'glow': {'type': 'number', 'minimum': 0.0, 'maximum': 1.0},
    'shadow': {'type': 'number', 'minimum': 0.0, 'maximum': 1.0},
    'letter_spacing': {'type': 'number', 'minimum': 0.0, 'maximum': 40.0},
    'animation': {'enum': ['fade', 'slide_up', 'blur_in', 'scale_in', 'none']},
    'behind_subject': B,
    'start': {'type': 'number', 'minimum': 0},
    'end': {'type': 'number', 'exclusiveMinimum': 0},
}, ('text',))

CLIP_SPEC = {
    'asset_id': S,
    'source_in': {'type': 'number', 'minimum': 0},
    'duration': {'type': 'number', 'exclusiveMinimum': 0},
    'frames': {'type': 'integer', 'minimum': 1},
    'speed': {'type': 'number', 'minimum': 0.25, 'maximum': 4.0},
    'fit': {'enum': ['contain', 'cover']},
    'zoom': {'type': 'number', 'minimum': 1.0, 'maximum': 4.0},
    'motion': MOTION,
    'lighting': {'type': 'object'},
    'color_grade': {'type': 'object'},
    'hero_titles': {'type': 'array', 'maxItems': 4, 'items': {'type': 'object'}},
    'audio_enabled': B,
    'audio_gain_db': {'type': 'number', 'minimum': -60, 'maximum': 12},
    'transition_in': TRANSITION,
    'transition_out': TRANSITION_OUT,
    'title': {'type': 'string', 'maxLength': 28},
    'note': {'type': 'string', 'maxLength': 500},
    'exposure': {'type': 'number', 'minimum': -1, 'maximum': 1},
    'saturation': {'type': 'number', 'minimum': 0.1, 'maximum': 2.0},
    'denoise': B,
    'stabilize': B,
    'locked': B,
}

TIMELINE_OP = _obj({
    'op': {'enum': ['append', 'insert', 'update', 'trim', 'split', 'move', 'delete', 'replace_all']},
    'scene_id': S,
    'after_scene_id': S,
    'index': I,
    'to_index': I,
    'at_seconds': {'type': 'number', 'exclusiveMinimum': 0},
    'at_frame': {'type': 'integer', 'minimum': 1},
    'trim_start': N,
    'trim_end': N,
    'clip': _obj(CLIP_SPEC),
    'clips': {'type': 'array', 'minItems': 1, 'maxItems': 2000, 'items': _obj(CLIP_SPEC, ('asset_id',))},
}, ('op',))

OVERLAY_ITEM = _obj({
    'asset_id': S,
    'x': {'type': 'number', 'minimum': 0, 'maximum': 0.99},
    'y': {'type': 'number', 'minimum': 0, 'maximum': 0.99},
    'w': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 1},
    'h': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 1},
    'start': {'type': 'number', 'minimum': 0},
    'end': {'type': 'number', 'exclusiveMinimum': 0},
    'opacity': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 1},
    'source_in': {'type': 'number', 'minimum': 0},
    'audio_enabled': B,
    'audio_gain_db': {'type': 'number', 'minimum': -60, 'maximum': 12},
    'border_width': {'type': 'number', 'minimum': 0, 'maximum': 20},
    'border_color': {'type': 'string', 'pattern': '^#[0-9a-fA-F]{6}$'},
}, ('asset_id',))

MOSAIC_SPEC = _obj({
    'x': {'type': 'number', 'minimum': 0, 'maximum': 0.99},
    'y': {'type': 'number', 'minimum': 0, 'maximum': 0.99},
    'w': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 1},
    'h': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 1},
    'block': {'type': 'number', 'minimum': 8, 'maximum': 120},
    'track': B,
}, ('x', 'y', 'w', 'h'))

CAPTION_ITEM = _obj({
    'start': {'type': 'number', 'minimum': 0},
    'end': {'type': 'number', 'exclusiveMinimum': 0},
    'text': {'type': 'string', 'minLength': 1, 'maxLength': 300},
}, ('start', 'end', 'text'))

CORE_TOOLS: list[dict[str, Any]] = [
    _tool(
        'workbench_status',
        '查看工作台状态、已有工程列表，以及本机 FFmpeg/GPU 编码环境就绪情况。',
        {'refresh_engine': B},
        read=True,
    ),
    _tool(
        'project_manage',
        '创建或配置剪辑工程（支持任意分辨率/竖屏/4K/帧率/画面适配/音轨模式），或执行版本回滚与变更对比。新通用视频默认 audio_mode="timeline"、fit_mode="cover"。',
        {
            'action': {'enum': ['create', 'configure', 'restore', 'diff']},
            'project_id': S,
            'expected_revision': I,
            'name': S,
            'preset': {'enum': list(PRESETS.keys())},
            'width': {'type': 'integer', 'minimum': 160, 'maximum': 7680},
            'height': {'type': 'integer', 'minimum': 160, 'maximum': 4320},
            'fps': {'type': 'number', 'minimum': 1, 'maximum': 120},
            'fit_mode': {'enum': ['cover', 'contain']},
            'audio_mode': {'enum': ['timeline', 'narration', 'mixed']},
            'caption_size': {'type': 'integer', 'minimum': 18, 'maximum': 120},
            'caption_style': CAPTION_STYLE,
            'color_grade': {'anyOf': [COLOR_GRADE, {'type': 'null'}]},
            'export_quality': {'enum': ['draft', 'standard', 'high', 'master']},
            'script': S,
            'script_path': S,
            'instructions': S,
            'narration': S,
            'reference': S,
            'lut_folder': S,
            'version_id': S,
            'from_revision': I,
            'dry_run': B,
        },
        ('action',),
    ),
    _tool(
        'project_inspect',
        '分页读取工程。summary 总览和保护，cut_review 核对原稿。edit_advice 逐句选镜、产品出场和分段配乐建议，query 可限定产品及别称，额外插镜看 extra_checks，翻至 next_offset 和 extra_next_offset 均为空。提示需看画面核实。另有 assets、timeline、captions、audio、exports、versions、quality。',
        {
            **PID,
            'section': {'enum': ['summary', 'assets', 'timeline', 'captions', 'audio', 'exports', 'versions', 'quality', 'cut_review','edit_advice']},
            'kind': {'enum': ['video', 'image', 'audio', 'graphic']},
            'query': S,
            'offset': I,
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100},
        },
        ('project_id',),
        read=True,
    ),
    _tool(
        'media_import',
        '导入一个或多个本地媒体文件或文件夹到工程（自动探测分辨率/帧率/时长/音轨）。批量导入大量大文件时可传 fast_scan=true 并行高速入库，再配合 media_inspect(mode="library_sheet") 全景看片。',
        {
            **PID,
            'paths': {'type': 'array', 'minItems': 1, 'maxItems': 200, 'items': S},
            'analyze_motion': B,
            'fast_scan': B,
            'async_job': B,
        },
        ('project_id', 'paths'),
    ),
    _tool(
        'media_inspect',
        '多模态与本地智能感知：library_sheet(全素材库16格索引图并自动标记[LOG]灰片)、color_check(量化影调/饱和度/10-bit灰片诊断)、contact_sheet(单视频带时间戳拼图)、frame(单帧高清/裁切放大)、audio(音频与电平)、transcribe(语音转写)、scenes(切点检测)、silence(气口检测)。',
        {
            **PID,
            'mode': {'enum': ['library_sheet', 'color_check', 'contact_sheet', 'frame', 'audio', 'transcribe', 'scenes', 'silence']},
            'asset_id': S,
            'export_id': S,
            'reference': B,
            'seconds': {'type': 'number', 'minimum': 0},
            'start': {'type': 'number', 'minimum': 0},
            'end': {'type': 'number', 'exclusiveMinimum': 0},
            'frames': {'type': 'integer', 'minimum': 2, 'maximum': 16},
            'columns': {'type': 'integer', 'minimum': 1, 'maximum': 4},
            'offset': I,
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 16},
            'query': S,
            'crop': CROP,
            'language': S,
            'sample_fps': {'type': 'number', 'minimum': 1, 'maximum': 15},
            'threshold': {'type': 'number', 'minimum': 1, 'maximum': 120},
            'min_scene_seconds': {'type': 'number', 'minimum': 0.2, 'maximum': 30},
            'threshold_db': {'type': 'number', 'minimum': -80, 'maximum': -5},
            'min_silence_seconds': {'type': 'number', 'minimum': 0.05, 'maximum': 10},
            'padding': {'type': 'number', 'minimum': 0, 'maximum': 0.5},
            'question': {'type': 'string', 'maxLength': 300},
        },
        ('project_id', 'mode'),
        read=True,
    ),
    _tool(
        'timeline_edit',
        '通用原子时间线事务编辑：支持 append/insert/update/trim/split/move/delete/replace_all。支持按秒(duration)或帧(frames)指定长度、原声开关与音量、变速(0.25-4x)、动态运镜(motion)、关键帧光影/聚光(lighting)、大字标题(hero_titles)、转场和调色。默认可先 dry_run=true 预检。',
        {
            **REV,
            'operations': {'type': 'array', 'minItems': 1, 'maxItems': 200, 'items': TIMELINE_OP},
            'dry_run': B,
        },
        ('project_id', 'expected_revision', 'operations'),
    ),
    _tool(
        'overlay_edit',
        '编辑指定镜头的视觉叠加、光影与二级调色：大字标题与文字后置(hero_titles)、关键帧光影/聚光(lighting)、10-bit 专业调色与 Log 还原(color_grade)、双行标注(labels)、画中画(overlays)、马赛克(mosaic)。',
        {
            **REV,
            'scene_id': S,
            'hero_titles': {'type': 'array', 'maxItems': 4, 'items': HERO_TITLE},
            'lighting': {'anyOf': [LIGHTING, {'type': 'null'}]},
            'color_grade': {'anyOf': [{'type': 'object'}, {'type': 'null'}]},
            'labels': {'type': 'array', 'maxItems': 8, 'items': agent_api.VISUAL_LABEL},
            'overlays': {'type': 'array', 'maxItems': 8, 'items': OVERLAY_ITEM},
            'mosaic': {'anyOf': [MOSAIC_SPEC, {'type': 'null'}]},
            'dry_run': B,
        },
        ('project_id', 'expected_revision', 'scene_id'),
    ),
    _tool(
        'caption_edit',
        '通用字幕管理：replace(整批设置)、upsert(按索引更新或追加)、delete(按索引删除)、clear(清空)、import_srt(导入 SRT 文件或文本)、auto_transcribe(从素材/导出语音自动生成字幕)。',
        {
            **REV,
            'action': {'enum': ['replace', 'upsert', 'delete', 'clear', 'import_srt', 'auto_transcribe']},
            'captions': {'type': 'array', 'maxItems': 5000, 'items': CAPTION_ITEM},
            'index': I,
            'indices': {'type': 'array', 'maxItems': 500, 'items': I},
            'srt_path': S,
            'srt_text': S,
            'asset_id': S,
            'export_id': S,
            'language': S,
            'dry_run': B,
        },
        ('project_id', 'expected_revision', 'action'),
    ),
    _tool(
        'audio_edit',
        '统一音频混音管理：配置音频模式、独立口播路径/裁剪区间与自动去气口收紧(narration_path/narration_ranges/tighten_narration)、BGM（单曲或分段精确配乐与淡入淡出）、口播/原声自动避让(ducking)、音效点(cues)、全局增益，以及批量开关/调节镜头原声(clip_audio)。',
        {
            **REV,
            'audio_mode': {'enum': ['timeline', 'narration', 'mixed']},
            'narration_path': S,
            'narration_asset_id': S,
            'narration_ranges': {
                'type': 'array',
                'minItems': 1,
                'maxItems': 2000,
                'items': {'type': 'array', 'minItems': 2, 'maxItems': 2, 'items': {'type': 'number', 'minimum': 0}},
            },
            'tighten_narration': _obj({
                'enabled': B,
                'threshold_db': {'type': 'number', 'minimum': -80, 'maximum': -5},
                'min_silence': {'type': 'number', 'minimum': 0.08, 'maximum': 5.0},
                'keep_gap': {'type': 'number', 'minimum': 0.0, 'maximum': 1.0},
                'padding': {'type': 'number', 'minimum': 0.0, 'maximum': 0.25},
            }),
            'music_path': S,
            'music_asset_id': S,
            'music_db': {'type': 'number', 'minimum': -60, 'maximum': 6},
            'sfx_db': {'type': 'number', 'minimum': -60, 'maximum': 6},
            'auto_sfx': B,
            'ducking': {'enum': ['legacy', 'voice_priority']},
            'music_segments': {
                'type': 'array',
                'maxItems': 100,
                'items': _obj({
                    'asset_id': S,
                    'start': {'type': 'number', 'minimum': 0},
                    'end': {'type': 'number', 'exclusiveMinimum': 0},
                    'source_in': {'type': 'number', 'minimum': 0},
                    'gain_db': {'type': 'number', 'minimum': -60, 'maximum': 0},
                    'fade_in': {'type': 'number', 'minimum': 0, 'maximum': 5},
                    'fade_out': {'type': 'number', 'minimum': 0, 'maximum': 5},
                }, ('asset_id', 'start', 'end')),
            },
            'cues': {
                'type': 'array',
                'maxItems': 64,
                'items': _obj({
                    'scene_id': S,
                    'offset': {'type': 'number', 'minimum': 0},
                    'type': {'enum': list(sound_tools.sd.KINDS) + ['asset']},
                    'asset_id': S,
                    'source_in': {'type': 'number', 'minimum': 0},
                    'seconds': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 10},
                    'gain_db': {'type': 'number', 'minimum': -24, 'maximum': -6},
                    'reason': S,
                }, ('scene_id', 'offset', 'type', 'gain_db')),
            },
            'clip_audio': {
                'type': 'array',
                'maxItems': 2000,
                'items': _obj({
                    'scene_id': S,
                    'enabled': B,
                    'gain_db': {'type': 'number', 'minimum': -60, 'maximum': 12},
                }, ('scene_id',)),
            },
            'clear_sound_design': B,
            'dry_run': B,
        },
        ('project_id', 'expected_revision'),
    ),
    _tool(
        'audio_library',
        '内置 CC0 音乐与音效库：search(本地关键词/时长/节奏检索)、audition(下载并试听片段)、import(导入到当前工程素材库)。',
        {
            'action': {'enum': ['search', 'audition', 'import']},
            'project_id': S,
            'expected_revision': I,
            'library_id': S,
            'query': S,
            'kind': {'enum': ['all', 'music', 'sfx']},
            'min_seconds': N,
            'max_seconds': N,
            'start': {'type': 'number', 'minimum': 0},
            'seconds': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 30},
            'offset': I,
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50},
            'dry_run': B,
        },
        ('action',),
    ),
    _tool(
        'render_video',
        '提交后台视频渲染任务：preview(按 start/seconds 快速预览) 或 export(导出完整成片)。支持 quality 清晰度档位(draft/standard/high/master)。返回 job_id，用 job_manage(action="status") 轮询到 done。',
        {
            **PID,
            'mode': {'enum': ['preview', 'export']},
            'quality': {'enum': ['draft', 'standard', 'high', 'master']},
            'start': {'type': 'number', 'minimum': 0},
            'seconds': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 600},
            'rebuild_bases': B,
        },
        ('project_id', 'mode'),
    ),
    _tool(
        'job_manage',
        '管理后台异步任务：status(查询指定 job_id 进度与结果)、list(查看工程最近任务)、cancel(取消运行中任务)。',
        {
            'action': {'enum': ['status', 'list', 'cancel']},
            'job_id': S,
            'project_id': S,
        },
        ('action',),
        read=False,
    ),
    _tool(
        'export_verify',
        '导出核验与交付。check 校验成片，scan_start / scan_read 查黑场和突变，picture_start / picture_read 查逐帧疑点，review_read 读取导出视频的手动批注和已标记的疑点。批注仅是待复核资料。deliver 校验通过后复制到目标目录。',
        {
            **PID,
            'action': {'enum': ['check', 'scan_start', 'scan_read', 'picture_start', 'picture_read', 'review_read', 'deliver']},
            'export_id': S,
            'destination': S,
            'verify_file': B,
            'offset': I,
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100},
        },
        ('project_id', 'action', 'export_id'),
    ),
    _tool(
        'editor_exchange',
        '专业剪辑软件互导：formats(查询支持格式与限制)、export(导出 Premiere/达芬奇 XML、剪映明文草稿或 OTIO)、import(预检并导入外部工程为新副本)。',
        {
            'action': {'enum': ['formats', 'export', 'import']},
            'project_id': S,
            'expected_revision': I,
            'target': {'enum': ['otio', 'premiere', 'resolve', 'jianying']},
            'mode': {'enum': ['source', 'finished']},
            'audio_layout': {'enum': ['mix', 'stems', 'original']},
            'path': S,
            'captions_path': S,
            'search_roots': {'type': 'array', 'maxItems': 10, 'items': S},
            'ignore_effects': B,
            'inspection_token': S,
            'dry_run': B,
        },
        ('action',),
    ),
    _tool(
        'tool_pack',
        '按需调用高级或垂类扩展工具包（长口播采样级精剪 narration、多轨精修与图形 finishing、逐镜头审阅 review、风格包 style、工程迁移 transfer）。list 列包，describe 查工具参数，call 执行指定扩展工具。',
        {
            'action': {'enum': ['list', 'describe', 'call']},
            'pack': {'enum': list(PACKS.keys())},
            'tool_name': S,
            'arguments': {'type': 'object'},
        },
        ('action',),
    ),
]

CORE_TOOL_NAMES = {t['name'] for t in CORE_TOOLS}


def _validate(name: str, args: dict[str, Any]) -> None:
    entry = next((t for t in CORE_TOOLS if t['name'] == name), None)
    if not entry:
        raise ValueError(f'未知核心工具：{name}')
    json.dumps(args, allow_nan=False)
    errors = list(islice(Draft202012Validator(entry['inputSchema']).iter_errors(args), 9))
    if errors:
        from .schema_errors import concise
        details = []
        for err in errors[:8]:
            where = '.'.join(map(str, err.absolute_path)) or name
            details.append(f'{where}：{concise(err)[:400]}')
        raise ValueError('参数无效：' + '；'.join(details))


def _frames_from_spec(spec: dict[str, Any], fps: float, asset: dict[str, Any] | None = None) -> int:
    if 'frames' in spec and spec['frames'] is not None:
        return int(spec['frames'])
    if 'duration' in spec and spec['duration'] is not None:
        return max(1, int(round(float(spec['duration']) * fps)))
    if asset is not None:
        if asset['kind'] == 'image':
            return max(1, int(round(3.0 * fps)))
        src_in = float(spec.get('source_in', 0.0))
        speed = float(spec.get('speed', 1.0))
        avail = media.available_video_frames(asset, src_in, fps, speed)
        if avail > 0:
            return avail
    raise ValueError('请提供镜头时长 duration（秒）或 frames（帧数）')


def _build_scene(p: dict[str, Any], spec: dict[str, Any], asset: dict[str, Any]) -> dict[str, Any]:
    fps = float(p['fps'])
    source_in = 0.0 if asset['kind'] == 'image' else float(spec.get('source_in', 0.0))
    speed = float(spec.get('speed', 1.0))
    frames = _frames_from_spec(spec, fps, asset)
    default_audio = (
        p.get('audio_mode') == 'timeline'
        and asset.get('kind') == 'video'
        and bool(asset.get('has_audio'))
    )
    scene: dict[str, Any] = {
        'id': core.uid(),
        'asset_id': asset['id'],
        'source_in': source_in,
        'frames': frames,
        'title': str(spec.get('title', '')),
        'subtitle': '',
        'note': str(spec.get('note', '')),
        'locked': bool(spec.get('locked', False)),
        'denoise': bool(spec.get('denoise', False)),
        'stabilize': bool(spec.get('stabilize', False)),
        'exposure': float(spec.get('exposure', 0.0)),
        'saturation': float(spec.get('saturation', 1.0)),
        'speed': speed,
        'fit': spec.get('fit') or p.get('fit_mode', 'contain'),
        'zoom': float(spec.get('zoom', 1.0)),
        'audio_enabled': bool(spec['audio_enabled']) if 'audio_enabled' in spec else default_audio,
        'audio_gain_db': float(spec.get('audio_gain_db', 0.0)),
        'labels': [],
        'overlays': [],
        'mosaic': None,
    }
    if 'transition_in' in spec and spec['transition_in'] is not None:
        scene['transition_in'] = copy.deepcopy(spec['transition_in'])
    if 'transition_out' in spec and spec['transition_out'] is not None:
        scene['transition_out'] = copy.deepcopy(spec['transition_out'])
    if 'motion' in spec and spec['motion'] is not None:
        scene['motion'] = copy.deepcopy(spec['motion'])
    if 'lighting' in spec and spec['lighting'] is not None:
        scene['lighting'] = copy.deepcopy(spec['lighting'])
    if 'color_grade' in spec and spec['color_grade'] is not None:
        scene['color_grade'] = copy.deepcopy(spec['color_grade'])
    if 'hero_titles' in spec and spec['hero_titles'] is not None:
        scene['hero_titles'] = copy.deepcopy(spec['hero_titles'])
    return scene


def _apply_clip_patch(scene: dict[str, Any], patch: dict[str, Any], fps: float, assets: dict[str, dict[str, Any]]) -> None:
    if scene.get('locked') and set(patch) != {'locked'}:
        raise ValueError(f'镜头 {scene["id"]} 已锁定，请先解锁再修改')
    if 'asset_id' in patch:
        if patch['asset_id'] not in assets:
            raise ValueError(f'素材不存在：{patch["asset_id"]}')
        scene['asset_id'] = patch['asset_id']
    if 'duration' in patch and 'frames' not in patch:
        scene['frames'] = max(1, int(round(float(patch['duration']) * fps)))
    for key in (
        'source_in', 'frames', 'speed', 'fit', 'zoom', 'motion', 'lighting', 'color_grade', 'hero_titles',
        'audio_enabled', 'audio_gain_db', 'transition_in', 'transition_out',
        'title', 'note', 'exposure', 'saturation', 'denoise', 'stabilize', 'locked',
    ):
        if key in patch:
            scene[key] = copy.deepcopy(patch[key])


def _handle_status(args: dict[str, Any]) -> dict[str, Any]:
    from .render_engine import status as engine_status
    eng = engine_status({'refresh': bool(args.get('refresh_engine', False))})
    projects = []
    for p in core.list_projects():
        fps = p.get('fps', 30) or 30
        dur = round(sum(s.get('frames', 0) for s in p.get('scenes', [])) / fps, 3)
        projects.append({
            'id': p['id'],
            'name': p['name'],
            'revision': p.get('revision', 0),
            'resolution': f'{p.get("width", 1920)}x{p.get("height", 1080)}',
            'fps': fps,
            'audio_mode': p.get('audio_mode', 'narration'),
            'scenes': len(p.get('scenes', [])),
            'duration': dur,
            'updated': p.get('updated', ''),
        })
    return {
        **runtime.status(),
        'toolset': 'core-v2',
        'core_tools': len(CORE_TOOLS),
        'legacy_tools_via_pack': len(agent_api.TOOLS),
        'render_engine': {
            'ready': eng.get('ready'),
            'selected_encoder': eng.get('selected_encoder'),
            'ffmpeg': eng.get('ffmpeg'),
            'ffprobe': eng.get('ffprobe'),
        },
        'projects': projects,
    }


def _handle_project_manage(args: dict[str, Any]) -> dict[str, Any]:
    action = args['action']
    if action == 'create':
        name = (args.get('name') or '未命名视频').strip()
        width, height = PRESETS.get(args.get('preset', ''), (1920, 1080))
        if 'width' in args:
            width = int(args['width'])
        if 'height' in args:
            height = int(args['height'])
        if width % 2 or height % 2:
            raise ValueError('分辨率宽高必须是偶数')
        fps = float(args.get('fps', 30))
        fit_mode = args.get('fit_mode', 'cover')
        audio_mode = args.get('audio_mode', 'timeline')
        extra: dict[str, Any] = {
            'width': width,
            'height': height,
            'fps': int(fps) if fps.is_integer() else fps,
            'fit_mode': fit_mode,
            'audio_mode': audio_mode,
            'style': '通用视频剪辑',
            'auto_sfx': False if audio_mode == 'timeline' else True,
        }
        if 'caption_size' in args:
            extra['caption_size'] = int(args['caption_size'])
        if 'caption_style' in args:
            from .caption_layout import style_issues
            errors=style_issues(args['caption_style'])
            if errors: raise ValueError(errors[0]['text'])
            extra['caption_style'] = copy.deepcopy(args['caption_style'])
        if 'color_grade' in args and args['color_grade'] is not None:
            from .color_grade import validate_color_grade
            cg_err = validate_color_grade(args['color_grade'], '工程全局调色')
            if cg_err:
                raise ValueError(cg_err[0]['text'])
            extra['color_grade'] = copy.deepcopy(args['color_grade'])
        if 'export_quality' in args:
            extra['export_quality'] = args['export_quality']
        if 'script' in args:
            extra['script'] = args['script']
        if 'script_path' in args:
            extra['script'] = core.read_script(args['script_path'])
        if 'instructions' in args:
            extra['instructions'] = args['instructions']
        if 'reference' in args:
            extra['reference'] = args['reference']
        if 'lut_folder' in args:
            extra['lut_folder'] = args['lut_folder']
        p = core.create_project(name, **extra)
        if args.get('narration'):
            q = copy.deepcopy(p)
            agent_api.project_patch(q, {'narration': args['narration'], 'audio_mode': audio_mode})
            p = core.commit_change(p, q, '配置口播文件')
        return {
            'project_id': p['id'],
            'name': p['name'],
            'revision': p['revision'],
            'width': p['width'],
            'height': p['height'],
            'fps': p['fps'],
            'fit_mode': p['fit_mode'],
            'audio_mode': p['audio_mode'],
        }

    pid = args.get('project_id')
    if not pid:
        raise ValueError(f'action={action} 必须提供 project_id')

    if action == 'diff':
        if 'from_revision' not in args:
            raise ValueError('action=diff 必须提供 from_revision')
        from . import timeline_view
        return timeline_view.diff({'project_id': pid, 'from_revision': args['from_revision']})

    if 'expected_revision' not in args:
        raise ValueError(f'action={action} 必须提供 expected_revision')

    if action == 'restore':
        if not args.get('version_id'):
            raise ValueError('action=restore 必须提供 version_id')
        return agent_api.execute('project_restore', {
            'project_id': pid,
            'expected_revision': args['expected_revision'],
            'version_id': args['version_id'],
        }, lambda *_: None)

    if action == 'configure':
        patch: dict[str, Any] = {}
        if 'preset' in args:
            patch['width'], patch['height'] = PRESETS[args['preset']]
        for key in ('name', 'width', 'height', 'fps', 'fit_mode', 'audio_mode', 'caption_size', 'caption_style', 'color_grade', 'export_quality', 'script', 'script_path', 'instructions', 'narration', 'reference', 'lut_folder'):
            if key in args:
                patch[key] = args[key]
        if not patch:
            raise ValueError('请提供至少一个要修改的工程配置项')
        with core.TASK_LOCK, core.LOCK:
            core.ensure_idle(pid)
            p = core.get_project(pid)
            if p.get('revision', 0) != args['expected_revision']:
                raise ValueError('工程版本冲突，请先 project_inspect 获取最新 revision')
            q = copy.deepcopy(p)
            agent_api.project_patch(q, patch)
            cut_safety.guard(p,q)
            if args.get('dry_run'):
                return {'dry_run': True, 'revision': p['revision'], 'fields': sorted(patch), 'can_apply': True}
            saved = core.commit_change(p, q, '配置工程参数')
            return {
                'revision': saved['revision'],
                'width': saved['width'],
                'height': saved['height'],
                'fps': saved['fps'],
                'fit_mode': saved.get('fit_mode', 'contain'),
                'audio_mode': saved['audio_mode'],
                'fields': sorted(patch),
            }

    raise ValueError(f'不支持的 project_manage action: {action}')


def _handle_project_inspect(args: dict[str, Any]) -> dict[str, Any]:
    p = core.get_project(args['project_id'])
    section = args.get('section', 'summary')
    offset = int(args.get('offset', 0))
    limit = int(args.get('limit', 50))
    fps = p.get('fps', 30) or 30
    total_frames = sum(s.get('frames', 0) for s in p.get('scenes', []))
    total_dur = round(total_frames / fps, 3)

    if section == 'cut_review':
        return cut_safety.report(p,offset,limit)

    if section == 'edit_advice':
        from . import advice_brief
        return advice_brief.page(p, args)

    if section == 'summary':
        counts = {'video': 0, 'image': 0, 'audio': 0, 'graphic': 0}
        for a in p.get('assets', []):
            k = a.get('kind', 'video')
            counts[k] = counts.get(k, 0) + 1
        latest_export = p['exports'][-1] if p.get('exports') else None
        return {
            'project_id': p['id'],
            'name': p['name'],
            'revision': p.get('revision', 0),
            'status': p.get('status', ''),
            'resolution': {'width': p.get('width', 1920), 'height': p.get('height', 1080)},
            'cut_locks': p.get('cut_locks',{}),
            'caption_style': p.get('caption_style',{}),
            'fps': fps,
            'fit_mode': p.get('fit_mode', 'contain'),
            'audio_mode': p.get('audio_mode', 'narration'),
            'color_grade': p.get('color_grade'),
            'export_quality': p.get('export_quality', 'standard'),
            'timeline': {'scenes': len(p.get('scenes', [])), 'frames': total_frames, 'duration': total_dur},
            'assets': {'total': len(p.get('assets', [])), 'by_kind': counts},
            'captions': len(p.get('captions', [])),
            'has_production_plan': bool(p.get('production')),
            'exports': len(p.get('exports', [])),
            'latest_export': {
                'id': latest_export['id'],
                'name': latest_export['name'],
                'revision': latest_export.get('revision'),
                'kind': latest_export.get('kind'),
                'duration': latest_export.get('duration'),
                'path': latest_export.get('path'),
            } if latest_export else None,
        }

    if section == 'assets':
        rows = p.get('assets', [])
        if args.get('kind'):
            rows = [a for a in rows if a.get('kind') == args['kind']]
        if args.get('query'):
            qtext = args['query'].lower()
            rows = [a for a in rows if qtext in (a.get('name', '') + ' ' + a.get('description', '') + ' ' + ' '.join(a.get('tags', []))).lower()]
        page = rows[offset:offset + limit]
        items = [{
            'id': a['id'],
            'name': a.get('name', ''),
            'kind': a.get('kind', ''),
            'duration': round(float(a.get('duration', 0)), 3),
            'width': a.get('width', 0),
            'height': a.get('height', 0),
            'fps': round(float(a.get('fps', 0)), 3),
            'has_audio': bool(a.get('has_audio')),
            'pix_fmt': a.get('pix_fmt', 'unknown'),
            'color_range': a.get('color_range', 'unknown'),
            'log_profile': a.get('log_profile', 'unknown'),
            'path': a.get('path', ''),
        } for a in page]
        return {'revision': p['revision'], 'total': len(rows), 'offset': offset, 'items': items, 'next_offset': offset + limit if offset + limit < len(rows) else None}

    if section == 'timeline':
        asset_names = {a['id']: a.get('name', '') for a in p.get('assets', [])}
        cursor = 0
        all_rows = []
        for idx, s in enumerate(p.get('scenes', [])):
            frames = s.get('frames', 0)
            all_rows.append({
                'index': idx,
                'id': s['id'],
                'asset_id': s.get('asset_id'),
                'asset_name': asset_names.get(s.get('asset_id'), ''),
                'timeline_start': round(cursor / fps, 3),
                'timeline_end': round((cursor + frames) / fps, 3),
                'duration': round(frames / fps, 3),
                'frames': frames,
                'source_in': round(float(s.get('source_in', 0)), 3),
                'speed': float(s.get('speed', 1.0)),
                'fit': s.get('fit') or p.get('fit_mode', 'contain'),
                'zoom': float(s.get('zoom', 1.0)),
                'audio_enabled': bool(s.get('audio_enabled', False)),
                'audio_gain_db': float(s.get('audio_gain_db', 0.0)),
                'transition_in': s.get('transition_in'),
                'transition_out': s.get('transition_out'),
                'motion': s.get('motion'),
                'color_grade': s.get('color_grade'),
                'title': s.get('title', ''),
                'labels_count': len(s.get('labels', [])),
                'overlays_count': len(s.get('overlays', [])),
                'locked': bool(s.get('locked', False)),
            })
            cursor += frames
        page = all_rows[offset:offset + limit]
        return {'revision': p['revision'], 'fps': fps, 'total_duration': total_dur, 'total': len(all_rows), 'offset': offset, 'items': page, 'next_offset': offset + limit if offset + limit < len(all_rows) else None}

    if section == 'captions':
        rows = p.get('captions', [])
        page = [{'index': offset + i, 'start': round(float(c['start']), 3), 'end': round(float(c['end']), 3), 'text': c['text']} for i, c in enumerate(rows[offset:offset + limit])]
        return {'revision': p['revision'], 'total': len(rows), 'offset': offset, 'items': page, 'next_offset': offset + limit if offset + limit < len(rows) else None}

    if section == 'audio':
        enabled_clips = sum(1 for s in p.get('scenes', []) if s.get('audio_enabled'))
        return {
            'revision': p['revision'],
            'audio_mode': p.get('audio_mode', 'narration'),
            'narration': p.get('narration', ''),
            'music': p.get('music', ''),
            'music_db': p.get('music_db', -25),
            'sfx_db': p.get('sfx_db', -16),
            'auto_sfx': bool(p.get('auto_sfx', True)),
            'clip_audio_enabled_scenes': enabled_clips,
            'sound_design': p.get('sound_design'),
        }

    if section == 'exports':
        rows = list(reversed(p.get('exports', [])))
        page = rows[offset:offset + limit]
        return {'revision': p['revision'], 'total': len(rows), 'offset': offset, 'items': page, 'next_offset': offset + limit if offset + limit < len(rows) else None}

    if section == 'versions':
        rows = list(reversed(p.get('versions', [])))
        page = rows[offset:offset + limit]
        return {'revision': p['revision'], 'total': len(rows), 'offset': offset, 'items': page, 'next_offset': offset + limit if offset + limit < len(rows) else None}

    if section == 'quality':
        return editorial.quality_report(p)

    raise ValueError(f'未知 section: {section}')


def _handle_media_import(args: dict[str, Any], job_runner) -> dict[str, Any]:
    pid = args['project_id']
    paths = args['paths']
    analyze_motion = bool(args.get('analyze_motion', False))
    fast_scan = bool(args.get('fast_scan', False))
    if args.get('async_job'):
        return core.submit(pid, '导入本地素材', lambda task: media.import_media_paths(pid, paths, task, analyze_motion, fast_scan))
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        return media.import_media_paths(pid, paths, None, analyze_motion, fast_scan)


def _handle_timeline_edit(args: dict[str, Any]) -> dict[str, Any]:
    pid = args['project_id']
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        p = core.get_project(pid)
        if p.get('revision', 0) != args['expected_revision']:
            raise ValueError('工程版本冲突，请先 project_inspect 获取最新 revision')
        if p.get('production'):
            raise ValueError('当前工程处于精剪锁定状态，请先通过 tool_pack(action="call", tool_name="production_release") 返回源时间线')

        q = copy.deepcopy(p)
        fps = float(q['fps'])
        assets = {a['id']: a for a in q.get('assets', [])}
        summary: list[dict[str, Any]] = []

        def find_index(sid: str) -> int:
            idx = next((i for i, s in enumerate(q['scenes']) if s['id'] == sid), None)
            if idx is None:
                raise ValueError(f'找不到镜头 {sid}')
            return idx

        for op_item in args['operations']:
            op = op_item['op']
            if op == 'append':
                spec = op_item.get('clip')
                if not spec or 'asset_id' not in spec:
                    raise ValueError('append 操作需要 clip.asset_id')
                asset = assets.get(spec['asset_id'])
                if not asset:
                    raise ValueError(f'素材不存在：{spec["asset_id"]}')
                scene = _build_scene(q, spec, asset)
                q['scenes'].append(scene)
                summary.append({'op': 'append', 'scene_id': scene['id'], 'frames': scene['frames']})

            elif op == 'insert':
                spec = op_item.get('clip')
                if not spec or 'asset_id' not in spec:
                    raise ValueError('insert 操作需要 clip.asset_id')
                asset = assets.get(spec['asset_id'])
                if not asset:
                    raise ValueError(f'素材不存在：{spec["asset_id"]}')
                scene = _build_scene(q, spec, asset)
                if 'after_scene_id' in op_item:
                    pos = 0 if op_item['after_scene_id'] == '' else find_index(op_item['after_scene_id']) + 1
                elif 'index' in op_item:
                    pos = min(len(q['scenes']), max(0, int(op_item['index'])))
                else:
                    pos = len(q['scenes'])
                q['scenes'].insert(pos, scene)
                summary.append({'op': 'insert', 'scene_id': scene['id'], 'index': pos, 'frames': scene['frames']})

            elif op == 'update':
                sid = op_item.get('scene_id')
                spec = op_item.get('clip')
                if not sid or not spec:
                    raise ValueError('update 操作需要 scene_id 和 clip')
                idx = find_index(sid)
                _apply_clip_patch(q['scenes'][idx], spec, fps, assets)
                summary.append({'op': 'update', 'scene_id': sid, 'fields': sorted(spec)})

            elif op == 'trim':
                sid = op_item.get('scene_id')
                if not sid:
                    raise ValueError('trim 操作需要 scene_id')
                idx = find_index(sid)
                s = q['scenes'][idx]
                if s.get('locked'):
                    raise ValueError(f'镜头 {sid} 已锁定')
                speed = float(s.get('speed', 1.0))
                trim_start = float(op_item.get('trim_start', 0.0))
                trim_end = float(op_item.get('trim_end', 0.0))
                spec = op_item.get('clip') or {}
                if trim_start or trim_end:
                    new_frames = s['frames'] - int(round((trim_start + trim_end) * fps))
                    if new_frames <= 0:
                        raise ValueError(f'镜头 {sid} 裁剪后剩余帧数不足')
                    s['source_in'] = max(0.0, float(s.get('source_in', 0.0)) + trim_start * speed)
                    s['frames'] = new_frames
                if spec:
                    _apply_clip_patch(s, spec, fps, assets)
                summary.append({'op': 'trim', 'scene_id': sid, 'source_in': round(s['source_in'], 3), 'frames': s['frames']})

            elif op == 'split':
                sid = op_item.get('scene_id')
                if not sid:
                    raise ValueError('split 操作需要 scene_id')
                idx = find_index(sid)
                s = q['scenes'][idx]
                if s.get('locked'):
                    raise ValueError(f'镜头 {sid} 已锁定，不能分割')
                if 'at_frame' in op_item:
                    cut = int(op_item['at_frame'])
                elif 'at_seconds' in op_item:
                    cut = int(round(float(op_item['at_seconds']) * fps))
                else:
                    raise ValueError('split 操作需要 at_seconds 或 at_frame')
                if not (0 < cut < s['frames']):
                    raise ValueError(f'分割点需在镜头内（1 到 {s["frames"] - 1} 帧）')
                cut_sec = cut / fps
                speed = float(s.get('speed', 1.0))
                asset = assets.get(s['asset_id'], {})
                left = copy.deepcopy(s)
                right = copy.deepcopy(s)
                left['frames'] = cut
                right['id'] = core.uid()
                right['frames'] = s['frames'] - cut
                right['source_in'] = 0.0 if asset.get('kind') == 'image' else round(float(s.get('source_in', 0.0)) + cut_sec * speed, 6)
                right.pop('transition_in', None)

                # Split time-bounded labels and overlays cleanly across the cut.
                left_labels, right_labels = [], []
                for lb in s.get('labels', []):
                    ls = float(lb.get('start', 0.0))
                    le = float(lb.get('end', s['frames'] / fps))
                    if ls < cut_sec:
                        left_labels.append({**lb, 'end': round(min(le, cut_sec), 4)})
                    if le > cut_sec:
                        right_labels.append({**lb, 'start': round(max(0.0, ls - cut_sec), 4), 'end': round(le - cut_sec, 4)})
                left['labels'] = left_labels
                right['labels'] = right_labels

                left_ovs, right_ovs = [], []
                for ov in s.get('overlays', []):
                    os0 = float(ov.get('start', 0.0))
                    os1 = float(ov.get('end', s['frames'] / fps))
                    if os0 < cut_sec:
                        left_ovs.append({**ov, 'end': round(min(os1, cut_sec), 4)})
                    if os1 > cut_sec:
                        shifted = max(0.0, cut_sec - os0)
                        right_ovs.append({
                            **ov,
                            'start': round(max(0.0, os0 - cut_sec), 4),
                            'end': round(os1 - cut_sec, 4),
                            'source_in': round(float(ov.get('source_in', 0.0)) + shifted, 4),
                        })
                left['overlays'] = left_ovs
                right['overlays'] = right_ovs

                q['scenes'][idx:idx + 1] = [left, right]
                summary.append({'op': 'split', 'scene_id': sid, 'new_scene_id': right['id'], 'left_frames': left['frames'], 'right_frames': right['frames']})

            elif op == 'move':
                sid = op_item.get('scene_id')
                if not sid:
                    raise ValueError('move 操作需要 scene_id')
                old_idx = find_index(sid)
                item = q['scenes'].pop(old_idx)
                if 'after_scene_id' in op_item:
                    if op_item['after_scene_id'] == '':
                        new_idx = 0
                    else:
                        new_idx = find_index(op_item['after_scene_id']) + 1
                elif 'to_index' in op_item:
                    new_idx = min(len(q['scenes']), max(0, int(op_item['to_index'])))
                else:
                    raise ValueError('move 操作需要 to_index 或 after_scene_id')
                q['scenes'].insert(new_idx, item)
                summary.append({'op': 'move', 'scene_id': sid, 'from': old_idx, 'to': new_idx})

            elif op == 'delete':
                sid = op_item.get('scene_id')
                if not sid:
                    raise ValueError('delete 操作需要 scene_id')
                idx = find_index(sid)
                if q['scenes'][idx].get('locked'):
                    raise ValueError(f'镜头 {sid} 已锁定，不能删除')
                q['scenes'].pop(idx)
                summary.append({'op': 'delete', 'scene_id': sid})

            elif op == 'replace_all':
                if any(s.get('locked') for s in q['scenes']):
                    raise ValueError('存在已锁定镜头，无法整条替换时间线')
                clips = op_item.get('clips')
                if not clips:
                    raise ValueError('replace_all 操作需要 clips 列表')
                built = []
                for spec in clips:
                    asset = assets.get(spec['asset_id'])
                    if not asset:
                        raise ValueError(f'素材不存在：{spec["asset_id"]}')
                    built.append(_build_scene(q, spec, asset))
                q['scenes'] = built
                summary.append({'op': 'replace_all', 'scenes': len(built)})

        issues = media.validate_plan(q) if q['scenes'] else []
        errors = [x for x in issues if x['severity'] == 'error']
        from .visual_editor import guard
        guard(p, q)
        cut_safety.guard(p, q)
        total_dur = round(sum(s['frames'] for s in q['scenes']) / fps, 3)
        if args.get('dry_run'):
            return {'dry_run': True, 'revision': p['revision'], 'can_apply': not errors, 'scenes': len(q['scenes']), 'duration': total_dur, 'operations': summary, 'issues': issues}
        if errors:
            raise ValueError('时间线修改未保存：' + errors[0]['text'])
        saved = core.commit_change(p, q, f'时间线编辑 · {len(summary)} 项')
        backup_vid = saved['versions'][-1]['id']
        return {'revision': saved['revision'], 'backup_version_id': backup_vid, 'version_id': backup_vid, 'scenes': len(saved['scenes']), 'duration': total_dur, 'operations': summary, 'issues': issues}


def _handle_overlay_edit(args: dict[str, Any]) -> dict[str, Any]:
    pid = args['project_id']
    sid = args['scene_id']
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        p = core.get_project(pid)
        if p.get('revision', 0) != args['expected_revision']:
            raise ValueError('工程版本冲突，请先获取最新 revision')
        q = copy.deepcopy(p)
        scene = next((s for s in q['scenes'] if s['id'] == sid), None)
        if not scene:
            raise ValueError(f'找不到镜头 {sid}')
        if scene.get('locked'):
            raise ValueError(f'镜头 {sid} 已锁定')
        changed = []
        if 'hero_titles' in args:
            scene['hero_titles'] = copy.deepcopy(args['hero_titles'])
            changed.append('hero_titles')
        if 'lighting' in args:
            if args['lighting'] is None:
                scene.pop('lighting', None)
            else:
                scene['lighting'] = copy.deepcopy(args['lighting'])
            changed.append('lighting')
        if 'color_grade' in args:
            if args['color_grade'] is None:
                scene.pop('color_grade', None)
            else:
                scene['color_grade'] = copy.deepcopy(args['color_grade'])
            changed.append('color_grade')
        if 'labels' in args:
            scene['labels'] = copy.deepcopy(args['labels'])
            changed.append('labels')
        if 'overlays' in args:
            scene['overlays'] = copy.deepcopy(args['overlays'])
            changed.append('overlays')
        if 'mosaic' in args:
            scene['mosaic'] = copy.deepcopy(args['mosaic'])
            changed.append('mosaic')
        if not changed:
            raise ValueError('请至少提供 hero_titles、lighting、color_grade、labels、overlays 或 mosaic 之一')
        issues = media.validate_plan(q)
        errors = [x for x in issues if x['severity'] == 'error']
        from .visual_editor import guard
        guard(p, q)
        cut_safety.guard(p, q)
        if args.get('dry_run'):
            return {'dry_run': True, 'revision': p['revision'], 'scene_id': sid, 'changed': changed, 'can_apply': not errors, 'issues': issues}
        if errors:
            raise ValueError('叠加层修改未保存：' + errors[0]['text'])
        saved = core.commit_change(p, q, f'编辑镜头叠层 · {sid}')
        return {'revision': saved['revision'], 'scene_id': sid, 'changed': changed, 'issues': issues}


def _handle_caption_edit(args: dict[str, Any]) -> dict[str, Any]:
    pid = args['project_id']
    action = args['action']
    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        p = core.get_project(pid)
        if p.get('revision', 0) != args['expected_revision']:
            raise ValueError('工程版本冲突，请先获取最新 revision')
        q = copy.deepcopy(p)
        if action == 'replace':
            if 'captions' not in args:
                raise ValueError('action=replace 需要 captions 列表')
            q['captions'] = sorted(copy.deepcopy(args['captions']), key=lambda c: (c['start'], c['end']))
        elif action == 'clear':
            q['captions'] = []
        elif action == 'import_srt':
            if args.get('srt_path'):
                raw = core.read_script(args['srt_path'])
            elif args.get('srt_text'):
                raw = args['srt_text']
            else:
                raise ValueError('action=import_srt 需要 srt_path 或 srt_text')
            parsed = media.parse_srt(raw)
            if not parsed:
                raise ValueError('SRT 中未解析到有效字幕条')
            q['captions'] = parsed
        elif action == 'upsert':
            items = args.get('captions') or []
            if not items:
                raise ValueError('action=upsert 需要至少一条 captions')
            if 'index' in args and len(items) == 1:
                idx = int(args['index'])
                if not 0 <= idx < len(q['captions']):
                    raise ValueError('字幕索引越界')
                q['captions'][idx] = copy.deepcopy(items[0])
            else:
                q['captions'].extend(copy.deepcopy(items))
                q['captions'].sort(key=lambda c: (c['start'], c['end']))
        elif action == 'delete':
            indices = set(args.get('indices') or ([] if 'index' not in args else [args['index']]))
            if not indices:
                raise ValueError('action=delete 需要 index 或 indices')
            q['captions'] = [c for i, c in enumerate(q['captions']) if i not in indices]
        elif action == 'auto_transcribe':
            targs = {'project_id': pid, 'mode': 'transcribe'}
            if args.get('asset_id'):
                targs['asset_id'] = args['asset_id']
            elif args.get('export_id'):
                targs['export_id'] = args['export_id']
            elif p.get('exports'):
                targs['export_id'] = p['exports'][-1]['id']
            else:
                raise ValueError('auto_transcribe 需要 asset_id、export_id 或已有导出成片')
            if args.get('language'):
                targs['language'] = args['language']
            res = media_inspect.transcribe_clip(targs)
            q['captions'] = [{'start': s['start'], 'end': s['end'], 'text': s['text']} for s in res['segments'] if s['text']]
        else:
            raise ValueError(f'不支持的 caption_edit action: {action}')

        cut_safety.guard(p, q)
        issues = media.validate_plan(q) if q.get('scenes') else []
        errors = [x for x in issues if x['severity'] == 'error']
        if args.get('dry_run'):
            return {'dry_run': True, 'revision': p['revision'], 'captions_count': len(q['captions']), 'can_apply': not errors, 'issues': issues}
        if errors:
            raise ValueError('字幕未保存：' + errors[0]['text'])
        saved = core.commit_change(p, q, f'更新字幕 · {action}')
        return {'revision': saved['revision'], 'captions_count': len(saved['captions']), 'issues': issues}


def _handle_audio_edit(args: dict[str, Any]) -> dict[str, Any]:
    pid = args['project_id']
    tighten_cfg = args.get('tighten_narration')
    tighten_result = None

    # Perform heavy local audio tightening before acquiring TASK_LOCK
    if isinstance(tighten_cfg, dict) and tighten_cfg.get('enabled', True):
        from . import audio_tighten
        p0 = core.get_project(pid)
        assets0 = {a['id']: a for a in p0.get('assets', [])}
        narr_path = args.get('narration_path')
        if not narr_path and args.get('narration_asset_id'):
            a0 = assets0.get(args['narration_asset_id'])
            if not a0 or not Path(a0['path']).is_file():
                raise ValueError(f'找不到口播素材 {args["narration_asset_id"]}')
            narr_path = a0['path']
        narr_path = narr_path or p0.get('narration')
        if not narr_path or not Path(narr_path).is_file():
            raise ValueError('tighten_narration 需要有效的口播文件路径或 narration_asset_id')
        base_ranges = args.get('narration_ranges') or p0.get('audio_ranges') or None
        tighten_result = audio_tighten.tighten_ranges(
            narr_path,
            base_ranges,
            threshold_db=float(tighten_cfg.get('threshold_db', -38.0)),
            min_silence=float(tighten_cfg.get('min_silence', 0.22)),
            keep_gap=float(tighten_cfg.get('keep_gap', 0.09)),
            padding=float(tighten_cfg.get('padding', 0.045)),
        )

    with core.TASK_LOCK, core.LOCK:
        core.ensure_idle(pid)
        p = core.get_project(pid)
        if p.get('revision', 0) != args['expected_revision']:
            raise ValueError('工程版本冲突，请先获取最新 revision')
        if p.get('production'):
            raise ValueError('当前工程处于精剪锁定状态，请先 release 再修改声音方案')

        q = copy.deepcopy(p)
        assets = {a['id']: a for a in q.get('assets', [])}
        changed = []

        if 'audio_mode' in args:
            q['audio_mode'] = args['audio_mode']
            changed.append('audio_mode')
        if 'narration_path' in args:
            np_val = args['narration_path']
            if np_val and not Path(np_val).is_file():
                raise ValueError(f'口播文件不存在：{np_val}')
            q['narration'] = np_val
            if np_val:
                dur = float(media.probe(np_val).get('duration') or 0.0)
                q['voice_duration'] = dur
                q['audio_ranges'] = [[0.0, dur]] if dur > 0 else []
            else:
                q['voice_duration'] = 0.0
                q['audio_ranges'] = []
            changed.append('narration')
        if 'narration_asset_id' in args:
            naid = args['narration_asset_id']
            if naid == '':
                q['narration'] = ''
                q['voice_duration'] = 0.0
                q['audio_ranges'] = []
            else:
                na = assets.get(naid)
                if not na or not Path(na['path']).is_file():
                    raise ValueError(f'找不到口播素材 {naid}')
                q['narration'] = na['path']
                dur = float(na.get('duration') or media.probe(na['path']).get('duration') or 0.0)
                q['voice_duration'] = dur
                q['audio_ranges'] = [[0.0, dur]] if dur > 0 else []
            changed.append('narration')
        if tighten_result is not None:
            q['audio_ranges'] = tighten_result['ranges']
            q['voice_duration'] = tighten_result['after_duration']
            changed.append('tighten_narration')
        elif 'narration_ranges' in args:
            ranges = []
            total_v = 0.0
            for pair in args['narration_ranges']:
                a, b = float(pair[0]), float(pair[1])
                if not (math.isfinite(a) and math.isfinite(b) and 0.0 <= a < b):
                    raise ValueError(f'无效口播区间：{pair}')
                ranges.append([round(a, 4), round(b, 4)])
                total_v += (b - a)
            q['audio_ranges'] = ranges
            q['voice_duration'] = round(total_v, 4)
            changed.append('narration_ranges')
        for key in ('music_db', 'sfx_db', 'auto_sfx'):
            if key in args:
                q[key] = args[key]
                changed.append(key)
        if 'music_path' in args:
            if args['music_path'] and not Path(args['music_path']).is_file():
                raise ValueError(f'配乐文件不存在：{args["music_path"]}')
            q['music'] = args['music_path']
            changed.append('music')
        if 'music_asset_id' in args:
            aid = args['music_asset_id']
            if aid == '':
                q['music'] = ''
            else:
                a = assets.get(aid)
                if not a or not Path(a['path']).is_file():
                    raise ValueError(f'找不到配乐素材 {aid}')
                q['music'] = a['path']
            changed.append('music')
        if args.get('clear_sound_design'):
            q.pop('sound_design', None)
            changed.append('clear_sound_design')
        if 'clip_audio' in args:
            by_id = {s['id']: s for s in q.get('scenes', [])}
            for row in args['clip_audio']:
                s = by_id.get(row['scene_id'])
                if not s:
                    raise ValueError(f'找不到镜头 {row["scene_id"]}')
                if s.get('locked'):
                    raise ValueError(f'镜头 {row["scene_id"]} 已锁定')
                if 'enabled' in row:
                    s['audio_enabled'] = bool(row['enabled'])
                if 'gain_db' in row:
                    s['audio_gain_db'] = float(row['gain_db'])
            changed.append('clip_audio')

        use_sound_plan = any(k in args for k in ('music_segments', 'cues', 'ducking'))
        if not changed and not use_sound_plan:
            raise ValueError('请至少提供一项音频配置')

        cut_safety.guard(p,q)
        if args.get('dry_run') and not use_sound_plan:
            issues = media.validate_plan(q) if q.get('scenes') else []
            errors = [x for x in issues if x['severity'] == 'error']
            return {'dry_run': True, 'revision': p['revision'], 'changed': changed, 'can_apply': not errors, 'issues': issues}

        rev = p['revision']
        if changed:
            issues = media.validate_plan(q) if q.get('scenes') else []
            errors = [x for x in issues if x['severity'] == 'error']
            if errors:
                raise ValueError('音频配置未保存：' + errors[0]['text'])
            if not use_sound_plan:
                saved = core.commit_change(p, q, '更新音频与原声配置')
                rev = saved['revision']
        has_music = bool(q.get('music'))

    plan_result = None
    if use_sound_plan:
        # Editing a single part of the mix should not silently erase the
        # other authored layers. Recheck their timing and source bindings.
        prior = q.get('sound_design') or {}
        if prior.get('origin')!='agent_explicit':
            prior = {}
        if prior and not sound_tools.sd.current_design(q):
            raise ValueError('原配乐或音效方案已过期，请先核对时间线与声源，明确清除或恢复旧方案后再修改')
        if 'music_segments' in args:
            music_spec = {'mode':'segments','segments':args['music_segments']}
        elif prior and 'music' not in changed:
            music_spec = copy.deepcopy(prior['music'])
        else:
            music_spec = {'mode':'selected'} if has_music else {'mode':'none'}
        sp_args: dict[str, Any] = {
            'project_id': pid,
            'expected_revision': rev,
            'cues': args.get('cues', copy.deepcopy(prior.get('cues',[]))),
            'music': music_spec,
            'dry_run': bool(args.get('dry_run', False)),
        }
        sp_args['ducking'] = args.get('ducking',prior.get('ducking','legacy'))
        if prior.get('summary'):
            sp_args['summary'] = prior['summary']
        # Validate the proposed narration and music together. A failed cue
        # or a dry run must never leave a partial narration edit on disk.
        plan_result = sound_tools.save_plan(sp_args, prepared=q if changed else None)
        if isinstance(plan_result, dict) and 'revision' in plan_result:
            rev = plan_result['revision']

    out = {'revision': rev, 'changed': changed, 'sound_plan': plan_result}
    if args.get('dry_run'):
        out.update(dry_run=True,can_apply=True)
    if tighten_result is not None:
        out['tighten_narration'] = tighten_result
    return out


def _handle_audio_library(args: dict[str, Any]) -> dict[str, Any]:
    from . import media_library
    action = args['action']
    if action == 'search':
        return media_library.search({k: args[k] for k in ('query', 'kind', 'min_seconds', 'max_seconds', 'offset', 'limit') if k in args})
    if action == 'audition':
        if not args.get('project_id') or not args.get('library_id'):
            raise ValueError('audition 需要 project_id 和 library_id')
        return media_library.audition({k: args[k] for k in ('project_id', 'library_id', 'start', 'seconds') if k in args})
    if action == 'import':
        for req in ('project_id', 'expected_revision', 'library_id'):
            if req not in args:
                raise ValueError(f'import 需要 {req}')
        return media_library.use({k: args[k] for k in ('project_id', 'expected_revision', 'library_id', 'dry_run') if k in args})
    raise ValueError(f'不支持的 audio_library action: {action}')


def _handle_tool_pack(args: dict[str, Any], job_runner) -> dict[str, Any]:
    action = args['action']
    if action == 'list':
        target_pack = args.get('pack')
        items = []
        for name, (desc, tools) in PACKS.items():
            if target_pack and name != target_pack:
                continue
            items.append({'pack': name, 'description': desc, 'tool_count': len(tools), 'tools': tools})
        return {'packs': items, 'usage': '先 describe 查看参数，再用 action="call", tool_name=..., arguments={...} 执行。'}
    if action == 'describe':
        tname = args.get('tool_name')
        if not tname:
            raise ValueError('action=describe 需要 tool_name')
        entry = next((t for t in agent_api.TOOLS if t['name'] == tname), None)
        if not entry:
            raise ValueError(f'找不到扩展工具：{tname}')
        return {'tool': entry}
    if action == 'call':
        tname = args.get('tool_name')
        if not tname:
            raise ValueError('action=call 需要 tool_name')
        return agent_api.execute(tname, args.get('arguments') or {}, job_runner)
    raise ValueError(f'不支持的 tool_pack action: {action}')


def execute(name: str, args: dict[str, Any], job_runner) -> dict[str, Any]:
    _validate(name, args)
    if name == 'workbench_status':
        return _handle_status(args)
    if name == 'project_manage':
        return _handle_project_manage(args)
    if name == 'project_inspect':
        return _handle_project_inspect(args)
    if name == 'media_import':
        return _handle_media_import(args, job_runner)
    if name == 'media_inspect':
        return media_inspect.inspect(args)
    if name == 'timeline_edit':
        return _handle_timeline_edit(args)
    if name == 'overlay_edit':
        return _handle_overlay_edit(args)
    if name == 'caption_edit':
        return _handle_caption_edit(args)
    if name == 'audio_edit':
        return _handle_audio_edit(args)
    if name == 'audio_library':
        return _handle_audio_library(args)
    if name == 'render_video':
        kind = 'preview' if args['mode'] == 'preview' else 'render'
        payload: dict[str, Any] = {'kind': kind}
        for k in ('start', 'seconds', 'rebuild_bases', 'quality'):
            if k in args:
                payload[k] = args[k]
        return job_runner(args['project_id'], payload)
    if name == 'job_manage':
        action = args['action']
        if action == 'list':
            return {'jobs': core.job_list(args.get('project_id'))}
        if not args.get('job_id'):
            raise ValueError(f'job_manage action={action} 需要 job_id')
        if action == 'status':
            return agent_api.execute('job_status', {'job_id': args['job_id']}, job_runner)
        if action == 'cancel':
            return core.cancel_job(args['job_id'])
    if name == 'export_verify':
        action = args['action']
        if action == 'check':
            return delivery.check({'project_id': args['project_id'], 'export_id': args['export_id'], 'verify_file': args.get('verify_file', True)})
        if action == 'scan_start':
            return job_runner(args['project_id'], {'kind': 'export_scan', 'export_id': args['export_id']})
        if action == 'picture_start':
            return job_runner(args['project_id'],{'kind':'picture_check','source':'export','id':args['export_id']})
        if action == 'picture_read':
            from . import picture_check
            return picture_check.read(args['project_id'],'export',args['export_id'],args.get('offset',0),args.get('limit',30))
        if action == 'review_read':
            from . import review_notes
            return review_notes.for_export(args['project_id'],args['export_id'],args.get('offset',0),args.get('limit',30))
        if action == 'scan_read':
            from . import export_scan
            return export_scan.read({k: args[k] for k in ('project_id', 'export_id', 'offset', 'limit') if k in args})
        if action == 'deliver':
            if not args.get('destination'):
                raise ValueError('action=deliver 需要 destination 目录路径')
            return delivery.deliver({'project_id': args['project_id'], 'export_id': args['export_id'], 'destination': args['destination']})
    if name == 'editor_exchange':
        action = args['action']
        if action == 'formats':
            return agent_api.execute('editor_formats', {}, job_runner)
        if action == 'export':
            for req in ('project_id', 'expected_revision'):
                if req not in args:
                    raise ValueError(f'export 需要 {req}')
            return agent_api.execute('editor_handoff', {k: args[k] for k in ('project_id', 'expected_revision', 'target', 'mode', 'audio_layout') if k in args}, job_runner)
        if action == 'import':
            for req in ('project_id', 'path'):
                if req not in args:
                    raise ValueError(f'import 需要 {req}')
            return agent_api.execute('editor_import', {k: args[k] for k in ('project_id', 'path', 'captions_path', 'search_roots', 'ignore_effects', 'inspection_token', 'dry_run') if k in args}, job_runner)
    if name == 'tool_pack':
        return _handle_tool_pack(args, job_runner)
    raise ValueError(f'未实现的核心工具：{name}')
