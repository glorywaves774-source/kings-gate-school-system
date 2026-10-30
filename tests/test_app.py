"""Smoke and security tests for Kings Gate School Management System.
Run with: pytest -q
"""
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DB_FILE = tempfile.mktemp(prefix='kings_gate_test_', suffix='.sqlite3')
os.environ['SCHOOL_DB'] = DB_FILE
os.environ['SECRET_KEY'] = 'test-only-secret-key-not-for-deployment'

import app as school_app

client = school_app.app.test_client()


def login_initial_admin():
    return client.post('/login', data={'username': 'admin', 'password': 'ChangeMe123!'}, follow_redirects=True)


def csrf():
    with client.session_transaction() as sess:
        return sess.get('csrf')


def change_initial_password():
    token = csrf()
    return client.post('/change-password', data={
        '_csrf': token,
        'current_password': 'ChangeMe123!',
        'new_password': 'SchoolSecure2026!',
        'confirm_password': 'SchoolSecure2026!'
    }, follow_redirects=True)


def test_00_initial_admin_is_forced_to_change_password():
    response = login_initial_admin()
    assert response.status_code == 200
    assert b'Change your sign-in password' in response.data or b'Update your sign-in password' in response.data
    response = change_initial_password()
    assert response.status_code == 200
    assert b'Sign in to your account' in response.data


def test_10_admin_pages_render_after_password_rotation():
    response = client.post('/login', data={'username': 'admin', 'password': 'SchoolSecure2026!'}, follow_redirects=True)
    assert response.status_code == 200
    for path in ['/dashboard', '/students', '/classes', '/reports', '/fees', '/import', '/users', '/audit']:
        result = client.get(path)
        assert result.status_code == 200, (path, result.status_code, result.data[:300])


