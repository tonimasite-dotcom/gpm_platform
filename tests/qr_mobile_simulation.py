"""Two mobile browser contexts, in-memory QR decoding, isolated synthetic orders."""
import io
from datetime import timedelta
import re
import socket
import threading
import time
from pathlib import Path

import uvicorn
import zxingcpp
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from PIL import Image
from playwright.sync_api import sync_playwright
from test_crew_attendance import CrewAttendanceTests, api, s, flow, confirmation


def server(case, origin):
    local = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    with case.db() as db:
        for name in ("near", "far", "missing"):
            order = dict(case.order, id=name, external_order_id=name, title=name,
                         created_by_role="logist", created_by="logist", workers_count=1,
                         assigned_worker_ids=["member"], address_lat=50 if name == "far" else 59.93)
            order.pop("crew_leader_account_id", None)
            if name == "near":
                order["scheduled_at"] = s.stamp(api.utc_now()+timedelta(days=1))
            api.write_order_in_connection(db, order)

    @local.get("/sim/{role}/state/{order}")
    def state(role: str, order: str):
        return flow.state(order, {"worker":case.member,"logist":case.logist}[role])

    @local.post("/sim/worker/presence/{order}")
    async def presence(order: str, request: Request):
        data = await request.json()
        return flow.presence(order, case.member, data["location"], public_api_url=origin)

    @local.get("/sim/worker/session/{session}")
    def session_state(session: str):
        with s.transaction() as db:
            row = s.one(db, f"SELECT * FROM {s.SESSIONS} WHERE session_id=?", (session,))
            return flow.session_view(db, row, case.member)

    @local.post("/sim/worker/complete")
    async def complete(request: Request):
        data = await request.json()
        return api.complete_guest_attendance_by_worker(case.member, data["code"])

    local.get("/attendance/confirm/{token}")(api.guest_attendance_confirmation)
    local.post("/attendance/confirm/{token}")(api.post_guest_attendance_confirmation)
    local.mount("/", StaticFiles(directory=str(Path("build/web").resolve()), html=True))
    return local


# Deterministic OS position readings in this isolated browser context only.
FIXES = """
(() => {
  const geo = navigator.geolocation;
  window.sampleCount = 0;
  window.ages = [];
  Object.defineProperty(geo,'getCurrentPosition',{value:(ok,fail,options)=>{
    window.sampleCount++;
    const age=window.ages.shift();
    if (age === undefined) {fail({code:2,message:'no test fix'});return;}
    setTimeout(()=>ok({timestamp:Date.now()-age,coords:{
      latitude:59.93,longitude:30.31,accuracy:11.095014,altitude:0,
      altitudeAccuracy:0,speed:0,heading:0,headingAccuracy:0}}),15);
  }});
})();
"""


def panel(page, expression):
    try:
        page.wait_for_function(
            "() => {const p=JSON.parse(document.documentElement.getAttribute('data-panel')||'{}');return !!("+expression+");}",
            timeout=30000)
    except Exception:
        print("Unexpected UI", page.evaluate("document.documentElement.getAttribute('data-panel')"),
              "GPS reads", page.evaluate("window.sampleCount"), flush=True)
        raise AssertionError("Mobile panel did not reach expected state: "+expression) from None


def command(page, event):
    page.evaluate("value=>document.documentElement.setAttribute('data-sim-command',value)", event)


def decode(page, origin):
    for attempt in range(14):
        picture = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
        code = zxingcpp.read_barcode(picture)
        if code and code.text.startswith(origin+"/attendance/confirm/"):
            return code.text
        page.wait_for_timeout(200)
    raise AssertionError("No loopback QR in worker screen")


