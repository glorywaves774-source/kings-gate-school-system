"""Administrators can delete wrongly entered report marks: one mark or a pupil's whole report for a term."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def _mark(sid, subject, score, term='Term 1'):
    with A.app.app_context():
        rid = A.db().execute("INSERT INTO school_records(module_key,student_id,class_name,event_date,title,payload_json) VALUES('assessments',?,?,?,?,?)",
                             (sid, 'Basic 3', '2026-11-10', subject, json.dumps({'student_id': str(sid), 'class_name': 'Basic 3', 'subject_name': subject, 'assessment_type': 'Examination',
                                                                            'score': score, 'maximum_score': 100, 'academic_year': '2026/2027', 'term': term}))).lastrowid
        A.db().commit(); return rid


def test_delete_wrong_marks_and_whole_report():
    with A.app.app_context():
        conn = A.db(); cid = (conn.execute("SELECT id FROM classes WHERE name='Basic 3'").fetchone() or [None])[0] or conn.execute("INSERT INTO classes(name) VALUES('Basic 3')").lastrowid
        sid = conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id,status) VALUES('RD-1','Abena','Owusu','2026-09-01',?,'Active')", (cid,)).lastrowid
        conn.commit()
    m1 = _mark(sid, 'Mathematics', 80); m2 = _mark(sid, 'English', 9); m3 = _mark(sid, 'Science', 70); other_term = _mark(sid, 'Mathematics', 60, 'Term 2')
    add_user('rd_admin', 'Administrator'); add_user('rd_head', 'Headteacher')
    adm = Agent('rd_admin'); head = Agent('rd_head')
    q = '?academic_year=2026%2F2027&term=Term+1'
    assert 'Delete report / marks' in adm.get('/reports/report-cards' + q).get_data(as_text=True)
    assert 'Delete report / marks' not in head.get('/reports/report-cards' + q).get_data(as_text=True)      # admins only
    assert head.c.get(f'/report-cards/{sid}/entries' + q).status_code == 403
    page = adm.get(f'/report-cards/{sid}/entries' + q).get_data(as_text=True)
    assert 'English' in page and '3 marks on this report' in page
    # nothing happens without the confirmation tick
    adm.c.post(f'/report-cards/{sid}/entries', data={'_csrf': adm.token(), 'academic_year': '2026/2027', 'term': 'Term 1', 'entry': str(m2), 'scope': 'selected'})
    with A.app.app_context(): assert A.db().execute('SELECT COUNT(*) FROM school_records WHERE id=?', (m2,)).fetchone()[0] == 1
    # one wrong mark
    adm.c.post(f'/report-cards/{sid}/entries', data={'_csrf': adm.token(), 'academic_year': '2026/2027', 'term': 'Term 1', 'entry': str(m2), 'scope': 'selected', 'confirm': '1'})
    with A.app.app_context():
        left = {r[0] for r in A.db().execute("SELECT id FROM school_records WHERE module_key='assessments' AND student_id=?", (sid,))}
        log = A.db().execute("SELECT details FROM audit_log WHERE entity='assessment' ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert left == {m1, m3, other_term} and 'English' in log
    # the whole Term 1 report; Term 2 is untouched
    r = adm.c.post(f'/report-cards/{sid}/entries', data={'_csrf': adm.token(), 'academic_year': '2026/2027', 'term': 'Term 1', 'scope': 'all', 'confirm': '1'})
    assert r.status_code == 302
    with A.app.app_context():
        assert {r[0] for r in A.db().execute("SELECT id FROM school_records WHERE module_key='assessments' AND student_id=?", (sid,))} == {other_term}
    # delete button on the mark's own edit page
    assert 'Delete this mark permanently' in adm.get(f'/modules/assessments/{other_term}/edit').get_data(as_text=True)
