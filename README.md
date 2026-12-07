# Independ: sit-to-stand check (MVP 0.4)

A phone web app for older adults and Spitex visits. The phone camera and an on-device pose model (MediaPipe Pose Landmarker) watch the person; simple rules count and time the movements. No video is recorded or sent.

Three pages:

- **`index.html`, the landing page.** Welcome, the team's goal, the three tests (chair stand available, Timed Up and Go and 4-stage balance marked "coming soon"), and a notice that this is a course prototype, not a medical device. **Start test** opens `test.html`.
- **`test.html`, the simple screen.** One exercise, the 30-second chair stand. Spoken guidance in French or English, age and sex set on the start screen, a **Switch camera** button on the camera screen before the count starts, a hands-free start once the person is seated and fully in view (or the **Start now** button), a big counter that also counts out loud, then the result, the reference for that age and sex, and the next exercise. An optional **patient code** (C-001) shows the last results before the test and saves the score after it; a last screen says what happened to the data.
- **`nurse.html`, the full nurse version.** Timed Up and Go, 30-second chair stand and 4-stage balance, a report with CDC references and the trend against the last visit, proposed exercise levels and a session JSON.

**Releasing a change:** bump `VERSION` in `test.html` (and the `?v=` on the `logic.js` import if it changed) and put the same value in `version.json`. Phones holding an old copy of the page reload once by themselves when they see a newer `version.json`.

## Live app

**https://raseone19.github.io/Independant_AI_EPFL/** (landing page). The chair stand test is at `/test.html`, the nurse version at `/nurse.html`.

The camera needs HTTPS, which GitHub Pages provides. To turn Pages on once: make the repo public (or use GitHub Pro), then **Settings > Pages**, Source "Deploy from a branch", branch `main`, folder `/ (root)`, Save. Every push to `main` updates the live app.

## Running a test with the simple screen

1. Open the link on the phone and tap **Start test** under Chair stand (or open `/test.html` directly). Set the person's age band and sex. On the camera screen, tap **Switch camera** if you want the other camera (front if the person places the phone, back if you film them); the phone remembers the choice.
2. Place the phone so it sees the whole body: upright, 2 to 3 metres away, a little to the side.
3. Tap **Start**. The person sits down, arms crossed on the chest. The app starts by itself; if it does not, tap **Start now**.
4. It counts out loud for 30 s. Count the stands by hand at the same time and note both numbers.

Safety: a sturdy chair against a wall, someone always next to the person, and only the chair stand.

## How the simple screen decides

- **Start:** whole body in view and seated (knee angle under 115°) for 1.5 s, then "3, 2, 1, go". **Start now** skips the wait.
- **Count:** one stand each time the hips go up by 35% of the torso length from their last low point, then come back down by as much. Hip height is measured above the ankles, so it works from any camera angle, with a hand-held phone, and for people who do not straighten their knees fully. At 30 s, a stand that is more than halfway up counts (CDC rule). Add `?debug=1` to the link to see the measured hip travel under the result.
- **Time per stand:** for each stand, seconds to stand up and to sit down, each timed from 10% to 90% of its hip travel so pauses do not count. The result lists them, and compares the first and last stands (fatigue). The last sit-down is often cut off at 30 s and shows –.
- **Replay (debug):** from the countdown to the end, the app keeps a small photo and the skeleton points of every frame it analyses. On the result, "Revoir la vidéo" plays them back itself (no video file involved, so it works the same in every browser): pause, ±1 s, ±1 analysed frame, slow motion, skeleton green while standing up and orange while sitting down, a stamp (test time · count · h), and a live label synced with the list of events. "Enregistrer" downloads a plain camera video (no skeleton), recorded beside it. Everything stays on the phone.
- **No guessing:** if fewer than 80% of the frames were usable, it shows "?" and asks to try again.
- **Reference:** the CDC number of stands for that age and sex, and whether the result is below it or within it. It is a reference, not a diagnosis.
- **Next exercise** (3 times a week, from the Otago programme): 0 stands → stand up with both hands, 5 times; below the reference → with one hand, 5 times; at or above it → without hands, 10 times.
- **Arms:** if the wrists leave the chest, the result adds a tip to keep the arms crossed.
- **Result, kept short:** the number, the conclusion in big and in plain words ("Good for your age!" or "A little below others your age", from the CDC STEADI below-average cut-off), one line with the reference, one line of encouragement, the exercise. Timings per stand, the replay and the counting setting only show in team mode: **/admin** (or `?admin=1`).
- **Encouragement:** with a patient code, today against the last saved result: 2 or more up, the same (±1, the margin of the count), 2 or more down (mentions the nurse, never alarming), or "first result saved". Without a code, one line from the reference. Rules in `progressMessage()` and `CONFIG.progress` in `logic.js`.
- **Many tests:** a small chart of the last 10 results with the reference as a dashed line, and one line for all of them: "15 tests since 7 Sept: from 5 to 12 times" (`chartPoints()`, `trendSummary()`). Same on the start screen once the code is typed. Demo code C-005 has 14 results.
- **Coming soon:** one card: how you move, a short summary for the nurse.
- **On a computer** (900 px and wider): start and result screens in two columns, the last screen as a centred card. On a phone everything stays in one column.
- **Last screen:** "Finish" deletes the recording from the phone, then three lines turn green only once each step really happened: analysed on the phone, no video saved, what was saved (the score under the code, or nothing).

## Patient code and database

The code is optional. Typing it on the start screen looks it up and fills in age band and sex; after the test, the score is saved under it (a new code is created on its first test). Only numbers are stored: code, age band, sex, stands, date. Never a name, never video.

