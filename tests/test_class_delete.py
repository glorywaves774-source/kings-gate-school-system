"""Classes page shows edit/delete controls; delete is refused for classes with students or an assigned teacher."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module  # noqa: F401


def _cid(name):
    with A.app.app_context():
        return A.db().execute('SELECT id FROM classes WHERE name=?', (name,)).fetchone()['id']


def _exists(name):
    with A.app.app_context():
        return A.db().execute('SELECT 1 FROM classes WHERE name=?', (name,)).fetchone() is not None


def test_delete_controls_and_rules():
    from test_v3 import add_user, add_student, Agent
    add_user('cd_admin', 'Administrator')
    ag = Agent('cd_admin'); tok = ag.token()
    for n in ('Ghost Class', 'Busy Class', 'Taught Class'):
        ag.c.post('/classes', data={'_csrf': tok, 'name': n, 'stream': ''})
    add_student('CDX1', 'Ama', 'Busy', 'Busy Class')
    ag.c.post('/users', data={'_csrf': tok, 'full_name': 'Mr Taught', 'username': 'cd_ct', 'password': 'LongPassword2026!', 'role': 'Class Teacher', 'assigned_class': 'Taught Class'})

    page = ag.get('/classes').get_data(as_text=True)
    assert f'/classes/{_cid("Ghost Class")}/delete' in page
    assert f'/classes/{_cid("Busy Class")}/delete' not in page  # no delete form when students exist

    # unticked confirmation is refused
    ag.c.post(f'/classes/{_cid("Ghost Class")}/delete', data={'_csrf': tok})
    assert _exists('Ghost Class')
    r = ag.c.post(f'/classes/{_cid("Ghost Class")}/delete', data={'_csrf': tok, 'confirm': '1'}, follow_redirects=True)
    assert b'Ghost Class deleted' in r.data and not _exists('Ghost Class')

    r = ag.c.post(f'/classes/{_cid("Busy Class")}/delete', data={'_csrf': tok, 'confirm': '1'}, follow_redirects=True)
    assert b'student record' in r.data and _exists('Busy Class')

    r = ag.c.post(f'/classes/{_cid("Taught Class")}/delete', data={'_csrf': tok, 'confirm': '1'}, follow_redirects=True)
    assert b'Mr Taught' in r.data and _exists('Taught Class')


def test_subject_teacher_with_several_classes_blocks_delete():
    from test_v3 import add_user, Agent
    add_user('cd_admin2', 'Administrator')
    ag = Agent('cd_admin2'); tok = ag.token()
    ag.c.post('/users', data={'_csrf': tok, 'full_name': 'Ms Subject', 'username': 'cd_st', 'password': 'LongPassword2026!', 'role': 'Subject Teacher', 'assigned_class': 'ST:Basic 7,Basic 8'})
    r = ag.c.post(f'/classes/{_cid("Basic 8")}/delete', data={'_csrf': tok, 'confirm': '1'}, follow_redirects=True)
    assert b'Ms Subject' in r.data and _exists('Basic 8')
