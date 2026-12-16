#!/usr/bin/env python
"""Drive the complete examination workflow against a running API.

A live, end-to-end demonstration of Phase 3's business workflow: create an
examination, upload a question paper, define questions and rubrics, approve,
upload answer sheets, process them, review and correct OCR, mark, approve,
publish, then read the results back as a teacher and as a student.

It is written to be run against a deployment with NO Anthropic key and NO OCR
provider, because that is the honest default state, and it asserts the
platform behaves correctly there: OCR reports NOT_CONFIGURED rather than
inventing text, evaluation reports AI_NOT_CONFIGURED rather than queuing a
job that cannot run, and the teacher can still mark, approve and publish.

Prerequisites:

    python scripts/dev_bootstrap.py --reset
    python -m uvicorn app.main:app --port 8077

Then:

    python scripts/demo_workflow.py

Lines marked [OK ] succeeded; lines marked [ERR] are rejections the script
provokes on purpose to show a guard working.
"""
import io, json, sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
import httpx

import os, pathlib
API = os.environ.get("DEMO_API_BASE", "http://127.0.0.1:8077/api/v1")
OUT = pathlib.Path(os.environ.get("DEMO_OUTPUT_DIR", "./demo-output"))
PW = "ChangeMe-Demo-123"
c = httpx.Client(base_url=API, timeout=120.0)

def login(email):
    r = c.post("/auth/login", json={"email": email, "password": PW})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}

def show(label, r, keys=None):
    ok = "OK " if r.status_code < 400 else "ERR"
    print(f"[{ok}] {r.status_code}  {label}")
    if r.status_code >= 400:
        print("        ", json.dumps(r.json())[:300])
    elif keys:
        body = r.json()
        for k in keys:
            cur, val = body, None
            try:
                for part in k.split("."):
                    cur = cur[int(part)] if part.isdigit() else cur[part]
                val = cur
            except Exception:
                val = "<absent>"
            print(f"         {k} = {val}")
    return r

# One kind of account. The script keeps three handles only to show that
# colleagues share the work: any of them could perform any of these steps.
coord = login("hod.sociology@demo-college.example")
teacher = login("sociology.teacher@demo-college.example")
admin = login("psychology.teacher@demo-college.example")

print("=" * 70)
print("STEP 1  Reference data")
print("=" * 70)
subjects = show("GET /subjects", c.get("/subjects", headers=coord)).json()
soc = next(s for s in subjects if s["code"] == "SOC301")
print(f"         using subject {soc['code']} ({soc['name_hindi']}) "
      f"discipline={soc['discipline']}")
students = show("GET /students", c.get("/students", headers=admin),
                ["total"]).json()
roll = students["items"][0]["roll_number"]
print(f"         first student: {roll} / "
      f"{students['items'][0]['full_name_hindi']}")

print()
print("=" * 70)
print("STEP 2  Create the examination")
print("=" * 70)
r = show("POST /exams", c.post("/exams", headers=coord, json={
    "department_id": soc["department_id"],
    "subject_id": soc["id"],
    "title": "Mid-Semester Examination 2026-27",
    "title_hindi": "सत्र मध्य परीक्षा 2026-27",
    "semester": 3,
    "academic_year": "2026-27",
    "maximum_marks": 20,
    "passing_marks": 8,
}), ["id", "status", "title_hindi"])
exam_id = r.json()["id"]

print()
print("=" * 70)
print("STEP 3  Upload the question paper")
print("=" * 70)
from tests.fixtures.sheet_factory import render_answer_page, render_pdf
paper = render_pdf(pages=1)
show("POST /exams/{id}/question-paper",
     c.post(f"/exams/{exam_id}/question-paper", headers=coord,
            files={"file": ("question-paper.pdf", paper, "application/pdf")}),
     ["id", "kind", "version"])

print()
print("=" * 70)
print("STEP 4  Define questions (teacher-verified)")
print("=" * 70)
show("PUT /exams/{id}/questions", c.put(
    f"/exams/{exam_id}/questions", headers=coord, json={"questions": [
        {"question_number": "1", "question_text": "Define socialisation.",
         "question_text_hindi": "सामाजीकरण की परिभाषा दीजिए।",
         "question_type": "short_answer", "maximum_marks": 10,
         "display_order": 0,
         "expected_concepts": ["सीखने की प्रक्रिया", "जीवनपर्यंत", "परिवार"]},
        {"question_number": "2",
         "question_text": "Explain the role of the family as an agency.",
         "question_text_hindi": "अभिकरण के रूप में परिवार की भूमिका समझाइए।",
         "question_type": "long_answer", "maximum_marks": 10,
         "display_order": 1,
         "expected_concepts": ["प्राथमिक समूह", "मूल्य", "संस्कार"]},
    ], "mark_verified": True}), ["0.question_number", "1.question_number"])

