"""WAEC BECE index numbers for Basic 9 pupils: validation, uniqueness, bulk entry, search, import, ID card."""
import io
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def idx(sid):
    with A.app.app_context():
        return A.db().execute('SELECT waec_index FROM students WHERE id=?', (sid,)).fetchone()[0]


def test_validation_rules():
    with A.app.app_context():
        ok = A.clean_waec_index('0301234 056 26', 'Basic 9', 'Active')
        assert ok == ('030123405626', None)
        assert 'Basic 9' in A.clean_waec_index('030123405626', 'Basic 8', 'Active')[1]
        assert A.clean_waec_index('030123405626', 'Basic 8', 'Graduated')[1] is None         # past candidates
        assert '10 digits' in A.clean_waec_index('12345', 'Basic 9', 'Active')[1]
        assert '10 digits' in A.clean_waec_index('03012340562A', 'Basic 9', 'Active')[1]
        assert 'examination year' in A.clean_waec_index('030123405699', 'Basic 9', 'Active')[1]
        assert A.clean_waec_index('0411001007', 'Basic 9', 'Active') == ('0411001007', None)   # current 10-digit format


def test_bulk_entry_search_and_card():
    a = add_student('BC-1', 'Ama', 'Candidate', 'Basic 9'); b = add_student('BC-2', 'Kofi', 'Candidate', 'Basic 9'); c = add_student('BC-3', 'Yaw', 'Younger', 'Basic 8')
    add_user('bc_admin', 'Administrator'); add_user('bc_teacher', 'Class Teacher', 'Basic 9')
    ag = Agent('bc_admin'); tok = ag.token()
    page = ag.get('/students/bece-index').get_data(as_text=True)
    assert f'name="w_{a}"' in page and f'name="w_{b}"' in page and f'name="w_{c}"' not in page
    # duplicates in one form: nothing saved
    r = ag.c.post('/students/bece-index', data={'_csrf': tok, f'w_{a}': '030123400126', f'w_{b}': '030123400126'}, follow_redirects=True)
    assert b'also typed for' in r.data and idx(a) is None
    ag.c.post('/students/bece-index', data={'_csrf': tok, f'w_{a}': '0301234 001 26', f'w_{b}': '030123400226'})
    assert (idx(a), idx(b)) == ('030123400126', '030123400226')
    # swapping two numbers works
    ag.c.post('/students/bece-index', data={'_csrf': tok, f'w_{a}': '030123400226', f'w_{b}': '030123400126'})
    assert (idx(a), idx(b)) == ('030123400226', '030123400126')
    assert 'Ama Candidate' in ag.get('/students?q=030123400226').get_data(as_text=True)
    assert 'BECE index' in ag.get(f'/students/{a}/id-card').get_data(as_text=True)
    assert '030123400226' in ag.get(f'/students/{a}').get_data(as_text=True)
    assert Agent('bc_teacher').get('/students/bece-index').status_code == 403


def test_import_with_index():
    add_user('bc_imp', 'Administrator'); ag = Agent('bc_imp'); tok = ag.token()
    csv = ('First Name,Last Name,Admission Date,Class,BECE Index Number\n'
           'Imp,Nine,2026-09-01,Basic 9,030123409926\nImp,Eight,2026-09-01,Basic 8,030123409826\n')
    page = ag.c.post('/import', data={'_csrf': tok, 'action': 'preview', 'file': (io.BytesIO(csv.encode()), 'k.csv')}, content_type='multipart/form-data').get_data(as_text=True)
    assert 'only be recorded for Basic 9' in page
    ag.c.post('/import', data={'_csrf': tok, 'action': 'confirm'})
    with A.app.app_context():
        assert A.db().execute("SELECT waec_index FROM students WHERE last_name='Nine' AND first_name='Imp'").fetchone()[0] == '030123409926'
