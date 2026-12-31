"""Optional local Edge smoke test for the built UI. Requires Playwright and FFmpeg."""
import gc
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def run(folder):
    os.environ['AICUT_DATA_DIR'] = str(folder / 'isolated')
    from backend import server, core, media
    from backend.intelligence import make_scene

    # The marked section is deliberately dark to exercise the rendered review.
    path = folder / 'sample.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=size=480x270:duration=3:rate=30', '-vf',
                    "drawbox=w=iw:h=ih:color=black:t=fill:enable='between(n,52,57)'",
                    '-an', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', str(path)], check=True)
    asset = dict(id='a', kind='video', name='测试原片', path=str(path), tags=[], description='',
                 fingerprint=core.fingerprint(path), **media.probe(path))
    export = dict(id='e', name='测试预览', kind='片段预览', start=0, duration=3,
                  revision=0, path=str(path))
    project = core.create_project('画面抽样检查', fps=30, assets=[asset], exports=[export],
                                  scenes=[make_scene(dict(text='', frames=45), 'a', start)
                                          for start in (0, 1.5)])
    errors = []
    with TestClient(server.app) as client, sync_playwright() as pw:
        def serve(route):
            req = route.request
            loc = urlsplit(req.url)
            if loc.hostname != '127.0.0.1':
                return route.abort()
            headers = {k:v for k,v in req.headers.items() if k in ('x-workbench', 'content-type', 'range')}
            res = client.request(req.method, loc.path + ('?'+loc.query if loc.query else ''),
                                 headers=headers, content=req.post_data_buffer)
            if res.status_code >= 400 and loc.path.endswith('/revision-probe'):
                errors.append(res.text)
            route.fulfill(status=res.status_code, headers=dict(res.headers), body=res.content)

        browser = pw.chromium.launch(headless=True, channel='msedge',
                                     args=['--disable-background-networking','--no-first-run'])
        page = browser.new_page(viewport=dict(width=1400, height=900))
        page.set_default_timeout(16000)
        page.on('pageerror', lambda ex: errors.append(str(ex)))
        page.route('**/*', serve)
        page.goto('http://127.0.0.1/', wait_until='domcontentloaded')
        page.locator('nav button[aria-label="导演审片"]').click()
        page.locator('.rr>summary').click()
        page.locator('.rr-probe>summary').click()
        sample = page.locator('.rr-probe')
        sample.locator('select').select_option(project['scenes'][1]['id'])
        for kind in ['scene','export']:
            if kind == 'export':
                sample.locator('button', has_text='导出画面').click()
            sample.locator('.rr-probe-go').click()
            sample.locator('.rr-probe-status').wait_for()
            print(kind, sample.locator('.rr-probe-status').inner_text(), flush=True)
            sample.locator('.rr-locate').first.click()
            page.wait_for_function("()=>document.querySelector('dialog video')?.readyState>=2")
            current = page.locator('dialog video').evaluate('v=>v.currentTime')
            assert 1.49 <= current < 1.9, current
            page.locator('dialog button[aria-label="关闭回看"]').click()
            assert not errors, errors
        page.set_viewport_size(dict(width=840,height=760))
        assert sample.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
        browser.close()
    print('Probe UI OK')


if __name__ == '__main__':
    from backend.scratch61 import qa
    with qa('browser-probe') as directory:
        try:
            run(Path(directory))
        finally:
            # CPython holds SQLite connections in cycles until garbage collection.
            gc.collect()