print()
print("=" * 70)
print("STEP 5  Mark-total validation (deliberately wrong, then right)")
print("=" * 70)
qs = c.get(f"/exams/{exam_id}", headers=coord).json()["questions"]
q1, q2 = qs[0]["id"], qs[1]["id"]
show("POST rubric whose criteria total 12 on a 10-mark question",
     c.post(f"/exams/{exam_id}/rubrics", headers=coord, json={"rubrics": [{
         "question_id": q1,
         "criteria": [{"criterion": "परिभाषा", "maximum_marks": 6},
                      {"criterion": "उदाहरण", "maximum_marks": 6}],
     }]}))
show("POST /exams/{id}/rubrics  (both questions, criteria total correctly)",
     c.post(f"/exams/{exam_id}/rubrics", headers=coord, json={"rubrics": [
         {"question_id": qid,
          "criteria": [
              {"criterion": crit, "maximum_marks": 6,
               "expected_points": ["सीखने की प्रक्रिया", "जीवनपर्यंत"],
               "keywords": ["समाजीकरण"]},
              {"criterion": "उदाहरण", "maximum_marks": 4,
               "expected_points": ["परिवार", "विद्यालय"]},
          ],
          "evaluation_guidance": "Accept English academic terminology."}
         for qid, crit in ((q1, "परिभाषा"), (q2, "भूमिका"))
     ]}), ["0.version", "0.is_current", "0.total_marks", "1.total_marks"])

print()
print("=" * 70)
print("STEP 6  Readiness and approval")
print("=" * 70)
rr = show("GET /exams/{id}/readiness", c.get(f"/exams/{exam_id}/readiness",
     headers=coord), ["ready_for_approval", "question_count",
                      "configured_marks"]).json()
for chk in rr["checks"]:
    flag = "PASS" if chk["passed"] else ("warn" if chk.get("optional") else "FAIL")
    print(f"           [{flag}] {chk['label']}"
          + (f" - {chk['detail']}" if chk.get("detail") else ""))
show("POST /exams/{id}/approve", c.post(f"/exams/{exam_id}/approve",
     headers=coord), ["status"])

print()
print("=" * 70)
print("STEP 7  Upload answer sheets (bulk, 3 students, one bad file)")
print("=" * 70)
rolls = [s["roll_number"] for s in students["items"]
         if s["roll_number"].startswith("SOC")]
files = [
    ("files", ("SOC2026001.pdf", render_pdf(pages=2), "application/pdf")),
    ("files", ("SOC2026002.png", render_answer_page(roll_number="SOC2026002",
                                                    skew_degrees=-3.0,
                                                    noise_level=0.04),
               "image/png")),
    ("files", ("notes.txt", b"this is not a scan", "text/plain")),
]
r = show("POST /exams/{id}/answer-sheets",
         c.post(f"/exams/{exam_id}/answer-sheets", headers=coord,
                files=files,
                data={"roll_numbers": rolls[:3], "start_processing": "false"}),
         ["uploaded", "rejected"])
for item in r.json()["items"]:
    print(f"           {item['status']:9} {item['filename']:22} "
          f"{item.get('student_roll_number') or '':12} "
          f"{item.get('error_code') or ''}")
sheets = [i["answer_sheet_id"] for i in r.json()["items"] if i["answer_sheet_id"]]
sheet_id = sheets[0]

print()
print("duplicate submission of the same student:")
show("POST again for SOC2026001",
     c.post(f"/exams/{exam_id}/answer-sheets", headers=coord,
            files=[("files", ("again.pdf", render_pdf(pages=1),
                              "application/pdf"))],
            data={"roll_numbers": [rolls[0]], "start_processing": "false"}),
     ["uploaded", "rejected", "items.0.error_code"])

print()
print("=" * 70)
print("STEP 8  Process the sheet (PDF -> pages -> preprocess -> OCR)")
print("=" * 70)
show("POST /answer-sheets/{id}/process",
     c.post(f"/answer-sheets/{sheet_id}/process", headers=coord),
     ["status", "message"])
st = show("GET /answer-sheets/{id}/status",
          c.get(f"/answer-sheets/{sheet_id}/status", headers=coord),
          ["status", "page_count"]).json()
