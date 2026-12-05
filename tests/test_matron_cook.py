"""Matron / Cook role: boarders list, stores and calendar, nothing else."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_matron_cook_access():
    with A.app.app_context():
        conn = A.db()
        cid = conn.execute("SELECT id FROM classes WHERE name='Basic 4'").fetchone()[0]
        conn.execute("INSERT INTO students(admission_no,first_name,last_name,gender,admission_date,class_id,status,residence,guardian_name,guardian_phone) VALUES('MC-1','Abena','Boarder','Female','2026-09-01',?,'Active','Boarding','Mama Boarder','0244000111')", (cid,))
        conn.commit()
    assert 'Matron / Cook' in A.ASSIGNABLE_ROLES
    add_user('mc_cook', 'Matron / Cook'); m = Agent('mc_cook')
    r = m.c.get('/boarders'); page = r.get_data(as_text=True)
    assert r.status_code == 200 and 'Abena Boarder' in page and '0244000111' in page
    assert m.c.get('/modules/inventory').status_code == 200 and m.c.get('/modules/calendar').status_code == 200
    for url in ('/students', '/fees', '/modules/payroll', '/modules/staff', '/users'):
        assert m.c.get(url).status_code in (302, 403), url
    with A.app.app_context(), A.app.test_request_context():
        u = A.db().execute("SELECT * FROM users WHERE username='mc_cook'").fetchone()
        assert A.home_url(u) == '/boarders'
    add_user('mc_tchr', 'Teacher'); assert Agent('mc_tchr').c.get('/boarders').status_code == 403


def test_position_suggests_matron_cook():
    assert A.staff_access_suggestion({'position': 'Cook / Caterer'}, [])[0] == 'Matron / Cook'
    assert A.staff_access_suggestion({'position': 'Matron'}, [])[0] == 'Matron / Cook'
