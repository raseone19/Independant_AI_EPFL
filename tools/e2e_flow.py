"""End-to-end check of the patient-code flow in headless Chrome, with the database mocked.

Covers: optional code (known, new, offline, invalid), recap on the start screen, result wording,
encouragement message, real history on the result, the last privacy screen and "new person".
Saves one screenshot per screen in --out (used for the screen flow).

    python tools/e2e_flow.py --app . --out e2e_flow
"""
import argparse, functools, http.server, json, threading
from pathlib import Path
from playwright.sync_api import sync_playwright


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


HISTORY = {  # made-up results, newest first
    "C-001": {"code": "C-001", "age_band": "75-79", "sex": "F", "total": 3, "first": {"measured_at": "2026-11-02T10:00:00Z", "stands": 6}, "sessions": [
        {"measured_at": "2026-11-30T10:00:00Z", "stands": 9, "reference": 10, "suggested_level": 2},
        {"measured_at": "2026-11-16T10:00:00Z", "stands": 8, "reference": 10, "suggested_level": 2},
        {"measured_at": "2026-11-02T10:00:00Z", "stands": 6, "reference": 10, "suggested_level": 2},
    ]},
    # many tests: 14 weekly results, only the last 10 come back
    "C-005": {"code": "C-005", "age_band": "80-84", "sex": "F", "total": 14, "first": {"measured_at": "2026-09-07T10:00:00Z", "stands": 5},
              "sessions": [{"measured_at": f"2026-{m:02d}-{d:02d}T10:00:00Z", "stands": v} for (m, d, v) in
                           [(11, 30, 11), (11, 23, 11), (11, 16, 10), (11, 9, 9), (11, 2, 10), (10, 26, 9), (10, 19, 9), (10, 12, 8), (10, 5, 7), (9, 28, 8)]]},
}


