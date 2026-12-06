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
        browser = p.chromium.launch(executable_path=a.chrome, headless=True)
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
