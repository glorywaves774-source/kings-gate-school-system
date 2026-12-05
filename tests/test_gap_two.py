"""Parent messages, lesson plans and class work, two-step sign-in, attendance register and school census."""
import json, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def _class_and_pupil(name='Basic 4', first='Ama'):
    with A.app.app_context():
        conn = A.db()
        row = conn.execute('SELECT id FROM classes WHERE name=?', (name,)).fetchone()
        cid = row[0] if row else conn.execute('INSERT INTO classes(name) VALUES(?)', (name,)).lastrowid
        sid = conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id,gender,dob,status,guardian_phone) VALUES(?,?,?,?,?,?,?,?,?)",
                           (f'KG-T{first}{cid}', first, 'Mensah', '2026-09-10', cid, 'Female', '2017-03-02', 'Active', '0244000000')).lastrowid
        conn.commit()
    return cid, sid


def _link_parent(username, sid):
    uid = add_user(username, 'Parent/Guardian')
    with A.app.app_context():
        A.db().execute('INSERT INTO parent_children(user_id,student_id) VALUES(?,?)', (uid, sid)); A.db().commit()
    return uid


def test_parent_teacher_messages():
    _, sid = _class_and_pupil('Basic 4', 'Ama')
    _, other = _class_and_pupil('Basic 2', 'Kofi')
    _link_parent('msg_parent', sid)
    with A.app.app_context():
        tid = add_user('msg_teacher', 'Class Teacher')
        A.db().execute("UPDATE users SET assigned_class='Basic 4' WHERE id=?", (tid,)); A.db().commit()
    add_user('msg_t2', 'Class Teacher')
    with A.app.app_context():
        A.db().execute("UPDATE users SET assigned_class='Basic 2' WHERE username='msg_t2'"); A.db().commit()
    parent = Agent('msg_parent')
    r = parent.c.post('/messages', data={'_csrf': parent.token(), 'student_id': str(sid), 'subject': 'Homework', 'body': 'Ama was sick on Monday.'})
    assert r.status_code == 302
    cid = int(r.headers['Location'].rstrip('/').split('/')[-1])
    # a parent cannot write about a child who is not theirs
    r = parent.c.post('/messages', data={'_csrf': parent.token(), 'student_id': str(other), 'subject': 'Hi', 'body': 'x'})
    assert 'Choose a pupil' in r.get_data(as_text=True)
    teacher = Agent('msg_teacher')
    assert 'badge-count' in teacher.get('/messages').get_data(as_text=True)
    assert 'Ama was sick' in teacher.get(f'/messages/{cid}').get_data(as_text=True)
    assert Agent('msg_t2').c.get(f'/messages/{cid}').status_code == 404        # other class teacher cannot read it
    r = teacher.c.post(f'/messages/{cid}', data={'_csrf': teacher.token(), 'body': 'Thank you, noted.'})
    assert r.status_code == 302
    assert 'Thank you, noted.' in parent.get(f'/messages/{cid}').get_data(as_text=True)
    # staff start a conversation to every parent account of the pupil
    r = teacher.c.post('/messages', data={'_csrf': teacher.token(), 'student_id': str(sid), 'subject': 'PTA meeting', 'body': 'Please come on Friday.'})
    assert r.status_code == 302
    assert 'PTA meeting' in parent.get('/messages').get_data(as_text=True)


def test_lesson_plan_approval_and_class_work():
    _class_and_pupil('Basic 5', 'Esi')
    with A.app.app_context():
        add_user('lp_teacher', 'Class Teacher'); A.db().execute("UPDATE users SET assigned_class='Basic 5' WHERE username='lp_teacher'"); A.db().commit()
    add_user('lp_head', 'Headteacher')
    t = Agent('lp_teacher'); h = Agent('lp_head')
    plan = {'class_name': 'Basic 5', 'subject_name': 'Science', 'week_ending': '2026-12-11', 'academic_year': '2026/2027', 'term': 'Term 1',
            'strand': 'Diversity of matter', 'activities': 'Starter, main, reflection', 'plan_status': 'Approved'}
    r = t.c.post('/modules/lesson-plans/new', data=dict(plan, _csrf=t.token()))
    assert 'Only the headteacher' in r.get_data(as_text=True)
    r = t.c.post('/modules/lesson-plans/new', data=dict(plan, plan_status='Submitted', _csrf=t.token()))
    assert r.status_code == 302
    with A.app.app_context():
        rid, pj = A.db().execute("SELECT id,payload_json FROM school_records WHERE module_key='lesson-plans'").fetchone()
    assert json.loads(pj)['teacher_name']
    r = h.c.post(f'/modules/lesson-plans/{rid}/edit', data=dict(plan, plan_status='Returned', _csrf=h.token()))
    assert 'Add a comment' in r.get_data(as_text=True)
    r = h.c.post(f'/modules/lesson-plans/{rid}/edit', data=dict(plan, plan_status='Approved', head_comment='Good plan', _csrf=h.token()))
    assert r.status_code == 302
    r = t.c.post(f'/modules/lesson-plans/{rid}/edit', data=dict(plan, plan_status='Submitted', _csrf=t.token()))
    assert 'locked' in r.get_data(as_text=True)
    # assignments appear in the portal for the class
    r = t.c.post('/modules/class-work/new', data={'_csrf': t.token(), 'class_name': 'Basic 5', 'subject_name': 'Maths', 'work_type': 'Assignment', 'title': 'Fractions exercise',
                                                   'details': 'Page 12, questions 1-10', 'date_given': '2026-12-01', 'publish_status': 'Published'})
    assert 'due date' in r.get_data(as_text=True)
    r = t.c.post('/modules/class-work/new', data={'_csrf': t.token(), 'class_name': 'Basic 5', 'subject_name': 'Maths', 'work_type': 'Assignment', 'title': 'Fractions exercise',
                                                   'details': 'Page 12, questions 1-10', 'date_given': '2026-12-01', 'due_date': '2026-12-04', 'publish_status': 'Published'})
    assert r.status_code == 302
    with A.app.app_context():
        sid = A.db().execute("SELECT id FROM students WHERE first_name='Esi'").fetchone()[0]
    _link_parent('lp_parent', sid)
    page = Agent('lp_parent').get('/portal').get_data(as_text=True)
    assert 'Fractions exercise' in page and 'Due 2026-12-04' in page


