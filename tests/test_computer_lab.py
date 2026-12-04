"""Computer laboratory: computers and sessions registers, overview page, navigation link."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401
from datetime import date


def test_computer_lab():
    add_user('lab_admin', 'Administrator'); add_user('lab_st', 'Subject Teacher', 'ST:Basic 7'); add_user('lab_acct', 'Accountant')
    ag = Agent('lab_admin'); tok = ag.token()
    for tag, cond in (('PC-01', 'Working'), ('PC-02', 'Working'), ('PC-03', 'Faulty'), ('PC-04', 'Retired')):
        r = ag.c.post('/modules/lab-computers/new', data={'_csrf': tok, 'asset_tag': tag, 'device_type': 'Desktop', 'condition': cond, 'seat': 'Row 1', 'notes': 'No display' if cond == 'Faulty' else ''})
        assert r.status_code == 302, tag
    today = date.today().isoformat()
    r = ag.c.post('/modules/lab-sessions/new', data={'_csrf': tok, 'class_name': 'Basic 7', 'event_date': today, 'teacher_name': 'Mr ICT', 'topic': 'Typing practice', 'pupils_present': '18'})
    assert r.status_code == 302
    page = ag.get('/computer-lab').get_data(as_text=True)
    assert 'Computers in use' in page and '>3<' in page and 'PC-03' in page and 'No display' in page and 'Typing practice' in page and '18 pupil visits' in page
    assert '🖥 Computer laboratory' in ag.get('/dashboard').get_data(as_text=True)
    st = Agent('lab_st')
    assert st.get('/computer-lab').status_code == 200 and 'Typing practice' in st.get('/computer-lab').get_data(as_text=True)
    assert Agent('lab_acct').get('/computer-lab').status_code == 200   # Accountant has Proprietor-level access
