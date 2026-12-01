"""Login page guidance (v14.6): no pointer to where first-time credentials are written down, and a clear
hint when someone types an email address instead of a username."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Same fresh-database setup and teardown as the other test modules.
from test_v3 import A as school_app, setup_module, teardown_module  # noqa: F401

HINT = 'Sign in with your username, not your email address. Your system administrator can tell you your username.'


def _client():
    return school_app.app.test_client()


def test_login_page_does_not_point_to_initial_credentials():
    page = _client().get('/login').get_data(as_text=True)
    assert 'README' not in page
    assert 'Forgotten your username or password' in page


def test_email_typed_as_username_gets_a_hint():
    response = _client().post('/login', data={'username': 'someone.unknown@example.com', 'password': 'wrong-password-1'})
    page = response.get_data(as_text=True)
    assert 'Invalid username or password.' in page
    assert HINT in page


def test_plain_username_failure_has_no_email_hint():
    response = _client().post('/login', data={'username': 'not-a-user', 'password': 'wrong-password-1'})
    page = response.get_data(as_text=True)
    assert 'Invalid username or password.' in page
    assert HINT not in page


def test_hint_does_not_depend_on_whether_the_account_exists():
    # The same answer for an address that could never exist, so the hint reveals nothing about real accounts.
    a = _client().post('/login', data={'username': 'a@b.c', 'password': 'x' * 13}).get_data(as_text=True)
    b = _client().post('/login', data={'username': 'zz@zz.zz', 'password': 'x' * 13}).get_data(as_text=True)
    assert (HINT in a) and (HINT in b)
