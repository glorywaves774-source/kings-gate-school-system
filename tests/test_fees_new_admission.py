"""New admission fees: different fee items for newly admitted and continuing pupils, set for all classes at once."""
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401

YEAR = '2030/2031'


def _pupil(first, admitted, cls='Basic 3'):
    with A.app.app_context():
        conn = A.db()
        cid = conn.execute('SELECT id FROM classes WHERE name=?', (cls,)).fetchone()[0]
        cur = conn.execute("INSERT INTO students(admission_no,first_name,last_name,gender,admission_date,class_id,status) VALUES(?,?,?,?,?,?,'Active')",
                           ('AF-' + first, first, 'Fee', 'Female', admitted, cid))
        conn.commit(); return cur.lastrowid


def _invoice(sid, term='Term 1'):
    with A.app.app_context():
        return A.db().execute('SELECT * FROM fee_invoices WHERE student_id=? AND academic_year=? AND term=?', (sid, YEAR, term)).fetchone()


def test_admission_fees_page_and_billing():
    add_user('af_acct', 'Accountant'); ag = Agent('af_acct'); tok = ag.token()
    # tuition for everyone, set the usual way
    ag.c.post('/modules/fee-structure/new', data={'_csrf': tok, 'class_name': 'Basic 3', 'academic_year': YEAR, 'term': 'Term 1', 'item_name': 'Tuition', 'amount_cedis': '500', 'payer': 'All pupils'})
    # a new-admission item for every class at once, and a continuing-only item for one class
    with A.app.app_context():
        classes = A.db().execute('SELECT id,name FROM classes WHERE active=1').fetchall()
    b3 = next(c['id'] for c in classes if c['name'] == 'Basic 3')
    r = ag.c.post('/fees/admission-fees', data={'_csrf': tok, 'academic_year': YEAR, 'term': 'Term 1', 'item_name': 'Admission fee', 'payer': 'New admissions only', 'amount_all': '200', f'amount_{b3}': '250'})
    assert r.status_code == 302
    ag.c.post('/fees/admission-fees', data={'_csrf': tok, 'academic_year': YEAR, 'term': 'Term 1', 'item_name': 'PTA levy', 'payer': 'Continuing pupils only', f'amount_{b3}': '30'})
    with A.app.app_context():
        items = [json.loads(x[0]) for x in A.db().execute("SELECT payload_json FROM school_records WHERE module_key='fee-structure'").fetchall()]
    adm = [p for p in items if p['item_name'] == 'Admission fee' and p['academic_year'] == YEAR]
    assert len(adm) == len(classes) and next(p for p in adm if p['class_name'] == 'Basic 3')['amount_cedis'] == 250
    # saving again updates instead of duplicating
    ag.c.post('/fees/admission-fees', data={'_csrf': tok, 'academic_year': YEAR, 'term': 'Term 1', 'item_name': 'admission  fee', 'payer': 'New admissions only', f'amount_{b3}': '260'})
    with A.app.app_context():
        rows = [json.loads(x[0]) for x in A.db().execute("SELECT payload_json FROM school_records WHERE module_key='fee-structure'").fetchall()]
    b3_adm = [p for p in rows if p['item_name'].lower().split() == ['admission', 'fee'] and p['class_name'] == 'Basic 3' and p['academic_year'] == YEAR]
    assert len(b3_adm) == 1 and b3_adm[0]['amount_cedis'] == 260
    page = ag.get(f'/fees/admission-fees?academic_year={YEAR}&term=Term+1').get_data(as_text=True)
    assert 'Admission fee' in page and '760.00' in page and '530.00' in page          # Basic 3: new 500+260, continuing 500+30

    newbie = _pupil('Newbie', '2030-08-20')
    oldie = _pupil('Oldie', '2027-09-10')
    r = ag.c.post('/fees/generate', data={'_csrf': tok, 'class_name': 'Basic 3', 'academic_year': YEAR, 'term': 'Term 1'})
    assert r.status_code == 200 and 'Newbie Fee' in r.get_data(as_text=True)
    n, o = _invoice(newbie), _invoice(oldie)
    assert n['amount'] == 760 and n['new_admission'] == 1 and 'new admission' in n['description'] and 'Admission fee' in n['description']
    assert o['amount'] == 530 and o['new_admission'] == 0 and 'Admission fee' not in o['description']
    # next term the new pupil is a continuing pupil
    ag.c.post('/modules/fee-structure/new', data={'_csrf': tok, 'class_name': 'Basic 3', 'academic_year': YEAR, 'term': 'Term 2', 'item_name': 'Tuition', 'amount_cedis': '500'})
    ag.c.post('/fees/admission-fees', data={'_csrf': tok, 'academic_year': YEAR, 'term': 'Term 2', 'item_name': 'Admission fee', 'payer': 'New admissions only', f'amount_{b3}': '250'})
    ag.c.post('/fees/generate', data={'_csrf': tok, 'class_name': 'Basic 3', 'academic_year': YEAR, 'term': 'Term 2'})
    assert _invoice(newbie, 'Term 2')['amount'] == 500 and _invoice(newbie, 'Term 2')['new_admission'] == 0


def test_bill_one_pupil_just_admitted():
    add_user('af_admin', 'Administrator'); ag = Agent('af_admin'); tok = ag.token()
    late = _pupil('Latecomer', '2030-10-02')
    assert 'Bill fees' in ag.get(f'/students/{late}').get_data(as_text=True)
    assert 'Billing one pupil' in ag.get(f'/fees/generate?student_id={late}').get_data(as_text=True)
    r = ag.c.post('/fees/generate', data={'_csrf': tok, 'student_id': late, 'academic_year': YEAR, 'term': 'Term 1'})
    assert r.status_code == 302 and f'/students/{late}' in r.headers['Location']
    assert _invoice(late)['amount'] == 760 and _invoice(late)['new_admission'] == 1
    r = ag.c.post('/fees/generate', data={'_csrf': tok, 'student_id': late, 'academic_year': YEAR, 'term': 'Term 1'}, follow_redirects=True)
    assert 'already has term fees' in r.get_data(as_text=True)


def test_access_and_old_items_count_for_everyone():
    add_user('af_teacher', 'Teacher'); assert Agent('af_teacher').c.get('/fees/admission-fees').status_code == 403
    add_user('af_prop', 'Proprietor'); assert Agent('af_prop').c.get('/fees/admission-fees').status_code == 200
    assert A.fee_payer({}) == 'All pupils' and A.fee_payer({'payer': 'nonsense'}) == 'All pupils'
    assert A.academic_year_start('2026/2027') == 2026 and A.academic_year_start('next year') is None
