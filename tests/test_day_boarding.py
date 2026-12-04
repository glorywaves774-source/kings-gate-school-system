"""Day and boarding status: recorded on students, set in bulk, filtered, imported, and shown on the dashboard."""
import io
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def res(sid):
    with A.app.app_context():
        return A.db().execute('SELECT residence FROM students WHERE id=?', (sid,)).fetchone()[0]


def test_day_boarding_flow():
    add_user('db_admin', 'Administrator'); add_user('db_acct', 'Accountant')
    a = add_student('DB1', 'Day', 'One', 'Basic 3'); b = add_student('DB2', 'Board', 'Two', 'Basic 3'); c = add_student('DB3', 'None', 'Three', 'Basic 3')
    ag = Agent('db_admin'); tok = ag.token()
    with A.app.app_context():
        cid = A.db().execute("SELECT id FROM classes WHERE name='Basic 3'").fetchone()['id']
    page = ag.get(f'/students/day-boarding?class_id={cid}').get_data(as_text=True)
    assert f'name="r_{a}"' in page
    ag.c.post('/students/day-boarding', data={'_csrf': tok, 'class_id': str(cid), f'r_{a}': 'Day', f'r_{b}': 'Boarding', f'r_{c}': ''})
    assert (res(a), res(b), res(c)) == ('Day', 'Boarding', None)
    r = ag.c.post('/students/day-boarding', data={'_csrf': tok, 'class_id': str(cid), f'r_{a}': 'Weekly'}, follow_redirects=True)
    assert res(a) == 'Day'   # invalid value refused
    assert Agent('db_acct').get('/students/day-boarding').status_code == 403

    # list filter
    lst = ag.get('/students?residence=Boarding').get_data(as_text=True)
    assert f'href="/students/{b}"' in lst and f'href="/students/{a}"' not in lst

    # dashboard tiles
    dash = ag.get('/dashboard').get_data(as_text=True)
    assert 'Day students' in dash and 'Boarding students' in dash and 'residence=Boarding' in dash and 'no day or boarding status yet' in dash

    # edit form saves it
    with A.app.app_context():
        s = A.db().execute('SELECT * FROM students WHERE id=?', (c,)).fetchone()
    form = {k: (s[k] or '') for k in ('first_name', 'last_name', 'admission_date', 'status', 'admission_no')}
    form.update({'_csrf': tok, 'class_id': str(cid), 'residence': 'Boarding', 'gender': '', 'nationality': 'Ghanaian'})
    ag.c.post(f'/students/{c}/edit', data=form)
    assert res(c) == 'Boarding'


def test_import_reads_day_or_boarding():
    add_user('db_imp', 'Administrator'); ag = Agent('db_imp'); tok = ag.token()
    csv = 'First Name,Last Name,Admission Date,Class,Day or Boarding\nImp,Day,2026-09-01,Basic 4,Day\nImp,Board,2026-09-01,Basic 4,boarder\nImp,Bad,2026-09-01,Basic 4,sometimes\n'
    r = ag.c.post('/import', data={'_csrf': tok, 'action': 'preview', 'file': (io.BytesIO(csv.encode()), 'kids.csv')}, content_type='multipart/form-data')
    page = r.get_data(as_text=True)
    assert 'Day or Boarding must be Day or Boarding' in page
    ag.c.post('/import', data={'_csrf': tok, 'action': 'confirm'})
    with A.app.app_context():
        got = {r['last_name']: r['residence'] for r in A.db().execute("SELECT last_name,residence FROM students WHERE first_name='Imp'")}
    assert got == {'Day': 'Day', 'Board': 'Boarding'}


def test_top_tiles_show_day_and_boarder_counts():
    add_user('db_tiles', 'Administrator')
    dash = Agent('db_tiles').get('/dashboard').get_data(as_text=True)
    assert dash.count('class="tile-split"') == 2 and 'New this month <b>' in dash and '♂ Boys <b>' in dash   # only on the Day and Boarding tiles
    assert '⌂ Boarders <b>' not in dash
