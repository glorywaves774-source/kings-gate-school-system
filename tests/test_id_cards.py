"""ID cards for students and staff carry their details; access is limited."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401


def test_student_and_staff_cards():
    sid = add_student('IDC-001', 'Ama', 'Card', 'Basic 6'); other = add_student('IDC-002', 'Kofi', 'Elsewhere', 'Basic 2')
    with A.app.app_context():
        c = A.db()
        c.execute("UPDATE students SET dob='2014-05-09', gender='Female', residence='Boarding', guardian_name='Mrs Card', guardian_phone='0244000111' WHERE id=?", (sid,))
        c.execute("INSERT INTO school_records(module_key,title,payload_json) VALUES('staff','Mr Teacher',?)",
                  (json.dumps({'full_name': 'Kwesi Teacher', 'staff_number': 'STF-9', 'position': 'Class Teacher', 'department': 'Primary', 'phone': '0200000000', 'employment_status': 'Active'}),))
        c.execute("INSERT INTO school_records(module_key,title,payload_json) VALUES('staff','Gone',?)",
                  (json.dumps({'full_name': 'Left School', 'position': 'Cook', 'employment_status': 'Separated'}),))
        c.commit()
        b6 = c.execute("SELECT id FROM classes WHERE name='Basic 6'").fetchone()['id']
    add_user('idc_admin', 'Administrator'); add_user('idc_teacher', 'Class Teacher', 'Basic 6'); add_user('idc_acct', 'Accountant')
    ag = Agent('idc_admin')
    one = ag.get(f'/students/{sid}/id-card').get_data(as_text=True)
    for text in ('STUDENT IDENTITY CARD', 'Ama Card', 'IDC-001', 'Basic 6 · Sapphire', '09 May 2014', 'Female', 'Boarding student', 'Mrs Card', '0244000111', 'Valid until', '--stripe:#0F52BA'):
        assert text in one, text
    batch = ag.get(f'/id-cards/students?class_id={b6}').get_data(as_text=True)
    assert 'IDC-001' in batch and 'IDC-002' not in batch
    staff = ag.get('/id-cards/staff').get_data(as_text=True)
    assert 'STAFF IDENTITY CARD' in staff and 'Kwesi Teacher' in staff and 'STF-9' in staff and 'Left School' not in staff
    assert Agent('idc_teacher').get(f'/students/{sid}/id-card').status_code == 403 and Agent('idc_teacher').get('/id-cards/staff').status_code == 403
    assert Agent('idc_acct').get(f'/students/{sid}/id-card').status_code == 200 and Agent('idc_acct').get('/id-cards/staff').status_code == 200
    assert A._card_validity(A.date(2026, 12, 4))[1] == '31 Jul 2027' and A._card_validity(A.date(2027, 3, 1))[1] == '31 Jul 2027'
