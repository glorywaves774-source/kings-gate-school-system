"""Automatic PAYE from GRA bands and the salary bank advice."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_paye_bands():
    # 2026 bands (from Sept 2026): 588 free, 80 @5%, 100 @10%, 2900 @17.5%, 16000 @25%, 30332 @30%, rest 35%
    assert A.paye_for(588, '2026-11') == 0
    assert A.paye_for(1000, '2026-11') == round(80 * .05 + 100 * .10 + 232 * .175, 2) == 54.6       # GRA example: GH¢54.60
    assert A.paye_for(3000, '2026-11') == 404.6                                                       # GRA example: GH¢404.60
    assert A.paye_for(5000, '2026-11') == 854.5
    assert A.paye_for(1000, '2026-08') == 65.75                                                        # old bands: GH¢65.75
    assert A.paye_for(60000, '2026-11') == round(80*.05 + 100*.1 + 2900*.175 + 16000*.25 + 30332*.3 + 10000*.35, 2)


def test_payroll_auto_paye_and_bank_advice():
    add_user('py_acct', 'Accountant'); ag = Agent('py_acct'); tok = ag.token()
    r = ag.c.post('/modules/staff/new', data={'_csrf': tok, 'full_name': 'Mary Teacher', 'position': 'Teacher', 'employment_status': 'Active',
                                               'bank_name': 'GCB Bank', 'bank_branch': 'Saboba', 'account_name': 'Mary Teacher', 'account_number': '1234567890'})
    assert r.status_code == 302
    r = ag.c.post('/modules/payroll/new', data={'_csrf': tok, 'staff_name': 'Mary Teacher', 'pay_month': '2026-11', 'basic_salary': '3000', 'allowances': '200', 'payroll_status': 'Approved'})
    assert r.status_code == 302
    with A.app.app_context():
        p = json.loads(A.db().execute("SELECT payload_json FROM school_records WHERE module_key='payroll'").fetchone()[0])
    assert p['paye_auto'] and p['chargeable_income'] == 3200 - 165 and p['income_tax'] == A.paye_for(3035, '2026-11')
    assert p['net_pay'] == round(3200 - 165 - p['income_tax'], 2)
    page = ag.get('/payroll/bank-advice?month=2026-11').get_data(as_text=True)
    assert 'GCB Bank' in page and '1234567890' in page and 'SALARY PAYMENT FOR NOVEMBER 2026' in page
