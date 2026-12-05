"""SSNIT records: 18.5% split into worker 5.5% / employer 13% and Tier 1 13.5% / Tier 2 5%, insurable limits, schedule and payments."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_ssnit_figures():
    f = A.ssnit_figures(1500, '2026-11')                       # SSNIT's own example: 5.5% = 82.50, 13% = 195.00, 18.5% = 277.50
    assert (f['ssnit_employee'], f['ssnit_employer'], f['ssnit_total']) == (82.5, 195.0, 277.5)
    assert (f['ssnit_tier1'], f['ssnit_tier2']) == (202.5, 75.0)
    assert A.ssnit_figures(500, '2026-03')['ssnit_insurable'] == 587.80              # raised to the 2026 minimum
    assert A.ssnit_figures(80000, '2026-03')['ssnit_tier1'] == 9315.0                # capped: SSNIT's maximum Tier 1 contribution
    assert A.ssnit_figures(500, '2025-06')['ssnit_insurable'] == 539.19 and A.ssnit_figures(500, '2027-01')['ssnit_insurable'] == 587.80


def test_ssnit_schedule_and_payments():
    add_user('ss_acct', 'Accountant'); ag = Agent('ss_acct'); tok = ag.token()
    r = ag.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': 'Kofi Mensah', 'position': 'Teacher', 'employment_status': 'Active', 'ssnit_number': 'c0 1234567890', 'ghana_card': 'GHA-12345'})
    assert 'GHA-123456789-0' in r.get_data(as_text=True)                                # wrong Ghana Card format refused
    ag.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': 'Kofi Mensah', 'position': 'Teacher', 'employment_status': 'Active', 'ssnit_number': 'c0 1234567890', 'ghana_card': 'gha-123456789-0'})
    ag.c.post('/modules/payroll/new', data={'_csrf': tok, 'staff_name': 'Kofi Mensah', 'pay_month': '2026-11', 'basic_salary': '1500', 'payroll_status': 'Approved'})
    with A.app.app_context():
        p = json.loads(A.db().execute("SELECT payload_json FROM school_records WHERE module_key='payroll'").fetchone()[0])
    assert p['ssnit_employee'] == 82.5 and p['ssnit_tier1'] == 202.5 and p['ssnit_tier2'] == 75.0
    page = ag.get('/payroll/ssnit?month=2026-11').get_data(as_text=True)
    assert 'C01234567890' in page and 'GHA-123456789-0' in page and '277.50' in page and '14 December 2026' in page
    r = ag.c.post('/modules/ssnit-payments/new', data={'_csrf': tok, 'pay_month': '2026-11', 'scheme': 'Tier 1 – SSNIT', 'amount_cedis': '202.50', 'event_date': '2026-12-10', 'reference': 'SSN-889'})
    assert r.status_code == 302
    page = ag.get('/payroll/ssnit?month=2026-11').get_data(as_text=True)
    assert 'SSN-889' in page and 'Paid' in page
    assert ag.get('/payroll/ssnit?month=2026-11&format=xlsx').data[:2] == b'PK'
    assert '202.50' in ag.get('/staff/ssnit/Kofi Mensah').get_data(as_text=True)
    add_user('ss_teacher', 'Teacher'); assert Agent('ss_teacher').c.get('/payroll/ssnit').status_code == 403