def test_two_step_sign_in():
    assert A.totp_code('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ', 59 // 30) == '287082'      # RFC 6238 test vector (T=59s, SHA-1)
    add_user('tfa_user', 'Accountant'); ag = Agent('tfa_user')
    page = ag.get('/account/two-step').get_data(as_text=True)
    assert '<svg class="qr"' in page
    secret = re.search(r'<code class="secret-key">([A-Z2-7]+)</code>', page).group(1)
    r = ag.c.post('/account/two-step', data={'_csrf': ag.token(), 'action': 'enable', 'code': A.totp_code(secret, int(time.time() // 30))})
    body = r.get_data(as_text=True)
    codes = re.findall(r'<code>([A-Z2-9]{4}-[A-Z2-9]{4})</code>', body)
    assert 'Two-step sign-in is on' in body and len(codes) == 8
    # sign in again: password is not enough
    c = A.app.test_client()
    r = c.post('/login', data={'username': 'tfa_user', 'password': PW})
    assert r.headers['Location'].endswith('/login/two-step')
    with c.session_transaction() as s: tok = s['csrf']; assert 'user_id' not in s
    assert c.get('/dashboard').status_code == 302
    r = c.post('/login/two-step', data={'_csrf': tok, 'code': '000000'})
    assert 'not right' in r.get_data(as_text=True)
    r = c.post('/login/two-step', data={'_csrf': tok, 'code': codes[0]})
    assert r.status_code == 302 and '/login' not in r.headers['Location']
    # a recovery code works once only
    c2 = A.app.test_client(); c2.post('/login', data={'username': 'tfa_user', 'password': PW})
    with c2.session_transaction() as s: tok2 = s['csrf']
    assert 'not right' in c2.post('/login/two-step', data={'_csrf': tok2, 'code': codes[0]}).get_data(as_text=True)
    # the administrator can remove it for a user who lost their phone
    with A.app.app_context(): uid = A.db().execute("SELECT id FROM users WHERE username='tfa_user'").fetchone()[0]
    add_user('tfa_admin', 'Administrator'); adm = Agent('tfa_admin')
    adm.c.post(f'/users/{uid}/two-step-reset', data={'_csrf': adm.token()})
    c3 = A.app.test_client()
    assert '/login/two-step' not in c3.post('/login', data={'username': 'tfa_user', 'password': PW}).headers['Location']


def test_attendance_register_and_census():
    _, sid = _class_and_pupil('Basic 6', 'Yaw')
    add_user('reg_head', 'Headteacher'); h = Agent('reg_head')
    with A.app.app_context():
        for d, st in (('2026-11-02', 'Present'), ('2026-11-03', 'Absent'), ('2026-11-04', 'Late')):
            A.db().execute("INSERT INTO school_records(module_key,student_id,class_name,event_date,title,payload_json) VALUES('attendance',?,?,?,?,?)",
                           (sid, 'Basic 6', d, 'Attendance', json.dumps({'attendance_status': st, 'event_date': d})))
        A.db().commit()
    page = h.get('/attendance/register?class_name=Basic+6&month=2026-11').get_data(as_text=True)
    assert 'ATTENDANCE REGISTER' in page and 'Mensah, Yaw' in page and '>67<' in page      # 2 of 3 days present
    x = h.get('/attendance/register?class_name=Basic+6&month=2026-11&format=xlsx')
    assert x.data[:2] == b'PK'
    page = h.get('/reports/census').get_data(as_text=True)
    assert 'ANNUAL SCHOOL CENSUS' in page and 'Primary' in page
    assert h.get('/reports/census?format=xlsx').data[:2] == b'PK'
