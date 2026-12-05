"""Dashboard shows staff numbers: total, male, female, teaching and non-teaching."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def _tile(page, label):
    m = re.search(r'<span class="stat-label">' + re.escape(label) + r'</span><strong>(\d+)</strong><small>([^<]*)</small>', page)
    return (int(m.group(1)), m.group(2)) if m else None


def test_staff_tiles():
    add_user('st_admin', 'Administrator'); adm = Agent('st_admin'); tok = adm.token()
    for name, sex, kind, pos, status in (('A One', 'Male', 'Teaching', 'Teacher', 'Active'), ('B Two', 'Female', 'Teaching', 'Teacher', 'On leave'),
                                         ('C Three', 'Female', 'Non-teaching', 'Cook', 'Active'), ('D Four', 'Male', '', 'Class teacher', 'Active'),
                                         ('E Five', 'Male', 'Non-teaching', 'Driver', 'Separated')):
        adm.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': name, 'gender': sex, 'staff_type': kind, 'position': pos, 'employment_status': status})
    page = adm.get('/dashboard').get_data(as_text=True)
    assert _tile(page, 'Staff') == (4, '1 on leave')                                      # the separated driver is not counted
    assert _tile(page, 'Male staff') == (2, '2 teaching · 0 non-teaching')
    assert _tile(page, 'Female staff') == (2, '1 teaching · 1 non-teaching')
    assert _tile(page, 'Teaching staff') == (3, '2 male · 1 female')                      # 'Class teacher' with no type counts as teaching
    assert _tile(page, 'Non-teaching staff') == (1, '0 male · 1 female')
    assert '1 without staff type' in page
    add_user('st_teacher', 'Class Teacher')
    with A.app.app_context(): A.db().execute("UPDATE users SET assigned_class='Basic 1' WHERE username='st_teacher'"); A.db().commit()
    assert 'Male staff' not in Agent('st_teacher').get('/dashboard').get_data(as_text=True)
