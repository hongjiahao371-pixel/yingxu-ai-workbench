"""Optional offline smoke test for the built director UI (Playwright, Edge, FFmpeg)."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
import subprocess
import sys
import json

from playwright.sync_api import sync_playwright


def review():
    clear = dict(score=100, penalties={}, notes=[], novelty=dict(frames=0, pairs=[]))
    marked = dict(score=91.5, penalties={'近似构图': 8.5}, notes=[dict(frame=24, text='确认第二次出现的构图')],
                  novelty=dict(frames=12, pairs=[dict(shot=1, prior_section=0, prior_shot=0, frames=12, similarity=.962)]))
    plan = dict(name='按句对齐', score=88, reason='动作完整', selected=True,
                plan=dict(shots=[['a', 0, 12], ['b', 0, 18]]))
    common = dict(frames=30, shots=2, labels=0, coverage=0, issues=[], changes=[],
                  narrative=dict(summary='采用按句对齐', flags=[], choices=[plan]))
    return dict(revision=1, verified=True, video='render', scope='', summary=dict(warnings=0, errors=0, changes=0),
                sections=[
                    dict(common, name='开场', start_frame=0, aesthetics=dict(
                        decision='保留初剪', reasons=['初剪动作更完整'], previous=clear, chosen=clear, candidates=2,
                        proposed=dict(score=89, penalties={'动作完整': 11}, notes=[dict(frame=12, text='提案中动作被截断')]))),
                    dict(common, name='演示', start_frame=30, aesthetics=dict(
                        decision='采用修订', reasons=['减轻重复感'], previous=dict(score=81, penalties={'近似构图': 19}),
                        proposed=marked, chosen=marked, candidates=3)),
                    dict(common, name='收尾', start_frame=60, aesthetics=dict(
                        decision='首轮选优', reasons=[], previous=None, proposed=clear, chosen=clear, candidates=1)),
                ])


@contextmanager
def offline_report(folder):
    web = Path(__file__).resolve().parents[1] / 'web'
    report = review()
    video = folder / 'sample.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                    'testsrc2=size=320x180:duration=3:rate=30', '-an', '-c:v', 'libx264',
                    '-movflags', '+faststart', str(video)], check=True)
    movie = video.read_bytes()
    report['video'] = sha256(movie).hexdigest()
    project = dict(id='demo', name='审美复核测试', fps=30, revision=1, scenes=[], assets=[], captions=[],
                   exports=[dict(id='preview', revision=1, duration=3, sha256=report['video'])])
    payload = {'/api/bootstrap': dict(projects=[dict(id='demo', name=project['name'])]),
               '/api/projects/demo': dict(project=project, events=[]),
               '/api/projects/demo/revision-review': report}

    def serve(route):
        loc = urlsplit(route.request.url)
        if loc.hostname != '127.0.0.1':
            return route.abort()
        if loc.path in payload:
            return route.fulfill(json=payload[loc.path])
        if loc.path == '/api/projects/demo/exports/preview':
            # Chromium needs byte-range support to seek inside an MP4.
            headers = {'Accept-Ranges': 'bytes'}
            request = route.request.headers.get('range')
            if request:
                start, end = request.removeprefix('bytes=').split('-')
                lo, hi = int(start), min(int(end) + 1 if end else len(movie), len(movie))
                headers['Content-Range'] = f'bytes {lo}-{hi - 1}/{len(movie)}'
                return route.fulfill(status=206, headers=headers, body=movie[lo:hi], content_type='video/mp4')
            return route.fulfill(headers=headers, body=movie, content_type='video/mp4')
        if loc.path == '/':
            return route.fulfill(path=web / 'index.html')
        if loc.path.startswith('/assets/'):
            return route.fulfill(path=web / 'assets' / Path(loc.path).name)
        return route.abort()

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, channel='msedge',
                                     args=['--disable-background-networking', '--no-first-run'])
        page = browser.new_page(viewport=dict(width=1400, height=900))
        page.set_default_timeout(9000)
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.route('**/*', serve)
        def open_report():
            page.goto('http://127.0.0.1/')
            page.locator('.breadcrumb strong', has_text=project['name']).wait_for()
            page.locator('nav button[aria-label="导演审片"]').click()
            page.locator('.rr>summary').click()
            page.get_by_text('开始复核', exact=True).click()

        try:
            yield page, open_report, report, payload, project, web
            assert not errors, errors
        finally:
            browser.close()


def run(folder):
    with offline_report(folder) as (page, open_report, report, payload, project, web):
        open_report()
        report_view = page.locator('.rr-craft')
        report_view.get_by_text('保留初剪', exact=True).wait_for()
        assert report_view.locator('.rr-section').count() == 3
        report_view.get_by_text('提案的疑点记录', exact=True).click()
        assert report_view.get_by_text('段内帧 12 · 提案中动作被截断').is_visible()
        assert report_view.locator('.rr-score-detail button').count() == 0
        report_view.locator('.rr-section').nth(1).get_by_text('各项扣分').click()
        assert report_view.get_by_text('近似构图', exact=True).last.is_visible()
        for width in (1400, 840):
            page.set_viewport_size(dict(width=width, height=860))
            assert report_view.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
            if '--capture' in sys.argv:
                capture = Path(__file__).resolve().parent / 'node_modules' / '.vite-temp'
                capture.mkdir(parents=True, exist_ok=True)
                report_view.screenshot(path=capture / f'aesthetics-{width}.png')
        report_view.get_by_label('仅看待核对段落').check()
        assert report_view.locator('.rr-section').count() == 1
        for selector, frame in [('.rr-notes button', 54), ('.rr-jumps button:first-child', 42),
                                ('.rr-jumps button:nth-child(2)', 0)]:
            report_view.locator(selector).click()
            page.wait_for_function("""()=>{ const v=document.querySelector('dialog video');
                return v?.readyState>=2 && !v.seeking }""")
            position = page.locator('dialog video').evaluate('v=>v.currentTime')
            assert int(position * 30) == frame, (position, frame)
            page.get_by_label('关闭回看').click()
        for section in report['sections']:
            del section['aesthetics']
        page.get_by_text('重新复核', exact=True).click()
        report_view.get_by_text('采用按句对齐', exact=True).first.wait_for()
        assert not report_view.locator('.rr-choice').count()

        # Run the bundled example through the editor as well. Its real video
        # is not the synthetic MP4 used to exercise seeking above.
        sys.path.insert(0, str(web.parent))
        from backend.auto_director import decide
        example = web.parent / 'examples' / 'revision34'
        cfg, plan = [json.loads((example / fn).read_text('utf-8-sig')) for fn in ('schema.json', 'draft.json')]
        _, actual = decide(cfg, plan)
        payload['/api/projects/demo/revision-review'] = actual
        project['exports'] = []
        open_report()
        report_view.locator('.rr-choice').first.wait_for()
        assert report_view.locator('.rr-choice').count() == len(actual['sections'])
        for i, section in enumerate(actual['sections']):
            data = section['aesthetics']
            card = report_view.locator('.rr-section').nth(i)
            assert data['decision'] in card.locator('.rr-choice').inner_text()
            assert float(card.locator('.rr-scores .rr-changed').first.inner_text()) == data['chosen']['score']
            assert card.locator('.rr-notes li').count() == len(data['chosen']['notes'])
            assert not card.locator('button.rr-locate').count()
        assert report_view.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    print('Aesthetic review UI OK: history, filtering, 54/42/0 frame seeks, narrow viewport, legacy report, revision34')


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from backend.scratch61 import qa
    with qa('ui-aesthetics') as directory:
        run(Path(directory))
