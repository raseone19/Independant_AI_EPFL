"""Smoke test of the simple screen in headless Chrome. No camera clip or pose model needed.

Checks: the page loads without errors, both languages, the three settings, and the
result screen for each possible outcome (below the reference, within it, not seen).
The counting itself is covered by `npm test`.

    python tools/e2e_simple.py --app . --out e2e_simple
"""
import argparse, functools, http.server, json, threading
from pathlib import Path
from playwright.sync_api import sync_playwright


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default=".")
    ap.add_argument("--chrome", default="/usr/bin/google-chrome")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--out", default="e2e_simple")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory=a.app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    report = {"page_errors": [], "steps": {}}
    result = lambda stands, reliable=True, arms=False: {"stands": stands, "reliable": reliable, "armsUsedSuspected": arms, "quality": 0.95, "reps": [{"upS": 0.8 + 0.05 * i, "downS": 0.6 if i < stands - 1 else None} for i in range(stands)], "pace": {"n": 3, "firstUpS": 0.85, "lastUpS": 1.1, "meanUpS": 0.95, "meanDownS": 0.6} if stands >= 4 else None}

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=a.chrome, headless=True, args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        page = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2).new_page()
        page.on("pageerror", lambda e: report["page_errors"].append(str(e)))
        page.goto(f"http://127.0.0.1:{a.port}/index.html")
        for lang in ("en", "fr"):
            page.click(f"[data-lang={lang}]")
            report["steps"][f"title_{lang}"] = page.inner_text("h1")
        page.screenshot(path=str(out / "1_start.png"), full_page=True)
        page.click(".tune summary")
        page.fill("#swing", "0.25"); page.dispatch_event("#swing", "input")
        report["steps"]["swing"] = page.evaluate("() => [document.getElementById('swingVal').textContent, JSON.parse(localStorage.getItem('sit-to-stand-swing'))]")
        page.screenshot(path=str(out / "1_setting.png"), full_page=True)
        page.click("#swingReset")
        report["steps"]["swing_reset"] = page.inner_text("#swingVal")
        page.select_option("#age", "75-79"); page.select_option("#sex", "F")
        for name, r in (("below", result(7, arms=True)), ("within", result(12)), ("zero", result(0)), ("not_seen", result(0, reliable=False))):
            page.evaluate("(r) => window.__app.showResultFor(r)", r)
            report["steps"][name] = page.evaluate("""() => Object.fromEntries(['resNumber','resTitle','resRefNum','resRef','resNext','resTip','resPace']
                .map(id => [id, document.getElementById(id).closest('[hidden]') ? null : document.getElementById(id).textContent]))""")
            report["steps"][name]["dots"] = page.evaluate("() => [document.querySelectorAll('#resDots i.on').length, document.querySelectorAll('#resDots i').length]")
            page.screenshot(path=str(out / f"2_result_{name}.png"), full_page=True)
        # Replay: record 4 s of the fake camera through the real recording code, then open the replay screen.
        reps = [{"upS": 0.8, "downS": 0.6, "upFrom": 0.5, "upTo": 1.3, "downFrom": 1.8, "downTo": 2.4},
                {"upS": 0.8, "downS": None, "upFrom": 2.9, "upTo": 3.7, "downFrom": None, "downTo": None}]
        rr = dict(result(2), reps=reps, standTimesS=[0.9, 3.3])
        report["steps"]["replay_record"] = page.evaluate("""async () => {
            const v = document.getElementById('video');
            const A = window.__app, T = A.recTest;
            A.stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 } });
            v.srcObject = A.stream;
            await v.play();
            T.recStart();
            const t0 = performance.now() + 500;
            A.runner = { t0, count: 0, prevH: 0.4 };
            T.rec.offsetMs = t0 - T.rec.t0;
            // a stick figure whose hips move up and down, logged at ~15 frames per second like a slow phone
            const lm = (k) => Array.from({ length: 33 }, (_, i) => ({ x: 0.5 + (i % 2 ? 0.05 : -0.05), y: i < 23 ? 0.3 + 0.01 * i - k : i < 25 ? 0.55 - k : 0.65 + 0.03 * (i - 25), visibility: 0.9 }));
            await new Promise((ok) => { const loop = () => { const n = performance.now(); A.runner.count = n - t0 > 900 ? 1 : 0; T.recLog(n, lm(0.1 * Math.sin((n - t0) / 300))); n - t0 < 4000 ? setTimeout(loop, 66) : ok(); }; loop(); });
            await T.recStop();
            A.stream.getTracks().forEach((tr) => tr.stop());
            return { mime: T.rec.mime, url: !!T.rec.url, chunks: T.rec.chunks.length, frames: T.rec.frames.length, offset: Math.round(T.rec.offsetMs) };
        }""")
        page.evaluate("(r) => window.__app.showResultFor(r)", rr)
        report["steps"]["replay_button"] = page.is_visible("#replayBtn")
        page.click("#replayBtn")
        page.wait_for_timeout(500)
        P = "window.__app.recTest"
        for name, at in (("rising", 1.0), ("still", 1.55), ("sitting", 2.0)):
            page.evaluate(f"(at) => {P}.rvGo(at * 1000 + {P}.rec.offsetMs)", at)
            page.wait_for_timeout(400)
            report["steps"]["replay_" + name] = page.inner_text("#rvState")
            page.screenshot(path=str(out / f"4_replay_{name}.png"), full_page=True)
        report["steps"]["replay_has_picture"] = page.evaluate(f"() => [!!{P}.player.bmp, {P}.rec.frames.filter(f => f.img).length]")
        before = page.evaluate(f"() => {P}.player.pos")
        page.click("#rvFwd"); page.wait_for_timeout(100)
        report["steps"]["replay_fwd_ms"] = round(page.evaluate(f"() => {P}.player.pos") - before)
        page.click("#rvPrev"); page.wait_for_timeout(100)
        report["steps"]["replay_frame_back_ms"] = round(page.evaluate(f"() => {P}.player.pos") - before - 1000)
        page.evaluate(f"() => {P}.rvGo(0)")
        page.click("#rvPlay"); page.wait_for_timeout(1000); page.click("#rvPlay")
        report["steps"]["replay_played_ms"] = round(page.evaluate(f"() => {P}.player.pos"))
        page.click("#rvSpeed")
        report["steps"]["replay_speed"] = page.evaluate(f"() => {P}.player.rate")
        page.click("#rvEvents li >> nth=0"); page.wait_for_timeout(300)
        report["steps"]["replay_event_click"] = page.inner_text("#rvState")
        with page.expect_download() as dl:
            page.click("#rvSaveBtn")
        report["steps"]["replay_download"] = dl.value.suggested_filename
        page.click("#rvClose")
        page.evaluate("() => { for (const id of ['start','result']) document.getElementById(id).hidden = true; document.getElementById('camera').hidden = false; document.getElementById('msg').textContent = 'Continuez, à votre rythme !'; document.getElementById('msg').className = 'ok'; document.getElementById('count').textContent = '7'; document.getElementById('countLabel').hidden = false; document.getElementById('timeLeft').textContent = '12 s'; document.getElementById('barFill').style.width = '60%'; }")
        page.screenshot(path=str(out / "3_camera.png"))
        page.evaluate("() => { document.getElementById('msg').textContent = 'Je ne vois pas vos pieds. Éloignez un peu le téléphone.'; document.getElementById('msg').className = ''; document.getElementById('count').textContent = ''; document.getElementById('countLabel').hidden = true; document.getElementById('goBtn').hidden = false; document.getElementById('timeLeft').textContent = ''; }")
        page.screenshot(path=str(out / "3_camera_waiting.png"))
        browser.close()
    httpd.shutdown()
    print(json.dumps(report, indent=1, ensure_ascii=False))
    assert not report["page_errors"], report["page_errors"]


if __name__ == "__main__":
    main()
