# ExamGuard - Online Examination Monitoring System

A university Digital Image Processing (DIP) project. Students take a multiple-choice exam in the browser while their webcam
frames are analysed with OpenCV. Unusual situations are logged with a timestamp, a severity, and a genuine evidence
screenshot, and teachers review them on a dashboard.

> ExamGuard flags *suspicious activity that requires review*. It never decides that someone cheated.

## 1. Objectives
- Apply classic DIP techniques (grayscale, blur, thresholding, frame differencing, morphology, contours, Haar cascades, ROI analysis) to a real problem.
- Show a complete pipeline: browser webcam -> Flask -> OpenCV -> rules -> SQLite -> teacher dashboard.
- Keep the architecture simple enough to explain in a viva.

## 2. Features
**Teacher:** sign in; dashboard; create exams (name, duration, instructions, auto-generated access code); add/delete questions; open/close an exam; participant list;
live monitoring (server-annotated preview, face count, timers, event timeline); suspicious-activity table with filters, evidence viewer and review status
(pending / cleared / flagged + note); reports (by type, student, exam), CSV export, printable session report; editable detection thresholds; Test Lab.

**Student:** enter name, student ID and access code; read instructions and consent; allow camera; run a camera check; timed exam with live preview and a monitoring indicator
(normal / warning / flagged); confirmation dialog; submission reference. The camera is released on submit.

**Detection:** face detection, multiple faces, absence, basic head-position tracking, motion detection, cooldowns, evidence capture.

## 3. Technology
Python 3, Flask, OpenCV (headless), NumPy, SQLite; HTML5/CSS3/vanilla JavaScript; Chart.js and Lucide icons and IBM Plex Sans are bundled locally (works offline).

## 4. Architecture
```
Student browser                         Flask server                               Teacher browser
getUserMedia -> <video>                 /api/student/frame (raw JPEG body)         polls /api/live/<id> (JSON)
canvas 640x480 -> JPEG q0.65 -------->  decode -> FrameAnalyzer (OpenCV)           polls /api/live/<id>/frame (JPEG)
every 800 ms (skips if one pending)     -> EventRuleEngine (grace, cooldown)       opens /evidence/<event>/<kind>
        <------ JSON (faces, status)    -> SQLite events + evidence JPEGs on disk
```
```
backend/   app.py config.py database.py  routes/ (auth, teacher, student, testlab)
           services/ (monitor, evidence, scenarios)   image_processing/ (detector, rules, cascades/)
frontend/  templates/  static/css  static/js  static/vendor
data/      examguard.db (created on first run)   evidence/   samples/
tests/     run_tests.py          run.py          requirements.txt
```
Monitor state (previous frame, timers) lives in memory, so **run one server process** (`python run.py`). Do not use multiple gunicorn workers.

## 5. Install and run
```bash
python -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install -r requirements.txt
python run.py                       # http://127.0.0.1:5000
```
The database, the demo teacher and the sample exam are created automatically on first start.
Optional: `PORT=8000 python run.py`.

## 6. Demo credentials and workflow
| Role | Where | Credentials |
|---|---|---|
| Teacher | http://127.0.0.1:5000/teacher/login | `teacher` / `Teacher@123` |
| Student | http://127.0.0.1:5000/ | any name and ID, access code `DIP101` |

1. Teacher: open **Examinations** and note the code (sample exam: `DIP101`, 15 minutes, 6 questions).
2. Student (another browser window): enter details, accept the rules, **Allow camera**, **Run camera check**, **Start examination**.
3. Teacher: open **Live monitoring**. Cover the lens or leave the frame for a few seconds, bring a second person in, or move to the edge of the frame; watch events appear.
4. Student: submit. Teacher: open **Suspicious activity**, click an event to inspect its evidence and mark it cleared or flagged; open **Reports**.

Default timings are conservative (no-face event after 5 s, absence after 20 s). Shorten them on **Detection settings** for a quicker demo.
**Camera access requires `http://localhost` or HTTPS.** A student on another computer needs the server behind HTTPS (e.g. a reverse proxy or a tunnel).

