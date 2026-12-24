"""Report application observations in an isolated browser. No accounts, network APIs or OS push delivery."""
import functools
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import threading
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright


class TestSite(SimpleHTTPRequestHandler):
    def log_message(self,*a):
        pass
    def do_GET(self):
        return super().do_GET()
    def do_POST(self):
        assert self.path=='/qa-result'
        size=int(self.headers['Content-Length'])
        assert size<2048
        data=json.loads(self.rfile.read(size))
        name=data['case']
        if not name.startswith('trace.'):
            print(self.server.label,name,data['result'],flush=True)
        self.server.cases[name]=data['result']
        self.send_response(200)
        self.end_headers()


def compare(browser,label,path):
    http=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(TestSite,directory=path))
    http.cases={}
    http.label=label
    threading.Thread(target=http.serve_forever,daemon=True).start()
    url='http://127.0.0.1:'+str(http.server_port)
    context=browser.new_context(viewport={'width':411,'height':810},has_touch=True,is_mobile=True,locale='ru-RU')
    try:
        page=context.new_page()
        page.route('**/*',lambda route:route.continue_() if urlsplit(route.request.url).hostname=='127.0.0.1' else route.abort())
        page.on('pageerror',lambda e: print(label,'BROWSER_ERROR',str(e)[:135],flush=True))
        page.goto(url)
        for _ in range(120):
            if 'done' in http.cases:
                break
            page.wait_for_timeout(900)
        assert 'done' in http.cases, 'probe timeout'
        required = ('1.orders-guide', '1.bonus', '2.accept-logist', '2.accept-client', '5.profile-help')
        assert all(http.cases.get(k)=='PASS' for k in required), {k:http.cases.get(k) for k in required}
        return http.cases
    finally:
        context.close()
        http.shutdown()
        http.server_close()


if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        compare(browser,'release','build/web')
        browser.close()
