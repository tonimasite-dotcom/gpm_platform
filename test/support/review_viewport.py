"""Report application observations in an isolated browser. No accounts, network APIs or OS push delivery."""
import functools
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import threading
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright


class TestSite(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def render(browser, width, height):
    http=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(TestSite,directory='build/site'))
    threading.Thread(target=http.serve_forever,daemon=True).start()
    url='http://127.0.0.1:'+str(http.server_port)+'/gpm_platform/design/'
    phone=width<660
    context=browser.new_context(viewport={'width':width,'height':height},has_touch=phone,is_mobile=phone,locale='ru-RU')
    try:
        page=context.new_page()
        page.route('**/*',lambda route:route.continue_() if urlsplit(route.request.url).hostname=='127.0.0.1' else route.abort())
        errors=[]
        page.on('pageerror',lambda e: errors.append(type(e).__name__))
        with page.expect_response(lambda r:r.url.endswith('/assets/assets/images/gpm_logo.png'), timeout=25000) as response:
            page.goto(url)
        assert response.value.status==200, response.value.status
        assert response.value.body()==Path('assets/images/gpm_logo.png').read_bytes()
        page.locator('flutter-view').first.wait_for(state='visible')
        page.wait_for_timeout(2400)
        page.screenshot(path='build/gold-design-shots/review-'+str(width)+'.png')
        print(width,'logo 200, image bytes match; script errors:', len(errors))
        assert not errors, errors
    finally:
        context.close()
        http.shutdown()
        http.server_close()


if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        for width,height in [(390,844),(1280,768),(320,640)]:
            render(browser,width,height)
        browser.close()
