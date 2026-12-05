"""BECE results: aggregate rule, entry, import of WAEC-style sheets, analysis, profile and portal link."""
import io
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def test_aggregate_rule():
    g = {'English Language': 2, 'Mathematics': 3, 'Integrated Science': 2, 'Social Studies': 3, 'Religious and Moral Education': 1, 'Computing': 2, 'Career Technology': 4}
    assert A.bece_aggregate(g) == 13                                  # 10 core + best two others (1 + 2)
    assert A.bece_aggregate({k: v for k, v in g.items() if k != 'Mathematics'}) is None   # a core subject missing
    assert A.bece_aggregate({k: g[k] for k in A.BECE_CORE} | {'French': 1}) is None      # only one other
    assert A.current_bece_year(A.date(2026, 12, 5)) == 2027 and A.current_bece_year(A.date(2027, 3, 1)) == 2027


def test_entry_import_analysis_profile():
    a = add_student('BR-1', 'Ama', 'Bright', 'Basic 9'); b = add_student('BR-2', 'Kofi', 'Steady', 'Basic 9')
    with A.app.app_context():
        c = A.db(); c.execute("UPDATE students SET waec_index='0411001007', bece_year=2026 WHERE id=?", (a,)); c.execute("UPDATE students SET waec_index='0411001008', bece_year=2026 WHERE id=?", (b,)); c.commit()
    add_user('br_admin', 'Administrator'); add_user('br_acct', 'Accountant'); add_user('br_t8', 'Class Teacher', 'Basic 8')
    ag = Agent('br_admin'); tok = ag.token()
    page = ag.get('/bece?year=2026').get_data(as_text=True)
    assert 'Ama Bright' in page and 'eresults.waecgh.org' in page and 'data-copy="0411001007"' in page
    # WAEC-style sheet: short subject names, a Ghanaian language, a pending grade, leading zero lost by Excel
    csv = ('Index Number,Candidate Name,ENGLISH LANG.,SOCIAL STUD.,R.M.E.,MATHEMATICS,SCIENCE,CAREER TECH.,C. A. & DESIGN,COMPUTING,LIKPAKPAANL\n'
           '411001007,BRIGHT AMA,2,3,1,1,2,1,P,2,2\n0411001008,STEADY KOFI,6,7,5,8,7,6,6,5,4\n')
    r = ag.c.post('/bece/import?year=2026', data={'_csrf': tok, 'file': (io.BytesIO(csv.encode()), 'results.csv')}, content_type='multipart/form-data', follow_redirects=True)
    assert b'Imported BECE 2026 results for 2 candidates' in r.data
    with A.app.app_context():
        got = {x['subject']: x['grade'] for x in A.db().execute('SELECT subject,grade FROM bece_results WHERE student_id=? AND exam_year=2026', (a,))}
    assert got['Ghanaian Language'] == 2 and got['Creative Arts and Design'] == 0 and got['English Language'] == 2
    prof = ag.get(f'/students/{a}').get_data(as_text=True)
    assert 'BECE results' in prof and 'Check on WAEC portal' in prof and 'class="agg">10<' in prof and 'Pending' in prof   # core 2+3+1+2, best others RME 1 + Career Tech 1
    # a bad grade: nothing imported
    bad = 'Index Number,ENGLISH LANG.\n0411001007,A1\n'
    r = ag.c.post('/bece/import?year=2026', data={'_csrf': tok, 'file': (io.BytesIO(bad.encode()), 'bad.csv')}, content_type='multipart/form-data', follow_redirects=True)
    assert b'Nothing was imported' in r.data
    # manual entry
    form = {'_csrf': tok, 'year': '2026', f'row_{b}': '1'}
    for i, sub in enumerate(A.BECE_SUBJECTS): form[f'g_{b}_{i}'] = '9' if sub == 'French' else ''
    form.update({f'g_{b}_{A.BECE_SUBJECTS.index(s)}': v for s, v in (('English Language', '6'), ('Mathematics', '8'), ('Integrated Science', '7'), ('Social Studies', '7'), ('Computing', '5'))})
    ag.c.post('/bece?year=2026', data=form)
    with A.app.app_context():
        assert A.db().execute("SELECT grade FROM bece_results WHERE student_id=? AND subject='French'", (b,)).fetchone()[0] == 9
    ana = ag.get('/bece/analysis?year=2026').get_data(as_text=True)
    assert 'Candidates with results' in ana and 'Subject by subject' in ana and 'Ama Bright' in ana
    assert Agent('br_acct').get('/bece/analysis?year=2026').status_code == 200 and Agent('br_acct').c.post('/bece?year=2026', data={'_csrf': 'x'}).status_code in (400, 403)
    assert Agent('br_t8').get('/bece').status_code == 403
