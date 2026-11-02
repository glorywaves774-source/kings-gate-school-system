BEGIN TRANSACTION;
CREATE TABLE admission_history (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id INTEGER NOT NULL, status TEXT NOT NULL, previous_status TEXT,
      changed_by INTEGER, notes TEXT DEFAULT '', changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
INSERT INTO "admission_history" VALUES(1,24,'Received',NULL,2,'','2026-11-02 00:29:34');
INSERT INTO "admission_history" VALUES(2,24,'Under review','Received',2,'moved to Under review','2026-11-02 00:29:34');
INSERT INTO "admission_history" VALUES(3,24,'Accepted','Under review',2,'moved to Accepted','2026-11-02 00:29:34');
CREATE TABLE audit_log (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER REFERENCES users(id),
      action TEXT NOT NULL, entity TEXT, entity_id INTEGER, details TEXT,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
INSERT INTO "audit_log" VALUES(1,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:31');
INSERT INTO "audit_log" VALUES(2,4,'login','user',4,'Successful sign-in','2026-11-02 00:29:31');
INSERT INTO "audit_log" VALUES(3,4,'create','assessments',1,'Created Assessments & Results record','2026-11-02 00:29:31');
INSERT INTO "audit_log" VALUES(4,4,'create','assessments',2,'Created Assessments & Results record','2026-11-02 00:29:31');
INSERT INTO "audit_log" VALUES(5,5,'login','user',5,'Successful sign-in','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(6,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(7,2,'create','leave',3,'Created Staff Leave record','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(8,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(9,2,'create','payroll',4,'Created Payroll record','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(10,2,'view','payroll',4,'Opened payslip','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(11,8,'login','user',8,'Successful sign-in','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(12,8,'view','payroll',4,'Opened payslip','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(13,9,'login','user',9,'Successful sign-in','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(14,9,'login','user',9,'Successful sign-in','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(15,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(16,2,'create','fee-structure',5,'Created Fee Structures record','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(17,2,'create','fee-structure',6,'Created Fee Structures record','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(18,2,'create','scholarships',7,'Created Scholarships & Discounts record','2026-11-02 00:29:32');
INSERT INTO "audit_log" VALUES(19,2,'generate','invoice',NULL,'Primary 5 2026/2027 Term 1: 2 created, 0 skipped','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(20,2,'generate','invoice',NULL,'Primary 5 2026/2027 Term 1: 0 created, 2 skipped','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(21,2,'create','fee',1,'KGI-R-20261102002933-489D','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(22,2,'export','arrears',NULL,'Exported fee arrears CSV','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(23,2,'create','refunds',8,'Created Refunds record','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(24,9,'login','user',9,'Successful sign-in','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(25,9,'login','user',9,'Successful sign-in','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(26,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(27,2,'create','assessments',9,'Created Assessments & Results record','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(28,2,'create','grading',10,'Created Grading Scale record','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(29,2,'create','grading',11,'Created Grading Scale record','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(30,2,'create','terms',12,'Created Academic Terms record','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(31,2,'view','transcript',7,'Opened transcript','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(32,5,'login','user',5,'Successful sign-in','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(33,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(34,2,'create','library',13,'Created Library record','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(35,2,'create','library',14,'Created Library record','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(36,2,'create','library',15,'Created Library record','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(37,13,'login','user',13,'Successful sign-in','2026-11-02 00:29:33');
INSERT INTO "audit_log" VALUES(38,14,'login','user',14,'Successful sign-in','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(39,4,'login','user',4,'Successful sign-in','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(40,4,'create','attendance',16,'Created Student Attendance record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(41,4,'create','attendance',17,'Created Student Attendance record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(42,4,'create','attendance',18,'Created Student Attendance record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(43,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(44,2,'create','attendance',19,'Created Student Attendance record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(45,2,'create','attendance',20,'Created Student Attendance record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(46,2,'create','attendance',21,'Created Student Attendance record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(47,2,'create','attendance',22,'Created Student Attendance record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(48,4,'create','timetable',23,'Created Timetable record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(49,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(50,2,'create','admissions',24,'Created Admissions Applications record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(51,2,'update','admissions',24,'Updated Admissions Applications record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(52,2,'update','admissions',24,'Updated Admissions Applications record','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(53,2,'view','admissions',24,'Opened admission letter','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(54,4,'login','user',4,'Successful sign-in','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(55,2,'login','user',2,'Successful sign-in','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(56,2,'backup','database',NULL,'Administrator downloaded a SQL database backup','2026-11-02 00:29:34');
INSERT INTO "audit_log" VALUES(57,9,'login','user',9,'Successful sign-in','2026-11-02 00:29:34');
CREATE TABLE classes (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
      stream TEXT DEFAULT '', active INTEGER NOT NULL DEFAULT 1
    );
INSERT INTO "classes" VALUES(1,'Creche','',1);
INSERT INTO "classes" VALUES(2,'Nursery','',1);
INSERT INTO "classes" VALUES(3,'Kindergarten','',1);
INSERT INTO "classes" VALUES(4,'Primary 1','',1);
INSERT INTO "classes" VALUES(5,'Primary 2','',1);
INSERT INTO "classes" VALUES(6,'Primary 3','',1);
INSERT INTO "classes" VALUES(7,'Primary 4','',1);
INSERT INTO "classes" VALUES(8,'Primary 5','',1);
INSERT INTO "classes" VALUES(9,'Primary 6','',1);
INSERT INTO "classes" VALUES(10,'JHS 1','',1);
INSERT INTO "classes" VALUES(11,'JHS 2','',1);
INSERT INTO "classes" VALUES(12,'JHS 3','',1);
CREATE TABLE document_files (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      original_name TEXT NOT NULL, stored_name TEXT UNIQUE NOT NULL,
      mime_type TEXT NOT NULL, size_bytes INTEGER NOT NULL,
      category TEXT NOT NULL, student_id INTEGER REFERENCES students(id),
      uploaded_by INTEGER NOT NULL REFERENCES users(id),
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
CREATE TABLE enrolment_history (
      id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL REFERENCES students(id),
      class_name TEXT, academic_year TEXT, term TEXT, status TEXT, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
CREATE TABLE fee_invoices (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      invoice_no TEXT UNIQUE NOT NULL,
      student_id INTEGER NOT NULL REFERENCES students(id),
      academic_year TEXT NOT NULL, term TEXT NOT NULL,
      description TEXT NOT NULL, amount REAL NOT NULL CHECK(amount >= 0),
      discount REAL NOT NULL DEFAULT 0 CHECK(discount >= 0),
      due_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Open',
      created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      CHECK(discount <= amount)
    );
INSERT INTO "fee_invoices" VALUES(1,'KGI-INV-20261102-57F3F0',5,'2026/2027','Term 1','Term fees: Tuition, PTA levy',600.0,60.0,'2026-10-30','Open',2,'2026-11-02 00:29:33');
INSERT INTO "fee_invoices" VALUES(2,'KGI-INV-20261102-8C7B72',6,'2026/2027','Term 1','Term fees: Tuition, PTA levy',600.0,0.0,'2026-10-30','Open',2,'2026-11-02 00:29:33');
CREATE TABLE fees (
      id INTEGER PRIMARY KEY AUTOINCREMENT, receipt_no TEXT UNIQUE NOT NULL,
      student_id INTEGER NOT NULL REFERENCES students(id), amount REAL NOT NULL CHECK(amount > 0),
      payment_date TEXT NOT NULL, payment_method TEXT NOT NULL, purpose TEXT NOT NULL,
      received_by TEXT NOT NULL, notes TEXT DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
INSERT INTO "fees" VALUES(1,'KGI-R-20261102002933-489D',5,100.0,'2026-11-02','Cash','KGI-INV-20261102-57F3F0','v3_admin','','2026-11-02 00:29:33');
CREATE TABLE import_batches (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), rows_json TEXT NOT NULL, errors_json TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE login_attempts (username TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0);
CREATE TABLE message_log (
      id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL, recipient TEXT NOT NULL, subject TEXT DEFAULT '', body TEXT DEFAULT '',
      status TEXT NOT NULL, provider_ref TEXT DEFAULT '', error TEXT DEFAULT '', student_id INTEGER, sent_by INTEGER,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
CREATE TABLE momo_payments (
      id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT NOT NULL UNIQUE, student_id INTEGER NOT NULL REFERENCES students(id), invoice_no TEXT NOT NULL,
      amount REAL NOT NULL, phone TEXT NOT NULL, network TEXT NOT NULL, status TEXT NOT NULL, provider TEXT NOT NULL DEFAULT 'paystack',
      message TEXT DEFAULT '', initiated_by INTEGER, fee_id INTEGER, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
CREATE TABLE parent_children (
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
      relationship TEXT NOT NULL DEFAULT 'Parent/Guardian',
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY(user_id, student_id)
    );
INSERT INTO "parent_children" VALUES(3,1,'Parent/Guardian','2026-11-02 00:29:31');
CREATE TABLE school_records (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      module_key TEXT NOT NULL,
      title TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      student_id INTEGER REFERENCES students(id),
      class_name TEXT,
      event_date TEXT,
      amount_cedis REAL,
      status TEXT NOT NULL DEFAULT 'Recorded',
      created_by INTEGER REFERENCES users(id),
      updated_by INTEGER REFERENCES users(id),
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
INSERT INTO "school_records" VALUES(1,'assessments','Science','{"student_id": "2", "class_name": "JHS 1", "subject_name": "Science", "assessment_type": "Quiz", "assessment_name": "Q1", "event_date": "2026-11-02", "academic_year": "2026/2027", "term": "Term 1", "score": 18.0, "maximum_score": 20.0, "teacher_comment": ""}',2,'JHS 1','2026-11-02',NULL,'Recorded',4,4,'2026-11-02 00:29:31','2026-11-02 00:29:31');
INSERT INTO "school_records" VALUES(2,'assessments','Science','{"student_id": "3", "class_name": "JHS 3", "subject_name": "Science", "assessment_type": "Quiz", "assessment_name": "Q1", "event_date": "2026-11-02", "academic_year": "2026/2027", "term": "Term 1", "score": 18.0, "maximum_score": 20.0, "teacher_comment": ""}',3,'JHS 3','2026-11-02',NULL,'Recorded',4,4,'2026-11-02 00:29:31','2026-11-02 00:29:31');
INSERT INTO "school_records" VALUES(3,'leave','Mr Leave Test · Annual leave','{"staff_name": "Mr Leave Test", "leave_type": "Annual", "start_date": "2026-11-09", "end_date": "2026-11-13", "leave_status": "Approved", "notes": "", "days": 5.0, "event_date": "2026-11-09"}',NULL,NULL,'2026-11-09',NULL,'Approved',2,2,'2026-11-02 00:29:32','2026-11-02 00:29:32');
INSERT INTO "school_records" VALUES(4,'payroll','Ms Pay Test · 2026-11','{"staff_name": "Ms Pay Test", "pay_month": "2026-11", "basic_salary": 1000.0, "allowances": 200.0, "income_tax": 50.0, "other_deductions": 10.0, "payroll_status": "Approved", "notes": "", "gross_pay": 1200.0, "ssnit_employee": 55.0, "ssnit_employer": 130.0, "ssnit_rate": 5.5, "total_deductions": 115.0, "net_pay": 1085.0, "amount_cedis": 1085.0, "event_date": "2026-11-01"}',NULL,NULL,'2026-11-01',1085.0,'Approved',2,2,'2026-11-02 00:29:32','2026-11-02 00:29:32');
INSERT INTO "school_records" VALUES(5,'fee-structure','Tuition · Primary 5 Term 1','{"class_name": "Primary 5", "academic_year": "2026/2027", "term": "Term 1", "item_name": "Tuition", "amount_cedis": 500.0, "due_date": ""}',NULL,'Primary 5',NULL,500.0,'Recorded',2,2,'2026-11-02 00:29:32','2026-11-02 00:29:32');
INSERT INTO "school_records" VALUES(6,'fee-structure','PTA levy · Primary 5 Term 1','{"class_name": "Primary 5", "academic_year": "2026/2027", "term": "Term 1", "item_name": "PTA levy", "amount_cedis": 100.0, "due_date": ""}',NULL,'Primary 5',NULL,100.0,'Recorded',2,2,'2026-11-02 00:29:32','2026-11-02 00:29:32');
INSERT INTO "school_records" VALUES(7,'scholarships','Scholarship · 10.0%','{"student_id": "5", "academic_year": "2026/2027", "term": "All terms", "discount_type": "Percentage", "discount_value": 10.0, "reason": "Merit", "scholarship_status": "Active", "event_date": "2026-11-02"}',5,NULL,'2026-11-02',NULL,'Active',2,2,'2026-11-02 00:29:32','2026-11-02 00:29:32');
INSERT INTO "school_records" VALUES(8,'refunds','Refund · GH₵ 30.00','{"student_id": "5", "amount_cedis": 30.0, "event_date": "2026-11-02", "refund_reason": "Overcharge", "refund_method": "Cash", "refund_status": "Paid"}',5,NULL,'2026-11-02',30.0,'Paid',2,2,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "school_records" VALUES(9,'assessments','Maths','{"student_id": "7", "class_name": "Primary 6", "subject_name": "Maths", "assessment_type": "Examination", "assessment_name": "End term", "event_date": "2026-11-02", "academic_year": "2030/2031", "term": "Term 2", "score": 85.0, "maximum_score": 100.0, "teacher_comment": ""}',7,'Primary 6','2026-11-02',NULL,'Recorded',2,2,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "school_records" VALUES(10,'grading','Grade HD (from 75%)','{"grade": "HD", "min_percent": 75.0, "remark": "Highest distinction"}',NULL,NULL,NULL,NULL,'Recorded',2,2,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "school_records" VALUES(11,'grading','Grade LOW (from 0%)','{"grade": "LOW", "min_percent": 0.0, "remark": "Needs support"}',NULL,NULL,NULL,NULL,'Recorded',2,2,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "school_records" VALUES(12,'terms','2030/2031 · Term 2','{"academic_year": "2030/2031", "term": "Term 2", "start_date": "2031-01-05", "end_date": "2031-04-10", "term_status": "Current", "event_date": "2031-01-05"}',NULL,NULL,'2031-01-05',NULL,'Current',2,2,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "school_records" VALUES(13,'library','Atlas','{"book_title": "Atlas", "book_code": "B-1", "author": "", "category": "", "transaction_type": "Book issued", "borrower_name": "Kwesi", "borrower_admission_no": "V3-L1", "event_date": "2026-10-13", "due_date": "2026-10-23"}',NULL,NULL,'2026-10-13',NULL,'Book issued',2,2,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "school_records" VALUES(14,'library','Dictionary','{"book_title": "Dictionary", "book_code": "B-2", "author": "", "category": "", "transaction_type": "Book issued", "borrower_name": "Kwesi", "borrower_admission_no": "V3-L1", "event_date": "2026-10-13", "due_date": "2026-10-23"}',NULL,NULL,'2026-10-13',NULL,'Book issued',2,2,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "school_records" VALUES(15,'library','Atlas','{"book_title": "Atlas", "book_code": "B-1", "author": "", "category": "", "transaction_type": "Book returned", "borrower_name": "Kwesi", "borrower_admission_no": "V3-L1", "event_date": "2026-11-02", "due_date": ""}',NULL,NULL,'2026-11-02',NULL,'Book returned',2,2,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "school_records" VALUES(16,'attendance','Student Attendance','{"student_id": "8", "class_name": "JHS 2", "event_date": "2026-11-02", "attendance_status": "Absent", "notes": ""}',8,'JHS 2','2026-11-02',NULL,'Absent',4,4,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "school_records" VALUES(17,'attendance','Student Attendance','{"student_id": "8", "class_name": "JHS 2", "event_date": "2026-11-01", "attendance_status": "Absent", "notes": ""}',8,'JHS 2','2026-11-01',NULL,'Absent',4,4,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "school_records" VALUES(18,'attendance','Student Attendance','{"student_id": "8", "class_name": "JHS 2", "event_date": "2026-10-31", "attendance_status": "Absent", "notes": ""}',8,'JHS 2','2026-10-31',NULL,'Absent',4,4,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "school_records" VALUES(19,'attendance','Student Attendance','{"student_id": "10", "class_name": "Primary 2", "event_date": "2026-11-02", "attendance_status": "Absent", "notes": ""}',10,'Primary 2','2026-11-02',NULL,'Absent',2,2,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "school_records" VALUES(20,'attendance','Student Attendance','{"student_id": "10", "class_name": "Primary 2", "event_date": "2026-11-01", "attendance_status": "Absent", "notes": ""}',10,'Primary 2','2026-11-01',NULL,'Absent',2,2,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "school_records" VALUES(21,'attendance','Student Attendance','{"student_id": "10", "class_name": "Primary 2", "event_date": "2026-10-31", "attendance_status": "Absent", "notes": ""}',10,'Primary 2','2026-10-31',NULL,'Absent',2,2,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "school_records" VALUES(22,'attendance','Student Attendance','{"student_id": "9", "class_name": "JHS 2", "event_date": "2026-11-02", "attendance_status": "Absent", "notes": ""}',9,'JHS 2','2026-11-02',NULL,'Absent',2,2,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "school_records" VALUES(23,'timetable','Integrated Science','{"class_name": "JHS 2", "day": "Monday", "start_time": "08:00", "end_time": "08:40", "subject_name": "Integrated Science", "teacher_name": "Mr Kofi", "room": "R9", "academic_year": "2026/2027", "term": "Term 1"}',NULL,'JHS 2',NULL,NULL,'Recorded',4,4,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "school_records" VALUES(24,'admissions','Naa Applicant','{"applicant_name": "Naa Applicant", "date_of_birth": "", "requested_class": "Primary 2", "guardian_name": "Mr Applicant", "guardian_phone": "0200000000", "application_date": "2026-11-02", "application_status": "Accepted", "decision_notes": "moved to Accepted"}',NULL,'Primary 2','2026-11-02',NULL,'Accepted',2,2,'2026-11-02 00:29:34','2026-11-02 00:29:34');
CREATE TABLE students (
      id INTEGER PRIMARY KEY AUTOINCREMENT, admission_no TEXT UNIQUE NOT NULL,
      first_name TEXT NOT NULL, last_name TEXT NOT NULL, dob TEXT, gender TEXT,
      nationality TEXT DEFAULT 'Ghanaian', address TEXT, admission_date TEXT NOT NULL,
      class_id INTEGER REFERENCES classes(id), guardian_name TEXT, guardian_phone TEXT,
      guardian_email TEXT, guardian_occupation TEXT, guardian_address TEXT,
      emergency_name TEXT, emergency_phone TEXT, status TEXT NOT NULL DEFAULT 'Active',
      notes TEXT DEFAULT '', photo_path TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
INSERT INTO "students" VALUES(1,'V3-P-1','Pa','Rent',NULL,NULL,'Ghanaian',NULL,'2026-11-02',4,'Guardian Rent','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:31','2026-11-02 00:29:31');
INSERT INTO "students" VALUES(2,'V3-J1','Kojo','One',NULL,NULL,'Ghanaian',NULL,'2026-11-02',10,'Guardian One','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:31','2026-11-02 00:29:31');
INSERT INTO "students" VALUES(3,'V3-J3','Efua','Three',NULL,NULL,'Ghanaian',NULL,'2026-11-02',12,'Guardian Three','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:31','2026-11-02 00:29:31');
INSERT INTO "students" VALUES(4,'V3-P3','Pim','Nine',NULL,NULL,'Ghanaian',NULL,'2026-11-02',6,'Guardian Nine','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:31','2026-11-02 00:29:31');
INSERT INTO "students" VALUES(5,'V3-F1','Ama','Fee',NULL,NULL,'Ghanaian',NULL,'2026-11-02',8,'Guardian Fee','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:32','2026-11-02 00:29:32');
INSERT INTO "students" VALUES(6,'V3-F2','Kofi','Fee',NULL,NULL,'Ghanaian',NULL,'2026-11-02',8,'Guardian Fee','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:32','2026-11-02 00:29:32');
INSERT INTO "students" VALUES(7,'V3-G1','Grace','Grade',NULL,NULL,'Ghanaian',NULL,'2026-11-02',9,'Guardian Grade','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:33','2026-11-02 00:29:33');
INSERT INTO "students" VALUES(8,'V3-A1','Abu','Sent',NULL,NULL,'Ghanaian',NULL,'2026-11-02',11,'Guardian Sent','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "students" VALUES(9,'V3-A2','Ama','Here',NULL,NULL,'Ghanaian',NULL,'2026-11-02',11,'Guardian Here','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "students" VALUES(10,'V3-A3','Pri','Mary',NULL,NULL,'Ghanaian',NULL,'2026-11-02',5,'Guardian Mary','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:34','2026-11-02 00:29:34');
INSERT INTO "students" VALUES(11,'V3-RESTORE-ME','Temp','Student',NULL,NULL,'Ghanaian',NULL,'2026-11-02',7,'Guardian Student','0244000000',NULL,NULL,NULL,NULL,NULL,'Active','',NULL,'2026-11-02 00:29:34','2026-11-02 00:29:34');
CREATE TABLE users (
      id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
      password_hash TEXT NOT NULL, full_name TEXT NOT NULL, role TEXT NOT NULL,
      assigned_class TEXT, student_id INTEGER, active INTEGER NOT NULL DEFAULT 1, must_change_password INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
INSERT INTO "users" VALUES(1,'admin','scrypt:32768:8:1$HLfkePUhOa7rqxbG$645d33940512ab7673aa51c02371ce60630d8acfbce26c7828f78d481ae5ad3352e9fa84555c17988ccf72077e6b00ff714546dd3dd062f2dc2cd3f613a024f3','System Administrator','Administrator',NULL,NULL,1,1,'2026-11-02 00:29:31');
INSERT INTO "users" VALUES(2,'v3_admin','scrypt:32768:8:1$dnYi638krBA5CJJT$0b7dd7ade63222ab57e6b1f2c4c52495489762d2b3ffa5509f74f7e649d0c486d06731697df8a2dbe1ea67e66563d355ddeeeef8139943dcd8205cb52b9116fa','v3_admin','Administrator',NULL,NULL,1,0,'2026-11-02 00:29:31');
INSERT INTO "users" VALUES(3,'v3_parent','scrypt:32768:8:1$fonw0MJaCxJNeEgA$4d79d4844c7c4071ac1b499d1407d529a915a5ec464393ccd32838aaa045a2b35b5741faaef9c6ac11b1c65eadc30688ed78d6727e0e45491116113ee3fbd75b','Parent One','Parent/Guardian',NULL,1,1,0,'2026-11-02 00:29:31');
INSERT INTO "users" VALUES(4,'v3_subject','scrypt:32768:8:1$DBLQaZqY1tI5g9oD$b0878690b967b3f7ddeb23b654618e15780546b29f2e3407cf7ebbd90f8e8f3174295a226fa5dac359bc30272e361cd77fc07dddb4020867d2b63e971b0a7ed2','v3_subject','Subject Teacher',NULL,NULL,1,0,'2026-11-02 00:29:31');
INSERT INTO "users" VALUES(5,'v3_class','scrypt:32768:8:1$o3Dlf2yOu1xW98eg$7bb61fb75c9c21cc1490ce39d9c02191581ec99220d752b0b83f00ace3378166f11bdc55c4dbeb23ecb6221f6caf53278fd11d98f3c075a48ab3fe61a6048e1c','v3_class','Class Teacher','Primary 1',NULL,1,0,'2026-11-02 00:29:31');
INSERT INTO "users" VALUES(8,'v3_acct','scrypt:32768:8:1$wmQc88MxJIGQU8XS$ec4ed34ceadc90daf169c4cf5fa1b46b938903f5c5f2a85022b9845cc274bde84bff08af022c33eeac970758b78109da0f909038b27df139b5f03a9934777df9','v3_acct','Accountant',NULL,NULL,1,0,'2026-11-02 00:29:32');
INSERT INTO "users" VALUES(9,'v3_head','scrypt:32768:8:1$Tb2Q5tDj4CulmJ3K$d764fc69191cba714df650829cdfdf6a8e47e335b4d2df5ed5866a4838ee863d4e7741d4e464b8f5473668b6804163474d1548b27dd1d0bab9296690bb3b9232','v3_head','Headteacher',NULL,NULL,1,0,'2026-11-02 00:29:32');
INSERT INTO "users" VALUES(13,'v3_lib','scrypt:32768:8:1$ck7skDjT6ESd3r3l$5944e13a9bc0bcba603c7aa4500038c9220df29e73a486634452ff5a0bd5d78453691c33f653f1d17e37586cdb2d9928f14a793efadf5b7281dc321cd1ad7430','v3_lib','Librarian',NULL,NULL,1,0,'2026-11-02 00:29:33');
INSERT INTO "users" VALUES(14,'v3_store','scrypt:32768:8:1$Nd1kiVbwOK7HiCUn$6b12ed86f764c9cd37e8ec60e29108b628c796011ccb1766ed7fd96828ec237e48cdeff9c18d52110554d960c3eacfbe2e6154bf1a2bf8f1d8315bd07b55ae9f','v3_store','Storekeeper',NULL,NULL,1,0,'2026-11-02 00:29:33');
CREATE INDEX idx_school_records_module_date ON school_records(module_key,event_date);
CREATE INDEX idx_school_records_student ON school_records(student_id);
CREATE INDEX idx_students_class_status ON students(class_id,status);
CREATE INDEX idx_students_admission_date ON students(admission_date);
CREATE INDEX idx_students_name ON students(last_name,first_name);
CREATE INDEX idx_fees_student_date ON fees(student_id,payment_date);
CREATE INDEX idx_invoice_student ON fee_invoices(student_id,due_date);
CREATE INDEX idx_parent_children_student ON parent_children(student_id);
CREATE INDEX idx_audit_created ON audit_log(created_at);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('classes',12);
INSERT INTO "sqlite_sequence" VALUES('users',17);
INSERT INTO "sqlite_sequence" VALUES('students',11);
INSERT INTO "sqlite_sequence" VALUES('audit_log',57);
INSERT INTO "sqlite_sequence" VALUES('school_records',24);
INSERT INTO "sqlite_sequence" VALUES('fee_invoices',2);
INSERT INTO "sqlite_sequence" VALUES('fees',1);
INSERT INTO "sqlite_sequence" VALUES('admission_history',3);
COMMIT;