def result(stands, reliable=True):
    return {"stands": stands, "reliable": reliable, "armsUsedSuspected": False, "quality": 0.95,
            "reps": [{"upS": 0.9 + 0.04 * i, "downS": 0.7 if i < stands - 1 else None} for i in range(stands)],
            "pace": {"n": 3, "firstUpS": 0.9, "lastUpS": 1.3, "meanUpS": 1.0, "meanDownS": 0.7} if stands >= 4 else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default=".")
    ap.add_argument("--chrome", default="/usr/bin/google-chrome")
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--out", default="e2e_flow")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--fonts", default=None, help="folder with nunito-latin-<weight>-normal.woff2, served instead of Google Fonts (offline machines)")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory=a.app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    rep = {"page_errors": [], "saved": [], "checks": {}}
    mode = {"offline": False}

    def db(route):
        if mode["offline"]:
            return route.abort()
        name = route.request.url.rsplit("/", 1)[-1]
        body = json.loads(route.request.post_data or "{}")
        if name == "get_recap":
            data = HISTORY.get(body.get("p_code"))
        else:
            rep["saved"].append(body)
            data = {"id": len(rep["saved"]), "code": body["p_code"], "stands": body["p_stands"], "previous_stands": None}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    def check(name, cond, detail=""):
        rep["checks"][name] = "ok" if cond else f"FAIL {detail}"

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=a.chrome, headless=True)
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        page = ctx.new_page()
        page.on("pageerror", lambda e: rep["page_errors"].append(str(e)))
        page.route("**/rest/v1/rpc/*", db)
        if a.fonts:  # same look as on a phone when Google Fonts can't be reached from here
            css = "".join(f"@font-face{{font-family:Nunito;font-weight:{w};src:url(https://fonts.gstatic.com/local/{w}.woff2)}}" for w in (500, 700, 800, 900))
            page.route("https://fonts.googleapis.com/**", lambda r: r.fulfill(status=200, content_type="text/css", body=css))
            page.route("https://fonts.gstatic.com/local/*", lambda r: r.fulfill(status=200, content_type="font/woff2",
                       body=(Path(a.fonts) / f"nunito-latin-{r.request.url.rsplit('/', 1)[-1].split('.')[0]}-normal.woff2").read_bytes()))
        shot = lambda n, full=True: page.screenshot(path=str(out / f"{n}.png"), full_page=full)
        txt = lambda sel: page.inner_text(sel)

        page.goto(f"http://127.0.0.1:{a.port}/index.html")
        shot("0_landing")
        page.goto(f"http://127.0.0.1:{a.port}/test.html")
        page.click(f"[data-lang={a.lang}]")
        shot("1_start_empty")

        # 1. Known code: recap, age and sex filled in
        page.fill("#code", "c001"); page.click("#codeBtn")
        page.wait_for_selector("#recap:not([hidden])")
        check("code_normalised", page.input_value("#code") == "C-001")
        check("age_sex_from_db", page.input_value("#age") == "75-79" and page.input_value("#sex") == "F")
        check("recap_chart", page.locator("#recapChart circle").count() == 3 and "3 tests" in txt("#recapTrend"), txt("#recapTrend"))
        shot("2_start_recap")

        # 2. Result for that patient: +2 vs last time, saved, history with today
        page.evaluate("(r) => window.__app.showResultFor(r)", result(11))
        page.wait_for_function("() => window.__app.saved")
        check("conclusion_within", "good for your age" in txt("#resTitle").lower() or "bien pour" in txt("#resTitle").lower(), txt("#resTitle"))
        check("cheer_up", "2" in txt("#resCheer"), txt("#resCheer"))
        check("history_card", page.is_visible("#resHistory") and page.locator("#resChart circle").count() == 4 and "4 tests" in txt("#resTrend") and "from 6 to 11" in txt("#resTrend"), txt("#resTrend"))
        check("team_hidden_for_patients", not page.is_visible("#resTeam") and not page.is_visible("#tuneBox"))
        check("save_params", rep["saved"] and rep["saved"][-1]["p_code"] == "C-001" and rep["saved"][-1]["p_stands"] == 11, rep["saved"])
        shot("3_result_with_history")
        page.click("#finishBtn")
        page.wait_for_selector("#doneAgain:not([hidden])", timeout=8000)
        check("done_saved", "C-001" in txt("#ck3Text") and page.locator(".checks li.ok").count() == 3, txt("#ck3Text"))
        shot("4_done_saved")

        # 3. New person, no code: generic encouragement, nothing saved
        page.click("#doneAgain")
        check("new_person_cleared", page.input_value("#code") == "" and not page.is_visible("#recap"))
        n_saved = len(rep["saved"])
        page.select_option("#age", "80-84"); page.select_option("#sex", "M")
        page.evaluate("(r) => window.__app.showResultFor(r)", result(7))
        check("conclusion_below", "below" in txt("#resTitle").lower() or "dessous" in txt("#resTitle").lower(), txt("#resTitle"))
        check("no_history_without_code", not page.is_visible("#resHistory") and page.is_visible("#resSoon"))
        shot("5_result_no_code")
        page.click("#finishBtn")
        page.wait_for_selector("#doneAgain:not([hidden])", timeout=8000)
        check("done_nothing_saved", len(rep["saved"]) == n_saved and page.locator("#ck3.skip").count() == 1, txt("#ck3Text"))
        shot("6_done_no_code")

        # 4. New code: hint, then "first result saved"
        page.click("#doneAgain")
        page.fill("#code", "C-004"); page.click("#codeBtn")
        page.wait_for_function("() => !document.getElementById('codeMsg').hidden && !document.getElementById('codeMsg').textContent.includes('…')")
        check("hint_new_code", "C-004" in txt("#codeMsg"), txt("#codeMsg"))
        shot("7_start_new_code", full=False)
        page.evaluate("(r) => window.__app.showResultFor(r)", result(9))
        check("cheer_first", "first result" in txt("#resCheer"), txt("#resCheer"))

        # 5. Invalid code (a name) is refused
        page.evaluate("() => window.__app.hooks.newPerson()")
        page.fill("#code", "Maria Rossi"); page.click("#codeBtn")
        check("name_refused", "C-001" in txt("#codeMsg") and page.evaluate("() => window.__app.code") is None, txt("#codeMsg"))

        # 5b. Many tests: chart of the last 10 (9 saved + today), summary counts all 15
        page.evaluate("() => window.__app.hooks.newPerson()")
        page.fill("#code", "C-005"); page.click("#codeBtn")
        page.wait_for_selector("#recap:not([hidden])")
        check("many_recap", page.locator("#recapChart circle").count() == 10 and "14 tests" in txt("#recapTrend"), txt("#recapTrend"))
        shot("2c_start_many")
        page.evaluate("(r) => window.__app.showResultFor(r)", result(12))
        page.wait_for_function("() => window.__app.saved")
        check("many_result", page.locator("#resChart circle").count() == 10 and "15 tests" in txt("#resTrend") and "from 5 to 12" in txt("#resTrend"), txt("#resTrend"))
        shot("3b_result_many")
        # try again in the same visit: the saved 12 becomes "last time"
        page.evaluate("(r) => window.__app.showResultFor(r)", result(9))
        check("again_compares_with_saved", "less than last time" in txt("#resCheer").lower() or "moins" in txt("#resCheer"), txt("#resCheer"))
        check("again_counts_saved", "16 tests" in txt("#resTrend"), txt("#resTrend"))

        # 6. Offline: the test still works, the last screen says nothing was saved
        page.evaluate("() => window.__app.hooks.newPerson()")
        mode["offline"] = True
        page.fill("#code", "C-001"); page.click("#codeBtn")
        page.wait_for_function("() => document.getElementById('codeMsg').className.includes('warn')")
        check("hint_offline", page.is_visible("#codeMsg"), txt("#codeMsg"))
        page.evaluate("(r) => window.__app.showResultFor(r)", result(10))
        page.click("#finishBtn")
        page.wait_for_selector("#doneAgain:not([hidden])", timeout=10000)
        check("done_failed_honest", page.locator("#ck3.skip").count() == 1, txt("#ck3Text"))
        mode["offline"] = False

        # 6b. Team mode via /admin: setting and "For the team" visible
        page.goto(f"http://127.0.0.1:{a.port}/admin/")
        page.wait_for_url("**/test.html?admin=1")
        page.click(f"[data-lang={a.lang}]")
        check("admin_shows_setting", page.is_visible("#tuneBox") and "team mode" in txt("#version"))
        page.evaluate("(r) => window.__app.showResultFor(r)", result(10))
        check("admin_shows_team", page.is_visible("#resTeam"))
        page.goto(f"http://127.0.0.1:{a.port}/test.html")

        # 7. French
        page.evaluate("() => window.__app.hooks.newPerson()")
        page.click("[data-lang=fr]")
        page.evaluate("(r) => window.__app.showResultFor(r)", result(12))
        check("fr_result", "votre âge" in txt("#resTitle"), txt("#resTitle"))
        browser.close()
    httpd.shutdown()
    rep["ok"] = not rep["page_errors"] and all(v == "ok" for v in rep["checks"].values())
    print(json.dumps(rep, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