def test_20_student_creation_and_exports():
    if not csrf():
        client.post('/login', data={'username': 'admin', 'password': 'SchoolSecure2026!'}, follow_redirects=True)
    token = csrf()
    with school_app.app.app_context():
        class_id = school_app.db().execute("SELECT id FROM classes WHERE name='Primary 1'").fetchone()['id']
    response = client.post('/students/new', data={
        '_csrf': token, 'admission_no': 'KGI-TEST-0001', 'first_name': 'Ama', 'last_name': 'Mensah',
        'admission_date': '2026-10-29', 'dob': '2018-03-04', 'gender': 'Female', 'class_id': str(class_id),
        'guardian_name': 'Kofi Mensah', 'guardian_phone': '0244000000', 'status': 'Active'
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b'Ama Mensah' in response.data
    assert client.get('/export/students.csv').status_code == 200
    assert client.get('/export/students.xlsx').status_code == 200
    assert client.get('/export/students.pdf').status_code == 200


def test_30_unauthenticated_post_is_rejected():
    client.post('/logout', data={'_csrf': 'invalid'}, follow_redirects=True)
    with client.session_transaction() as sess:
        sess.clear()
    response = client.post('/students/new', data={'first_name': 'No', 'last_name': 'Access'})
    assert response.status_code in (302, 400)


def teardown_module():
    try:
        Path(DB_FILE).unlink(missing_ok=True)
    except OSError:
        pass


def test_40_module_routes_are_database_backed_and_role_protected():
    client.post('/login', data={'username': 'admin', 'password': 'SchoolSecure2026!'}, follow_redirects=True)
    response = client.get('/modules/attendance')
    assert response.status_code == 200
    token = csrf()
    with school_app.app.app_context():
        sid = school_app.db().execute("SELECT id FROM students WHERE admission_no='KGI-TEST-0001'").fetchone()['id']
    response = client.post('/modules/attendance/new', data={
        '_csrf': token, 'student_id': str(sid), 'class_name': 'Primary 1',
        'event_date': '2026-10-29', 'attendance_status': 'Present', 'notes': 'test'
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b'Attendance record saved' in response.data
    with school_app.app.app_context():
        row = school_app.db().execute("SELECT COUNT(*) FROM school_records WHERE module_key='attendance'").fetchone()[0]
        assert row == 1
    # A non-admin role must not access a restricted welfare register.
    with client.session_transaction() as sess:
        uid = sess.get('user_id')
    with school_app.app.app_context():
        school_app.db().execute("UPDATE users SET role='Class Teacher',assigned_class='Primary 1' WHERE id=?", (uid,))
        school_app.db().commit()
    assert client.get('/modules/welfare').status_code == 403


def test_50_parent_portal_is_linked_to_one_student_only():
    # Use a separate client so this test does not depend on the admin session.
    portal_client = school_app.app.test_client()
    with school_app.app.app_context():
        conn = school_app.db()
        first = conn.execute("SELECT id FROM students WHERE admission_no='KGI-TEST-0001'").fetchone()
        if not first:
            class_id = conn.execute("SELECT id FROM classes WHERE name='Primary 1'").fetchone()['id']
            cur = conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id) VALUES(?,?,?,?,?)", ('KGI-PORTAL-0001','Ama','Linked','2026-10-29',class_id))
            first_id = cur.lastrowid
        else:
            first_id = first['id']
        conn.execute("INSERT OR IGNORE INTO users(username,password_hash,full_name,role,student_id,active,must_change_password) VALUES(?,?,?,?,?,1,0)",
                     ('portal_parent', school_app.generate_password_hash('PortalSecure2026!'), 'Test Parent', 'Parent/Guardian', first_id))
        conn.commit()
    response = portal_client.post('/login', data={'username':'portal_parent','password':'PortalSecure2026!'}, follow_redirects=False)
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/portal')
    page = portal_client.get('/portal')
    assert page.status_code == 200
    assert b'Ama' in page.data
    assert portal_client.get('/students').status_code == 403
    assert portal_client.get('/modules/health').status_code == 403


def test_60_parent_account_can_link_multiple_children_without_cross_access():
    parent_client = school_app.app.test_client()
    with school_app.app.app_context():
        conn = school_app.db()
        class_id = conn.execute("SELECT id FROM classes WHERE name='Primary 1'").fetchone()['id']
        one = conn.execute("SELECT id FROM students WHERE admission_no='KGI-PORTAL-0001'").fetchone()
        one_id = one['id'] if one else conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id) VALUES(?,?,?,?,?)", ('KGI-PORTAL-0001','Ama','Linked','2026-10-29',class_id)).lastrowid
        two = conn.execute("SELECT id FROM students WHERE admission_no='KGI-PORTAL-0002'").fetchone()
        two_id = two['id'] if two else conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id) VALUES(?,?,?,?,?)", ('KGI-PORTAL-0002','Kojo','Linked','2026-10-29',class_id)).lastrowid
        conn.execute("INSERT OR IGNORE INTO users(username,password_hash,full_name,role,student_id,active,must_change_password) VALUES(?,?,?,?,?,1,0)", ('multi_parent', school_app.generate_password_hash('ParentSecure2026!'), 'Multi Parent', 'Parent/Guardian', one_id))
        parent_id = conn.execute("SELECT id FROM users WHERE username='multi_parent'").fetchone()['id']
        conn.execute('INSERT OR IGNORE INTO parent_children(user_id,student_id) VALUES(?,?)', (parent_id, one_id))
        conn.execute('INSERT OR IGNORE INTO parent_children(user_id,student_id) VALUES(?,?)', (parent_id, two_id))
        conn.commit()
    parent_client.post('/login', data={'username':'multi_parent','password':'ParentSecure2026!'}, follow_redirects=True)
    page = parent_client.get('/portal')
    assert page.status_code == 200
    assert b'Ama' in page.data or b'Kojo' in page.data
    assert parent_client.get(f'/portal?student_id={two_id}').status_code == 200
    assert parent_client.get('/students').status_code == 403
    with school_app.app.app_context():
        outsider = school_app.db().execute("SELECT id FROM students WHERE admission_no='KGI-TEST-0001'").fetchone()
        outsider_id = outsider['id']
    assert parent_client.get(f'/portal?student_id={outsider_id}').status_code == 403


def test_70_invoice_pages_are_protected_and_render_for_finance_user():
    finance_client = school_app.app.test_client()
    with school_app.app.app_context():
        conn = school_app.db()
        conn.execute("INSERT OR IGNORE INTO users(username,password_hash,full_name,role,active,must_change_password) VALUES(?,?,?,?,1,0)", ('invoice_accountant', school_app.generate_password_hash('FinanceSecure2026!'), 'Finance User', 'Accountant'))
        conn.commit()
    assert finance_client.get('/invoices').status_code in (302, 401)
    finance_client.post('/login', data={'username':'invoice_accountant','password':'FinanceSecure2026!'}, follow_redirects=True)
    assert finance_client.get('/invoices').status_code == 200
    assert finance_client.get('/reports/report-cards').status_code == 403


def test_80_invoice_payment_link_and_balance_calculation():
    finance_client = school_app.app.test_client()
    with school_app.app.app_context():
        conn = school_app.db()
        conn.execute("INSERT OR IGNORE INTO users(username,password_hash,full_name,role,active,must_change_password) VALUES(?,?,?,?,1,0)", ('billing_accountant', school_app.generate_password_hash('BillingSecure2026!'), 'Billing User', 'Accountant'))
        student = conn.execute("SELECT id FROM students WHERE admission_no='KGI-TEST-0001'").fetchone()
        if not student:
            class_id = conn.execute("SELECT id FROM classes WHERE name='Primary 1'").fetchone()['id']
            student_id = conn.execute("INSERT INTO students(admission_no,first_name,last_name,admission_date,class_id) VALUES(?,?,?,?,?)", ('KGI-BILL-0001','Esi','Test','2026-10-29',class_id)).lastrowid
        else:
            student_id = student['id']
        conn.commit()
    finance_client.post('/login', data={'username':'billing_accountant','password':'BillingSecure2026!'}, follow_redirects=True)
    token = None
    with finance_client.session_transaction() as sess:
        token = sess.get('csrf')
    response = finance_client.post('/invoices/new', data={
        '_csrf': token, 'student_id': str(student_id), 'academic_year': '2026/2027', 'term': 'Term 1',
        'description': 'Test tuition invoice', 'amount': '100.00', 'discount': '10.00', 'due_date': '2026-11-30'
    }, follow_redirects=True)
    assert response.status_code == 200
    with school_app.app.app_context():
        invoice = school_app.db().execute("SELECT * FROM fee_invoices WHERE student_id=? AND description='Test tuition invoice' ORDER BY id DESC LIMIT 1", (student_id,)).fetchone()
    assert invoice is not None
    response = finance_client.post(f'/fees/new/{student_id}', data={
        '_csrf': token, 'amount': '25.00', 'payment_date': '2026-10-29', 'payment_method': 'Cash',
        'purpose': 'Test tuition invoice', 'invoice_no': invoice['invoice_no'], 'notes': ''
    }, follow_redirects=True)
    assert response.status_code == 200
    with school_app.app.app_context():
        paid = school_app.db().execute('SELECT COALESCE(SUM(amount),0) FROM fees WHERE student_id=? AND purpose=?', (student_id, invoice['invoice_no'])).fetchone()[0]
        assert paid == 25.0
        assert round(invoice['amount'] - invoice['discount'] - paid, 2) == 65.0


def test_90_student_passport_photo_upload_and_private_retrieval():
    from io import BytesIO
    from PIL import Image
    client.post('/login', data={'username': 'admin', 'password': 'SchoolSecure2026!'}, follow_redirects=True)
    token = csrf()
    image = BytesIO()
    Image.new('RGB', (120, 160), 'navy').save(image, format='PNG')
    image.seek(0)
    response = client.post('/students/new', data={
        '_csrf': token, 'admission_no': 'KGI-PHOTO-STU-001', 'first_name': 'Photo', 'last_name': 'Student',
        'admission_date': '2026-10-30', 'status': 'Active', 'passport_photo': (image, 'student.png')
    }, content_type='multipart/form-data', follow_redirects=True)
    assert response.status_code == 200
    with school_app.app.app_context():
        student = school_app.db().execute("SELECT id,photo_path FROM students WHERE admission_no='KGI-PHOTO-STU-001'").fetchone()
        assert student and student['photo_path'].startswith('passport_photos/students/')
    photo = client.get('/private/passport/' + student['photo_path'])
    assert photo.status_code == 200
    assert photo.mimetype == 'image/jpeg'


def test_91_staff_passport_photo_upload_and_private_retrieval():
    from io import BytesIO
    from PIL import Image
    client.post('/login', data={'username': 'admin', 'password': 'SchoolSecure2026!'}, follow_redirects=True)
    token = csrf()
    image = BytesIO()
    Image.new('RGB', (120, 160), 'darkgreen').save(image, format='PNG')
    image.seek(0)
    response = client.post('/modules/staff/new', data={
        '_csrf': token, 'full_name': 'Photo Staff', 'position': 'Teacher', 'employment_status': 'Active',
        'passport_photo': (image, 'staff.png')
    }, content_type='multipart/form-data', follow_redirects=True)
    assert response.status_code == 200
    with school_app.app.app_context():
        row = school_app.db().execute("SELECT payload_json FROM school_records WHERE module_key='staff' ORDER BY id DESC LIMIT 1").fetchone()
        payload = __import__('json').loads(row['payload_json'])
        assert payload['passport_photo_path'].startswith('passport_photos/staff/')
    photo = client.get('/private/passport/' + payload['passport_photo_path'])
    assert photo.status_code == 200
    assert photo.mimetype == 'image/jpeg'


def test_92_student_directory_search_and_dropdown_selection():
    client.post('/login', data={'username': 'admin', 'password': 'SchoolSecure2026!'}, follow_redirects=True)
    response = client.get('/students?q=KGI-TEST-0001')
    assert response.status_code == 200
    assert b'Ama Mensah' in response.data
    with school_app.app.app_context():
        student = school_app.db().execute("SELECT id FROM students WHERE admission_no='KGI-TEST-0001'").fetchone()
        assert student
    response = client.get(f'/students?student_id={student["id"]}')
    assert response.status_code == 200
    assert b'Ama Mensah' in response.data


def test_93_staff_directory_search_includes_records_beyond_500():
    client.post('/login', data={'username': 'admin', 'password': 'SchoolSecure2026!'}, follow_redirects=True)
    with school_app.app.app_context():
        conn = school_app.db()
        conn.execute("INSERT INTO school_records(module_key,title,payload_json,status,created_by,updated_by) VALUES('staff','Older Searchable Staff','{\"full_name\":\"Older Searchable Staff\",\"staff_number\":\"KGI-STAFF-OLD-001\"}','Active',1,1)")
        for i in range(505):
            conn.execute("INSERT INTO school_records(module_key,title,payload_json,status,created_by,updated_by) VALUES('staff',?,?, 'Active',1,1)", (f'Bulk Staff {i:03d}', __import__('json').dumps({'full_name': f'Bulk Staff {i:03d}', 'staff_number': f'KGI-BULK-{i:03d}'})))
        conn.commit()
    response = client.get('/modules/staff?q=KGI-STAFF-OLD-001')
    assert response.status_code == 200
    assert b'Older Searchable Staff' in response.data
    response = client.get('/modules/staff?record_id=1')
    assert response.status_code == 200
