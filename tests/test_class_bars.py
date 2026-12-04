"""Class bars get their own colours, and deleted default classes are not re-created on restart."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, Agent  # noqa: F401


def test_each_class_bar_has_a_colour():
    add_user('cb_admin', 'Administrator')
    page = Agent('cb_admin').get('/dashboard').get_data(as_text=True)
    assert 'bar-fill bar-c0' in page and 'bar-fill bar-c1' in page and 'bar-fill bar-c5' in page


def test_deleted_default_class_stays_deleted():
    with A.app.app_context():
        c = A.db(); c.execute("UPDATE students SET class_id=NULL WHERE class_id=(SELECT id FROM classes WHERE name='Creche')")
        c.execute("DELETE FROM classes WHERE name='Creche'"); c.commit()
    A.init_db()
    with A.app.app_context():
        assert A.db().execute("SELECT 1 FROM classes WHERE name='Creche'").fetchone() is None
