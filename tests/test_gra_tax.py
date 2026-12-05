"""GRA tax records: monthly PAYE schedule, payments to GRA, annual deduction schedule and per-staff history."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_paye_schedule_payments_and_annual():
    add_user('gra_acct', 'Accountant'); ag = Agent('gra_acct'); tok = ag.token()
    ag.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': 'Esi Badu', 'position': 'Teacher', 'employment_status': 'Active', 'ghana_card': 'GHA-987654321-0', 'tin': 'p0012345678'})
    ag.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': 'Yaw Boadu', 'position': 'Cook', 'employment_status': 'Active'})
    for m in ('2026-10', '2026-11'):
        ag.c.post('/modules/payroll/new', data={'_csrf': tok, 'staff_name': 'Esi Badu', 'pay_month': m, 'basic_salary': '3000', 'allowances': '200', 'payroll_status': 'Approved'})
    ag.c.post('/modules/payroll/new', data={'_csrf': tok, 'staff_name': 'Yaw Boadu', 'pay_month': '2026-11', 'basic_salary': '1000', 'payroll_status': 'Draft'})   # draft: not on the return
    paye = A.paye_for(3200 - 165, '2026-11')
    page = ag.get('/payroll/paye?month=2026-11').get_data(as_text=True)
    assert 'P0012345678' in page and f'{paye:,.2f}' in page and '15 December 2026' in page and 'Yaw Boadu' not in page
    r = ag.c.post('/modules/gra-payments/new', data={'_csrf': tok, 'pay_month': '2026-11', 'payment_type': 'PAYE', 'amount_cedis': str(paye), 'event_date': '2026-12-12', 'reference': 'GRA-7781', 'return_filed': 'Yes'})
    assert r.status_code == 302
    page = ag.get('/payroll/paye?month=2026-11').get_data(as_text=True)
    assert 'GRA-7781' in page and 'Paid' in page and 'marked as filed' in page
    assert ag.get('/payroll/paye?month=2026-11&format=xlsx').data[:2] == b'PK'
    annual = ag.get('/payroll/paye/annual?year=2026').get_data(as_text=True)
    assert '30 April 2027' in annual and f'{2 * 3200:,.2f}' in annual and f'{round(paye * 2, 2):,.2f}' in annual
    assert ag.get('/payroll/paye/annual?year=2026&format=xlsx').data[:2] == b'PK'
    assert f'{paye:,.2f}' in ag.get('/staff/tax/Esi Badu').get_data(as_text=True)
    add_user('gra_teacher', 'Teacher'); assert Agent('gra_teacher').c.get('/payroll/paye').status_code == 403
