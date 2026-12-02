"""Machine-readable entry points derived from the actual executor tool sets."""
from . import runtime

def read(args):
    from . import agent_api,agent_runner
    from . import agent_toolbox
    scopes=[args['scope']] if args.get('scope') else ['inspect','labels','color','audio','full']
    if 'tool_groups' in args:
        groups=agent_toolbox.group_names(args)
        allowed={t['function']['name'] for scope in scopes for t in agent_runner.tool_defs(scope)}
        return {'version':runtime.VERSION, 'tool_groups':agent_toolbox.catalog(allowed),
                'requested_groups':groups,
                'scope':'内置 Agent 只加载实际启动范围内的工具。外部宿主仍用 tools/list 取得完整参数；此查询不授予权限。'}
    return {'version':runtime.VERSION,'mcp_tools':[t['name'] for t in agent_api.TOOLS],
        'internal_scopes':{s:[t['function']['name'] for t in agent_runner.tool_defs(s)] for s in scopes},
        'conditional_tools':{'deliver_export':'需要用户在本次任务指定交付目录；此处不预先授予目录权限'},
        'workflows':{
            'editorial_recovery':['review 组的 editorial_screen 从当前剪后音轨和画面索引筛查候选','用户已指定可复用的历史定剪时，reviewed_repair_plan 核对原音和已导出版本','按返回 operations 修改口播并重新编译，必要时先恢复修订组的字幕，再 finishing_reconform','reviewed_layer_apply 指定字幕及镜头，预检后保存，导出完整成片并逐项复核'],
            'caption_segmentation':['加载narration组，caption_segment_read分页查找长句及拆词候选','caption_segment_read(take_ids=[最多8段])取得原显示文字、真实字音边界及evidence_id；无可靠时间须保留待核对','根据语义选择按顺序的cut_ids，本地suggested仅为长度/停顿提示；不可照抄作为语义判断','caption_segment_apply(expected_revision,takes,dry_run=true)检查，再dry_run=false保存；不接受新文字或猜测时刻','重读当前字幕并实际渲染；文字、音轨、镜头保持不变不代表完整听审或整片质量通过'],
            'source_search':['加载picture工具组，source_read查询已观察的实际页面/控件','source_inspect(asset_id,start,end,target,question,crop)分段查看原片，手机小字先裁切放大','内置Agent允许视觉时自动记录；外部Agent查看真实图片后source_record，每帧编号各一条','source_read(status=present)获取候选源时间；按refine入口加密检查附近，确认连续时长和边界','production_release后shot_candidate_inspect绑定目的镜头、实际ASR和精确源区间，检查入出点/风险帧与前后画面；外部Agent须shot_candidate_record','shot_candidate_read读取suitable检查，packet_id传给shot_replace_range的candidate_packet_id；先dry_run再保存，之后实际渲染复查','无候选不等于没有拍；未检查区间继续查，确实无法确认就保留缺镜记录，不能用描述或字幕冒充演示'],
            'sequence_review':['当前版本完整 render','sequence_read(section=unreviewed) 取得未审镜头','sequence_inspect(scene_ids=[1–4个实际编号]) 查看每镜头前中后三帧及前一镜头末帧、局部ASR与上下文','内置Agent允许视觉时自动记录；外部Agent看图后sequence_record，不把提取记录冒充理解','sequence_read(section=reviews) 核对不匹配/不确定，保留声音时钟修订画面，再完整导出重审','覆盖完成不等于质量通过，缺实际演示、未知产品及听审仍需如实报告'],
            'diagnostics':['diagnostic_read(status=actionable) 读取当前候选与依据','diagnostic_update 逐项登记 needs_fix / deferred / not_an_error 及具体理由','确认问题使用实际编辑工具返修，再重跑原音/内容/成片检查；不允许手写 fixed','新导出或依据变化重新判断；待复核仍是未解决，不冒充验收通过'],
            'repair_finished':['记录当前实际精剪版本号','narration_source_verify 获取原音字音与低电平区间','production_release；narration_patch修订并narration_compile','finishing_reconform显式修订组选段、先dry_run再保存','narration_verify与整篇文稿核对，修订组字幕重新确认','逐镜头核对新增句子的产品语义、production_prepare、完整导出复查'],
            'spoken_repair':['narration_verify','narration_read(section=verification_takes)按优先级找同段线索','narration_read(section=verification_takes,take_id=...)对照显示字幕、实际ASR字音与文稿候选','疑似原音问题先narration_source_verify；复核窗口可能包含保留范围外的重录，先核对实际边界','字幕文字错用captions_refine；时间错位用captions_rebuild_take显式字音分组','实际重录须改原音选段并重新编译；不能用字幕修正代替','重新narration_verify与实际局部导出，记录未解决项'],
            'reorder_finished':['保存修订前版本号','production_release','narration_patch(move_take,reset_timeline=true)','narration_compile','finishing_reorder(dry_run=true/false)','captions_refine/content_audit/实际局部预览','production_prepare 后完整导出并复查'],
            'content':['narration_patch 选段后 content_audit(basis=draft)','核对文稿行与 take_context 再 move_take/set_take_text','编排后 content_audit(basis=timeline)','inspect_frame 核对素材描述冲突后返修，不自动换镜头'],
            'environment':['render_engine_status','按实际返回补齐 FFmpeg、字体或滤镜；auto 可回退 CPU'],
            'resume':['workbench_status','project_handoff','project_read(section=editing_rules)','timeline_read'],
            'style':['style_pack_list','style_pack_apply(dry_run=true)','style_pack_apply(dry_run=false)','run_job(kind=timeline_preview)','revision_diff'],
            'review':['workflow_read','review_context','inspect_frame','visual_edit / production_edit','run_job(kind=timeline_preview)','revision_diff'],
            'transfer':['editor_formats 查询格式与限制及 client_checks 的实机版本验证范围；不能把短片验证当成本项目验收','editor_handoff(target=premiere/resolve/jianying/otio, mode=source/finished, audio_layout=mix/stems/original)；分轨不含母带处理，参考混音不叠加播放','job_status 等待 done，读取报告与目录','剪映 11.8 保存后会加密，交接时保留原始明文副本；加密工程不直接回导','editor_import(dry_run=true) 检查外部工程','editor_import(dry_run=false, inspection_token=本次凭据) 创建独立副本；job_status 到 done 后再切换新项目','映序工程整体迁移仍使用 project_package / project_import_package'],
            'evaluation':['用户先在界面确认目标并创建试验副本','在副本完成编辑与实际导出','evaluation_check']},
        'rules':[
            'MCP 暴露通用工具；外部宿主负责遵守用户授权和所选范围，工程层仍检查版本、来源、锁定与人工保护。',
            '内置 Agent 只能操作当前工程；范围以启动时 scope 为准，不会因查询其他 scope 而扩大。',
            '标识、调色、声音风格分别限 labels、color、sound；声音总增益作用于全片，试听轨不改变。',
            '风格应用需源时间线；精剪标识/调色局部返修用 production_edit，不能释放精剪绕过范围限制。',
            '内置 Agent 等待打包与交接任务完成；外部 MCP 获得 job_id 后须查询到 done，再使用结果。',
            '验收基准由用户确认，内置 Agent 不能自行创建、替换基准或转去别的试验工程。',
            '实际预览和文件检查不代替画面审阅、耳听与用户认可；不要用完成消息代替工具回执。']}
