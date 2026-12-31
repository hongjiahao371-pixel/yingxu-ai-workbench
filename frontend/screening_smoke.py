"""Exercise the built review UI with local 0.39 and 0.42–0.47 fixtures only."""
from pathlib import Path
import sys

from aesthetics_smoke import offline_report


def run(folder):
    with offline_report(folder) as (page, open_report, report, *_):
        camera = dict(kind='camera', box=[0, .25, .25, .75], score=.9654)
        bowl = dict(kind='bowl', box=[.5, .5, 1, 1], score=.92)
        match = dict(frame=0, text='开场与口播相符', confidence=.9685, status='match',
                     objects=[camera], temporal='', spatial='摄像头位于左侧')
        conflict = dict(frame=29, text='动作与口播冲突', confidence=.9, status='conflict',
                        objects=[camera, bowl], temporal='', spatial='图注与右下角的水碗重叠')
        uncertain = dict(frame=6, text='画面遮挡', confidence=.342, status='uncertain',
                         objects=[], temporal='结合相邻帧暂缓判定', spatial='')
        good = dict(samples=1, matched=1, conflicts=0, uncertain=0, summary='开场拍到完整动作',
                    observations=[match], temporal=dict(summary='单帧，未确认连续动作', runs=[], rescued=0),
                    spatial=dict(summary='摄像头可见', hits=1, conflicts=0, unknown=0))
        runs = [dict(start=0, end=24, subject='靠近水碗', count=2, confirmed=True),
                dict(start=25, end=30, subject='抬头', count=1, confirmed=False)]
        mixed = dict(samples=3, matched=1, conflicts=1, uncertain=1, summary='有动作需要回看',
                     observations=[match, uncertain, conflict],
                     temporal=dict(summary='前后动作一致', runs=runs, rescued=1),
                     spatial=dict(summary='检查水碗与文字的相对位置', hits=2, conflicts=1, unknown=1))
        clean = dict(hash=report['video'], penalty=0, blocked=False, flags=[], content=good)
        draft = dict(clean, hash='a' * 64, name='初剪', relevance=88, score=88)
        edit = dict(clean, hash='b' * 64, name='复审', relevance=92, score=84, penalty=8, blocked=True,
                    content=mixed, flags=[dict(frame=18, text='副镜头打断动作')])
        data = dict(stage='已复核', winner='初剪', reasons=['初剪保留了完整动作'],
                    candidates=[draft, edit], final=clean)
        first, second, third = report['sections']
        action = dict(text='靠近饮水机，低头喝水', start=1, end=21, draft='已确认', revision='待核对', final='已确认')
        review = dict(preferred='初剪', applied=True, summary='初剪中可连续看到低头的动作', items=[action])
        first['screening'] = dict(data, guard=['复审删掉了关键动作'], action_review=review,
                                  candidates=[dict(edit, score=88), draft])
        first['linkage'] = [dict(kind='图注', action='move', frame=0, text='图注提前到操作起点')]
        second['linkage'] = [dict(kind='声音', action='remove', frame=29, text='撤下多余的提示音'),
                             dict(kind='图注', action='review', frame=6, text='建议核对说明位置')]
        second['screening'] = dict(data, winner='复审', reasons=['操作步骤与口播更吻合'],
            action_review=dict(review, applied=False, items=[
                dict(action, final='待核对'), dict(action, text='抬头', start=21, end=30, final='证据不足')]),
            candidates=[draft, dict(edit, blocked=False, penalty=1.5, score=90.5, flags=[])],
            final=dict(clean, penalty=2.5, content=mixed, flags=[dict(frame=0, text='确认开头的动作'),
                                                dict(frame=29, text='检查转场前的画面')]))
        third['screening'] = dict(data, stage='待渲染', final=None, reasons=['等待渲染两份候选成片'],
                                  candidates=[dict(draft, hash=None), dict(edit, hash=None)])
        report['engine'] = '0.39'
        first['editorial39'] = dict(summary='首个关键动作完整', items=[
            dict(frame=6, kind='动作取舍', action='keep', text='保留低头动作')])
        second['editorial39'] = dict(summary='需核对实际校准操作', items=[
            dict(frame=0, kind='素材复用', action='apply', text='调整为未使用的素材区间'),
            dict(frame=29, kind='实拍证据', action='review', text='当前为举例画面，缺少操作实录')])
        open_report()
        ui = page.locator('.rr-craft')
        cards = ui.locator('.rr-section')
        ui.get_by_text('采用初剪', exact=True).wait_for()
        assert ui.locator('[aria-pressed=true]').inner_text().startswith('成片择优')
        assert cards.count() == 3
        assert cards.nth(1).get_by_text('操作步骤与口播更吻合').is_visible()
        assert '90.5' in cards.nth(1).locator('.rr-screen-table').inner_text()
        assert '2.5' in cards.nth(1).locator('.rr-screen-final').inner_text()
        assert '已渲染' not in cards.nth(2).inner_text()
        assert '84' not in cards.nth(2).locator('.rr-screen-table').inner_text()
        assert not cards.nth(2).locator('button').count()
        assert not cards.nth(2).locator('.rr-recognition').count()
        assert cards.first.locator('.rr-guard li').all_text_contents() == ['复审删掉了关键动作']
        panel = cards.first.locator('.rr-action-comparison')
        assert panel.locator('.rr-tie').is_visible()
        assert panel.locator('.rr-basis').inner_text() == '按动作证据采用初剪'
        assert panel.locator('thead .rr-changed').inner_text() == '初剪'
        assert panel.locator('tbody td').all_text_contents() == ['已确认', '待核对', '已确认']
        assert panel.locator('tbody button').inner_text() == '段内 1–20 帧'
        assert panel.locator('.rr-action-summary').inner_text() == review['summary']
        panel2 = cards.nth(1).locator('.rr-action-comparison')
        assert not panel2.locator('.rr-tie').count()
        assert panel2.locator('.rr-basis').inner_text() == '动作倾向初剪，未据此选稿'
        assert panel2.locator('thead .rr-changed').inner_text() == '复审'
        assert panel2.locator('tbody td:last-child').all_text_contents() == ['待核对', '证据不足']
        assert not cards.nth(2).locator('.rr-action-comparison').count()
        assert '96.85%' in cards.first.locator('> .rr-recognition').inner_text()
        assert '图注 · 调整' in cards.first.locator('.rr-linkage').inner_text()
        comparison = cards.first.locator('.rr-candidate-content')
        comparison.locator('> summary').click()
        assert '90%' in comparison.inner_text()
        assert comparison.locator('.rr-map').count() == 3
        assert comparison.locator('.rr-run').count() == 2
        assert not comparison.locator('button').count()
        assert '1 / 3' in cards.first.locator('.rr-screen-table').inner_text()
        observation = cards.nth(1).locator('> .rr-recognition')
        assert '冲突 1' in observation.inner_text() and '存疑 1' in observation.inner_text()
        assert observation.locator('> .rr-observation p').inner_text() == '动作与口播冲突'
        assert '暂缓判定 1 个低置信度样本' in observation.locator('.rr-rescue').inner_text()
        assert '图注冲突 1 帧' in observation.locator('.rr-spatial').inner_text()
        assert '已定位 2 帧' in observation.locator('.rr-spatial').inner_text()
        assert '未知 1 帧' in observation.locator('.rr-spatial').inner_text()
        assert '段内 0–23 帧' in observation.locator('.rr-run').first.inner_text()
        assert '待确认' in observation.locator('.rr-run').last.inner_text()
        assert not cards.first.locator('> .rr-recognition .rr-rescue').count()
        assert '图注与右下角的水碗重叠' in observation.locator('> .rr-observation').inner_text()
        boxes = observation.locator('> .rr-observation .rr-map rect')
        assert boxes.evaluate_all("""els=>els.map(e=>[e.dataset.object,...['x','y','width','height']
            .map(k=>Number(e.getAttribute(k)))])""") == [['camera', 0, 22.5, 40, 45], ['bowl', 80, 45, 80, 45]]
        assert observation.locator('> .rr-observation figcaption span').all_text_contents() == [
            '摄像头 96.54%', '饮水机 / 水碗 92%']
        observation.locator('summary').click()
        assert '34.2%' in observation.inner_text()
        assert '结合相邻帧暂缓判定' in observation.inner_text()
        assert observation.locator('.rr-map').count() == 2
        tracking = cards.nth(1).locator('.rr-linkage')
        assert '图注 · 建议复核' in tracking.inner_text()
        tracking.locator('summary').click()
        assert '声音 · 撤下' in tracking.inner_text()

        def seek(button, frame, last=None):
            button.click()
            page.wait_for_function("""()=>{const v=document.querySelector('dialog video');
                return v?.readyState>=2 && !v.seeking}""")
            position = page.locator('dialog video').evaluate('v=>v.currentTime')
            assert int(position * 30) == frame, (position, frame)
            if last is not None:
                page.get_by_text('播放动作区间', exact=True).click()
                page.wait_for_function("""last=>{const v=document.querySelector('dialog video');
                    return v.paused && !v.seeking && Math.floor(v.currentTime*30)===last}""", arg=last)
            page.get_by_label('关闭回看').click()
            page.locator('dialog.rr-preview').wait_for(state='detached')

        basis = cards.nth(1).locator('.rr-editorial')
        assert basis.locator('.rr-editorial-summary').inner_text() == '需核对实际校准操作'
        assert '实拍证据 · 建议复核' in basis.inner_text()
        basis.locator('summary').click()
        assert '素材复用 · 已调整' in basis.inner_text()
        seek(basis.locator('button').first, 59)
        seek(basis.locator('button').last, 30)
        seek(cards.first.locator('.rr-editorial button'), 6)
        seek(cards.first.locator('.rr-linkage button'), 0)
        seek(panel.locator('button'), 1, 20)
        seek(panel2.locator('button').last, 51, 59)
        seek(observation.locator('.rr-observation button').first, 59)
        seek(observation.locator('.rr-run button').first, 30, 53)
        seek(observation.locator('.rr-run button').last, 55, 59)
        seek(tracking.locator('button').first, 36)
        seek(tracking.locator('button').last, 59)
        cards.first.locator('.rr-screen-proof summary').click()
        assert cards.first.get_by_text('段内帧 18 · 副镜头打断动作').is_visible()
        assert not cards.first.locator('.rr-screen-proof button, .rr-notes li').count()
        for width in (1400, 840):
            page.set_viewport_size(dict(width=width, height=900))
            assert ui.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
            if '--capture' in sys.argv:
                capture = Path(__file__).resolve().parent / 'node_modules' / '.vite-temp'
                capture.mkdir(parents=True, exist_ok=True)
                ui.screenshot(path=capture / f'screening-{width}.png')
        ui.get_by_label('仅看待核对段落').check()
        assert cards.count() == 2
        assert '02' in cards.first.locator('h3').inner_text()
        assert ui.locator('.rr-notes button').count() == 2
        for i, frame in enumerate((30, 59)):
            seek(ui.locator('.rr-notes button').nth(i), frame)
        ui.get_by_label('仅看待核对段落').uncheck()
        ui.get_by_text('审美与取舍', exact=False).click()
        assert ui.get_by_text('保留初剪', exact=True).is_visible()

        mixed_choice = dict(picture='初剪', labels='组合', sound='复审', changed=True,
                            reason='保留低头动作，合并操作图注，提示音跟随按键。')
        first['screening']['local43'] = mixed_choice
        second['screening']['local43'] = dict(picture='复审', labels='复审', sound='复审', changed=False,
                                              reason='复审已完整呈现操作。')
        third['screening']['local43'] = mixed_choice
        crossing = dict(summary='第 1、2 段交界重用 12 帧', decision='保留初剪，让低头动作只出现一次',
                        before=12, after=0, protected=True, flags=['复审会重复低头动作', '复审删掉了关键动作'])
        first['screening']['continuity44'] = crossing
        second['screening']['continuity44'] = dict(crossing, decision='采用复审，接着展示操作步骤',
                                                   protected=False, flags=[])
        third['screening']['continuity44'] = crossing
        report['engine'] = '0.43'
        page.get_by_text('重新复核', exact=True).click()
        local = cards.first.locator('.rr-local43')
        local.get_by_text('局部择优', exact=True).wait_for()
        assert cards.first.locator('.rr-screen-decision strong').inner_text() == '画面采用初剪'
        assert local.locator('dt').all_text_contents() == ['画面', '图注', '声音']
        assert local.locator('dd').all_text_contents() == ['初剪', '两稿组合', '复审']
        assert local.locator('p').inner_text() == mixed_choice['reason']
        assert cards.nth(1).locator('.rr-local43 dd').all_text_contents() == ['复审'] * 3
        assert not cards.nth(2).locator('.rr-local43').count()
        assert not ui.locator('.rr-continuity44, .rr-continuity44-count').count()
        for width in (1400, 840):
            page.set_viewport_size(dict(width=width, height=900))
            assert local.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
            if '--capture' in sys.argv:
                local.screenshot(path=capture / f'local43-{width}.png')
        report['engine'] = '0.44'
        page.get_by_text('重新复核', exact=True).click()
        totals = ui.locator('.rr-continuity44-count')
        totals.wait_for()
        assert totals.locator('span').all_text_contents() == ['原首选组合 12 帧', '→ 最终采用 0 帧']
        assert ui.locator('.rr-continuity44').count() == 2
        crossing_panel = cards.first.locator('.rr-continuity44')
        assert crossing_panel.locator('.rr-continuity44-summary').inner_text() == crossing['summary']
        assert crossing_panel.locator('.rr-continuity44-decision').inner_text() == crossing['decision']
        assert crossing_panel.locator('.dr-warning').inner_text() == '防退步 · 已拦截'
        crossing_panel.locator('summary').click()
        assert crossing_panel.locator('li').all_text_contents() == [crossing['flags'][0]]
        assert not cards.nth(1).locator('.rr-continuity44 .dr-warning, .rr-continuity44-flags').count()
        assert not cards.nth(2).locator('.rr-continuity44').count()
        assert cards.first.locator('.rr-description').all_text_contents() == data['reasons']
        assert cards.first.locator('.rr-guard li').all_text_contents() == ['复审删掉了关键动作']
        assert local.locator('dd').all_text_contents() == ['初剪', '两稿组合', '复审']
        assert ui.locator('[aria-pressed=true] span').inner_text() == '2'
        for width in (1400, 840):
            page.set_viewport_size(dict(width=width, height=900))
            for area in (totals, crossing_panel, ui):
                assert area.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
            if '--capture' in sys.argv:
                crossing_panel.screenshot(path=capture / f'continuity44-{width}.png')
        second['screening']['continuity44']['after'] = 3
        page.get_by_text('重新复核', exact=True).click()
        ui.get_by_text('各段记录的全片重用帧数不一致，请核对报告。').wait_for()
        assert not totals.count()
        report['engine'] = '0.42'
        page.get_by_text('重新复核', exact=True).click()
        ui.get_by_text('采用初剪', exact=True).wait_for()
        assert not ui.locator('.rr-local43').count()
        report['engine'] = '0.44'
        first['screening'] = dict(data, local43=mixed_choice, continuity44=crossing,
                                  candidates=[dict(draft, hash='missing'), dict(edit, hash=None)])
        second['screening']['final']['hash'] = 'c' * 64
        page.get_by_text('重新复核', exact=True).click()
        ui.get_by_text('择优记录不完整', exact=True).wait_for()
        assert '已渲染' not in cards.first.inner_text()
        assert not cards.nth(1).locator('button').count()
        assert '无法回看' in cards.nth(1).inner_text()
        assert not ui.locator('.rr-editorial').count()
        assert not ui.locator('.rr-local43').count()
        assert not ui.locator('.rr-continuity44, .rr-continuity44-count').count()
        first['screening'] = dict(data, stage='待合成', final=None, action_review=dict(review, items=[dict(action, final='')]))
        second['screening'] = dict(data, winner='复审', action_review=dict(review, preferred='', applied=False, summary='',
                                                       items=[dict(action, revision='已确认')]))
        page.get_by_text('重新复核', exact=True).click()
        panel.get_by_text('待合成', exact=True).wait_for()
        assert not panel.locator('button').count()
        assert panel2.get_by_text('动作证据未区分两稿', exact=True).is_visible()
        empty = dict(samples=0, matched=0, conflicts=0, uncertain=0, observations=[], summary='已验证')
        first['screening'] = dict(data, final=dict(clean, content=empty))
        second['screening'] = dict(data, final={k: v for k, v in clean.items() if k != 'content'})
        page.get_by_text('重新复核', exact=True).click()
        cards.first.get_by_text('无样本，需人工核对').wait_for()
        assert '已验证' not in cards.first.inner_text()
        assert not cards.first.locator('> .rr-recognition button').count()
        assert '无识别记录' in cards.nth(1).locator('> .rr-recognition').inner_text()
        report['engine'] = '0.46'
        first['quality46'] = dict(
            binding=[dict(frame=1, state='supported', text='「按下开关」双手与开关同框', label='按下开关'),
                     dict(frame=8, state='unknown', text='未拍到动作结尾', label='指示灯亮起')],
            allocation=[dict(frame=6, action='apply', text='用后段未使用的区间，保留下一段撤手动作'),
                        dict(frame=7, kind='语义绑定', action='move', text='调整时段'),
                        dict(frame=9, kind='语义绑定', action='remove', text='撤下可选图注')],
            decision='沿用已确认的开场动作', baseline='原剪辑保留两处操作', risks=['确认提示灯的位置'],
            blocked=True)
        second['quality46'] = dict(decision='原稿没有退步')
        third['quality46'] = dict(decision='待渲染，隐藏')
        first['screening'] = dict(stage='已复核', winner='单稿', candidates=[dict(name='单稿')], final=clean)
        second['screening'] = data
        page.get_by_text('重新复核', exact=True).click()
        qa = cards.first.locator('.rr-quality46')
        qa.wait_for()
        assert cards.first.get_by_text('已复核单稿', exact=True).is_visible()
        assert '择优记录不完整' not in cards.first.inner_text()
        assert not cards.first.locator('.rr-screen-table').count()
        assert ui.locator('.rr-quality46').count() == 2
        assert qa.locator('.rr-binding46-item').count() == 2
        assert qa.get_by_text('按下开关', exact=True).is_visible()
        assert qa.inner_text().count('按下开关') == 1
        assert qa.get_by_text('确认提示灯的位置', exact=True).is_visible()
        assert qa.locator('.dr-warning').inner_text() == '防退步 · 已拦截'
        assert not qa.locator('button').count()
        qa.locator('.rr-allocation46 summary').click()
        assert '撤手动作' in qa.inner_text()
        assert qa.locator('.rr-allocation46-item').count() == 3
        assert '语义绑定 · 调整' in qa.inner_text() and '语义绑定 · 撤下' in qa.inner_text()
        for width in (1400, 840):
            page.set_viewport_size(dict(width=width, height=900))
            for area in (qa, ui):
                assert area.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
            if '--capture' in sys.argv:
                qa.screenshot(path=capture / f'quality46-{width}.png')
        first['screening']['final'] = dict(clean, hash='b' * 64)
        page.get_by_text('重新复核', exact=True).click()
        qa.wait_for(state='detached')
        first['minimax47'] = dict(summary='保留原剪点', items=[
            dict(kind='opening', action='apply', frame=0, text='首句改用回头，第二句保持抱猫画面'),
            dict(kind='prompt', action='review', text='请确认样本来源')])
        second['minimax47'] = dict(items=[
            dict(kind='leader', action='keep', frame=29, text='水面范围已有实拍定位，保留引线')])
        first['screening']['final'] = clean
        page.get_by_text('重新复核', exact=True).click()
        qa.wait_for()
        assert not ui.locator('.rr-minimax47, .rr-mini-count').count()
        report['engine'] = '0.47'
        page.get_by_text('重新复核', exact=True).click()
        mini = cards.first.locator('.rr-minimax47')
        mini.wait_for()
        assert '0.47 · 成片复核' in qa.inner_text()
        assert ui.locator('.rr-minimax47').count() == 2
        assert '开场选镜 · 已调整' in mini.inner_text()
        assert '请确认样本来源' in mini.inner_text()
        assert '待核对 1 项' in ui.locator('.rr-mini-count').inner_text()
        assert mini.locator('button').count() == 1
        seek(mini.locator('button'), 0)
        leader = cards.nth(1).locator('.rr-minimax47')
        assert '图注引线 · 保留' in leader.inner_text()
        seek(leader.locator('button'), 59)
        for width in (1400, 840):
            page.set_viewport_size(dict(width=width, height=900))
            for area in (mini, leader, ui):
                assert area.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
            if '--capture' in sys.argv:
                mini.screenshot(path=capture / f'minimax47-{width}.png')
        first['screening']['final'] = dict(clean, hash='b' * 64)
        page.get_by_text('重新复核', exact=True).click()
        mini.wait_for(state='detached')
        assert ui.locator('.rr-minimax47').count() == 1
        assert '已调整' not in ui.locator('.rr-mini-count').inner_text()
        for section in report['sections']:
            section.pop('screening')
        page.get_by_text('重新复核', exact=True).click()
        ui.get_by_text('保留初剪', exact=True).wait_for()
        assert not ui.locator('.rr-screen-table').count()
    print('Screening UI OK: 0.47 MiniMax review and verified playback, 0.46 single and paired evidence, 0.44 continuity and full-film reuse, 0.43 local choices, editorial choices, action tie-break, held preference, pre-composition, 1-20/51-59/30-53/55-59, object maps, deferred judgement, recognition, guard, '
          'linkage, waiting, 0/30/36/59 frame seeks, unmatched export, legacy review')


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from backend.scratch61 import qa
    with qa('ui-screening') as directory:
        run(Path(directory))