for pg in st["pages"]:
    print(f"           page {pg['page_number']}: ocr_status={pg['ocr_status']} "
          f"provider={pg.get('ocr_provider')} "
          f"confidence={pg.get('ocr_confidence')}")
print(f"           jobs: {[(j['job_type'], j['status']) for j in st['jobs']]}")

print()
print("original scan is retrievable byte-for-byte:")
orig = c.get(f"/answer-sheets/{sheet_id}/original", headers=coord)
print(f"[{'OK ' if orig.status_code==200 else 'ERR'}] {orig.status_code}  "
      f"GET /answer-sheets/{{id}}/original -> {len(orig.content)} bytes, "
      f"type={orig.headers.get('content-type')}, "
      f"sha256={orig.headers.get('x-content-sha256','')[:16]}...")
img = c.get(f"/answer-sheets/{sheet_id}/pages/1/image", headers=coord)
print(f"[{'OK ' if img.status_code==200 else 'ERR'}] {img.status_code}  "
      f"GET page 1 render -> {len(img.content)} bytes "
      f"({img.headers.get('content-type')})")

print()
print("=" * 70)
print("STEP 9  Review queue: what the teacher actually sees")
print("=" * 70)
rev = show("GET /answer-sheets/{id}/review",
           c.get(f"/answer-sheets/{sheet_id}/review", headers=teacher),
           ["answer_sheet.status", "totals.total_awarded",
            "totals.total_maximum"]).json()
print(f"           pages returned: {len(rev['pages'])}")
for item in rev["items"]:
    print(f"           Q{item['question_number']}: "
          f"ocr_status={item['ocr_status']} "
          f"text={(item.get('ocr_text') or '(empty)')[:20]!r} "
          f"evaluation={'none' if not item.get('evaluation') else item['evaluation']['status']}")

print()
print("=" * 70)
print("STEP 10  Teacher transcribes the unreadable answers (OCR correction)")
print("=" * 70)
TRANSCRIPTS = {
    "1": "सामाजीकरण वह आजीवन प्रक्रिया है जिसके द्वारा व्यक्ति अपने समाज "
         "के मूल्यों, मानदंडों और व्यवहार को सीखता है। उदाहरण के लिए परिवार "
         "और विद्यालय इसके प्रमुख अभिकरण हैं।",
    "2": "परिवार प्राथमिक समूह है और समाजीकरण का सबसे पहला अभिकरण है। "
         "बालक सर्वप्रथम परिवार में ही भाषा, संस्कार और मूल्य सीखता है।",
}
for item in rev["items"]:
    qn = item["question_number"]
    r = c.patch(f"/answers/{item['student_answer_id']}/ocr-result",
                headers=teacher,
                json={"corrected_text": TRANSCRIPTS[qn],
                      "correction_note": "Transcribed by the teacher: "
                                         "OCR is not configured.",
                      "mapping_confirmed": True})
    body = r.json() if r.status_code < 400 else {}
    print(f"[{'OK ' if r.status_code==200 else 'ERR'}] {r.status_code}  "
          f"PATCH Q{qn} ocr-result")
    if r.status_code == 200:
        print(f"         raw ocr_text preserved = {body['ocr_text']!r}")
        print(f"         text_source = {body['text_source']}, "
              f"words = {body['word_count']}")
        print(f"         effective_text = {body['effective_text'][:48]}...")

print()
print("=" * 70)
print("STEP 11  Attempt AI evaluation with no API key configured")
print("=" * 70)
for item in rev["items"]:
    r = c.post(f"/answers/{item['student_answer_id']}/evaluate",
               headers=teacher)
    print(f"[{'OK ' if r.status_code<400 else 'ERR'}] {r.status_code}  "
          f"POST /answers/{{id}}/evaluate (Q{item['question_number']})")
    print(f"         {json.dumps(r.json())[:220]}")

print()
print("=" * 70)
print("STEP 12  Teacher awards the marks (final authority)")
print("=" * 70)
rev2 = c.get(f"/answer-sheets/{sheet_id}/review", headers=teacher).json()
AWARDS = {"1": {"परिभाषा": 5.5, "उदाहरण": 3.5},
          "2": {"भूमिका": 5.0, "उदाहरण": 3.0}}
FEEDBACK = {"1": "परिभाषा सही है और उदाहरण प्रासंगिक हैं।",
            "2": "अच्छा उत्तर; संस्कार पर और विस्तार अपेक्षित था।"}
