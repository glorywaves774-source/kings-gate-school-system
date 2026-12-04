"""Phone view (UI standard kit): menu drawer, tab bar per role, phone-only styles."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


def test_phone_navigation_markup_by_role():
    add_user('ph_admin', 'Administrator'); add_user('ph_acct', 'Accountant')
    page = Agent('ph_admin').get('/dashboard').get_data(as_text=True)
    assert 'data-pn-drawer' in page and 'data-pn-main' in page and 'class="pn-open-btn"' in page and 'class="pn-tabbar"' in page
    assert 'phone-nav.js' in page and 'phone.css' in page and '<span>Pupils</span>' in page
    acct = Agent('ph_acct').get('/fees').get_data(as_text=True)
    assert '<span>Invoices</span>' in acct and '<span>Arrears</span>' in acct and '<span>Pupils</span>' not in acct


def test_phone_styles_only_apply_at_phone_width():
    css = (ROOT / 'static' / 'phone.css').read_text()
    body = css.split('@media (max-width:760px){', 1)
    assert len(body) == 2 and body[0].strip().startswith('/*') and css.rstrip().endswith('}')