## 7. Test Lab (no webcam needed)
Teacher menu -> **Test lab** runs six scenarios (one person, no person, two people, moving to the edge, repeated head movement, significant motion).
Frames are composited from a public-domain NASA portrait and sent through the *same* OpenCV code and rules; simulated time replaces waiting.
Results are computed, not scripted. Everything is stored with `source='simulated'`, labelled "Simulated", and excluded from the dashboard and reports unless you tick **Include simulated**. **Remove all simulated data** deletes it.

## 8. Automated tests
```bash
python tests/run_tests.py
```
79 checks using a temporary database. Real JPEG frames are posted to the Flask endpoints (the same request the browser makes) and results are verified in JSON, SQLite and on disk:
login/permissions, join and invalid code, camera check, each detection scenario, cooldowns, evidence files and path-traversal safety, answers and submission, timer expiry,
closed exams, reports equal to database counts, review workflow, settings validation.

## 9. Image processing summary
See **DIP_ALGORITHMS.md** for definitions, inputs, steps and outputs. In short: resize -> grayscale -> Gaussian blur -> histogram equalisation -> Haar face detection (frontal, profile fallback) -> ROI/position analysis;
and grayscale -> Gaussian blur -> absolute difference -> threshold -> morphological open + dilate -> contours -> percentage of changed pixels.

## 10. Database
`users`, `examinations`, `students`, `exam_participants` (unique per exam+student), `questions`, `exam_sessions` (status, source, timestamps), `answers` (unique per session+question),
`suspicious_events` (type, severity, detail, measurements, source, review fields), `evidence_screenshots` (raw and annotated file paths, one per event), `settings`.
Foreign keys are enforced; deleting a session cascades to its events and evidence rows. Times are stored as server-local `YYYY-MM-DD HH:MM:SS`.

## 11. How events are decided
| Event | Severity | Rule (defaults) |
|---|---|---|
| No Face Detected | medium | 0 faces for 5 s |
| Student Absent | high | 0 faces for 20 s |
| Multiple Faces Detected | high | 2+ faces for 2 s |
| Head Away From Screen | medium | one face (or a profile face) near the frame edge for 4 s |
| Repeated Head Movement | medium | 4 centre-to-edge movements within 30 s |
| Excessive Motion | low | 12% of pixels changed for 1.5 s |

Each type has a cooldown (30 s; 60 s for absence). Status shows *warning* while a condition is building and *suspicious* for 8 s after an event.

## 12. Verification performed
- 79 automated checks pass (section 8).
- The whole student flow was driven in headless Chromium using Chromium's fake webcam device: real `getUserMedia`, camera check, start, frame upload every 800 ms, overlay, submit, camera released. A teacher session viewed the live preview and the resulting events and evidence.
- Not done: a physical webcam, other browsers, a phone, or multiple simultaneous students on different machines.

## 13. Known limitations
- **Head position is not eye-gaze.** It uses where the Haar face box sits in the frame (plus a profile-face fallback). Looking away with only the eyes is invisible; a student can move the head without leaving the centre zone.
- Haar cascades are sensitive to lighting, angle, glasses, masks and low resolution: false alarms and missed faces happen. That is why events need grace periods, cooldowns and human review.
- The profile-face fallback was only exercised on frames without profile faces; its accuracy on real profile views is untested.
- With two or more faces, head position is not judged (it is unclear which face is the student).
- Motion detection responds to anything that changes pixels (lighting, curtains, other people), not only the student. Sudden global brightness jumps are ignored.
- Face detection cannot tell *who* the person is (no facial recognition), and cannot see phones or notes by design.
- Test-Lab and automated tests use one portrait; real-world accuracy was not measured on a dataset.
- One server process; frame throughput depends on the CPU (measured on a single-vCPU sandbox: median 33 ms, 95th percentile 129 ms per frame; one student at 1.25 frames/s uses a small fraction of one core). No HTTPS, rate limiting or password reset; for demonstration use only.
- Evidence images are stored unencrypted on disk. Real deployments need consent, retention and privacy policies.
- The student's browser tab can be closed or the camera covered; this is logged as no face, not prevented.

## 14. Future improvements
Landmark-based head pose, per-student calibration of the centre zone, better lighting normalisation, retention policies and encrypted evidence, HTTPS and WebSocket streaming, random question order, teacher notes per session, exportable PDF reports.
