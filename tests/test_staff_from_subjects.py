"""Staff & HR filled from the Subjects & Teaching allocation."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_fill_staff_from_subjects():
    add_user('sfs_head', 'Headteacher'); h = Agent('sfs_head')
    for subj, cls, t in (('Mathematics', 'Basic 7', 'Mr. Kofi Owusu'), ('Mathematics', 'Basic 8', 'Kofi Owusu'), ('Science', 'Basic 7', 'Kofi  Owusu'),
                         ('English Language', 'Basic 3', 'Ama Boateng'), ('French', 'Basic 9', '')):
        r = h.c.post('/modules/subjects/new', data={'_csrf': h.token(), 'subject_name': subj, 'class_name': cls, 'teacher_name': t, 'academic_year': '2026/2027', 'term': 'Term 1'})
        assert r.status_code == 302, r.get_data(as_text=True)[:300]
    # Ama is already in HR with a position typed by HR
    h.c.post('/modules/staff/new', data={'_csrf': h.token(), 'full_name': 'Ama Boateng', 'position': 'Senior Teacher', 'employment_status': 'Active'})
    page = h.get('/modules/staff/from-subjects').get_data(as_text=True)
    assert 'Kofi Owusu' in page and '2 teachers found' in page
    assert h.c.post('/modules/staff/from-subjects', data={'_csrf': h.token(), 'confirm': 'yes'}).status_code == 302
    with A.app.app_context():
        staff = {json.loads(p)['full_name']: json.loads(p) for (p,) in A.db().execute("SELECT payload_json FROM school_records WHERE module_key='staff'").fetchall()}
    kofi = staff['Mr. Kofi Owusu'] if 'Mr. Kofi Owusu' in staff else staff['Kofi Owusu']
    assert sum('Owusu' in n for n in staff) == 1                          # one record despite different spellings
    assert kofi['position'] == 'Subject Teacher' and kofi['department'] == 'JHS' and kofi['staff_type'] == 'Teaching'
    assert kofi['subjects_taught'] == 'Mathematics (Basic 7, Basic 8); Science (Basic 7)'
    ama = staff['Ama Boateng']
    assert ama['position'] == 'Senior Teacher' and ama['subjects_taught'] == 'English Language (Basic 3)' and ama['department'] == 'Primary'
    # running it again adds nothing new
    h.c.post('/modules/staff/from-subjects', data={'_csrf': h.token(), 'confirm': 'yes'})
    with A.app.app_context():
        assert A.db().execute("SELECT COUNT(*) FROM school_records WHERE module_key='staff'").fetchone()[0] == len(staff)
