"""Version-scoped fixture results, not a claim about each user's exported project."""
import copy

CHECKS = {
    'premiere': {
        'application': 'Premiere Pro', 'version': '25.3', 'platform': 'Windows',
        'checked_on': '2026-11-24', 'status': 'fixture_roundtrip_passed',
        'summary': 'PR 25.3 实机往返通过：3 镜头、10 秒、源入点及立体声路由。',
        'verified': ['XML 导入后素材在线', '剪点 0 / 4 / 7 秒，总长 300 帧',
                     '24 / 30 fps 源素材入点', 'PR 回导 XML，再导入工作台后左右声道独立'],
        'not_verified': ['新版分轨交接的客户端往返', 'PR 成片渲染', 'PR 内 SRT 样式', '原生效果或复杂嵌套工程'],
    },
    'jianying': {
        'application': '剪映专业版', 'version': '11.8.0.14778', 'platform': 'Windows',
        'checked_on': '2026-11-24', 'status': 'fixture_export_passed_import_encrypted',
        'summary': '剪映 11.8 实机导入并渲染通过；该版本保存后加密，不能直接回导。',
        'verified': ['明文草稿导入', '300 帧 720p30 实际成片', '3 镜头入点与中文字幕',
                     '实际成片左右声道独立、无重复叠加'],
        'not_verified': ['新版分轨交接的客户端往返', '其他剪映版本', '复杂特效或模板'],
        'import_limit': '11.8 保存后草稿已加密，只支持保存前的明文副本；成片可作为普通素材导入。',
    },
    'resolve': {
        'application': 'DaVinci Resolve', 'version': '19.0.00043', 'platform': 'Windows',
        'checked_on': '2026-11-24', 'status': 'client_startup_blocked',
        'summary': '达芬奇已完成 XML 结构回读；本机 19.0 启动退出，实机验证未完成。',
        'verified': ['交换文件自动回读'],
        'not_verified': ['达芬奇客户端导入、编辑与导出'],
        'blocker': '启动时窗口退出，日志出现设备句柄与 pre-check 错误，尚未确定根因。',
    },
    'otio': {
        'status': 'format_roundtrip_only',
        'summary': 'OTIO 已自动回读剪点、入点和素材引用；未验证所有接收软件。',
        'verified': ['交换文件自动回读'], 'not_verified': ['第三方接收软件'],
    },
}


def client_checks():
    return copy.deepcopy(CHECKS)


def client_check(target):
    return copy.deepcopy(CHECKS[target])
