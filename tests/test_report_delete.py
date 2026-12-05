"""Wrongly entered report marks: teachers ask for a deletion with a reason, an Administrator approves or declines;
Administrators delete directly but must also give a reason. Every deletion and reason goes into the audit log."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401

Q = '?academic_year=2026%2F2027&term=Term+1'
REASON = 'Score typed as 9 instead of 90'


def _pupil(cls, first):
    with A.app.app_context():
        conn = A.db(); row = conn.execute('SELECT id FROM classes WHERE name=?', (cls,)).fetchone()
        cid = row[0] if row else conn.execute('INSERT INTO classes(name) VALUES(?)', (cls,)).lastrowid
        sid = conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id,status) VALUES(?,?,'Owusu','2026-09-01',?,'Active')", (f'RD-{first}', first, cid)).lastrowid
        conn.commit(); return sid


def _mark(sid, cls, subject, score, term='Term 1'):
    with A.app.app_context():
        rid = A.db().execute("INSERT INTO school_records(module_key,student_id,class_name,event_date,title,payload_json) VALUES('assessments',?,?,?,?,?)",
                             (sid, cls, '2026-11-10', subject, json.dumps({'student_id': str(sid), 'class_name': cls, 'subject_name': subject, 'assessment_type': 'Examination',
                                                                         'score': score, 'maximum_score': 100, 'academic_year': '2026/2027', 'term': term}))).lastrowid
        A.db().commit(); return rid


def _marks(sid):
    with A.app.app_context():
        return {r[0] for r in A.db().execute("SELECT id FROM school_records WHERE module_key='assessments' AND student_id=?", (sid,))}


def _post(agent, sid, **data):
    return agent.c.post(f'/report-cards/{sid}/entries', data=dict({'_csrf': agent.token(), 'academic_year': '2026/2027', 'term': 'Term 1'}, **data))


def test_admin_deletes_with_a_reason():
    sid = _pupil('Basic 3', 'Abena')
    m1 = _mark(sid, 'Basic 3', 'Mathematics', 80); m2 = _mark(sid, 'Basic 3', 'English', 9); m3 = _mark(sid, 'Basic 3', 'Science', 70); t2 = _mark(sid, 'Basic 3', 'Mathematics', 60, 'Term 2')
    add_user('rd_admin', 'Administrator'); adm = Agent('rd_admin')
    assert 'Delete report / marks' in adm.get('/reports/report-cards' + Q).get_data(as_text=True)
    _post(adm, sid, entry=str(m2), scope='selected', confirm='1')                                    # no reason
    assert m2 in _marks(sid)
    _post(adm, sid, entry=str(m2), scope='selected', reason=REASON)                                  # no confirmation tick
    assert m2 in _marks(sid)
    _post(adm, sid, entry=str(m2), scope='selected', reason=REASON, confirm='1')
    assert _marks(sid) == {m1, m3, t2}
    with A.app.app_context():
        log = A.db().execute("SELECT details FROM audit_log WHERE entity='assessment' AND action='delete' ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert REASON in log and 'English' in log
    r = _post(adm, sid, scope='all', reason='Whole report entered for the wrong pupil', confirm='1')
    assert r.status_code == 302 and _marks(sid) == {t2}                                              # Term 2 untouched


def test_teacher_requests_and_admin_decides():
    sid = _pupil('Basic 5', 'Kojo'); other = _pupil('Basic 2', 'Esi')
    m1 = _mark(sid, 'Basic 5', 'Mathematics', 9); m2 = _mark(sid, 'Basic 5', 'English', 70); m3 = _mark(other, 'Basic 2', 'Science', 50)
    with A.app.app_context():
        add_user('rd_teacher', 'Class Teacher'); A.db().execute("UPDATE users SET assigned_class='Basic 5' WHERE username='rd_teacher'"); A.db().commit()
    add_user('rd_admin2', 'Administrator')
    t = Agent('rd_teacher'); adm = Agent('rd_admin2')
    assert 'Request deletion' in t.get('/reports/report-cards' + Q).get_data(as_text=True)
    assert t.c.get(f'/report-cards/{other}/entries' + Q).status_code == 403                          # not their class
    _post(t, sid, entry=str(m1), scope='selected', reason='short', confirm='1')
    with A.app.app_context(): assert A.db().execute('SELECT COUNT(*) FROM report_delete_requests').fetchone()[0] == 0
    _post(t, sid, entry=str(m1), scope='selected', reason=REASON, confirm='1')
    _post(t, sid, entry=str(m2), scope='selected', reason='Entered twice for the same test', confirm='1')
    assert _marks(sid) == {m1, m2}                                                                   # not deleted outright
    assert 'Deletion requested' in t.get(f'/report-cards/{sid}/entries' + Q).get_data(as_text=True)
    assert t.c.get('/report-cards/delete-requests').status_code == 403
    page = adm.get('/report-cards/delete-requests').get_data(as_text=True)
    assert REASON in page and 'badge-count' in page
    with A.app.app_context():
        reqs = {r['record_id']: r['id'] for r in A.db().execute("SELECT id,record_id FROM report_delete_requests WHERE status='Pending'")}
    adm.c.post('/report-cards/delete-requests', data={'_csrf': adm.token(), 'request_id': reqs[m1], 'action': 'approve'})
    adm.c.post('/report-cards/delete-requests', data={'_csrf': adm.token(), 'request_id': reqs[m2], 'action': 'decline'})          # needs a note
    assert m2 in _marks(sid)
    adm.c.post('/report-cards/delete-requests', data={'_csrf': adm.token(), 'request_id': reqs[m2], 'action': 'decline', 'note': 'This mark is correct'})
    assert _marks(sid) == {m2}
    mine = t.get('/report-cards/my-delete-requests').get_data(as_text=True)
    assert 'Deleted' in mine and 'Declined' in mine and 'This mark is correct' in mine
    with A.app.app_context():
        log = A.db().execute("SELECT details FROM audit_log WHERE entity='assessment' AND action='delete' ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert REASON in log and 'asked by' in log
    assert 'Ask the administrator to delete this mark' in t.get(f'/modules/assessments/{m2}/edit').get_data(as_text=True)
