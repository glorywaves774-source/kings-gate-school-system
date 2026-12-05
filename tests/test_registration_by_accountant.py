"""The Accountant can register pupils who come for admission, correct their records and handle admissions applications."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_accountant_registers_and_edits_a_pupil():
    add_user('adm_acct', 'Accountant'); ag = Agent('adm_acct'); tok = ag.token()
    assert 'Register student' in ag.get('/students').get_data(as_text=True)
    assert 'Register student' in ag.get('/dashboard').get_data(as_text=True)
    assert ag.c.get('/students/new').status_code == 200
    with A.app.app_context():
        cid = A.db().execute("SELECT id FROM classes WHERE name='Basic 2'").fetchone()['id']
    r = ag.c.post('/students/new', data={'_csrf': tok, 'first_name': 'Abena', 'last_name': 'Newcomer', 'admission_date': '2026-12-05',
                                        'dob': '2019-02-01', 'gender': 'Female', 'class_id': str(cid), 'guardian_name': 'Yaw Newcomer',
                                        'guardian_phone': '0244111222', 'status': 'Active'})
    assert r.status_code == 302
    sid = int(r.headers['Location'].rstrip('/').split('/')[-1])
    page = ag.get(f'/students/{sid}').get_data(as_text=True)
    assert 'Abena' in page and 'Edit profile' in page and 'Bill fees' in page
    assert ag.c.get(f'/students/{sid}/edit').status_code == 200
    assert ag.c.get('/modules/admissions').status_code == 200
    # still not allowed: bulk import, BECE index numbers
    assert ag.c.get('/import').status_code == 403
    assert ag.c.get('/students/bece-index').status_code == 403


def test_teacher_still_cannot_register():
    add_user('adm_tchr', 'Teacher'); assert Agent('adm_tchr').c.get('/students/new').status_code == 403
