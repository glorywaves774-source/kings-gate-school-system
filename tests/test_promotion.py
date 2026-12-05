"""End-of-year promotion: class order, repeaters, Basic 9 graduates, backup, undo."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def cls_of(sid):
    with A.app.app_context():
        r = A.db().execute('SELECT c.name, s.status FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?', (sid,)).fetchone()
        return (r[0], r[1])


def test_order():
    names = ['Basic 9', 'Creche', 'Nursery', 'Kindergarten 1', 'Kindergarten 2', 'Basic 1', 'Basic 6', 'Basic 7']
    classes = [{'id': i, 'name': n} for i, n in enumerate(names)]
    nxt = A.default_next_classes(classes)
    by = {c['name']: c['id'] for c in classes}
    assert nxt[by['Creche']] == by['Nursery'] and nxt[by['Nursery']] == by['Kindergarten 1'] and nxt[by['Kindergarten 2']] == by['Basic 1']
    assert nxt[by['Basic 6']] == by['Basic 7'] and nxt[by['Basic 9']] == 'graduate'


def test_promote_and_undo():
    a = add_student('PR-1', 'Ama', 'Up', 'Basic 3'); b = add_student('PR-2', 'Kofi', 'Stay', 'Basic 3'); c = add_student('PR-3', 'Esi', 'Done', 'Basic 9')
    add_user('pr_admin', 'Administrator'); add_user('pr_teacher', 'Class Teacher', 'Basic 3')
    ag = Agent('pr_admin'); tok = ag.token()
    page = ag.get('/students/promotion').get_data(as_text=True)
    assert 'Promotion plan' in page and f'name="stay_{a}"' in page
    with A.app.app_context():
        classes = A.db().execute('SELECT id,name FROM classes WHERE active=1').fetchall()
    form = {'_csrf': tok, 'academic_year': '2027/2028', 'confirm': 'no'}
    for cid, nxt in A.default_next_classes(classes).items(): form[f'next_{cid}'] = str(nxt) if nxt is not None else 'stay'
    ag.c.post('/students/promotion', data=form)
    assert cls_of(a) == ('Basic 3', 'Active')                       # not confirmed
    form.update({'confirm': 'promote', f'stay_{b}': '1'})
    r = ag.c.post('/students/promotion', data=form, follow_redirects=True)
    assert b'Promotion done for 2027/2028' in r.data
    assert cls_of(a) == ('Basic 4', 'Active') and cls_of(b) == ('Basic 3', 'Active') and cls_of(c) == ('Basic 9', 'Graduated')
    import os
    assert any(f.startswith('before_promotion_') for f in os.listdir(A.backup_dir()))
    ag.c.post('/students/promotion', data={'_csrf': tok, 'action': 'undo'})
    assert cls_of(a) == ('Basic 3', 'Active') and cls_of(c) == ('Basic 9', 'Active')
    assert Agent('pr_teacher').get('/students/promotion').status_code == 403
