"""The dashboard's Student status panel draws a pie chart from the status counts."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def test_status_pie_renders():
    add_user('pie_admin', 'Administrator')
    add_student('PIE1', 'A', 'One', 'Primary 1'); add_student('PIE2', 'B', 'Two', 'Primary 1')
    with A.app.app_context():
        c = A.db(); c.execute("UPDATE students SET status='Graduated' WHERE admission_no='PIE2'"); c.commit()
    page = Agent('pie_admin').get('/dashboard').get_data(as_text=True)
    assert 'class="status-pie"' in page and 'conic-gradient(#24a878' in page and '#f0bd36' in page
    assert 'aria-label="Student status: Active' in page