def two_phones(case, origin, worker, guest):
    worker.add_init_script(FIXES)
    worker.goto(origin+"/?role=worker")
    panel(worker, "p.tooEarly && !p.enabled && p.hint && !p.qr")
    command(worker, "show")
    worker.wait_for_timeout(600)
    assert worker.evaluate("window.sampleCount") == 0
    case.error(409, flow.presence, "near", case.member, case.geo(), "check_in")
    with case.db() as db:
        assert not api._read_attendance_in_connection(db, "near", "member")
        assert not s.one(db, f"SELECT 1 FROM {s.MEMBERS} WHERE order_id=?", ("near",))
        order = api.read_order_in_connection(db, "near")
        order["scheduled_at"] = s.stamp(api.utc_now()+timedelta(minutes=14))
        api.write_order_in_connection(db, order)
    panel(worker, "!p.tooEarly && p.enabled && p.hint && !p.qr")
    print("PASS future QR blocked without GPS or writes, open worker screen unlocked on server refresh",flush=True)
    print("WebKit mobile worker panel ready", flush=True)

    def simulate(name, ages, action, result):
        panel(worker, f"p.order === '{name}' && p.enabled && !p.qr")
        worker.evaluate("values=>{window.ages=values;window.sampleCount=0;}", ages)
        command(worker, "show")
        panel(worker, "p.qr")
        count = worker.evaluate("window.sampleCount")
        print(name, action, "GPS reads", count, flush=True)
        assert count == len(ages)
        target = decode(worker, origin)
        guest.goto(target)
        assert guest.locator("form button").count() == 1, "Guest form missing"
        label = "приход" if action=="check_in" else "уход"
        assert label in guest.locator("form button").inner_text().lower()
        guest.locator("form button").click()
        code = guest.locator(".code").inner_text().strip()
        assert re.fullmatch(r"[0-9]{6}", code)
        command(worker, code)
        panel(worker, "!p.qr && (" + result + ")")
        case.error(409, api.complete_guest_attendance_by_worker, case.member, code)
        with case.db() as db:
            proofs = s.query(db, f"SELECT * FROM {s.MEMBERS} WHERE order_id=? AND action=?",
                             (name, action))
            assert len(proofs)==1, "Multiple proofs for a single scan"
            evidence = s.decode(proofs[0]["worker_evidence"])
            assert proofs[0]["status"] == ("confirmed" if name=="near" else "pending_review")
            if name == "missing":
                assert not any(key in evidence for key in ("lat","lon","measured_at"))
            else:
                measured = api.parse_db_datetime(evidence["measured_at"])
                received = api.parse_db_datetime(evidence["received_at"])
                assert abs((received-measured).total_seconds()) < 15
                assert (evidence["distance_m"] <= 200) == (name == "near")
                assert proofs[0]["geo_status"] == ("valid" if name=="near" else "review")
        print("PASS", name, action, "decoded QR, guest confirmation, one-use code, one proof", flush=True)

    simulate("near", [500], "check_in", "p.checkedIn && p.enabled")
    simulate("near", [73000, 48000, 600], "check_out", "p.checkedOut")
    with case.db() as db:
        row = api._read_attendance_in_connection(db,"near","member")
        assert row["check_in_at"] and row["check_out_at"]
    print("PASS both near marks in a single WebKit session", flush=True)

    for name, ages in [("far",[92000, 450]),("missing",[80000]*4)]:
        command(worker, name)
        panel(worker, f"p.order === '{name}' && p.enabled && !p.checkedIn")
        simulate(name,ages,"check_in","p.waiting && !p.checkedIn")
        guest.goto(origin+"/?role=logist&order="+name)
        panel(guest, "p.waiting")
        field = "outside" if name=="far" else "unavailable"
        panel(guest, "p."+field+" === 1" if name=="far" else "p.unavailable + p.missingPoint === 1")
        current = flow.state(name,case.logist)
        proof = current["proofs"][0]
        assert proof["worker_evidence"] == proof["scanner_evidence"]
        print("Review classification",name,proof["worker_evidence"]["reason"],flush=True)
        if name == "missing":
            assert proof["worker_evidence"]["reason"] == "Геолокация недоступна", "Missing position mistaken for missing target"
        confirmation.review(proof["evidence_id"],case.logist,"reject","Synthetic review")
        with case.db() as db:
            assert not api._read_attendance_in_connection(db,name,"member")
        print("PASS Chromium mobile logist",name,"one reason, no work time", flush=True)


def run():
    with sync_playwright() as pw:
        wk = pw.webkit.launch(headless=True)
        cr = pw.chromium.launch(headless=True)
        iphone = wk.new_context(viewport={"width":390,"height":844},is_mobile=True,
                                has_touch=True,locale='ru-RU',timezone_id='Europe/Moscow',device_scale_factor=2,permissions=["geolocation"])
        android = cr.new_context(viewport={"width":393,"height":852},is_mobile=True,
                                 has_touch=True,locale='ru-RU',timezone_id='Europe/Moscow',device_scale_factor=2)
        case = CrewAttendanceTests()
        case.setUp()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            origin = "http://127.0.0.1:"+str(sock.getsockname()[1])
            app = server(case,origin)
            service = uvicorn.Server(uvicorn.Config(app,log_level="error",access_log=False))
            thread = threading.Thread(target=service.run,kwargs={"sockets":[sock]},daemon=True)
            thread.start()
            try:
                for _ in range(120):
                    if service.started: break
                    time.sleep(0.05)
                assert service.started
                for device in (iphone, android):
                    device.route("**/*",lambda route: route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
                worker=iphone.new_page()
                guest=android.new_page()
                for page in [worker,guest]:
                    page.on("pageerror", lambda error: print("Browser error", str(error).splitlines()[0][:130],flush=True))
                    print('Mobile language',page.evaluate('navigator.language'),flush=True)
                two_phones(case,origin,worker,guest)
            finally:
                wk.close()
                cr.close()
                service.should_exit=True
                thread.join(5)
                case.tearDown()


if __name__=="__main__":
    run()
