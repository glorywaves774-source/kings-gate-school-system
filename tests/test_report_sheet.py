"""Pupil's report sheet: 40% class score / 60% exam, positions, attendance, conduct, requirements and fees."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def rec(key, p, sid=None, cls=None):
    with A.app.app_context():
        c = A.db(); c.execute("INSERT INTO school_records(module_key,title,payload_json,student_id,class_name,event_date) VALUES(?,?,?,?,?,?)",
                              (key, key, json.dumps(p), sid, cls, p.get('event_date') or p.get('start_date'))); c.commit()


def mark(sid, cls, subj, typ, score, mx):
    rec('assessments', {'student_id': sid, 'class_name': cls, 'subject_name': subj, 'assessment_type': typ, 'assessment_name': typ,
                        'event_date': '2040-10-01', 'academic_year': '2040', 'term': 'Term 1', 'score': score, 'maximum_score': mx}, sid, cls)


def test_levels_and_dates():
    assert A.sheet_level('Kindergarten') == 'KG LEVEL' and A.sheet_level('Nursery') == 'NURSERY'
    assert A.sheet_level('Primary 2') == 'LOWER PRIMARY' and A.sheet_level('Primary 5') == 'UPPER PRIMARY' and A.sheet_level('JHS 3') == 'J.H.S'
    assert A._long_date('2026-12-15') == '15TH DECEMBER, 2026' and A._long_date('2027-01-04') == '4TH JANUARY, 2027'
    assert A._long_date('2026-12-02') == '2ND DECEMBER, 2026' and A._ordinal(11) == '11th' and A._ordinal(22) == '22nd'


def test_sheet_contents():
    add_user('rs_admin', 'Administrator')
    a = add_student('RS1', 'Ama', 'Top', 'Kindergarten'); b = add_student('RS2', 'Kofi', 'Next', 'Kindergarten')
    rec('terms', {'academic_year': '2040', 'term': 'Term 1', 'start_date': '2040-09-01', 'end_date': '2040-12-15', 'term_status': 'Closed',
                  'requirements': 'G. 1 CAKE OF SOAP\nH. 1 TOILET ROLL'})
    rec('terms', {'academic_year': '2040', 'term': 'Term 2', 'start_date': '2041-01-04', 'end_date': '2041-04-01', 'term_status': 'Upcoming'})
    mark(a, 'Kindergarten', 'Literacy', 'Classwork', 18, 20); mark(a, 'Kindergarten', 'Literacy', 'Examination', 80, 100)   # 36 + 48 = 84
    mark(b, 'Kindergarten', 'Literacy', 'Classwork', 10, 20); mark(b, 'Kindergarten', 'Literacy', 'Examination', 50, 100)   # 20 + 30 = 50
    for d, st in (('2040-10-01', 'Present'), ('2040-10-02', 'Late'), ('2040-10-03', 'Absent'), ('2041-02-01', 'Present')):
        rec('attendance', {'student_id': a, 'class_name': 'Kindergarten', 'event_date': d, 'attendance_status': st}, a, 'Kindergarten')
    rec('conduct', {'student_id': a, 'class_name': 'Kindergarten', 'academic_year': '2040', 'term': 'Term 1', 'conduct': 'Very respectful'}, a, 'Kindergarten')
    with A.app.app_context():
        c = A.db()
        c.execute("INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date) VALUES('RS-I1',?,'2040','Term 1','Fees',600,0,'2040-10-01')", (a,))
        c.execute("INSERT INTO fees(receipt_no,student_id,amount,payment_date,payment_method,purpose,received_by) VALUES('RS-R1',?,450,'2040-10-02','Cash','RS-I1','x')", (a,))
        c.execute("INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date) VALUES('RS-I2',?,'2040','Term 2','Fees',650,50,'2041-01-20')", (a,))
        c.commit()
        s = c.execute("SELECT s.*,c.name class_name FROM students s JOIN classes c ON c.id=s.class_id WHERE s.id=?", (a,)).fetchone()
        r = A._report_sheet(s, '2040', 'Term 1')
    lit = next(x for x in r['subjects'] if x['name'] == 'Literacy')
    assert round(lit['class'], 1) == 36.0 and round(lit['exam'], 1) == 48.0 and round(lit['total'], 1) == 84.0 and lit['position'] == '1st'
    assert [x['name'] for x in r['subjects']] == ['Literacy', 'Numeracy', 'Creative Arts']       # KG defaults, blank rows kept
    assert r['position'] == '1st' and r['roll'] >= 2 and r['level'] == 'KG LEVEL' and r['term_word'] == 'FIRST'
    assert r['closes'] == '15TH DECEMBER, 2040' and r['begins'] == '4TH JANUARY, 2041'
    assert (r['attended'], r['days']) == (2, 3) and r['conduct'] == 'Very respectful'
    assert r['requirements'] == ['G. 1 CAKE OF SOAP', 'H. 1 TOILET ROLL']
    assert r['arrears'] == 150.0 and r['next_fees'] == 600.0 and r['fees_total'] == 750.0

    ag = Agent('rs_admin')
    page = ag.get(f'/students/{a}/transcript?period=2040|Term+1').get_data(as_text=True)
    assert 'PUPIL’S REPORT SHEET' in page and '(KG LEVEL)' in page and '84.0' in page and 'Very respectful' in page and '750.00' in page
    batch = ag.get('/reports/report-sheets?class_name=Kindergarten&academic_year=2040&term=Term+1').get_data(as_text=True)
    assert batch.count('class="report-sheet') >= 2
