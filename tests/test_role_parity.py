"""The Accountant can open everything the Proprietor can, and keeps its own fee powers."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_accountant_matches_proprietor():
    add_user('acc_prop', 'Proprietor'); add_user('acc_acct', 'Accountant')
    prop, acct = Agent('acc_prop'), Agent('acc_acct')
    paths = [str(r.rule) for r in A.app.url_map.iter_rules() if 'GET' in r.methods and not r.arguments and not str(r.rule).startswith(('/static', '/sync'))]
    paths += [f'/modules/{k}' for k in A.MODULES]
    gaps = [p for p in paths if prop.get(p).status_code == 200 and acct.get(p).status_code != 200]
    assert gaps == [], gaps
    assert acct.get('/fees/new').status_code == 200 and acct.get('/invoices/new').status_code == 200   # still records payments
    assert acct.get('/', follow_redirects=False).headers['Location'].endswith('/dashboard')
