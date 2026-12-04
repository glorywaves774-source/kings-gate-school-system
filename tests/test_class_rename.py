"""Primary 1-6 -> Basic 1-6 and JHS 1-3 -> Basic 7-9, everywhere class names are stored."""
import json
import sqlite3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, setup_module, teardown_module  # noqa: F401


def test_old_names_are_renamed_everywhere():
    conn = sqlite3.connect(A.DB_PATH)
    # an old database: Primary 5 exists instead of Basic 5; JHS 2 exists alongside Basic 8 (merge case)
    conn.execute("DELETE FROM classes WHERE name='Basic 5'")
    conn.execute("INSERT INTO classes(name) VALUES('Primary 5')"); p5 = conn.execute("SELECT id FROM classes WHERE name='Primary 5'").fetchone()[0]
    conn.execute("INSERT INTO classes(name) VALUES('JHS 2')"); j2 = conn.execute("SELECT id FROM classes WHERE name='JHS 2'").fetchone()[0]
    b8 = conn.execute("SELECT id FROM classes WHERE name='Basic 8'").fetchone()[0]
    conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id) VALUES('RN1','A','Five','2026-01-01',?)", (p5,))
    conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id) VALUES('RN2','B','Jhs','2026-01-01',?)", (j2,))
    conn.execute("INSERT INTO users(username,password_hash,full_name,role,assigned_class) VALUES('rn_ct','x','CT','Class Teacher','Primary 5')")
    conn.execute("INSERT INTO users(username,password_hash,full_name,role,assigned_class) VALUES('rn_st','x','ST','Subject Teacher','ST:JHS 1,JHS 3')")
    conn.execute("INSERT INTO enrolment_history(student_id,class_name) VALUES(1,'JHS 1')")
    conn.execute("INSERT INTO school_records(module_key,title,payload_json,class_name) VALUES('assessments','t',?,'Primary 5')", (json.dumps({'class_name': 'Primary 5', 'subject_name': 'Maths'}),))
    conn.execute("INSERT INTO school_records(module_key,title,payload_json) VALUES('admissions','t',?)", (json.dumps({'requested_class': 'JHS 3', 'applicant_name': 'X Y'}),))
    conn.commit(); conn.close()

    A.init_db(); A.init_db()   # second run must change nothing

    conn = sqlite3.connect(A.DB_PATH)
    names = {r[0] for r in conn.execute('SELECT name FROM classes')}
    assert not names & set(A.CLASS_RENAMES) and {f'Basic {i}' for i in range(1, 10)} <= names
    cls = lambda adm: conn.execute("SELECT c.name FROM students s JOIN classes c ON c.id=s.class_id WHERE admission_no=?", (adm,)).fetchone()[0]
    assert cls('RN1') == 'Basic 5' and cls('RN2') == 'Basic 8'
    assert conn.execute("SELECT id FROM classes WHERE name='Basic 8'").fetchone()[0] == b8
    assert conn.execute("SELECT assigned_class FROM users WHERE username='rn_ct'").fetchone()[0] == 'Basic 5'
    assert conn.execute("SELECT assigned_class FROM users WHERE username='rn_st'").fetchone()[0] == 'ST:Basic 7,Basic 9'
    assert conn.execute("SELECT COUNT(*) FROM enrolment_history WHERE class_name='JHS 1'").fetchone()[0] == 0
    rec = conn.execute("SELECT class_name,payload_json FROM school_records WHERE module_key='assessments' AND title='t'").fetchone()
    assert rec[0] == 'Basic 5' and json.loads(rec[1])['class_name'] == 'Basic 5'
    adm = json.loads(conn.execute("SELECT payload_json FROM school_records WHERE module_key='admissions' AND title='t'").fetchone()[0])
    assert adm['requested_class'] == 'Basic 9'
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE details LIKE 'Renamed Primary%'").fetchone()[0] == 1
    conn.close()
    assert A.sheet_level('Basic 3') == 'LOWER PRIMARY' and A.sheet_level('Basic 4') == 'UPPER PRIMARY' and A.sheet_level('Basic 7') == 'J.H.S'
    assert A.class_scope({'role': 'Subject Teacher', 'assigned_class': None}) == ['Basic 7', 'Basic 8', 'Basic 9']