print("marks above the question maximum are refused (before any mark exists):")
show("POST /answers/{id}/marks with 99 on a 10-mark question",
     c.post(f"/answers/{rev2['items'][0]['student_answer_id']}/marks",
            headers=teacher, json={"awarded_marks": 99}))
print("a criterion that is not in the rubric is refused:")
show("POST /answers/{id}/marks with an invented criterion",
     c.post(f"/answers/{rev2['items'][0]['student_answer_id']}/marks",
            headers=teacher, json={"criterion_marks": {"मनगढ़ंत": 3}}))
print()

eval_ids = {}
for item in rev2["items"]:
    qn = item["question_number"]
    r = c.post(f"/answers/{item['student_answer_id']}/marks", headers=teacher,
               json={"criterion_marks": AWARDS[qn],
                     "feedback_hindi": FEEDBACK[qn],
                     "comment": "Marks entered after manual transcription."})
    print(f"[{'OK ' if r.status_code==201 else 'ERR'}] {r.status_code}  "
          f"POST /answers/{{id}}/marks (Q{qn})")
    if r.status_code == 201:
        b = r.json()
        eval_ids[qn] = b["id"]
        print(f"         awarded = {b['awarded_marks']} / {b['maximum_marks']}"
              f"  source = {b['source']}  confidence = "
              f"{b['evaluation_confidence']}  model_id = {b['model_id']}")
    else:
        print(f"         {json.dumps(r.json())[:220]}")

print()
print("a second manual entry is refused - amendments keep their history:")
show("POST /answers/{id}/marks again",
     c.post(f"/answers/{rev2['items'][0]['student_answer_id']}/marks",
            headers=teacher, json={"awarded_marks": 7}))

print()
print("amending the mark through the evaluation endpoint:")
show("PATCH /evaluations/{id}/marks  (9.0 -> 8.0 on Q1)",
     c.patch(f"/evaluations/{eval_ids['1']}/marks", headers=teacher,
             json={"awarded_marks": 8.0,
                   "comment": "Reduced after re-reading the example."}),
     ["awarded_marks", "source", "attempt"])
hist = c.get(f"/evaluations/{eval_ids['1']}/history", headers=teacher).json()
print(f"         history rows: {len(hist)}")
for h in hist:
    print(f"           attempt {h['attempt']} {h['source']:16} "
          f"awarded={h['awarded_marks']:<5} current={h['is_current']} "
          f"status={h['status']}")

print()
print("=" * 70)
print("STEP 13  Approval and publication gates")
print("=" * 70)
show("GET /exams/{id}/results as the teacher (pre-publication)",
     c.get(f"/exams/{exam_id}/results", headers=teacher),
     ["results_published", "results.0.total_awarded",
      "results.0.total_maximum"])

print()
print("publication is refused while any sheet is unapproved:")
show("POST /exams/{id}/publish", c.post(f"/exams/{exam_id}/publish",
     headers=coord, json={"notes": "Mid-semester results"}))

print()
print("approving the reviewed sheet:")
show("POST /answer-sheets/{id}/approve",
     c.post(f"/answer-sheets/{sheet_id}/approve", headers=teacher,
            json={"remarks": "सभी उत्तर जाँच लिए गए।"}),
     ["message", "data.status", "data.total_awarded_marks"])

print()
print("the second sheet is still unevaluated, so publication is still refused:")
show("POST /exams/{id}/publish", c.post(f"/exams/{exam_id}/publish",
     headers=coord, json={}))

print()
print("=" * 70)
print("STEP 14  Finish the second sheet, then publish")
print("=" * 70)
listing = c.get(f"/exams/{exam_id}/answer-sheets", headers=coord).json()
for s_ in listing["items"]:
    sid = s_["id"]
    if s_["status"] == "approved":
        continue
    c.post(f"/answer-sheets/{sid}/process", headers=coord)
    r2 = c.get(f"/answer-sheets/{sid}/review", headers=teacher).json()
    for item in r2["items"]:
        qn = item["question_number"]
        c.patch(f"/answers/{item['student_answer_id']}/ocr-result",
                headers=teacher,
                json={"corrected_text": TRANSCRIPTS[qn],
                      "mapping_confirmed": True})
        c.post(f"/answers/{item['student_answer_id']}/marks", headers=teacher,
               json={"criterion_marks": AWARDS[qn],
                     "feedback_hindi": FEEDBACK[qn]})
    ap = c.post(f"/answer-sheets/{sid}/approve", headers=teacher, json={})
    print(f"[{'OK ' if ap.status_code==200 else 'ERR'}] {ap.status_code}  "
          f"approved {s_['student_roll_number']}")

