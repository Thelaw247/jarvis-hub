"""v0.50.0: his timetable and syllabi are filed on the Life Map (made-up courses here; his real files never go in git)."""
from __future__ import annotations

import json

from jarvis.reach import records
from jarvis.reach.classes import PLANNER, ClassContent

SCHEDULE = {"term_label": "Fall 2026", "meetings": [
    {"course": "ZZ 101", "title": "Made-up Mechanics", "type": "LEC", "section": "02", "days": ["Mon", "Wed", "Fri"], "start": "09:30", "end": "10:20",
     "building": "ENGR", "room": "1A10", "instructor": "A. Person"},
    {"course": "ZZ 101", "title": "Made-up Mechanics", "type": "LAB", "section": "L04", "days": ["Tue"], "start": "14:30", "end": "17:20", "building": "ENGR", "room": "2A21"},
    {"course": "YY 202", "title": "Invented Chemistry", "type": "LEC", "section": "01", "days": ["Tue", "Thu"], "start": "11:30", "end": "12:50", "building": "THORV", "room": "110"}]}
COURSES = {"term": "Fall 2026", "courses": [
    {"course": "ZZ 101", "title": "Made-up Mechanics", "instructor": "A. Person",
     "assessments": [{"title": "PPS 7", "type": "problem set", "weight": 2, "due": "2026-12-04T23:59:00", "platform": "Canvas", "practice": False, "group": False},
                     {"title": "Warm-up quiz", "type": "quiz", "weight": 0, "due": "", "platform": "", "practice": True}],
     "exams": [{"title": "Final exam", "start": "2026-12-15T09:00:00", "end": "2026-12-15T12:00:00", "location": "PAC Gym", "weight": 40}],
     "lecture_schedule": [{"week": 1, "topic": "Vectors"}, {"week": 2, "topic": "Equilibrium"}], "patterns": ["Problem sets are due Fridays at midnight."]},
    {"course": "YY 202", "title": "Invented Chemistry", "instructor": "", "assessments": [], "exams": []}]}


def classes(tmp_path, courses=COURSES) -> ClassContent:
    folder = tmp_path / "Class Content" / PLANNER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "schedule.json").write_text(json.dumps(SCHEDULE))
    (folder / "courses.json").write_text(json.dumps(courses))
    return ClassContent(tmp_path / "Class Content")


def test_each_record_is_one_plain_sentence(tmp_path):
    cc = classes(tmp_path)
    paws = {key: text for _, key, text, _ in records.paws_lines(cc)}
    assert paws["meets:lecture:02"] == "ZZ 101 lecture (section 02) meets Mon, Wed, Fri 9:30 am to 10:20 am in ENGR 1A10. Instructor: A. Person."
    assert paws["meets:lab:l04"].startswith("ZZ 101 lab (section L04) meets Tue 2:30 pm to 5:20 pm in ENGR 2A21.")
    syl = {(code, key): text for code, key, text, _ in records.syllabus_lines(cc)}
    assert syl[("ZZ 101", "what")] == "ZZ 101 is Made-up Mechanics, taught by A. Person."
    assert syl[("ZZ 101", "assessment:pps-7")] == "ZZ 101 PPS 7 (problem set): worth 2%, due Fri 4 Dec, 11:59 pm, on Canvas."
    assert syl[("ZZ 101", "assessment:warm-up-quiz")] == "ZZ 101 Warm-up quiz (quiz) (practice, not graded)."
    assert syl[("ZZ 101", "exam:final-exam")] == "ZZ 101 Final exam: on Tue 15 Dec, 9:00 am, in PAC Gym, worth 40%."
    assert syl[("ZZ 101", "topics")] == "ZZ 101 topics by week. 1: Vectors; 2: Equilibrium."
    assert syl[("YY 202", "what")] == "YY 202 is Invented Chemistry."


def test_records_land_on_each_courses_branch_once_and_a_moved_due_date_replaces_the_old(tmp_path, store, run):
    cc = classes(tmp_path)
    first = run(records.sync_school(store, cc))
    assert first == {"courses": 2, "facts": 10}
    tree = run(store.hub_tree())
    by_name = {b["name"]: b for b in tree["branches"]}
    assert by_name["ZZ 101"]["parent"] == by_name["Fall 2026"]["id"] and by_name["YY 202"]["parent"] == by_name["Fall 2026"]["id"]
    again = run(records.sync_school(store, cc))
    assert again == first
    count = lambda: run(store.search("ZZ 101 PPS 7 due"))   # noqa: E731
    hits = count()
    texts = [getattr(h, "text", None) or h.get("text") for h in (hits if isinstance(hits, list) else getattr(hits, "facts", []))]
    assert sum("PPS 7" in t for t in texts) == 1, texts                               # filed once, however often it runs
    moved = json.loads(json.dumps(COURSES))
    moved["courses"][0]["assessments"][0]["due"] = "2026-12-06T23:59:00"
    run(records.sync_school(store, classes(tmp_path, moved)))
    hits = count()
    texts = [getattr(h, "text", None) or h.get("text") for h in (hits if isinstance(hits, list) else getattr(hits, "facts", []))]
    assert any("due Sun 6 Dec" in t for t in texts) and not any("due Fri 4 Dec" in t for t in texts), texts


def test_assessments_that_share_a_title_in_one_course_each_keep_their_own_record(tmp_path):
    """Live on 13 Dec: 263 lines filed, about 220 kept, because same-titled assessments shared one key."""
    made_up = {"term": "Fall 2026", "courses": [{"course": "ZZ 101", "assessments": [
        {"title": "Lab report", "due": "2026-09-20T23:59:00"}, {"title": "Lab report", "due": "2026-10-04T23:59:00"},
        {"title": "Lab report"}, {"title": "Midterm", "due": "2026-10-20T18:00:00"}]}]}
    keys = [key for _, key, _, _ in records.syllabus_lines(classes(tmp_path, made_up))]
    assert keys == ["assessment:lab-report:1", "assessment:lab-report:2", "assessment:lab-report:3", "assessment:midterm"]
