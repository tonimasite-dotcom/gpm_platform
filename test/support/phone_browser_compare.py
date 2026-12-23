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
        if self.path=='/probe.html':
            self.send_response(200)
            self.send_header('Content-type','text/html')
            self.end_headers()
            self.wfile.write(b'<!doctype html><title>Synthetic notifications</title>')
            return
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
        if label=='baseline':
            page.goto(url+'/probe.html')
            context.grant_permissions(['notifications'],origin=url)
            handler=Path('web/push/order-push-sw.js').read_text()
            counts=page.evaluate("""async source=>{
                await navigator.serviceWorker.register('/push/order-push-sw.js');
                const registration=await navigator.serviceWorker.getRegistration('/push/');
                if(!registration.active) await new Promise(resolve=> {
                  let n=0; const wait=()=>registration.active||++n>100?resolve():setTimeout(wait,100);
                  wait();
                });
                const callbacks={};
                new Function('self',source)({registration,addEventListener:(k,fn)=>callbacks[k]=fn});
                const counts=[];
                for (const order_id of ['QA1','QA1','QA2']) {
                  let pending;
                  callbacks.push({data:{json:()=>({order_id,kind:'order_change'})},waitUntil:p=>pending=p});
                  await pending;
                  counts.push((await registration.getNotifications()).length);
                }
                (await registration.getNotifications()).forEach(n=>n.close());
                return counts;
            }""",handler)
            print('QA_PUSH visible after A, A, B',counts,flush=True)
        return http.cases
    finally:
        context.close()
        http.shutdown()
        http.server_close()


if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        for label in ('baseline','control'):
            compare(browser,label,'build/web' if label=='baseline' else 'build/control')
        browser.close()