- Supabase project `spitex-mvp`, region Zurich (eu-central-2). Tables `clients`, `sessions`, `cdc_reference`, `otago_levels`, view `client_summary`; the database computes the reference and the level with the same rule as `logic.js`.
- The page uses the publishable key and can only call two functions: `get_recap(code)` and `save_session(...)`. Row Level Security closes the tables themselves.
- **Demo only:** anyone who knows a code can read that code's results. Fine with made-up data; real patients need a login for nurses or a PIN per patient first.
- `python tools/e2e_flow.py` runs the whole flow in headless Chrome with the database mocked (known, new, invalid and offline codes) and saves a screenshot of each screen.

## Working on it as a team

1. `git clone https://github.com/raseone19/Independant_AI_EPFL.git`
2. Make a branch per change, push it, open a pull request.
3. `npm test` must pass before merging (Node 20+). Changing a threshold? Say which clips you replayed and what changed.
4. **Never commit videos of people.** `recordings/`, `*.mp4` and `*.mov` are git-ignored: keep test clips on your own drive.

## Voice

The phone's own voices read the instructions. The app picks a **native voice for each language** (`pickBestVoice()` in `logic.js`): British English first for English, French from France or Switzerland first for French, and the most natural voice the phone has (Enhanced, Premium, Natural, Online, Google). It never reads French with an English voice or the reverse: if the phone has no voice for the language, the words show on screen, a note says so, and nothing is read. It also waits for the phone's voice list (up to 1.5 s) instead of falling back to the default voice. Guidance stays calm: a message is said only once it has stayed the same for 1.5 s, never over another sentence, at least 3.5 s after the last one, and the same message not again before 15 s (`GUIDE` in `test.html`). Counting, "go" and "stop" are said at once. In team mode (/admin), the line at the bottom shows which voice is used.

For the most natural voice: on an iPhone, Settings › Accessibility › Spoken Content › Voices, download an "Enhanced" or "Premium" voice for English (UK) and French; on a computer, Edge has the most natural voices.

## Test API

`api/` holds a small API to try how data comes in (from the app, a nurse, a Spitex system) and goes out (webhooks, FHIR export). Start it with `pip install -r api/requirements.txt` then `python -m api`, and open http://localhost:8000/docs. It also runs in GitHub Codespaces. Fake data only; details in [api/README.md](api/README.md).

## Run it locally

```bash
python3 -m http.server 8000      # then open http://localhost:8000 on the same computer
npm test                         # unit tests
```

Double-clicking the HTML file does not work: the browser blocks the code from loading as a plain file. `localhost` counts as secure, so the laptop webcam works.

## Files

| File | What it is |
| --- | --- |
| `index.html` | Landing page: goal, the three tests, not-a-medical-device notice |
| `test.html` | Simple screen for user tests (chair stand only) |
| `nurse.html` | Full nurse version: camera or video file, 3 tests, report, levels, JSON export |
| `logic.js` | The rules, shared by both pages: features, 1€ filter, framing check, the three test state machines, CDC references, level proposals |
| `test/logic.test.mjs` | 35 unit tests on synthetic movements |
| `tools/e2e_simple.py` | Headless Chrome smoke test of the simple screen (no clip needed) |
| `tools/e2e_fake_camera.py` | Headless Chrome run of the nurse version with a recorded clip as the camera |
| `samples/last_visit_example.json` | Made-up previous session for the nurse version |
| `api/` | Test API (FastAPI + SQLite): data entry, queries, webhooks to a mock Spitex system, FHIR export. Fake data only. See `api/README.md` |
| `.devcontainer/` | Lets the repo open in GitHub Codespaces with the API's packages installed |

## Tuning

The hip threshold can be changed on the phone in team mode (**/admin**): **Réglage / Setting** at the bottom of the start screen (0.15 to 0.60, kept on that phone). After a test it also shows how far the hips moved.

Every threshold is in `CONFIG` at the top of `logic.js`:

| Setting | Default | Meaning |
| --- | --- | --- |
| `chairStand.hipSwingRatio` | 0.35 | How far the hips must go up from their last low point (and back down from their last high point), as a share of torso length, to count one stand |
| `chairStand.standAboveDeg` / `sitBelowDeg` | 160° / 115° | Knee angle used only when the hips cannot be measured |
| `chairStand.armsAwayRatio` | 0.9 | Wrist distance from the chest, as a share of torso length, that flags the arms |
| `balance.moveRatio` / `moveMinMs` | 0.08 / 250 ms | Foot displacement (share of leg length) and how long it must last to end a balance stage |
| `tug.walkMinRatio` / `seatedHoldMs` | 0.8 / 300 ms | Sideways hip travel needed, and seated time needed, before the TUG timer stops |
| `quality.minGoodFrameRatio` | 0.8 | Below this share of usable frames, no number is shown |

## What the page loads

The MediaPipe library and WASM come from jsDelivr and the pose model from Google's model storage (`@mediapipe/tasks-vision` 1.2.3, Apache-2.0). To serve them from this repo instead, copy `vision_bundle.mjs`, `wasm/` and the `.task` model into the folder and open the page with `?lib=./vision_bundle.mjs&wasm=./wasm&model=./pose_landmarker_lite.task`. Only relative paths are accepted.

## Known limits

- Thresholds are first guesses: they pass the synthetic tests and ran cleanly on real clips, but have not been checked against hand counts with older adults yet. That is what the team notes are for.
- One person in view. With two people the model follows the clearest one.
- The simple screen uses the front camera so the person sees the counter. A view from a little to the side shows the knees best; straight from the front, the count may be less reliable.
- Spoken guidance uses the phone's built-in voices, so quality varies.
- Not a medical device: it documents exercise performance and does not assess fall risk.
- The encouragement messages and the weekly advice examples are the team's wording, not checked by a clinician yet.