print()
pub = show("POST /exams/{id}/publish",
           c.post(f"/exams/{exam_id}/publish", headers=coord,
                  json={"notes": "Mid-semester results, Sociology SOC301"}),
           ["message", "data.publication_id", "data.version",
            "data.sheets_published", "data.published_at"])

print()
print("a second publication is refused:")
show("POST /exams/{id}/publish again",
     c.post(f"/exams/{exam_id}/publish", headers=coord, json={}))

print()
print("marks can no longer be changed:")
h = c.get(f"/evaluations/{eval_ids['1']}/history", headers=teacher).json()
show("PATCH /evaluations/{id}/marks after publication",
     c.patch(f"/evaluations/{h[-1]['id']}/marks", headers=teacher,
             json={"awarded_marks": 10.0}))

print()
print("=" * 70)
print("STEP 15  Results, marksheet and the student's own view")
print("=" * 70)
res = show("GET /exams/{id}/results (teacher)",
           c.get(f"/exams/{exam_id}/results", headers=teacher),
           ["results_published", "published_at"]).json()
for row in res["results"]:
    print(f"           {row['roll_number']:12} {row['student_name_hindi']:16} "
          f"{row['total_awarded']:>5}/{row['total_maximum']:<5} "
          f"{row['percentage']:>6}%  {row['status']}")

print()
student = login("soc2026001@student.demo-college.example")
sres = show("GET /exams/{id}/results (student)",
            c.get(f"/exams/{exam_id}/results", headers=student),
            ["results_published"]).json()
print(f"           rows visible to this student: "
      f"{[r['roll_number'] for r in sres['results']]}")

my_sheet = next(s_ for s_ in listing["items"]
                if s_["student_roll_number"] == "SOC2026001")["id"]
pdf = c.get(f"/answer-sheets/{my_sheet}/marksheet", headers=student)
print(f"[{'OK ' if pdf.status_code==200 else 'ERR'}] {pdf.status_code}  "
      f"GET marksheet (student) -> {len(pdf.content)} bytes, "
      f"{pdf.content[:8]!r}")
OUT.mkdir(exist_ok=True)
(OUT / "marksheet.pdf").write_bytes(pdf.content)

other = next(s_ for s_ in listing["items"]
             if s_["student_roll_number"] != "SOC2026001")["id"]
show("GET another student's marksheet",
     c.get(f"/answer-sheets/{other}/marksheet", headers=student))

print()
rep = show("GET /exams/{id}/report (teacher)",
           c.get(f"/exams/{exam_id}/report", headers=teacher)).json()
sm = rep["summary"]
print(f"           submissions={sm['total_submissions']} "
      f"completed={sm['completed_evaluations']} "
      f"pending={sm['pending_evaluations']} "
      f"average={sm['average_marks']} "
      f"manual_review={sm['manual_review_count']} "
      f"ai_overrides={sm['ai_override_count']} "
      f"manual_entries={sm['manual_mark_entry_count']}")
for q in rep["question_performance"]:
    print(f"           Q{q['question_number']}: avg {q['average_marks']}"
          f"/{q['maximum_marks']}")

for fmt, magic in (("xlsx", b"PK"), ("pdf", b"%PDF")):
    e = c.get(f"/exams/{exam_id}/export?format={fmt}", headers=teacher)
    ok = e.status_code == 200 and e.content.startswith(magic)
    print(f"[{'OK ' if ok else 'ERR'}] {e.status_code}  export {fmt} -> "
          f"{len(e.content)} bytes")
    (OUT / f"report.{fmt}").write_bytes(e.content)

print()
print("=" * 70)
print("STEP 16  Administration: cost, jobs, audit")
print("=" * 70)
usage = show("GET /admin/ai-usage", c.get("/admin/ai-usage", headers=admin),
             ["totals.calls", "totals.estimated_cost_usd"]).json()
print(f"           disclaimer: {usage['disclaimer'][:72]}...")
jobs = show("GET /admin/jobs", c.get("/admin/jobs", headers=admin)).json()
print(f"           job counts: {jobs['counts_by_status']}")
audit_log = show("GET /admin/audit-log", c.get("/admin/audit-log?limit=200",
                 headers=admin)).json()
from collections import Counter
print(f"           audit actions: "
      f"{dict(Counter(e['action'] for e in audit_log['entries']))}")
show("GET /admin/ai-usage as a teacher (must be refused)",
     c.get("/admin/ai-usage", headers=teacher))
