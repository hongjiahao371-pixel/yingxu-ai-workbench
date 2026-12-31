"""Progressive schema loading; discovery never expands the executor's authority."""
import json

MODE = 'progressive-v1'
CORE = set('agent_capabilities project_handoff project_read agent_history_read workflow_read quality_check progress_read progress_record diagnostic_read diagnostic_update content_audit captions_refine run_job render_engine_status inspect_frame delivery_check export_scan_read'.split())
GROUPS = {
    'narration': ('口播选段、重录修复、字幕时间与语义分句', 'narration_read narration_plan narration_patch narration_audition captions_rebuild_take caption_segment_read caption_segment_apply finishing_reorder finishing_reconform'),
    'picture': ('原片操作定位、镜头编排、替换和时长', 'source_read source_inspect source_record shot_candidate_read shot_candidate_inspect shot_candidate_record timeline_read project_edit storyboard_read storyboard_assign storyboard_apply storyboard_retime shot_replace_range finishing_retime'),
    'sound': ('BGM、音效、试听与音源库', 'sound_read sound_plan sound_audition listening_align sound_library_search sound_library_audition sound_library_use'),
    'finishing': ('精剪准备、释放、标识和调色', 'production_read production_preflight production_release production_edit'),
    'graphics': ('多轨精修、图形和标识', 'layer_inspect layer_propose visual_read visual_edit visual_check graphic_catalog graphic_preview graphic_create'),
    'style': ('风格、参考片与制作配方', 'style_pack_list style_pack_apply reference_read production_recipe_list production_recipe_read production_recipe_verify'),
    'review': ('连续镜头画面理解、批注、版本差异与验收案例', 'director_plan director_inspect director_review director_preview director_repair editorial_screen reviewed_repair_plan reviewed_layer_apply sequence_read sequence_inspect sequence_record review_context review_update revision_diff evaluation_check'),
    'transfer': ('PR、达芬奇、剪映交接与工程打包', 'editor_formats editor_handoff project_package deliver_export'),
}
INSTRUCTION = ('\n工具说明按需加载，以减少每轮输入。常用检查与字幕修正已提供；其他工具先调用 '
    'agent_capabilities(tool_groups=[组名])，下一轮即可使用该组完整参数，不需要向用户申请。组：' +
    '；'.join(k+'='+v[0] for k,v in GROUPS.items()) +
    '。加载只在当前 scope 和用户授权内生效，不扩大权限。未加载不代表工具不存在。')


def group_names(args):
    groups = args.get('tool_groups', [])
    if not isinstance(groups, list) or len(groups) > len(GROUPS) or any(not isinstance(g, str) or g not in GROUPS for g in groups):
        raise ValueError('tool_groups 必须是已提供的工具组名称列表')
    return list(dict.fromkeys(groups))


def catalog(allowed):
    return [{'group': group, 'description': description,
             'tools': [name for name in names.split() if name in allowed]}
            for group, (description, names) in GROUPS.items()
            if any(name in allowed for name in names.split())]


def activate(run, args):
    requested = group_names(args)
    run['toolbox_groups'] = list(dict.fromkeys(run.get('toolbox_groups', []) + requested))
    return {'loaded_tool_groups': run['toolbox_groups'], 'effective_scope': run['scope'],
            'note': '仅加载当前任务权限内的完整工具参数；不修改工程或请求模型。'}


def definitions(run):
    from .agent_runner import tool_defs
    allowed = tool_defs(run['scope'], run.get('delivery_directory', ''))
    if run.get('toolbox_mode') != MODE:
        return allowed  # Old persisted runs keep their contract until explicitly resumed.
    names = set(CORE)
    for group in run.get('toolbox_groups', []):
        if group in GROUPS:
            names.update(GROUPS[group][1].split())
    # Keep actually called tools available across checkpoints/resumes. This does
    # not authorize a name outside tool_defs and does not replay the operation.
    names.update(run.get('toolbox_used', []))
    return [tool for tool in allowed if tool['function']['name'] in names]


def metrics(run, definitions):
    from .agent_runner import tool_defs
    full = tool_defs(run['scope'], run.get('delivery_directory', ''))
    size = lambda value: len(json.dumps(value, ensure_ascii=False, separators=(',', ':')))
    return {'mode': run.get('toolbox_mode', 'full'), 'declared_tools': len(definitions),
            'allowed_tools': len(full), 'schema_chars': size(definitions), 'full_schema_chars': size(full),
            'scope': '本地工具声明字符数，不是服务商 token 数、计费额或总输入大小。'}
