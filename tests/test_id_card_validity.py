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
