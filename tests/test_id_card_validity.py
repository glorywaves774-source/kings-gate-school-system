"""ID card validity: staff three years, pupils until the end of their stage."""
import sys
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, setup_module, teardown_module  # noqa: F401


def test_staff_three_years():
    assert A._staff_card_validity(date(2026, 12, 5)) == ('05 Dec 2026', '04 Dec 2029')
    assert A._staff_card_validity(date(2028, 2, 29))[1] == '27 Feb 2031'


def test_pupils_until_end_of_stage():
    d = date(2026, 12, 5)                      # school year 2026/2027 ends 31 Jul 2027
    v = lambda c: A._student_card_validity(c, d)[1]
    assert v('Basic 9') == '31 Jul 2027' and v('Basic 7') == '31 Jul 2029'
    assert v('Basic 6') == '31 Jul 2027' and v('Basic 1') == '31 Jul 2032'
    assert v('Kindergarten 2') == '31 Jul 2027' and v('Nursery') == '31 Jul 2029'
    assert v('') == '31 Jul 2027' and v(None) == '31 Jul 2027'
    assert A._student_card_validity('Basic 3', date(2027, 9, 10))[1] == '31 Jul 2031'   # next school year


def test_dates_kept_on_reprint_and_renewed_when_due():
    from datetime import timedelta
    with A.app.app_context():
        conn = A.db()
        conn.execute("DELETE FROM id_card_issues")
        cid = conn.execute("SELECT id FROM classes WHERE name='Basic 6'").fetchone()[0]
        sid = conn.execute("INSERT INTO students(admission_no,first_name,last_name,gender,admission_date,class_id,status) VALUES('IDC-1','Ama','Card','Female','2026-09-01',?,'Active')", (cid,)).lastrowid
        conn.commit()
        first = A.card_dates('student', sid, 'Basic 6', date(2026, 12, 5))
        assert first == ('05 Dec 2026', '31 Jul 2027')
        assert A.card_dates('student', sid, 'Basic 6', date(2027, 3, 1)) == first          # reprint: same dates
        assert sid not in A.cards_due(date(2027, 3, 1))['students']
        assert sid in A.cards_due(date(2027, 7, 10))['students']                           # expires within a month
        # moved up to JHS: due straight away, and the new card runs to the end of Basic 9
        b7 = conn.execute("SELECT id FROM classes WHERE name='Basic 7'").fetchone()[0]
        conn.execute('UPDATE students SET class_id=? WHERE id=?', (b7, sid)); conn.commit()
        assert sid in A.cards_due(date(2027, 9, 10))['students']
        assert A.card_dates('student', sid, 'Basic 7', date(2027, 9, 10)) == ('10 Sep 2027', '31 Jul 2030')
        assert sid not in A.cards_due(date(2027, 9, 11))['students']
        # staff: three years, kept on reprint, renewed when due
        A.card_dates('staff', 9001, today=date(2026, 12, 5))
        assert A.card_dates('staff', 9001, today=date(2028, 6, 1)) == ('05 Dec 2026', '04 Dec 2029')
        assert A.card_dates('staff', 9001, today=date(2029, 11, 20)) == ('20 Nov 2029', '19 Nov 2032')
