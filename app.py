import os, io, csv, sqlite3, secrets, time, re, math, json, mimetypes, uuid, unicodedata
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import quote
from flask import Flask, render_template, request, redirect, url_for, flash, session, g, make_response, abort, send_file, jsonify, has_request_context
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from werkzeug.exceptions import HTTPException
from urllib.parse import urlparse
import hashlib, logging
import integrations as INT
import io as _io
import threading
import pyzipper
from PIL import Image, ImageOps, UnidentifiedImageError
Image.MAX_IMAGE_PIXELS = 40_000_000  # refuse decompression bombs

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.environ.get('SCHOOL_DB', os.path.join(BASE_DIR, 'school.db'))
app = Flask(__name__)
IS_PRODUCTION = os.environ.get('APP_ENV', '').lower() == 'production'
if IS_PRODUCTION and os.environ.get('FLASK_DEBUG') == '1':
    raise RuntimeError('Debug mode must never be switched on in production.')


def _secret_key():
    """SECRET_KEY from the environment. Outside production a random key is created once and kept beside the
    database, so everyone is not signed out every time the program restarts."""
    configured = os.environ.get('SECRET_KEY', '').strip()
    if IS_PRODUCTION:
        if len(configured) < 32: raise RuntimeError('SECRET_KEY must be set to at least 32 random characters when APP_ENV=production.')
        return configured
    if configured: return configured
    path = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), '.secret_key')
    try:
        with open(path, encoding='utf-8') as fh:
            value = fh.read().strip()
        if len(value) >= 32: return value
    except OSError: pass
    value = secrets.token_hex(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as fh: fh.write(value)
    except OSError: pass
    return value


app.secret_key = _secret_key()
app.config.update(MAX_CONTENT_LENGTH=8 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_SECURE=(os.environ.get('COOKIE_SECURE', '1' if IS_PRODUCTION else '0') == '1'), PERMANENT_SESSION_LIFETIME=1800)
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
app.config['TEMPLATES_AUTO_RELOAD'] = False

from pwa import register_pwa  # noqa: E402
PWA_ENDPOINTS = register_pwa(app, name='Kings Gate International School', short_name='Kings Gate', theme='#50106e', background='#f7f6fa', description='School management system for Kings Gate International School.')

ROLES = ['Administrator','Proprietor','Headteacher','Teacher','Class Teacher','Subject Teacher','Accountant','Admissions Officer','Librarian','Storekeeper','Matron / Cook','Parent/Guardian','Student']

ASSIGNABLE_ROLES = ['Administrator','Proprietor','Headteacher','Teacher','Admissions Officer','Class Teacher','Subject Teacher','Accountant','Librarian','Storekeeper','Matron / Cook','Parent/Guardian','Student']
STUDENT_ACCESS_ROLES = {'Administrator','Proprietor','Accountant','Headteacher','Admissions Officer','Class Teacher','Subject Teacher','Teacher'}
FINANCE_ROLES = {'Administrator','Accountant','Proprietor','Headteacher'}
RESIDENCES = ('Day','Boarding')
BECE_CLASSES = ('basic 9','jhs 3','j.h.s 3')   # the class whose pupils sit the BECE

def is_bece_class(name):
    return (name or '').strip().lower() in BECE_CLASSES

def _class_name_of(class_id):
    row=db().execute('SELECT name FROM classes WHERE id=?',(int(class_id),)).fetchone() if str(class_id or '').isdigit() else None
    return row['name'] if row else ''

def clean_waec_index(value, class_name, status, student_id=None, conn=None, existing=None, check_clash=True):
    """Validate a BECE index number. Returns (index or None, error or None).
    WAEC's current BECE index numbers have 10 digits (7-digit school number + 3-digit candidate number); 12 are accepted too."""
    v=re.sub(r'[\s-]','',value or '')
    if not v: return None,None
    if v==(existing or '') : return v,None             # a number already on record stays, wherever the pupil moves
    if not is_bece_class(class_name) and status!='Graduated':
        return None,'A BECE index number can only be recorded for Basic 9 pupils (or pupils who have graduated).'
    if not v.isdigit() or len(v) not in (10,12):
        return None,'A BECE index number must be 10 digits (the 7-digit school number and the 3-digit candidate number).'
    if len(v)==12 and not (0 <= int(v[-2:]) <= (date.today().year+1)%100):
        return None,'The last two digits of the BECE index number must be the examination year.'
    clash=check_clash and (conn or db()).execute('SELECT admission_no FROM students WHERE waec_index=? AND id<>?',(v,student_id or 0)).fetchone()
    if clash: return None,f"That BECE index number is already recorded for pupil {clash['admission_no']}."
    return v,None
MANAGE_ROLES = {'Administrator','Headteacher','Admissions Officer'}
REGISTER_ROLES = MANAGE_ROLES | {'Accountant'}   # can register pupils who come for admission and correct their records
VIEW_ALL_ROLES = {'Administrator','Proprietor','Accountant','Headteacher'}


def db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=15)
        g.db.execute('PRAGMA busy_timeout = 15000')
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
        g.db.execute('PRAGMA synchronous = NORMAL')
    return g.db

@app.teardown_appcontext
def close_db(_=None):
    conn = g.pop('db', None)
    if conn is not None: conn.close()


# Primary 1-6 became Basic 1-6 and JHS 1-3 became Basic 7-9 (December 2026).
CLASS_RENAMES={**{f'Primary {i}':f'Basic {i}' for i in range(1,7)},**{f'JHS {i}':f'Basic {i+6}' for i in range(1,4)}}

# Gemstone stream colours for each class, used on the dashboard's class chart. Old names are kept as aliases.
_GEMS=[('Nursery','Pearl','#F0EAD6'),('Kindergarten 1','Agate','#A0522D'),('Kindergarten 2','Topaz','#FFC87C'),
       ('Basic 1','Jasper','#D73B3E'),('Basic 2','Onyx','#353839'),('Basic 3','Beryl','#6FD1C1'),('Basic 4','Amethyst','#9966CC'),
       ('Basic 5','Emerald','#50C878'),('Basic 6','Sapphire','#0F52BA'),('Basic 7','Chrysolite','#B8D430'),('Basic 8','Ruby','#E0115F'),
       ('Basic 9','Diamond','#B9F2FF')]
CLASS_GEMS={name.lower():(stream,colour) for name,stream,colour in _GEMS}
CLASS_GEMS.update({old.lower():CLASS_GEMS[new.lower()] for old,new in CLASS_RENAMES.items()})

def _rename_classes(conn):
    """Rename old class names everywhere they are stored. Safe to run on every start: it only acts while old names remain."""
    old=[r[0] for r in conn.execute('SELECT name FROM classes WHERE name IN (%s)' % ','.join('?'*len(CLASS_RENAMES)),list(CLASS_RENAMES)).fetchall()]
    users=conn.execute('SELECT id,assigned_class FROM users WHERE assigned_class IS NOT NULL').fetchall()
    def new_assigned(v):
        if not v: return v
        if v.startswith(ST_PREFIX):
            return ST_PREFIX+','.join(CLASS_RENAMES.get(n.strip(),n.strip()) for n in v[len(ST_PREFIX):].split(','))
        return CLASS_RENAMES.get(v,v)
    changed_users=[(new_assigned(v),uid) for uid,v in users if new_assigned(v)!=v]
    has_records=conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='school_records'").fetchone()
    if not old and not changed_users:
        if not has_records or not conn.execute('SELECT 1 FROM school_records WHERE class_name IN (%s) LIMIT 1' % ','.join('?'*len(CLASS_RENAMES)),list(CLASS_RENAMES)).fetchone():
            return
    for name in old:
        new=CLASS_RENAMES[name]
        old_id=conn.execute('SELECT id FROM classes WHERE name=?',(name,)).fetchone()[0]
        target=conn.execute('SELECT id FROM classes WHERE name=?',(new,)).fetchone()
        if target:  # the new name already exists: move pupils across, then drop the old class
            conn.execute('UPDATE students SET class_id=? WHERE class_id=?',(target[0],old_id)); conn.execute('DELETE FROM classes WHERE id=?',(old_id,))
        else:
            conn.execute('UPDATE classes SET name=? WHERE id=?',(new,old_id))
    conn.executemany('UPDATE users SET assigned_class=? WHERE id=?',changed_users)
    for old_name,new in CLASS_RENAMES.items():
        conn.execute('UPDATE enrolment_history SET class_name=? WHERE class_name=?',(new,old_name))
    if has_records:
        class_fields={'class_name','requested_class'}|{f[0] for cfg in MODULES.values() for f in cfg['fields'] if f[2]=='class'}
        for rid,cls,payload in conn.execute('SELECT id,class_name,payload_json FROM school_records').fetchall():
            try: p=json.loads(payload)
            except (ValueError,TypeError): p=None
            touched=False
            if isinstance(p,dict):
                for k in class_fields:
                    if isinstance(p.get(k),str) and p[k] in CLASS_RENAMES: p[k]=CLASS_RENAMES[p[k]]; touched=True
            new_cls=CLASS_RENAMES.get(cls,cls)
            if touched or new_cls!=cls:
                conn.execute('UPDATE school_records SET class_name=?,payload_json=? WHERE id=?',(new_cls,json.dumps(p,ensure_ascii=False) if touched else payload,rid))
    conn.execute("INSERT INTO audit_log(user_id,action,entity,entity_id,details) VALUES(NULL,'update','class',NULL,'Renamed Primary 1-6 to Basic 1-6 and JHS 1-3 to Basic 7-9')")

def init_db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try: conn.execute('PRAGMA journal_mode = WAL')  # readers never block the writer; safer against power cuts
    except sqlite3.DatabaseError: pass
    conn.execute('PRAGMA foreign_keys = ON')
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
      password_hash TEXT NOT NULL, full_name TEXT NOT NULL, role TEXT NOT NULL,
      assigned_class TEXT, student_id INTEGER, active INTEGER NOT NULL DEFAULT 1, must_change_password INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS classes (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
      stream TEXT DEFAULT '', active INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS students (
      id INTEGER PRIMARY KEY AUTOINCREMENT, admission_no TEXT UNIQUE NOT NULL,
      first_name TEXT NOT NULL, last_name TEXT NOT NULL, dob TEXT, gender TEXT,
      nationality TEXT DEFAULT 'Ghanaian', address TEXT, admission_date TEXT NOT NULL,
      class_id INTEGER REFERENCES classes(id), guardian_name TEXT, guardian_phone TEXT,
      guardian_email TEXT, guardian_occupation TEXT, guardian_address TEXT,
      emergency_name TEXT, emergency_phone TEXT, status TEXT NOT NULL DEFAULT 'Active',
      notes TEXT DEFAULT '', photo_path TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS enrolment_history (
      id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL REFERENCES students(id),
      class_name TEXT, academic_year TEXT, term TEXT, status TEXT, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS fees (
      id INTEGER PRIMARY KEY AUTOINCREMENT, receipt_no TEXT UNIQUE NOT NULL,
      student_id INTEGER NOT NULL REFERENCES students(id), amount REAL NOT NULL CHECK(amount > 0),
      payment_date TEXT NOT NULL, payment_method TEXT NOT NULL, purpose TEXT NOT NULL,
      received_by TEXT NOT NULL, notes TEXT DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS fee_invoices (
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
    CREATE TABLE IF NOT EXISTS parent_children (
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
      relationship TEXT NOT NULL DEFAULT 'Parent/Guardian',
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY(user_id, student_id)
    );
    CREATE TABLE IF NOT EXISTS document_files (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      original_name TEXT NOT NULL, stored_name TEXT UNIQUE NOT NULL,
      mime_type TEXT NOT NULL, size_bytes INTEGER NOT NULL,
      category TEXT NOT NULL, student_id INTEGER REFERENCES students(id),
      uploaded_by INTEGER NOT NULL REFERENCES users(id),
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS login_attempts (username TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS import_batches (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), rows_json TEXT NOT NULL, errors_json TEXT NOT NULL, created_at REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS admission_history (
      id INTEGER PRIMARY KEY AUTOINCREMENT, record_id INTEGER NOT NULL, status TEXT NOT NULL, previous_status TEXT,
      changed_by INTEGER, notes TEXT DEFAULT '', changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS message_log (
      id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT NOT NULL, recipient TEXT NOT NULL, subject TEXT DEFAULT '', body TEXT DEFAULT '',
      status TEXT NOT NULL, provider_ref TEXT DEFAULT '', error TEXT DEFAULT '', student_id INTEGER, sent_by INTEGER,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS momo_payments (
      id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT NOT NULL UNIQUE, student_id INTEGER NOT NULL REFERENCES students(id), invoice_no TEXT NOT NULL,
      amount REAL NOT NULL, phone TEXT NOT NULL, network TEXT NOT NULL, status TEXT NOT NULL, provider TEXT NOT NULL DEFAULT 'paystack',
      message TEXT DEFAULT '', initiated_by INTEGER, fee_id INTEGER, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS audit_log (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER REFERENCES users(id),
      action TEXT NOT NULL, entity TEXT, entity_id INTEGER, details TEXT,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS id_card_issues (kind TEXT NOT NULL, ref_id INTEGER NOT NULL, issued TEXT NOT NULL, expires TEXT NOT NULL, stage TEXT,
      PRIMARY KEY (kind, ref_id));
    CREATE TABLE IF NOT EXISTS report_delete_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, record_id INTEGER NOT NULL, student_id INTEGER NOT NULL, requested_by INTEGER,
      reason TEXT NOT NULL, snapshot_json TEXT, status TEXT NOT NULL DEFAULT 'Pending', decided_by INTEGER, decided_at TEXT, decision_note TEXT,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL REFERENCES students(id), parent_user_id INTEGER NOT NULL REFERENCES users(id), subject TEXT NOT NULL, started_by INTEGER, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, last_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS conversation_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, sender_id INTEGER, body TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS conversation_reads (conversation_id INTEGER NOT NULL, user_id INTEGER NOT NULL, last_read_id INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(conversation_id, user_id));
    CREATE INDEX IF NOT EXISTS idx_conv_parent ON conversations(parent_user_id);
    CREATE INDEX IF NOT EXISTS idx_conv_msgs ON conversation_messages(conversation_id);
    CREATE TABLE IF NOT EXISTS fee_adjustments (id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL REFERENCES students(id), invoice_no TEXT NOT NULL,
      kind TEXT NOT NULL, amount REAL NOT NULL CHECK(amount > 0), reason TEXT NOT NULL, created_by INTEGER, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS promotions (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, created_by INTEGER,
      academic_year TEXT, changes_json TEXT NOT NULL, snapshot TEXT, undone INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS bece_results (id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
      exam_year INTEGER NOT NULL, subject TEXT NOT NULL, grade INTEGER NOT NULL CHECK(grade BETWEEN 0 AND 9), updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      UNIQUE(student_id, exam_year, subject));
    CREATE TABLE IF NOT EXISTS offline_sync (id TEXT PRIMARY KEY, user_id INTEGER, path TEXT, status TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS school_records (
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
    CREATE INDEX IF NOT EXISTS idx_school_records_module_date ON school_records(module_key,event_date);
    CREATE INDEX IF NOT EXISTS idx_school_records_student ON school_records(student_id);
    CREATE INDEX IF NOT EXISTS idx_students_class_status ON students(class_id,status);
    CREATE INDEX IF NOT EXISTS idx_students_admission_date ON students(admission_date);
    CREATE INDEX IF NOT EXISTS idx_students_name ON students(last_name,first_name);
    CREATE INDEX IF NOT EXISTS idx_fees_student_date ON fees(student_id,payment_date);
    CREATE INDEX IF NOT EXISTS idx_invoice_student ON fee_invoices(student_id,due_date);
    CREATE INDEX IF NOT EXISTS idx_parent_children_student ON parent_children(student_id);
    CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
    ''')
    student_cols={r[1] for r in conn.execute('PRAGMA table_info(students)').fetchall()}
    if 'photo_path' not in student_cols:
        conn.execute('ALTER TABLE students ADD COLUMN photo_path TEXT')
    if 'residence' not in student_cols:  # 'Day' or 'Boarding'; empty until the school records it
        conn.execute('ALTER TABLE students ADD COLUMN residence TEXT')
    if 'waec_index' not in student_cols:  # WAEC BECE index number, for Basic 9 candidates
        conn.execute('ALTER TABLE students ADD COLUMN waec_index TEXT')
    if 'bece_year' not in student_cols:   # the BECE sitting (year) the pupil is a candidate for
        conn.execute('ALTER TABLE students ADD COLUMN bece_year INTEGER')
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_students_waec_index ON students(waec_index) WHERE waec_index IS NOT NULL AND waec_index<>''")
    invoice_cols={r[1] for r in conn.execute('PRAGMA table_info(fee_invoices)').fetchall()}
    if 'new_admission' not in invoice_cols:   # 1 when the invoice was billed at new-admission fees
        conn.execute('ALTER TABLE fee_invoices ADD COLUMN new_admission INTEGER NOT NULL DEFAULT 0')
    user_cols={r[1] for r in conn.execute('PRAGMA table_info(users)').fetchall()}
    if 'must_change_password' not in user_cols:
        conn.execute('ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0')
    if 'super_admin' not in user_cols:
        conn.execute('ALTER TABLE users ADD COLUMN super_admin INTEGER NOT NULL DEFAULT 0')
    for col in ('phone', 'email'):      # where the install-app link is sent
        if col not in user_cols: conn.execute(f'ALTER TABLE users ADD COLUMN {col} TEXT')
    for col, kind in (('totp_secret', 'TEXT'), ('totp_on', 'INTEGER NOT NULL DEFAULT 0'), ('totp_last', 'INTEGER NOT NULL DEFAULT 0'), ('recovery_json', 'TEXT')):
        if col not in user_cols: conn.execute(f'ALTER TABLE users ADD COLUMN {col} {kind}')   # two-step sign-in
    default_admin=conn.execute('SELECT id,password_hash FROM users WHERE username=?',('admin',)).fetchone()
    if default_admin and check_password_hash(default_admin[1], 'ChangeMe123!'):
        conn.execute('UPDATE users SET must_change_password=1 WHERE id=?',(default_admin[0],))
    _rename_classes(conn)
    # Default classes are added only to a brand-new system. Once the school has its own list, deleted or renamed
    # classes stay gone.
    if not conn.execute('SELECT 1 FROM classes LIMIT 1').fetchone():
        defaults = ['Creche','Nursery','Kindergarten'] + [f'Basic {i}' for i in range(1,10)]
        for name in defaults:
            conn.execute('INSERT OR IGNORE INTO classes(name) VALUES (?)', (name,))
    # Migrate existing one-child portal accounts into the normalized relationship table.
    conn.execute("INSERT OR IGNORE INTO parent_children(user_id,student_id) SELECT id,student_id FROM users WHERE role='Parent/Guardian' AND student_id IS NOT NULL")
    count = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    if count == 0:
        initial_password = os.environ.get('ADMIN_INITIAL_PASSWORD')
        initial_username = os.environ.get('ADMIN_INITIAL_USERNAME', 'admin').strip() or 'admin'
        if os.environ.get('APP_ENV', '').lower() == 'production' and (not initial_password or len(initial_password) < 16):
            conn.close()
            raise RuntimeError('For first production startup, set ADMIN_INITIAL_PASSWORD to a unique password of at least 16 characters.')
        initial_password = initial_password or 'ChangeMe123!'
        conn.execute('INSERT INTO users(username,password_hash,full_name,role,must_change_password) VALUES(?,?,?,?,1)',
                     (initial_username, generate_password_hash(initial_password), 'System Administrator', 'Administrator'))
    _ensure_super_admin(conn)
    conn.commit(); conn.close()


def _ensure_super_admin(conn):
    """Make sure one Super Admin exists. When there is none, promote an active Administrator: the one named by
    SUPER_ADMIN_USERNAME, otherwise the initial admin account (ADMIN_INITIAL_USERNAME, default 'admin'), otherwise the oldest."""
    if conn.execute("SELECT 1 FROM users WHERE role='Administrator' AND super_admin=1 AND active=1").fetchone(): return
    for name in (os.environ.get('SUPER_ADMIN_USERNAME','').strip(), os.environ.get('ADMIN_INITIAL_USERNAME','admin').strip() or 'admin'):
        row=conn.execute("SELECT id FROM users WHERE username=? AND role='Administrator' AND active=1",(name,)).fetchone() if name else None
        if row: break
    else:
        row=conn.execute("SELECT id FROM users WHERE role='Administrator' AND active=1 ORDER BY id LIMIT 1").fetchone()
    if row: conn.execute('UPDATE users SET super_admin=1 WHERE id=?',(row[0],))


SCHOOL_CODE=''.join(ch for ch in os.environ.get('SCHOOL_CODE','KGI').upper() if ch.isalnum()) or 'KGI'
DASHBOARD_ROLES={'Administrator','Proprietor','Accountant','Headteacher','Admissions Officer','Class Teacher','Subject Teacher','Teacher'}

def home_url(user=None):
    """Landing page that each role is actually permitted to open."""
    user=user if user is not None else current_user()
    if not user: return url_for('login')
    role=user['role']
    if role in {'Parent/Guardian','Student'}: return url_for('portal')
    if role in DASHBOARD_ROLES: return url_for('dashboard')
    if role=='Librarian': return url_for('module_list',key='library')
    if role=='Storekeeper': return url_for('module_list',key='inventory')
    if role=='Matron / Cook': return url_for('boarders')
    return url_for('module_list',key='calendar')

def _pw_fingerprint(password_hash):
    return hashlib.sha256(('fp:' + str(password_hash)).encode('utf-8')).hexdigest()[:20]


def current_user():
    if 'user' not in g:
        uid = session.get('user_id')
        user = db().execute('SELECT * FROM users WHERE id=? AND active=1', (uid,)).fetchone() if uid else None
        # A changed password ends every older session for that account.
        if user is not None and session.get('pwv') != _pw_fingerprint(user['password_hash']):
            user = None; session.clear()
        g.user = user
    return g.get('user')

@app.context_processor
def inject_globals():
    return {'home_url': home_url, 'current_user': current_user(), 'school_name': 'Kings Gate International School', 'today': date.today().isoformat()}


TEACHER_ROLES={'Class Teacher','Subject Teacher','Teacher'}
SUBJECT_TEACHER_CLASSES=['Basic 7','Basic 8','Basic 9']
ST_PREFIX='ST:'
SUBJECT_TEACHER_CHOICES=[('Basic 7','Basic 8'),('Basic 8','Basic 9'),('Basic 7','Basic 9'),('Basic 7','Basic 8','Basic 9')]
def st_value(names): return ST_PREFIX+','.join(names)
def st_label(names): return names[0] if len(names)==1 else ', '.join(names[:-1])+' & '+names[-1]
def parse_assigned(value):
    """Split a stored assigned_class into (class names, is_subject_teacher_choice). 'ST:Basic 7,Basic 8' is a subject-teacher choice; anything else is a plain class name."""
    value=(value or '').strip()
    if value.startswith(ST_PREFIX): return [n.strip() for n in value[len(ST_PREFIX):].split(',') if n.strip()], True
    return ([value] if value else []), False
def assigned_label(value):
    names,_=parse_assigned(value); return st_label(names) if names else ''
def normalise_assigned(role,value):
    """Validate the class chosen on the user form. Returns the value to store, or False when it is not allowed for the role."""
    value=(value or '').strip()
    if not value: return None
    names,is_st=parse_assigned(value)
    if is_st:
        if role!='Subject Teacher' or not names or any(n not in SUBJECT_TEACHER_CLASSES for n in names) or len(set(names))!=len(names): return False
        return st_value(sorted(names,key=SUBJECT_TEACHER_CLASSES.index))
    if role=='Subject Teacher' and value in SUBJECT_TEACHER_CLASSES: return st_value([value])
    return value
def class_scope(user):
    """Class names a signed-in teacher may work in, or None when the user is not class-limited.
    Class and general teachers: their assigned class. Subject teachers: the JHS classes (Basic 7-9) chosen for them (one, two or all three);
    accounts created before this choice existed, or with no class chosen, keep Basic 7, Basic 8 and Basic 9."""
    if not user or user['role'] not in TEACHER_ROLES: return None
    names,is_st=parse_assigned(user['assigned_class'])
    if user['role']=='Subject Teacher' and not is_st:
        names+=[c for c in SUBJECT_TEACHER_CLASSES if c not in names]
    return names
app.jinja_env.filters['assigned_label']=assigned_label
def _in(names): return '('+','.join('?'*len(names))+')'

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not current_user():
            flash('Please sign in to continue.', 'warning'); return redirect(url_for('login'))
        return fn(*args, **kwargs)
    return wrapped


def roles_required(*roles):
    def deco(fn):
        @wraps(fn)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user()['role'] not in roles:
                abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return deco


def audit(action, entity=None, entity_id=None, details=''):
    if action == 'view' and has_request_context() and request.headers.get('X-KG-Prefetch'): return   # background offline download, not a person viewing
    u = current_user()
    db().execute('INSERT INTO audit_log(user_id,action,entity,entity_id,details) VALUES(?,?,?,?,?)',
                 (u['id'] if u else None, action, entity, entity_id, details))
    db().commit()


def make_admission_no():
    year = date.today().year
    # Find the next unused sequence instead of relying on COUNT(), which breaks after deletions/imports.
    rows = db().execute("SELECT admission_no FROM students WHERE admission_no LIKE ?", (f'{SCHOOL_CODE}-{year}-%',)).fetchall()
    used = {r['admission_no'] for r in rows}
    n = 1
    while f'{SCHOOL_CODE}-{year}-{n:04d}' in used:
        n += 1
    return f'{SCHOOL_CODE}-{year}-{n:04d}'

@app.route('/')
def index():
    return redirect(home_url())

_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username','').strip()[:150]
        conn = db()
        attempt = conn.execute('SELECT attempts, locked_until FROM login_attempts WHERE username=?', (username,)).fetchone()
        now = time.time()
        if attempt and attempt['locked_until'] > now:
            flash('Too many sign-in attempts. Wait 15 minutes before trying again.', 'error')
            return render_template('login.html'), 429
        user = conn.execute('SELECT * FROM users WHERE username=? AND active=1', (username,)).fetchone()
        supplied_password = request.form.get('password', '')[:1024]
        # Always check a hash so the response time does not reveal whether a username exists.
        password_ok = check_password_hash(user['password_hash'] if user else _DUMMY_HASH, supplied_password)
        if user and password_ok:
            conn.execute('DELETE FROM login_attempts WHERE username=?', (username,)); conn.commit()
            if user['totp_on']:   # second step: a code from the authenticator app
                session.clear(); session['pending_2fa'] = user['id']; session['pending_at'] = time.time(); session['csrf'] = secrets.token_hex(32)
                return redirect(url_for('login_two_step'))
            session.clear(); session.permanent = True; session['user_id'] = user['id']; session['pwv'] = _pw_fingerprint(user['password_hash']); session['csrf'] = secrets.token_hex(32)
            audit('login','user',user['id'],'Successful sign-in')
            return redirect(url_for('change_password') if user['must_change_password'] else home_url(user))
        attempts = (attempt['attempts'] if attempt and attempt['locked_until'] <= now else 0) + 1
        locked_until = now + 900 if attempts >= 5 else 0
        conn.execute('INSERT INTO login_attempts(username,attempts,locked_until) VALUES(?,?,?) ON CONFLICT(username) DO UPDATE SET attempts=excluded.attempts, locked_until=excluded.locked_until', (username, attempts, locked_until)); conn.commit()
        flash('Invalid username or password.', 'error')
        if '@' in username:
            # Accounts sign in with a username. Shown for any input containing '@', whether or not such an
            # account exists, so it reveals nothing about which usernames are registered.
            flash('Sign in with your username, not your email address. Your system administrator can tell you your username.', 'warning')
    return render_template('login.html')

@app.route('/logout', methods=['POST'])
@login_required
def logout():
    audit('logout','user',current_user()['id'],'Signed out'); session.clear(); return redirect(url_for('login'))

@app.before_request
def enforce_password_rotation():
    if request.endpoint not in ({'login','change_password','logout','static','install_page'} | PWA_ENDPOINTS) and current_user() and current_user()['must_change_password']:
        return redirect(url_for('change_password'))

@app.before_request
def csrf_guard():
    if request.method == 'POST' and request.endpoint not in ('login','paystack_webhook'):
        token = session.get('csrf')
        supplied = request.form.get('_csrf','')
        if not token or not secrets.compare_digest(token, supplied):
            abort(400, 'Your session token is missing or expired. Refresh the page and try again.')

@app.context_processor
def csrf_context():
    return {'csrf_token': session.get('csrf','')}

def is_teaching_staff(p):
    """Teaching staff: marked 'Teaching', or (when not marked) a position that mentions teaching."""
    return p.get('staff_type') == 'Teaching' or (not p.get('staff_type') and 'teach' in (p.get('position') or '').lower())

def staff_summary():
    """Current staff (everyone not separated) by sex and by teaching or non-teaching."""
    staff = [r['payload'] for r in _records('staff') if r['payload'].get('employment_status', 'Active') != 'Separated']
    def split(rows): return {'all': len(rows), 'male': sum(p.get('gender') == 'Male' for p in rows), 'female': sum(p.get('gender') == 'Female' for p in rows)}
    teaching = [p for p in staff if is_teaching_staff(p)]; other = [p for p in staff if not is_teaching_staff(p)]
    return {'total': split(staff), 'teaching': split(teaching), 'non_teaching': split(other),
            'on_leave': sum(p.get('employment_status') == 'On leave' for p in staff),
            'no_sex': sum(p.get('gender') not in ('Male', 'Female') for p in staff), 'no_type': sum(not p.get('staff_type') for p in staff)}

@app.route('/dashboard')
@roles_required(*sorted(DASHBOARD_ROLES))
def dashboard():
    conn = db(); user = current_user()
    scope = class_scope(user); scoped = scope is not None
    if scoped and not scope:
        abort(403)
    scope_sql = f' AND c.name IN {_in(scope)}' if scoped else ''
    scope_args = list(scope) if scoped else []
    base = 'FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE 1=1' + scope_sql
    today = date.today()

    total = conn.execute('SELECT COUNT(*) ' + base, scope_args).fetchone()[0]
    status_counts = {r['status']: r['n'] for r in conn.execute('SELECT s.status status, COUNT(*) n ' + base + ' GROUP BY s.status', scope_args)}
    active = status_counts.get('Active', 0)
    transferred = status_counts.get('Transferred', 0)
    withdrawn = status_counts.get('Withdrawn', 0)
    graduated = status_counts.get('Graduated', 0)

    # Gender is reported for ACTIVE students so it reconciles with the Active card and the class chart.
    genders = {'Male': 0, 'Female': 0, 'Other': 0, 'Unspecified': 0}
    for r in conn.execute("SELECT COALESCE(NULLIF(s.gender,''),'Unspecified') g, COUNT(*) n " + base + " AND s.status='Active' GROUP BY g", scope_args):
        genders[r['g'] if r['g'] in genders else 'Other'] += r['n']

    # Day and boarding split of ACTIVE students; pupils with nothing recorded are counted separately.
    residence = {'Day': 0, 'Boarding': 0, 'none': 0}
    for r in conn.execute("SELECT COALESCE(NULLIF(s.residence,''),'none') r, COUNT(*) n " + base + " AND s.status='Active' GROUP BY r", scope_args):
        residence[r['r'] if r['r'] in residence else 'none'] += r['n']

    # Breakdown shown on the Day students and Boarding students tiles: registered (any status), active boys and girls, admitted this month.
    res_split = {}
    for kind in ('Day', 'Boarding'):
        q = lambda extra='', args=(): conn.execute('SELECT COUNT(*) ' + base + ' AND s.residence=?' + extra, scope_args + [kind] + list(args)).fetchone()[0]
        res_split[kind] = {'registered': q(), 'boys': q(" AND s.status='Active' AND s.gender='Male'"), 'girls': q(" AND s.status='Active' AND s.gender='Female'"),
                           'new': q(' AND s.admission_date>=? AND s.admission_date<=?', (today.replace(day=1).isoformat(), today.isoformat()))}

    # Active enrolment per class. Anything not in a listed class is shown as Unassigned so the chart always adds up to Active.
    class_rows = [dict(r) for r in conn.execute(
        "SELECT c.id, c.name, COUNT(s.id) n FROM classes c LEFT JOIN students s ON s.class_id=c.id AND s.status='Active' "
        "WHERE c.active=1" + (f' AND c.name IN {_in(scope)}' if scoped else '') + " GROUP BY c.id ORDER BY c.id", scope_args)]
    for r in class_rows:
        r['stream'], r['colour'] = CLASS_GEMS.get((r['name'] or '').strip().lower(), ('', ''))
    unassigned = 0 if scoped else max(0, active - sum(r['n'] for r in class_rows))
    if unassigned:
        class_rows.append({'id': None, 'name': 'Unassigned', 'n': unassigned})

    # Admissions for the last 12 calendar months including the current one; empty months are shown as 0.
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append((y, m)); m -= 1
        if m == 0: y, m = y - 1, 12
    months.reverse()
    first_day = date(months[0][0], months[0][1], 1).isoformat()
    counts = {r['mo']: r['n'] for r in conn.execute(
        "SELECT substr(s.admission_date,1,7) mo, COUNT(*) n " + base + " AND s.admission_date>=? AND s.admission_date<=? GROUP BY mo",
        scope_args + [first_day, today.isoformat()])}
    month_rows = [{'key': f'{yy}-{mm:02d}', 'label': date(yy, mm, 1).strftime('%b %Y'), 'n': counts.get(f'{yy}-{mm:02d}', 0)} for yy, mm in months]
    new_this_month = month_rows[-1]['n']

    # Attendance entered today (scoped to a teacher's own class) and fees collected this month.
    # Fee totals are financial data: only leadership roles see them, never teachers or the admissions officer.
    att_sql = "SELECT COUNT(*) total, COALESCE(SUM(CASE WHEN status IN ('Present','Late') THEN 1 ELSE 0 END),0) present FROM school_records WHERE module_key='attendance' AND event_date=?"
    att_args = [today.isoformat()]
    if scoped:
        att_sql += f' AND class_name IN {_in(scope)}'; att_args += scope
    att = conn.execute(att_sql, att_args).fetchone()
    attendance_today, present_today = att['total'], att['present']
    show_fees = user['role'] in {'Administrator', 'Proprietor', 'Accountant', 'Headteacher'}
    fees_month, arrears = _fee_tile_figures() if show_fees else (None, None)
    recent = conn.execute('SELECT s.*, c.name class_name ' + base + ' ORDER BY s.created_at DESC, s.id DESC LIMIT 8', scope_args).fetchall()
    staff_counts = staff_summary() if user['role'] in MODULES['staff']['roles'] else None
    cards_due_now = cards_due() if user['role'] in ('Administrator','Proprietor','Accountant','Headteacher') else None
    return render_template('dashboard.html', cards_due=cards_due_now, staff_counts=staff_counts, total=total, active=active, transferred=transferred, withdrawn=withdrawn, graduated=graduated,
                           genders=genders, residence=residence, res_split=res_split, class_rows=class_rows, month_rows=month_rows, recent=recent, new_this_month=new_this_month,
                           class_count=len([r for r in class_rows if r['id']]), unassigned=unassigned,
                           attendance_today=attendance_today, present_today=present_today, fees_month=fees_month, show_fees=show_fees, arrears=arrears)

def _save_passport_photo(upload, category, old_path=None):
    """Validate, normalize and privately store a passport photograph."""
    if not upload or not upload.filename:
        return old_path
    if category not in {'students', 'staff'}:
        raise ValueError('Invalid photograph category.')
    limit = 5 * 1024 * 1024
    if upload.content_length and upload.content_length > limit:
        raise ValueError('Passport photo must be 5 MB or smaller.')
    data = upload.stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Passport photo must be 5 MB or smaller.')
    if not data:
        raise ValueError('Choose a photograph to upload.')
    try:
        from io import BytesIO
        with Image.open(BytesIO(data)) as source:
            if source.format not in {'JPEG', 'PNG', 'WEBP'}:
                raise ValueError('Upload a valid JPEG, PNG or WebP image.')
            if source.width < 50 or source.height < 50 or source.width > 8000 or source.height > 8000:
                raise ValueError('Photograph dimensions must be between 50 and 8000 pixels.')
            source.verify()
        with Image.open(BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail((1600, 1600))
            folder = os.path.join(document_upload_dir(), 'passport_photos', category)
            os.makedirs(folder, exist_ok=True)
            filename = uuid.uuid4().hex + '.jpg'
            target = os.path.join(folder, filename)
            image.save(target, format='JPEG', quality=88, optimize=True)
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ValueError('The selected file is not a valid, readable photograph.')
    return os.path.relpath(target, document_upload_dir()).replace(os.sep, '/')

@app.route('/private/passport/<path:photo_path>')
@login_required
def private_passport_photo(photo_path):
    # Resolve only paths stored by this application and keep all images private.
    root=os.path.realpath(os.path.join(document_upload_dir(),'passport_photos'))
    requested=photo_path.replace('\\','/')
    if requested.startswith('passport_photos/'):
        requested=requested[len('passport_photos/'):]
    target=os.path.realpath(os.path.join(root,requested))
    if not target.startswith(root + os.sep) or not os.path.isfile(target): abort(404)
    user=current_user(); role=user['role']
    stored=os.path.relpath(target,root).replace(os.sep,'/')
    if stored.startswith('students/'):
        canonical='passport_photos/'+stored
        row=db().execute('SELECT id,class_id FROM students WHERE photo_path=?',(canonical,)).fetchone()
        if not row: abort(404)
        if role in {'Parent/Guardian'}:
            allowed=db().execute('SELECT 1 FROM parent_children WHERE user_id=? AND student_id=?',(user['id'],row['id'])).fetchone()
            if not allowed: abort(403)
        elif role=='Student':
            if user['student_id'] != row['id']: abort(403)
        elif role in {'Administrator','Proprietor','Headteacher','Admissions Officer','Accountant'}:
            # Accountants need profile photographs for identity checks on fee and payment records.
            pass
        elif role in TEACHER_ROLES:
            class_row=db().execute('SELECT name FROM classes WHERE id=?',(row['class_id'],)).fetchone() if row['class_id'] else None
            if not class_row or class_row['name'] not in class_scope(user): abort(403)
        else: abort(403)
    elif stored.startswith('staff/'):
        if role not in {'Administrator','Proprietor','Headteacher','Accountant'}: abort(403)
        # Staff photo records are stored as payload JSON. Verify the requested
        # path is referenced by an existing staff record before serving it.
        found=False
        for item in db().execute("SELECT payload_json FROM school_records WHERE module_key='staff'").fetchall():
            try: payload=json.loads(item['payload_json'])
            except (ValueError,TypeError): continue
            if payload.get('passport_photo_path')=='passport_photos/'+stored: found=True; break
        if not found: abort(404)
    else: abort(404)
    response=send_file(target,conditional=True,max_age=0)
    response.headers['Cache-Control']='private, no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    return response

@app.route('/students')
@roles_required(*STUDENT_ACCESS_ROLES)
def students():
    conn=db(); q=request.args.get('q','').strip(); selected_student=request.args.get('student_id',''); class_id=request.args.get('class_id',''); status=request.args.get('status',''); gender=request.args.get('gender','')
    sql='SELECT s.*, c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE 1=1'; args=[]
    if selected_student.isdigit(): sql += ' AND s.id=?'; args.append(int(selected_student))
    if q: sql += ' AND (s.first_name||\' \'||s.last_name LIKE ? OR s.admission_no LIKE ? OR s.guardian_phone LIKE ? OR s.waec_index LIKE ?)'; args += [f'%{q}%']*4
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    if status: sql+=' AND s.status=?'; args.append(status)
    if gender: sql+=' AND s.gender=?'; args.append(gender)
    residence=request.args.get('residence','')
    if residence in RESIDENCES: sql+=' AND s.residence=?'; args.append(residence)
    elif residence=='none': sql+=" AND COALESCE(s.residence,'')=''"
    _sc=class_scope(current_user())
    if _sc is not None:
        if not _sc: abort(403)
        sql+=f' AND c.name IN {_in(_sc)}'; args+=_sc
    sql+=' ORDER BY s.last_name,s.first_name'
    rows=conn.execute(sql,args).fetchall()
    return render_template('students.html', students=rows, student_choices=[x for x in conn.execute("SELECT s.id,s.admission_no,s.first_name,s.last_name,s.class_id,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id ORDER BY s.last_name,s.first_name").fetchall() if (_sc is None or x['class_name'] in _sc) and (not class_id.isdigit() or x['class_id']==int(class_id))], classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall(), filters={'q':q,'student_id':selected_student,'class_id':class_id,'status':status,'gender':gender,'residence':request.args.get('residence','')}, can_manage=current_user()['role'] in MANAGE_ROLES, can_register=current_user()['role'] in REGISTER_ROLES)

@app.route('/students/new', methods=['GET','POST'])
@roles_required(*REGISTER_ROLES)
def student_new():
    conn=db(); classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall()
    if request.method=='POST':
        f=request.form; first=f.get('first_name','').strip(); last=f.get('last_name','').strip(); adm=f.get('admission_no','').strip() or make_admission_no()
        valid_status={'Active','Transferred','Withdrawn','Graduated'}; valid_gender={'','Male','Female','Other'}
        try: date.fromisoformat(f.get('admission_date',''))
        except ValueError: flash('Enter a valid admission date.','error'); return render_template('student_form.html', student=None, classes=classes, admission_no=adm, title='Register student', form=request.form)
        if f.get('dob'):
            try: date.fromisoformat(f.get('dob'))
            except ValueError: flash('Enter a valid date of birth.','error'); return render_template('student_form.html', student=None, classes=classes, admission_no=adm, title='Register student', form=request.form)
        if not first or not last or not f.get('admission_date'):
            flash('First name, last name, and admission date are required.','error')
        elif f.get('status','Active') not in valid_status or f.get('gender','') not in valid_gender or f.get('residence','') not in ('',)+RESIDENCES:
            flash('Choose a valid enrolment status, gender and day/boarding status.','error')
        elif f.get('class_id','').isdigit() and not conn.execute('SELECT 1 FROM classes WHERE id=? AND active=1',(int(f['class_id']),)).fetchone():
            flash('Choose a valid active class.','error')
        elif f.get('dob') and date.fromisoformat(f['dob']) > date.today():
            flash('Date of birth cannot be in the future.','error')
        elif f.get('guardian_phone','').strip() and conn.execute('SELECT 1 FROM students WHERE lower(first_name)=lower(?) AND lower(last_name)=lower(?) AND dob=? AND guardian_phone=?',(first,last,f.get('dob') or None,f.get('guardian_phone','').strip())).fetchone():
            flash('A possible duplicate student exists with the same name, date of birth and guardian phone. Review the directory before registering again.','error')
        elif conn.execute('SELECT 1 FROM students WHERE admission_no=?',(adm,)).fetchone():
            flash('That admission number already exists. Please use a unique number.','error')
        elif clean_waec_index(f.get('waec_index'),_class_name_of(f.get('class_id')),f.get('status','Active'))[1]:
            flash(clean_waec_index(f.get('waec_index'),_class_name_of(f.get('class_id')),f.get('status','Active'))[1],'error')
        else:
            class_id=int(f['class_id']) if f.get('class_id','').isdigit() else None
            try: photo_path=_save_passport_photo(request.files.get('passport_photo'),'students')
            except ValueError as exc:
                flash(str(exc),'error'); return render_template('student_form.html', student=None, classes=classes, admission_no=adm, title='Register student', form=request.form)
            cur=conn.execute('''INSERT INTO students(admission_no,first_name,last_name,dob,gender,nationality,address,admission_date,class_id,guardian_name,guardian_phone,guardian_email,guardian_occupation,guardian_address,emergency_name,emergency_phone,status,notes,photo_path)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(adm,first,last,f.get('dob') or None,f.get('gender') or None,f.get('nationality') or 'Ghanaian',f.get('address','').strip(),f['admission_date'],class_id,f.get('guardian_name','').strip(),f.get('guardian_phone','').strip(),f.get('guardian_email','').strip(),f.get('guardian_occupation','').strip(),f.get('guardian_address','').strip(),f.get('emergency_name','').strip(),f.get('emergency_phone','').strip(),f.get('status','Active'),f.get('notes','').strip(),photo_path))
            sid=cur.lastrowid
            conn.execute('UPDATE students SET residence=? WHERE id=?',(f.get('residence') or None,sid))
            waec=clean_waec_index(f.get('waec_index'),_class_name_of(f.get('class_id')),f.get('status','Active'))[0]
            if waec: conn.execute('UPDATE students SET waec_index=? WHERE id=?',(waec,sid))
            cls=conn.execute('SELECT name FROM classes WHERE id=?',(class_id,)).fetchone()
            conn.execute('INSERT INTO enrolment_history(student_id,class_name,academic_year,term,status) VALUES(?,?,?,?,?)',(sid,cls['name'] if cls else '',date.today().year,'Current',f.get('status','Active')))
            conn.commit(); audit('create','student',sid,adm); flash(f'Student record saved. Admission number: {adm}. To bill the new-admission fees, choose "Bill fees" on this page.','success'); return redirect(url_for('student_detail', student_id=sid))
    return render_template('student_form.html', student=None, classes=classes, admission_no=make_admission_no(), title='Register student', form=request.form)

@app.route('/students/bece-index', methods=['GET','POST'])
@roles_required(*sorted(MANAGE_ROLES))
def students_bece_index():
    """Enter the WAEC BECE index numbers for the Basic 9 class in one go."""
    conn=db()
    bece=[c for c in conn.execute('SELECT id,name FROM classes WHERE active=1 ORDER BY id').fetchall() if is_bece_class(c['name'])]
    ids=[c['id'] for c in bece]
    rows=conn.execute(f"SELECT s.id,s.admission_no,s.first_name,s.last_name,s.waec_index,s.bece_year,s.status,c.name class_name FROM students s JOIN classes c ON c.id=s.class_id WHERE s.status='Active' AND s.class_id IN {_in(ids) if ids else '(NULL)'} ORDER BY s.last_name,s.first_name",ids).fetchall()
    if request.method=='POST':
        errors=[]; changes=[]; seen={}
        form_ids=[r['id'] for r in rows]
        for r in rows:
            raw=request.form.get(f'w_{r["id"]}')
            if raw is None: continue
            v,err=clean_waec_index(raw,r['class_name'],r['status'],r['id'],conn,existing=r['waec_index'],check_clash=False)
            if not err and v:                                   # pupils on this form are checked against each other below
                other=conn.execute(f"SELECT admission_no FROM students WHERE waec_index=? AND id NOT IN {_in(form_ids)}",[v]+form_ids).fetchone()
                if other: err=f"that number is already recorded for pupil {other['admission_no']}."
            if err: errors.append(f"{r['first_name']} {r['last_name']}: {err}"); continue
            if v and v in seen: errors.append(f"{r['first_name']} {r['last_name']}: the same number is also typed for {seen[v]}."); continue
            if v: seen[v]=f"{r['first_name']} {r['last_name']}"
            if (r['waec_index'] or None)!=v: changes.append((v,r['id']))
        if errors:
            for e in errors[:10]: flash(e,'error')
            flash('Nothing was saved. Correct the numbers above and save again.','error')
            return render_template('students_bece.html',rows=rows,bece=bece,typed=request.form,exam_year=request.form.get('bece_year') or current_bece_year())
        conn.executemany('UPDATE students SET waec_index=NULL WHERE id=?',[(i,) for _,i in changes])   # clear first so swapped numbers do not clash
        conn.executemany('UPDATE students SET waec_index=? WHERE id=?',[c for c in changes if c[0]])
        y=request.form.get('bece_year','')
        if y.isdigit() and 2000<=int(y)<=2100:
            conn.executemany('UPDATE students SET bece_year=? WHERE id=?',[(int(y),r['id']) for r in rows])
        conn.commit(); audit('update','student',None,f'BECE index numbers updated for {len(changes)} pupil(s)')
        flash(f'Saved. {len(changes)} pupil{"" if len(changes)==1 else "s"} updated.','success'); return redirect(url_for('students_bece_index'))
    years=[r['bece_year'] for r in rows if r['bece_year']]
    return render_template('students_bece.html',rows=rows,bece=bece,typed=None,exam_year=max(set(years),key=years.count) if years else current_bece_year())

@app.route('/students/day-boarding', methods=['GET','POST'])
@roles_required(*sorted(MANAGE_ROLES))
def students_residence():
    """Set day or boarding status for many active pupils at once, one class at a time."""
    conn=db(); class_id=request.values.get('class_id','')
    sql="SELECT s.id,s.admission_no,s.first_name,s.last_name,s.residence,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'"; args=[]
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    elif class_id=='none': sql+=' AND s.class_id IS NULL'
    rows=conn.execute(sql+' ORDER BY c.id,s.last_name,s.first_name',args).fetchall()
    if request.method=='POST':
        changed=0
        for r in rows:
            value=request.form.get(f'r_{r["id"]}')
            if value is None: continue
            if value not in ('',)+RESIDENCES: flash('Choose Day, Boarding or Not recorded for each pupil.','error'); return redirect(url_for('students_residence',class_id=class_id))
            if (r['residence'] or '')!=value:
                conn.execute('UPDATE students SET residence=? WHERE id=?',(value or None,r['id'])); changed+=1
        conn.commit(); audit('update','student',None,f'Day/boarding status set for {changed} pupil(s)')
        flash(f'Saved. {changed} pupil{"" if changed==1 else "s"} updated.','success'); return redirect(url_for('students_residence',class_id=class_id))
    classes=conn.execute('SELECT id,name FROM classes WHERE active=1 ORDER BY id').fetchall()
    return render_template('students_residence.html',rows=rows,classes=classes,class_id=class_id)

BOARDER_ROLES = ('Administrator', 'Proprietor', 'Accountant', 'Headteacher', 'Matron / Cook')

@app.route('/boarders')
@roles_required(*BOARDER_ROLES)
def boarders():
    """Read-only list of active boarding pupils for the matron and cook: who sleeps and eats at school, by class, with a parent's phone."""
    conn = db()
    rows = conn.execute("SELECT s.admission_no,s.first_name,s.last_name,s.gender,s.guardian_name,s.guardian_phone,c.name class_name FROM students s "
                        "LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active' AND s.residence='Boarding' ORDER BY c.id,s.last_name,s.first_name").fetchall()
    day = conn.execute("SELECT COUNT(*) FROM students WHERE status='Active' AND residence='Day'").fetchone()[0]
    unknown = conn.execute("SELECT COUNT(*) FROM students WHERE status='Active' AND (residence IS NULL OR residence='')").fetchone()[0]
    by_class = {}
    for r in rows: by_class.setdefault(r['class_name'] or 'No class', []).append(r)
    girls = sum(1 for r in rows if (r['gender'] or '').lower().startswith('f')); boys = sum(1 for r in rows if (r['gender'] or '').lower().startswith('m'))
    return render_template('boarders.html', by_class=by_class, total=len(rows), girls=girls, boys=boys, day=day, unknown=unknown)


@app.route('/students/<int:student_id>')
@roles_required(*STUDENT_ACCESS_ROLES)
def student_detail(student_id):
    conn=db(); s=conn.execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
    if not s: abort(404)
    u=current_user()
    _sc=class_scope(u)
    if _sc is not None and s['class_name'] not in _sc: abort(403)
    fees=conn.execute('SELECT * FROM fees WHERE student_id=? ORDER BY payment_date DESC,id DESC',(student_id,)).fetchall()
    history=conn.execute('SELECT * FROM enrolment_history WHERE student_id=? ORDER BY changed_at DESC',(student_id,)).fetchall()
    return render_template('student_detail.html',bece=student_bece(student_id),bece_portal=WAEC_PORTAL,bece_words=BECE_WORDS,bece_subjects=BECE_SUBJECTS, student=s, fees=fees, history=history, can_manage=u['role'] in MANAGE_ROLES, can_register=u['role'] in REGISTER_ROLES, can_finance=u['role'] in FINANCE_ROLES)

@app.route('/students/<int:student_id>/edit', methods=['GET','POST'])
@roles_required(*REGISTER_ROLES)
def student_edit(student_id):
    conn=db(); s=conn.execute('SELECT * FROM students WHERE id=?',(student_id,)).fetchone()
    if not s: abort(404)
    classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall()
    if request.method=='POST':
        f=request.form; first=f.get('first_name','').strip(); last=f.get('last_name','').strip(); adm=f.get('admission_no','').strip()
        try: date.fromisoformat(f.get('admission_date',''))
        except ValueError: flash('Enter a valid admission date.','error'); return render_template('student_form.html', student=s, classes=classes, admission_no=s['admission_no'], title='Edit student', form=request.form if request.method=='POST' else None)
        if f.get('dob'):
            try: date.fromisoformat(f.get('dob'))
            except ValueError: flash('Enter a valid date of birth.','error'); return render_template('student_form.html', student=s, classes=classes, admission_no=s['admission_no'], title='Edit student', form=request.form if request.method=='POST' else None)
        if not first or not last or not adm or not f.get('admission_date'): flash('Name, admission number, and admission date are required.','error')
        elif f.get('status','Active') not in {'Active','Transferred','Withdrawn','Graduated'} or f.get('gender','') not in {'','Male','Female','Other'} or f.get('residence','') not in ('',)+RESIDENCES: flash('Choose a valid enrolment status, gender and day/boarding status.','error')
        elif conn.execute('SELECT 1 FROM students WHERE admission_no=? AND id<>?',(adm,student_id)).fetchone(): flash('Admission number is already assigned to another student.','error')
        elif clean_waec_index(f.get('waec_index'),_class_name_of(f.get('class_id')),f.get('status','Active'),student_id,existing=s['waec_index'])[1]:
            flash(clean_waec_index(f.get('waec_index'),_class_name_of(f.get('class_id')),f.get('status','Active'),student_id,existing=s['waec_index'])[1],'error')
        else:
            class_id=int(f['class_id']) if f.get('class_id','').isdigit() else None
            old_class=conn.execute('SELECT name FROM classes WHERE id=?',(s['class_id'],)).fetchone()
            new_class=conn.execute('SELECT name FROM classes WHERE id=?',(class_id,)).fetchone()
            status=f.get('status','Active')
            try: photo_path=_save_passport_photo(request.files.get('passport_photo'),'students',s['photo_path'])
            except ValueError as exc:
                flash(str(exc),'error'); return render_template('student_form.html', student=s, classes=classes, admission_no=s['admission_no'], title='Edit student', form=request.form if request.method=='POST' else None)
            conn.execute('''UPDATE students SET photo_path=?,admission_no=?,first_name=?,last_name=?,dob=?,gender=?,nationality=?,address=?,admission_date=?,class_id=?,guardian_name=?,guardian_phone=?,guardian_email=?,guardian_occupation=?,guardian_address=?,emergency_name=?,emergency_phone=?,status=?,notes=?,updated_at=CURRENT_TIMESTAMP WHERE id=?''',
             (photo_path,adm,first,last,f.get('dob') or None,f.get('gender') or None,f.get('nationality') or 'Ghanaian',f.get('address','').strip(),f['admission_date'],class_id,f.get('guardian_name','').strip(),f.get('guardian_phone','').strip(),f.get('guardian_email','').strip(),f.get('guardian_occupation','').strip(),f.get('guardian_address','').strip(),f.get('emergency_name','').strip(),f.get('emergency_phone','').strip(),status,f.get('notes','').strip(),student_id))
            conn.execute('UPDATE students SET residence=? WHERE id=?',(f.get('residence') or None,student_id))
            if 'waec_index' in f:
                conn.execute('UPDATE students SET waec_index=? WHERE id=?',(clean_waec_index(f.get('waec_index'),_class_name_of(f.get('class_id')),status,student_id,existing=s['waec_index'])[0],student_id))
            if (old_class['name'] if old_class else '') != (new_class['name'] if new_class else '') or status != s['status']:
                conn.execute('INSERT INTO enrolment_history(student_id,class_name,academic_year,term,status) VALUES(?,?,?,?,?)',(student_id,new_class['name'] if new_class else '',date.today().year,'Current',status))
            conn.commit(); audit('update','student',student_id,adm); flash('Student record updated.','success'); return redirect(url_for('student_detail',student_id=student_id))
    s=conn.execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
    return render_template('student_form.html', student=s, classes=classes, admission_no=s['admission_no'], title='Edit student', form=request.form if request.method=='POST' else None)

@app.route('/classes', methods=['GET','POST'])
@roles_required('Administrator','Headteacher')
def classes():
    conn=db()
    if request.method=='POST':
        name=request.form.get('name','').strip(); stream=request.form.get('stream','').strip()
        if not name: flash('Enter a class name.','error')
        else:
            try: conn.execute('INSERT INTO classes(name,stream) VALUES(?,?)',(name,stream)); conn.commit(); audit('create','class',None,name); flash('Class added.','success')
            except sqlite3.IntegrityError: flash('A class with this name already exists.','error')
        return redirect(url_for('classes'))
    rows=conn.execute('SELECT c.*,COUNT(s.id) student_count,(SELECT COUNT(*) FROM students x WHERE x.class_id=c.id) total_students FROM classes c LEFT JOIN students s ON s.class_id=c.id AND s.status=\'Active\' GROUP BY c.id ORDER BY c.id').fetchall()
    return render_template('classes.html', classes=rows)
def _class_teachers(conn,class_name):
    """Names of user accounts assigned to this class, including subject teachers who teach it among several classes."""
    return [u['full_name'] for u in conn.execute("SELECT full_name,assigned_class FROM users WHERE assigned_class IS NOT NULL AND assigned_class!=''").fetchall()
            if class_name in parse_assigned(u['assigned_class'])[0]]
@app.route('/classes/<int:class_id>/edit', methods=['POST'])
@roles_required('Administrator','Headteacher')
def class_edit(class_id):
    conn=db(); c=conn.execute('SELECT * FROM classes WHERE id=?',(class_id,)).fetchone()
    if not c: abort(404)
    name=request.form.get('name','').strip(); stream=request.form.get('stream','').strip()
    if not name:
        flash('Enter a class name.','error')
    elif name!=c['name'] and (conn.execute('SELECT 1 FROM students WHERE class_id=?',(class_id,)).fetchone()
                              or _class_teachers(conn,c['name'])):
        flash('This class has students or an assigned teacher, so it cannot be renamed. You can still change its stream.','error')
    else:
        try:
            conn.execute('UPDATE classes SET name=?,stream=? WHERE id=?',(name,stream,class_id)); conn.commit()
            audit('update','class',class_id,f"{c['name']} -> {name}"); flash('Class updated.','success')
        except sqlite3.IntegrityError:
            conn.rollback(); flash('A class with this name already exists.','error')
    return redirect(url_for('classes'))


@app.route('/classes/<int:class_id>/delete', methods=['POST'])
@roles_required('Administrator','Headteacher')
def class_delete(class_id):
    conn=db(); c=conn.execute('SELECT * FROM classes WHERE id=?',(class_id,)).fetchone()
    if not c: abort(404)
    if not request.form.get('confirm'):
        flash('Tick the box to confirm the deletion.','error')
    else:
        n=conn.execute('SELECT COUNT(*) FROM students WHERE class_id=?',(class_id,)).fetchone()[0]
        teachers=_class_teachers(conn,c['name'])
        if n:
            flash(f"Cannot delete {c['name']}: it has {n} student record(s) (any status). Move them to another class first.",'error')
        elif teachers:
            flash(f"Cannot delete {c['name']}: it is assigned to {', '.join(teachers)}. Change their class under Users first.",'error')
        else:
            conn.execute('DELETE FROM classes WHERE id=?',(class_id,)); conn.commit()
            audit('delete','class',class_id,c['name']); flash(f"{c['name']} deleted.",'success')
    return redirect(url_for('classes'))

def _open_invoices(conn,student_id):
    """Invoices for a student with their remaining balance, for the payment form."""
    rows=conn.execute('''SELECT i.*,COALESCE((SELECT SUM(f.amount) FROM fees f WHERE f.student_id=i.student_id AND f.purpose=i.invoice_no),0) paid
      FROM fee_invoices i WHERE i.student_id=? ORDER BY i.due_date''',(student_id,)).fetchall()
    return [dict(r,balance=round(max(0,float(r['amount'])-float(r['discount'])-float(r['paid'])),2)) for r in rows]

@app.route('/fees/new/<int:student_id>', methods=['GET','POST'])
@roles_required('Administrator','Accountant')
def fee_new(student_id):
    conn=db(); s=conn.execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
    if not s: abort(404)
    if request.method=='POST':
        f=request.form
        try: amount=round(float(f.get('amount','0')),2)
        except (ValueError,TypeError): amount=0
        payment_date=f.get('payment_date') or date.today().isoformat()
        try: date.fromisoformat(payment_date)
        except ValueError: payment_date=''
        payment_method=f.get('payment_method','Cash')
        if not math.isfinite(amount) or amount<=0: flash('Enter a valid amount greater than zero.','error')
        elif not payment_date: flash('Enter a valid payment date.','error')
        elif payment_method not in {'Cash','Mobile Money','Bank transfer','Cheque','Other'}: flash('Choose a valid payment method.','error')
        elif not f.get('purpose','').strip(): flash('Enter the payment purpose.','error')
        else:
            purpose=f.get('purpose','').strip()
            invoice_no=f.get('invoice_no','').strip()
            notes=f.get('notes','').strip()
            def _back(): return render_template('fee_form.html',student=s,invoices=_open_invoices(conn,student_id),today=date.today().isoformat(),form=f)
            if invoice_no:
                invoice=conn.execute('SELECT invoice_no,amount,discount FROM fee_invoices WHERE invoice_no=? AND student_id=?',(invoice_no,student_id)).fetchone()
                if not invoice: flash('Choose a valid invoice for this student.','error'); return _back()
                already=conn.execute('SELECT COALESCE(SUM(amount),0) FROM fees WHERE student_id=? AND purpose=?',(student_id,invoice_no)).fetchone()[0]
                balance=round(float(invoice['amount'])-float(invoice['discount'])-float(already),2)
                if amount>balance+0.004:
                    flash(f'This payment (GH₵ {amount:.2f}) is more than the outstanding balance of GH₵ {max(balance,0):.2f} on {invoice_no}. Enter the correct amount or record it without linking to an invoice.','error'); return _back()
                if purpose and purpose!=invoice_no: notes=(f'Purpose: {purpose}. '+notes).strip()
                purpose=invoice['invoice_no']
            receipt=SCHOOL_CODE+'-R-'+datetime.now().strftime('%Y%m%d%H%M%S')+'-'+secrets.token_hex(2).upper()
            cur=conn.execute('INSERT INTO fees(receipt_no,student_id,amount,payment_date,payment_method,purpose,received_by,notes) VALUES(?,?,?,?,?,?,?,?)',(receipt,student_id,amount,payment_date,payment_method,purpose,HIDDEN_NAME if viewer_is_super() else current_user()['full_name'],notes))
            conn.commit(); audit('create','fee',cur.lastrowid,receipt)
            if f.get('sms_receipt')=='yes':
                sent_ok=_send_receipt_sms(s,amount,receipt)
                flash('Payment recorded. Receipt SMS sent to the guardian.' if sent_ok else 'Payment recorded, but the receipt SMS could not be sent.','success' if sent_ok else 'warning')
            else: flash('Payment recorded and receipt generated.','success')
            return redirect(url_for('receipt',fee_id=cur.lastrowid))
    return render_template('fee_form.html', student=s, invoices=_open_invoices(conn,student_id), today=date.today().isoformat(), form=request.form if request.method=='POST' else None)

@app.route('/receipts/<int:fee_id>')
@roles_required('Administrator','Accountant','Proprietor','Headteacher')
def receipt(fee_id):
    row=db().execute('SELECT f.*,s.admission_no,s.first_name,s.last_name,c.name class_name FROM fees f JOIN students s ON s.id=f.student_id LEFT JOIN classes c ON c.id=s.class_id WHERE f.id=?',(fee_id,)).fetchone()
    if not row: abort(404)
    from_momo=db().execute('SELECT 1 FROM momo_payments WHERE fee_id=?',(fee_id,)).fetchone() is not None
    return render_template('receipt.html', fee=row, can_delete=is_super_admin(current_user()), from_momo=from_momo)

@app.route('/receipts/<int:fee_id>/delete', methods=['POST'])
@roles_required('Administrator')
def receipt_delete(fee_id):
    """Super Admin only: remove a payment entered with the wrong figures. Totals, invoice balances and arrears recalculate from the remaining receipts."""
    if not is_super_admin(current_user()): abort(403)
    conn=db(); f=conn.execute('SELECT f.*,s.admission_no,s.first_name,s.last_name FROM fees f JOIN students s ON s.id=f.student_id WHERE f.id=?',(fee_id,)).fetchone()
    if not f: abort(404)
    reason=request.form.get('reason','').strip()
    if conn.execute('SELECT 1 FROM momo_payments WHERE fee_id=?',(fee_id,)).fetchone():
        flash('This receipt came from a confirmed mobile money payment, so it cannot be deleted.','error')
    elif not request.form.get('confirm'):
        flash('Tick the box to confirm the deletion.','error')
    elif len(reason)<5:
        flash('Give a short reason for deleting this payment (at least 5 characters).','error')
    else:
        conn.execute('DELETE FROM fees WHERE id=?',(fee_id,)); conn.commit()
        audit('delete','fee',fee_id,f"Receipt {f['receipt_no']} · {f['first_name']} {f['last_name']} ({f['admission_no']}) · GHS {float(f['amount']):.2f} · {f['payment_date']} · {f['payment_method']} · {f['purpose']} · received by {f['received_by']} · Reason: {reason}")
        flash(f"Payment {f['receipt_no']} of GH₵ {float(f['amount']):.2f} deleted. Totals and balances have been updated.",'success')
        return redirect(url_for('student_detail',student_id=f['student_id']))
    return redirect(url_for('receipt',fee_id=fee_id))

@app.route('/reports')
@roles_required('Administrator','Proprietor','Accountant','Headteacher','Admissions Officer')
def reports():
    conn=db()
    rows=[dict(r) for r in conn.execute("SELECT c.name class_name,COUNT(s.id) total,COALESCE(SUM(CASE WHEN s.gender='Male' THEN 1 ELSE 0 END),0) male,COALESCE(SUM(CASE WHEN s.gender='Female' THEN 1 ELSE 0 END),0) female FROM classes c LEFT JOIN students s ON s.class_id=c.id AND s.status='Active' GROUP BY c.id ORDER BY c.id").fetchall()]
    extra=conn.execute("SELECT COUNT(*) total,COALESCE(SUM(CASE WHEN gender='Male' THEN 1 ELSE 0 END),0) male,COALESCE(SUM(CASE WHEN gender='Female' THEN 1 ELSE 0 END),0) female FROM students WHERE status='Active' AND (class_id IS NULL OR class_id NOT IN (SELECT id FROM classes))").fetchone()
    if extra['total']: rows.append({'class_name':'Unassigned','total':extra['total'],'male':extra['male'],'female':extra['female']})
    for r in rows: r['other']=r['total']-r['male']-r['female']
    totals=conn.execute("SELECT COUNT(*) n FROM students WHERE status='Active'").fetchone()['n']
    return render_template('reports.html', rows=rows, totals=totals)

@app.route('/invoices')
@roles_required('Administrator','Accountant','Proprietor','Headteacher')
def invoices():
    q=request.args.get('q','').strip(); class_id,class_name=_selected_class()
    cls_sql,cls_args=(' AND s.class_id=?',[class_id]) if class_id else ('',[])
    rows=db().execute('''SELECT i.*,s.admission_no,s.first_name,s.last_name,c.name class_name,
      COALESCE((SELECT SUM(f.amount) FROM fees f WHERE f.student_id=i.student_id AND f.purpose=i.invoice_no),0) paid
      FROM fee_invoices i JOIN students s ON s.id=i.student_id LEFT JOIN classes c ON c.id=s.class_id
      WHERE (s.first_name||' '||s.last_name LIKE ? OR s.admission_no LIKE ? OR i.invoice_no LIKE ?)'''+cls_sql+'''
      ORDER BY i.due_date DESC,i.id DESC LIMIT 500''',[f'%{q}%',f'%{q}%',f'%{q}%']+cls_args).fetchall()
    rows=[dict(r, balance=max(0,float(r['amount'])-float(r['discount'])-float(r['paid']))) for r in rows]
    return render_template('invoices.html',invoices=rows,q=q,can_manage=current_user()['role'] in {'Administrator','Accountant'},classes=_class_options(),class_id=class_id,class_name=class_name)

@app.route('/invoices/new',methods=['GET','POST'])
@roles_required('Administrator','Accountant')
def invoice_new():
    conn=db()
    if request.method=='POST':
        f=request.form; student=f.get('student_id',''); year=f.get('academic_year','').strip(); term=f.get('term',''); desc=f.get('description','').strip(); due=f.get('due_date','')
        try: amount=round(float(f.get('amount','')),2); discount=round(float(f.get('discount','0') or 0),2); date.fromisoformat(due)
        except (ValueError,TypeError): amount=-1; discount=-1
        valid_terms={'Term 1','Term 2','Term 3'}
        if not student.isdigit() or not conn.execute("SELECT 1 FROM students WHERE id=? AND status='Active'",(int(student),)).fetchone(): flash('Select an active student.','error')
        elif not year or term not in valid_terms or not desc or len(desc)>200: flash('Enter an academic year, valid term and description.','error')
        elif amount<0 or discount<0 or discount>amount: flash('Amount and discount must be valid, and discount cannot exceed amount.','error')
        elif not due: flash('Enter a due date.','error')
        else:
            inv=SCHOOL_CODE+'-INV-'+datetime.now().strftime('%Y%m%d')+'-'+secrets.token_hex(3).upper()
            cur=conn.execute('INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date,created_by) VALUES(?,?,?,?,?,?,?,?,?)',(inv,int(student),year,term,desc,amount,discount,due,current_user()['id']))
            conn.commit(); audit('create','invoice',cur.lastrowid,inv); flash('Fee invoice created. Record payments using the exact invoice number as payment purpose to apply them to this invoice.','success'); return redirect(url_for('invoices'))
    students=conn.execute("SELECT id,admission_no,first_name,last_name FROM students WHERE status='Active' ORDER BY last_name,first_name").fetchall()
    return render_template('invoice_form.html',students=students,today=date.today().isoformat())

@app.route('/reports/attendance')
@roles_required('Administrator','Proprietor','Accountant','Headteacher','Class Teacher','Subject Teacher','Teacher')
def attendance_report():
    user=current_user(); class_filter=request.args.get('class_name','').strip(); start_date=request.args.get('start_date','').strip(); end_date=request.args.get('end_date','').strip()
    _sc=class_scope(user)
    if _sc is not None:
        if not _sc: abort(403)
        if class_filter and class_filter not in _sc: abort(403)
        if not class_filter and len(_sc)==1: class_filter=_sc[0]
    for value in (start_date,end_date):
        if value:
            try: date.fromisoformat(value)
            except ValueError: abort(400)
    if start_date and end_date and start_date>end_date: abort(400)
    students=db().execute("SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active' "+('AND c.name=? ' if class_filter else (f'AND c.name IN {_in(_sc)} ' if _sc else ''))+'ORDER BY c.id,s.last_name,s.first_name',([class_filter] if class_filter else (list(_sc) if _sc else []))).fetchall()
    results=[]
    for student in students:
        rows=db().execute("SELECT payload_json FROM school_records WHERE module_key='attendance' AND student_id=?",(student['id'],)).fetchall()
        counts={'Present':0,'Late':0,'Absent':0,'Authorised absence':0}
        for row in rows:
            try: p=json.loads(row['payload_json'])
            except (ValueError,TypeError): continue
            event=p.get('event_date','')
            if start_date and event<start_date: continue
            if end_date and event>end_date: continue
            status=p.get('attendance_status')
            if status in counts: counts[status]+=1
        total=sum(counts.values())
        if total:
            attended=counts['Present']+counts['Late']
            results.append({'student':student,'counts':counts,'total':total,'attended':attended,'percentage':attended/total*100})
    return render_template('attendance_report.html',rows=results,classes=[c for c in db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall() if _sc is None or c['name'] in _sc],class_filter=class_filter,start_date=start_date,end_date=end_date)

@app.route('/reports/report-cards')
@roles_required('Administrator','Proprietor','Accountant','Headteacher','Class Teacher','Subject Teacher','Teacher')
def report_cards():
    user=current_user(); class_filter=request.args.get('class_name','').strip(); year=request.args.get('academic_year','').strip(); term=request.args.get('term','').strip()
    _sc=class_scope(user)
    if _sc is not None:
        if not _sc: abort(403)
        if class_filter and class_filter not in _sc: abort(403)
        if not class_filter and len(_sc)==1: class_filter=_sc[0]
    if term and term not in {'Term 1','Term 2','Term 3'}: abort(400)
    if 'academic_year' not in request.args and 'term' not in request.args:
        _cur=_current_term()
        if _cur: year,term=_cur
    _scale=_grade_scale()
    students=db().execute("SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active' "+('AND c.name=? ' if class_filter else (f'AND c.name IN {_in(_sc)} ' if _sc else ''))+'ORDER BY c.id,s.last_name,s.first_name',([class_filter] if class_filter else (list(_sc) if _sc else []))).fetchall()
    cards=[]
    for student in students:
        records=db().execute("SELECT payload_json FROM school_records WHERE module_key='assessments' AND student_id=? ORDER BY event_date,id",(student['id'],)).fetchall()
        subjects={}
        for row in records:
            try: p=json.loads(row['payload_json'])
            except (ValueError,TypeError): continue
            if year and p.get('academic_year')!=year: continue
            if term and p.get('term')!=term: continue
            try: score=float(p.get('score',0)); maximum=float(p.get('maximum_score',0))
            except (TypeError,ValueError): continue
            if maximum<=0: continue
            name=p.get('subject_name','Unspecified subject')
            subjects.setdefault(name,[]).append((score/maximum*100,p.get('teacher_comment','')))
        if subjects:
            subject_rows=[]
            for name,vals in sorted(subjects.items()):
                avg=sum(v[0] for v in vals)/len(vals)
                grade,remark=_grade_for(avg,_scale)
                subject_rows.append({'name':name,'average':avg,'grade':grade,'remark':remark,'comment':next((v[1] for v in reversed(vals) if v[1]),'')})
            cards.append({'student':student,'subjects':subject_rows,'average':sum(x['average'] for x in subject_rows)/len(subject_rows)})
    for _name in {c['student']['class_name'] for c in cards}:
        _group=sorted([c for c in cards if c['student']['class_name']==_name],key=lambda c:-c['average'])
        for _i,_c in enumerate(_group):
            _c['position']=1+sum(1 for o in _group if o['average']>_c['average']); _c['of']=len(_group)
    classes=[c for c in db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall() if _sc is None or c['name'] in _sc]
    return render_template('report_cards.html',cards=cards,classes=classes,class_filter=class_filter,year=year,term=term,generated=date.today().isoformat(),grade_note=_scale_note(_scale))


# -- correcting academic reports: wrongly entered marks are deleted with a reason ----------------------------
# Teachers ask for a deletion and give the reason; an Administrator approves (the mark is deleted) or declines it.
# Administrators delete directly but must also give a reason. Every deletion and its reason go into the audit log.
REPORT_DELETE_ROLES = ('Administrator', 'Headteacher', 'Class Teacher', 'Subject Teacher', 'Teacher')
DELETE_FIELDS = ('subject_name', 'assessment_type', 'score', 'maximum_score', 'academic_year', 'term', 'event_date')

def _assessment_rows(student_id, year='', term=''):
    pending = {r['record_id']: r for r in db().execute("SELECT r.*,u.full_name requester FROM report_delete_requests r LEFT JOIN users u ON u.id=r.requested_by WHERE r.student_id=? AND r.status='Pending'", (student_id,)).fetchall()}
    out = []
    for r in db().execute("SELECT * FROM school_records WHERE module_key='assessments' AND student_id=? ORDER BY event_date,id", (student_id,)).fetchall():
        try: p = json.loads(r['payload_json'])
        except (ValueError, TypeError): p = {}
        if year and p.get('academic_year') != year: continue
        if term and p.get('term') != term: continue
        out.append({'id': r['id'], 'p': p, 'created_at': r['created_at'], 'request': pending.get(r['id'])})
    return out

def pending_delete_requests():
    u = current_user()
    if not u or u['role'] != 'Administrator': return 0
    try: return db().execute("SELECT COUNT(*) FROM report_delete_requests WHERE status='Pending'").fetchone()[0]
    except sqlite3.Error: return 0
app.jinja_env.globals['pending_delete_requests'] = pending_delete_requests

def _delete_marks(gone, st, reason, how):
    conn = db()
    for r in gone: conn.execute("DELETE FROM school_records WHERE id=? AND module_key='assessments'", (r['id'],))
    audit('delete', 'assessment', st['id'], f"{how} {len(gone)} mark(s) from the report of {st['first_name']} {st['last_name']}. Reason: {reason}. Marks: "
          + json.dumps([{k: r['p'].get(k) for k in DELETE_FIELDS} for r in gone], ensure_ascii=False)[:3200])

def _clean_reason():
    reason = ' '.join(request.form.get('reason', '').split())[:500]
    if len(reason) < 10: raise ValueError('Give the reason for the deletion (at least 10 characters), for example "Score typed as 9 instead of 90".')
    return reason

@app.route('/report-cards/<int:student_id>/entries', methods=['GET', 'POST'])
@roles_required(*REPORT_DELETE_ROLES)
def report_entries(student_id):
    """Every mark behind one pupil's report, so a wrongly entered one (or the whole report) can be removed, with a reason."""
    user = current_user(); admin = user['role'] == 'Administrator'
    st = db().execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?', (student_id,)).fetchone()
    if not st: abort(404)
    sc = class_scope(user)
    if sc is not None and st['class_name'] not in sc: abort(403)
    year = request.values.get('academic_year', '').strip(); term = request.values.get('term', '').strip()
    if term and term not in ('Term 1', 'Term 2', 'Term 3'): abort(400)
    rows = _assessment_rows(student_id, year, term)
    if request.method == 'POST':
        ids = {r['id'] for r in rows}
        chosen = ids if request.form.get('scope') == 'all' else {int(x) for x in request.form.getlist('entry') if x.isdigit() and int(x) in ids}
        try:
            if not chosen: raise ValueError('Tick the marks to delete first.')
            reason = _clean_reason()
            if request.form.get('confirm') != '1': raise ValueError('Tick the box to confirm.')
            picked = [r for r in rows if r['id'] in chosen]
            if admin:
                _delete_marks(picked, st, reason, 'Deleted')
                db().execute("UPDATE report_delete_requests SET status='Approved',decided_by=?,decided_at=CURRENT_TIMESTAMP,decision_note=? WHERE status='Pending' AND record_id IN (" + ','.join('?' * len(chosen)) + ')',
                             [user['id'], 'Deleted directly by an administrator'] + list(chosen))
                db().commit()
                flash(f"Deleted {len(picked)} mark{'' if len(picked) == 1 else 's'} from {st['first_name']}'s report.", 'success')
                if request.form.get('scope') == 'all' or len(picked) == len(rows):
                    return redirect(url_for('report_cards', class_name=st['class_name'] or '', academic_year=year, term=term))
            else:
                new = [r for r in picked if not r['request']]
                for r in new:
                    db().execute('INSERT INTO report_delete_requests(record_id,student_id,requested_by,reason,snapshot_json) VALUES(?,?,?,?,?)',
                                 (r['id'], student_id, user['id'], reason, json.dumps({k: r['p'].get(k) for k in DELETE_FIELDS}, ensure_ascii=False)))
                db().commit()
                audit('request', 'assessment', student_id, f"Asked to delete {len(new)} mark(s) from the report of {st['first_name']} {st['last_name']}. Reason: {reason}")
                flash(f"Request sent: an administrator will check the reason and delete {len(new)} mark{'' if len(new) == 1 else 's'}." if new else 'Those marks are already waiting for an administrator.', 'success')
            return redirect(url_for('report_entries', student_id=student_id, academic_year=year, term=term))
        except ValueError as exc:
            flash(str(exc), 'error')
    return render_template('report_entries.html', st=st, rows=rows, year=year, term=term, admin=admin)

REQUEST_SQL = """SELECT r.*,s.first_name,s.last_name,s.admission_no,c.name class_name,u.full_name requester,u.super_admin req_super,d.full_name decider,d.super_admin dec_super
  FROM report_delete_requests r JOIN students s ON s.id=r.student_id LEFT JOIN classes c ON c.id=s.class_id
  LEFT JOIN users u ON u.id=r.requested_by LEFT JOIN users d ON d.id=r.decided_by WHERE r.status"""

@app.route('/report-cards/delete-requests', methods=['GET', 'POST'])
@roles_required('Administrator')
def report_delete_requests():
    """Teachers' requests to delete wrongly entered marks: approve (the mark is deleted) or decline, with a note."""
    conn = db(); user = current_user()
    if request.method == 'POST':
        rid = request.form.get('request_id', ''); action = request.form.get('action', '')
        req = conn.execute("SELECT * FROM report_delete_requests WHERE id=? AND status='Pending'", (int(rid) if rid.isdigit() else 0,)).fetchone()
        note = ' '.join(request.form.get('note', '').split())[:300]
        if not req or action not in ('approve', 'decline'): flash('That request has already been dealt with.', 'warning')
        elif action == 'decline' and len(note) < 5: flash('Say why the request is declined, so the teacher knows.', 'error')
        else:
            st = conn.execute('SELECT * FROM students WHERE id=?', (req['student_id'],)).fetchone()
            rec = conn.execute("SELECT * FROM school_records WHERE id=? AND module_key='assessments'", (req['record_id'],)).fetchone()
            if action == 'approve' and rec:
                try: p = json.loads(rec['payload_json'])
                except (ValueError, TypeError): p = {}
                requester = conn.execute('SELECT full_name FROM users WHERE id=?', (req['requested_by'],)).fetchone()
                _delete_marks([{'id': rec['id'], 'p': p}], st, f"{req['reason']} (asked by {requester['full_name'] if requester else 'a teacher'})", 'Approved a request and deleted')
            conn.execute('UPDATE report_delete_requests SET status=?,decided_by=?,decided_at=CURRENT_TIMESTAMP,decision_note=? WHERE id=?',
                         ('Approved' if action == 'approve' else 'Declined', user['id'], note, req['id']))
            if action == 'decline': audit('update', 'assessment', req['student_id'], f"Declined a request to delete a mark. Note: {note}")
            conn.commit()
            flash('Mark deleted.' if action == 'approve' else 'Request declined; the mark stays on the report.', 'success')
        return redirect(url_for('report_delete_requests'))
    def load(status, limit):
        out = []
        for r in conn.execute(REQUEST_SQL + status + f' ORDER BY r.id DESC LIMIT {limit}').fetchall():
            try: snap = json.loads(r['snapshot_json'] or '{}')
            except (ValueError, TypeError): snap = {}
            out.append({'r': r, 's': snap, 'requester': HIDDEN_NAME if r['req_super'] and not viewer_is_super() else r['requester'],
                        'decider': HIDDEN_NAME if r['dec_super'] and not viewer_is_super() else r['decider']})
        return out
    return render_template('report_delete_requests.html', pending=load("='Pending'", 300), done=load("<>'Pending'", 40))

@app.route('/report-cards/my-delete-requests')
@roles_required(*REPORT_DELETE_ROLES)
def my_delete_requests():
    rows = []
    for r in db().execute(REQUEST_SQL + " IS NOT NULL AND r.requested_by=? ORDER BY r.id DESC LIMIT 100", (current_user()['id'],)).fetchall():
        try: snap = json.loads(r['snapshot_json'] or '{}')
        except (ValueError, TypeError): snap = {}
        rows.append({'r': r, 's': snap, 'requester': '', 'decider': HIDDEN_NAME if r['dec_super'] and not viewer_is_super() else r['decider']})
    return render_template('report_delete_requests.html', pending=[], done=rows, mine=True)

@app.route('/export/students.csv')
@login_required
def export_students():
    u=current_user()
    if u['role'] not in STUDENT_ACCESS_ROLES: abort(403)
    q=request.args.get('q','').strip(); selected_student=request.args.get('student_id',''); class_id=request.args.get('class_id',''); status=request.args.get('status',''); gender=request.args.get('gender','')
    sql='SELECT s.admission_no,s.first_name,s.last_name,s.dob,s.gender,s.admission_date,c.name class_name,s.status,s.guardian_name,s.guardian_phone FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE 1=1'; args=[]
    if selected_student.isdigit(): sql+=' AND s.id=?'; args.append(int(selected_student))
    if q: sql+=' AND (s.first_name||\' \'||s.last_name LIKE ? OR s.admission_no LIKE ?)'; args += [f'%{q}%']*2
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    if status: sql+=' AND s.status=?'; args.append(status)
    if gender: sql+=' AND s.gender=?'; args.append(gender)
    residence=request.args.get('residence','')
    if residence in RESIDENCES: sql+=' AND s.residence=?'; args.append(residence)
    elif residence=='none': sql+=" AND COALESCE(s.residence,'')=''"
    _sc=class_scope(u)
    if _sc is not None:
        if not _sc: abort(403)
        sql+=f' AND c.name IN {_in(_sc)}'; args+=_sc
    sql+=' ORDER BY s.last_name,s.first_name'
    rows=db().execute(sql,args).fetchall()
    out=io.StringIO(); writer=csv.writer(out); writer.writerow(['Admission Number','First Name','Last Name','Date of Birth','Gender','Admission Date','Class','Status','Guardian','Guardian Phone'])
    for r in rows:
        safe = []
        for value in list(r):
            if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r'):
                value = "'" + value
            safe.append(value)
        writer.writerow(safe)
    response=make_response('\ufeff'+out.getvalue()); response.headers['Content-Type']='text/csv; charset=utf-8'; response.headers['Content-Disposition']='attachment; filename=kings_gate_students.csv'; audit('export','students',None,f'{len(rows)} records'); return response

@app.route('/fees/new')
@roles_required('Administrator','Accountant')
def fee_student_select():
    q=request.args.get('q','').strip(); class_id,class_name=_selected_class()
    cls_sql,cls_args=(' AND class_id=?',[class_id]) if class_id else ('',[])
    rows=db().execute('''SELECT id,admission_no,first_name,last_name FROM students
      WHERE status='Active' AND (first_name||' '||last_name LIKE ? OR admission_no LIKE ?)'''+cls_sql+'''
      ORDER BY last_name,first_name LIMIT '''+('500' if class_id else '100'),[f'%{q}%',f'%{q}%']+cls_args).fetchall()
    return render_template('fee_student_select.html', students=rows, q=q, classes=_class_options(), class_id=class_id, class_name=class_name)

def _selected_class():
    """The class picked in a page's Class filter (?class_id=), as (id, name), or (None, '') for all classes."""
    cid=request.args.get('class_id','').strip()
    if not cid.isdigit(): return None,''
    row=db().execute('SELECT id,name FROM classes WHERE id=?',(int(cid),)).fetchone()
    if not row: abort(404)
    return row['id'],row['name']

def _class_options():
    return db().execute('SELECT id,name FROM classes WHERE active=1 ORDER BY id').fetchall()

def _fee_tile_figures(class_id=None, class_name=''):
    """Fees collected this month and the arrears summary, for the fee tiles on the dashboard and the Fees & Receipts page."""
    today=date.today()
    sql='SELECT COALESCE(SUM(f.amount),0) FROM fees f JOIN students s ON s.id=f.student_id WHERE f.payment_date>=? AND f.payment_date<=?'; args=[today.replace(day=1).isoformat(),today.isoformat()]
    if class_id: sql+=' AND s.class_id=?'; args.append(class_id)
    month=db().execute(sql,args).fetchone()[0]
    rows,tot=_arrears_data(class_name)
    return month,{'total':tot['balance'],'overdue':tot['overdue'],'pupils':len(rows)}

@app.route('/fees')
@roles_required('Administrator','Accountant','Proprietor','Headteacher')
def fees_directory():
    q=request.args.get('q','').strip(); class_id,class_name=_selected_class()
    cls_sql,cls_args=(' AND s.class_id=?',[class_id]) if class_id else ('',[])
    rows=db().execute('''SELECT f.*,s.admission_no,s.first_name,s.last_name,c.name class_name
      FROM fees f JOIN students s ON s.id=f.student_id LEFT JOIN classes c ON c.id=s.class_id
      WHERE (s.first_name||' '||s.last_name LIKE ? OR s.admission_no LIKE ? OR f.receipt_no LIKE ?)'''+cls_sql+'''
      ORDER BY f.payment_date DESC,f.id DESC LIMIT 500''',[f'%{q}%',f'%{q}%',f'%{q}%']+cls_args).fetchall()
    total=db().execute('SELECT COALESCE(SUM(f.amount),0) FROM fees f JOIN students s ON s.id=f.student_id WHERE 1=1'+cls_sql,cls_args).fetchone()[0]
    match=db().execute('''SELECT COALESCE(SUM(f.amount),0) amt,COUNT(*) n FROM fees f JOIN students s ON s.id=f.student_id
      WHERE (s.first_name||' '||s.last_name LIKE ? OR s.admission_no LIKE ? OR f.receipt_no LIKE ?)'''+cls_sql,[f'%{q}%',f'%{q}%',f'%{q}%']+cls_args).fetchone()
    fees_month, arrears = _fee_tile_figures(class_id, class_name)
    return render_template('fees.html', fees=rows, q=q, total=total, match_total=match['amt'], match_count=match['n'], can_record=current_user()['role'] in {'Administrator','Accountant'}, fees_month=fees_month, arrears=arrears,
                           classes=_class_options(), class_id=class_id, class_name=class_name)

@app.route('/export/students.xlsx')
@roles_required(*STUDENT_ACCESS_ROLES)
def export_students_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    u=current_user(); q=request.args.get('q','').strip(); selected_student=request.args.get('student_id',''); class_id=request.args.get('class_id',''); status=request.args.get('status',''); gender=request.args.get('gender','')
    sql='SELECT s.admission_no,s.first_name,s.last_name,s.dob,s.gender,s.admission_date,c.name class_name,s.status,s.guardian_name,s.guardian_phone FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE 1=1'; args=[]
    if selected_student.isdigit(): sql+=' AND s.id=?'; args.append(int(selected_student))
    if q: sql+=' AND (s.first_name||\' \'||s.last_name LIKE ? OR s.admission_no LIKE ?)'; args += [f'%{q}%']*2
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    if status: sql+=' AND s.status=?'; args.append(status)
    if gender: sql+=' AND s.gender=?'; args.append(gender)
    residence=request.args.get('residence','')
    if residence in RESIDENCES: sql+=' AND s.residence=?'; args.append(residence)
    elif residence=='none': sql+=" AND COALESCE(s.residence,'')=''"
    _sc=class_scope(u)
    if _sc is not None:
        if not _sc: abort(403)
        sql+=f' AND c.name IN {_in(_sc)}'; args+=_sc
    sql+=' ORDER BY s.last_name,s.first_name'; rows=db().execute(sql,args).fetchall()
    wb=Workbook(); ws=wb.active; ws.title='Student records'
    ws.append(['Admission Number','First Name','Last Name','Date of Birth','Gender','Admission Date','Class','Status','Guardian','Guardian Phone'])
    for cell in ws[1]: cell.font=Font(bold=True,color='FFFFFF'); cell.fill=PatternFill('solid',fgColor='50106E'); cell.alignment=Alignment(horizontal='center')
    for row in rows: ws.append([row[k] for k in ['admission_no','first_name','last_name','dob','gender','admission_date','class_name','status','guardian_name','guardian_phone']])
    ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
    for col in ws.columns:
        letter=col[0].column_letter; ws.column_dimensions[letter].width=min(max(max(len(str(c.value or '')) for c in col)+2,14),32)
    out=io.BytesIO(); wb.save(out); out.seek(0); audit('export','students',None,f'XLSX {len(rows)} records')
    return send_file(out,as_attachment=True,download_name='kings_gate_students.xlsx',mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@app.route('/export/students.pdf')
@roles_required(*STUDENT_ACCESS_ROLES)
def export_students_pdf():
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    u=current_user(); sql='SELECT s.admission_no,s.first_name||\' \'||s.last_name full_name,c.name class_name,s.gender,s.admission_date,s.status FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE 1=1'; args=[]
    q=request.args.get('q','').strip(); selected_student=request.args.get('student_id',''); class_id=request.args.get('class_id',''); status=request.args.get('status',''); gender=request.args.get('gender','')
    if selected_student.isdigit(): sql+=' AND s.id=?'; args.append(int(selected_student))
    if q: sql+=' AND (s.first_name||\' \'||s.last_name LIKE ? OR s.admission_no LIKE ?)'; args += [f'%{q}%']*2
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    if status: sql+=' AND s.status=?'; args.append(status)
    if gender: sql+=' AND s.gender=?'; args.append(gender)
    residence=request.args.get('residence','')
    if residence in RESIDENCES: sql+=' AND s.residence=?'; args.append(residence)
    elif residence=='none': sql+=" AND COALESCE(s.residence,'')=''"
    _sc=class_scope(u)
    if _sc is not None:
        if not _sc: abort(403)
        sql+=f' AND c.name IN {_in(_sc)}'; args+=_sc
    sql+=' ORDER BY s.last_name,s.first_name'; rows=db().execute(sql,args).fetchall()
    out=io.BytesIO(); doc=SimpleDocTemplate(out,pagesize=landscape(A4),rightMargin=24,leftMargin=24,topMargin=24,bottomMargin=24); styles=getSampleStyleSheet()
    story=[Paragraph('Kings Gate International School',styles['Title']),Paragraph('Student directory report. Raising Leaders, Building Futures.',styles['Normal']),Spacer(1,12)]
    data=[['Admission Number','Student Name','Class','Gender','Admission Date','Status']]
    data += [[str(r[k] or '') for k in ['admission_no','full_name','class_name','gender','admission_date','status']] for r in rows]
    table=Table(data,repeatRows=1,colWidths=[125,180,100,70,100,75]); table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#50106e')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.35,colors.HexColor('#dddddd')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f6f2fa')]),('FONTSIZE',(0,0),(-1,-1),8),('VALIGN',(0,0),(-1,-1),'TOP')]))
    story.append(table); doc.build(story); out.seek(0); audit('export','students',None,f'PDF {len(rows)} records')
    return send_file(out,as_attachment=True,download_name='kings_gate_students.pdf',mimetype='application/pdf')

IMPORT_COLUMNS = ['Admission Number','First Name','Last Name','Admission Date','Date of Birth','Gender','Class','Nationality','Residential Address','Guardian Name','Guardian Phone','Guardian Email','Guardian Occupation','Guardian Address','Emergency Name','Emergency Phone','Status','Day or Boarding','BECE Index Number']

@app.route('/import', methods=['GET','POST'])
@roles_required('Administrator','Headteacher','Admissions Officer')
def import_students():
    if request.method == 'GET':
        return render_template('import.html', columns=IMPORT_COLUMNS)
    action=request.form.get('action','preview')
    if action == 'confirm':
        token=session.get('student_import_token'); conn=db(); imported=0
        batch=conn.execute('SELECT * FROM import_batches WHERE token=? AND user_id=?',(token,current_user()['id'])).fetchone() if token else None
        if not batch or time.time()-batch['created_at']>1800:
            if batch: conn.execute('DELETE FROM import_batches WHERE token=?',(token,)); conn.commit()
            flash('Import preview expired. Upload the file again.', 'error'); return redirect(url_for('import_students'))
        rows=json.loads(batch['rows_json']); errors=json.loads(batch['errors_json'])
        try:
            conn.execute('BEGIN IMMEDIATE')
            for row in rows:
                if conn.execute('SELECT 1 FROM students WHERE admission_no=?',(row['admission_no'],)).fetchone():
                    errors.append(f"{row['admission_no']}: admission number already exists."); continue
                cls=conn.execute('SELECT id FROM classes WHERE name=? AND active=1',(row['class_name'],)).fetchone() if row['class_name'] else None
                cur=conn.execute('''INSERT INTO students(admission_no,first_name,last_name,dob,gender,nationality,address,admission_date,class_id,guardian_name,guardian_phone,guardian_email,guardian_occupation,guardian_address,emergency_name,emergency_phone,status)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(row['admission_no'],row['first_name'],row['last_name'],row['dob'] or None,row['gender'] or None,row['nationality'] or 'Ghanaian',row['address'],row['admission_date'],cls['id'] if cls else None,row['guardian_name'],row['guardian_phone'],row['guardian_email'],row['guardian_occupation'],row['guardian_address'],row['emergency_name'],row['emergency_phone'],row['status']))
                if row.get('residence'): conn.execute('UPDATE students SET residence=? WHERE id=?',(row['residence'],cur.lastrowid))
                if row.get('waec'): conn.execute('UPDATE students SET waec_index=? WHERE id=?',(row['waec'],cur.lastrowid))
                conn.execute('INSERT INTO enrolment_history(student_id,class_name,academic_year,term,status) VALUES(?,?,?,?,?)',(cur.lastrowid,row['class_name'],str(date.today().year),'Current',row['status'])); imported+=1
            conn.execute('DELETE FROM import_batches WHERE token=?',(token,)); conn.commit(); session.pop('student_import_token',None); audit('import','students',None,f'{imported} records imported')
        except Exception:
            conn.rollback(); raise
        flash(f'Import complete. {imported} records saved. {len(errors)} rows skipped.', 'success' if imported else 'warning')
        for err in errors[:8]: flash(err,'warning')
        return redirect(url_for('students'))
    upload=request.files.get('file')
    if not upload or not upload.filename or not upload.filename.lower().endswith(('.xlsx','.csv')):
        flash('Upload an .xlsx or .csv file.', 'error'); return redirect(url_for('import_students'))
    try:
        if upload.filename.lower().endswith('.xlsx'):
            from openpyxl import load_workbook
            wb=load_workbook(upload,read_only=True,data_only=True); ws=wb.active; raw=list(ws.iter_rows(values_only=True)); wb.close()
        else:
            raw=list(csv.reader(io.TextIOWrapper(upload.stream,encoding='utf-8-sig',newline='')))
        if not raw: raise ValueError('The uploaded file is empty.')
        if len(raw)>501: raise ValueError('Maximum import size is 500 student rows.')
        def norm(x): return re.sub(r'[^a-z0-9]+','',str(x or '').lower())
        header_map={norm(h):i for i,h in enumerate(raw[0])}
        aliases={'admissionnumber':['admissionnumber','admissionno'],'firstname':['firstname'],'lastname':['lastname','surname'],'admissiondate':['admissiondate'],'dateofbirth':['dateofbirth','dob'],'gender':['gender'],'class':['class','classname'],'nationality':['nationality'],'address':['residentialaddress','address'],'guardianname':['guardianname'],'guardianphone':['guardianphone'],'guardianemail':['guardianemail'],'guardianoccupation':['guardianoccupation'],'guardianaddress':['guardianaddress'],'emergencyname':['emergencyname'],'emergencyphone':['emergencyphone'],'status':['status','enrolmentstatus'],'residence':['dayorboarding','dayboarding','residence','boarding','boardingstatus'],'waec':['beceindexnumber','beceindex','waecindexnumber','waecindex','indexnumber']}
        mapped={k:next((header_map[a] for a in opts if a in header_map),None) for k,opts in aliases.items()}
        for required in ('firstname','lastname','admissiondate'):
            if mapped[required] is None: raise ValueError('Required columns are First Name, Last Name and Admission Date. Use the downloadable template.')
        known_classes={r['name'] for r in db().execute('SELECT name FROM classes WHERE active=1').fetchall()}; seen=set(); valid=[]; errors=[]
        def val(cells,key):
            idx=mapped.get(key)
            if idx is None or idx>=len(cells) or cells[idx] is None: return ''
            v=cells[idx]
            if isinstance(v,datetime): return v.date().isoformat()
            if isinstance(v,date): return v.isoformat()
            return str(v).strip()
        for line,cells in enumerate(raw[1:],2):
            if not any(str(v or '').strip() for v in cells): continue
            first,last=val(cells,'firstname'),val(cells,'lastname'); adm=val(cells,'admissionnumber'); adm_date=val(cells,'admissiondate')
            if not adm:
                year=date.today().year; n=1
                while f'{SCHOOL_CODE}-{year}-{n:04d}' in seen or db().execute('SELECT 1 FROM students WHERE admission_no=?',(f'{SCHOOL_CODE}-{year}-{n:04d}',)).fetchone(): n+=1
                adm=f'{SCHOOL_CODE}-{year}-{n:04d}'
            if not first or not last or not adm_date: errors.append(f'Row {line}: first name, last name and admission date are required.'); continue
            try: date.fromisoformat(adm_date[:10]); adm_date=adm_date[:10]
            except ValueError: errors.append(f'Row {line}: invalid admission date. Use YYYY-MM-DD.'); continue
            dob=val(cells,'dateofbirth')
            if dob:
                try: date.fromisoformat(dob[:10]); dob=dob[:10]
                except ValueError: errors.append(f'Row {line}: invalid date of birth.'); continue
            gender=val(cells,'gender')
            if gender and gender not in {'Male','Female','Other'}: errors.append(f'Row {line}: gender must be Male, Female or Other.'); continue
            residence={'day':'Day','day student':'Day','boarding':'Boarding','boarder':'Boarding','boarding student':'Boarding','':''}.get(val(cells,'residence').strip().lower())
            if residence is None: errors.append(f'Row {line}: Day or Boarding must be Day or Boarding.'); continue
            cls=val(cells,'class')
            if cls and cls not in known_classes: errors.append(f'Row {line}: unknown class {cls}.'); continue
            status=val(cells,'status') or 'Active'
            if status not in {'Active','Transferred','Withdrawn','Graduated'}: errors.append(f'Row {line}: invalid status.'); continue
            waec,werr=clean_waec_index(val(cells,'waec'),cls,status)
            if werr: errors.append(f'Row {line}: {werr}'); continue
            if waec and any(r.get('waec')==waec for r in valid): errors.append(f'Row {line}: BECE index number {waec} appears twice in the file.'); continue
            if adm in seen or db().execute('SELECT 1 FROM students WHERE admission_no=?',(adm,)).fetchone(): errors.append(f'Row {line}: duplicate admission number {adm}.'); continue
            seen.add(adm); valid.append({'residence':residence,'waec':waec,'admission_no':adm[:80],'first_name':first[:100],'last_name':last[:100],'admission_date':adm_date,'dob':dob,'gender':gender,'class_name':cls,'nationality':val(cells,'nationality') or 'Ghanaian','address':val(cells,'address')[:500],'guardian_name':val(cells,'guardianname')[:150],'guardian_phone':val(cells,'guardianphone')[:50],'guardian_email':val(cells,'guardianemail')[:150],'guardian_occupation':val(cells,'guardianoccupation')[:150],'guardian_address':val(cells,'guardianaddress')[:500],'emergency_name':val(cells,'emergencyname')[:150],'emergency_phone':val(cells,'emergencyphone')[:50],'status':status})
        token=secrets.token_urlsafe(24); conn=db()
        conn.execute('DELETE FROM import_batches WHERE created_at<?',(time.time()-1800,))
        conn.execute('INSERT INTO import_batches(token,user_id,rows_json,errors_json,created_at) VALUES(?,?,?,?,?)',(token,current_user()['id'],json.dumps(valid),json.dumps(errors),time.time())); conn.commit()
        session['student_import_token']=token
        return render_template('import_preview.html',rows=valid,errors=errors)
    except Exception as exc:
        flash(f'Could not read import file: {exc}', 'error'); return redirect(url_for('import_students'))

@app.route('/import/template.xlsx')
@roles_required('Administrator','Headteacher','Admissions Officer')
def import_template():
    from openpyxl import Workbook
    wb=Workbook(); ws=wb.active; ws.title='Student import'; ws.append(IMPORT_COLUMNS); ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
    out=io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out,as_attachment=True,download_name='kings_gate_student_import_template.xlsx',mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@app.route('/users', methods=['GET','POST'])
@roles_required('Administrator')
def users():
    conn=db()
    if request.method=='POST':
        f=request.form; username=f.get('username','').strip(); password=f.get('password',''); name=f.get('full_name','').strip(); choice=f.get('role',''); role,super_flag=_split_role(choice); assigned=normalise_assigned(role,f.get('assigned_class'))
        linked_student=f.get('student_id','').strip(); linked_children=[x for x in request.form.getlist('child_ids') if x.isdigit()]
        if role=='Administrator' and not is_super_admin(current_user()):
            flash('Your account cannot create Administrator accounts.','error')
        elif not username or not password or len(password)<12 or not name or choice not in _roles_for(current_user()):
            flash('Provide a name, username, supported role, and password of at least 12 characters.','error')
        elif assigned is False:
            flash('That class choice is only for Subject Teachers, and must use Basic 7, Basic 8 and Basic 9.','error')
        elif role in {'Parent/Guardian','Student'} and not linked_student.isdigit():
            flash('Parent and student accounts must be linked to one student record.','error')
        elif role not in {'Parent/Guardian','Student'} and linked_student:
            flash('Only parent and student accounts are linked to a student record.','error')
        elif linked_student and not conn.execute('SELECT 1 FROM students WHERE id=?',(int(linked_student),)).fetchone():
            flash('Choose an existing student record.','error')
        elif any(not conn.execute('SELECT 1 FROM students WHERE id=?',(int(sid),)).fetchone() for sid in linked_children):
            flash('One or more selected children do not exist.','error')
        else:
            try:
                cur=conn.execute('INSERT INTO users(username,password_hash,full_name,role,assigned_class,student_id,must_change_password,super_admin) VALUES(?,?,?,?,?,?,1,?)',(username,generate_password_hash(password),name,role,assigned if role not in {'Parent/Guardian','Student'} else None,int(linked_student) if linked_student else None,super_flag))
                if role=='Parent/Guardian':
                    child_ids=set(int(x) for x in linked_children)
                    if linked_student: child_ids.add(int(linked_student))
                    for child_id in child_ids:
                        conn.execute('INSERT OR IGNORE INTO parent_children(user_id,student_id) VALUES(?,?)',(cur.lastrowid,child_id))
                phone_raw=f.get('phone','').strip(); email_raw=f.get('email','').strip()[:200]
                conn.execute('UPDATE users SET phone=?,email=? WHERE id=?',(INT.normalize_phone(phone_raw) if phone_raw else None, email_raw if INT.valid_email(email_raw) else None, cur.lastrowid))
                conn.commit(); audit('create','user',cur.lastrowid,f'{username} ({choice})'); flash('User account created. The user must change the temporary password at first sign-in. Parent accounts are linked to all selected children.','success')
                return redirect(url_for('user_install_link',user_id=cur.lastrowid))
            except sqlite3.IntegrityError: flash('That username cannot be used. Choose another.','error')
        return redirect(url_for('users'))
    all_students=conn.execute('SELECT id,admission_no,first_name,last_name FROM students ORDER BY last_name,first_name').fetchall()
    user_rows=conn.execute('SELECT u.*,s.admission_no linked_admission_no,s.first_name linked_first_name,s.last_name linked_last_name FROM users u LEFT JOIN students s ON s.id=u.student_id '+('' if viewer_is_super() else 'WHERE NOT (u.role=\'Administrator\' AND u.super_admin=1) ')+'ORDER BY u.id DESC').fetchall()
    parent_child_map={row['id']:[x['student_id'] for x in conn.execute('SELECT student_id FROM parent_children WHERE user_id=?',(row['id'],)).fetchall()] for row in user_rows if row['role']=='Parent/Guardian'}
    return render_template('users.html', no_access=staff_without_access(), users=user_rows, roles=_roles_for(current_user()), classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall(), students=all_students,parent_child_map=parent_child_map,st_choices=[(st_value(c),st_label(list(c))) for c in SUBJECT_TEACHER_CHOICES])

@app.route('/users/<int:user_id>/children',methods=['POST'])
@roles_required('Administrator')
def user_children(user_id):
    conn=db(); user=conn.execute("SELECT id,role FROM users WHERE id=?",(user_id,)).fetchone()
    if not user or user['role']!='Parent/Guardian': abort(404)
    ids=request.form.getlist('child_ids'); valid=[]
    for value in ids:
        if not value.isdigit() or not conn.execute('SELECT 1 FROM students WHERE id=?',(int(value),)).fetchone():
            flash('Invalid child selection. No links were changed.','error'); return redirect(url_for('users'))
        valid.append(int(value))
    if not valid:
        flash('Select at least one child for a parent account.','error'); return redirect(url_for('users'))
    conn.execute('DELETE FROM parent_children WHERE user_id=?',(user_id,))
    conn.executemany('INSERT INTO parent_children(user_id,student_id) VALUES(?,?)',[(user_id,x) for x in sorted(set(valid))])
    conn.execute('UPDATE users SET student_id=? WHERE id=?',(valid[0],user_id)); conn.commit(); audit('update','parent_children',user_id,f'Linked {len(set(valid))} student records')
    flash('Parent child links updated.','success'); return redirect(url_for('users'))

SUPER_ADMIN='Super Admin'
def is_super_admin(user):
    return bool(user) and user['role']=='Administrator' and bool(user['super_admin'])
def role_label(user):
    return SUPER_ADMIN if is_super_admin(user) else user['role']
app.jinja_env.globals.update(role_label=role_label, is_super_admin=is_super_admin)
SCHOOL_TZ=os.environ.get('SCHOOL_TZ','Africa/Accra')   # Ghana: UTC+0 all year
def school_now():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(SCHOOL_TZ))
    except Exception:
        return datetime.utcnow()
def greeting(now=None):
    """Good morning (5am-noon), afternoon (noon-5pm), evening (5pm-9pm) or night (9pm-5am), by school time."""
    h=(now or school_now()).hour
    return 'Good morning' if 5<=h<12 else 'Good afternoon' if 12<=h<17 else 'Good evening' if 17<=h<21 else 'Good night'
app.jinja_env.globals.update(greeting=greeting)

HIDDEN_NAME='School office'   # how a Super Admin appears to everyone else
def viewer_is_super():
    return is_super_admin(current_user())
def super_admin_ids(conn=None):
    return {r[0] for r in (conn or db()).execute("SELECT id FROM users WHERE role='Administrator' AND super_admin=1").fetchall()}
def super_only(fn):
    """Pages that exist only for the Super Admin. Everyone else gets 'not found', so the page is not even hinted at."""
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if not viewer_is_super(): abort(404)
        return fn(*args, **kwargs)
    return wrapped
app.jinja_env.globals.update(viewer_is_super=viewer_is_super)

def _roles_for(viewer):
    """Roles the signed-in user may hand out. Only a Super Admin can create Administrators and Super Admins."""
    return [SUPER_ADMIN]+ASSIGNABLE_ROLES if is_super_admin(viewer) else [r for r in ASSIGNABLE_ROLES if r!='Administrator']
def _split_role(choice):
    """Form role choice -> (stored role, super_admin flag)."""
    return ('Administrator',1) if choice==SUPER_ADMIN else (choice,0)
def _active_super_count(conn, excluding=None):
    q="SELECT COUNT(*) FROM users WHERE role='Administrator' AND super_admin=1 AND active=1"; a=[]
    if excluding is not None: q+=' AND id<>?'; a.append(excluding)
    return conn.execute(q,a).fetchone()[0]
def _guard_admin_account(target):
    """Only a Super Admin may change Administrator or Super Admin accounts other than their own."""
    me=current_user()
    return target['role']=='Administrator' and target['id']!=me['id'] and not is_super_admin(me)

def _active_admin_count(conn, excluding=None):
    q="SELECT COUNT(*) FROM users WHERE role='Administrator' AND active=1"; a=[]
    if excluding is not None: q+=' AND id<>?'; a.append(excluding)
    return conn.execute(q,a).fetchone()[0]

def _release_user_refs(conn, uid):
    """Detach a user from records that point at them so the account can be deleted. Returns the tables that still need the user (blockers)."""
    blockers=[]
    tables=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
    for t in tables:
        notnull={r[1]:r[3] for r in conn.execute(f'PRAGMA table_info("{t}")').fetchall()}
        for fk in conn.execute(f'PRAGMA foreign_key_list("{t}")').fetchall():
            if fk[2]!='users' or str(fk[6]).upper()=='CASCADE': continue
            col=fk[3]
            if t=='import_batches': conn.execute('DELETE FROM import_batches WHERE user_id=?',(uid,))
            elif notnull.get(col): 
                if conn.execute(f'SELECT 1 FROM "{t}" WHERE "{col}"=? LIMIT 1',(uid,)).fetchone(): blockers.append(t)
            else: conn.execute(f'UPDATE "{t}" SET "{col}"=NULL WHERE "{col}"=?',(uid,))
    return blockers

@app.route('/users/<int:user_id>/edit', methods=['GET','POST'])
@roles_required('Administrator')
def user_edit(user_id):
    conn=db(); u=conn.execute('SELECT * FROM users WHERE id=?',(user_id,)).fetchone()
    if not u or (is_super_admin(u) and not viewer_is_super()): abort(404)
    me=current_user()['id']==user_id
    if _guard_admin_account(u):
        flash('Your account cannot change other Administrator accounts.','error'); return redirect(url_for('users'))
    if request.method=='POST':
        f=request.form; username=f.get('username','').strip(); name=f.get('full_name','').strip(); choice=f.get('role','') if not me else role_label(u)
        role,super_flag=_split_role(choice)
        assigned=normalise_assigned(role,f.get('assigned_class')); linked=f.get('student_id','').strip(); password=f.get('password','') if not me else ''
        portal=role in {'Parent/Guardian','Student'}; err=None
        if not username or not name or (not me and choice not in _roles_for(current_user())): err='Provide a name, a username and a supported role.'
        elif assigned is False: err='That class choice is only for Subject Teachers, and must use Basic 7, Basic 8 and Basic 9.'
        elif password and len(password)<12: err='A new temporary password must be at least 12 characters.'
        elif portal and not linked.isdigit(): err='Parent and student accounts must be linked to one student record.'
        elif not portal and linked: err='Only parent and student accounts are linked to a student record.'
        elif linked and not conn.execute('SELECT 1 FROM students WHERE id=?',(int(linked),)).fetchone(): err='Choose an existing student record.'
        elif u['role']=='Administrator' and role!='Administrator' and u['active'] and _active_admin_count(conn,user_id)==0: err='This is the only active Administrator, so the role cannot be changed.'
        elif is_super_admin(u) and not super_flag and u['active'] and _active_super_count(conn,user_id)==0: err='This is the only active Super Admin, so the role cannot be changed.'
        if err: flash(err,'error'); return redirect(url_for('user_edit',user_id=user_id))
        try:
            conn.execute('UPDATE users SET username=?,full_name=?,role=?,assigned_class=?,student_id=?,super_admin=? WHERE id=?',(username,name,role,None if portal else assigned,int(linked) if portal else None,super_flag,user_id))
            if role=='Parent/Guardian': conn.execute('INSERT OR IGNORE INTO parent_children(user_id,student_id) VALUES(?,?)',(user_id,int(linked)))
            else: conn.execute('DELETE FROM parent_children WHERE user_id=?',(user_id,))
            changes=[x for x,(a,b) in {'name':(u['full_name'],name),'username':(u['username'],username),'role':(role_label(u),choice),'class':(u['assigned_class'] or '',assigned or '')}.items() if a!=b]
            if password:
                conn.execute('UPDATE users SET password_hash=?,must_change_password=1 WHERE id=?',(generate_password_hash(password),user_id)); changes.append('password reset')
            conn.commit(); audit('update','user',user_id,u['username']+': '+(', '.join(changes) or 'no changes')); flash('User account updated.'+(' The user must change the temporary password at next sign-in.' if password else ''),'success')
        except sqlite3.IntegrityError:
            conn.rollback(); flash('That username cannot be used. Choose another.','error'); return redirect(url_for('user_edit',user_id=user_id))
        return redirect(url_for('users'))
    classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall()
    students=conn.execute('SELECT id,admission_no,first_name,last_name FROM students ORDER BY last_name,first_name').fetchall()
    st=[(st_value(c),st_label(list(c))) for c in SUBJECT_TEACHER_CHOICES]
    return render_template('user_edit.html',u=u,me=me,roles=_roles_for(current_user()),classes=classes,students=students,st_choices=st)

@app.route('/users/<int:user_id>/delete', methods=['POST'])
@roles_required('Administrator')
def user_delete(user_id):
    conn=db(); u=conn.execute('SELECT * FROM users WHERE id=?',(user_id,)).fetchone()
    if not u or (is_super_admin(u) and not viewer_is_super()): abort(404)
    if user_id==current_user()['id']: flash('You cannot delete your own account.','error')
    elif _guard_admin_account(u): flash('Your account cannot delete Administrator accounts.','error')
    elif is_super_admin(u) and u['active'] and _active_super_count(conn,user_id)==0: flash('This is the only active Super Admin and cannot be deleted.','error')
    elif not request.form.get('confirm'): flash('Tick the box to confirm the deletion.','error'); return redirect(url_for('user_edit',user_id=user_id))
    elif u['role']=='Administrator' and u['active'] and _active_admin_count(conn,user_id)==0: flash('This is the only active Administrator and cannot be deleted.','error')
    else:
        blockers=_release_user_refs(conn,user_id)
        if blockers:
            conn.rollback(); flash('This account has records that must keep its name ('+', '.join(sorted(set(blockers)))+'). Suspend the account instead of deleting it.','error'); return redirect(url_for('user_edit',user_id=user_id))
        conn.execute('DELETE FROM users WHERE id=?',(user_id,)); conn.commit(); audit('delete','user',user_id,u['username']+' ('+role_label(u)+')'); flash('User account deleted.','success')
    return redirect(url_for('users'))

@app.route('/users/<int:user_id>/toggle', methods=['POST'])
@roles_required('Administrator')
def user_toggle(user_id):
    if user_id == current_user()['id']: flash('You cannot deactivate your own account.','error')
    else:
        u=db().execute('SELECT * FROM users WHERE id=?',(user_id,)).fetchone()
        if not u or (is_super_admin(u) and not viewer_is_super()): abort(404)
        if u and _guard_admin_account(u): flash('Your account cannot suspend or reactivate Administrator accounts.','error')
        elif u and is_super_admin(u) and u['active'] and _active_super_count(db(),user_id)==0: flash('This is the only active Super Admin and cannot be suspended.','error')
        elif u: db().execute('UPDATE users SET active=? WHERE id=?',(0 if u['active'] else 1,user_id)); db().commit(); audit('change_status','user',user_id,u['username']); flash('User account status updated.','success')
    return redirect(url_for('users'))

@app.route('/portal')
@roles_required('Parent/Guardian','Student')
def portal():
    user=current_user(); conn=db()
    if user['role']=='Student':
        if not user['student_id']: abort(403)
        linked_ids=[user['student_id']]
    else:
        linked_ids=[r['student_id'] for r in conn.execute('SELECT student_id FROM parent_children WHERE user_id=? ORDER BY student_id',(user['id'],)).fetchall()]
        if not linked_ids and user['student_id']:
            linked_ids=[user['student_id']]
    if not linked_ids: abort(403)
    selected=request.args.get('student_id','')
    if selected:
        if not selected.isdigit() or int(selected) not in linked_ids: abort(403)
        student_id=int(selected)
    else:
        student_id=linked_ids[0]
    student=conn.execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
    if not student: abort(403)
    children=conn.execute('SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id IN (%s) ORDER BY s.last_name,s.first_name' % ','.join('?' for _ in linked_ids),linked_ids).fetchall()
    payments=conn.execute('SELECT * FROM fees WHERE student_id=? ORDER BY payment_date DESC,id DESC LIMIT 20',(student_id,)).fetchall()
    invoices=conn.execute('''SELECT i.*, COALESCE((SELECT SUM(f.amount) FROM fees f WHERE f.student_id=i.student_id AND f.purpose=i.invoice_no),0) paid FROM fee_invoices i WHERE i.student_id=? ORDER BY i.due_date DESC''',(student_id,)).fetchall()
    attendance=[]; results=[]
    for key,bucket in (('attendance',attendance),('assessments',results)):
        for row in conn.execute("SELECT * FROM school_records WHERE student_id=? AND module_key=? ORDER BY COALESCE(event_date,created_at) DESC,id DESC LIMIT 50",(student_id,key)).fetchall():
            try: payload=json.loads(row['payload_json'])
            except (ValueError,TypeError): payload={}
            item=dict(row); item['payload']=payload; bucket.append(item)
    timetable=conn.execute("SELECT * FROM school_records WHERE module_key='timetable' AND class_name=? ORDER BY id",(student['class_name'] or '',)).fetchall()
    lessons=[]
    for row in timetable:
        try: payload=json.loads(row['payload_json'])
        except (ValueError,TypeError): payload={}
        item=dict(row); item['payload']=payload; lessons.append(item)
    momo=conn.execute('SELECT * FROM momo_payments WHERE student_id=? ORDER BY id DESC LIMIT 10',(student_id,)).fetchall()
    return render_template('portal.html',class_work=_portal_class_work(student['class_name']),momo=momo,momo_names=INT.NETWORK_NAMES,student=student,children=children,payments=payments,invoices=invoices,attendance=attendance,results=results,lessons=lessons,portal_role=user['role'])

@app.route('/change-password', methods=['GET','POST'])
@login_required
def change_password():
    if request.method == 'POST':
        old = request.form.get('current_password','')
        new = request.form.get('new_password','')
        confirm = request.form.get('confirm_password','')
        user = current_user()
        if not check_password_hash(user['password_hash'], old):
            flash('Current password is incorrect.', 'error')
        elif len(new) < 12 or new.lower() == new or not any(ch.isdigit() for ch in new):
            flash('Use at least 12 characters, including an uppercase letter and a number.', 'error')
        elif new != confirm:
            flash('The new passwords do not match.', 'error')
        else:
            db().execute('UPDATE users SET password_hash=?, must_change_password=0 WHERE id=?', (generate_password_hash(new), user['id']))
            db().commit(); audit('change_password','user',user['id'],'Password changed by account holder')
            session.clear(); flash('Password changed. Sign in again with your new password.', 'success')
            return redirect(url_for('login'))
    return render_template('change_password.html')

@app.route('/admin/backup')
@super_only
def download_backup():
    data=_dump_sql().encode('utf-8')
    # Ship a portable SQL backup rather than relying on SQLite's newer serialize API.
    audit('backup','database',None,'Administrator downloaded a SQL database backup')
    return send_file(io.BytesIO(data),as_attachment=True,download_name=f'kings_gate_backup_{date.today().isoformat()}.sql',mimetype='application/sql')

ALLOWED_DOCUMENT_EXTENSIONS={'pdf','png','jpg','jpeg','docx','xlsx','csv','txt'}
_SIGNATURES={'pdf':(b'%PDF-',),'png':(b'\x89PNG\r\n\x1a\n',),'jpg':(b'\xff\xd8\xff',),'jpeg':(b'\xff\xd8\xff',),'docx':(b'PK\x03\x04',),'xlsx':(b'PK\x03\x04',)}
def _content_matches_extension(path,ext):
    """Reject files whose real content does not match the file type they claim to be."""
    with open(path,'rb') as fh: head=fh.read(16)
    if ext in _SIGNATURES: return any(head.startswith(sig) for sig in _SIGNATURES[ext])
    return b'\x00' not in head and b'MZ'!=head[:2]  # csv and txt must be plain text, not programs
def document_upload_dir():
    path=os.environ.get('SCHOOL_UPLOAD_DIR',os.path.join(BASE_DIR,'private_uploads'))
    os.makedirs(path,mode=0o700,exist_ok=True)
    try: os.chmod(path,0o700)
    except OSError: pass
    return path

@app.route('/documents/files',methods=['GET','POST'])
@roles_required('Administrator','Headteacher','Admissions Officer')
def document_files():
    conn=db()
    if request.method=='POST':
        upload=request.files.get('file'); category=request.form.get('category','').strip(); student_value=request.form.get('student_id','').strip()
        allowed_categories={'Student','Staff','School','Finance','Policy','Other'}
        if not upload or not upload.filename:
            flash('Choose a document to upload.','error'); return redirect(url_for('document_files'))
        original=secure_filename(upload.filename)
        ext=original.rsplit('.',1)[-1].lower() if '.' in original else ''
        if not original or ext not in ALLOWED_DOCUMENT_EXTENSIONS:
            flash('Allowed file types: PDF, PNG, JPG, DOCX, XLSX, CSV and TXT.','error'); return redirect(url_for('document_files'))
        if category not in allowed_categories:
            flash('Choose a valid document category.','error'); return redirect(url_for('document_files'))
        student_id=None
        if student_value:
            if not student_value.isdigit() or not conn.execute('SELECT 1 FROM students WHERE id=?',(int(student_value),)).fetchone():
                flash('Choose a valid linked student.','error'); return redirect(url_for('document_files'))
            student_id=int(student_value)
        stored=f'{uuid.uuid4().hex}.{ext}'; path=os.path.join(document_upload_dir(),stored)
        try:
            upload.save(path); size=os.path.getsize(path)
            if size<=0 or size>8*1024*1024:
                os.remove(path); flash('File must be between 1 byte and 8 MB.','error'); return redirect(url_for('document_files'))
            if not _content_matches_extension(path,ext):
                os.remove(path); flash('The file content does not match its type. Upload a genuine PDF, image, Word, Excel, CSV or text file.','error'); return redirect(url_for('document_files'))
            mime=mimetypes.guess_type(original)[0] or 'application/octet-stream'
            cur=conn.execute('INSERT INTO document_files(original_name,stored_name,mime_type,size_bytes,category,student_id,uploaded_by) VALUES(?,?,?,?,?,?,?)',(original,stored,mime,size,category,student_id,current_user()['id']))
            conn.commit(); audit('upload','document',cur.lastrowid,f'{original} ({size} bytes)')
            flash('Document uploaded to private storage.','success')
        except Exception:
            if os.path.exists(path): os.remove(path)
            raise
        return redirect(url_for('document_files'))
    rows=conn.execute('SELECT d.*,CASE WHEN u.super_admin=1 AND '+('0' if viewer_is_super() else '1')+' THEN \''+HIDDEN_NAME+'\' ELSE u.full_name END uploader,s.admission_no,s.first_name,s.last_name FROM document_files d JOIN users u ON u.id=d.uploaded_by LEFT JOIN students s ON s.id=d.student_id ORDER BY d.id DESC LIMIT 300').fetchall()
    students=conn.execute('SELECT id,admission_no,first_name,last_name FROM students ORDER BY last_name,first_name').fetchall()
    return render_template('document_files.html',files=rows,students=students)

@app.route('/documents/files/<int:file_id>')
@roles_required('Administrator','Headteacher','Admissions Officer')
def document_download(file_id):
    row=db().execute('SELECT * FROM document_files WHERE id=?',(file_id,)).fetchone()
    if not row: abort(404)
    if row['category']=='Finance' and current_user()['role']!='Administrator': abort(403)
    path=os.path.join(document_upload_dir(),row['stored_name'])
    if not os.path.isfile(path): abort(404)
    audit('download','document',file_id,row['original_name'])
    return send_file(path,as_attachment=True,download_name=row['original_name'],mimetype='application/octet-stream',conditional=True)

@app.route('/audit')
@roles_required('Administrator')
def audit_page():
    if not viewer_is_super(): abort(404)
    rows=db().execute('SELECT a.*,u.username FROM audit_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 250').fetchall()
    return render_template('audit.html', rows=rows)


# Integrated operational registers. Each register stores validated, searchable records in the
# same database as students, staff accounts, fees, and audit events. External services are
# intentionally marked as configuration-dependent and are not simulated.
MODULES = {
 'staff': {'label':'Staff & HR','roles':{'Administrator','Proprietor','Accountant','Headteacher'},'description':'Staff profiles, employment, qualifications, responsibilities and leave records. Payroll calculations require a separately configured payroll policy.','fields':[
  ('full_name','Full name','text',True),('staff_number','Staff number','text',False),('position','Position','text',True),('department','Department','text',False),('phone','Phone','text',False),('email','Email','text',False),('qualification','Qualifications','text',False),('employment_date','Employment date','date',False),('line_manager','Line manager','text',False),('username','Sign-in username (links My payslips to this record)','text',False),('ssnit_number','SSNIT number','text',False),('tin','TIN (if different from the Ghana Card)','text',False),('ghana_card','Ghana Card number (GHA-…)','text',False),('subjects_taught','Subjects and classes taught','textarea',False),('gender','Sex','select:Male|Female',False),('staff_type','Staff type','select:Teaching|Non-teaching',False),('trained','Teacher training','select:Trained|Untrained',False),('bank_name','Bank (for salary)','text',False),('bank_branch','Bank branch','text',False),('account_name','Account name','text',False),('account_number','Account number','text',False),('employment_status','Employment status','select:Active|On leave|Suspended|Separated',True)]},
 'subjects': {'label':'Subjects & Teaching','roles':{'Administrator','Headteacher'},'description':'Subject catalogue and class allocation records.','fields':[
  ('subject_name','Subject name','text',True),('subject_code','Subject code','text',False),('class_name','Class','class',True),('teacher_name','Assigned teacher','text',False),('academic_year','Academic year','text',True),('term','Term','select:Term 1|Term 2|Term 3',True)]},
 'attendance': {'label':'Student Attendance','roles':{'Administrator','Headteacher','Class Teacher','Subject Teacher','Teacher'},'description':'Record attendance by date and class. Staff assigned to a class are restricted to that class.','fields':[
  ('student_id','Student','student',True),('class_name','Class','class',True),('event_date','Attendance date','date',True),('attendance_status','Attendance status','select:Present|Absent|Late|Authorised absence',True),('notes','Notes','textarea',False)]},
 'staff-attendance': {'label':'Staff Attendance','roles':{'Administrator','Headteacher'},'description':'Daily staff attendance and lateness register.','fields':[
  ('staff_name','Staff member','text',True),('event_date','Date','date',True),('attendance_status','Status','select:Present|Absent|Late|Authorised absence',True),('minutes_late','Minutes late','number',False),('notes','Notes','textarea',False)]},
 'assessments': {'label':'Assessments & Results','roles':{'Administrator','Headteacher','Class Teacher','Subject Teacher','Teacher'},'description':'Record subject assessment marks. Grading scales and report-card aggregation must be configured and verified before issuing official results.','fields':[
  ('student_id','Student','student',True),('class_name','Class','class',True),('subject_name','Subject','text',True),('assessment_type','Assessment type','select:Classwork|Homework|Quiz|Project|Examination',True),('assessment_name','Assessment name','text',True),('event_date','Assessment date','date',True),('academic_year','Academic year','text',True),('term','Term','select:Term 1|Term 2|Term 3',True),('score','Score earned','number',True),('maximum_score','Maximum score','number',True),('teacher_comment','Teacher comment','textarea',False)]},
 'timetable': {'label':'Timetable','roles':{'Administrator','Headteacher','Class Teacher','Subject Teacher','Teacher'},'description':'Lesson and activity schedule register. Check teacher, room and class conflicts before publishing.','fields':[
  ('class_name','Class','class',True),('day','Day','select:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday',True),('start_time','Start time (HH:MM)','text',True),('end_time','End time (HH:MM)','text',True),('subject_name','Subject or activity','text',True),('teacher_name','Teacher','text',False),('room','Room','text',False),('academic_year','Academic year','text',True),('term','Term','select:Term 1|Term 2|Term 3',True)]},
 'admissions': {'label':'Admissions Applications','roles':{'Administrator','Headteacher','Admissions Officer','Accountant'},'description':'Track applicants, application decisions and conversion into student records.','fields':[
  ('applicant_name','Applicant full name','text',True),('date_of_birth','Date of birth','date',False),('requested_class','Requested class','class',True),('guardian_name','Parent or guardian','text',True),('guardian_phone','Guardian phone','text',True),('application_date','Application date','date',True),('application_status','Application status','select:Received|Under review|Accepted|Waitlisted|Rejected|Enrolled',True),('decision_notes','Decision notes','textarea',False)]},
 'calendar': {'label':'School Calendar','roles':{'Administrator','Proprietor','Headteacher','Admissions Officer','Class Teacher','Subject Teacher','Teacher','Accountant','Librarian','Storekeeper','Matron / Cook'},'description':'School events, term dates, meetings, holidays and examinations.','fields':[
  ('event_name','Event name','text',True),('event_type','Event type','select:Term date|Examination|Holiday|PTA meeting|Staff meeting|School event|Extracurricular',True),('event_date','Date','date',True),('end_date','End date','date',False),('location','Location','text',False),('details','Details','textarea',False)]},
 'announcements': {'label':'Announcements','roles':{'Administrator','Proprietor','Accountant','Headteacher'},'description':'In-app school announcements. SMS and email delivery require configured provider credentials.','fields':[
  ('announcement_title','Title','text',True),('audience','Audience','select:All staff|Teachers|Parents|Students|Specific class',True),('class_name','Class, if applicable','class',False),('publish_date','Publish date','date',True),('message','Message','textarea',True),('announcement_status','Status','select:Draft|Published|Archived',True)]},
 'library': {'label':'Library','roles':{'Administrator','Headteacher','Librarian'},'description':'Book catalogue and issue/return tracking register.','fields':[
  ('book_title','Book title','text',True),('book_code','Book ID / ISBN','text',False),('author','Author','text',False),('category','Category','text',False),('transaction_type','Record type','select:Book registered|Book issued|Book returned|Lost|Damaged',True),('borrower_name','Borrower name','text',False),('borrower_admission_no','Student admission number','text',False),('event_date','Transaction date','date',True),('due_date','Due date','date',False)]},
 'inventory': {'label':'Inventory & Stores','roles':{'Administrator','Proprietor','Accountant','Headteacher','Storekeeper','Matron / Cook'},'description':'Stock and school asset register.','fields':[
  ('item_name','Item name','text',True),('item_code','Asset / stock code','text',False),('category','Category','text',True),('quantity','Quantity','number',True),('minimum_stock','Low-stock alert level','number',False),('unit','Unit','text',False),('transaction_type','Transaction','select:Stock in|Stock out|Allocated|Damaged|Missing|Stocktake',True),('location','Location / department','text',False),('event_date','Transaction date','date',True),('supplier','Supplier','text',False),('notes','Notes','textarea',False)]},
 'finance': {'label':'Income & Expenditure','roles':{'Administrator','Proprietor','Accountant'},'description':'Record non-fee income and expenditure. This is a register, not a reconciled general ledger or statutory financial statement.','fields':[
  ('transaction_type','Transaction type','select:Income|Expenditure',True),('category','Category','text',True),('description','Description','text',True),('amount_cedis','Amount (GHS)','number',True),('event_date','Transaction date','date',True),('payment_method','Payment method','select:Cash|Bank transfer|MTN MoMo|Telecel Cash|AT Money|Other',True),('reference','Reference','text',False),('notes','Notes','textarea',False)]},
 'procurement': {'label':'Procurement & Suppliers','roles':{'Administrator','Proprietor','Accountant','Headteacher'},'description':'Track purchase requests and supplier orders. Supplier payments remain in the financial register.','fields':[
  ('supplier_name','Supplier name','text',True),('request_title','Item or service','text',True),('requested_by','Requested by','text',True),('request_date','Request date','date',True),('amount_cedis','Estimated amount (GHS)','number',False),('approval_status','Approval status','select:Requested|Approved|Rejected|Ordered|Received|Cancelled',True),('purchase_order','Purchase order reference','text',False),('notes','Notes','textarea',False)]},
 'transport': {'label':'Transport','roles':{'Administrator','Proprietor','Accountant','Headteacher'},'description':'Vehicle, route, driver and student transport assignment register.','fields':[
  ('vehicle_registration','Vehicle registration','text',True),('vehicle_type','Vehicle type','text',False),('driver_name','Driver','text',False),('route_name','Route','text',True),('stop_name','Stop','text',False),('student_id','Student, if assigned','student',False),('event_date','Effective date','date',True),('transport_status','Status','select:Active|Maintenance|Inactive',True),('notes','Notes','textarea',False)]},
 'boarding': {'label':'Boarding & Dormitory','roles':{'Administrator','Proprietor','Accountant','Headteacher'},'description':'Optional boarding register. Use only if the school operates boarding facilities.','fields':[
  ('student_id','Student','student',True),('dormitory','Dormitory','text',True),('room','Room','text',True),('bed','Bed','text',False),('event_date','Allocation date','date',True),('boarding_status','Status','select:Allocated|Moved|Checked out',True),('notes','Notes','textarea',False)]},
 'welfare': {'label':'Student Welfare & Safeguarding','roles':{'Administrator','Headteacher'},'description':'Restricted welfare register. Enter only necessary information. Access is limited to the designated safeguarding roles.','fields':[
  ('student_id','Student','student',True),('event_date','Incident date','date',True),('case_type','Case type','select:Welfare|Discipline|Safeguarding|Referral',True),('priority','Priority','select:Low|Medium|High|Urgent',True),('summary','Restricted summary','textarea',True),('follow_up','Follow-up action','textarea',False),('case_status','Case status','select:Open|Under review|Referred|Closed',True)]},
 'health': {'label':'School Health Register','roles':{'Administrator','Headteacher'},'description':'Restricted basic health and clinic visit register. Store only necessary health information and restrict access.','fields':[
  ('student_id','Student','student',True),('event_date','Visit date','date',True),('visit_reason','Reason for visit','text',True),('action_taken','Action taken','textarea',False),('guardian_contacted','Guardian contacted','select:Yes|No|Not required',True),('referral','Referral','text',False)]},
 'documents': {'label':'Document Register','roles':{'Administrator','Headteacher','Admissions Officer'},'description':'Register document metadata and storage references. Use the private document upload register for file storage.','fields':[
  ('document_title','Document title','text',True),('document_category','Category','select:Student|Staff|School|Finance|Policy|Other',True),('related_person','Related student or staff','text',False),('document_reference','Secure storage reference','text',False),('event_date','Document date','date',False),('access_level','Access level','select:Restricted|Staff only|Management',True),('notes','Notes','textarea',False)]},
}
MODULES['staff']['roles'].update({'Administrator'})
CLASS_SCOPED_KEYS={'attendance','assessments','timetable','conduct','lab-sessions'}
for _k in ('attendance','assessments','timetable'): MODULES[_k]['class_scoped']=True
# Records module route and helpers
def _module_allowed(key):
    cfg = MODULES.get(key)
    if not cfg: abort(404)
    role = current_user()['role']
    if role not in cfg['roles']:
        abort(403)
    if role in TEACHER_ROLES and key in CLASS_SCOPED_KEYS:
        if not class_scope(current_user()): abort(403)
    return cfg

def _module_rows(key, class_name=''):
    _module_allowed(key)
    user = current_user()
    sql = 'SELECT r.*,s.admission_no,s.first_name,s.last_name FROM school_records r LEFT JOIN students s ON s.id=r.student_id WHERE r.module_key=?'
    args = [key]
    if class_name: sql += ' AND r.class_name=?'; args.append(class_name)
    if user['role'] in TEACHER_ROLES and key in CLASS_SCOPED_KEYS:
        _sc=class_scope(user); sql += f' AND r.class_name IN {_in(_sc)}'; args += _sc
    if key in {'welfare','health'} and user['role'] not in {'Administrator','Headteacher'}:
        abort(403)
    # Staff directory lookup must include every staff record so older staff
    # members remain searchable and selectable, even after the register grows
    # beyond the 500-row display cap used by other operational registers.
    if key == 'staff':
        sql += ' ORDER BY COALESCE(r.event_date,r.created_at) DESC,r.id DESC'
    else:
        sql += ' ORDER BY COALESCE(r.event_date,r.created_at) DESC,r.id DESC LIMIT 500'
    return db().execute(sql,args).fetchall()

def _field_definitions(cfg):
    result=[]
    _u=current_user(); _sc=class_scope(_u) if _u and cfg.get('class_scoped') else None
    for name,label,kind,required in cfg['fields']:
        options=[]
        if kind.startswith('select:'):
            options=kind.split(':',1)[1].split('|')
            kind='select'
        elif kind=='class':
            options=[r['name'] for r in db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall() if _sc is None or r['name'] in _sc]
            kind='select'
        elif kind=='student':
            students=[x for x in db().execute("SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active' ORDER BY s.last_name,s.first_name").fetchall() if _sc is None or x['class_name'] in _sc]
            options=[{'value':str(s['id']),'label':f"{s['admission_no']} · {s['first_name']} {s['last_name']}"} for s in students]
            kind='student'
        result.append({'name':name,'label':label,'kind':kind,'required':required,'options':options})
    return result

def _save_module_record(key, record_id=None):
    cfg = _module_allowed(key)
    f=request.form
    payload={}
    for name,label,kind,required in cfg['fields']:
        value=f.get(name,'').strip()
        if required and not value:
            raise ValueError(f'{label} is required.')
        if kind=='date' and value:
            try: date.fromisoformat(value)
            except ValueError: raise ValueError(f'{label} must be a valid date.')
        if kind.startswith('select:') and value and value not in kind.split(':',1)[1].split('|'):
            raise ValueError(f'Choose a valid option for {label}.')
        if kind in {'number'} and value:
            try:
                number=float(value)
                if not math.isfinite(number) or number < 0: raise ValueError()
                payload[name]=number
            except ValueError:
                raise ValueError(f'{label} must be a non-negative number.')
        else:
            payload[name]=value
    if key=='staff':
        prior={}
        if record_id:
            oldrow=db().execute("SELECT payload_json FROM school_records WHERE id=? AND module_key='staff'",(record_id,)).fetchone()
            if oldrow:
                try: prior=json.loads(oldrow['payload_json'])
                except (ValueError,TypeError): prior={}
        try: payload['passport_photo_path']=_save_passport_photo(request.files.get('passport_photo'),'staff',prior.get('passport_photo_path'))
        except ValueError as exc: raise ValueError(str(exc))
    if key=='assessments':
        try:
            score=float(payload.get('score',0)); maximum=float(payload.get('maximum_score',0))
            if maximum <= 0: raise ValueError('Maximum score must be greater than zero.')
            if score > maximum: raise ValueError('Score earned must not exceed the maximum score.')
        except (TypeError, ValueError) as exc:
            if str(exc) in {'Maximum score must be greater than zero.','Score earned must not exceed the maximum score.'}: raise
            raise ValueError('Enter valid assessment scores.')
    if key=='timetable':
        start=payload.get('start_time',''); end=payload.get('end_time','')
        time_pattern=r'([01]\d|2[0-3]):[0-5]\d'
        if not re.fullmatch(time_pattern,start) or not re.fullmatch(time_pattern,end) or start>=end:
            raise ValueError('Enter valid 24-hour times, with the end after the start.')
        existing=db().execute("SELECT id,class_name,payload_json FROM school_records WHERE module_key='timetable' AND id<>COALESCE(?,0)",(record_id,)).fetchall()
        for item in existing:
            try: old=json.loads(item['payload_json'])
            except (ValueError,TypeError): continue
            same_period=(old.get('day')==payload.get('day') and old.get('term')==payload.get('term') and old.get('academic_year')==payload.get('academic_year'))
            overlaps=start < old.get('end_time','') and end > old.get('start_time','')
            if same_period and overlaps and item['class_name']==payload.get('class_name'):
                raise ValueError('This class already has a timetable entry during that time.')
            if same_period and overlaps and payload.get('teacher_name') and old.get('teacher_name','').strip().casefold()==payload.get('teacher_name','').strip().casefold():
                raise ValueError('This teacher is already assigned to an overlapping lesson.')
            if same_period and overlaps and payload.get('room') and old.get('room','').strip().casefold()==payload.get('room','').strip().casefold():
                raise ValueError('This room is already booked for an overlapping lesson.')
    _v3_validate(key,payload,record_id)
    _gap_validate(key,payload,record_id)
    title_key=next((x[0] for x in cfg['fields'] if x[0] in {'full_name','subject_name','event_name','announcement_title','book_title','item_name','description','applicant_name','request_title','route_name','vehicle_registration','document_title','assessment_name','staff_name'}),None)
    title=str(_v3_title(key,payload) or payload.get(title_key) or cfg['label'])[:200]
    student_id=None
    if payload.get('student_id'):
        try: student_id=int(payload['student_id'])
        except (ValueError,TypeError): raise ValueError('Choose a valid student.')
        found=db().execute("SELECT id FROM students WHERE id=? AND status='Active'",(student_id,)).fetchone()
        if not found: raise ValueError('The selected student is not active or does not exist.')
    if key=='attendance' and student_id and payload.get('event_date'):
        existing=db().execute("SELECT id,payload_json FROM school_records WHERE module_key='attendance' AND student_id=? AND id<>COALESCE(?,0)",(student_id,record_id)).fetchall()
        for item in existing:
            try: old=json.loads(item['payload_json'])
            except (ValueError,TypeError): continue
            if old.get('event_date')==payload.get('event_date'):
                raise ValueError('Attendance has already been recorded for this student on this date.')
    class_name=payload.get('class_name') or payload.get('requested_class')
    if key in {'attendance','assessments'} and student_id:
        row=db().execute('SELECT c.name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
        if not row or row['name'] != class_name:
            raise ValueError('The selected student must belong to the selected class.')
    if current_user()['role'] in TEACHER_ROLES and key in CLASS_SCOPED_KEYS:
        _sc=class_scope(current_user())
        if class_name not in _sc:
            raise ValueError('Your account is limited to its own classes.')
        if student_id:
            row=db().execute('SELECT c.name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
            if not row or row['name'] not in _sc:
                raise ValueError('The selected student is outside your classes.')
    event_date=payload.get('event_date') or payload.get('application_date') or payload.get('publish_date') or payload.get('request_date')
    amount=payload.get('amount_cedis')
    status=payload.get('condition') or payload.get('attendance_status') or payload.get('application_status') or payload.get('announcement_status') or payload.get('approval_status') or payload.get('employment_status') or payload.get('boarding_status') or payload.get('transport_status') or payload.get('case_status') or payload.get('transaction_type') or payload.get('leave_status') or payload.get('payroll_status') or payload.get('refund_status') or payload.get('scholarship_status') or payload.get('term_status') or 'Recorded'
    old_status=None
    if record_id:
        old=db().execute('SELECT id,status FROM school_records WHERE id=? AND module_key=?',(record_id,key)).fetchone()
        if not old: abort(404)
        old_status=old['status']
        db().execute('UPDATE school_records SET title=?,payload_json=?,student_id=?,class_name=?,event_date=?,amount_cedis=?,status=?,updated_by=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND module_key=?',
          (title,json.dumps(payload,ensure_ascii=False),student_id,class_name,event_date,amount,status,current_user()['id'],record_id,key))
        audit('update',key,record_id,f"Updated {cfg['label']} record")
    else:
        cur=db().execute('INSERT INTO school_records(module_key,title,payload_json,student_id,class_name,event_date,amount_cedis,status,created_by,updated_by) VALUES(?,?,?,?,?,?,?,?,?,?)',
          (key,title,json.dumps(payload,ensure_ascii=False),student_id,class_name,event_date,amount,status,current_user()['id'],current_user()['id']))
        record_id=cur.lastrowid
        audit('create',key,record_id,f"Created {cfg['label']} record")
    db().commit()
    if key=='admissions': _record_admission_history(record_id,status,old_status)
    return record_id

def _module_has_class(cfg):
    return any(f[2]=='class' for f in cfg['fields'])

@app.route('/modules/<key>')
@login_required
def module_list(key):
    cfg=_module_allowed(key)
    class_id,class_name=_selected_class() if _module_has_class(cfg) else (None,'')
    _sc=class_scope(current_user()) if key in CLASS_SCOPED_KEYS else None
    if class_name and _sc is not None and class_name not in _sc: abort(403)
    rows=_module_rows(key,class_name)
    search=request.args.get('q','').strip()
    selected_record=request.args.get('record_id','').strip()
    staff_choices=[]
    if key=='staff':
        for choice in rows:
            try: choice_payload=json.loads(choice['payload_json'])
            except (ValueError,TypeError): choice_payload={}
            staff_choices.append({'id':choice['id'],'full_name':choice_payload.get('full_name',choice['title']),'staff_number':choice_payload.get('staff_number','')})
    if key=='staff':
        filtered=[]
        for row in rows:
            try: payload=json.loads(row['payload_json'])
            except (ValueError,TypeError): payload={}
            haystack=' '.join(str(payload.get(k,'')) for k in ('full_name','staff_number','position','department'))+' '+str(row['id'])
            if search and search.casefold() not in haystack.casefold(): continue
            if selected_record.isdigit() and row['id']!=int(selected_record): continue
            filtered.append(row)
        rows=filtered
    unpacked=[]
    for row in rows:
        item=dict(row)
        try: item['payload']=json.loads(item['payload_json'])
        except (ValueError,TypeError): item['payload']={}
        unpacked.append(item)
    inventory_summary=[]
    if key=='inventory':
        ledger=db().execute("SELECT id,title,payload_json,created_at FROM school_records WHERE module_key='inventory' ORDER BY COALESCE(event_date,created_at),id").fetchall()
        balances={}
        for entry in ledger:
            try: p=json.loads(entry['payload_json'])
            except (ValueError,TypeError): continue
            name=(p.get('item_code') or p.get('item_name') or entry['title']).strip().casefold()
            if not name: continue
            item=balances.setdefault(name,{'name':p.get('item_name') or entry['title'],'code':p.get('item_code',''),'unit':p.get('unit','units'),'quantity':0.0,'minimum':float(p.get('minimum_stock') or 0),'category':p.get('category',''),'negative':False})
            try: qty=float(p.get('quantity',0) or 0)
            except (ValueError,TypeError): qty=0
            movement=p.get('transaction_type')
            if movement=='Stocktake': item['quantity']=qty
            elif movement=='Stock in': item['quantity']+=qty
            elif movement in {'Stock out','Allocated','Damaged','Missing'}: item['quantity']-=qty
            if p.get('minimum_stock') not in ('',None):
                try: item['minimum']=float(p['minimum_stock'])
                except (ValueError,TypeError): pass
            item['category']=p.get('category',item['category']); item['unit']=p.get('unit') or item['unit']
        inventory_summary=sorted([dict(v,quantity=round(v['quantity'],2),low=v['quantity']<=v['minimum'],negative=v['quantity']<0) for v in balances.values()],key=lambda x:x['name'].casefold())
    class_choices=[c for c in _class_options() if _sc is None or c['name'] in _sc] if _module_has_class(cfg) else []
    return render_template('module_list.html',cfg=cfg,key=key,records=unpacked,inventory_summary=inventory_summary,search=search,selected_record=selected_record,staff_choices=staff_choices,
                           class_choices=class_choices,class_id=class_id,class_name=class_name)

@app.route('/modules/<key>/new',methods=['GET','POST'])
@login_required
def module_new(key):
    cfg=_module_allowed(key)
    fields=_field_definitions(cfg)
    if request.method=='POST':
        try:
            _save_module_record(key)
            flash(f"{cfg['label']} record saved.",'success')
            return redirect(url_for('module_list',key=key))
        except ValueError as exc:
            flash(str(exc),'error')
    return render_template('module_form.html',cfg=cfg,key=key,fields=fields,record=request.form.to_dict() if request.method=='POST' else None,record_id=None)

@app.route('/modules/admissions/<int:record_id>/convert',methods=['POST'])
@roles_required('Administrator','Headteacher','Admissions Officer','Accountant')
def admission_convert(record_id):
    conn=db(); row=conn.execute("SELECT * FROM school_records WHERE id=? AND module_key='admissions'",(record_id,)).fetchone()
    if not row: abort(404)
    try: payload=json.loads(row['payload_json'])
    except (ValueError,TypeError): payload={}
    if payload.get('application_status') not in {'Accepted','Enrolled'}:
        flash('Only accepted applicants can be enrolled. Update the application decision first.','error'); return redirect(url_for('module_list',key='admissions'))
    name=payload.get('applicant_name','').strip().split()
    if len(name)<2:
        flash('Applicant needs a first and last name before conversion.','error'); return redirect(url_for('module_edit',key='admissions',record_id=record_id))
    existing=conn.execute('SELECT id FROM students WHERE lower(first_name)=lower(?) AND lower(last_name)=lower(?) AND COALESCE(dob,\'\')=COALESCE(?,\'\') LIMIT 1',(name[0],name[-1],payload.get('date_of_birth') or None)).fetchone()
    if existing:
        flash('A matching student record already exists. Review the student directory before enrolling this applicant.','error'); return redirect(url_for('module_list',key='admissions'))
    class_row=conn.execute('SELECT id FROM classes WHERE name=? AND active=1',(payload.get('requested_class'),)).fetchone()
    if not class_row:
        flash('The requested class is no longer active. Update the application class first.','error'); return redirect(url_for('module_edit',key='admissions',record_id=record_id))
    admission_no=make_admission_no()
    cur=conn.execute('INSERT INTO students(admission_no,first_name,last_name,dob,admission_date,class_id,guardian_name,guardian_phone,status) VALUES(?,?,?,?,?,?,?,?,?)',(admission_no,name[0],' '.join(name[1:]),payload.get('date_of_birth') or None,date.today().isoformat(),class_row['id'],payload.get('guardian_name',''),payload.get('guardian_phone',''),'Active'))
    conn.execute('INSERT INTO enrolment_history(student_id,class_name,academic_year,term,status) VALUES(?,?,?,?,?)',(cur.lastrowid,payload.get('requested_class'),str(date.today().year),'Current','Active'))
    payload['application_status']='Enrolled'; payload['converted_student_id']=cur.lastrowid; payload['converted_admission_no']=admission_no
    conn.execute("UPDATE school_records SET payload_json=?,status='Enrolled',updated_by=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(json.dumps(payload,ensure_ascii=False),current_user()['id'],record_id)); conn.commit()
    audit('convert','admission',record_id,f'Created student {admission_no} from applicant')
    flash(f'Applicant enrolled successfully. Admission number: {admission_no}.','success'); return redirect(url_for('student_detail',student_id=cur.lastrowid))

@app.route('/modules/<key>/<int:record_id>/edit',methods=['GET','POST'])
@login_required
def module_edit(key,record_id):
    cfg=_module_allowed(key)
    row=db().execute('SELECT * FROM school_records WHERE id=? AND module_key=?',(record_id,key)).fetchone()
    if not row: abort(404)
    if current_user()['role'] in TEACHER_ROLES and key in CLASS_SCOPED_KEYS and row['class_name'] not in class_scope(current_user()):
        abort(403)
    if request.method=='POST':
        try:
            _save_module_record(key,record_id)
            flash(f"{cfg['label']} record updated.",'success')
            return redirect(url_for('module_list',key=key))
        except ValueError as exc:
            flash(str(exc),'error')
    try: payload=json.loads(row['payload_json'])
    except (ValueError,TypeError): payload={}
    if request.method=='POST': payload={**payload,**request.form.to_dict()}
    return render_template('module_form.html',cfg=cfg,key=key,fields=_field_definitions(cfg),record=payload,record_id=record_id)

@app.route('/modules/<key>/export.csv')
@login_required
def module_export(key):
    cfg=_module_allowed(key)
    class_id,class_name=_selected_class() if _module_has_class(cfg) else (None,'')
    _sc=class_scope(current_user()) if key in CLASS_SCOPED_KEYS else None
    if class_name and _sc is not None and class_name not in _sc: abort(403)
    rows=_module_rows(key,class_name)
    output=io.StringIO()
    writer=csv.writer(output)
    writer.writerow(['Record ID','Title','Date','Status','Student Admission No','Student Name','Details'])
    for r in rows:
        writer.writerow([r['id'],_csv_safe(r['title']),r['event_date'] or '',_csv_safe(r['status'] or ''),r['admission_no'] or '',_csv_safe((r['first_name'] or '')+' '+(r['last_name'] or '')),_csv_safe(r['payload_json'])])
    response=make_response('\ufeff'+output.getvalue())
    response.headers['Content-Type']='text/csv; charset=utf-8'
    response.headers['Content-Disposition']=f'attachment; filename="{key}-records.csv"'
    audit('export',key,None,f"Exported {cfg['label']} CSV")
    return response

# ======================================================================================================
# Version 3 additions: staff leave and payroll, fee structures / arrears / refunds / cashbook,
# academic terms, configurable grading and transcripts, library overdue, absence alerts,
# printable timetable, admission letters and approval history, and backup restore.
# ======================================================================================================
ANNUAL_LEAVE_DAYS = float(os.environ.get('LEAVE_ANNUAL_DAYS', '15'))          # confirm against school/GES policy
SSNIT_EMPLOYEE_RATE = float(os.environ.get('SSNIT_EMPLOYEE_RATE', '5.5'))      # percent of basic salary
SSNIT_EMPLOYER_RATE = float(os.environ.get('SSNIT_EMPLOYER_RATE', '13'))       # percent of basic salary
LIBRARY_FINE_PER_DAY = float(os.environ.get('LIBRARY_FINE_PER_DAY', '0.50'))   # GHS per overdue day
DEFAULT_GRADE_SCALE = [(80.0,'A','Excellent'),(70.0,'B','Very good'),(60.0,'C','Good'),(50.0,'D','Satisfactory'),(40.0,'E','Pass'),(0.0,'F','Fail')]
FINANCE_VIEW_ROLES = ('Administrator','Accountant','Proprietor')
LEADERSHIP_ROLES = ('Administrator','Proprietor','Accountant','Headteacher')

MODULES['leave'] = {'label':'Staff Leave','roles':{'Administrator','Headteacher'},
  'description':'Leave requests and decisions. Working days are counted Monday to Friday. The yearly annual-leave entitlement is set by LEAVE_ANNUAL_DAYS (default 15); confirm it against the school policy.',
  'fields':[('staff_name','Staff member','text',True),('leave_type','Leave type','select:Annual|Sick|Maternity|Paternity|Compassionate|Study|Unpaid',True),
  ('start_date','First day of leave','date',True),('end_date','Last day of leave','date',True),('leave_status','Decision','select:Pending|Approved|Rejected|Cancelled',True),('notes','Reason or notes','textarea',False)]}
MODULES['payroll'] = {'label':'Payroll','roles':{'Administrator','Proprietor','Accountant'},
  'description':'Monthly pay records. The employee SSNIT contribution is worked out from basic salary at the rate set by SSNIT_EMPLOYEE_RATE (default 5.5%). PAYE is worked out automatically from the Ghana Revenue Authority monthly bands for the pay month (leave the PAYE box blank), or type a figure to use your own. Confirm rates with GRA and SSNIT before paying staff.',
  'fields':[('staff_name','Staff member','text',True),('pay_month','Pay month (YYYY-MM)','text',True),('basic_salary','Basic salary (GHS)','number',True),('allowances','Allowances (GHS)','number',False),
  ('income_tax','Income tax / PAYE (GHS) — leave blank to work it out from the GRA bands','number',False),('other_deductions','Other deductions (GHS)','number',False),('payroll_status','Status','select:Draft|Approved|Paid',True),('notes','Notes','textarea',False)]}
MODULES['fee-structure'] = {'label':'Fee Structures','roles':{'Administrator','Proprietor','Accountant'},
  'description':'Set the fee items for each class, term and year, and who pays each one: all pupils, new admissions only or continuing pupils only. Use "New admission fees" to set the fees for newly admitted pupils in every class at once, and "Generate invoices" to bill each pupil.',
  'fields':[('class_name','Class','class',True),('academic_year','Academic year','text',True),('term','Term','select:Term 1|Term 2|Term 3',True),('item_name','Fee item (for example Tuition)','text',True),('amount_cedis','Amount (GHS)','number',True),('payer','Who pays','select:All pupils|New admissions only|Continuing pupils only',False),('due_date','Due date','date',False)]}
MODULES['scholarships'] = {'label':'Scholarships & Discounts','roles':{'Administrator','Proprietor','Headteacher','Accountant'},
  'description':'Discounts applied automatically when invoices are generated for the student.',
  'fields':[('student_id','Student','student',True),('academic_year','Academic year','text',True),('term','Applies to','select:All terms|Term 1|Term 2|Term 3',True),('discount_type','Discount type','select:Percentage|Fixed amount',True),
  ('discount_value','Discount value (% or GHS)','number',True),('reason','Reason','text',True),('scholarship_status','Status','select:Active|Ended',True)]}
MODULES['refunds'] = {'label':'Refunds','roles':{'Administrator','Proprietor','Accountant'},
  'description':'Refunds of fees paid. A refund cannot be more than the student has paid. Paid refunds appear in the cashbook as money out.',
  'fields':[('student_id','Student','student',True),('amount_cedis','Refund amount (GHS)','number',True),('event_date','Refund date','date',True),('refund_reason','Reason','text',True),
  ('refund_method','Method','select:Cash|Bank transfer|MTN MoMo|Telecel Cash|AT Money|Cheque',True),('refund_status','Status','select:Pending|Approved|Paid|Rejected',True)]}
MODULES['terms'] = {'label':'Academic Terms','roles':{'Administrator','Headteacher'},
  'description':'Academic years and terms. The term marked Current is used as the default on report cards.',
  'fields':[('academic_year','Academic year (for example 2026/2027)','text',True),('term','Term','select:Term 1|Term 2|Term 3',True),('start_date','Start date','date',True),('end_date','End date','date',True),('term_status','Status','select:Upcoming|Current|Closed',True),
  ('requirements','Next term requirements, shown on report sheets (one item per line)','textarea',False)]}
MODULES['conduct'] = {'label':'Conduct & Character','roles':{'Administrator','Headteacher','Class Teacher','Subject Teacher','Teacher'},'class_scoped':True,
  'description':"Each pupil's conduct and character for a term, printed on the report sheet.",
  'fields':[('student_id','Student','student',True),('class_name','Class','class',True),('academic_year','Academic year','text',True),('term','Term','select:Term 1|Term 2|Term 3',True),
  ('conduct','Conduct / character','text',True)]}
LAB_ROLES={'Administrator','Proprietor','Accountant','Headteacher','Class Teacher','Subject Teacher','Teacher'}
MODULES['lab-computers'] = {'label':'Computer Lab: Computers','roles':LAB_ROLES,
  'description':'Every computer and device in the computer laboratory: where it sits, what it is, and whether it works. Update the condition after each check or repair.',
  'fields':[('asset_tag','Asset tag / number','text',True),('computer_name','Computer name or label','text',False),('seat','Seat / station','text',False),
  ('device_type','Device type','select:Desktop|Laptop|Tablet|Printer|Projector|Network device|Other',True),('brand_model','Brand and model','text',False),
  ('specs','Specifications (processor, memory, storage)','text',False),('operating_system','Operating system','text',False),
  ('condition','Condition','select:Working|Needs attention|Faulty|Under repair|Retired',True),('date_acquired','Date acquired','date',False),
  ('event_date','Last checked or serviced','date',False),('notes','Notes (faults, repairs, software)','textarea',False)]}
MODULES['lab-sessions'] = {'label':'Computer Lab: Sessions','roles':LAB_ROLES,'class_scoped':True,
  'description':'Each class visit to the computer laboratory: when, who taught, what was covered and any problems.',
  'fields':[('class_name','Class','class',True),('event_date','Date','date',True),('start_time','Start time (HH:MM)','text',False),('end_time','End time (HH:MM)','text',False),
  ('teacher_name','Teacher','text',True),('topic','Topic / activity','text',True),('pupils_present','Pupils present','number',False),
  ('computers_used','Computers used','number',False),('issues','Problems or faults noticed','textarea',False)]}
MODULES['grading'] = {'label':'Grading Scale','roles':{'Administrator','Headteacher'},
  'description':'The grading scale used on report cards and transcripts. Add one record per grade. If none are added, the default bands are used (A 80, B 70, C 60, D 50, E 40, F below 40).',
  'fields':[('grade','Grade (for example A)','text',True),('min_percent','Lowest percentage for this grade','number',True),('remark','Remark (for example Excellent)','text',False)]}

# -- helpers ---------------------------------------------------------------------------------------------
def _num(v, default=0.0):
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default

def _payload_of(row):
    try: return json.loads(row['payload_json'])
    except (ValueError, TypeError): return {}

def _records(key, where='', args=()):
    out = []
    for r in db().execute('SELECT * FROM school_records WHERE module_key=? ' + where + ' ORDER BY id', (key,) + tuple(args)).fetchall():
        d = dict(r); d['payload'] = _payload_of(r); out.append(d)
    return out

def _working_days(start, end):
    days, d = 0.0, start
    while d <= end:
        if d.weekday() < 5: days += 1
        d += timedelta(days=1)
    return days

def _parse_date(value, default=None):
    try: return date.fromisoformat(value)
    except (TypeError, ValueError): return default

def _same_name(a, b): return str(a or '').strip().casefold() == str(b or '').strip().casefold()

def _annual_leave_used(staff_name, year, exclude_id=0):
    used = 0.0
    for r in _records('leave'):
        p = r['payload']
        if r['id'] == exclude_id or not _same_name(p.get('staff_name'), staff_name): continue
        if p.get('leave_type') == 'Annual' and p.get('leave_status') in ('Pending', 'Approved') and str(p.get('start_date', ''))[:4] == str(year):
            used += _num(p.get('days'))
    return used

def _grade_scale():
    scale = []
    for r in _records('grading'):
        p = r['payload']
        if p.get('grade'): scale.append((_num(p.get('min_percent')), str(p['grade']), str(p.get('remark', ''))))
    return sorted(scale, reverse=True) or list(DEFAULT_GRADE_SCALE)

def _grade_for(avg, scale):
    for minimum, grade, remark in scale:
        if avg >= minimum: return grade, remark
    return scale[-1][1], scale[-1][2]

def _scale_note(scale):
    custom = bool(_records('grading'))
    text = ', '.join(f"{g} {m:g}+" for m, g, _ in scale)
    return (f'Grading scale set by the school: {text}.' if custom else f'Default grade bands: {text}. Add the school-approved scale under Grading Scale before issuing official reports.')

def _current_term():
    for r in _records('terms'):
        if r['payload'].get('term_status') == 'Current': return r['payload'].get('academic_year', ''), r['payload'].get('term', '')
    return None

def _student_marks(student_id, year='', term=''):
    """Subject averages (percent) for one student, filtered by year and term."""
    subjects = {}
    for row in db().execute("SELECT payload_json FROM school_records WHERE module_key='assessments' AND student_id=? ORDER BY event_date,id", (student_id,)).fetchall():
        p = _payload_of(row)
        if year and p.get('academic_year') != year: continue
        if term and p.get('term') != term: continue
        score, maximum = _num(p.get('score')), _num(p.get('maximum_score'))
        if maximum <= 0: continue
        subjects.setdefault(p.get('subject_name', 'Unspecified subject'), []).append((score / maximum * 100, p.get('teacher_comment', '')))
    return subjects

# -- validation hook used by the generic register saver ---------------------------------------------------
def _v3_validate(key, payload, record_id):
    rid = record_id or 0
    if key == 'leave':
        start, end = _parse_date(payload['start_date']), _parse_date(payload['end_date'])
        if end < start: raise ValueError('The last day of leave must not be before the first day.')
        if (end - start).days > 366: raise ValueError('Leave cannot be longer than one year.')
        days = _working_days(start, end)
        if days <= 0: raise ValueError('The selected dates contain no working days (Monday to Friday).')
        payload['days'] = days; payload['event_date'] = payload['start_date']
        active = payload['leave_status'] in ('Pending', 'Approved')
        for r in _records('leave'):
            p = r['payload']
            if r['id'] == rid or not _same_name(p.get('staff_name'), payload['staff_name']) or p.get('leave_status') not in ('Pending', 'Approved') or not active: continue
            if start <= _parse_date(p.get('end_date'), start) and end >= _parse_date(p.get('start_date'), end):
                raise ValueError('This staff member already has leave that overlaps these dates.')
        if payload['leave_type'] == 'Annual' and active:
            used = _annual_leave_used(payload['staff_name'], start.year, rid)
            if used + days > ANNUAL_LEAVE_DAYS + 1e-9:
                raise ValueError(f'This would use {used + days:g} annual leave days in {start.year}, which is more than the entitlement of {ANNUAL_LEAVE_DAYS:g}.')
    elif key == 'payroll':
        month = payload['pay_month']
        if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month): raise ValueError('Pay month must look like 2026-11.')
        for r in _records('payroll'):
            if r['id'] != rid and _same_name(r['payload'].get('staff_name'), payload['staff_name']) and r['payload'].get('pay_month') == month:
                raise ValueError('A payroll record for this staff member and month already exists.')
        basic, allowances = _num(payload.get('basic_salary')), _num(payload.get('allowances'))
        other = _num(payload.get('other_deductions'))
        if basic <= 0: raise ValueError('Basic salary must be greater than zero.')
        gross = basic + allowances
        sf = ssnit_figures(basic, month); ssnit = sf['ssnit_employee']
        chargeable = round(gross - ssnit, 2)
        if str(payload.get('income_tax', '')).strip() == '':
            tax = paye_for(chargeable, month); payload.update(income_tax=tax, paye_auto=True, paye_bands=paye_band_label(month))
        else:
            tax = _num(payload.get('income_tax')); payload.update(paye_auto=False)
        payload['chargeable_income'] = chargeable
        deductions = round(ssnit + tax + other, 2)
        if deductions > gross: raise ValueError('Total deductions are more than gross pay.')
        payload.update(sf)
        payload.update(gross_pay=round(gross, 2), ssnit_employee=ssnit, ssnit_employer=sf['ssnit_employer'],
                       ssnit_rate=SSNIT_EMPLOYEE_RATE, total_deductions=deductions, net_pay=round(gross - deductions, 2),
                       amount_cedis=round(gross - deductions, 2), event_date=month + '-01')
    elif key == 'fee-structure':
        if _num(payload.get('amount_cedis')) <= 0: raise ValueError('The fee amount must be greater than zero.')
        for r in _records('fee-structure'):
            p = r['payload']
            if r['id'] != rid and p.get('class_name') == payload['class_name'] and p.get('academic_year') == payload['academic_year'] and p.get('term') == payload['term'] and _same_name(p.get('item_name'), payload['item_name']) and fee_payer(p) == fee_payer(payload):
                raise ValueError('This fee item already exists for that class, year, term and group of pupils.')
        payload['payer'] = fee_payer(payload)
        if payload.get('due_date'): payload['event_date'] = payload['due_date']
    elif key == 'scholarships':
        value = _num(payload.get('discount_value'))
        if value <= 0: raise ValueError('The discount must be greater than zero.')
        if payload['discount_type'] == 'Percentage' and value > 100: raise ValueError('A percentage discount cannot be more than 100.')
        payload['event_date'] = date.today().isoformat()
    elif key == 'refunds':
        amount = _num(payload.get('amount_cedis'))
        if amount <= 0: raise ValueError('The refund must be greater than zero.')
        if payload['refund_status'] in ('Approved', 'Paid'):
            sid = int(payload['student_id'])
            paid = db().execute('SELECT COALESCE(SUM(amount),0) FROM fees WHERE student_id=?', (sid,)).fetchone()[0]
            refunded = sum(_num(r['payload'].get('amount_cedis')) for r in _records('refunds') if r['id'] != rid and r['student_id'] == sid and r['payload'].get('refund_status') in ('Approved', 'Paid'))
            if amount + refunded > paid + 0.004:
                raise ValueError(f'This refund is more than the student has paid (paid GH₵ {paid:.2f}, already refunded GH₵ {refunded:.2f}).')
    elif key == 'terms':
        start, end = _parse_date(payload['start_date']), _parse_date(payload['end_date'])
        if end <= start: raise ValueError('The end date must be after the start date.')
        for r in _records('terms'):
            p = r['payload']
            if r['id'] == rid: continue
            if p.get('academic_year') == payload['academic_year'] and p.get('term') == payload['term']: raise ValueError('That term already exists for this academic year.')
            if payload['term_status'] == 'Current' and p.get('term_status') == 'Current': raise ValueError('Another term is already marked Current. Mark it Closed first.')
        payload['event_date'] = payload['start_date']
    elif key == 'grading':
        value = _num(payload.get('min_percent'), -1)
        if value < 0 or value > 100: raise ValueError('The lowest percentage must be between 0 and 100.')
        for r in _records('grading'):
            p = r['payload']
            if r['id'] == rid: continue
            if _same_name(p.get('grade'), payload['grade']): raise ValueError('That grade already exists.')
            if abs(_num(p.get('min_percent')) - value) < 1e-9: raise ValueError('Another grade already starts at that percentage.')

def _v3_title(key, p):
    return {'lab-computers': lambda: ' · '.join(x for x in (p.get('asset_tag',''), p.get('computer_name',''), p.get('device_type','')) if x),
            'lab-sessions': lambda: f"{p.get('class_name','')} · {p.get('topic','')}",
            'conduct': lambda: f"{p.get('academic_year','')} · {p.get('term','')} · {p.get('conduct','')}",
            'leave': lambda: f"{p.get('staff_name','')} · {p.get('leave_type','')} leave",
            'payroll': lambda: f"{p.get('staff_name','')} · {p.get('pay_month','')}",
            'gra-payments': lambda: f"{p.get('payment_type','')} · {p.get('pay_month','')} · GHS {_num(p.get('amount_cedis')):,.2f}",
            'ssnit-payments': lambda: f"{p.get('scheme','')} · {p.get('pay_month','')} · GHS {_num(p.get('amount_cedis')):,.2f}",
            'lesson-plans': lambda: f"{p.get('class_name','')} · {p.get('subject_name','')} · week ending {p.get('week_ending','')} · {p.get('plan_status','')}",
            'class-work': lambda: f"{p.get('work_type','')}: {p.get('title','')} · {p.get('class_name','')} {p.get('subject_name','')}",
            'fee-structure': lambda: f"{p.get('item_name','')} · {p.get('class_name','')} {p.get('term','')}" + ('' if fee_payer(p) == 'All pupils' else f" · {fee_payer(p)}"),
            'scholarships': lambda: f"Scholarship · {p.get('discount_value','')}{'%' if p.get('discount_type')=='Percentage' else ' GHS'}",
            'refunds': lambda: f"Refund · GH₵ {_num(p.get('amount_cedis')):.2f}",
            'terms': lambda: f"{p.get('academic_year','')} · {p.get('term','')}",
            'grading': lambda: f"Grade {p.get('grade','')} (from {_num(p.get('min_percent')):g}%)"}.get(key, lambda: None)()

# -- staff leave balances --------------------------------------------------------------------------------
@app.route('/staff/leave-balances')
@roles_required('Administrator','Headteacher')
def leave_balances():
    year = request.args.get('year', str(date.today().year)).strip()
    if not re.fullmatch(r'\d{4}', year): abort(400)
    names = {}
    for r in _records('staff'): names[r['payload'].get('full_name', r['title']).strip().casefold()] = r['payload'].get('full_name', r['title'])
    leave = _records('leave')
    for r in leave: names.setdefault(str(r['payload'].get('staff_name', '')).strip().casefold(), r['payload'].get('staff_name', ''))
    rows = []
    for key_, name in sorted(names.items()):
        if not key_: continue
        taken = {}; pending = 0.0
        for r in leave:
            p = r['payload']
            if not _same_name(p.get('staff_name'), name) or str(p.get('start_date', ''))[:4] != year: continue
            if p.get('leave_status') == 'Approved': taken[p.get('leave_type')] = taken.get(p.get('leave_type'), 0) + _num(p.get('days'))
            elif p.get('leave_status') == 'Pending': pending += _num(p.get('days'))
        annual = taken.get('Annual', 0.0)
        rows.append({'name': name, 'entitlement': ANNUAL_LEAVE_DAYS, 'annual': annual, 'pending': pending, 'remaining': ANNUAL_LEAVE_DAYS - annual,
                     'sick': taken.get('Sick', 0.0), 'other': sum(v for k, v in taken.items() if k not in ('Annual', 'Sick'))})
    return render_template('leave_balances.html', rows=rows, year=year)

# -- payroll ---------------------------------------------------------------------------------------------
# GRA monthly PAYE bands for resident individuals: (band width, rate %). The last band has no limit.
PAYE_BANDS_2026 = [(588.00, 0), (80.00, 5), (100.00, 10), (2900.00, 17.5), (16000.00, 25), (30332.00, 30), (None, 35)]   # from 1 Sep 2026 (Act 1178)
PAYE_BANDS_2024 = [(490.00, 0), (110.00, 5), (130.00, 10), (3166.67, 17.5), (16000.00, 25), (30520.00, 30), (None, 35)]  # 2024 to Aug 2026

def paye_bands_for(month):
    return PAYE_BANDS_2026 if (month or '') >= '2026-09' else PAYE_BANDS_2024

def paye_band_label(month):
    return 'GRA monthly bands from 1 September 2026' if (month or '') >= '2026-09' else 'GRA 2024 monthly bands'

def paye_for(chargeable, month):
    """Monthly PAYE on chargeable income (gross pay less the employee's SSNIT), band by band."""
    left, tax = max(0.0, float(chargeable)), 0.0
    for width, rate in paye_bands_for(month):
        part = left if width is None else min(left, width)
        tax += part * rate / 100; left -= part
        if left <= 0: break
    return round(tax, 2)

@app.route('/payroll/bank-advice')
@roles_required('Administrator', 'Proprietor', 'Accountant')
def bank_advice():
    """One letter per bank listing each staff member's net pay for the month, for the school's bank to pay salaries."""
    month = request.args.get('month', date.today().strftime('%Y-%m')).strip()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month): abort(400)
    staff = _records('staff')
    def bank_of(name):
        for r in staff:
            if _same_name(r['payload'].get('full_name'), name): return r['payload']
        return {}
    banks, missing = {}, []
    for r in _records('payroll'):
        p = r['payload']
        if p.get('pay_month') != month or p.get('payroll_status') not in ('Approved', 'Paid'): continue
        b = bank_of(p.get('staff_name'))
        if not b.get('account_number'): missing.append(p.get('staff_name')); continue
        banks.setdefault((b.get('bank_name') or 'Bank not named', b.get('bank_branch') or ''), []).append(
            {'name': p.get('staff_name'), 'account_name': b.get('account_name') or p.get('staff_name'), 'account_number': b.get('account_number'), 'net': _num(p.get('net_pay'))})
    letters = [{'bank': k[0], 'branch': k[1], 'rows': sorted(v, key=lambda x: x['name']), 'total': round(sum(x['net'] for x in v), 2)} for k, v in sorted(banks.items())]
    audit('view', 'bank_advice', None, f'Bank advice for {month}')
    return render_template('bank_advice.html', month=month, month_label=datetime.strptime(month + '-01', '%Y-%m-%d').strftime('%B %Y'),
                           letters=letters, missing=missing, today=date.today().strftime('%d %B %Y'))

@app.route('/payroll/summary')
@roles_required(*FINANCE_VIEW_ROLES)
def payroll_summary():
    month = request.args.get('month', date.today().strftime('%Y-%m')).strip()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month): abort(400)
    rows = [r for r in _records('payroll') if r['payload'].get('pay_month') == month]
    keys = ('basic_salary', 'allowances', 'gross_pay', 'ssnit_employee', 'income_tax', 'other_deductions', 'net_pay', 'ssnit_employer')
    totals = {k: round(sum(_num(r['payload'].get(k)) for r in rows), 2) for k in keys}
    return render_template('payroll_summary.html', rows=rows, month=month, totals=totals)

# -- SSNIT records ---------------------------------------------------------------------------------------------
# Act 766: 5.5% from the worker + 13% from the employer = 18.5% of basic salary. Of that, 13.5% goes to SSNIT (Tier 1,
# of which SSNIT passes 2.5% to the NHIA) and 5% to the Tier 2 occupational scheme (a licensed trustee). Both are due by
# the 14th of the following month. Contributions are worked out on basic salary kept within SSNIT's monthly
# minimum and maximum insurable earnings for the year.
SSNIT_TIER1_RATE, SSNIT_TIER2_RATE = 13.5, 5.0
SSNIT_INSURABLE = {2025: (539.19, 61000.00), 2026: (587.80, 69000.00)}     # monthly (minimum, maximum), from SSNIT's public notices

def ssnit_insurable(basic, month):
    """Basic salary as SSNIT counts it: raised to the minimum and capped at the maximum insurable earnings for the year."""
    year = int((month or date.today().strftime('%Y'))[:4])
    known = sorted(SSNIT_INSURABLE)
    lo, hi = SSNIT_INSURABLE[max([k for k in known if k <= year], default=known[0])]   # a new year keeps the latest limits until updated here
    return round(min(max(float(basic), lo), hi), 2)

def ssnit_figures(basic, month):
    insurable = ssnit_insurable(basic, month)
    employee = round(insurable * SSNIT_EMPLOYEE_RATE / 100, 2); employer = round(insurable * SSNIT_EMPLOYER_RATE / 100, 2)
    total = round(employee + employer, 2); tier1 = round(insurable * SSNIT_TIER1_RATE / 100, 2)
    return {'ssnit_insurable': insurable, 'ssnit_employee': employee, 'ssnit_employer': employer, 'ssnit_total': total,
            'ssnit_tier1': tier1, 'ssnit_tier2': round(total - tier1, 2)}

MODULES['ssnit-payments'] = {'label': 'SSNIT payments', 'roles': {'Administrator', 'Proprietor', 'Accountant'},
  'description': 'Each payment of staff pension contributions: Tier 1 (13.5%) to SSNIT and Tier 2 (5%) to the school\'s trustee, both due by the 14th of the following month. Keep the receipt or reference number.',
  'fields': [('pay_month', 'Contribution month (YYYY-MM)', 'text', True), ('scheme', 'Paid to', 'select:Tier 1 – SSNIT|Tier 2 – trustee', True),
             ('amount_cedis', 'Amount paid (GHS)', 'number', True), ('event_date', 'Date paid', 'date', True), ('payment_method', 'How it was paid', 'select:Bank|Mobile Money|Cheque|SSNIT portal|Other', False),
             ('reference', 'Receipt or reference number', 'text', False), ('trustee_name', 'Trustee (Tier 2)', 'text', False), ('notes', 'Notes', 'textarea', False)]}

def _ssnit_validate(key, payload):
    if key == 'staff':
        card = re.sub(r'\s+', '', payload.get('ghana_card', '')).upper()
        if card and not re.fullmatch(r'GHA-\d{9}-\d', card): raise ValueError('Enter the Ghana Card number as GHA-123456789-0.')
        payload['ghana_card'] = card
        payload['ssnit_number'] = re.sub(r'\s+', '', payload.get('ssnit_number', '')).upper()
        return
    if key != 'ssnit-payments': return
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', payload.get('pay_month', '')): raise ValueError('Enter the contribution month as YYYY-MM, for example 2026-11.')
    if _num(payload.get('amount_cedis')) <= 0: raise ValueError('The amount paid must be greater than zero.')

def _staff_ssnit_details():
    out = {}
    for r in _records('staff'):
        p = r['payload']; out[(p.get('full_name') or '').strip().casefold()] = p
    return out

@app.route('/payroll/ssnit')
@roles_required('Administrator', 'Proprietor', 'Accountant')
def ssnit_records():
    """Monthly SSNIT contribution schedule (Tier 1 and Tier 2) from approved and paid payroll, with what has been paid."""
    month = request.args.get('month', date.today().strftime('%Y-%m')).strip()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month): abort(400)
    staff = _staff_ssnit_details(); rows = []
    for r in _records('payroll'):
        p = r['payload']
        if p.get('pay_month') != month or p.get('payroll_status') not in ('Approved', 'Paid'): continue
        f = ssnit_figures(_num(p.get('basic_salary')), month)
        sp = staff.get((p.get('staff_name') or '').strip().casefold(), {})
        rows.append(dict(f, name=p.get('staff_name'), basic=_num(p.get('basic_salary')), ssnit_number=sp.get('ssnit_number', ''), ghana_card=sp.get('ghana_card', ''),
                         record_id=r['id'], stored_employee=_num(p.get('ssnit_employee'))))
    rows.sort(key=lambda x: (x['name'] or '').lower())
    keys = ('basic', 'ssnit_insurable', 'ssnit_employee', 'ssnit_employer', 'ssnit_total', 'ssnit_tier1', 'ssnit_tier2')
    totals = {k: round(sum(x[k] for x in rows), 2) for k in keys}
    paid = {'Tier 1 – SSNIT': 0.0, 'Tier 2 – trustee': 0.0}; payments = []
    for r in _records('ssnit-payments'):
        p = r['payload']
        if p.get('pay_month') == month:
            paid[p.get('scheme')] = paid.get(p.get('scheme'), 0) + _num(p.get('amount_cedis')); payments.append(r)
    y, m = int(month[:4]), int(month[5:])
    due = date(y + (m == 12), 1 if m == 12 else m + 1, 14)
    status = {}
    for scheme, owed in (('Tier 1 – SSNIT', totals['ssnit_tier1']), ('Tier 2 – trustee', totals['ssnit_tier2'])):
        got = round(paid.get(scheme, 0), 2)
        status[scheme] = {'owed': owed, 'paid': got, 'left': round(max(owed - got, 0), 2),
                          'state': 'Nothing due' if owed == 0 else ('Paid' if got >= owed - 0.01 else ('Overdue' if date.today() > due else 'Due'))}
    missing = [x['name'] for x in rows if not x['ssnit_number']]
    label = datetime.strptime(month + '-01', '%Y-%m-%d').strftime('%B %Y')
    if request.args.get('format') == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook(); ws = wb.active; ws.title = 'SSNIT ' + month
        ws.append(['KINGS GATE INTERNATIONAL SCHOOL · SSNIT contribution schedule', '', '', label]); ws.append([])
        head = ['#', 'Staff member', 'SSNIT number', 'Ghana Card', 'Basic salary', 'Insurable earnings', 'Worker 5.5%', 'Employer 13%', 'Total 18.5%', 'Tier 1 to SSNIT 13.5%', 'Tier 2 to trustee 5%']
        ws.append(head); [setattr(c, 'font', Font(bold=True)) for c in ws[3]]
        for i, x in enumerate(rows, 1):
            ws.append([i, x['name'], x['ssnit_number'], x['ghana_card'], x['basic'], x['ssnit_insurable'], x['ssnit_employee'], x['ssnit_employer'], x['ssnit_total'], x['ssnit_tier1'], x['ssnit_tier2']])
        ws.append(['', 'Total', '', '', totals['basic'], totals['ssnit_insurable'], totals['ssnit_employee'], totals['ssnit_employer'], totals['ssnit_total'], totals['ssnit_tier1'], totals['ssnit_tier2']])
        [setattr(c, 'font', Font(bold=True)) for c in ws[ws.max_row]]
        ws.append([]); ws.append(['Due by', due.strftime('%d %B %Y')])
        ws.column_dimensions['B'].width = 28; ws.column_dimensions['C'].width = 16; ws.column_dimensions['D'].width = 18
        out = io.BytesIO(); wb.save(out); out.seek(0)
        audit('export', 'ssnit', None, f'SSNIT schedule {month}')
        return send_file(out, as_attachment=True, download_name=f'ssnit-schedule-{month}.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return render_template('ssnit_records.html', month=month, label=label, rows=rows, totals=totals, status=status, payments=payments, due=due.strftime('%d %B %Y'),
                           missing=missing, today=date.today().strftime('%d %B %Y'), limits=SSNIT_INSURABLE.get(y))

@app.route('/staff/ssnit/<path:name>')
@roles_required('Administrator', 'Proprietor', 'Accountant')
def staff_ssnit_history(name):
    """One staff member's SSNIT contributions month by month, from payroll."""
    rows = []
    for r in _records('payroll'):
        p = r['payload']
        if (p.get('staff_name') or '').strip().casefold() != name.strip().casefold() or p.get('payroll_status') not in ('Approved', 'Paid'): continue
        rows.append(dict(ssnit_figures(_num(p.get('basic_salary')), p.get('pay_month')), month=p.get('pay_month'), basic=_num(p.get('basic_salary'))))
    if not rows and name.strip().casefold() not in _staff_ssnit_details(): abort(404)
    rows.sort(key=lambda x: x['month'], reverse=True)
    sp = _staff_ssnit_details().get(name.strip().casefold(), {})
    totals = {k: round(sum(x[k] for x in rows), 2) for k in ('ssnit_employee', 'ssnit_employer', 'ssnit_total', 'ssnit_tier1', 'ssnit_tier2')}
    return render_template('ssnit_history.html', name=sp.get('full_name') or name, sp=sp, rows=rows, totals=totals)

# -- GRA tax (PAYE) records --------------------------------------------------------------------------------------
# PAYE deducted in a month is filed and paid to the Ghana Revenue Authority by the 15th of the following month; the
# Employer's Annual Tax Deduction Schedule for a year is due by 30 April of the next year.
MODULES['gra-payments'] = {'label': 'GRA tax payments', 'roles': {'Administrator', 'Proprietor', 'Accountant'},
  'description': 'Each payment of staff income tax (PAYE) to the Ghana Revenue Authority, due with the monthly return by the 15th of the following month. Keep the GRA receipt or payment reference.',
  'fields': [('pay_month', 'Tax month (YYYY-MM)', 'text', True), ('payment_type', 'Payment for', 'select:PAYE|Penalty or interest|Other', True),
             ('amount_cedis', 'Amount paid (GHS)', 'number', True), ('event_date', 'Date paid', 'date', True),
             ('payment_method', 'How it was paid', 'select:Bank|Mobile Money|Cheque|GRA Taxpayers Portal|Other', False),
             ('reference', 'GRA receipt or payment reference', 'text', False), ('return_filed', 'Monthly return filed', 'select:Yes|No', False),
             ('filed_on', 'Date the return was filed', 'date', False), ('notes', 'Notes', 'textarea', False)]}

def _gra_validate(key, payload):
    if key == 'staff':
        payload['tin'] = re.sub(r'\s+', '', payload.get('tin', '')).upper()
        return
    if key != 'gra-payments': return
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', payload.get('pay_month', '')): raise ValueError('Enter the tax month as YYYY-MM, for example 2026-11.')
    if _num(payload.get('amount_cedis')) <= 0: raise ValueError('The amount paid must be greater than zero.')

def _paye_rows(month_prefix):
    """Approved and paid payroll for a month ('2026-11') or a year ('2026'), with each person's tax details."""
    staff = _staff_ssnit_details(); rows = []
    for r in _records('payroll'):
        p = r['payload']
        if not (p.get('pay_month') or '').startswith(month_prefix) or p.get('payroll_status') not in ('Approved', 'Paid'): continue
        sp = staff.get((p.get('staff_name') or '').strip().casefold(), {})
        gross = _num(p.get('gross_pay')) or (_num(p.get('basic_salary')) + _num(p.get('allowances')))
        relief = _num(p.get('ssnit_employee'))
        rows.append({'name': p.get('staff_name'), 'month': p.get('pay_month'), 'tin': sp.get('tin', ''), 'ghana_card': sp.get('ghana_card', ''),
                     'position': sp.get('position', ''), 'basic': _num(p.get('basic_salary')), 'allowances': _num(p.get('allowances')), 'gross': round(gross, 2),
                     'relief': relief, 'chargeable': _num(p.get('chargeable_income')) or round(gross - relief, 2), 'paye': _num(p.get('income_tax')),
                     'auto': bool(p.get('paye_auto')), 'record_id': r['id']})
    return rows

def _gra_payments(month_prefix):
    return [r for r in _records('gra-payments') if (r['payload'].get('pay_month') or '').startswith(month_prefix)]

PAYE_KEYS = ('basic', 'allowances', 'gross', 'relief', 'chargeable', 'paye')

@app.route('/payroll/paye')
@roles_required('Administrator', 'Proprietor', 'Accountant')
def paye_records():
    """Monthly PAYE schedule for GRA, with the due date and what has been paid."""
    month = request.args.get('month', date.today().strftime('%Y-%m')).strip()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month): abort(400)
    rows = sorted(_paye_rows(month), key=lambda x: (x['name'] or '').lower())
    totals = {k: round(sum(x[k] for x in rows), 2) for k in PAYE_KEYS}
    payments = _gra_payments(month)
    paid = round(sum(_num(r['payload'].get('amount_cedis')) for r in payments if r['payload'].get('payment_type') == 'PAYE'), 2)
    y, m = int(month[:4]), int(month[5:])
    due = date(y + (m == 12), 1 if m == 12 else m + 1, 15)
    filed = any(r['payload'].get('return_filed') == 'Yes' for r in payments)
    owed = totals['paye']
    state = 'Nothing due' if owed <= 0 else ('Paid' if paid >= owed - 0.01 else ('Overdue' if date.today() > due else 'Due'))
    missing = [x['name'] for x in rows if not x['tin'] and not x['ghana_card']]
    label = datetime.strptime(month + '-01', '%Y-%m-%d').strftime('%B %Y')
    if request.args.get('format') == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook(); ws = wb.active; ws.title = 'PAYE ' + month
        ws.append(['KINGS GATE INTERNATIONAL SCHOOL · PAYE schedule for GRA', '', '', label]); ws.append([])
        ws.append(['#', 'Staff member', 'TIN', 'Ghana Card', 'Position', 'Basic salary', 'Allowances', 'Gross pay', 'SSNIT relief (5.5%)', 'Chargeable income', 'PAYE deducted'])
        [setattr(c, 'font', Font(bold=True)) for c in ws[3]]
        for i, x in enumerate(rows, 1):
            ws.append([i, x['name'], x['tin'], x['ghana_card'], x['position'], x['basic'], x['allowances'], x['gross'], x['relief'], x['chargeable'], x['paye']])
        ws.append(['', 'Total', '', '', ''] + [totals[k] for k in PAYE_KEYS]); [setattr(c, 'font', Font(bold=True)) for c in ws[ws.max_row]]
        ws.append([]); ws.append(['Number of employees', len(rows)]); ws.append(['Due to GRA by', due.strftime('%d %B %Y')])
        ws.column_dimensions['B'].width = 28; ws.column_dimensions['C'].width = 16; ws.column_dimensions['D'].width = 18
        out = io.BytesIO(); wb.save(out); out.seek(0)
        audit('export', 'paye', None, f'PAYE schedule {month}')
        return send_file(out, as_attachment=True, download_name=f'paye-schedule-{month}.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return render_template('paye_records.html', month=month, label=label, rows=rows, totals=totals, payments=payments, paid=paid, owed=owed,
                           left=round(max(owed - paid, 0), 2), state=state, due=due.strftime('%d %B %Y'), filed=filed, missing=missing, year=str(y))

@app.route('/payroll/paye/annual')
@roles_required('Administrator', 'Proprietor', 'Accountant')
def paye_annual():
    """Employer's Annual Tax Deduction Schedule: each person's employment income and tax for the year (due by 30 April)."""
    year = request.args.get('year', str(date.today().year - (1 if date.today().month <= 4 else 0))).strip()
    if not re.fullmatch(r'\d{4}', year): abort(400)
    people = {}
    for x in _paye_rows(year + '-'):
        k = (x['name'] or '').strip().casefold()
        p = people.setdefault(k, dict(x, months=0, **{key: 0.0 for key in PAYE_KEYS}))
        p['months'] += 1
        for key in PAYE_KEYS: p[key] = round(p[key] + x[key], 2)
    rows = sorted(people.values(), key=lambda x: (x['name'] or '').lower())
    totals = {k: round(sum(x[k] for x in rows), 2) for k in PAYE_KEYS}
    by_month = {}
    for x in _paye_rows(year + '-'): by_month[x['month']] = round(by_month.get(x['month'], 0) + x['paye'], 2)
    paid_by_month = {}
    for r in _gra_payments(year + '-'):
        if r['payload'].get('payment_type') == 'PAYE':
            mo = r['payload'].get('pay_month'); paid_by_month[mo] = round(paid_by_month.get(mo, 0) + _num(r['payload'].get('amount_cedis')), 2)
    months = [{'month': f'{year}-{m:02d}', 'label': date(int(year), m, 1).strftime('%B'), 'deducted': by_month.get(f'{year}-{m:02d}', 0), 'paid': paid_by_month.get(f'{year}-{m:02d}', 0)} for m in range(1, 13)]
    if request.args.get('format') == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook(); ws = wb.active; ws.title = f'Annual {year}'
        ws.append([f"KINGS GATE INTERNATIONAL SCHOOL · Employer's Annual Tax Deduction Schedule {year}"]); ws.append([])
        ws.append(['#', 'Staff member', 'TIN', 'Ghana Card', 'Months paid', 'Basic salary', 'Allowances', 'Total employment income', 'SSNIT relief', 'Chargeable income', 'Tax deducted'])
        [setattr(c, 'font', Font(bold=True)) for c in ws[3]]
        for i, x in enumerate(rows, 1): ws.append([i, x['name'], x['tin'], x['ghana_card'], x['months']] + [x[k] for k in PAYE_KEYS])
        ws.append(['', 'Total', '', '', ''] + [totals[k] for k in PAYE_KEYS]); [setattr(c, 'font', Font(bold=True)) for c in ws[ws.max_row]]
        ws2 = wb.create_sheet('By month'); ws2.append(['Month', 'PAYE deducted', 'Paid to GRA'])
        for mo in months: ws2.append([mo['label'], mo['deducted'], mo['paid']])
        ws.column_dimensions['B'].width = 28
        out = io.BytesIO(); wb.save(out); out.seek(0)
        audit('export', 'paye', None, f'Annual tax deduction schedule {year}')
        return send_file(out, as_attachment=True, download_name=f'annual-tax-deduction-schedule-{year}.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return render_template('paye_annual.html', year=year, rows=rows, totals=totals, months=months, due=f'30 April {int(year) + 1}')

@app.route('/staff/tax/<path:name>')
@roles_required('Administrator', 'Proprietor', 'Accountant')
def staff_tax_history(name):
    rows = sorted([x for x in _paye_rows('') if (x['name'] or '').strip().casefold() == name.strip().casefold()], key=lambda x: x['month'], reverse=True)
    sp = _staff_ssnit_details().get(name.strip().casefold(), {})
    if not rows and not sp: abort(404)
    totals = {k: round(sum(x[k] for x in rows), 2) for k in PAYE_KEYS}
    return render_template('staff_tax_history.html', name=sp.get('full_name') or name, sp=sp, rows=rows, totals=totals)

# -- My payslips: each staff member sees only their own ------------------------------------------------------


def staff_record_for(user):
    """The Staff & HR record that belongs to this sign-in: the one naming their username, otherwise the one with their full name."""
    if not user or user['role'] in ('Parent/Guardian', 'Student'): return None
    by_name = None
    for r in _records('staff'):
        p = r['payload']
        if (p.get('username') or '').strip().casefold() == user['username'].casefold(): return r
        if by_name is None and not p.get('username') and _same_name(p.get('full_name'), user['full_name']): by_name = r
    return by_name

def _own_payroll(user):
    rec = staff_record_for(user)
    if not rec: return None, []
    name = rec['payload'].get('full_name')
    rows = [r for r in _records('payroll') if _same_name(r['payload'].get('staff_name'), name) and r['payload'].get('payroll_status') in ('Approved', 'Paid')]
    rows.sort(key=lambda r: r['payload'].get('pay_month', ''), reverse=True)
    return rec, rows

def has_own_payslips():
    u = current_user()
    try: return bool(u and u['role'] not in ('Parent/Guardian', 'Student') and staff_record_for(u))
    except Exception: return False
app.jinja_env.globals['has_own_payslips'] = has_own_payslips

@app.route('/my/payslips')
@login_required
def my_payslips():
    user = current_user()
    if user['role'] in ('Parent/Guardian', 'Student'): abort(403)
    rec, rows = _own_payroll(user)
    years = sorted({r['payload'].get('pay_month', '')[:4] for r in rows if r['payload'].get('pay_month')}, reverse=True)
    year = request.args.get('year', years[0] if years else str(date.today().year))
    shown = [r for r in rows if (r['payload'].get('pay_month') or '').startswith(year)]
    keys = ('gross_pay', 'ssnit_employee', 'income_tax', 'other_deductions', 'net_pay', 'ssnit_employer')
    totals = {k: round(sum(_num(r['payload'].get(k)) for r in shown), 2) for k in keys}
    audit('view', 'payroll', None, 'Opened My payslips')
    return render_template('my_payslips.html', rec=rec, rows=shown, years=years, year=year, totals=totals)

@app.route('/payroll/<int:record_id>/payslip')
@login_required
def payslip(record_id):
    row = db().execute("SELECT * FROM school_records WHERE id=? AND module_key='payroll'", (record_id,)).fetchone()
    if not row: abort(404)
    user = current_user()
    if user['role'] not in FINANCE_VIEW_ROLES:      # staff may open only their own approved or paid payslips
        _, own = _own_payroll(user)
        if record_id not in {r['id'] for r in own}: abort(404)
    audit('view', 'payroll', record_id, 'Opened payslip')
    p = _payload_of(row)
    return render_template('payslip.html', p=p, record=row, sp=_staff_ssnit_details().get((p.get('staff_name') or '').strip().casefold(), {}),
                           autoprint=request.args.get('print') == '1')

@app.route('/payroll/payslips')
@roles_required(*FINANCE_VIEW_ROLES)
def payslips_all():
    """Every payslip for a month, one per printed page, for the office to print and hand out."""
    month = request.args.get('month', date.today().strftime('%Y-%m')).strip()
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month): abort(400)
    drafts = request.args.get('drafts') == '1'
    rows = [r for r in _records('payroll') if r['payload'].get('pay_month') == month and (drafts or r['payload'].get('payroll_status') in ('Approved', 'Paid'))]
    rows.sort(key=lambda r: (r['payload'].get('staff_name') or '').lower())
    staff = _staff_ssnit_details()
    slips = [{'p': r['payload'], 'record': r, 'sp': staff.get((r['payload'].get('staff_name') or '').strip().casefold(), {})} for r in rows]
    skipped = sum(1 for r in _records('payroll') if r['payload'].get('pay_month') == month and r['payload'].get('payroll_status') not in ('Approved', 'Paid'))
    audit('view', 'payroll', None, f'Opened all payslips for {month}')
    return render_template('payslips_all.html', slips=slips, month=month, label=datetime.strptime(month + '-01', '%Y-%m-%d').strftime('%B %Y'),
                           drafts=drafts, skipped=0 if drafts else skipped)

# -- fee generation, arrears, cashbook -------------------------------------------------------------------
def _scholarship_discount(student_id, year, term, total):
    discount = 0.0
    for r in _records('scholarships'):
        p = r['payload']
        if r['student_id'] != student_id or p.get('scholarship_status') != 'Active' or p.get('academic_year') != year or p.get('term') not in ('All terms', term): continue
        value = _num(p.get('discount_value'))
        discount += total * value / 100 if p.get('discount_type') == 'Percentage' else value
    return round(min(discount, total), 2)

FEE_PAYERS = ('All pupils', 'New admissions only', 'Continuing pupils only')

def fee_payer(p):
    """Who a fee item is for. Items saved before this choice existed are for all pupils."""
    v = (p or {}).get('payer') or 'All pupils'
    return v if v in FEE_PAYERS else 'All pupils'

def academic_year_start(year):
    """'2026/2027' -> 2026. None when the year has no four-digit start."""
    m = re.match(r'\s*(\d{4})', year or '')
    return int(m.group(1)) if m else None

def is_new_admission(conn, student, year, term):
    """A pupil pays new-admission fees once: on the first term they are billed, if they were admitted
    for that academic year (on or after 1 May before it starts). Pupils already billed before pay continuing fees."""
    if conn.execute("SELECT 1 FROM fee_invoices WHERE student_id=? AND description LIKE 'Term fees%' AND NOT (academic_year=? AND term=?)",
                    (student['id'], year, term)).fetchone():
        return False
    start = academic_year_start(year)
    if start is None: return True
    return (student['admission_date'] or '') >= f'{start}-05-01'

def fee_items_for(items, new):
    want = ('All pupils', 'New admissions only') if new else ('All pupils', 'Continuing pupils only')
    return [i for i in items if fee_payer(i['payload']) in want]

def _class_fee_items(class_name, year, term):
    return [r for r in _records('fee-structure') if r['payload'].get('class_name') == class_name and r['payload'].get('academic_year') == year and r['payload'].get('term') == term]

@app.route('/fees/generate', methods=['GET', 'POST'])
@roles_required('Administrator','Accountant')
def fees_generate():
    conn = db(); classes = conn.execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall()
    result = None
    one = None                       # billing a single pupil (from their profile, e.g. just after admission)
    sid = request.values.get('student_id', type=int)
    if sid:
        one = conn.execute("SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?", (sid,)).fetchone()
        if not one: abort(404)
    if request.method == 'POST':
        class_name = one['class_name'] if one else request.form.get('class_name', '')
        year, term = request.form.get('academic_year', '').strip(), request.form.get('term', '')
        due = request.form.get('due_date', '').strip()
        items = _class_fee_items(class_name, year, term)
        if not class_name or not conn.execute('SELECT 1 FROM classes WHERE name=?', (class_name,)).fetchone() or not year or term not in ('Term 1', 'Term 2', 'Term 3'):
            flash('Choose a class, academic year and term.' if not one else 'This pupil needs a class, and choose the academic year and term.', 'error')
        elif not items:
            flash('No fee items are set for that class, year and term. Add them under Fee Structures or New admission fees first.', 'error')
        elif due and not _parse_date(due):
            flash('Enter a valid due date.', 'error')
        else:
            if one:
                pupils = [one] if one['status'] == 'Active' else []
            else:
                pupils = conn.execute("SELECT s.* FROM students s JOIN classes c ON c.id=s.class_id WHERE s.status='Active' AND c.name=? ORDER BY s.id", (class_name,)).fetchall()
            made = skipped = 0; new_names = []; totals = set(); nothing = 0
            for s in pupils:
                if conn.execute("SELECT 1 FROM fee_invoices WHERE student_id=? AND academic_year=? AND term=? AND description LIKE 'Term fees%'", (s['id'], year, term)).fetchone():
                    skipped += 1; continue
                new = is_new_admission(conn, s, year, term)
                mine = fee_items_for(items, new)
                if not mine: nothing += 1; continue
                total = round(sum(_num(i['payload'].get('amount_cedis')) for i in mine), 2)
                due_date = due or next((i['payload'].get('due_date') for i in mine if i['payload'].get('due_date')), '') or date.today().isoformat()
                desc = (('Term fees (new admission): ' if new else 'Term fees: ') + ', '.join(i['payload'].get('item_name', '') for i in mine))[:200]
                discount = _scholarship_discount(s['id'], year, term, total)
                inv = SCHOOL_CODE + '-INV-' + datetime.now().strftime('%Y%m%d') + '-' + secrets.token_hex(3).upper()
                conn.execute('INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date,created_by,new_admission) VALUES(?,?,?,?,?,?,?,?,?,?)',
                             (inv, s['id'], year, term, desc, total, discount, due_date, current_user()['id'], 1 if new else 0))
                made += 1; totals.add(total)
                if new: new_names.append(f"{s['first_name']} {s['last_name']}")
            conn.commit(); audit('generate', 'invoice', None, f'{class_name} {year} {term}: {made} created ({len(new_names)} new admissions), {skipped} skipped')
            result = {'made': made, 'skipped': skipped, 'class_name': class_name, 'new_names': new_names, 'nothing': nothing}
            if one and made:
                flash(f"Invoice created for {one['first_name']} {one['last_name']} at {'new-admission' if new_names else 'continuing'} fees: GH₵{min(totals):,.2f} before discounts.", 'success')
                return redirect(url_for('student_detail', student_id=one['id']))
            if one and skipped:
                flash(f"{one['first_name']} {one['last_name']} already has term fees for {year} {term}.", 'error')
            elif one and not one['status'] == 'Active':
                flash('Only active pupils are billed.', 'error')
            elif one:
                flash('None of the fee items for that class, year and term apply to this pupil.', 'error')
            else:
                each = (f"GH₵{min(totals):,.2f} each" if len(totals) == 1 else f"GH₵{min(totals):,.2f} to GH₵{max(totals):,.2f}") if totals else ''
                flash(f"{made} invoice(s) created for {class_name}{' (' + each + ' before discounts)' if each else ''}, {len(new_names)} of them at new-admission fees. "
                      f"{skipped} pupil(s) already had term fees and were skipped." + (f" {nothing} pupil(s) had no fee items that apply to them." if nothing else ''), 'success')
    return render_template('fees_generate.html', classes=classes, result=result, form=request.values, one=one)

@app.route('/fees/admission-fees', methods=['GET', 'POST'])
@roles_required('Administrator','Accountant','Proprietor')
def admission_fees():
    """New admission fees for every class on one page: what a newly admitted pupil pays compared with a continuing pupil,
    and a form to add a new-admission fee item to many classes at once."""
    conn = db()
    classes = conn.execute('SELECT id,name FROM classes WHERE active=1 ORDER BY id').fetchall()
    year = (request.values.get('academic_year') or '').strip()
    term = request.values.get('term') or 'Term 1'
    if term not in ('Term 1', 'Term 2', 'Term 3'): term = 'Term 1'
    if not year:
        years = sorted({r['payload'].get('academic_year', '') for r in _records('fee-structure')} - {''})
        today = date.today(); y0 = today.year if today.month >= 8 else today.year - 1
        year = years[-1] if years else f'{y0}/{y0 + 1}'
    if request.method == 'POST':
        item = ' '.join(request.form.get('item_name', '').split())[:120]
        payer = request.form.get('payer') if request.form.get('payer') in FEE_PAYERS else 'New admissions only'
        due = request.form.get('due_date', '').strip()
        same = request.form.get('amount_all', '').strip()
        if not item: flash('Enter the name of the fee item, for example Admission fee or Uniform.', 'error')
        elif due and not _parse_date(due): flash('Enter a valid due date.', 'error')
        else:
            added = []; replaced = []; bad = []
            for c in classes:
                raw = request.form.get(f'amount_{c["id"]}', '').strip() or same
                if not raw: continue
                try: amt = round(float(raw.replace(',', '')), 2)
                except ValueError: bad.append(c['name']); continue
                if amt <= 0: bad.append(c['name']); continue
                payload = {'class_name': c['name'], 'academic_year': year, 'term': term, 'item_name': item, 'amount_cedis': amt, 'payer': payer}
                if due: payload['due_date'] = payload['event_date'] = due
                title = f"{item} · {c['name']} {term}" + ('' if payer == 'All pupils' else f' · {payer}')
                existing = next((r for r in _class_fee_items(c['name'], year, term) if _same_name(r['payload'].get('item_name'), item) and fee_payer(r['payload']) == payer), None)
                if existing:
                    p = dict(existing['payload']); p.update({k: v for k, v in payload.items() if k != 'item_name'})   # keep the item's original spelling
                    title = f"{p.get('item_name', item)} · {c['name']} {term}" + ('' if payer == 'All pupils' else f' · {payer}')
                    conn.execute('UPDATE school_records SET payload_json=?,title=?,event_date=?,amount_cedis=?,updated_by=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',
                                 (json.dumps(p, ensure_ascii=False), title, p.get('event_date') or None, amt, current_user()['id'], existing['id']))
                    replaced.append(c['name'])
                else:
                    conn.execute("INSERT INTO school_records(module_key,title,payload_json,class_name,event_date,amount_cedis,created_by,updated_by) VALUES('fee-structure',?,?,?,?,?,?,?)",
                                 (title, json.dumps(payload, ensure_ascii=False), c['name'], due or None, amt, current_user()['id'], current_user()['id']))
                    added.append(c['name'])
            conn.commit()
            if added or replaced:
                audit('create', 'fee-structure', None, f"{item} ({payer}) {year} {term}: added for {', '.join(added) or 'none'}; updated for {', '.join(replaced) or 'none'}")
                flash(f"{item} saved for {len(added) + len(replaced)} class(es)" + (f" ({len(replaced)} updated)" if replaced else '') + '.', 'success')
            elif not bad:
                flash('Enter an amount for at least one class, or one amount for every class.', 'error')
            if bad: flash('Not saved for ' + ', '.join(bad) + ': the amount must be a number greater than zero.', 'error')
            return redirect(url_for('admission_fees', academic_year=year, term=term))
    rows = []
    for c in classes:
        items = _class_fee_items(c['name'], year, term)
        new_items = fee_items_for(items, True); old_items = fee_items_for(items, False)
        rows.append({'id': c['id'], 'name': c['name'],
                     'new_items': [i for i in items if fee_payer(i['payload']) == 'New admissions only'],
                     'new_total': round(sum(_num(i['payload'].get('amount_cedis')) for i in new_items), 2),
                     'old_total': round(sum(_num(i['payload'].get('amount_cedis')) for i in old_items), 2),
                     'has_items': bool(items)})
    return render_template('admission_fees.html', rows=rows, year=year, term=term, payers=FEE_PAYERS)

def _arrears_data(class_name='', year='', term='', only_owing=True):
    conn = db(); today = date.today().isoformat()
    sql = "SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name,s.guardian_name,s.guardian_phone FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'"
    args = []
    if class_name: sql += ' AND c.name=?'; args.append(class_name)
    students = conn.execute(sql + ' ORDER BY c.id,s.last_name,s.first_name', args).fetchall()
    refunds = {}
    for r in _records('refunds'):
        if r['payload'].get('refund_status') in ('Approved', 'Paid'): refunds[r['student_id']] = refunds.get(r['student_id'], 0) + _num(r['payload'].get('amount_cedis'))
    inv_sql = '''SELECT i.*,COALESCE((SELECT SUM(f.amount) FROM fees f WHERE f.student_id=i.student_id AND f.purpose=i.invoice_no),0) paid FROM fee_invoices i WHERE 1=1'''
    inv_args = []
    if year: inv_sql += ' AND i.academic_year=?'; inv_args.append(year)
    if term: inv_sql += ' AND i.term=?'; inv_args.append(term)
    by_student = {}
    for i in conn.execute(inv_sql, inv_args).fetchall(): by_student.setdefault(i['student_id'], []).append(i)
    rows = []
    for s in students:
        invs = by_student.get(s['id'], [])
        if not invs: continue
        billed = sum(float(i['amount']) for i in invs); discount = sum(float(i['discount']) for i in invs); paid = sum(float(i['paid']) for i in invs)
        balance = sum(max(0.0, float(i['amount']) - float(i['discount']) - float(i['paid'])) for i in invs)
        overdue = sum(max(0.0, float(i['amount']) - float(i['discount']) - float(i['paid'])) for i in invs if i['due_date'] < today)
        if only_owing and balance <= 0.004: continue
        rows.append({'student': s, 'billed': round(billed, 2), 'discount': round(discount, 2), 'paid': round(paid, 2), 'balance': round(balance, 2), 'overdue': round(overdue, 2), 'refunded': round(refunds.get(s['id'], 0), 2), 'invoices': len(invs)})
    totals = {k: round(sum(r[k] for r in rows), 2) for k in ('billed', 'discount', 'paid', 'balance', 'overdue', 'refunded')}
    return rows, totals

def _arrears_args():
    class_name, year, term = request.args.get('class_name', '').strip(), request.args.get('academic_year', '').strip(), request.args.get('term', '').strip()
    if term and term not in ('Term 1', 'Term 2', 'Term 3'): abort(400)
    return class_name, year, term, request.args.get('show', 'owing') != 'all'

@app.route('/fees/arrears')
@roles_required('Administrator','Accountant','Proprietor','Headteacher')
def fees_arrears():
    class_name, year, term, only_owing = _arrears_args()
    rows, totals = _arrears_data(class_name, year, term, only_owing)
    return render_template('arrears.html', rows=rows, totals=totals, class_name=class_name, year=year, term=term, only_owing=only_owing,
                           classes=db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall())

@app.route('/fees/arrears.csv')
@roles_required('Administrator','Accountant','Proprietor','Headteacher')
def fees_arrears_csv():
    class_name, year, term, only_owing = _arrears_args()
    rows, totals = _arrears_data(class_name, year, term, only_owing)
    out = io.StringIO(); w = csv.writer(out)
    w.writerow(['Admission number', 'Student', 'Class', 'Guardian', 'Guardian phone', 'Billed', 'Discount', 'Paid', 'Outstanding', 'Overdue', 'Refunded'])
    for r in rows:
        s = r['student']
        w.writerow([_csv_safe(x) for x in [s['admission_no'], f"{s['first_name']} {s['last_name']}", s['class_name'] or '', s['guardian_name'] or '', s['guardian_phone'] or '']] + [f"{r[k]:.2f}" for k in ('billed', 'discount', 'paid', 'balance', 'overdue', 'refunded')])
    w.writerow(['Total', '', '', '', ''] + [f"{totals[k]:.2f}" for k in ('billed', 'discount', 'paid', 'balance', 'overdue', 'refunded')])
    audit('export', 'arrears', None, 'Exported fee arrears CSV')
    resp = make_response(out.getvalue()); resp.headers['Content-Type'] = 'text/csv; charset=utf-8'
    resp.headers['Content-Disposition'] = f'attachment; filename=fee_arrears_{date.today().isoformat()}.csv'
    return resp

def _csv_safe(v):
    v = str(v)
    return "'" + v if v[:1] in ('=', '+', '-', '@', '\t', '\r') else v

@app.route('/fees/cashbook')
@roles_required(*FINANCE_VIEW_ROLES)
def cashbook():
    today = date.today()
    start = request.args.get('start_date', today.replace(day=1).isoformat()).strip(); end = request.args.get('end_date', today.isoformat()).strip()
    if not _parse_date(start) or not _parse_date(end) or start > end: abort(400)
    entries = []
    for f in db().execute('SELECT f.*,s.first_name,s.last_name FROM fees f JOIN students s ON s.id=f.student_id').fetchall():
        entries.append((f['payment_date'], 'Fee receipt', f"{f['receipt_no']} · {f['first_name']} {f['last_name']} · {f['purpose']}", float(f['amount']), 0.0))
    for r in _records('finance'):
        p = r['payload']; amt = _num(p.get('amount_cedis'))
        entries.append((r['event_date'] or '', p.get('transaction_type', ''), f"{p.get('category','')} · {p.get('description','')}", amt if p.get('transaction_type') == 'Income' else 0.0, amt if p.get('transaction_type') == 'Expenditure' else 0.0))
    names = {s['id']: f"{s['first_name']} {s['last_name']}" for s in db().execute('SELECT id,first_name,last_name FROM students').fetchall()}
    for r in _records('refunds'):
        if r['payload'].get('refund_status') == 'Paid':
            entries.append((r['event_date'] or '', 'Refund', f"Refund to {names.get(r['student_id'], 'student')} · {r['payload'].get('refund_reason','')}", 0.0, _num(r['payload'].get('amount_cedis'))))
    entries.sort(key=lambda e: e[0])
    opening = round(sum(e[3] - e[4] for e in entries if e[0] < start), 2)
    balance, rows = opening, []
    for e in entries:
        if start <= e[0] <= end:
            balance = round(balance + e[3] - e[4], 2); rows.append({'date': e[0], 'kind': e[1], 'text': e[2], 'money_in': e[3], 'money_out': e[4], 'balance': balance})
    totals = {'in': round(sum(r['money_in'] for r in rows), 2), 'out': round(sum(r['money_out'] for r in rows), 2)}
    return render_template('cashbook.html', rows=rows, opening=opening, closing=balance, totals=totals, start=start, end=end)

# -- computer laboratory overview --------------------------------------------------------------------------
@app.route('/computer-lab')
@roles_required(*sorted(LAB_ROLES))
def computer_lab():
    devices=_records('lab-computers')
    conditions=['Working','Needs attention','Faulty','Under repair','Retired']
    counts={c:0 for c in conditions}
    for d in devices: counts[d['payload'].get('condition','Working')]=counts.get(d['payload'].get('condition','Working'),0)+1
    in_use=len(devices)-counts.get('Retired',0)
    attention=[d for d in devices if d['payload'].get('condition') in ('Needs attention','Faulty','Under repair')]
    sc=class_scope(current_user())
    sessions=[r for r in _records('lab-sessions') if sc is None or r['payload'].get('class_name') in sc]
    sessions.sort(key=lambda r:(r['payload'].get('event_date',''),r['payload'].get('start_time','')),reverse=True)
    month=date.today().strftime('%Y-%m')
    this_month=[r for r in sessions if (r['payload'].get('event_date') or '').startswith(month)]
    pupils=int(sum(_num(r['payload'].get('pupils_present')) for r in this_month))
    by_class={}
    for r in this_month: by_class[r['payload'].get('class_name','')]=by_class.get(r['payload'].get('class_name',''),0)+1
    return render_template('computer_lab.html',counts=counts,conditions=conditions,total=len(devices),in_use=in_use,attention=attention,
                           recent=sessions[:8],sessions_month=len(this_month),pupils_month=pupils,by_class=sorted(by_class.items()),month_label=date.today().strftime('%B %Y'))

# -- end-of-year promotion ----------------------------------------------------------------------------------
def class_rank(name):
    """Position of a class in the school's order, so each class knows the one above it. None if unknown."""
    n = (name or '').strip().lower()
    m = re.match(r'(creche|nursery|kindergarten|kg|basic|primary|class|jhs|j\.h\.s)\s*(\d*)', n)
    if not m: return None
    kind, num = m.group(1), int(m.group(2) or 1)
    if kind == 'creche': return 0
    if kind == 'nursery': return 1 + num * 0.1
    if kind in ('kindergarten', 'kg'): return 3 + num
    if kind in ('basic', 'primary', 'class'): return 10 + num
    return 16 + num                                    # JHS 1-3 = Basic 7-9

def default_next_classes(classes):
    """{class_id: next class_id, or 'graduate' for the top class, or None when unknown}."""
    ranked = [(class_rank(c['name']), c['id']) for c in classes if class_rank(c['name']) is not None]
    out = {}
    for c in classes:
        r = class_rank(c['name'])
        if r is None: out[c['id']] = None; continue
        higher = sorted((rr, cid) for rr, cid in ranked if rr > r)
        out[c['id']] = higher[0][1] if higher else 'graduate'
    return out

def _snapshot_database(label):
    """Copy the whole database before a big change, next to the daily backups."""
    folder = backup_dir(); os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, f"before_{label}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
    src = sqlite3.connect(DB_PATH, timeout=30)
    try:
        dst = sqlite3.connect(target)
        try: src.backup(dst)
        finally: dst.close()
        os.chmod(target, 0o600)
    finally: src.close()
    return target

@app.route('/students/promotion', methods=['GET', 'POST'])
@roles_required('Administrator', 'Headteacher')
def promotion():
    conn = db()
    classes = conn.execute('SELECT id,name FROM classes WHERE active=1').fetchall()
    classes = sorted(classes, key=lambda c: (class_rank(c['name']) if class_rank(c['name']) is not None else 99, c['name']))
    pupils = conn.execute("SELECT s.id,s.admission_no,s.first_name,s.last_name,s.class_id FROM students s WHERE s.status='Active' AND s.class_id IS NOT NULL ORDER BY s.last_name,s.first_name").fetchall()
    by_class = {}
    for p in pupils: by_class.setdefault(p['class_id'], []).append(p)
    defaults = default_next_classes(classes)
    last = conn.execute('SELECT * FROM promotions WHERE undone=0 ORDER BY id DESC LIMIT 1').fetchone()
    cur = _current_term()
    year_label = request.form.get('academic_year') or (cur[0] if cur else f'{date.today().year}/{date.today().year + 1}')
    if request.method == 'POST' and request.form.get('action') == 'undo':
        if not last: flash('There is no promotion to undo.', 'error'); return redirect(url_for('promotion'))
        changes = json.loads(last['changes_json']); restored = skipped = 0
        for sid, old_cls, old_status, new_cls, new_status in changes:
            now = conn.execute('SELECT class_id,status FROM students WHERE id=?', (sid,)).fetchone()
            if not now or now['class_id'] != new_cls or now['status'] != new_status: skipped += 1; continue   # changed since: leave it
            conn.execute('UPDATE students SET class_id=?,status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?', (old_cls, old_status, sid)); restored += 1
        conn.execute('UPDATE promotions SET undone=1 WHERE id=?', (last['id'],)); conn.commit()
        audit('undo', 'promotion', last['id'], f'Undid promotion: {restored} pupil(s) restored, {skipped} left as they are')
        flash(f'Promotion undone: {restored} pupil{"" if restored == 1 else "s"} back in their previous class.' + (f' {skipped} had been changed since and were left as they are.' if skipped else ''), 'success')
        return redirect(url_for('promotion'))
    if request.method == 'POST':
        if request.form.get('confirm', '').strip().upper() != 'PROMOTE':
            flash('Type PROMOTE in the box to confirm.', 'error')
        else:
            plan = {}
            valid_ids = {c['id'] for c in classes}
            for c in classes:
                v = request.form.get(f'next_{c["id"]}', '')
                plan[c['id']] = 'graduate' if v == 'graduate' else 'stay' if v in ('', 'stay') else int(v) if v.isdigit() and int(v) in valid_ids else 'stay'
            snapshot = _snapshot_database('promotion')
            changes = []; moved = graduated = repeating = 0
            for c in classes:
                target = plan[c['id']]
                for p in by_class.get(c['id'], []):
                    if request.form.get(f'stay_{p["id"]}') or target == 'stay': repeating += 1; continue
                    if target == 'graduate':
                        conn.execute("UPDATE students SET status='Graduated',updated_at=CURRENT_TIMESTAMP WHERE id=?", (p['id'],))
                        changes.append([p['id'], c['id'], 'Active', c['id'], 'Graduated']); graduated += 1
                        conn.execute('INSERT INTO enrolment_history(student_id,class_name,academic_year,term,status) VALUES(?,?,?,?,?)', (p['id'], c['name'], year_label, 'Promotion', 'Graduated'))
                    else:
                        conn.execute('UPDATE students SET class_id=?,updated_at=CURRENT_TIMESTAMP WHERE id=?', (target, p['id']))
                        changes.append([p['id'], c['id'], 'Active', target, 'Active']); moved += 1
                        conn.execute('INSERT INTO enrolment_history(student_id,class_name,academic_year,term,status) VALUES(?,?,?,?,?)', (p['id'], next(x['name'] for x in classes if x['id'] == target), year_label, 'Promotion', 'Active'))
            conn.execute('INSERT INTO promotions(created_by,academic_year,changes_json,snapshot) VALUES(?,?,?,?)', (current_user()['id'], year_label, json.dumps(changes), os.path.basename(snapshot)))
            conn.commit()
            audit('promote', 'students', None, f'Promotion for {year_label}: {moved} moved up, {graduated} graduated, {repeating} repeating')
            flash(f'Promotion done for {year_label}: {moved} pupil{"" if moved == 1 else "s"} moved up, {graduated} graduated, {repeating} repeating. A backup was saved first, and this can be undone below.', 'success')
            return redirect(url_for('promotion'))
    return render_template('promotion.html', classes=classes, by_class=by_class, defaults=defaults, last=last, year_label=year_label,
                           last_summary=(json.loads(last['changes_json']) if last else None), form=request.form if request.method == 'POST' else None)

# -- statements of account and write-offs -------------------------------------------------------------------
WRITE_OFF_ROLES = ('Administrator', 'Proprietor', 'Accountant')

def _can_view_statement(student_id):
    u = current_user()
    if not u: return False
    if u['role'] in ('Administrator', 'Accountant', 'Proprietor', 'Headteacher'): return True
    if u['role'] == 'Parent/Guardian':
        return db().execute('SELECT 1 FROM parent_children WHERE user_id=? AND student_id=?', (u['id'], student_id)).fetchone() is not None
    if u['role'] == 'Student': return u['student_id'] == student_id
    return False

def statement_lines(student_id):
    """Every money movement for one pupil in date order with a running balance (positive = owes the school)."""
    conn = db(); lines = []
    invoices = conn.execute('SELECT * FROM fee_invoices WHERE student_id=?', (student_id,)).fetchall()
    writeoffs = {}
    for w in conn.execute('SELECT * FROM fee_adjustments WHERE student_id=? ORDER BY created_at,id', (student_id,)).fetchall():
        writeoffs.setdefault(w['invoice_no'], []).append(w)
    for i in invoices:
        day = (i['created_at'] or i['due_date'] or '')[:10]
        lines.append({'date': day, 'kind': 'Bill', 'ref': i['invoice_no'], 'text': f"{i['description']} · {i['academic_year']} {i['term']} (due {i['due_date']})", 'debit': float(i['amount']), 'credit': 0.0})
        wo_total = sum(float(w['amount']) for w in writeoffs.get(i['invoice_no'], []))
        plain_discount = round(float(i['discount']) - wo_total, 2)
        if plain_discount > 0.004:
            lines.append({'date': day, 'kind': 'Discount', 'ref': i['invoice_no'], 'text': 'Discount or scholarship', 'debit': 0.0, 'credit': plain_discount})
        for w in writeoffs.get(i['invoice_no'], []):
            lines.append({'date': (w['created_at'] or '')[:10], 'kind': 'Write-off', 'ref': i['invoice_no'], 'text': f"Written off: {w['reason']}", 'debit': 0.0, 'credit': float(w['amount'])})
    for f in conn.execute('SELECT * FROM fees WHERE student_id=?', (student_id,)).fetchall():
        lines.append({'date': f['payment_date'], 'kind': 'Payment', 'ref': f['receipt_no'], 'text': f"{f['payment_method']} · {f['purpose']}", 'debit': 0.0, 'credit': float(f['amount'])})
    for r in _records('refunds', 'AND student_id=?', (student_id,)):
        if r['payload'].get('refund_status') == 'Paid':
            lines.append({'date': r['payload'].get('event_date') or r['event_date'] or '', 'kind': 'Refund', 'ref': f"RF-{r['id']}", 'text': f"Refund · {r['payload'].get('refund_reason', '')}", 'debit': _num(r['payload'].get('amount_cedis')), 'credit': 0.0})
    order = {'Bill': 0, 'Discount': 1, 'Write-off': 2, 'Refund': 3, 'Payment': 4}
    lines.sort(key=lambda l: (l['date'] or '', order[l['kind']]))
    bal = 0.0
    for l in lines:
        bal = round(bal + l['debit'] - l['credit'], 2); l['balance'] = bal
    return lines, bal

@app.route('/students/<int:student_id>/statement')
@login_required
def student_statement(student_id):
    if not _can_view_statement(student_id): abort(403)
    s = db().execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?', (student_id,)).fetchone()
    if not s: abort(404)
    lines, balance = statement_lines(student_id)
    open_invoices = [i for i in _open_invoices(db(), student_id) if i['balance'] > 0.004] if current_user()['role'] in WRITE_OFF_ROLES else []
    return render_template('statement.html', s=s, lines=lines, balance=balance, open_invoices=open_invoices, printed=date.today().strftime('%d %B %Y'),
                           totals={'debit': round(sum(l['debit'] for l in lines), 2), 'credit': round(sum(l['credit'] for l in lines), 2)})

@app.route('/invoices/<invoice_no>/write-off', methods=['POST'])
@roles_required(*WRITE_OFF_ROLES)
def invoice_write_off(invoice_no):
    conn = db(); inv = conn.execute('SELECT * FROM fee_invoices WHERE invoice_no=?', (invoice_no,)).fetchone()
    if not inv: abort(404)
    back = redirect(url_for('student_statement', student_id=inv['student_id']))
    reason = request.form.get('reason', '').strip()
    try: amount = round(float(request.form.get('amount', '')), 2)
    except ValueError: amount = 0
    outstanding = next((i['balance'] for i in _open_invoices(conn, inv['student_id']) if i['invoice_no'] == invoice_no), 0)
    if amount <= 0: flash('Enter the amount to write off.', 'error'); return back
    if amount > outstanding + 0.004: flash(f'You can write off at most GH₵ {outstanding:,.2f}, the amount still owed on this bill.', 'error'); return back
    if len(reason) < 5: flash('Give the reason for the write-off (at least 5 characters).', 'error'); return back
    conn.execute('UPDATE fee_invoices SET discount=round(discount+?,2) WHERE id=?', (amount, inv['id']))
    conn.execute('INSERT INTO fee_adjustments(student_id,invoice_no,kind,amount,reason,created_by) VALUES(?,?,?,?,?,?)', (inv['student_id'], invoice_no, 'Write-off', amount, reason, current_user()['id']))
    conn.commit(); audit('write_off', 'invoice', inv['id'], f'{invoice_no}: GHS {amount:.2f} written off. Reason: {reason}')
    flash(f'GH₵ {amount:,.2f} written off {invoice_no}. Balances and arrears are updated.', 'success')
    return back

def whatsapp_ready(): return INT.whatsapp_ready()
app.jinja_env.globals.update(whatsapp_link=lambda phone, text: INT.whatsapp_link(INT.normalize_phone(phone), text))

def send_whatsapp_or_sms(channel, pairs):
    """Send by WhatsApp when chosen and switched on, falling back to SMS for any that fail; otherwise SMS.
    Each result carries the channel actually used."""
    results = [None] * len(pairs)
    if channel == 'whatsapp' and INT.whatsapp_ready():
        for i, r in enumerate(INT.send_whatsapp(pairs)): results[i] = dict(r, channel='whatsapp')
    retry = [i for i, r in enumerate(results) if not r or not r['ok']]
    if retry:
        if not INT.status()['sms']['ready']:
            if all(r is None for r in results): raise INT.NotConfigured('SMS is not switched on. Add the Arkesel settings first (or the WhatsApp settings).')
        else:
            for i, r in zip(retry, INT.send_sms([pairs[i] for i in retry])): results[i] = dict(r, channel='sms')
    return [r or {'recipient': pairs[i][0], 'ok': False, 'ref': '', 'error': 'Not sent', 'channel': channel} for i, r in enumerate(results)]

# -- automatic fee reminders and results by SMS -------------------------------------------------------------
def get_setting(key, default=''):
    row = db().execute('SELECT value FROM app_settings WHERE key=?', (key,)).fetchone()
    return row['value'] if row else default

def set_setting(key, value):
    db().execute('INSERT INTO app_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))

WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
DEFAULT_REMINDER = ('Dear {guardian}, this is a reminder from {school} that the fees balance for {student} is {balance}. '
                    'Please pay at the school office or by mobile money. Thank you.')
AUTO_ROLES = ('Administrator', 'Proprietor', 'Accountant', 'Headteacher')

def run_fee_reminders(force=False):
    """Send the automatic fee reminder to every family that owes at least the minimum, at most once every 6 days per
    phone number. Runs from the hourly background check on the chosen weekday, or at once when forced."""
    if get_setting('reminders_on', '0') != '1' and not force: return None
    today = date.today().isoformat()
    if not force and (WEEKDAYS[date.today().weekday()] != get_setting('reminders_day', 'Monday') or get_setting('reminders_last') == today): return None
    channel = get_setting('reminders_channel', 'sms')
    minimum = _num(get_setting('reminders_min', '1'))
    template = get_setting('reminders_text', DEFAULT_REMINDER) or DEFAULT_REMINDER
    groups = [g for g in _audience_groups('owing') if g['balance'] >= minimum and g['phone']]
    recent = {r[0] for r in db().execute("SELECT recipient FROM message_log WHERE subject='Fee reminder' AND status='Sent' AND created_at>=datetime('now','-6 days')")}
    groups = [g for g in groups if g['phone'] not in recent][:MAX_MESSAGE_RECIPIENTS]
    set_setting('reminders_last', today); db().commit()
    if not groups: set_setting('reminders_result', f'{today}: nobody needed a reminder'); db().commit(); return 0
    pairs = [(g['phone'], _fill(template, _group_values(g))) for g in groups]
    try:
        results = send_whatsapp_or_sms(channel, pairs)
    except INT.IntegrationError as exc:
        set_setting('reminders_result', f'{today}: not sent — {exc}'); db().commit(); return 0
    sent = 0
    for g, (phone, text), res in zip(groups, pairs, results):
        _log_message(res.get('channel', channel), phone, 'Fee reminder', text, res['ok'], res.get('ref', ''), res.get('error', ''), g.get('student_id')); sent += res['ok']
    set_setting('reminders_result', f'{today}: {sent} of {len(pairs)} reminder(s) sent'); db().commit()
    return sent

def _reminders_in_background():
    def work():
        with app.test_request_context('/'):
            try: run_fee_reminders()
            except Exception: app.logger.exception('Automatic fee reminders failed')
    threading.Thread(target=work, daemon=True).start()

@app.route('/communications/automatic', methods=['GET', 'POST'])
@roles_required(*AUTO_ROLES)
def automatic_messages():
    if request.method == 'POST':
        f = request.form
        if f.get('action') == 'send_now':
            n = run_fee_reminders(force=True)
            flash(get_setting('reminders_result') or f'{n} reminder(s) sent.', 'success' if n else 'warning')
            return redirect(url_for('automatic_messages'))
        day = f.get('reminders_day', 'Monday'); channel = f.get('reminders_channel', 'sms')
        if day not in WEEKDAYS or channel not in ('sms', 'whatsapp'): abort(400)
        try: minimum = max(0.0, round(float(f.get('reminders_min', '1') or 1), 2))
        except ValueError: flash('Enter the smallest balance that gets a reminder.', 'error'); return redirect(url_for('automatic_messages'))
        text = f.get('reminders_text', '').strip() or DEFAULT_REMINDER
        if len(text) > 480: flash('Keep the reminder under 480 characters (3 SMS).', 'error'); return redirect(url_for('automatic_messages'))
        for k, v in (('reminders_on', '1' if f.get('reminders_on') else '0'), ('reminders_day', day), ('reminders_min', minimum), ('reminders_text', text), ('reminders_channel', channel)): set_setting(k, v)
        db().commit(); audit('update', 'settings', None, f'Automatic fee reminders {"on" if f.get("reminders_on") else "off"}, {day}, minimum GHS {minimum:.2f}')
        flash('Automatic fee reminders saved.', 'success'); return redirect(url_for('automatic_messages'))
    owing = [g for g in _audience_groups('owing') if g['balance'] >= _num(get_setting('reminders_min', '1')) and g['phone']]
    sample = _fill(get_setting('reminders_text', DEFAULT_REMINDER), _group_values(owing[0])) if owing else ''
    return render_template('automatic_messages.html', on=get_setting('reminders_on', '0') == '1', day=get_setting('reminders_day', 'Monday'),
                           minimum=get_setting('reminders_min', '1'), text=get_setting('reminders_text', DEFAULT_REMINDER), channel=get_setting('reminders_channel', 'sms'),
                           result=get_setting('reminders_result'), weekdays=WEEKDAYS, owing=len(owing), sample=sample, segments=INT.sms_segments(sample) if sample else 0,
                           whatsapp_ready=whatsapp_ready())

def results_message(sheet):
    """One short message with a pupil's term results, built from their report sheet."""
    st = sheet['student']; done = [x for x in sheet['subjects'] if x['total'] is not None]
    avg = sum(x['total'] for x in done) / len(done) if done else None
    parts = [f"Kings Gate Intl Sch: {st['first_name']} {st['last_name']}'s {sheet['term']} {sheet['year']} results."]
    if avg is not None: parts.append(f"Average {avg:.0f}%" + (f", position {sheet['position']} of {sheet['roll']}" if sheet['position'] else '') + '.')
    if done: parts.append(' '.join(f"{BECE_SHORT.get(x['name'], x['name'][:8])} {x['total']:.0f}" for x in done) + '.')
    if sheet['begins']: parts.append(f"Next term begins {sheet['begins'].title()}.")
    return ' '.join(parts)

@app.route('/reports/results-sms', methods=['GET', 'POST'])
@roles_required('Administrator', 'Headteacher', 'Proprietor', 'Accountant', 'Class Teacher')
def results_sms():
    """Send each pupil's term results to their parent by SMS or WhatsApp, after a preview."""
    class_name = request.values.get('class_name', '').strip(); year = request.values.get('academic_year', '').strip(); term = request.values.get('term', '').strip()
    sc = class_scope(current_user())
    if sc is not None and class_name not in sc: abort(403)
    if not class_name or not year or term not in TERM_WORDS:
        flash('Choose a class, an academic year and a term first.', 'error'); return redirect(url_for('report_cards'))
    pupils = db().execute("SELECT s.*,c.name class_name FROM students s JOIN classes c ON c.id=s.class_id WHERE s.status='Active' AND c.name=? ORDER BY s.last_name,s.first_name", (class_name,)).fetchall()
    marks = {p['id']: _subject_parts(p['id'], year, term) for p in pupils}
    rows = []
    for p in pupils:
        phone = INT.normalize_phone(p['guardian_phone'])
        rows.append({'student': p, 'phone': phone, 'text': results_message(_report_sheet(p, year, term, marks)), 'has_marks': bool(marks.get(p['id']))})
    sendable = [r for r in rows if r['phone'] and r['has_marks']]
    channel = request.form.get('channel', 'sms')
    if request.method == 'POST':
        if not request.form.get('confirm'): flash('Tick the box to confirm sending.', 'error')
        else:
            try: results = send_whatsapp_or_sms(channel, [(r['phone'], r['text']) for r in sendable])
            except INT.IntegrationError as exc: flash(str(exc), 'error'); return redirect(request.full_path)
            ok = 0
            for r, res in zip(sendable, results):
                _log_message(res.get('channel', channel), r['phone'], f'Results {term} {year}', r['text'], res['ok'], res.get('ref', ''), res.get('error', ''), r['student']['id']); ok += res['ok']
            db().commit(); audit('send', 'results_sms', None, f'{class_name} {year} {term}: {ok} of {len(sendable)} sent')
            flash(f'{ok} of {len(sendable)} results message{"" if len(sendable) == 1 else "s"} sent.', 'success' if ok == len(sendable) else 'warning')
            return redirect(url_for('report_cards', class_name=class_name, academic_year=year, term=term))
    return render_template('results_sms.html', rows=rows, sendable=sendable, class_name=class_name, year=year, term=term,
                           whatsapp_ready=whatsapp_ready(), segments=max((INT.sms_segments(r['text']) for r in sendable), default=0))

# -- BECE results (WAEC) -------------------------------------------------------------------------------------
# Grades run 1 (highest) to 9 (lowest); 'P' on a WAEC slip means pending. Aggregate = the four core subjects plus the
# best two of the others (the rule the CSSPS placement team uses).
WAEC_PORTAL = 'https://eresults.waecgh.org/'
BECE_CORE = ['English Language', 'Mathematics', 'Integrated Science', 'Social Studies']
BECE_OTHERS = ['Religious and Moral Education', 'Computing', 'Career Technology', 'Creative Arts and Design', 'Ghanaian Language', 'French']
BECE_SUBJECTS = BECE_CORE + BECE_OTHERS
BECE_SHORT = {'English Language': 'English', 'Mathematics': 'Maths', 'Integrated Science': 'Science', 'Social Studies': 'Social St.',
              'Religious and Moral Education': 'RME', 'Computing': 'Computing', 'Career Technology': 'Career Tech.',
              'Creative Arts and Design': 'C.A. & Design', 'Ghanaian Language': 'Gh. Lang.', 'French': 'French'}
BECE_WORDS = {1: 'Highest', 2: 'Higher', 3: 'High', 4: 'High average', 5: 'Average', 6: 'Low average', 7: 'Low', 8: 'Lower', 9: 'Lowest'}
BECE_PASS_AGGREGATE = int(os.environ.get('BECE_PASS_AGGREGATE', '36'))   # typical SHS placement line; lower is better
_GH_LANGS = ('asantetwi', 'akuapemtwi', 'twi', 'fante', 'fanti', 'ewe', 'ga', 'dangme', 'gadangme', 'nzema', 'dagbani', 'dagaare', 'dagaarewaale',
             'gonja', 'kasem', 'gurune', 'gurene', 'buli', 'sissala', 'likpakpaanl', 'likpakpaln', 'konkomba', 'mampruli', 'ghanaianlanguage',
             'ghanaianlanguageandculture', 'ghanaianlang')
BECE_ALIASES = {
    'english': 'English Language', 'englishlanguage': 'English Language', 'englishlang': 'English Language',
    'maths': 'Mathematics', 'math': 'Mathematics', 'mathematics': 'Mathematics',
    'science': 'Integrated Science', 'integratedscience': 'Integrated Science', 'intscience': 'Integrated Science',
    'socialstudies': 'Social Studies', 'socialstud': 'Social Studies', 'social': 'Social Studies',
    'rme': 'Religious and Moral Education', 'religiousandmoraleducation': 'Religious and Moral Education', 'relmoraleduc': 'Religious and Moral Education',
    'religiousmoraleducation': 'Religious and Moral Education',
    'computing': 'Computing', 'ict': 'Computing', 'infocommtech': 'Computing', 'informationcommunicationtechnology': 'Computing',
    'informationandcommunicationtechnology': 'Computing', 'info': 'Computing',
    'careertechnology': 'Career Technology', 'careertech': 'Career Technology', 'bdt': 'Career Technology', 'bdtpretech': 'Career Technology',
    'bdthomeecons': 'Career Technology', 'basicdesignandtechnology': 'Career Technology', 'pretechnicalskills': 'Career Technology',
    'creativeartsanddesign': 'Creative Arts and Design', 'creativeartdesign': 'Creative Arts and Design', 'creativearts': 'Creative Arts and Design',
    'cadesign': 'Creative Arts and Design', 'cad': 'Creative Arts and Design', 'creativeartsdesign': 'Creative Arts and Design',
    'french': 'French'}
BECE_ALIASES.update({k: 'Ghanaian Language' for k in _GH_LANGS})

def bece_key(name):
    return re.sub(r'[^a-z]', '', str(name or '').lower())

def bece_aggregate(grades):
    """grades: {subject: grade}. Returns the aggregate, or None while a core subject or the two best others are missing."""
    if any(c not in grades for c in BECE_CORE): return None
    others = sorted(g for sub, g in grades.items() if sub not in BECE_CORE)
    if len(others) < 2: return None
    return sum(grades[c] for c in BECE_CORE) + others[0] + others[1]

def current_bece_year(today=None):
    """The BECE sitting for the pupils now in Basic 9: written mid-year, so from September it is next year's."""
    today = today or date.today()
    return today.year + 1 if today.month >= 9 else today.year

def _bece_candidates(year):
    """Candidates for one sitting: pupils whose exam year is set to it, pupils with results for it, and (for the
    current sitting) active Basic 9 pupils with no exam year yet."""
    conn = db()
    current = year == current_bece_year()
    rows = conn.execute("""SELECT DISTINCT s.id,s.admission_no,s.first_name,s.last_name,s.waec_index,s.bece_year,s.status,c.name class_name
        FROM students s LEFT JOIN classes c ON c.id=s.class_id
        WHERE s.bece_year=? OR s.id IN (SELECT student_id FROM bece_results WHERE exam_year=?)
           OR (? AND s.status='Active' AND lower(c.name) IN ('basic 9','jhs 3','j.h.s 3') AND s.bece_year IS NULL)
        ORDER BY s.last_name,s.first_name""", (year, year, 1 if current else 0)).fetchall()
    grades, pending = {}, {}
    for r in conn.execute('SELECT student_id,subject,grade FROM bece_results WHERE exam_year=?', (year,)):
        if r['grade'] == 0: pending.setdefault(r['student_id'], []).append(r['subject'])
        else: grades.setdefault(r['student_id'], {})[r['subject']] = r['grade']
    return [dict(r, grades=grades.get(r['id'], {}), pending=pending.get(r['id'], []), aggregate=bece_aggregate(grades.get(r['id'], {}))) for r in rows]

def _bece_years():
    ys = {r[0] for r in db().execute('SELECT DISTINCT exam_year FROM bece_results')} | {r[0] for r in db().execute('SELECT DISTINCT bece_year FROM students WHERE bece_year IS NOT NULL')}
    ys.add(current_bece_year())
    return sorted((y for y in ys if y), reverse=True)

def _bece_selected_year():
    y = request.values.get('year', '')
    if y.isdigit() and 2000 <= int(y) <= 2100: return int(y)
    latest = db().execute('SELECT MAX(exam_year) FROM bece_results').fetchone()[0]
    return latest or current_bece_year()

BECE_EDIT_ROLES = ('Administrator', 'Headteacher')
BECE_VIEW_ROLES = ('Administrator', 'Proprietor', 'Accountant', 'Headteacher', 'Admissions Officer', 'Class Teacher', 'Subject Teacher', 'Teacher')

def _bece_view_allowed():
    sc = class_scope(current_user())
    if sc is not None and not any(is_bece_class(n) for n in sc): abort(403)   # teachers: only those teaching Basic 9

def _parse_bece_grade(value):
    """'1'..'9' -> int, 'P' (pending) -> 0, blank/absent -> None, anything else -> ValueError."""
    v = str(value or '').strip().upper()
    if v.endswith('.0'): v = v[:-2]
    if v in ('', '-', 'X', 'ABS', 'ABSENT', 'NIL'): return None
    if v in ('P', 'PENDING'): return 0
    if v.isdigit() and 1 <= int(v) <= 9: return int(v)
    raise ValueError(v)

def _save_bece_grades(conn, student_id, year, grades):
    for sub in BECE_SUBJECTS:
        g = grades.get(sub)
        if g is None: conn.execute('DELETE FROM bece_results WHERE student_id=? AND exam_year=? AND subject=?', (student_id, year, sub))
        else: conn.execute('INSERT INTO bece_results(student_id,exam_year,subject,grade) VALUES(?,?,?,?) '
                           'ON CONFLICT(student_id,exam_year,subject) DO UPDATE SET grade=excluded.grade, updated_at=CURRENT_TIMESTAMP', (student_id, year, sub, g))
    conn.execute('UPDATE students SET bece_year=? WHERE id=? AND bece_year IS NULL', (year, student_id))

def _bece_render(year, cands, typed=None):
    return render_template('bece_results.html', year=year, years=_bece_years(), cands=cands, subjects=BECE_SUBJECTS, core=BECE_CORE, short=BECE_SHORT,
                           can_edit=current_user()['role'] in BECE_EDIT_ROLES, typed=typed, portal=WAEC_PORTAL, words=BECE_WORDS)

@app.route('/bece', methods=['GET', 'POST'])
@roles_required(*BECE_VIEW_ROLES)
def bece_results():
    """Enter BECE grades for one sitting, one row per candidate."""
    _bece_view_allowed()
    year = _bece_selected_year(); cands = _bece_candidates(year)
    if request.method == 'POST':
        if current_user()['role'] not in BECE_EDIT_ROLES: abort(403)
        conn = db(); errors = []; changed = 0
        for c in cands:
            if f'row_{c["id"]}' not in request.form: continue
            new = {}
            for i, sub in enumerate(BECE_SUBJECTS):
                try: g = _parse_bece_grade(request.form.get(f'g_{c["id"]}_{i}'))
                except ValueError as bad: errors.append(f"{c['first_name']} {c['last_name']}, {sub}: '{bad}' is not a grade (1 to 9, or P for pending)."); continue
                if g is not None: new[sub] = g
            old = dict(c['grades']); old.update({p: 0 for p in c['pending']})
            if new != old: changed += 1; _save_bece_grades(conn, c['id'], year, new)
        if errors:
            conn.rollback()
            for e in errors[:10]: flash(e, 'error')
            flash('Nothing was saved. Correct the grades above and save again.', 'error')
            return _bece_render(year, cands, request.form)
        conn.commit(); audit('update', 'bece_results', None, f'BECE {year}: grades updated for {changed} candidate(s)')
        flash(f'Saved. {changed} candidate{"" if changed == 1 else "s"} updated.', 'success')
        return redirect(url_for('bece_results', year=year))
    return _bece_render(year, cands)

@app.route('/bece/template.xlsx')
@roles_required(*BECE_EDIT_ROLES)
def bece_template():
    from openpyxl import Workbook
    year = _bece_selected_year()
    wb = Workbook(); ws = wb.active; ws.title = f'BECE {year}'
    ws.append(['Index Number', 'Candidate Name'] + BECE_SUBJECTS)
    for c in _bece_candidates(year):
        grades = dict(c['grades']); grades.update({p: 'P' for p in c['pending']})
        ws.append([c['waec_index'] or '', f"{c['last_name'].upper()} {c['first_name'].upper()}"] + [grades.get(s) for s in BECE_SUBJECTS])
    for row in ws.iter_rows(min_row=2, max_col=1):
        for cell in row: cell.number_format = '@'                      # keep the leading zero of index numbers
    ws.freeze_panes = 'C2'
    for col in ws.columns: ws.column_dimensions[col[0].column_letter].width = max(12, min(32, len(str(col[0].value)) + 2))
    out = io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out, as_attachment=True, download_name=f'kings_gate_bece_{year}_results.xlsx', mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@app.route('/bece/import', methods=['POST'])
@roles_required(*BECE_EDIT_ROLES)
def bece_import():
    """Import a results sheet: an 'Index Number' column and one column per subject (WAEC's short names are understood),
    grades 1-9 or P for pending. Nothing is saved if any row is wrong."""
    year = _bece_selected_year(); f = request.files.get('file')
    back = redirect(url_for('bece_results', year=year))
    if not f or not f.filename: flash('Choose the results file (Excel or CSV).', 'error'); return back
    name = f.filename.lower(); data = f.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024: flash('The file is too large (5 MB at most).', 'error'); return back
    try:
        if name.endswith('.csv'):
            rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig', errors='replace'))))
        elif name.endswith('.xlsx'):
            from openpyxl import load_workbook
            ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
            rows = [['' if v is None else str(v).strip() for v in r] for r in ws.iter_rows(values_only=True)]
        else: raise ValueError('use an Excel (.xlsx) or CSV file')
    except Exception as exc:
        flash(f'Could not read the results file: {exc}', 'error'); return back
    rows = [r for r in rows if any(str(x).strip() for x in r)]
    head_at = next((i for i, r in enumerate(rows[:10]) if any(bece_key(h) in ('indexnumber', 'index', 'indexno') for h in r)), None)
    if head_at is None:
        flash('The file needs a heading row with an "Index Number" column and subject columns (for example English Lang., Mathematics, Science, Social Stud.).', 'error'); return back
    head = [bece_key(h) for h in rows[head_at]]
    idx_col = next(i for i, h in enumerate(head) if h in ('indexnumber', 'index', 'indexno'))
    sub_cols = {i: BECE_ALIASES[h] for i, h in enumerate(head) if h in BECE_ALIASES}
    unknown = [rows[head_at][i] for i, h in enumerate(head) if h and i != idx_col and h not in BECE_ALIASES and h not in ('candidatename', 'name', 'sn', 'no', 'aggregate', 'agg', 'gender', 'sex')]
    if not sub_cols: flash('No subject columns were recognised in the heading row.', 'error'); return back
    conn = db(); errors = []; plan = []; seen = set()
    by_index = {r['waec_index']: r for r in conn.execute("SELECT id,first_name,last_name,waec_index FROM students WHERE waec_index IS NOT NULL AND waec_index<>''")}
    for n, r in enumerate(rows[head_at + 1:], start=head_at + 2):
        raw = re.sub(r'[\s-]', '', str(r[idx_col]) if idx_col < len(r) else '')
        if raw.endswith('.0'): raw = raw[:-2]
        if not raw: continue
        if raw.isdigit() and len(raw) in (9, 11): raw = '0' + raw          # spreadsheets drop the leading zero
        st = by_index.get(raw)
        if not st: errors.append(f'Row {n}: index number {raw} is not recorded for any pupil (add it on the BECE index numbers page first).'); continue
        if raw in seen: errors.append(f'Row {n}: index number {raw} appears twice.'); continue
        seen.add(raw); grades = {}
        for i, sub in sub_cols.items():
            try: g = _parse_bece_grade(r[i] if i < len(r) else '')
            except ValueError as bad: errors.append(f"Row {n} ({st['first_name']} {st['last_name']}), {sub}: '{bad}' is not a grade (1 to 9, or P)."); continue
            if g is not None: grades[sub] = g
        plan.append((st['id'], grades))
    if errors:
        for e in errors[:12]: flash(e, 'error')
        if len(errors) > 12: flash(f'…and {len(errors) - 12} more problems.', 'error')
        flash('Nothing was imported. Correct the file and upload it again.', 'error'); return back
    for sid, grades in plan:
        current = {r['subject']: r['grade'] for r in conn.execute('SELECT subject,grade FROM bece_results WHERE student_id=? AND exam_year=?', (sid, year))}
        current.update(grades); _save_bece_grades(conn, sid, year, current)
    conn.commit(); audit('import', 'bece_results', None, f'BECE {year}: results imported for {len(plan)} candidate(s)')
    flash(f'Imported BECE {year} results for {len(plan)} candidate{"" if len(plan) == 1 else "s"}.'
          + (f' Columns not used: {", ".join(map(str, unknown))}.' if unknown else ''), 'success')
    return back

@app.route('/bece/analysis')
@roles_required(*BECE_VIEW_ROLES)
def bece_analysis():
    _bece_view_allowed()
    year = _bece_selected_year(); cands = _bece_candidates(year)
    with_results = [c for c in cands if c['grades']]; complete = [c for c in with_results if c['aggregate'] is not None]
    aggs = sorted(c['aggregate'] for c in complete)
    passed = [a for a in aggs if a <= BECE_PASS_AGGREGATE]
    bands = [('6 – 10', 6, 10), ('11 – 15', 11, 15), ('16 – 20', 16, 20), ('21 – 25', 21, 25), ('26 – 30', 26, 30),
             (f'31 – {BECE_PASS_AGGREGATE}', 31, BECE_PASS_AGGREGATE), (f'Above {BECE_PASS_AGGREGATE}', BECE_PASS_AGGREGATE + 1, 54)]
    spread = [(label, sum(1 for a in aggs if lo <= a <= hi)) for label, lo, hi in bands]
    subjects = []
    for sub in BECE_SUBJECTS:
        gs = [c['grades'][sub] for c in with_results if sub in c['grades']]
        if gs: subjects.append({'name': sub, 'core': sub in BECE_CORE, 'n': len(gs), 'avg': sum(gs) / len(gs), 'top': sum(1 for g in gs if g <= 3) / len(gs) * 100,
                                'low': sum(1 for g in gs if g >= 8) / len(gs) * 100, 'dist': [gs.count(k) for k in range(1, 10)]})
    ranked = sorted(subjects, key=lambda x: x['avg'])
    top = sorted(complete, key=lambda c: (c['aggregate'], c['last_name']))[:10]
    return render_template('bece_analysis.html', year=year, years=_bece_years(), cands=cands, with_results=with_results, complete=complete, aggs=aggs,
                           passed=passed, pass_line=BECE_PASS_AGGREGATE, spread=spread, subjects=subjects, best=ranked[:3],
                           weakest=(ranked[-3:][::-1] if len(ranked) > 3 else []), top=top, median=(aggs[len(aggs) // 2] if aggs else None),
                           pending=sum(len(c['pending']) for c in cands))

def can_see_bece(user=None):
    try:
        u = user or current_user()
        if not u or u['role'] not in BECE_VIEW_ROLES: return False
        sc = class_scope(u)
        return sc is None or any(is_bece_class(n) for n in sc)
    except Exception:
        return False                     # the menu must still draw (for example on an error page)
app.jinja_env.globals.update(can_see_bece=can_see_bece)

def student_bece(student_id):
    """Every BECE sitting recorded for one pupil, newest first, for the profile."""
    out = {}
    for r in db().execute('SELECT exam_year,subject,grade FROM bece_results WHERE student_id=? ORDER BY exam_year DESC', (student_id,)):
        out.setdefault(r['exam_year'], {})[r['subject']] = r['grade']
    return [{'year': y, 'grades': g, 'aggregate': bece_aggregate({k: v for k, v in g.items() if v})} for y, g in out.items()]

# -- ID cards (students and staff) --------------------------------------------------------------------------
ID_CARD_ROLES=('Administrator','Headteacher','Admissions Officer','Proprietor', 'Accountant')

def _card_validity(today=None):
    """Cards run to the end of the school year: 31 July."""
    today=today or date.today()
    end=date(today.year+1 if today.month>=8 else today.year,7,31)
    return today.strftime('%d %b %Y'), end.strftime('%d %b %Y')

STAFF_CARD_YEARS = 3
# Pupils' cards last until they finish their current stage; a new card (with a new photograph) is printed as they move up.
CARD_STAGES = (('Nursery', 'Kindergarten 1', 'Kindergarten 2'),
               ('Basic 1', 'Basic 2', 'Basic 3', 'Basic 4', 'Basic 5', 'Basic 6'),
               ('Basic 7', 'Basic 8', 'Basic 9'))

def _staff_card_validity(today=None):
    """Staff cards: three years from the day they are printed."""
    today=today or date.today()
    try: end=today.replace(year=today.year+STAFF_CARD_YEARS)
    except ValueError: end=today.replace(year=today.year+STAFF_CARD_YEARS, day=28)   # 29 February
    return today.strftime('%d %b %Y'), (end-timedelta(days=1)).strftime('%d %b %Y')

def _student_card_validity(class_name, today=None):
    """Pupils' cards: until 31 July of the year they finish their stage (KG2, Basic 6 or Basic 9). Unknown class: this school year."""
    today=today or date.today()
    year_end=today.year+1 if today.month>=8 else today.year
    name=(class_name or '').strip().casefold()
    for stage in CARD_STAGES:
        names=[c.casefold() for c in stage]
        if name in names:
            year_end+=len(names)-1-names.index(name); break
    return today.strftime('%d %b %Y'), date(year_end,7,31).strftime('%d %b %Y')

CARD_RENEW_DAYS = 30      # a card is renewed (new dates) when it has expired or expires within this many days

def _card_stage(class_name):
    name=(class_name or '').strip().casefold()
    for i, stage in enumerate(CARD_STAGES):
        if name in [c.casefold() for c in stage]: return str(i)
    return ''

def _iso(d): return datetime.strptime(d, '%d %b %Y').date().isoformat()

def card_dates(kind, ref_id, class_name=None, today=None):
    """The dates printed on a card. They are kept, so reprinting a card gives the same dates, until the card is due:
    it has expired or will within CARD_RENEW_DAYS, or the pupil has moved to a new stage. Then new dates are worked out and kept."""
    today=today or date.today(); conn=db()
    stage=_card_stage(class_name) if kind=='student' else ''
    row=conn.execute('SELECT * FROM id_card_issues WHERE kind=? AND ref_id=?', (kind, ref_id)).fetchone()
    if row and date.fromisoformat(row['expires']) > today + timedelta(days=CARD_RENEW_DAYS) and (kind!='student' or (row['stage'] or '')==stage):
        return date.fromisoformat(row['issued']).strftime('%d %b %Y'), date.fromisoformat(row['expires']).strftime('%d %b %Y')
    issued, expires = _staff_card_validity(today) if kind=='staff' else _student_card_validity(class_name, today)
    conn.execute('INSERT INTO id_card_issues(kind,ref_id,issued,expires,stage) VALUES(?,?,?,?,?) ON CONFLICT(kind,ref_id) DO UPDATE SET issued=excluded.issued,expires=excluded.expires,stage=excluded.stage',
                 (kind, ref_id, _iso(issued), _iso(expires), stage))
    conn.commit()
    return issued, expires

def cards_due(today=None):
    """Printed cards that are due for a new card: expired, expiring within CARD_RENEW_DAYS, or the pupil has moved up a stage."""
    today=today or date.today(); conn=db(); soon=(today + timedelta(days=CARD_RENEW_DAYS)).isoformat()
    students=[]
    for r in conn.execute("SELECT i.*, s.first_name, s.last_name, c.name class_name FROM id_card_issues i JOIN students s ON s.id=i.ref_id LEFT JOIN classes c ON c.id=s.class_id "
                          "WHERE i.kind='student' AND s.status='Active'").fetchall():
        if r['expires'] <= soon or (r['stage'] or '') != _card_stage(r['class_name']): students.append(r)
    live={r['id'] for r in _records('staff') if r['payload'].get('employment_status')!='Separated'}
    staff=[r for r in conn.execute("SELECT * FROM id_card_issues WHERE kind='staff' AND expires<=?", (soon,)).fetchall() if r['ref_id'] in live]
    return {'students': [r['ref_id'] for r in students], 'staff': [r['ref_id'] for r in staff]}


def _ink_on(hex_colour):
    """Dark or white text, whichever reads better on the given background colour (WCAG contrast)."""
    h=hex_colour.lstrip('#'); rgb=[int(h[i:i+2],16)/255 for i in (0,2,4)]
    lum=sum(w*(c/12.92 if c<=0.03928 else ((c+0.055)/1.055)**2.4) for w,c in zip((0.2126,0.7152,0.0722),rgb))
    return '#1b1424' if (lum+0.05)/0.05 > 1.05/(lum+0.05) else '#ffffff'

def _card_date(value):
    try: return date.fromisoformat(value).strftime('%d %b %Y')
    except (TypeError,ValueError): return value or '—'

def _student_card(s):
    issued,expires=card_dates('student', s['id'], s['class_name'])
    stream,colour=CLASS_GEMS.get((s['class_name'] or '').strip().lower(),('',''))
    dob=''
    if s['dob']:
        try: dob=date.fromisoformat(s['dob']).strftime('%d %b %Y')
        except ValueError: dob=s['dob']
    return {'kind':'Student','name':f"{s['first_name']} {s['last_name']}",'number':s['admission_no'],'photo':s['photo_path'],
            'lines':[('Class',(s['class_name'] or 'Not assigned')+(f' · {stream}' if stream else '')),('Date of birth',dob or '—'),('Gender',s['gender'] or '—'),
                     ('Day / boarding',(s['residence']+' student') if s['residence'] else '—')]+([('BECE index',s['waec_index'])] if s['waec_index'] else []),
            'back':[('Parent / guardian',s['guardian_name'] or '—'),('Guardian phone',s['guardian_phone'] or '—'),('Emergency contact',' '.join(x for x in (s['emergency_name'] or '',s['emergency_phone'] or '') if x) or '—'),
                    ('Admitted',_card_date(s['admission_date']))],
            'stripe':colour or '#50106e','ink':_ink_on(colour or '#50106e'),'issued':issued,'expires':expires}

def _staff_card(r):
    p=r['payload']; issued,expires=card_dates('staff', r['id'])
    return {'kind':'Staff','name':p.get('full_name') or r['title'],'number':p.get('staff_number') or f"KGI-STF-{r['id']:04d}",'photo':p.get('passport_photo_path'),
            'lines':[('Position',p.get('position') or '—'),('Department',p.get('department') or '—'),('Phone',p.get('phone') or '—')],
            'back':[('Email',p.get('email') or '—'),('Employed since',_card_date(p.get('employment_date'))),('Qualifications',p.get('qualification') or '—')],
            'stripe':'#50106e','ink':'#ffffff','issued':issued,'expires':expires}

@app.route('/students/<int:student_id>/id-card')
@roles_required(*ID_CARD_ROLES)
def student_id_card(student_id):
    s=db().execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
    if not s: abort(404)
    audit('view','id_card',student_id,'Opened student ID card')
    return render_template('id_cards.html',cards=[_student_card(s)],title=f"ID card · {s['first_name']} {s['last_name']}",back_url=url_for('student_detail',student_id=student_id))

@app.route('/id-cards/students')
@roles_required(*ID_CARD_ROLES)
def student_id_cards():
    class_id,class_name=_selected_class()
    sql="SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'"; args=[]
    if class_id: sql+=' AND s.class_id=?'; args.append(class_id)
    rows=db().execute(sql+' ORDER BY c.id,s.last_name,s.first_name',args).fetchall()
    due_only=request.args.get('due')=='1'
    if due_only:
        due=set(cards_due()['students']); rows=[r for r in rows if r['id'] in due]
    audit('view','id_card',None,f'Opened student ID cards ({class_name or "all classes"}{", due for renewal" if due_only else ""})')
    return render_template('id_cards.html',cards=[_student_card(s) for s in rows],title='Student ID cards'+(f' · {class_name}' if class_name else ''),
                           back_url=url_for('students'),classes=_class_options(),class_id=class_id,batch='students',due_only=due_only,due_count=len(cards_due()['students']))

@app.route('/id-cards/staff')
@roles_required('Administrator','Proprietor','Accountant','Headteacher')
def staff_id_cards():
    rid=request.args.get('record_id','')
    rows=[r for r in _records('staff') if (not rid.isdigit() or r['id']==int(rid)) and r['payload'].get('employment_status')!='Separated']
    if rid.isdigit() and not rows: abort(404)
    due_only=request.args.get('due')=='1'
    if due_only:
        due=set(cards_due()['staff']); rows=[r for r in rows if r['id'] in due]
    audit('view','id_card',int(rid) if rid.isdigit() else None,'Opened staff ID cards'+(' (due for renewal)' if due_only else ''))
    return render_template('id_cards.html',cards=[_staff_card(r) for r in sorted(rows,key=lambda r:(r['payload'].get('full_name') or '').lower())],
                           title='Staff ID cards',back_url=url_for('module_list',key='staff'),batch='staff',due_only=due_only,due_count=len(cards_due()['staff']))

# -- pupil's report sheet (matches the school's printed report sheet) ----------------------------------------
TERM_WORDS={'Term 1':'FIRST','Term 2':'SECOND','Term 3':'THIRD'}
# Each school level prints its own version of the sheet: heading, phone numbers, motto line, fees note and default subjects.
_STD_TEL='0244648071 / 0544154300.'
SHEET_LEVELS={
  'NURSERY':{'label':'NURSERY','tel':'0244648071 / 0209366569.','motto':'MOTTO: EDUCATION IS THE KEY TO DEV.','note':False,'term_suffix':' TERM','class_in_brackets':True,
             'subjects':['Object Identification','Picture Reading','Number Work','Art and Creativity','Music and Movement','Colour Identification','Nature and Safety','Poems/Jingles','Helpfulness','Toilet Habits']},
  'KG LEVEL':{'label':'KG LEVEL','tel':_STD_TEL,'motto':'','note':True,'term_suffix':'','class_in_brackets':False,'subjects':['Literacy','Numeracy','Creative Arts']},
  'LOWER PRIMARY':{'label':'LOWER PRIMARY','tel':_STD_TEL,'motto':'','note':True,'term_suffix':'','class_in_brackets':False,
                   'subjects':['Literacy','Numeracy','Natural Science','RME','Creative Arts','History']},
  'UPPER PRIMARY':{'label':'UPPER PRIMARY','tel':_STD_TEL,'motto':'','note':True,'term_suffix':'','class_in_brackets':False,
                   'subjects':['Literacy','Numeracy','Integrated Science','Computing','R.M.E','Creative Arts','History','French']},
  'J.H.S':{'label':'J.H.S','tel':_STD_TEL,'motto':'','note':True,'term_suffix':'','class_in_brackets':False,
           'subjects':['English Language','Mathematics','Integrated Science','Computing','Religious and Moral Education','Career Technology','Creative Art Design','Social Studies','French']},
}
_PLAIN_SHEET={'label':'','tel':_STD_TEL,'motto':'','note':True,'term_suffix':'','class_in_brackets':False,'subjects':[]}

def sheet_level(class_name):
    n=(class_name or '').strip().lower()
    if n.startswith(('creche','nursery')): return 'NURSERY'
    if n.startswith(('kindergarten','kg')): return 'KG LEVEL'
    m=re.match(r'(primary|basic|class)\s*(\d+)',n)
    if m:
        k=int(m.group(2))
        if m.group(1)=='basic' and k>=7: return 'J.H.S'
        return 'LOWER PRIMARY' if k<=3 else 'UPPER PRIMARY'
    if n.startswith(('jhs','j.h.s')): return 'J.H.S'
    return ''

def _long_date(value):
    """2026-12-15 -> 15TH DECEMBER, 2026"""
    try: d=date.fromisoformat(value)
    except (TypeError,ValueError): return ''
    suffix='TH' if 10<=d.day%100<=20 else {1:'ST',2:'ND',3:'RD'}.get(d.day%10,'TH')
    return f"{d.day}{suffix} {d.strftime('%B').upper()}, {d.year}"

def _ordinal(n):
    if not n: return ''
    return f"{n}{'th' if 10<=n%100<=20 else {1:'st',2:'nd',3:'rd'}.get(n%10,'th')}"

def _rank(value, values):
    return 1+sum(1 for v in values if v>value+1e-9)

def _subject_parts(student_id, year, term):
    """{subject: {'class': out of 40 or None, 'exam': out of 60 or None, 'total': out of 100}} for one pupil and term.
    Examination marks make up 60%; classwork, homework, quizzes and projects make up 40%."""
    raw={}
    for row in db().execute("SELECT payload_json FROM school_records WHERE module_key='assessments' AND student_id=?",(student_id,)).fetchall():
        p=_payload_of(row)
        if p.get('academic_year')!=year or p.get('term')!=term: continue
        score,maximum=_num(p.get('score')),_num(p.get('maximum_score'))
        if maximum<=0: continue
        kind='exam' if p.get('assessment_type')=='Examination' else 'class'
        raw.setdefault((p.get('subject_name') or 'Unspecified subject').strip(),{'class':[],'exam':[]})[kind].append(score/maximum*100)
    out={}
    for name,parts in raw.items():
        c=sum(parts['class'])/len(parts['class'])*0.4 if parts['class'] else None
        e=sum(parts['exam'])/len(parts['exam'])*0.6 if parts['exam'] else None
        out[name]={'class':c,'exam':e,'total':(c or 0)+(e or 0)}
    return out

def _term_record(year, term):
    for r in _records('terms'):
        if r['payload'].get('academic_year')==year and r['payload'].get('term')==term: return r['payload']
    return None

def _next_term_record(this):
    if not this or not this.get('end_date'): return None
    later=[r['payload'] for r in _records('terms') if (r['payload'].get('start_date') or '')>this['end_date']]
    return min(later,key=lambda p:p['start_date']) if later else None

def _report_sheet(student, year, term, class_marks=None):
    """Everything printed on one pupil's report sheet for one term. class_marks: {student_id: subject parts} for the pupil's class, for positions."""
    scale=_grade_scale(); cls=student['class_name'] or ''
    if class_marks is None:
        mates=db().execute("SELECT s.id FROM students s JOIN classes c ON c.id=s.class_id WHERE s.status='Active' AND c.name=?",(cls,)).fetchall() if cls else []
        class_marks={m['id']:_subject_parts(m['id'],year,term) for m in mates}
        class_marks.setdefault(student['id'],_subject_parts(student['id'],year,term))
    mine=class_marks.get(student['id']) or {}
    configured=[]
    for r in _records('subjects'):
        p=r['payload']
        if p.get('class_name')==cls and p.get('subject_name') and (not p.get('academic_year') or p.get('academic_year')==year) and p.get('subject_name') not in configured:
            configured.append(p['subject_name'].strip())
    level=sheet_level(cls)
    lv=SHEET_LEVELS.get(level,_PLAIN_SHEET)
    names=configured or list(lv['subjects'])
    for n in sorted(mine):
        if not any(n.lower()==x.lower() for x in names): names.append(n)
    subjects=[]
    for n in names:
        key=next((k for k in mine if k.lower()==n.lower()),None); part=mine.get(key) if key else None
        row={'name':n,'class':None,'exam':None,'total':None,'position':'','remark':''}
        if part:
            others=[m[k]['total'] for m in class_marks.values() for k in m if k.lower()==n.lower()]
            row.update(part); row['position']=_ordinal(_rank(part['total'],others))
            grade,remark=_grade_for(part['total'],scale); row['remark']=remark or grade
        subjects.append(row)
    overall={sid:sum(v['total'] for v in m.values())/len(m) for sid,m in class_marks.items() if m}
    position=_ordinal(_rank(overall[student['id']],list(overall.values()))) if student['id'] in overall else ''
    roll=db().execute("SELECT COUNT(*) FROM students s JOIN classes c ON c.id=s.class_id WHERE s.status='Active' AND c.name=?",(cls,)).fetchone()[0] if cls else 0
    this=_term_record(year,term); nxt=_next_term_record(this)
    attended=days=None
    if this and this.get('start_date') and this.get('end_date'):
        attended=days=0
        for r in _records('attendance','AND student_id=?',(student['id'],)):
            d=r['payload'].get('event_date') or r['event_date'] or ''
            st=r['payload'].get('attendance_status')
            if this['start_date']<=d<=this['end_date'] and st:
                days+=1; attended+=st in ('Present','Late')
    conduct=''
    for r in _records('conduct','AND student_id=?',(student['id'],)):
        if r['payload'].get('academic_year')==year and r['payload'].get('term')==term: conduct=r['payload'].get('conduct','')
    inv=db().execute("""SELECT i.academic_year,i.term,i.amount,i.discount,COALESCE((SELECT SUM(f.amount) FROM fees f WHERE f.student_id=i.student_id AND f.purpose=i.invoice_no),0) paid
                        FROM fee_invoices i WHERE i.student_id=?""",(student['id'],)).fetchall()
    is_next=lambda i: nxt is not None and i['academic_year']==nxt.get('academic_year') and i['term']==nxt.get('term')
    arrears=round(sum(max(0,float(i['amount'])-float(i['discount'])-float(i['paid'])) for i in inv if not is_next(i)),2)
    next_items=[i for i in inv if is_next(i)]
    next_fees=round(sum(float(i['amount'])-float(i['discount']) for i in next_items),2) if next_items else None
    sheet_date=(this or {}).get('end_date') or date.today().isoformat()
    return {'student':student,'year':year,'term':term,'term_word':TERM_WORDS.get(term,term.upper())+lv['term_suffix'],'level':lv['label'],'lv':lv,'subjects':subjects,
            'position':position,'roll':roll,'date':date.fromisoformat(sheet_date).strftime('%B, %Y').upper(),
            'closes':_long_date((this or {}).get('end_date')),'begins':_long_date((nxt or {}).get('start_date')),
            'attended':attended,'days':days,'conduct':conduct,
            'requirements':[x.strip() for x in ((this or {}).get('requirements') or '').splitlines() if x.strip()],
            'arrears':arrears,'next_fees':next_fees,'fees_total':round(arrears+next_fees,2) if next_fees is not None else None}

def _sheet_terms(student_id):
    """(year, term) pairs with assessments for a pupil, oldest first."""
    found=set()
    for row in db().execute("SELECT payload_json FROM school_records WHERE module_key='assessments' AND student_id=?",(student_id,)).fetchall():
        p=_payload_of(row)
        if p.get('academic_year') and p.get('term') in TERM_WORDS: found.add((p['academic_year'],p['term']))
    return sorted(found)

# -- transcripts -----------------------------------------------------------------------------------------
@app.route('/students/<int:student_id>/transcript')
@roles_required('Administrator','Proprietor','Accountant','Headteacher','Class Teacher','Subject Teacher','Teacher')
def transcript(student_id):
    """The pupil's report sheet, laid out like the school's printed sheet. One term, or every term with results."""
    s = db().execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?', (student_id,)).fetchone()
    if not s: abort(404)
    sc = class_scope(current_user())
    if sc is not None and s['class_name'] not in sc: abort(403)
    available = _sheet_terms(student_id)
    cur = _current_term()
    if cur and cur not in available: available.append(cur)
    available.sort()
    choice = request.args.get('period', '')
    if choice == 'all': periods = _sheet_terms(student_id)
    elif '|' in choice:
        year, term = choice.split('|', 1)
        if term not in TERM_WORDS: abort(400)
        periods = [(year, term)]
    elif cur: periods = [cur]
    else: periods = available[-1:]
    sheets = [_report_sheet(s, y, t) for y, t in periods]
    audit('view', 'transcript', student_id, 'Opened report sheet')
    return render_template('transcript.html', student=s, sheets=sheets, available=available, choice=choice or ('|'.join(periods[0]) if periods else ''))

@app.route('/reports/report-sheets')
@roles_required('Administrator','Proprietor','Accountant','Headteacher','Class Teacher','Subject Teacher','Teacher')
def report_sheets():
    """Report sheets for every active pupil in one class, for printing together."""
    class_name = request.args.get('class_name', '').strip(); year = request.args.get('academic_year', '').strip(); term = request.args.get('term', '').strip()
    sc = class_scope(current_user())
    if sc is not None and class_name not in sc: abort(403)
    if not class_name or not year or term not in TERM_WORDS:
        flash('Choose a class, an academic year and a term to print report sheets.', 'error'); return redirect(url_for('report_cards'))
    pupils = db().execute("SELECT s.*,c.name class_name FROM students s JOIN classes c ON c.id=s.class_id WHERE s.status='Active' AND c.name=? ORDER BY s.last_name,s.first_name", (class_name,)).fetchall()
    marks = {p['id']: _subject_parts(p['id'], year, term) for p in pupils}
    sheets = [_report_sheet(p, year, term, marks) for p in pupils]
    audit('view', 'report_sheets', None, f'{class_name} {year} {term}')
    return render_template('transcript.html', student=None, sheets=sheets, available=[], choice='', class_name=class_name)

# -- library overdue -------------------------------------------------------------------------------------
def _open_loans():
    recs = sorted(_records('library'), key=lambda r: (r['event_date'] or '', r['id']))
    loans = []; today = date.today()
    for r in recs:
        p = r['payload']; kind = p.get('transaction_type')
        book = (p.get('book_code') or p.get('book_title', '')).strip().casefold()
        who = (p.get('borrower_admission_no') or p.get('borrower_name', '')).strip().casefold()
        if kind == 'Book issued':
            loans.append({'record': r, 'book': book, 'who': who})
        elif kind in ('Book returned', 'Lost'):
            for i, loan in enumerate(loans):
                if loan['book'] == book and (not who or loan['who'] == who):
                    del loans[i]; break
    out = []
    for loan in loans:
        p = loan['record']['payload']; due = _parse_date(p.get('due_date'))
        days = (today - due).days if due and due < today else 0
        out.append({'id': loan['record']['id'], 'title': p.get('book_title', ''), 'code': p.get('book_code', ''), 'borrower': p.get('borrower_name', ''), 'admission_no': p.get('borrower_admission_no', ''),
                    'issued': loan['record']['event_date'] or '', 'due': p.get('due_date', ''), 'days_overdue': days, 'fine': round(days * LIBRARY_FINE_PER_DAY, 2)})
    return sorted(out, key=lambda x: (-x['days_overdue'], x['due']))

@app.route('/library/overdue')
@roles_required('Administrator','Headteacher','Librarian')
def library_overdue():
    loans = _open_loans()
    return render_template('overdue.html', loans=loans, overdue=[x for x in loans if x['days_overdue']], fine_rate=LIBRARY_FINE_PER_DAY)

@app.route('/library/overdue/<int:record_id>/notice')
@roles_required('Administrator','Headteacher','Librarian')
def overdue_notice(record_id):
    loan = next((x for x in _open_loans() if x['id'] == record_id and x['days_overdue']), None)
    if not loan: abort(404)
    return render_template('overdue_notice.html', loan=loan, fine_rate=LIBRARY_FINE_PER_DAY, today=date.today().isoformat())

# -- absence alerts --------------------------------------------------------------------------------------
@app.route('/reports/absence-alerts')
@roles_required('Administrator','Proprietor','Accountant','Headteacher','Class Teacher','Subject Teacher','Teacher')
def absence_alerts():
    try: days = int(request.args.get('days', '14')); minimum = int(request.args.get('minimum', '3'))
    except ValueError: abort(400)
    if not 1 <= days <= 120 or not 1 <= minimum <= 60: abort(400)
    sc = class_scope(current_user())
    if sc is not None and not sc: abort(403)
    since = (date.today() - timedelta(days=days)).isoformat(); counts = {}
    for r in db().execute("SELECT student_id,class_name,event_date,payload_json FROM school_records WHERE module_key='attendance' AND event_date>=? AND student_id IS NOT NULL", (since,)).fetchall():
        if _payload_of(r).get('attendance_status') != 'Absent': continue
        if sc is not None and r['class_name'] not in sc: continue
        counts.setdefault(r['student_id'], []).append(r['event_date'])
    rows = []
    for sid, dates in counts.items():
        if len(dates) < minimum: continue
        s = db().execute("SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=? AND s.status='Active'", (sid,)).fetchone()
        if s: rows.append({'student': s, 'count': len(dates), 'last': max(dates), 'dates': sorted(dates)})
    rows.sort(key=lambda x: (-x['count'], x['student']['last_name']))
    return render_template('absence_alerts.html', rows=rows, days=days, minimum=minimum, since=since)

# -- printable timetable ---------------------------------------------------------------------------------
@app.route('/timetable/print')
@roles_required('Administrator','Headteacher','Class Teacher','Subject Teacher','Teacher')
def timetable_print():
    sc = class_scope(current_user())
    if sc is not None and not sc: abort(403)
    class_name = request.args.get('class_name', '').strip(); year = request.args.get('academic_year', '').strip(); term = request.args.get('term', '').strip()
    if class_name and sc is not None and class_name not in sc: abort(403)
    classes = [c['name'] for c in db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall() if sc is None or c['name'] in sc]
    grid = None; slots = []
    if class_name:
        cells = {}
        for r in _records('timetable'):
            p = r['payload']
            if r['class_name'] != class_name or (year and p.get('academic_year') != year) or (term and p.get('term') != term): continue
            slot = (p.get('start_time', ''), p.get('end_time', '')); cells.setdefault((slot, p.get('day')), []).append(p)
        slots = sorted({k[0] for k in cells})
        grid = [{'slot': sl, 'cells': [cells.get((sl, d), []) for d in ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday')]} for sl in slots]
    return render_template('timetable_print.html', classes=classes, class_name=class_name, year=year, term=term, grid=grid,
                           days=['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'])

# -- admissions: approval history and offer letter -------------------------------------------------------
def _record_admission_history(record_id, status, old_status):
    if status == old_status: return
    note = (db().execute("SELECT payload_json FROM school_records WHERE id=?", (record_id,)).fetchone() or {'payload_json': '{}'})['payload_json']
    db().execute('INSERT INTO admission_history(record_id,status,previous_status,changed_by,notes) VALUES(?,?,?,?,?)',
                 (record_id, status, old_status, current_user()['id'], _payload_of({'payload_json': note}).get('decision_notes', '')))
    db().commit()

def _admission_row(record_id):
    row = db().execute("SELECT * FROM school_records WHERE id=? AND module_key='admissions'", (record_id,)).fetchone()
    if not row: abort(404)
    return row

@app.route('/modules/admissions/<int:record_id>/history')
@roles_required('Administrator','Headteacher','Admissions Officer','Accountant')
def admission_history(record_id):
    row = _admission_row(record_id)
    history = db().execute('SELECT h.*,CASE WHEN u.super_admin=1 AND '+('0' if viewer_is_super() else '1')+' THEN \''+HIDDEN_NAME+'\' ELSE u.full_name END full_name FROM admission_history h LEFT JOIN users u ON u.id=h.changed_by WHERE h.record_id=? ORDER BY h.id', (record_id,)).fetchall()
    return render_template('admission_history.html', record=row, p=_payload_of(row), history=history)

@app.route('/modules/admissions/<int:record_id>/letter')
@roles_required('Administrator','Headteacher','Admissions Officer','Accountant')
def admission_letter(record_id):
    row = _admission_row(record_id); p = _payload_of(row)
    if row['status'] not in ('Accepted', 'Enrolled'): flash('An offer letter can only be printed for an accepted or enrolled applicant.', 'error'); return redirect(url_for('module_list', key='admissions'))
    audit('view', 'admissions', record_id, 'Opened admission letter')
    return render_template('admission_letter.html', record=row, p=p, today=date.today().isoformat())

# -- backup restore --------------------------------------------------------------------------------------
def _dump_sql():
    source = sqlite3.connect(DB_PATH, timeout=15); target = sqlite3.connect(':memory:')
    try:
        source.backup(target)
        return '\n'.join(target.iterdump())
    finally:
        source.close(); target.close()

RESTORE_REQUIRED_TABLES = {'users', 'students', 'classes', 'fees', 'school_records', 'audit_log'}

@app.route('/admin/restore', methods=['GET', 'POST'])
@super_only
def restore_backup():
    if request.method == 'POST':
        upload = request.files.get('backup_file')
        if request.form.get('confirm', '').strip() != 'RESTORE':
            flash('Type RESTORE in the confirmation box.', 'error'); return redirect(url_for('restore_backup'))
        if not upload or not upload.filename.lower().endswith('.sql'):
            flash('Choose a .sql backup file downloaded from this system.', 'error'); return redirect(url_for('restore_backup'))
        raw = upload.read(40 * 1024 * 1024 + 1)
        if len(raw) > 40 * 1024 * 1024: flash('The backup file is too large.', 'error'); return redirect(url_for('restore_backup'))
        try: text = raw.decode('utf-8')
        except UnicodeDecodeError: flash('That file is not a valid backup.', 'error'); return redirect(url_for('restore_backup'))
        temp = sqlite3.connect(':memory:')
        def authorizer(action, arg1, arg2, dbname, source):
            if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH): return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_PRAGMA and str(arg1).lower() != 'foreign_keys': return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        try:
            temp.set_authorizer(authorizer); temp.executescript(text); temp.set_authorizer(None)
            tables = {r[0] for r in temp.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if not RESTORE_REQUIRED_TABLES <= tables: raise ValueError('The file is missing school tables.')
            if temp.execute("SELECT COUNT(*) FROM users WHERE role='Administrator' AND active=1").fetchone()[0] < 1: raise ValueError('The backup has no active Administrator account.')
            if temp.execute('PRAGMA integrity_check').fetchone()[0] != 'ok': raise ValueError('The backup failed an integrity check.')
        except (sqlite3.Error, ValueError) as exc:
            temp.close(); flash(f'The file was not restored because it is not a valid school backup ({exc}). Nothing was changed.', 'error'); return redirect(url_for('restore_backup'))
        # Keep a safety copy of the current data before replacing it.
        safety_dir = os.path.join(document_upload_dir(), '_backups'); os.makedirs(safety_dir, exist_ok=True)
        safety = os.path.join(safety_dir, f"before_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sql")
        with open(safety, 'w', encoding='utf-8') as fh: fh.write(_dump_sql())
        destination = sqlite3.connect(DB_PATH, timeout=30)
        try: temp.backup(destination)
        finally: destination.close(); temp.close()
        init_db()
        try: audit('restore', 'database', None, f'Database restored from {upload.filename}. Safety copy: {os.path.basename(safety)}')
        except sqlite3.Error: pass
        session.clear()
        flash('The backup was restored. Please sign in again. A safety copy of the previous data was kept on the server.', 'success')
        return redirect(url_for('login'))
    return render_template('restore.html')

# ======================================================================================================
# Version 4 additions: SMS (Arkesel), email (SMTP) and mobile money (Paystack). All switched off until
# the school adds the settings described in integrations.py and INTEGRATIONS_SETUP.md.
# ======================================================================================================

MAX_MESSAGE_RECIPIENTS = 500
COMMS_ROLES = ('Administrator', 'Headteacher', 'Proprietor', 'Accountant')
PLACEHOLDERS = ('student', 'guardian', 'class', 'balance', 'school')
MOMO_PENDING = ('Initiating', 'Pending', 'OTP needed')


@app.context_processor
def _integration_flags():
    s = INT.status()
    return {'sms_ready': s['sms']['ready'], 'email_ready': s['email']['ready'], 'momo_ready': s['momo']['ready']}


def _log_message(channel, recipient, subject, body, ok, ref='', error='', student_id=None):
    u = current_user()
    db().execute('INSERT INTO message_log(channel,recipient,subject,body,status,provider_ref,error,student_id,sent_by) VALUES(?,?,?,?,?,?,?,?,?)',
                 (channel, recipient, (subject or '')[:200], body[:1000], 'Sent' if ok else 'Failed', ref, (error or '')[:300], student_id, u['id'] if u else None))


def _fill(template, values):
    """Replace {student}, {guardian}, {class}, {balance} and {school}. Anything else is left exactly as typed."""
    return re.sub(r'\{(' + '|'.join(PLACEHOLDERS) + r')\}', lambda m: str(values.get(m.group(1), '')), template)


def _audience_groups(audience, class_name='', student_id=None):
    """People to contact, one entry per phone number (a parent with several children gets one message)."""
    conn = db(); entries = []
    if audience == 'staff':
        for r in _records('staff'):
            p = r['payload']
            if p.get('employment_status') in ('Separated', 'Suspended'): continue
            entries.append({'name': p.get('full_name', r['title']), 'phone': INT.normalize_phone(p.get('phone')), 'email': p.get('email', '') if INT.valid_email(p.get('email')) else '',
                            'students': [], 'classes': [], 'balance': 0.0, 'student_id': None, 'key': f"staff-{r['id']}"})
    else:
        sql = "SELECT s.id,s.first_name,s.last_name,s.guardian_name,s.guardian_phone,s.guardian_email,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'"
        args = []
        if audience == 'class': sql += ' AND c.name=?'; args.append(class_name)
        elif audience == 'student': sql += ' AND s.id=?'; args.append(student_id)
        students = conn.execute(sql + ' ORDER BY s.last_name,s.first_name', args).fetchall()
        owing = {}
        if audience == 'owing':
            rows, _ = _arrears_data(class_name, '', '', True)
            owing = {r['student']['id']: r['balance'] for r in rows}
            students = [s for s in students if s['id'] in owing]
        for s in students:
            entries.append({'name': s['guardian_name'] or 'Parent/Guardian', 'phone': INT.normalize_phone(s['guardian_phone']), 'email': s['guardian_email'] if INT.valid_email(s['guardian_email']) else '',
                            'students': [f"{s['first_name']} {s['last_name']}"], 'classes': [s['class_name'] or ''], 'balance': owing.get(s['id'], 0.0), 'student_id': s['id'],
                            'key': ('p' + INT.normalize_phone(s['guardian_phone'])) if INT.normalize_phone(s['guardian_phone']) else f"s-{s['id']}"})
    groups = {}
    for e in entries:
        g = groups.setdefault(e['key'], dict(e, students=[], classes=[], balance=0.0))
        g['students'] += e['students']; g['classes'] += [c for c in e['classes'] if c and c not in g['classes']]; g['balance'] += e['balance']
        g['email'] = g['email'] or e['email']
    return list(groups.values())


def _group_values(g):
    return {'student': ' and '.join(g['students']), 'guardian': g['name'], 'class': ', '.join(g['classes']), 'balance': f"GHS {g['balance']:.2f}" if g['balance'] else '', 'school': 'Kings Gate International School'}


def _deliver(channel, targets, subject, template):
    """targets: groups. Sends and logs. Returns counts."""
    sent = failed = 0
    if channel in ('sms', 'both'):
        pairs = [(g['phone'], _fill(template, _group_values(g))) for g in targets if g['phone']]
        owners = [g for g in targets if g['phone']]
        if pairs:
            for person, (number, text), res in zip(owners, pairs, INT.send_sms(pairs)):
                _log_message('sms', number, '', text, res['ok'], res['ref'], res['error'], person.get('student_id'))
                sent += res['ok']; failed += (not res['ok'])
    if channel in ('email', 'both'):
        for person in targets:
            if not person['email']: continue
            text = _fill(template, _group_values(person)); subj = _fill(subject, _group_values(person))
            try: INT.send_email(person['email'], subj, text); _log_message('email', person['email'], subj, text, True, '', '', person.get('student_id')); sent += 1
            except INT.IntegrationError as exc: _log_message('email', person['email'], subj, text, False, '', str(exc), person.get('student_id')); failed += 1
    db().commit()
    return sent, failed


@app.route('/communications', methods=['GET', 'POST'])
@roles_required(*COMMS_ROLES)
def communications():
    conn = db()
    classes = [c['name'] for c in conn.execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall()]
    students = conn.execute("SELECT id,admission_no,first_name,last_name FROM students WHERE status='Active' ORDER BY last_name,first_name").fetchall()
    form = {'audience': 'class', 'channel': 'sms', 'class_name': '', 'student_id': '', 'subject': '', 'message': ''}
    preview = result = None
    if request.method == 'GET' and request.args.get('announcement', '').isdigit():
        row = conn.execute("SELECT * FROM school_records WHERE id=? AND module_key='announcements'", (int(request.args['announcement']),)).fetchone()
        if row:
            p = _payload_of(row); aud = p.get('audience', '')
            form.update(subject=p.get('announcement_title', ''), message=f"{p.get('announcement_title', '')}: {p.get('message', '')}"[:600],
                        audience='staff' if aud in ('All staff', 'Teachers') else 'class' if aud == 'Specific class' and p.get('class_name') else 'all', class_name=p.get('class_name', ''))
    if request.method == 'POST':
        form = {k: request.form.get(k, '').strip() for k in ('audience', 'channel', 'class_name', 'student_id', 'subject', 'message')}
        error = None
        if form['audience'] not in ('all', 'class', 'owing', 'student', 'staff'): error = 'Choose who should receive the message.'
        elif form['channel'] not in ('sms', 'email', 'both'): error = 'Choose how to send the message.'
        elif not form['message'] or len(form['message']) > 600: error = 'Write a message of up to 600 characters.'
        elif form['channel'] in ('email', 'both') and not form['subject']: error = 'Add an email subject.'
        elif form['channel'] in ('sms', 'both') and not INT.status()['sms']['ready']: error = 'SMS is not switched on yet. See Integrations.'
        elif form['channel'] in ('email', 'both') and not INT.status()['email']['ready']: error = 'Email is not switched on yet. See Integrations.'
        elif form['audience'] == 'class' and form['class_name'] not in classes: error = 'Choose a class.'
        elif form['audience'] == 'owing' and form['class_name'] and form['class_name'] not in classes: error = 'Choose a valid class.'
        elif form['audience'] == 'student' and not form['student_id'].isdigit(): error = 'Choose a student.'
        if error: flash(error, 'error')
        else:
            groups = _audience_groups(form['audience'], form['class_name'], int(form['student_id']) if form['student_id'].isdigit() else None)
            sms_t = [g for g in groups if g['phone']] if form['channel'] in ('sms', 'both') else []
            mail_t = [g for g in groups if g['email']] if form['channel'] in ('email', 'both') else []
            targets = [g for g in groups if (g in sms_t) or (g in mail_t)]
            sample = _fill(form['message'], _group_values(targets[0])) if targets else ''
            preview = {'people': len(groups), 'sms': len(sms_t), 'email': len(mail_t), 'skipped': len(groups) - len(targets), 'sample': sample, 'segments': INT.sms_segments(sample) if sample else 0}
            if len(targets) > MAX_MESSAGE_RECIPIENTS: flash(f'That is {len(targets)} people. Send to {MAX_MESSAGE_RECIPIENTS} or fewer at a time (choose one class).', 'error')
            elif request.form.get('action') == 'send':
                if request.form.get('confirm') != 'yes': flash('Tick the box to confirm you have checked the preview.', 'error')
                elif not targets: flash('Nobody in this group has a valid phone number or email address.', 'error')
                else:
                    sent, failed = _deliver(form['channel'], targets, form['subject'], form['message'])
                    audit('send', 'message', None, f"{form['channel']} to {form['audience']}: {sent} sent, {failed} failed")
                    result = {'sent': sent, 'failed': failed}
                    flash(f'{sent} message(s) sent, {failed} failed.', 'success' if not failed else 'warning')
    return render_template('communications.html', form=form, classes=classes, students=students, preview=preview, result=result, max_recipients=MAX_MESSAGE_RECIPIENTS)


@app.route('/communications/log')
@roles_required('Administrator', 'Headteacher')
def message_log_page():
    status_filter = request.args.get('status', '')
    sql = 'SELECT m.*,CASE WHEN u.super_admin=1 AND '+('0' if viewer_is_super() else '1')+' THEN \''+HIDDEN_NAME+'\' ELSE u.full_name END sender FROM message_log m LEFT JOIN users u ON u.id=m.sent_by'
    args = []
    if status_filter in ('Sent', 'Failed'): sql += ' WHERE m.status=?'; args.append(status_filter)
    rows = db().execute(sql + ' ORDER BY m.id DESC LIMIT 300', args).fetchall()
    return render_template('message_log.html', rows=rows, status_filter=status_filter)


@app.route('/reports/absence-alerts/<int:student_id>/sms', methods=['POST'])
@roles_required('Administrator', 'Proprietor', 'Accountant', 'Headteacher', 'Class Teacher', 'Subject Teacher', 'Teacher')
def absence_sms(student_id):
    s = db().execute("SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=? AND s.status='Active'", (student_id,)).fetchone()
    if not s: abort(404)
    sc = class_scope(current_user())
    if sc is not None and s['class_name'] not in sc: abort(403)
    back = redirect(_safe_back(url_for('absence_alerts')))
    phone = INT.normalize_phone(s['guardian_phone'])
    last = request.form.get('last', '')
    if not INT.status()['sms']['ready']: flash('SMS is not switched on yet.', 'error')
    elif not phone: flash('This student has no valid guardian phone number.', 'error')
    else:
        text = f"Dear {s['guardian_name'] or 'Parent/Guardian'}, {s['first_name']} {s['last_name']} has been absent from school" + (f" (last on {last})" if _parse_date(last) else '') + ". Please contact the school office. - Kings Gate International School"
        res = INT.send_sms([(phone, text)])[0]
        _log_message('sms', phone, '', text, res['ok'], res['ref'], res['error'], student_id); db().commit()
        audit('send', 'message', student_id, 'Absence SMS ' + ('sent' if res['ok'] else 'failed'))
        flash('Message sent to the guardian.' if res['ok'] else f"The message was not sent: {res['error']}", 'success' if res['ok'] else 'error')
    return back


def _safe_back(default):
    """Go back to the page the user came from, but only when it is on this same site."""
    ref = request.referrer or ''
    parts = urlparse(ref)
    if parts.netloc == request.host and parts.path.startswith('/'):
        return parts.path + ('?' + parts.query if parts.query else '')
    return default


def _send_receipt_sms(student, amount, receipt_no):
    """Best effort: a failed SMS must never undo a recorded payment."""
    try:
        phone = INT.normalize_phone(student['guardian_phone'])
        if not phone or not INT.status()['sms']['ready']: return False
        text = f"Kings Gate International School: we received GHS {amount:.2f} for {student['first_name']} {student['last_name']}. Receipt {receipt_no}. Thank you."
        res = INT.send_sms([(phone, text)])[0]
        _log_message('sms', phone, '', text, res['ok'], res['ref'], res['error'], student['id']); db().commit()
        return res['ok']
    except Exception:
        app.logger.exception('Receipt SMS failed')
        return False


# -- integrations status and test sends ------------------------------------------------------------------
@app.route('/admin/integrations')
@roles_required('Administrator')
def integrations_page():
    return render_template('integrations.html', st=INT.status(), bk=INT.backup_email_status(), bk_state=backup_mail_state(), webhook_url=request.url_root.rstrip('/') + '/webhooks/paystack')


@app.route('/admin/integrations/send-backup', methods=['POST'])
@roles_required('Administrator')
def integrations_send_backup():
    auto_backup(force=True)
    latest = sorted(f for f in os.listdir(backup_dir()) if re.fullmatch(r'school_\d{4}-\d{2}-\d{2}\.db', f))
    if not latest: flash('The backup could not be made. See the server log.', 'error')
    else:
        ok, msg = email_backup_file(os.path.join(backup_dir(), latest[-1]))
        audit('backup_email', 'database', None, 'Sent' if ok else 'Failed: ' + msg[:150])
        flash(msg, 'success' if ok else 'error')
    return redirect(url_for('integrations_page'))


@app.route('/admin/integrations/test-sms', methods=['POST'])
@roles_required('Administrator')
def integrations_test_sms():
    phone = INT.normalize_phone(request.form.get('phone', ''))
    if not phone: flash('Enter a valid Ghana mobile number, for example 0244123456.', 'error')
    else:
        try:
            text = 'Test message from the Kings Gate International School system.'
            res = INT.send_sms([(phone, text)])[0]
            _log_message('sms', phone, '', text, res['ok'], res['ref'], res['error']); db().commit()
            flash('Test SMS accepted by the provider.' if res['ok'] else f"The provider refused it: {res['error']}", 'success' if res['ok'] else 'error')
        except INT.IntegrationError as exc: flash(str(exc), 'error')
    return redirect(url_for('integrations_page'))


@app.route('/admin/integrations/test-email', methods=['POST'])
@roles_required('Administrator')
def integrations_test_email():
    to = request.form.get('email', '').strip()
    try:
        INT.send_email(to, 'Test email from the school system', 'This is a test message from the Kings Gate International School system.')
        _log_message('email', to, 'Test email', 'Test message', True); db().commit(); flash('Test email sent.', 'success')
    except INT.IntegrationError as exc:
        _log_message('email', to, 'Test email', 'Test message', False, '', str(exc)); db().commit(); flash(str(exc), 'error')
    return redirect(url_for('integrations_page'))


# -- mobile money ----------------------------------------------------------------------------------------
def _portal_linked_ids(user):
    conn = db()
    if user['role'] == 'Student': return [user['student_id']] if user['student_id'] else []
    ids = [r['student_id'] for r in conn.execute('SELECT student_id FROM parent_children WHERE user_id=?', (user['id'],)).fetchall()]
    return ids or ([user['student_id']] if user['student_id'] else [])


def _invoice_balance(conn, student_id, invoice_no):
    inv = conn.execute('''SELECT i.*,COALESCE((SELECT SUM(f.amount) FROM fees f WHERE f.student_id=i.student_id AND f.purpose=i.invoice_no),0) paid
                          FROM fee_invoices i WHERE i.invoice_no=? AND i.student_id=?''', (invoice_no, student_id)).fetchone()
    return (inv, round(max(0.0, float(inv['amount']) - float(inv['discount']) - float(inv['paid'])), 2)) if inv else (None, 0.0)


@app.route('/portal/pay', methods=['POST'])
@roles_required('Parent/Guardian', 'Student')
def portal_pay():
    user = current_user(); conn = db()
    sid_raw = request.form.get('student_id', '')
    if not sid_raw.isdigit() or int(sid_raw) not in _portal_linked_ids(user): abort(403)
    sid = int(sid_raw); back = redirect(url_for('portal', student_id=sid))
    if not INT.status()['momo']['ready']: flash('Paying by mobile money is not available yet. Please pay at the school office.', 'error'); return back
    inv, balance = _invoice_balance(conn, sid, request.form.get('invoice_no', ''))
    try: amount = round(float(request.form.get('amount', '')), 2)
    except ValueError: amount = 0
    phone = INT.normalize_phone(request.form.get('phone', ''))
    network = request.form.get('network', '') or INT.network_of(phone)
    student = conn.execute('SELECT * FROM students WHERE id=?', (sid,)).fetchone()
    email = student['guardian_email'] if INT.valid_email(student['guardian_email']) else os.environ.get('MOMO_FALLBACK_EMAIL', '').strip()
    if not inv: flash('Choose one of the invoices shown.', 'error')
    elif balance <= 0: flash('That invoice is already paid.', 'error')
    elif not math.isfinite(amount) or amount <= 0 or amount > balance + 0.004: flash(f'Enter an amount between GH₵ 0.01 and the balance of GH₵ {balance:.2f}.', 'error')
    elif not phone: flash('Enter a valid Ghana mobile money number, for example 0244123456.', 'error')
    elif network not in INT.NETWORK_NAMES: flash('Choose the mobile money network for this number.', 'error')
    elif not INT.valid_email(email): flash('The school has no email address on file for payments. Please pay at the school office.', 'error')
    elif conn.execute("SELECT 1 FROM momo_payments WHERE invoice_no=? AND status IN ('Initiating','Pending','OTP needed') AND created_at>=datetime('now','-15 minutes')", (inv['invoice_no'],)).fetchone():
        flash('A payment for this invoice is already waiting for approval on a phone. Approve it, or wait 15 minutes before trying again.', 'warning')
    else:
        ref = SCHOOL_CODE + '-MM-' + secrets.token_hex(6).upper()
        cur = conn.execute('INSERT INTO momo_payments(reference,student_id,invoice_no,amount,phone,network,status,provider,initiated_by) VALUES(?,?,?,?,?,?,?,?,?)',
                           (ref, sid, inv['invoice_no'], amount, phone, network, 'Initiating', 'paystack', user['id'])); conn.commit()
        try:
            res = INT.momo_charge(ref, amount, phone, email, network)
        except INT.IntegrationError as exc:
            conn.execute("UPDATE momo_payments SET status='Failed',message=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (str(exc)[:300], cur.lastrowid)); conn.commit()
            audit('momo_request', 'momo_payment', cur.lastrowid, 'Request failed'); flash(f'The payment could not be started: {exc}', 'error'); return back
        state = {'pending': 'Pending', 'otp': 'OTP needed', 'success': 'Pending', 'failed': 'Failed'}[res['status']]
        conn.execute('UPDATE momo_payments SET status=?,message=?,updated_at=CURRENT_TIMESTAMP WHERE id=?', (state, res['message'], cur.lastrowid)); conn.commit()
        audit('momo_request', 'momo_payment', cur.lastrowid, f'GHS {amount:.2f} on {inv["invoice_no"]}')
        if res['status'] == 'failed': flash('The payment was declined. Please try again or pay at the school office.', 'error')
        else: flash(res['message'] or 'Check your phone and approve the payment request. Your receipt appears here once the payment is confirmed.', 'success')
    return back


def _momo_settle(reference, amount_pesewas, currency):
    """Record a confirmed mobile money payment exactly once. Returns 'recorded', 'already', 'mismatch' or 'unknown'."""
    conn = db(); row = conn.execute('SELECT * FROM momo_payments WHERE reference=?', (reference,)).fetchone()
    if not row: return 'unknown'
    if row['status'] == 'Success': return 'already'
    if currency != 'GHS' or int(amount_pesewas) != int(round(float(row['amount']) * 100)):
        conn.execute("UPDATE momo_payments SET status='Mismatch',message=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (f'Provider reported {amount_pesewas} pesewas in {currency}; expected {int(round(float(row["amount"]) * 100))}.', row['id'])); conn.commit()
        audit('momo_mismatch', 'momo_payment', row['id'], 'Amount or currency did not match. Not recorded.'); return 'mismatch'
    if conn.execute("UPDATE momo_payments SET status='Success',updated_at=CURRENT_TIMESTAMP WHERE id=? AND status<>'Success'", (row['id'],)).rowcount != 1:
        conn.rollback(); return 'already'
    _, balance = _invoice_balance(conn, row['student_id'], row['invoice_no'])
    amount = round(float(row['amount']), 2)
    linked = amount <= balance + 0.004
    purpose = row['invoice_no'] if linked else f"Mobile money {reference}"
    note = f"Mobile money ({INT.NETWORK_NAMES.get(row['network'], 'mobile money')}) via Paystack, reference {reference}." + ('' if linked else f" Invoice {row['invoice_no']} was already paid or reduced, so this payment is not linked to it: please review.")
    receipt = SCHOOL_CODE + '-R-' + datetime.now().strftime('%Y%m%d%H%M%S') + '-' + secrets.token_hex(2).upper()
    cur = conn.execute('INSERT INTO fees(receipt_no,student_id,amount,payment_date,payment_method,purpose,received_by,notes) VALUES(?,?,?,?,?,?,?,?)',
                       (receipt, row['student_id'], amount, date.today().isoformat(), 'Mobile Money', purpose, 'Mobile money (Paystack)', note))
    conn.execute('UPDATE momo_payments SET fee_id=? WHERE id=?', (cur.lastrowid, row['id'])); conn.commit()
    audit('momo_received', 'fee', cur.lastrowid, f'{receipt} for {reference}')
    student = conn.execute('SELECT * FROM students WHERE id=?', (row['student_id'],)).fetchone()
    _send_receipt_sms(student, amount, receipt)
    return 'recorded'


def _momo_check(row):
    """Ask the provider about a pending payment and update it. Returns a short state word."""
    v = INT.momo_verify(row['reference'])
    if v['status'] == 'success': return _momo_settle(row['reference'], v['amount_pesewas'], v['currency'])
    if v['status'] in ('failed', 'abandoned', 'reversed'):
        db().execute("UPDATE momo_payments SET status='Failed',message=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND status<>'Success'", (f"Provider status: {v['status']}", row['id'])); db().commit()
        return 'failed'
    return 'waiting'


@app.route('/webhooks/paystack', methods=['POST'])
def paystack_webhook():
    raw = request.get_data()
    if not INT.webhook_signature_ok(raw, request.headers.get('X-Paystack-Signature', '')): abort(401)
    try: event = json.loads(raw)
    except ValueError: abort(400)
    data = (event or {}).get('data') or {}; reference = str(data.get('reference', ''))
    if event.get('event') == 'charge.success' and reference:
        _momo_settle(reference, data.get('amount') or 0, str(data.get('currency', '')))
    elif event.get('event') == 'charge.failed' and reference:
        db().execute("UPDATE momo_payments SET status='Failed',message=?,updated_at=CURRENT_TIMESTAMP WHERE reference=? AND status<>'Success'", (str(data.get('gateway_response', 'Payment failed'))[:300], reference)); db().commit()
    return {'ok': True}, 200


@app.route('/portal/pay/<int:payment_id>/check', methods=['POST'])
@roles_required('Parent/Guardian', 'Student')
def portal_pay_check(payment_id):
    row = db().execute('SELECT * FROM momo_payments WHERE id=?', (payment_id,)).fetchone()
    if not row or row['student_id'] not in _portal_linked_ids(current_user()): abort(404)
    try:
        state = _momo_check(row) if row['status'] in MOMO_PENDING else 'done'
        flash({'recorded': 'Payment confirmed. Your receipt is in the list below.', 'already': 'This payment is already recorded.', 'failed': 'The payment did not go through.',
               'waiting': 'Still waiting for approval on the phone.', 'done': 'This payment is already finished.', 'mismatch': 'The amount did not match. Please contact the school office.', 'unknown': 'Payment not found.'}[state], 'success' if state in ('recorded', 'already') else 'warning')
    except INT.IntegrationError as exc: flash(str(exc), 'error')
    return redirect(url_for('portal', student_id=row['student_id']))


@app.route('/fees/mobile-money')
@roles_required('Administrator', 'Accountant', 'Proprietor', 'Headteacher')
def momo_payments_page():
    rows = db().execute('''SELECT m.*,s.first_name,s.last_name,s.admission_no,f.receipt_no FROM momo_payments m JOIN students s ON s.id=m.student_id
                           LEFT JOIN fees f ON f.id=m.fee_id ORDER BY m.id DESC LIMIT 300''').fetchall()
    return render_template('momo_payments.html', rows=rows, can_verify=current_user()['role'] in ('Administrator', 'Accountant'), pending_states=MOMO_PENDING, names=INT.NETWORK_NAMES)


@app.route('/fees/mobile-money/<int:payment_id>/verify', methods=['POST'])
@roles_required('Administrator', 'Accountant')
def momo_verify_now(payment_id):
    row = db().execute('SELECT * FROM momo_payments WHERE id=?', (payment_id,)).fetchone()
    if not row: abort(404)
    try:
        state = _momo_check(row) if row['status'] in MOMO_PENDING else 'done'
        flash({'recorded': 'Payment confirmed and recorded.', 'already': 'Already recorded.', 'failed': 'The payment failed or was abandoned.', 'waiting': 'Still waiting for the payer to approve.', 'done': 'Nothing to check.', 'mismatch': 'Amount mismatch: not recorded. Contact the provider.', 'unknown': 'Not found.'}[state], 'success' if state in ('recorded', 'already') else 'warning')
    except INT.IntegrationError as exc: flash(str(exc), 'error')
    return redirect(url_for('momo_payments_page'))

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; form-action 'self'; "
       "frame-ancestors 'none'; base-uri 'self'; object-src 'none'")


# -- offline mode: pages kept on the device, changes queued offline and replayed on reconnect ---------------
OFFLINE_NO_KEEP = ('/login', '/logout', '/admin/', '/sync/', '/offline', '/private/')

def no_offline_copy():
    """Called by the page template when it shows one-time messages: such a page is not kept for offline use."""
    g.no_offline_copy = True; return ''
app.jinja_env.globals.update(no_offline_copy=no_offline_copy)

@app.route('/sync/token')
def sync_token():
    """A fresh form token for replaying changes made offline. Same-origin scripts only (browsers block other sites from reading it)."""
    u = current_user()
    if not u: return jsonify({'status': 'signin'}), 401
    if not session.get('csrf'): session['csrf'] = secrets.token_hex(32)
    resp = jsonify({'csrf': session['csrf'], 'user': u['id']}); resp.headers['Cache-Control'] = 'no-store'; return resp

@app.before_request
def offline_replay_guard():
    oid = request.headers.get('X-Offline-Id')
    if request.method != 'POST' or not oid: return None
    u = current_user()
    if not u: return jsonify({'status': 'signin'}), 401
    if request.headers.get('X-Offline-User') != str(u['id']):
        return jsonify({'status': 'error', 'messages': [['error', 'This change was made under a different account.']]}), 409
    if len(oid) > 80: abort(400)
    if db().execute('SELECT 1 FROM offline_sync WHERE id=?', (oid,)).fetchone():
        return jsonify({'status': 'duplicate'})
    g.offline_id = oid
    return None

@app.after_request
def offline_headers(response):
    oid = getattr(g, 'offline_id', None)
    if oid:
        flashes = session.pop('_flashes', []) if '_flashes' in session else []
        failed = response.status_code >= 400 or any(cat == 'error' for cat, _ in flashes) or (response.status_code == 200 and not flashes)
        status = 'error' if failed else 'ok'
        if response.status_code == 200 and not flashes: flashes = [['error', 'The form was shown again instead of being saved. Open the page and check the details.']]
        try:
            db().execute('INSERT OR IGNORE INTO offline_sync(id,user_id,path,status) VALUES(?,?,?,?)', (oid, current_user()['id'], request.path, status)); db().commit()
        except sqlite3.Error: pass
        if status == 'ok': audit('sync', 'offline', None, f'Saved a change made offline: {request.path}')
        out = jsonify({'status': status, 'messages': [list(f) for f in flashes], 'location': response.headers.get('Location', '')})
        return security_headers(out)
    u = current_user() if request.endpoint not in (None, 'static') else None
    if u and request.method == 'GET':
        response.headers['X-KG-User'] = str(u['id'])
        if (response.status_code == 200 and response.mimetype == 'text/html' and not getattr(g, 'no_offline_copy', False)
                and not request.path.startswith(OFFLINE_NO_KEEP)):
            response.headers['X-KG-Offline'] = 'keep'
    return response

@app.after_request
def security_headers(response):
    response.headers.setdefault('X-Content-Type-Options','nosniff')
    response.headers.setdefault('X-Frame-Options','DENY')
    response.headers.setdefault('Referrer-Policy','strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy','camera=(self), microphone=(), geolocation=()')
    response.headers.setdefault('Content-Security-Policy', CSP)
    response.headers.setdefault('Cross-Origin-Opener-Policy','same-origin')
    response.headers.setdefault('Cross-Origin-Resource-Policy','same-origin')
    if app.config['SESSION_COOKIE_SECURE']:
        response.headers.setdefault('Strict-Transport-Security','max-age=31536000; includeSubDomains')
    if session.get('user_id') or request.endpoint == 'login':
        response.headers['Cache-Control']='no-store, private'
    return response


# ---- automatic safety copies -------------------------------------------------------------------------
BACKUP_KEEP = 14
_last_backup_check = 0.0


def backup_dir():
    path = os.environ.get('SCHOOL_BACKUP_DIR') or os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), 'backups')
    os.makedirs(path, mode=0o700, exist_ok=True)
    try: os.chmod(path, 0o700)
    except OSError: pass
    return path


def auto_backup(force=False):
    """One consistent copy of the database per day, newest 14 kept. Returns the file name or None."""
    global _last_backup_check
    if os.environ.get('SCHOOL_AUTO_BACKUP', '1') == '0' and not force: return None
    if not os.path.exists(DB_PATH): return None
    _last_backup_check = time.time()
    folder = backup_dir(); target = os.path.join(folder, f"school_{date.today().isoformat()}.db")
    if os.path.exists(target) and not force: return None
    temp = target + '.partial'
    src = sqlite3.connect(DB_PATH, timeout=30)
    try:
        dst = sqlite3.connect(temp)
        try: src.backup(dst)
        finally: dst.close()
        os.replace(temp, target); os.chmod(target, 0o600)
    except (sqlite3.Error, OSError):
        app.logger.exception('Automatic backup failed')
        try: os.remove(temp)
        except OSError: pass
        return None
    finally: src.close()
    for old in sorted(f for f in os.listdir(folder) if re.fullmatch(r'school_\d{4}-\d{2}-\d{2}\.db', f))[:-BACKUP_KEEP]:
        try: os.remove(os.path.join(folder, old))
        except OSError: pass
    return os.path.basename(target)



# ---- encrypted backup by e-mail --------------------------------------------------------------------------
BACKUP_MAX_MAIL_BYTES = 20 * 1024 * 1024
_mail_lock = threading.Lock()


def _backup_mail_state_path(): return os.path.join(backup_dir(), 'email_state.json')


def backup_mail_state():
    try:
        with open(_backup_mail_state_path(), encoding='utf-8') as fh: return json.load(fh)
    except (OSError, ValueError): return {}


def _save_backup_mail_state(**changes):
    state = backup_mail_state(); state.update(changes)
    with open(_backup_mail_state_path(), 'w', encoding='utf-8') as fh: json.dump(state, fh)


def _encrypted_zip(path, password):
    """AES-256 password-protected zip of one backup file (opens in 7-Zip, WinZip, macOS Archive Utility 3rd-party tools)."""
    buf = _io.BytesIO()
    with pyzipper.AESZipFile(buf, 'w', compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as zf:
        zf.setpassword(password.encode('utf-8')); zf.setencryption(pyzipper.WZ_AES, nbits=256)
        with open(path, 'rb') as src: zf.writestr(os.path.basename(path), src.read())
    return buf.getvalue()


def email_backup_file(path):
    """E-mail one backup, encrypted. Returns (ok, message). The password is never logged or sent."""
    st = INT.backup_email_status()
    if not st['ready']: return False, 'Backup e-mail is not set up: ' + ', '.join(st['missing'])
    data = _encrypted_zip(path, os.environ['BACKUP_ZIP_PASSWORD'].strip())
    if len(data) > BACKUP_MAX_MAIL_BYTES:
        msg = 'The backup is larger than the 20 MB e-mail limit, so it was not e-mailed. Download it from the Administrator menu instead.'
        _save_backup_mail_state(last_error=msg, last_error_at=datetime.now().isoformat(timespec='seconds')); return False, msg
    day = os.path.basename(path)[7:17]
    try:
        INT.send_email(st['to'], f'School database backup {day}',
                       'The attached file is today\'s encrypted backup of the school database.\n\nIt is a password-protected zip (AES-256). Open it with 7-Zip or WinZip using the backup password set by the system administrator. '
                       'Keep it private: it contains student and guardian records. Do not forward it.',
                       (os.path.basename(path)[:-3] + '.zip', data, 'application/zip'))
    except INT.IntegrationError as exc:
        _save_backup_mail_state(last_error=str(exc), last_error_at=datetime.now().isoformat(timespec='seconds')); return False, str(exc)
    _save_backup_mail_state(last_sent_file=os.path.basename(path), last_sent_at=datetime.now().isoformat(timespec='seconds'), last_error='')
    return True, 'Encrypted backup e-mailed.'


def email_pending_backup():
    """Send the newest daily backup if it has not been e-mailed yet. Safe to call often."""
    if not os.environ.get('BACKUP_EMAIL_TO', '').strip() or not _mail_lock.acquire(blocking=False): return
    try:
        files = sorted(f for f in os.listdir(backup_dir()) if re.fullmatch(r'school_\d{4}-\d{2}-\d{2}\.db', f))
        if files and backup_mail_state().get('last_sent_file') != files[-1]:
            ok, msg = email_backup_file(os.path.join(backup_dir(), files[-1]))
            if not ok: app.logger.error('Backup e-mail not sent: %s', msg)
    except Exception:
        app.logger.exception('Backup e-mail failed')
    finally: _mail_lock.release()


@app.before_request
def _daily_backup():
    if time.time() - _last_backup_check > 3600 and request.endpoint not in ('static', 'health_check'):
        try:
            auto_backup()
            threading.Thread(target=email_pending_backup, daemon=True).start()
            _reminders_in_background()
        except Exception: app.logger.exception('Backup check failed')


def startup_checks():
    """Quick structural check of the database when the program starts. Problems are logged loudly."""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        try:
            result = conn.execute('PRAGMA quick_check').fetchone()[0]
        finally: conn.close()
        if result != 'ok': app.logger.error('DATABASE CHECK FAILED: %s. Restore the latest file in the backups folder.', result)
    except sqlite3.Error:
        app.logger.exception('Database check could not run')


@app.get('/healthz')
def health_check():
    # Lightweight platform health check; do not disclose database details.
    try:
        db().execute('SELECT 1').fetchone()
        return {'status': 'ok'}, 200
    except Exception:
        app.logger.exception('Health check failed')
        return {'status': 'unavailable'}, 503

@app.errorhandler(403)
def forbidden(_): return render_template('error.html', code=403, message='Your account does not have permission to view this page.'),403
# -- teacher-parent messages -----------------------------------------------------------------------------
MESSAGE_LEADERS = ('Administrator', 'Proprietor', 'Headteacher', 'Accountant')
PORTAL_ROLES = ('Parent/Guardian', 'Student')

def can_message(user=None):
    user = user or current_user()
    if not user: return False
    if user['role'] in PORTAL_ROLES or user['role'] in MESSAGE_LEADERS: return True
    return user['role'] in TEACHER_ROLES and bool(class_scope(user))

def _shown_name(row_name, is_super):
    return HIDDEN_NAME if is_super and not viewer_is_super() else row_name

def _conversation_scope(user):
    """SQL condition and arguments for the conversations this user may read."""
    if user['role'] in PORTAL_ROLES: return 'c.parent_user_id=?', [user['id']]
    if user['role'] in MESSAGE_LEADERS: return '1=1', []
    sc = class_scope(user) if user['role'] in TEACHER_ROLES else None
    if not sc: return '0=1', []
    return f'cl.name IN {_in(sc)}', list(sc)

def _conversations_for(user, conversation_id=None):
    where, args = _conversation_scope(user)
    if conversation_id is not None: where += ' AND c.id=?'; args = args + [conversation_id]
    sql = f'''SELECT c.*, s.first_name, s.last_name, s.admission_no, s.guardian_phone, cl.name class_name, p.full_name parent_name, p.role parent_role,
              (SELECT COUNT(*) FROM conversation_messages m WHERE m.conversation_id=c.id AND m.sender_id<>?
                 AND m.id>COALESCE((SELECT last_read_id FROM conversation_reads r WHERE r.conversation_id=c.id AND r.user_id=?),0)) unread,
              (SELECT body FROM conversation_messages m WHERE m.conversation_id=c.id ORDER BY m.id DESC LIMIT 1) last_body
              FROM conversations c JOIN students s ON s.id=c.student_id LEFT JOIN classes cl ON cl.id=s.class_id JOIN users p ON p.id=c.parent_user_id
              WHERE {where} ORDER BY c.last_at DESC, c.id DESC LIMIT 300'''
    return db().execute(sql, [user['id'], user['id']] + args).fetchall()

def unread_message_count():
    u = current_user()
    if not u or not can_message(u): return 0
    try: return sum(1 for r in _conversations_for(u) if r['unread'])
    except sqlite3.Error: return 0
app.jinja_env.globals.update(unread_message_count=unread_message_count, can_message=can_message)

def _mark_read(conversation_id, user_id):
    last = db().execute('SELECT MAX(id) FROM conversation_messages WHERE conversation_id=?', (conversation_id,)).fetchone()[0] or 0
    db().execute('INSERT INTO conversation_reads(conversation_id,user_id,last_read_id) VALUES(?,?,?) ON CONFLICT(conversation_id,user_id) DO UPDATE SET last_read_id=excluded.last_read_id',
                 (conversation_id, user_id, last))

def _clean_message(subject_required=True):
    subject = ' '.join(request.form.get('subject', '').split())[:150]
    body = request.form.get('body', '').strip()[:4000]
    if subject_required and len(subject) < 3: raise ValueError('Give the message a short subject.')
    if not body: raise ValueError('Write a message before sending.')
    return subject, body

def _staff_students(user):
    sc = class_scope(user) if user['role'] in TEACHER_ROLES else None
    sql = "SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'"
    args = []
    if sc is not None: sql += f' AND c.name IN {_in(sc)}'; args = list(sc)
    return db().execute(sql + ' ORDER BY c.id,s.last_name,s.first_name', args).fetchall()

def _parent_accounts(student_id):
    return db().execute("""SELECT id,full_name FROM users WHERE active=1 AND role='Parent/Guardian'
                           AND (id IN (SELECT user_id FROM parent_children WHERE student_id=?) OR student_id=?) ORDER BY id""", (student_id, student_id)).fetchall()

@app.route('/messages', methods=['GET', 'POST'])
@login_required
def messages_inbox():
    user = current_user()
    if not can_message(user): abort(403)
    portal = user['role'] in PORTAL_ROLES
    conn = db()
    if portal:
        ids = _portal_linked_ids(user)
        choices = conn.execute(f"SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id IN {_in(ids)} ORDER BY s.first_name", ids).fetchall() if ids else []
    else:
        choices = _staff_students(user)
    if request.method == 'POST':
        try:
            sid = request.form.get('student_id', '')
            if not sid.isdigit() or int(sid) not in {c['id'] for c in choices}: raise ValueError('Choose a pupil from the list.')
            subject, body = _clean_message()
            sid = int(sid)
            recipients = [user['id']] if portal else [p['id'] for p in _parent_accounts(sid)]
            if not recipients: raise ValueError("This pupil's parent does not have a portal account yet. Send an SMS from Send messages, or create a parent account in User access.")
            first = None
            for parent_id in recipients:
                cur = conn.execute('INSERT INTO conversations(student_id,parent_user_id,subject,started_by) VALUES(?,?,?,?)', (sid, parent_id, subject, user['id']))
                conn.execute('INSERT INTO conversation_messages(conversation_id,sender_id,body) VALUES(?,?,?)', (cur.lastrowid, user['id'], body))
                _mark_read(cur.lastrowid, user['id']); first = first or cur.lastrowid
            conn.commit(); audit('create', 'conversation', first, f'Message about pupil {sid}: {subject}')
            flash('Message sent.' if len(recipients) == 1 else f'Message sent to {len(recipients)} parent accounts.', 'success')
            return redirect(url_for('conversation_view', conversation_id=first))
        except ValueError as exc:
            flash(str(exc), 'error')
    rows = _conversations_for(user)
    show = request.args.get('show', '')
    if show == 'unread': rows = [r for r in rows if r['unread']]
    return render_template('messages.html', rows=rows, choices=choices, portal=portal, show=show,
                           preselect=request.args.get('student_id', ''))

@app.route('/messages/<int:conversation_id>', methods=['GET', 'POST'])
@login_required
def conversation_view(conversation_id):
    user = current_user()
    if not can_message(user): abort(403)
    found = _conversations_for(user, conversation_id)
    if not found: abort(404)
    conv = found[0]; conn = db()
    if request.method == 'POST':
        try:
            _, body = _clean_message(subject_required=False)
            conn.execute('INSERT INTO conversation_messages(conversation_id,sender_id,body) VALUES(?,?,?)', (conversation_id, user['id'], body))
            conn.execute('UPDATE conversations SET last_at=CURRENT_TIMESTAMP WHERE id=?', (conversation_id,))
            _mark_read(conversation_id, user['id']); conn.commit()
            note = ''
            if user['role'] not in PORTAL_ROLES and request.form.get('alert') == '1' and conv['guardian_phone']:
                text = f"Kings Gate International School: you have a new message about {conv['first_name']} in the parent portal. Sign in to read it."
                res = send_whatsapp_or_sms(request.form.get('channel', 'sms'), [(conv['guardian_phone'], text)])[0]
                _log_message(res.get('channel', 'sms'), conv['guardian_phone'], 'Portal message alert', text, res['ok'], res.get('ref', ''), res.get('error', ''))
                conn.commit(); note = ' The parent was alerted by text.' if res['ok'] else ' The text alert could not be sent: ' + str(res.get('error', ''))
            flash('Reply sent.' + note, 'success')
            return redirect(url_for('conversation_view', conversation_id=conversation_id))
        except ValueError as exc:
            flash(str(exc), 'error')
    msgs = conn.execute('SELECT m.*,u.full_name,u.role,u.super_admin FROM conversation_messages m LEFT JOIN users u ON u.id=m.sender_id WHERE m.conversation_id=? ORDER BY m.id', (conversation_id,)).fetchall()
    items = [{'mine': m['sender_id'] == user['id'], 'name': _shown_name(m['full_name'] or 'School office', m['super_admin']), 'role': m['role'],
              'body': m['body'], 'at': m['created_at']} for m in msgs]
    _mark_read(conversation_id, user['id']); conn.commit()
    return render_template('conversation.html', c=conv, items=items, portal=user['role'] in PORTAL_ROLES)


# -- lesson plans, class notes and assignments ----------------------------------------------------------
TEACHING_ROLES = {'Administrator', 'Proprietor', 'Headteacher', 'Class Teacher', 'Subject Teacher', 'Teacher'}
PLAN_APPROVERS = ('Administrator', 'Headteacher')
MODULES['lesson-plans'] = {'label': 'Lesson plans', 'roles': set(TEACHING_ROLES), 'class_scoped': True,
  'description': 'Weekly lesson plans (lesson notes) in the standards-based curriculum layout. Teachers write a plan and set it to Submitted; the headteacher approves it or returns it with a comment. Approved plans are locked.',
  'fields': [('class_name', 'Class', 'class', True), ('subject_name', 'Subject', 'text', True), ('week_ending', 'Week ending', 'date', True),
             ('academic_year', 'Academic year', 'text', True), ('term', 'Term', 'select:Term 1|Term 2|Term 3', True),
             ('strand', 'Strand', 'text', True), ('sub_strand', 'Sub-strand', 'text', False), ('content_standard', 'Content standard', 'text', False),
             ('indicators', 'Indicators', 'textarea', False), ('core_competencies', 'Core competencies', 'text', False),
             ('resources', 'Teaching and learning resources', 'textarea', False), ('activities', 'Lesson activities (starter, main, reflection)', 'textarea', True),
             ('assessment', 'Assessment', 'textarea', False), ('teacher_name', 'Teacher', 'text', False),
             ('plan_status', 'Status', 'select:Draft|Submitted|Approved|Returned', True), ('head_comment', 'Headteacher comment', 'textarea', False)]}
MODULES['class-work'] = {'label': 'Class notes & assignments', 'roles': set(TEACHING_ROLES), 'class_scoped': True,
  'description': 'Notes and assignments for a class. Items set to Published appear in the parent and pupil portal for that class.',
  'fields': [('class_name', 'Class', 'class', True), ('subject_name', 'Subject', 'text', True), ('work_type', 'Type', 'select:Assignment|Class notes', True),
             ('title', 'Title', 'text', True), ('details', 'Notes or instructions', 'textarea', True), ('link', 'Link to material (optional)', 'text', False),
             ('date_given', 'Date given', 'date', True), ('due_date', 'Due date (assignments)', 'date', False), ('max_score', 'Marks (optional)', 'number', False),
             ('publish_status', 'Show in portal', 'select:Published|Hidden', True)]}
CLASS_SCOPED_KEYS.update({'lesson-plans', 'class-work'})

def _prior_payload(record_id):
    if not record_id: return {}
    row = db().execute('SELECT payload_json FROM school_records WHERE id=?', (record_id,)).fetchone()
    try: return json.loads(row['payload_json']) if row else {}
    except (ValueError, TypeError): return {}

def _gap_validate(key, payload, record_id):
    user = current_user()
    _ssnit_validate(key, payload)
    _gra_validate(key, payload)
    if key == 'lesson-plans':
        prior = _prior_payload(record_id)
        status, before = payload.get('plan_status'), prior.get('plan_status')
        if user['role'] not in PLAN_APPROVERS:
            if before == 'Approved': raise ValueError('This plan has been approved and is locked. Ask the headteacher to return it if it needs changes.')
            if status in ('Approved', 'Returned') and status != before:
                raise ValueError('Only the headteacher can approve or return a lesson plan. Set it to Submitted when it is ready.')
            payload['head_comment'] = prior.get('head_comment', '')
        if status == 'Returned' and not payload.get('head_comment'):
            raise ValueError('Add a comment saying what to change before returning a plan.')
        if status == 'Approved':
            payload['approved_by'] = prior.get('approved_by') if before == 'Approved' else (HIDDEN_NAME if viewer_is_super() else user['full_name'])
            payload['approved_on'] = prior.get('approved_on') if before == 'Approved' else date.today().isoformat()
        if not payload.get('teacher_name'):
            payload['teacher_name'] = prior.get('teacher_name') or (HIDDEN_NAME if viewer_is_super() else user['full_name'])
        payload['event_date'] = payload['week_ending']
    elif key == 'class-work':
        link = payload.get('link', '')
        if link and not re.match(r'https?://\S+$', link): raise ValueError('The link must start with http:// or https://')
        if payload.get('work_type') == 'Assignment':
            if not payload.get('due_date'): raise ValueError('Give the assignment a due date.')
            if payload['due_date'] < payload['date_given']: raise ValueError('The due date cannot be before the date given.')
        payload['event_date'] = payload['date_given']

def _portal_class_work(class_name):
    out = []
    if not class_name: return out
    for row in db().execute("SELECT * FROM school_records WHERE module_key='class-work' AND class_name=? ORDER BY COALESCE(event_date,created_at) DESC,id DESC LIMIT 60", (class_name,)).fetchall():
        try: p = json.loads(row['payload_json'])
        except (ValueError, TypeError): continue
        if p.get('publish_status') == 'Published': out.append(p)
    return out


# -- two-step sign-in (authenticator app codes, RFC 6238) ---------------------------------------------
import base64 as _b64, hmac as _hmac, struct as _struct
from markupsafe import Markup

def totp_code(secret, step):
    key = _b64.b32decode(secret + '=' * (-len(secret) % 8))
    h = _hmac.new(key, _struct.pack('>Q', step), hashlib.sha1).digest()
    o = h[-1] & 15
    return '%06d' % ((_struct.unpack('>I', h[o:o + 4])[0] & 0x7fffffff) % 1000000)

def totp_check(secret, code, last_step=0):
    """The time step the code belongs to (within one step either side), or None. A step already used is refused."""
    code = re.sub(r'\D', '', code or '')
    if len(code) != 6 or not secret: return None
    now = int(time.time() // 30)
    for step in (now - 1, now, now + 1):
        if step > (last_step or 0) and _hmac.compare_digest(totp_code(secret, step), code): return step
    return None

def qr_svg(text, size=220):
    from reportlab.graphics.barcode.qr import QrCodeWidget
    w = QrCodeWidget(text); w.qr.make()
    n = w.qr.getModuleCount(); border = 4; total = n + 2 * border
    rects = ''.join(f'<rect x="{c + border}" y="{r + border}" width="1" height="1"/>'
                    for r, row in enumerate(w.qr.modules) for c, dark in enumerate(row) if dark)
    return Markup(f'<svg class="qr" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" width="{size}" height="{size}" role="img" aria-label="QR code">'
                  f'<rect width="{total}" height="{total}" fill="#fff"/><g fill="#000">{rects}</g></svg>')

def _hash_code(code): return hashlib.sha256(re.sub(r'[^A-Z0-9]', '', code.upper()).encode()).hexdigest()

def _new_recovery_codes():
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    codes = ['-'.join(''.join(secrets.choice(alphabet) for _ in range(4)) for _ in range(2)) for _ in range(8)]
    return codes, json.dumps([_hash_code(c) for c in codes])

def _use_recovery_code(user, code):
    try: stored = json.loads(user['recovery_json'] or '[]')
    except (ValueError, TypeError): stored = []
    h = _hash_code(code or '')
    if len(re.sub(r'[^A-Z0-9]', '', (code or '').upper())) != 8 or h not in stored: return False
    stored.remove(h)
    db().execute('UPDATE users SET recovery_json=? WHERE id=?', (json.dumps(stored), user['id'])); return True

def _finish_sign_in(user):
    session.clear(); session.permanent = True; session['user_id'] = user['id']; session['pwv'] = _pw_fingerprint(user['password_hash']); session['csrf'] = secrets.token_hex(32)
    audit('login', 'user', user['id'], 'Successful sign-in')
    return redirect(url_for('change_password') if user['must_change_password'] else home_url(user))

@app.route('/login/two-step', methods=['GET', 'POST'])
def login_two_step():
    uid, started = session.get('pending_2fa'), session.get('pending_at', 0)
    if not uid or time.time() - started > 300:
        session.clear(); flash('Sign in again to continue.', 'warning'); return redirect(url_for('login'))
    conn = db(); user = conn.execute('SELECT * FROM users WHERE id=? AND active=1', (uid,)).fetchone()
    if not user or not user['totp_on']: session.clear(); return redirect(url_for('login'))
    if request.method == 'POST':
        code = request.form.get('code', '').strip()[:40]
        step = totp_check(user['totp_secret'], code, user['totp_last'])
        if step:
            conn.execute('UPDATE users SET totp_last=? WHERE id=?', (step, uid)); conn.commit()
            return _finish_sign_in(user)
        if _use_recovery_code(user, code):
            conn.commit(); flash('You signed in with a recovery code. That code cannot be used again.', 'warning')
            return _finish_sign_in(user)
        session['pending_tries'] = session.get('pending_tries', 0) + 1
        if session['pending_tries'] >= 5:
            session.clear(); flash('Too many wrong codes. Sign in again.', 'error'); return redirect(url_for('login'))
        flash('That code is not right. Check the time on your phone and try the newest code.', 'error')
    return render_template('two_step_verify.html')

@app.route('/account/two-step', methods=['GET', 'POST'])
@login_required
def two_step_setup():
    user = current_user(); conn = db(); codes = None
    if request.method == 'POST':
        action = request.form.get('action', '')
        if action == 'enable' and not user['totp_on']:
            secret = session.get('totp_setup')
            step = totp_check(secret, request.form.get('code', ''))
            if not secret or not step: flash('That code did not match. Scan the QR code again and enter the newest 6-digit code.', 'error')
            else:
                codes, stored = _new_recovery_codes()
                conn.execute('UPDATE users SET totp_secret=?,totp_on=1,totp_last=?,recovery_json=? WHERE id=?', (secret, step, stored, user['id'])); conn.commit()
                session.pop('totp_setup', None); audit('update', 'user', user['id'], 'Turned on two-step sign-in')
                flash('Two-step sign-in is on. Keep the recovery codes below somewhere safe.', 'success')
        elif action in ('disable', 'codes') and user['totp_on']:
            if not check_password_hash(user['password_hash'], request.form.get('password', '')[:1024]):
                flash('Your password is not correct.', 'error')
            elif action == 'disable':
                conn.execute('UPDATE users SET totp_secret=NULL,totp_on=0,totp_last=0,recovery_json=NULL WHERE id=?', (user['id'],)); conn.commit()
                audit('update', 'user', user['id'], 'Turned off two-step sign-in'); flash('Two-step sign-in is off.', 'success')
                return redirect(url_for('two_step_setup'))
            else:
                codes, stored = _new_recovery_codes()
                conn.execute('UPDATE users SET recovery_json=? WHERE id=?', (stored, user['id'])); conn.commit()
                audit('update', 'user', user['id'], 'New two-step recovery codes'); flash('New recovery codes made. The old ones no longer work.', 'success')
        user = conn.execute('SELECT * FROM users WHERE id=?', (user['id'],)).fetchone()
    qr = secret = None
    if not user['totp_on']:
        secret = session.get('totp_setup')
        if not secret: secret = _b64.b32encode(secrets.token_bytes(20)).decode().rstrip('='); session['totp_setup'] = secret
        from urllib.parse import quote
        uri = f"otpauth://totp/{quote('Kings Gate School')}:{quote(user['username'])}?secret={secret}&issuer={quote('Kings Gate School')}&digits=6&period=30"
        qr = qr_svg(uri)
    try: left = len(json.loads(user['recovery_json'] or '[]'))
    except (ValueError, TypeError): left = 0
    return render_template('two_step_setup.html', on=bool(user['totp_on']), qr=qr, secret=secret, codes=codes, codes_left=left)

@app.route('/users/<int:user_id>/two-step-reset', methods=['POST'])
@roles_required('Administrator')
def user_two_step_reset(user_id):
    u = db().execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
    if not u or (is_super_admin(u) and not viewer_is_super()): abort(404)
    if u['id'] != current_user()['id'] and _guard_admin_account(u): flash('Your account cannot change another Administrator account.', 'error')
    else:
        db().execute('UPDATE users SET totp_secret=NULL,totp_on=0,totp_last=0,recovery_json=NULL WHERE id=?', (user_id,)); db().commit()
        audit('update', 'user', user_id, f"Reset two-step sign-in for {u['username']}")
        flash(f"Two-step sign-in removed for {u['full_name']}. They can sign in with their password and set it up again.", 'success')
    return redirect(url_for('users'))


# -- GES attendance register -----------------------------------------------------------------------------
REGISTER_MARKS = {'Present': '✓', 'Late': 'L', 'Absent': '✗', 'Authorised absence': 'E'}

def _register_data(class_name, month):
    y, m = int(month[:4]), int(month[5:])
    first = date(y, m, 1); days = []
    d = first
    while d.month == m:
        if d.weekday() < 5: days.append(d)
        d += timedelta(days=1)
    conn = db()
    pupils = conn.execute("SELECT s.id,s.admission_no,s.first_name,s.last_name,s.gender FROM students s JOIN classes c ON c.id=s.class_id WHERE c.name=? AND s.status='Active' ORDER BY s.gender DESC,s.last_name,s.first_name", (class_name,)).fetchall()
    marks = {}
    for row in conn.execute("SELECT student_id,event_date,payload_json FROM school_records WHERE module_key='attendance' AND class_name=? AND event_date LIKE ?", (class_name, month + '-%')).fetchall():
        try: st = json.loads(row['payload_json']).get('attendance_status')
        except (ValueError, TypeError): continue
        marks[(row['student_id'], row['event_date'])] = st
    open_days = {d for (_, d) in marks}
    rows = []
    for p in pupils:
        cells = [marks.get((p['id'], d.isoformat())) for d in days]
        present = sum(1 for c in cells if c in ('Present', 'Late')); absent = sum(1 for c in cells if c == 'Absent'); excused = sum(1 for c in cells if c == 'Authorised absence')
        marked = present + absent + excused
        rows.append({'p': p, 'cells': cells, 'present': present, 'absent': absent, 'excused': excused, 'pct': round(present * 100 / marked) if marked else None})
    day_totals = [sum(1 for r in rows if r['cells'][i] in ('Present', 'Late')) for i in range(len(days))]
    return days, rows, day_totals, open_days

@app.route('/attendance/register')
@roles_required('Administrator', 'Proprietor', 'Accountant', 'Headteacher', 'Class Teacher', 'Subject Teacher', 'Teacher')
def attendance_register():
    user = current_user(); sc = class_scope(user)
    classes = [r['name'] for r in db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall() if sc is None or r['name'] in sc]
    if sc is not None and not classes: abort(403)
    class_name = request.args.get('class_name', '').strip() or (classes[0] if classes else '')
    month = request.args.get('month', date.today().strftime('%Y-%m')).strip()
    if class_name and class_name not in classes: abort(403)
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month): abort(400)
    days, rows, day_totals, open_days = _register_data(class_name, month) if class_name else ([], [], [], set())
    label = datetime.strptime(month + '-01', '%Y-%m-%d').strftime('%B %Y')
    if request.args.get('format') == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, PatternFill
        wb = Workbook(); ws = wb.active; ws.title = 'Register'
        ws.append(['KINGS GATE INTERNATIONAL SCHOOL']); ws.append([f'Attendance register · {class_name} · {label}']); ws.append([])
        ws.append(['#', 'Admission no.', 'Pupil', 'Sex'] + [d.strftime('%a %d') for d in days] + ['Present', 'Absent', 'Excused', '%'])
        for c in ws[4]: c.font = Font(bold=True); c.alignment = Alignment(horizontal='center', text_rotation=90 if c.column > 4 and c.column <= 4 + len(days) else 0)
        short = {'Present': 'P', 'Late': 'L', 'Absent': 'A', 'Authorised absence': 'E'}
        for i, r in enumerate(rows, 1):
            ws.append([i, r['p']['admission_no'], f"{r['p']['last_name']}, {r['p']['first_name']}", (r['p']['gender'] or '')[:1]]
                      + [short.get(c, '') for c in r['cells']] + [r['present'], r['absent'], r['excused'], r['pct'] if r['pct'] is not None else ''])
        ws.append(['', '', 'Present each day', ''] + day_totals)
        grey = PatternFill('solid', fgColor='EEEEEE')
        for j, d in enumerate(days):
            if d.isoformat() not in open_days:
                for row in ws.iter_rows(min_row=5, max_row=4 + len(rows), min_col=5 + j, max_col=5 + j):
                    for cell in row: cell.fill = grey
        ws.column_dimensions['C'].width = 28
        ws.append([]); ws.append(['Key: P present, L late, A absent, E excused (authorised). Grey columns: no register taken.'])
        out = io.BytesIO(); wb.save(out); out.seek(0)
        return send_file(out, as_attachment=True, download_name=f"register-{class_name.replace(' ', '-')}-{month}.xlsx",
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return render_template('attendance_register.html', classes=classes, class_name=class_name, month=month, label=label, days=days, rows=rows,
                           day_totals=day_totals, open_days=open_days, marks=REGISTER_MARKS)


# -- annual school census --------------------------------------------------------------------------------
def census_level(class_name):
    r = class_rank(class_name)
    if r is None: return 'Other'
    if r < 10: return 'Pre-school (Creche, Nursery, KG)'
    if r <= 16: return 'Primary (Basic 1-6)'
    return 'JHS (Basic 7-9)'

CENSUS_LEVELS = ['Pre-school (Creche, Nursery, KG)', 'Primary (Basic 1-6)', 'JHS (Basic 7-9)', 'Other']

def census_data():
    conn = db(); today = date.today()
    year_start = date(today.year if today.month >= 9 else today.year - 1, 9, 1)
    classes = conn.execute('SELECT id,name FROM classes WHERE active=1').fetchall()
    classes = sorted(classes, key=lambda c: (class_rank(c['name']) is None, class_rank(c['name']) or 0, c['name']))
    pupils = conn.execute("SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'").fetchall()
    by_class = []
    for c in classes:
        ps = [p for p in pupils if p['class_id'] == c['id']]
        by_class.append({'name': c['name'], 'level': census_level(c['name']), 'boys': sum(p['gender'] == 'Male' for p in ps),
                         'girls': sum(p['gender'] == 'Female' for p in ps), 'total': len(ps),
                         'boarders': sum((p['residence'] or '') == 'Boarding' for p in ps)})
    levels = []
    for lv in CENSUS_LEVELS:
        cs = [c for c in by_class if c['level'] == lv]
        if cs: levels.append({'name': lv, 'classes': cs, 'boys': sum(c['boys'] for c in cs), 'girls': sum(c['girls'] for c in cs), 'total': sum(c['total'] for c in cs)})
    # ages on 1 September of the school year, by level and sex
    ages = {}
    for p in pupils:
        lv = census_level(p['class_name'])
        try:
            b = date.fromisoformat(p['dob']); age = year_start.year - b.year - ((year_start.month, year_start.day) < (b.month, b.day))
        except (TypeError, ValueError): age = None
        key = 'Unknown' if age is None else (f'{age}' if 2 <= age <= 18 else ('Under 2' if age < 2 else 'Over 18'))
        cell = ages.setdefault(key, {l: {'Male': 0, 'Female': 0} for l in CENSUS_LEVELS})
        if p['gender'] in ('Male', 'Female'): cell[lv][p['gender']] += 1
    order = lambda k: (-1 if k == 'Under 2' else 99 if k == 'Over 18' else 100 if k == 'Unknown' else int(k))
    age_rows = [{'age': k, 'cells': ages[k]} for k in sorted(ages, key=order)]
    new_admissions = [p for p in pupils if (p['admission_date'] or '') >= year_start.isoformat()]
    staff = []
    for r in _records('staff'):
        p = r['payload']
        if p.get('employment_status', 'Active') in ('Active', 'On leave'): staff.append(p)
    def count(pred): return {'Male': sum(1 for s in staff if pred(s) and s.get('gender') == 'Male'), 'Female': sum(1 for s in staff if pred(s) and s.get('gender') == 'Female'),
                             'all': sum(1 for s in staff if pred(s))}
    teaching = lambda s: s.get('staff_type') == 'Teaching' or (not s.get('staff_type') and 'teach' in (s.get('position') or '').lower())
    staff_rows = [('Teaching staff', count(teaching)), ('  of whom trained', count(lambda s: teaching(s) and s.get('trained') == 'Trained')),
                  ('  of whom untrained', count(lambda s: teaching(s) and s.get('trained') == 'Untrained')),
                  ('Non-teaching staff', count(lambda s: not teaching(s))), ('All staff', count(lambda s: True))]
    teachers = staff_rows[0][1]['all']
    totals = {'boys': sum(p['gender'] == 'Male' for p in pupils), 'girls': sum(p['gender'] == 'Female' for p in pupils), 'total': len(pupils),
              'no_gender': sum(p['gender'] not in ('Male', 'Female') for p in pupils), 'no_dob': sum(not p['dob'] for p in pupils),
              'boarders': sum((p['residence'] or '') == 'Boarding' for p in pupils), 'day': sum((p['residence'] or '') == 'Day' for p in pupils),
              'new_boys': sum(p['gender'] == 'Male' for p in new_admissions), 'new_girls': sum(p['gender'] == 'Female' for p in new_admissions), 'new': len(new_admissions),
              'classrooms': len(classes), 'teachers': teachers, 'ptr': round(len(pupils) / teachers, 1) if teachers else None,
              'per_class': round(len(pupils) / len(classes), 1) if classes else None}
    missing_staff = sum(1 for s in staff if not s.get('gender') or not s.get('staff_type'))
    return {'levels': levels, 'age_rows': age_rows, 'staff_rows': staff_rows, 'totals': totals, 'year': f'{year_start.year}/{year_start.year + 1}',
            'census_date': year_start.strftime('%d %B %Y'), 'missing_staff': missing_staff}

@app.route('/reports/census')
@roles_required('Administrator', 'Proprietor', 'Headteacher', 'Accountant')
def school_census():
    data = census_data()
    if request.args.get('format') == 'xlsx':
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook(); ws = wb.active; ws.title = 'Enrolment'
        ws.append(['KINGS GATE INTERNATIONAL SCHOOL · Annual School Census summary', '', '', '', data['year']]); ws.append([])
        ws.append(['Level', 'Class', 'Boys', 'Girls', 'Total', 'Boarders']); [setattr(c, 'font', Font(bold=True)) for c in ws[3]]
        for lv in data['levels']:
            for c in lv['classes']: ws.append([lv['name'], c['name'], c['boys'], c['girls'], c['total'], c['boarders']])
            ws.append([lv['name'] + ' total', '', lv['boys'], lv['girls'], lv['total']]); [setattr(c, 'font', Font(bold=True)) for c in ws[ws.max_row]]
        t = data['totals']; ws.append(['School total', '', t['boys'], t['girls'], t['total'], t['boarders']])
        ws2 = wb.create_sheet('Age'); ws2.append([f"Pupils by age on {data['census_date']}"])
        head = ['Age']; [head.extend([lv + ' boys', lv + ' girls']) for lv in CENSUS_LEVELS[:3]]; ws2.append(head)
        for r in data['age_rows']:
            row = [r['age']]; [row.extend([r['cells'][lv]['Male'], r['cells'][lv]['Female']]) for lv in CENSUS_LEVELS[:3]]; ws2.append(row)
        ws3 = wb.create_sheet('Staff & facilities'); ws3.append(['Staff', 'Male', 'Female', 'Total'])
        for name, c in data['staff_rows']: ws3.append([name.strip(), c['Male'], c['Female'], c['all']])
        ws3.append([]); ws3.append(['Classrooms (active classes)', t['classrooms']]); ws3.append(['Pupils per class', t['per_class']])
        ws3.append(['Pupil-teacher ratio', t['ptr']]); ws3.append(['New admissions this year', t['new_boys'], t['new_girls'], t['new']])
        ws3.append(['Day pupils', t['day']]); ws3.append(['Boarders', t['boarders']])
        out = io.BytesIO(); wb.save(out); out.seek(0)
        audit('export', 'census', None, 'Annual School Census summary')
        return send_file(out, as_attachment=True, download_name=f"school-census-{data['year'].replace('/', '-')}.xlsx",
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return render_template('census.html', d=data, levels=CENSUS_LEVELS[:3])


# -- fill Staff & HR from Subjects & Teaching ------------------------------------------------------------
_TITLES = re.compile(r'^(mr|mrs|ms|miss|madam|mad|master|sir|dr|rev|pastor|prof|teacher)\.?\s+', re.I)

def _person_key(name):
    n = ' '.join(str(name or '').replace('.', '. ').split())
    while _TITLES.match(n): n = _TITLES.sub('', n, count=1)
    return n.casefold()

def staff_from_subjects():
    """What Subjects & Teaching says about each teacher, matched against Staff & HR and user accounts."""
    teachers = {}
    for r in _records('subjects'):
        p = r['payload']; name = ' '.join(str(p.get('teacher_name') or '').split())
        if not name: continue
        t = teachers.setdefault(_person_key(name), {'name': name, 'subjects': {}, 'classes': set()})
        t['subjects'].setdefault(p.get('subject_name', '').strip(), set()).add(p.get('class_name', ''))
        t['classes'].add(p.get('class_name', ''))
    staff = {_person_key(r['payload'].get('full_name')): r for r in _records('staff')}
    users = {_person_key(u['full_name']): u for u in db().execute("SELECT full_name,role,assigned_class FROM users WHERE active=1 AND super_admin=0").fetchall()}
    rank = lambda c: (class_rank(c) is None, class_rank(c) or 0, c)
    out = []
    for key, t in sorted(teachers.items(), key=lambda kv: kv[1]['name']):
        classes = sorted((c for c in t['classes'] if c), key=rank)
        taught = '; '.join(f"{s} ({', '.join(sorted((c for c in cs if c), key=rank))})" for s, cs in sorted(t['subjects'].items()) if s)
        levels = sorted({census_level(c).split(' (')[0] for c in classes}, key=lambda x: ['Pre-school', 'Primary', 'JHS', 'Other'].index(x))
        u = users.get(key)
        position = u['role'] if u and u['role'] in TEACHER_ROLES else ('Subject Teacher' if len(classes) > 1 and all(census_level(c).startswith('JHS') for c in classes) else 'Teacher')
        existing = staff.get(key)
        out.append({'key': key, 'name': t['name'], 'classes': classes, 'taught': taught, 'department': ', '.join(levels), 'position': position,
                    'existing': existing, 'action': 'update' if existing else 'add'})
    return out

@app.route('/modules/staff/from-subjects', methods=['GET', 'POST'])
@roles_required('Administrator', 'Headteacher', 'Proprietor', 'Accountant')
def staff_from_subjects_page():
    rows = staff_from_subjects()
    if request.method == 'POST':
        if request.form.get('confirm') != 'yes': abort(400)
        conn = db(); uid = current_user()['id']; added = updated = 0
        for r in rows:
            if r['existing']:
                p = dict(r['existing']['payload']); changed = False
                for k, v in (('subjects_taught', r['taught']), ('department', r['department']), ('staff_type', 'Teaching'), ('position', r['position'])):
                    if k == 'subjects_taught' and v and p.get(k) != v: p[k] = v; changed = True     # always keep in step with the allocation
                    elif not p.get(k) and v: p[k] = v; changed = True                                # never overwrite what HR typed
                if changed:
                    conn.execute('UPDATE school_records SET payload_json=?,updated_by=?,updated_at=CURRENT_TIMESTAMP WHERE id=?', (json.dumps(p, ensure_ascii=False), uid, r['existing']['id'])); updated += 1
            else:
                p = {'full_name': r['name'], 'position': r['position'], 'department': r['department'], 'staff_type': 'Teaching', 'subjects_taught': r['taught'],
                     'employment_status': 'Active'}
                conn.execute("INSERT INTO school_records(module_key,title,payload_json,status,created_by,updated_by) VALUES('staff',?,?,?,?,?)",
                             (r['name'], json.dumps(p, ensure_ascii=False), 'Active', uid, uid)); added += 1
        conn.commit(); audit('create', 'staff', None, f'Filled Staff & HR from Subjects & Teaching: {added} added, {updated} updated')
        flash(f'Staff & HR updated from Subjects & Teaching: {added} added, {updated} updated. Open each record to add phone, sex, qualifications and bank details.', 'success')
        return redirect(url_for('module_list', key='staff'))
    return render_template('staff_from_subjects.html', rows=rows)


# -- install link for new users: sent by WhatsApp, SMS or email ------------------------------------------------
def public_root():
    """The address people should open, e.g. https://kings-gate-school-system.onrender.com (PUBLIC_URL wins when set)."""
    configured = os.environ.get('PUBLIC_URL', '').strip().rstrip('/')
    if configured.startswith(('https://', 'http://')): return configured
    root = request.host_url.rstrip('/')
    proto = (request.headers.get('X-Forwarded-Proto') or '').split(',')[0].strip().lower()
    if root.startswith('http://') and (proto == 'https' or not re.match(r'http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$', root)):
        root = 'https://' + root[len('http://'):]
    return root

def install_link_for(user):
    return f"{public_root()}/install?u={quote(user['username'])}"

def install_message(user, link, password=None):
    first = (user['full_name'] or '').split()[0] if user['full_name'] else ''
    lines = [f"Hello {first}, you now have access to the Kings Gate International School system.",
             f"Install the app on your phone or computer: {link}",
             f"Your username: {user['username']}"]
    lines.append(f"Temporary password: {password} (you will choose your own when you first sign in)" if password
                 else "Your password: the temporary one the school gave you. You will choose your own at first sign-in.")
    return '\n'.join(lines)

@app.route('/install')
def install_page():
    """How to install the system as an app. ?u=username fills in the username on the sign-in page."""
    username = re.sub(r'[^A-Za-z0-9._@-]', '', request.args.get('u', ''))[:80]
    return render_template('install.html', username=username, login_url=url_for('login', u=username) if username else url_for('login'),
                           signed_in=bool(current_user()))

@app.route('/users/<int:user_id>/install-link', methods=['GET', 'POST'])
@roles_required('Administrator')
def user_install_link(user_id):
    conn = db()
    u = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
    if not u or (is_super_admin(u) and not viewer_is_super()): abort(404)
    link = install_link_for(u)
    if request.method == 'POST':
        phone_raw = request.form.get('phone', '').strip()
        phone = (INT.normalize_phone(phone_raw) or '') if phone_raw else ''
        email = request.form.get('email', '').strip()[:200]
        if phone_raw and not phone: flash('That is not a valid Ghana mobile number.', 'error'); return redirect(url_for('user_install_link', user_id=user_id))
        want = [c for c in ('whatsapp', 'sms', 'email') if request.form.get('by_' + c) == '1']
        if phone != (u['phone'] or '') or email != (u['email'] or ''):
            if email and not INT.valid_email(email): flash('That email address is not valid.', 'error'); return redirect(url_for('user_install_link', user_id=user_id))
            conn.execute('UPDATE users SET phone=?,email=? WHERE id=?', (phone or None, email or None, user_id)); conn.commit()
        if not want and request.form.get('new_password') != '1': flash('Tick WhatsApp, SMS or email to send the link.', 'error'); return redirect(url_for('user_install_link', user_id=user_id))
        if ('whatsapp' in want or 'sms' in want) and not phone: flash('Enter a phone number for WhatsApp or SMS.', 'error'); return redirect(url_for('user_install_link', user_id=user_id))
        if 'email' in want and not email: flash('Enter an email address to send by email.', 'error'); return redirect(url_for('user_install_link', user_id=user_id))
        password = None
        if request.form.get('new_password') == '1':
            if u['id'] != current_user()['id'] and _guard_admin_account(u):
                flash('Your account cannot change another Administrator\'s password.', 'error'); return redirect(url_for('user_install_link', user_id=user_id))
            alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789'
            password = ''.join(secrets.choice(alphabet) for _ in range(10)) + secrets.choice('23456789') + secrets.choice('!#%+=?')
            conn.execute('UPDATE users SET password_hash=?,must_change_password=1 WHERE id=?', (generate_password_hash(password), user_id)); conn.commit()
            audit('update', 'user', user_id, f"New temporary password set for {u['username']} and sent with the install link")
        text = install_message(u, link, password)
        results = []
        if 'whatsapp' in want:
            try: res = send_whatsapp_or_sms('whatsapp', [(phone, text)])[0]
            except INT.IntegrationError as exc: res = {'ok': False, 'error': str(exc), 'channel': 'whatsapp'}
            results.append(('WhatsApp' if res.get('channel') == 'whatsapp' else 'SMS (WhatsApp not set up)', res)); _log_message(res.get('channel', 'whatsapp'), phone, 'Install link', text, res['ok'], res.get('ref', ''), res.get('error', ''))
        if 'sms' in want:
            try: res = INT.send_sms([(phone, text)])[0]
            except INT.IntegrationError as exc: res = {'ok': False, 'error': str(exc)}
            results.append(('SMS', res)); _log_message('sms', phone, 'Install link', text, res['ok'], res.get('ref', ''), res.get('error', ''))
        if 'email' in want:
            try: INT.send_email(email, 'Your access to the Kings Gate International School system', text + '\n\nKings Gate International School'); res = {'ok': True}
            except INT.IntegrationError as exc: res = {'ok': False, 'error': str(exc)}
            results.append(('Email', res)); _log_message('email', email, 'Install link', text, res['ok'], '', res.get('error', ''))
        conn.commit()
        ok = [n for n, r in results if r['ok']]; bad = [f"{n}: {r.get('error') or 'not sent'}" for n, r in results if not r['ok']]
        audit('send', 'user', user_id, f"Install link for {u['username']} sent by {', '.join(ok) or 'nothing'}")
        if ok: flash(f"Install link sent by {', '.join(ok)}.", 'success')
        if bad: flash('Not sent — ' + '; '.join(bad) + '. You can use the WhatsApp button or copy the message instead.', 'error')
        if password: session['install_pw_note'] = user_id      # one-time note that the password changed (the password itself is not kept)
        if password and not want:      # nothing sent: show the message with the password once, to copy or share by WhatsApp
            flash('New temporary password set. Copy the message below or open it in WhatsApp now: the password is shown only this once.', 'success')
            u = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone(); st = INT.status()
            return render_template('user_install_link.html', u=u, link=link, text=text, qr=qr_svg(link, 180), pw_changed=True, shown_once=True,
                                   wa_url=INT.whatsapp_link(INT.normalize_phone(u['phone'] or ''), text) if INT.normalize_phone(u['phone'] or '') else f"https://wa.me/?text={quote(text)}",
                                   mail_url=f"mailto:{quote(u['email'] or '')}?subject={quote('Your access to the Kings Gate International School system')}&body={quote(text)}",
                                   sms_ready=st['sms']['ready'], email_ready=st['email']['ready'], wa_ready=whatsapp_ready())
        return redirect(url_for('user_install_link', user_id=user_id))
    u = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
    text = install_message(u, link)
    st = INT.status()
    pw_changed = session.pop('install_pw_note', None) == user_id
    return render_template('user_install_link.html', u=u, link=link, text=text, qr=qr_svg(link, 180), pw_changed=pw_changed,
                           wa_url=INT.whatsapp_link(u['phone'], text) if u['phone'] else f"https://wa.me/?text={quote(text)}",
                           mail_url=f"mailto:{quote(u['email'] or '')}?subject={quote('Your access to the Kings Gate International School system')}&body={quote(text)}",
                           sms_ready=st['sms']['ready'], email_ready=st['email']['ready'], wa_ready=whatsapp_ready())


# -- give sign-in access to staff who do not have it yet ------------------------------------------------
STAFF_ROLE_WORDS = (('headteacher', 'Headteacher'), ('head teacher', 'Headteacher'), ('accountant', 'Accountant'), ('bursar', 'Accountant'),
                    ('librarian', 'Librarian'), ('matron', 'Matron / Cook'), ('cook', 'Matron / Cook'), ('caterer', 'Matron / Cook'), ('storekeeper', 'Storekeeper'), ('store keeper', 'Storekeeper'), ('admission', 'Admissions Officer'),
                    ('subject teacher', 'Subject Teacher'), ('subjectteacher', 'Subject Teacher'), ('class teacher', 'Class Teacher'), ('teacher', 'Teacher'))

def staff_access_suggestion(p, class_names):
    """Role and class to give a staff member, read from their position, e.g. 'Class Teacher: Kindergarten 1'."""
    pos = ' '.join(str(p.get('position') or '').split())
    low = pos.casefold()
    role = next((r for w, r in STAFF_ROLE_WORDS if w in low), None)
    assigned = None
    if role == 'Class Teacher':
        after = pos.split(':', 1)[1].strip() if ':' in pos else ''
        assigned = next((c for c in class_names if c.casefold() == after.casefold()), None)
        if not assigned: role = 'Teacher'
    elif role == 'Subject Teacher':
        assigned = st_value(list(SUBJECT_TEACHER_CLASSES))
    return role, assigned

def _username_from(name, conn):
    base = '.'.join(w for w in re.sub(r'[^a-z ]', '', unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()).split()[:2]) or 'staff'
    cand, n = base, 2
    while conn.execute('SELECT 1 FROM users WHERE lower(username)=?', (cand,)).fetchone():
        cand = f'{base}{n}'; n += 1
    return cand

def staff_without_access():
    """Active Staff & HR records with no sign-in account (matched by the record's username, or the same full name)."""
    conn = db()
    users = conn.execute('SELECT username, full_name FROM users').fetchall()
    names = {u['username'].casefold() for u in users}
    classes = [r['name'] for r in conn.execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall()]
    out = []
    for r in _records('staff'):
        p = r['payload']
        if (p.get('employment_status') or 'Active') == 'Separated': continue
        if (p.get('username') or '').strip().casefold() in names: continue
        if any(_same_name(u['full_name'], p.get('full_name')) for u in users): continue
        role, assigned = staff_access_suggestion(p, classes)
        out.append({'id': r['id'], 'name': p.get('full_name', ''), 'position': p.get('position', ''), 'phone': p.get('phone', ''),
                    'role': role, 'assigned': assigned, 'assigned_label': assigned_label(assigned) if assigned else ''})
    return out

@app.route('/users/from-staff/<int:record_id>', methods=['POST'])
@roles_required('Administrator')
def user_from_staff(record_id):
    """Create a sign-in account for a staff member from their Staff & HR record. The system makes the temporary password;
    the Administrator then sends it with the install link (nobody types or sees a password here)."""
    item = next((s for s in staff_without_access() if s['id'] == record_id), None)
    if not item: flash('That staff member already has access, or the record was not found.', 'error'); return redirect(url_for('users'))
    role = request.form.get('role') or item['role']
    if role not in _roles_for(current_user()) or role in ('Administrator', 'Super Admin', 'Parent/Guardian', 'Student'):
        flash(f"Choose a role for {item['name']}: their position (\"{item['position'] or 'not set'}\") does not say which.", 'error'); return redirect(url_for('users'))
    conn = db()
    username = _username_from(item['name'], conn)
    password = secrets.token_urlsafe(18)          # never shown: a new one is set when the install link is sent
    assigned = item['assigned'] if role == item['role'] else None
    cur = conn.execute('INSERT INTO users(username,password_hash,full_name,role,assigned_class,must_change_password,phone) VALUES(?,?,?,?,?,1,?)',
                       (username, generate_password_hash(password), ' '.join(item['name'].split()), role, assigned, INT.normalize_phone(item['phone']) if item['phone'] else None))
    row = conn.execute('SELECT payload_json FROM school_records WHERE id=?', (record_id,)).fetchone()
    p = json.loads(row['payload_json']); p['username'] = username
    conn.execute('UPDATE school_records SET payload_json=? WHERE id=?', (json.dumps(p, ensure_ascii=False), record_id))
    conn.commit(); audit('create', 'user', cur.lastrowid, f"{username} ({role}) from Staff & HR record {record_id}")
    flash(f"Account created for {item['name']}: username {username}, {role}{' · ' + assigned_label(assigned) if assigned else ''}. "
          'Now tick "Set a new temporary password" and send the install link, or copy the message.', 'success')
    return redirect(url_for('user_install_link', user_id=cur.lastrowid))


@app.errorhandler(404)
def missing(_): return render_template('error.html', code=404, message='The requested record or page was not found.'),404
@app.errorhandler(400)
def bad_request(e): return render_template('error.html', code=400, message=getattr(e, 'description', None) or 'The request could not be understood. Go back and try again.'),400
@app.errorhandler(405)
def wrong_method(_): return render_template('error.html', code=405, message='That action is not allowed on this page.'),405
@app.errorhandler(413)
def too_large(_): return render_template('error.html', code=413, message='The file is too large. Documents may be up to 8 MB and photographs up to 5 MB.'),413
@app.errorhandler(Exception)
def unexpected(e):
    if isinstance(e, HTTPException): return e
    app.logger.exception('Unhandled error on %s %s', request.method, request.path)
    try: db().rollback()
    except Exception: pass
    return render_template('error.html', code=500, message='Something went wrong on our side. Nothing was lost; please try again, and tell the administrator if it keeps happening.'),500

init_db()
startup_checks()
if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', host=os.environ.get('HOST', '127.0.0.1'), port=int(os.environ.get('PORT','5000')))
