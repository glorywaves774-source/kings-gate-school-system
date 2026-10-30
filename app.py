import os, io, csv, sqlite3, secrets, time, re, math, json, mimetypes, uuid
from datetime import date, datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, g, make_response, abort, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from werkzeug.exceptions import RequestEntityTooLarge
from PIL import Image, ImageOps, UnidentifiedImageError

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.environ.get('SCHOOL_DB', os.path.join(BASE_DIR, 'school.db'))
app = Flask(__name__)
configured_secret=os.environ.get('SECRET_KEY')
if os.environ.get('APP_ENV','').lower()=='production' and not configured_secret:
    raise RuntimeError('SECRET_KEY must be configured when APP_ENV=production.')
app.secret_key = configured_secret or secrets.token_hex(32)
app.config.update(MAX_CONTENT_LENGTH=8 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '0') == '1', PERMANENT_SESSION_LIFETIME=1800)
app.config['TEMPLATES_AUTO_RELOAD'] = False

ROLES = ['Administrator','Proprietor','Headteacher','Teacher','Class Teacher','Subject Teacher','Accountant','Admissions Officer','Librarian','Storekeeper','Parent/Guardian','Student']

ASSIGNABLE_ROLES = ['Administrator','Proprietor','Headteacher','Teacher','Admissions Officer','Class Teacher','Subject Teacher','Accountant','Librarian','Storekeeper','Parent/Guardian','Student']
STUDENT_ACCESS_ROLES = {'Administrator','Proprietor','Headteacher','Admissions Officer','Class Teacher','Subject Teacher','Teacher'}
FINANCE_ROLES = {'Administrator','Accountant','Proprietor','Headteacher'}
MANAGE_ROLES = {'Administrator','Headteacher','Admissions Officer'}
VIEW_ALL_ROLES = {'Administrator','Proprietor','Headteacher'}


def db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=15)
        g.db.execute('PRAGMA busy_timeout = 15000')
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db

@app.teardown_appcontext
def close_db(_=None):
    conn = g.pop('db', None)
    if conn is not None: conn.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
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
    CREATE TABLE IF NOT EXISTS audit_log (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER REFERENCES users(id),
      action TEXT NOT NULL, entity TEXT, entity_id INTEGER, details TEXT,
      created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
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
    user_cols={r[1] for r in conn.execute('PRAGMA table_info(users)').fetchall()}
    if 'must_change_password' not in user_cols:
        conn.execute('ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0')
    default_admin=conn.execute('SELECT id,password_hash FROM users WHERE username=?',('admin',)).fetchone()
    if default_admin and check_password_hash(default_admin[1], 'ChangeMe123!'):
        conn.execute('UPDATE users SET must_change_password=1 WHERE id=?',(default_admin[0],))
    defaults = ['Creche','Nursery','Kindergarten'] + [f'Primary {i}' for i in range(1,7)] + [f'JHS {i}' for i in range(1,4)]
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
    conn.commit(); conn.close()


def current_user():
    if 'user' not in g:
        uid = session.get('user_id')
        g.user = db().execute('SELECT * FROM users WHERE id=? AND active=1', (uid,)).fetchone() if uid else None
    return g.get('user')

@app.context_processor
def inject_globals():
    return {'current_user': current_user(), 'school_name': 'Kings Gate International School', 'today': date.today().isoformat()}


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
    u = current_user()
    db().execute('INSERT INTO audit_log(user_id,action,entity,entity_id,details) VALUES(?,?,?,?,?)',
                 (u['id'] if u else None, action, entity, entity_id, details))
    db().commit()


def make_admission_no():
    year = date.today().year
    # Find the next unused sequence instead of relying on COUNT(), which breaks after deletions/imports.
    rows = db().execute("SELECT admission_no FROM students WHERE admission_no LIKE ?", (f'KGI-{year}-%',)).fetchall()
    used = {r['admission_no'] for r in rows}
    n = 1
    while f'KGI-{year}-{n:04d}' in used:
        n += 1
    return f'KGI-{year}-{n:04d}'

@app.route('/')
def index():
    return redirect(url_for('portal') if current_user() and current_user()['role'] in {'Parent/Guardian','Student'} else (url_for('fees_directory') if current_user() and current_user()['role']=='Accountant' else (url_for('dashboard') if current_user() else url_for('login'))))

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
        if user and check_password_hash(user['password_hash'], request.form.get('password','')):
            conn.execute('DELETE FROM login_attempts WHERE username=?', (username,)); conn.commit()
            session.clear(); session.permanent = True; session['user_id'] = user['id']; session['csrf'] = secrets.token_hex(32)
            audit('login','user',user['id'],'Successful sign-in')
            return redirect(url_for('change_password') if user['must_change_password'] else (url_for('portal') if user['role'] in {'Parent/Guardian','Student'} else (url_for('fees_directory') if user['role']=='Accountant' else url_for('dashboard'))))
        attempts = (attempt['attempts'] if attempt and attempt['locked_until'] <= now else 0) + 1
        locked_until = now + 900 if attempts >= 5 else 0
        conn.execute('INSERT INTO login_attempts(username,attempts,locked_until) VALUES(?,?,?) ON CONFLICT(username) DO UPDATE SET attempts=excluded.attempts, locked_until=excluded.locked_until', (username, attempts, locked_until)); conn.commit()
        flash('Invalid username or password.', 'error')
    return render_template('login.html')

@app.route('/logout', methods=['POST'])
@login_required
def logout():
    audit('logout','user',current_user()['id'],'Signed out'); session.clear(); return redirect(url_for('login'))

@app.before_request
def enforce_password_rotation():
    if request.endpoint not in {'login','change_password','logout','static'} and current_user() and current_user()['must_change_password']:
        return redirect(url_for('change_password'))

@app.before_request
def csrf_guard():
    if request.method == 'POST' and request.endpoint not in ('login',):
        token = session.get('csrf')
        supplied = request.form.get('_csrf','')
        if not token or not secrets.compare_digest(token, supplied):
            abort(400, 'Your session token is missing or expired. Refresh the page and try again.')

@app.context_processor
def csrf_context():
    return {'csrf_token': session.get('csrf','')}

@app.route('/dashboard')
@roles_required('Administrator','Proprietor','Headteacher','Admissions Officer','Class Teacher','Subject Teacher','Teacher')
def dashboard():
    conn = db(); user = current_user()
    where, params = '', []
    if user['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        if not user['assigned_class']:
            abort(403)
        where = ' WHERE c.name=?'; params = [user['assigned_class']]
    total = conn.execute('SELECT COUNT(*) FROM students s LEFT JOIN classes c ON c.id=s.class_id'+where, params).fetchone()[0]
    def count_status(status):
        sql = 'SELECT COUNT(*) FROM students s LEFT JOIN classes c ON c.id=s.class_id' + (where + ' AND ' if where else ' WHERE ') + 's.status=?'
        return conn.execute(sql, params+[status]).fetchone()[0]
    active = count_status('Active'); transferred = count_status('Transferred'); withdrawn = count_status('Withdrawn'); graduated = count_status('Graduated')
    gender_rows = conn.execute('SELECT gender, COUNT(*) n FROM students s LEFT JOIN classes c ON c.id=s.class_id'+where+' GROUP BY gender', params).fetchall()
    genders = {r['gender'] or 'Unspecified':r['n'] for r in gender_rows}
    class_rows = conn.execute('SELECT c.id, c.name, COUNT(s.id) n FROM classes c LEFT JOIN students s ON s.class_id=c.id AND s.status="Active" WHERE c.active=1 GROUP BY c.id ORDER BY c.id').fetchall()
    if user['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        class_rows = [r for r in class_rows if r['name'] == user['assigned_class']]
    month_sql="SELECT substr(s.admission_date,1,7) month, COUNT(*) n FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.admission_date >= date('now','-11 months','start of month')"
    month_params=[]
    if user['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        month_sql+=' AND c.name=?'; month_params.append(user['assigned_class'])
    month_sql+=' GROUP BY month ORDER BY month'
    month_rows=conn.execute(month_sql,month_params).fetchall()
    recent = conn.execute('SELECT s.*, c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id'+where+' ORDER BY s.created_at DESC LIMIT 8', params).fetchall()
    return render_template('dashboard.html', total=total, active=active, transferred=transferred, withdrawn=withdrawn, graduated=graduated,
                           genders=genders, class_rows=class_rows, month_rows=month_rows, recent=recent,
                           new_this_month=conn.execute("SELECT COUNT(*) FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.admission_date >= date('now','start of month')" + (" AND c.name=?" if user['role'] in {'Class Teacher','Subject Teacher','Teacher'} else ''), ([user['assigned_class']] if user['role'] in {'Class Teacher','Subject Teacher','Teacher'} else [])).fetchone()[0])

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
        elif role in {'Class Teacher','Subject Teacher','Teacher'}:
            assigned=user['assigned_class']
            class_row=db().execute('SELECT name FROM classes WHERE id=?',(row['class_id'],)).fetchone() if row['class_id'] else None
            if not assigned or not class_row or class_row['name'] != assigned: abort(403)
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
    if q: sql += ' AND (s.first_name||" "||s.last_name LIKE ? OR s.admission_no LIKE ? OR s.guardian_phone LIKE ?)'; args += [f'%{q}%']*3
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    if status: sql+=' AND s.status=?'; args.append(status)
    if gender: sql+=' AND s.gender=?'; args.append(gender)
    if current_user()['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        if not current_user()['assigned_class']: abort(403)
        sql+=' AND c.name=?'; args.append(current_user()['assigned_class'])
    sql+=' ORDER BY s.last_name,s.first_name'
    rows=conn.execute(sql,args).fetchall()
    return render_template('students.html', students=rows, student_choices=conn.execute("SELECT s.id,s.admission_no,s.first_name,s.last_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE (? NOT IN ('Class Teacher','Subject Teacher','Teacher') OR c.name=?) ORDER BY s.last_name,s.first_name",(current_user()['role'],current_user()['assigned_class'] or '')).fetchall(), classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall(), filters={'q':q,'student_id':selected_student,'class_id':class_id,'status':status,'gender':gender}, can_manage=current_user()['role'] in MANAGE_ROLES)

@app.route('/students/new', methods=['GET','POST'])
@roles_required(*MANAGE_ROLES)
def student_new():
    conn=db(); classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall()
    if request.method=='POST':
        f=request.form; first=f.get('first_name','').strip(); last=f.get('last_name','').strip(); adm=f.get('admission_no','').strip() or make_admission_no()
        valid_status={'Active','Transferred','Withdrawn','Graduated'}; valid_gender={'','Male','Female','Other'}
        try: date.fromisoformat(f.get('admission_date',''))
        except ValueError: flash('Enter a valid admission date.','error'); return render_template('student_form.html', student=None, classes=classes, admission_no=adm, title='Register student')
        if f.get('dob'):
            try: date.fromisoformat(f.get('dob'))
            except ValueError: flash('Enter a valid date of birth.','error'); return render_template('student_form.html', student=None, classes=classes, admission_no=adm, title='Register student')
        if not first or not last or not f.get('admission_date'):
            flash('First name, last name, and admission date are required.','error')
        elif f.get('status','Active') not in valid_status or f.get('gender','') not in valid_gender:
            flash('Choose a valid enrolment status and gender.','error')
        elif f.get('class_id','').isdigit() and not conn.execute('SELECT 1 FROM classes WHERE id=? AND active=1',(int(f['class_id']),)).fetchone():
            flash('Choose a valid active class.','error')
        elif f.get('dob') and date.fromisoformat(f['dob']) > date.today():
            flash('Date of birth cannot be in the future.','error')
        elif f.get('guardian_phone','').strip() and conn.execute('SELECT 1 FROM students WHERE lower(first_name)=lower(?) AND lower(last_name)=lower(?) AND dob=? AND guardian_phone=?',(first,last,f.get('dob') or None,f.get('guardian_phone','').strip())).fetchone():
            flash('A possible duplicate student exists with the same name, date of birth and guardian phone. Review the directory before registering again.','error')
        elif conn.execute('SELECT 1 FROM students WHERE admission_no=?',(adm,)).fetchone():
            flash('That admission number already exists. Please use a unique number.','error')
        else:
            class_id=int(f['class_id']) if f.get('class_id','').isdigit() else None
            try: photo_path=_save_passport_photo(request.files.get('passport_photo'),'students')
            except ValueError as exc:
                flash(str(exc),'error'); return render_template('student_form.html', student=None, classes=classes, admission_no=adm, title='Register student')
            cur=conn.execute('''INSERT INTO students(admission_no,first_name,last_name,dob,gender,nationality,address,admission_date,class_id,guardian_name,guardian_phone,guardian_email,guardian_occupation,guardian_address,emergency_name,emergency_phone,status,notes,photo_path)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(adm,first,last,f.get('dob') or None,f.get('gender') or None,f.get('nationality') or 'Ghanaian',f.get('address','').strip(),f['admission_date'],class_id,f.get('guardian_name','').strip(),f.get('guardian_phone','').strip(),f.get('guardian_email','').strip(),f.get('guardian_occupation','').strip(),f.get('guardian_address','').strip(),f.get('emergency_name','').strip(),f.get('emergency_phone','').strip(),f.get('status','Active'),f.get('notes','').strip(),photo_path))
            sid=cur.lastrowid
            cls=conn.execute('SELECT name FROM classes WHERE id=?',(class_id,)).fetchone()
            conn.execute('INSERT INTO enrolment_history(student_id,class_name,academic_year,term,status) VALUES(?,?,?,?,?)',(sid,cls['name'] if cls else '',date.today().year,'Current',f.get('status','Active')))
            conn.commit(); audit('create','student',sid,adm); flash(f'Student record saved. Admission number: {adm}','success'); return redirect(url_for('student_detail', student_id=sid))
    return render_template('student_form.html', student=None, classes=classes, admission_no=make_admission_no(), title='Register student')

@app.route('/students/<int:student_id>')
@roles_required(*STUDENT_ACCESS_ROLES)
def student_detail(student_id):
    conn=db(); s=conn.execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
    if not s: abort(404)
    u=current_user()
    if u['role'] in {'Class Teacher','Subject Teacher','Teacher'} and (not u['assigned_class'] or s['class_name']!=u['assigned_class']): abort(403)
    fees=conn.execute('SELECT * FROM fees WHERE student_id=? ORDER BY payment_date DESC,id DESC',(student_id,)).fetchall()
    history=conn.execute('SELECT * FROM enrolment_history WHERE student_id=? ORDER BY changed_at DESC',(student_id,)).fetchall()
    return render_template('student_detail.html', student=s, fees=fees, history=history, can_manage=u['role'] in MANAGE_ROLES, can_finance=u['role'] in FINANCE_ROLES)

@app.route('/students/<int:student_id>/edit', methods=['GET','POST'])
@roles_required(*MANAGE_ROLES)
def student_edit(student_id):
    conn=db(); s=conn.execute('SELECT * FROM students WHERE id=?',(student_id,)).fetchone()
    if not s: abort(404)
    classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall()
    if request.method=='POST':
        f=request.form; first=f.get('first_name','').strip(); last=f.get('last_name','').strip(); adm=f.get('admission_no','').strip()
        try: date.fromisoformat(f.get('admission_date',''))
        except ValueError: flash('Enter a valid admission date.','error'); return render_template('student_form.html', student=s, classes=classes, admission_no=s['admission_no'], title='Edit student')
        if f.get('dob'):
            try: date.fromisoformat(f.get('dob'))
            except ValueError: flash('Enter a valid date of birth.','error'); return render_template('student_form.html', student=s, classes=classes, admission_no=s['admission_no'], title='Edit student')
        if not first or not last or not adm or not f.get('admission_date'): flash('Name, admission number, and admission date are required.','error')
        elif f.get('status','Active') not in {'Active','Transferred','Withdrawn','Graduated'} or f.get('gender','') not in {'','Male','Female','Other'}: flash('Choose a valid enrolment status and gender.','error')
        elif conn.execute('SELECT 1 FROM students WHERE admission_no=? AND id<>?',(adm,student_id)).fetchone(): flash('Admission number is already assigned to another student.','error')
        else:
            class_id=int(f['class_id']) if f.get('class_id','').isdigit() else None
            old_class=conn.execute('SELECT name FROM classes WHERE id=?',(s['class_id'],)).fetchone()
            new_class=conn.execute('SELECT name FROM classes WHERE id=?',(class_id,)).fetchone()
            status=f.get('status','Active')
            try: photo_path=_save_passport_photo(request.files.get('passport_photo'),'students',s['photo_path'])
            except ValueError as exc:
                flash(str(exc),'error'); return render_template('student_form.html', student=s, classes=classes, admission_no=s['admission_no'], title='Edit student')
            conn.execute('''UPDATE students SET photo_path=?,admission_no=?,first_name=?,last_name=?,dob=?,gender=?,nationality=?,address=?,admission_date=?,class_id=?,guardian_name=?,guardian_phone=?,guardian_email=?,guardian_occupation=?,guardian_address=?,emergency_name=?,emergency_phone=?,status=?,notes=?,updated_at=CURRENT_TIMESTAMP WHERE id=?''',
             (photo_path,adm,first,last,f.get('dob') or None,f.get('gender') or None,f.get('nationality') or 'Ghanaian',f.get('address','').strip(),f['admission_date'],class_id,f.get('guardian_name','').strip(),f.get('guardian_phone','').strip(),f.get('guardian_email','').strip(),f.get('guardian_occupation','').strip(),f.get('guardian_address','').strip(),f.get('emergency_name','').strip(),f.get('emergency_phone','').strip(),status,f.get('notes','').strip(),student_id))
            if (old_class['name'] if old_class else '') != (new_class['name'] if new_class else '') or status != s['status']:
                conn.execute('INSERT INTO enrolment_history(student_id,class_name,academic_year,term,status) VALUES(?,?,?,?,?)',(student_id,new_class['name'] if new_class else '',date.today().year,'Current',status))
            conn.commit(); audit('update','student',student_id,adm); flash('Student record updated.','success'); return redirect(url_for('student_detail',student_id=student_id))
    s=conn.execute('SELECT s.*,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
    return render_template('student_form.html', student=s, classes=classes, admission_no=s['admission_no'], title='Edit student')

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
    rows=conn.execute('SELECT c.*,COUNT(s.id) student_count FROM classes c LEFT JOIN students s ON s.class_id=c.id AND s.status="Active" GROUP BY c.id ORDER BY c.id').fetchall()
    return render_template('classes.html', classes=rows)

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
            if invoice_no:
                invoice=conn.execute('SELECT invoice_no FROM fee_invoices WHERE invoice_no=? AND student_id=?',(invoice_no,student_id)).fetchone()
                if not invoice: flash('Choose a valid invoice for this student.','error'); return render_template('fee_form.html',student=s,invoices=conn.execute('SELECT * FROM fee_invoices WHERE student_id=? ORDER BY due_date',(student_id,)).fetchall(),today=date.today().isoformat())
                purpose=invoice['invoice_no']
            receipt='KGI-R-'+datetime.now().strftime('%Y%m%d%H%M%S')+'-'+secrets.token_hex(2).upper()
            cur=conn.execute('INSERT INTO fees(receipt_no,student_id,amount,payment_date,payment_method,purpose,received_by,notes) VALUES(?,?,?,?,?,?,?,?)',(receipt,student_id,amount,payment_date,payment_method,purpose,current_user()['full_name'],f.get('notes','').strip()))
            conn.commit(); audit('create','fee',cur.lastrowid,receipt); flash('Payment recorded and receipt generated.','success'); return redirect(url_for('receipt',fee_id=cur.lastrowid))
    return render_template('fee_form.html', student=s, invoices=conn.execute('SELECT * FROM fee_invoices WHERE student_id=? ORDER BY due_date',(student_id,)).fetchall(), today=date.today().isoformat())

@app.route('/receipts/<int:fee_id>')
@roles_required('Administrator','Accountant','Proprietor','Headteacher')
def receipt(fee_id):
    row=db().execute('SELECT f.*,s.admission_no,s.first_name,s.last_name,c.name class_name FROM fees f JOIN students s ON s.id=f.student_id LEFT JOIN classes c ON c.id=s.class_id WHERE f.id=?',(fee_id,)).fetchone()
    if not row: abort(404)
    return render_template('receipt.html', fee=row)

@app.route('/reports')
@roles_required('Administrator','Proprietor','Headteacher','Admissions Officer')
def reports():
    conn=db(); summary=conn.execute('SELECT c.name class_name,COUNT(s.id) total,SUM(CASE WHEN s.gender="Male" THEN 1 ELSE 0 END) male,SUM(CASE WHEN s.gender="Female" THEN 1 ELSE 0 END) female FROM classes c LEFT JOIN students s ON s.class_id=c.id AND s.status="Active" GROUP BY c.id ORDER BY c.id').fetchall()
    return render_template('reports.html', rows=summary, totals=conn.execute('SELECT COUNT(*) n FROM students WHERE status="Active"').fetchone()['n'])

@app.route('/invoices')
@roles_required('Administrator','Accountant','Proprietor','Headteacher')
def invoices():
    q=request.args.get('q','').strip()
    rows=db().execute('''SELECT i.*,s.admission_no,s.first_name,s.last_name,c.name class_name,
      COALESCE((SELECT SUM(f.amount) FROM fees f WHERE f.student_id=i.student_id AND f.purpose=i.invoice_no),0) paid
      FROM fee_invoices i JOIN students s ON s.id=i.student_id LEFT JOIN classes c ON c.id=s.class_id
      WHERE s.first_name||' '||s.last_name LIKE ? OR s.admission_no LIKE ? OR i.invoice_no LIKE ?
      ORDER BY i.due_date DESC,i.id DESC LIMIT 500''',(f'%{q}%',f'%{q}%',f'%{q}%')).fetchall()
    rows=[dict(r, balance=max(0,float(r['amount'])-float(r['discount'])-float(r['paid']))) for r in rows]
    return render_template('invoices.html',invoices=rows,q=q,can_manage=current_user()['role'] in {'Administrator','Accountant'})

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
            inv='KGI-INV-'+datetime.now().strftime('%Y%m%d')+'-'+secrets.token_hex(3).upper()
            cur=conn.execute('INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date,created_by) VALUES(?,?,?,?,?,?,?,?,?)',(inv,int(student),year,term,desc,amount,discount,due,current_user()['id']))
            conn.commit(); audit('create','invoice',cur.lastrowid,inv); flash('Fee invoice created. Record payments using the exact invoice number as payment purpose to apply them to this invoice.','success'); return redirect(url_for('invoices'))
    students=conn.execute("SELECT id,admission_no,first_name,last_name FROM students WHERE status='Active' ORDER BY last_name,first_name").fetchall()
    return render_template('invoice_form.html',students=students,today=date.today().isoformat())

@app.route('/reports/attendance')
@roles_required('Administrator','Proprietor','Headteacher','Class Teacher','Subject Teacher','Teacher')
def attendance_report():
    user=current_user(); class_filter=request.args.get('class_name','').strip(); start_date=request.args.get('start_date','').strip(); end_date=request.args.get('end_date','').strip()
    if user['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        if not user['assigned_class']: abort(403)
        class_filter=user['assigned_class']
    for value in (start_date,end_date):
        if value:
            try: date.fromisoformat(value)
            except ValueError: abort(400)
    if start_date and end_date and start_date>end_date: abort(400)
    students=db().execute("SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active' "+('AND c.name=? ' if class_filter else '')+'ORDER BY c.id,s.last_name,s.first_name',([class_filter] if class_filter else [])).fetchall()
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
    return render_template('attendance_report.html',rows=results,classes=db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall(),class_filter=class_filter,start_date=start_date,end_date=end_date)

@app.route('/reports/report-cards')
@roles_required('Administrator','Proprietor','Headteacher','Class Teacher','Subject Teacher','Teacher')
def report_cards():
    user=current_user(); class_filter=request.args.get('class_name','').strip(); year=request.args.get('academic_year','').strip(); term=request.args.get('term','').strip()
    if user['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        if not user['assigned_class']: abort(403)
        class_filter=user['assigned_class']
    if term and term not in {'Term 1','Term 2','Term 3'}: abort(400)
    students=db().execute("SELECT s.id,s.admission_no,s.first_name,s.last_name,c.name class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active' "+('AND c.name=? ' if class_filter else '')+'ORDER BY c.id,s.last_name,s.first_name',([class_filter] if class_filter else [])).fetchall()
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
                grade='A' if avg>=80 else 'B' if avg>=70 else 'C' if avg>=60 else 'D' if avg>=50 else 'E' if avg>=40 else 'F'
                subject_rows.append({'name':name,'average':avg,'grade':grade,'comment':next((v[1] for v in reversed(vals) if v[1]),'')})
            cards.append({'student':student,'subjects':subject_rows,'average':sum(x['average'] for x in subject_rows)/len(subject_rows)})
    classes=db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall()
    return render_template('report_cards.html',cards=cards,classes=classes,class_filter=class_filter,year=year,term=term,generated=date.today().isoformat(),grade_note='Default grade bands: A 80–100, B 70–79.9, C 60–69.9, D 50–59.9, E 40–49.9, F below 40. Confirm the school-approved grading policy before issuing official reports.')

@app.route('/export/students.csv')
@login_required
def export_students():
    u=current_user()
    if u['role'] not in STUDENT_ACCESS_ROLES: abort(403)
    q=request.args.get('q','').strip(); selected_student=request.args.get('student_id',''); class_id=request.args.get('class_id',''); status=request.args.get('status',''); gender=request.args.get('gender','')
    sql='SELECT s.admission_no,s.first_name,s.last_name,s.dob,s.gender,s.admission_date,c.name class_name,s.status,s.guardian_name,s.guardian_phone FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE 1=1'; args=[]
    if q: sql+=' AND (s.first_name||" "||s.last_name LIKE ? OR s.admission_no LIKE ?)'; args += [f'%{q}%']*2
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    if status: sql+=' AND s.status=?'; args.append(status)
    if gender: sql+=' AND s.gender=?'; args.append(gender)
    if u['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        if not u['assigned_class']: abort(403)
        sql+=' AND c.name=?'; args.append(u['assigned_class'])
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
    q=request.args.get('q','').strip()
    rows=db().execute('''SELECT id,admission_no,first_name,last_name FROM students
      WHERE status='Active' AND (first_name||' '||last_name LIKE ? OR admission_no LIKE ?)
      ORDER BY last_name,first_name LIMIT 100''',(f'%{q}%',f'%{q}%')).fetchall()
    return render_template('fee_student_select.html', students=rows, q=q)

@app.route('/fees')
@roles_required('Administrator','Accountant','Proprietor','Headteacher')
def fees_directory():
    q=request.args.get('q','').strip()
    rows=db().execute('''SELECT f.*,s.admission_no,s.first_name,s.last_name,c.name class_name
      FROM fees f JOIN students s ON s.id=f.student_id LEFT JOIN classes c ON c.id=s.class_id
      WHERE s.first_name||' '||s.last_name LIKE ? OR s.admission_no LIKE ? OR f.receipt_no LIKE ?
      ORDER BY f.payment_date DESC,f.id DESC LIMIT 500''',(f'%{q}%',f'%{q}%',f'%{q}%')).fetchall()
    total=db().execute('SELECT COALESCE(SUM(amount),0) FROM fees').fetchone()[0]
    return render_template('fees.html', fees=rows, q=q, total=total, can_record=current_user()['role'] in {'Administrator','Accountant'})

@app.route('/export/students.xlsx')
@roles_required(*STUDENT_ACCESS_ROLES)
def export_students_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    u=current_user(); q=request.args.get('q','').strip(); selected_student=request.args.get('student_id',''); class_id=request.args.get('class_id',''); status=request.args.get('status',''); gender=request.args.get('gender','')
    sql='SELECT s.admission_no,s.first_name,s.last_name,s.dob,s.gender,s.admission_date,c.name class_name,s.status,s.guardian_name,s.guardian_phone FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE 1=1'; args=[]
    if q: sql+=' AND (s.first_name||" "||s.last_name LIKE ? OR s.admission_no LIKE ?)'; args += [f'%{q}%']*2
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    if status: sql+=' AND s.status=?'; args.append(status)
    if gender: sql+=' AND s.gender=?'; args.append(gender)
    if u['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        if not u['assigned_class']: abort(403)
        sql+=' AND c.name=?'; args.append(u['assigned_class'])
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
    u=current_user(); sql='SELECT s.admission_no,s.first_name||" "||s.last_name full_name,c.name class_name,s.gender,s.admission_date,s.status FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE 1=1'; args=[]
    q=request.args.get('q','').strip(); selected_student=request.args.get('student_id',''); class_id=request.args.get('class_id',''); status=request.args.get('status',''); gender=request.args.get('gender','')
    if q: sql+=' AND (s.first_name||" "||s.last_name LIKE ? OR s.admission_no LIKE ?)'; args += [f'%{q}%']*2
    if class_id.isdigit(): sql+=' AND s.class_id=?'; args.append(int(class_id))
    if status: sql+=' AND s.status=?'; args.append(status)
    if gender: sql+=' AND s.gender=?'; args.append(gender)
    if u['role'] in {'Class Teacher','Subject Teacher','Teacher'}:
        if not u['assigned_class']: abort(403)
        sql+=' AND c.name=?'; args.append(u['assigned_class'])
    sql+=' ORDER BY s.last_name,s.first_name'; rows=db().execute(sql,args).fetchall()
    out=io.BytesIO(); doc=SimpleDocTemplate(out,pagesize=landscape(A4),rightMargin=24,leftMargin=24,topMargin=24,bottomMargin=24); styles=getSampleStyleSheet()
    story=[Paragraph('Kings Gate International School',styles['Title']),Paragraph('Student directory report. Raising Leaders, Building Futures.',styles['Normal']),Spacer(1,12)]
    data=[['Admission Number','Student Name','Class','Gender','Admission Date','Status']]
    data += [[str(r[k] or '') for k in ['admission_no','full_name','class_name','gender','admission_date','status']] for r in rows]
    table=Table(data,repeatRows=1,colWidths=[125,180,100,70,100,75]); table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#50106e')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.35,colors.HexColor('#dddddd')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f6f2fa')]),('FONTSIZE',(0,0),(-1,-1),8),('VALIGN',(0,0),(-1,-1),'TOP')]))
    story.append(table); doc.build(story); out.seek(0); audit('export','students',None,f'PDF {len(rows)} records')
    return send_file(out,as_attachment=True,download_name='kings_gate_students.pdf',mimetype='application/pdf')

IMPORT_COLUMNS = ['Admission Number','First Name','Last Name','Admission Date','Date of Birth','Gender','Class','Nationality','Residential Address','Guardian Name','Guardian Phone','Guardian Email','Guardian Occupation','Guardian Address','Emergency Name','Emergency Phone','Status']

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
        aliases={'admissionnumber':['admissionnumber','admissionno'],'firstname':['firstname'],'lastname':['lastname','surname'],'admissiondate':['admissiondate'],'dateofbirth':['dateofbirth','dob'],'gender':['gender'],'class':['class','classname'],'nationality':['nationality'],'address':['residentialaddress','address'],'guardianname':['guardianname'],'guardianphone':['guardianphone'],'guardianemail':['guardianemail'],'guardianoccupation':['guardianoccupation'],'guardianaddress':['guardianaddress'],'emergencyname':['emergencyname'],'emergencyphone':['emergencyphone'],'status':['status','enrolmentstatus']}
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
                while f'KGI-{year}-{n:04d}' in seen or db().execute('SELECT 1 FROM students WHERE admission_no=?',(f'KGI-{year}-{n:04d}',)).fetchone(): n+=1
                adm=f'KGI-{year}-{n:04d}'
            if not first or not last or not adm_date: errors.append(f'Row {line}: first name, last name and admission date are required.'); continue
            try: date.fromisoformat(adm_date[:10]); adm_date=adm_date[:10]
            except ValueError: errors.append(f'Row {line}: invalid admission date. Use YYYY-MM-DD.'); continue
            dob=val(cells,'dateofbirth')
            if dob:
                try: date.fromisoformat(dob[:10]); dob=dob[:10]
                except ValueError: errors.append(f'Row {line}: invalid date of birth.'); continue
            gender=val(cells,'gender')
            if gender and gender not in {'Male','Female','Other'}: errors.append(f'Row {line}: gender must be Male, Female or Other.'); continue
            cls=val(cells,'class')
            if cls and cls not in known_classes: errors.append(f'Row {line}: unknown class {cls}.'); continue
            status=val(cells,'status') or 'Active'
            if status not in {'Active','Transferred','Withdrawn','Graduated'}: errors.append(f'Row {line}: invalid status.'); continue
            if adm in seen or db().execute('SELECT 1 FROM students WHERE admission_no=?',(adm,)).fetchone(): errors.append(f'Row {line}: duplicate admission number {adm}.'); continue
            seen.add(adm); valid.append({'admission_no':adm[:80],'first_name':first[:100],'last_name':last[:100],'admission_date':adm_date,'dob':dob,'gender':gender,'class_name':cls,'nationality':val(cells,'nationality') or 'Ghanaian','address':val(cells,'address')[:500],'guardian_name':val(cells,'guardianname')[:150],'guardian_phone':val(cells,'guardianphone')[:50],'guardian_email':val(cells,'guardianemail')[:150],'guardian_occupation':val(cells,'guardianoccupation')[:150],'guardian_address':val(cells,'guardianaddress')[:500],'emergency_name':val(cells,'emergencyname')[:150],'emergency_phone':val(cells,'emergencyphone')[:50],'status':status})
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
        f=request.form; username=f.get('username','').strip(); password=f.get('password',''); name=f.get('full_name','').strip(); role=f.get('role',''); assigned=f.get('assigned_class') or None
        linked_student=f.get('student_id','').strip(); linked_children=[x for x in request.form.getlist('child_ids') if x.isdigit()]
        if not username or not password or len(password)<12 or not name or role not in ASSIGNABLE_ROLES:
            flash('Provide a name, username, supported role, and password of at least 12 characters.','error')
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
                cur=conn.execute('INSERT INTO users(username,password_hash,full_name,role,assigned_class,student_id,must_change_password) VALUES(?,?,?,?,?,?,1)',(username,generate_password_hash(password),name,role,assigned if role not in {'Parent/Guardian','Student'} else None,int(linked_student) if linked_student else None))
                if role=='Parent/Guardian':
                    child_ids=set(int(x) for x in linked_children)
                    if linked_student: child_ids.add(int(linked_student))
                    for child_id in child_ids:
                        conn.execute('INSERT OR IGNORE INTO parent_children(user_id,student_id) VALUES(?,?)',(cur.lastrowid,child_id))
                conn.commit(); audit('create','user',cur.lastrowid,username); flash('User account created. The user must change the temporary password at first sign-in. Parent accounts are linked to all selected children.','success')
            except sqlite3.IntegrityError: flash('Username already exists.','error')
        return redirect(url_for('users'))
    all_students=conn.execute('SELECT id,admission_no,first_name,last_name FROM students ORDER BY last_name,first_name').fetchall()
    user_rows=conn.execute('SELECT u.*,s.admission_no linked_admission_no,s.first_name linked_first_name,s.last_name linked_last_name FROM users u LEFT JOIN students s ON s.id=u.student_id ORDER BY u.id DESC').fetchall()
    parent_child_map={r['user_id']:[x['student_id'] for x in conn.execute('SELECT student_id FROM parent_children WHERE user_id=?',(r['id'],)).fetchall()] for r in user_rows if r['role']=='Parent/Guardian'}
    return render_template('users.html', users=user_rows, roles=ASSIGNABLE_ROLES, classes=conn.execute('SELECT * FROM classes WHERE active=1 ORDER BY id').fetchall(), students=all_students,parent_child_map=parent_child_map)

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

@app.route('/users/<int:user_id>/toggle', methods=['POST'])
@roles_required('Administrator')
def user_toggle(user_id):
    if user_id == current_user()['id']: flash('You cannot deactivate your own account.','error')
    else:
        u=db().execute('SELECT * FROM users WHERE id=?',(user_id,)).fetchone()
        if u: db().execute('UPDATE users SET active=? WHERE id=?',(0 if u['active'] else 1,user_id)); db().commit(); audit('change_status','user',user_id,u['username']); flash('User account status updated.','success')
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
    records=conn.execute("SELECT * FROM school_records WHERE student_id=? AND module_key IN ('attendance','assessments') ORDER BY COALESCE(event_date,created_at) DESC,id DESC LIMIT 100",(student_id,)).fetchall()
    attendance=[]; results=[]
    for row in records:
        try: payload=json.loads(row['payload_json'])
        except (ValueError,TypeError): payload={}
        item=dict(row); item['payload']=payload
        if row['module_key']=='attendance': attendance.append(item)
        elif row['module_key']=='assessments': results.append(item)
    timetable=conn.execute("SELECT * FROM school_records WHERE module_key='timetable' AND class_name=? ORDER BY id",(student['class_name'] or '',)).fetchall()
    lessons=[]
    for row in timetable:
        try: payload=json.loads(row['payload_json'])
        except (ValueError,TypeError): payload={}
        item=dict(row); item['payload']=payload; lessons.append(item)
    return render_template('portal.html',student=student,children=children,payments=payments,invoices=invoices,attendance=attendance,results=results,lessons=lessons,portal_role=user['role'])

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
@roles_required('Administrator')
def download_backup():
    import tempfile
    source=sqlite3.connect(DB_PATH, timeout=15)
    target=sqlite3.connect(':memory:')
    try:
        source.backup(target)
        data='\n'.join(target.iterdump()).encode('utf-8')
    finally:
        source.close(); target.close()
    # Ship a portable SQL backup rather than relying on SQLite's newer serialize API.
    audit('backup','database',None,'Administrator downloaded a SQL database backup')
    return send_file(io.BytesIO(data),as_attachment=True,download_name=f'kings_gate_backup_{date.today().isoformat()}.sql',mimetype='application/sql')

ALLOWED_DOCUMENT_EXTENSIONS={'pdf','png','jpg','jpeg','docx','xlsx','csv','txt'}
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
            mime=mimetypes.guess_type(original)[0] or 'application/octet-stream'
            cur=conn.execute('INSERT INTO document_files(original_name,stored_name,mime_type,size_bytes,category,student_id,uploaded_by) VALUES(?,?,?,?,?,?,?)',(original,stored,mime,size,category,student_id,current_user()['id']))
            conn.commit(); audit('upload','document',cur.lastrowid,f'{original} ({size} bytes)')
            flash('Document uploaded to private storage.','success')
        except Exception:
            if os.path.exists(path): os.remove(path)
            raise
        return redirect(url_for('document_files'))
    rows=conn.execute('SELECT d.*,u.full_name uploader,s.admission_no,s.first_name,s.last_name FROM document_files d JOIN users u ON u.id=d.uploaded_by LEFT JOIN students s ON s.id=d.student_id ORDER BY d.id DESC LIMIT 300').fetchall()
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
    rows=db().execute('SELECT a.*,u.username FROM audit_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 250').fetchall()
    return render_template('audit.html', rows=rows)


# Integrated operational registers. Each register stores validated, searchable records in the
# same database as students, staff accounts, fees, and audit events. External services are
# intentionally marked as configuration-dependent and are not simulated.
MODULES = {
 'staff': {'label':'Staff & HR','roles':{'Administrator','Proprietor','Headteacher'},'description':'Staff profiles, employment, qualifications, responsibilities and leave records. Payroll calculations require a separately configured payroll policy.','fields':[
  ('full_name','Full name','text',True),('staff_number','Staff number','text',False),('position','Position','text',True),('department','Department','text',False),('phone','Phone','text',False),('email','Email','text',False),('qualification','Qualifications','text',False),('employment_date','Employment date','date',False),('line_manager','Line manager','text',False),('employment_status','Employment status','select:Active|On leave|Suspended|Separated',True)]},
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
 'admissions': {'label':'Admissions Applications','roles':{'Administrator','Headteacher','Admissions Officer'},'description':'Track applicants, application decisions and conversion into student records.','fields':[
  ('applicant_name','Applicant full name','text',True),('date_of_birth','Date of birth','date',False),('requested_class','Requested class','class',True),('guardian_name','Parent or guardian','text',True),('guardian_phone','Guardian phone','text',True),('application_date','Application date','date',True),('application_status','Application status','select:Received|Under review|Accepted|Waitlisted|Rejected|Enrolled',True),('decision_notes','Decision notes','textarea',False)]},
 'calendar': {'label':'School Calendar','roles':{'Administrator','Proprietor','Headteacher','Admissions Officer','Class Teacher','Subject Teacher','Teacher','Accountant','Librarian','Storekeeper'},'description':'School events, term dates, meetings, holidays and examinations.','fields':[
  ('event_name','Event name','text',True),('event_type','Event type','select:Term date|Examination|Holiday|PTA meeting|Staff meeting|School event|Extracurricular',True),('event_date','Date','date',True),('end_date','End date','date',False),('location','Location','text',False),('details','Details','textarea',False)]},
 'announcements': {'label':'Announcements','roles':{'Administrator','Proprietor','Headteacher'},'description':'In-app school announcements. SMS and email delivery require configured provider credentials.','fields':[
  ('announcement_title','Title','text',True),('audience','Audience','select:All staff|Teachers|Parents|Students|Specific class',True),('class_name','Class, if applicable','class',False),('publish_date','Publish date','date',True),('message','Message','textarea',True),('announcement_status','Status','select:Draft|Published|Archived',True)]},
 'library': {'label':'Library','roles':{'Administrator','Headteacher','Librarian'},'description':'Book catalogue and issue/return tracking register.','fields':[
  ('book_title','Book title','text',True),('book_code','Book ID / ISBN','text',False),('author','Author','text',False),('category','Category','text',False),('transaction_type','Record type','select:Book registered|Book issued|Book returned|Lost|Damaged',True),('borrower_name','Borrower name','text',False),('borrower_admission_no','Student admission number','text',False),('event_date','Transaction date','date',True),('due_date','Due date','date',False)]},
 'inventory': {'label':'Inventory & Stores','roles':{'Administrator','Proprietor','Headteacher','Storekeeper'},'description':'Stock and school asset register.','fields':[
  ('item_name','Item name','text',True),('item_code','Asset / stock code','text',False),('category','Category','text',True),('quantity','Quantity','number',True),('minimum_stock','Low-stock alert level','number',False),('unit','Unit','text',False),('transaction_type','Transaction','select:Stock in|Stock out|Allocated|Damaged|Missing|Stocktake',True),('location','Location / department','text',False),('event_date','Transaction date','date',True),('supplier','Supplier','text',False),('notes','Notes','textarea',False)]},
 'finance': {'label':'Income & Expenditure','roles':{'Administrator','Proprietor','Accountant'},'description':'Record non-fee income and expenditure. This is a register, not a reconciled general ledger or statutory financial statement.','fields':[
  ('transaction_type','Transaction type','select:Income|Expenditure',True),('category','Category','text',True),('description','Description','text',True),('amount_cedis','Amount (GHS)','number',True),('event_date','Transaction date','date',True),('payment_method','Payment method','select:Cash|Bank transfer|MTN MoMo|Telecel Cash|AT Money|Other',True),('reference','Reference','text',False),('notes','Notes','textarea',False)]},
 'procurement': {'label':'Procurement & Suppliers','roles':{'Administrator','Proprietor','Accountant','Headteacher'},'description':'Track purchase requests and supplier orders. Supplier payments remain in the financial register.','fields':[
  ('supplier_name','Supplier name','text',True),('request_title','Item or service','text',True),('requested_by','Requested by','text',True),('request_date','Request date','date',True),('amount_cedis','Estimated amount (GHS)','number',False),('approval_status','Approval status','select:Requested|Approved|Rejected|Ordered|Received|Cancelled',True),('purchase_order','Purchase order reference','text',False),('notes','Notes','textarea',False)]},
 'transport': {'label':'Transport','roles':{'Administrator','Proprietor','Headteacher'},'description':'Vehicle, route, driver and student transport assignment register.','fields':[
  ('vehicle_registration','Vehicle registration','text',True),('vehicle_type','Vehicle type','text',False),('driver_name','Driver','text',False),('route_name','Route','text',True),('stop_name','Stop','text',False),('student_id','Student, if assigned','student',False),('event_date','Effective date','date',True),('transport_status','Status','select:Active|Maintenance|Inactive',True),('notes','Notes','textarea',False)]},
 'boarding': {'label':'Boarding & Dormitory','roles':{'Administrator','Proprietor','Headteacher'},'description':'Optional boarding register. Use only if the school operates boarding facilities.','fields':[
  ('student_id','Student','student',True),('dormitory','Dormitory','text',True),('room','Room','text',True),('bed','Bed','text',False),('event_date','Allocation date','date',True),('boarding_status','Status','select:Allocated|Moved|Checked out',True),('notes','Notes','textarea',False)]},
 'welfare': {'label':'Student Welfare & Safeguarding','roles':{'Administrator','Headteacher'},'description':'Restricted welfare register. Enter only necessary information. Access is limited to the designated safeguarding roles.','fields':[
  ('student_id','Student','student',True),('event_date','Incident date','date',True),('case_type','Case type','select:Welfare|Discipline|Safeguarding|Referral',True),('priority','Priority','select:Low|Medium|High|Urgent',True),('summary','Restricted summary','textarea',True),('follow_up','Follow-up action','textarea',False),('case_status','Case status','select:Open|Under review|Referred|Closed',True)]},
 'health': {'label':'School Health Register','roles':{'Administrator','Headteacher'},'description':'Restricted basic health and clinic visit register. Store only necessary health information and restrict access.','fields':[
  ('student_id','Student','student',True),('event_date','Visit date','date',True),('visit_reason','Reason for visit','text',True),('action_taken','Action taken','textarea',False),('guardian_contacted','Guardian contacted','select:Yes|No|Not required',True),('referral','Referral','text',False)]},
 'documents': {'label':'Document Register','roles':{'Administrator','Headteacher','Admissions Officer'},'description':'Register document metadata and storage references. Use the private document upload register for file storage.','fields':[
  ('document_title','Document title','text',True),('document_category','Category','select:Student|Staff|School|Finance|Policy|Other',True),('related_person','Related student or staff','text',False),('document_reference','Secure storage reference','text',False),('event_date','Document date','date',False),('access_level','Access level','select:Restricted|Staff only|Management',True),('notes','Notes','textarea',False)]},
}
MODULES['staff']['roles'].update({'Administrator'})
# Records module route and helpers
def _module_allowed(key):
    cfg = MODULES.get(key)
    if not cfg: abort(404)
    role = current_user()['role']
    if role not in cfg['roles']:
        abort(403)
    if role in {'Class Teacher','Subject Teacher','Teacher'} and key in {'attendance','assessments','timetable'}:
        assigned = current_user()['assigned_class']
        if not assigned: abort(403)
    return cfg

def _module_rows(key):
    cfg = _module_allowed(key)
    user = current_user()
    sql = 'SELECT r.*,s.admission_no,s.first_name,s.last_name FROM school_records r LEFT JOIN students s ON s.id=r.student_id WHERE r.module_key=?'
    args = [key]
    if user['role'] in {'Class Teacher','Subject Teacher','Teacher'} and key in {'attendance','assessments','timetable'}:
        sql += ' AND r.class_name=?'; args.append(user['assigned_class'])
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
    for name,label,kind,required in cfg['fields']:
        options=[]
        if kind.startswith('select:'):
            options=kind.split(':',1)[1].split('|')
            kind='select'
        elif kind=='class':
            options=[r['name'] for r in db().execute('SELECT name FROM classes WHERE active=1 ORDER BY id').fetchall()]
            kind='select'
        elif kind=='student':
            students=db().execute("SELECT id,admission_no,first_name,last_name FROM students WHERE status='Active' ORDER BY last_name,first_name").fetchall()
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
    title_key=next((x[0] for x in cfg['fields'] if x[0] in {'full_name','subject_name','event_name','announcement_title','book_title','item_name','description','applicant_name','request_title','route_name','vehicle_registration','document_title','assessment_name','staff_name'}),None)
    title=str(payload.get(title_key) or cfg['label'])[:200]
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
    if current_user()['role'] in {'Class Teacher','Subject Teacher','Teacher'} and key in {'attendance','assessments','timetable'}:
        if class_name != current_user()['assigned_class']:
            raise ValueError('Your account is limited to its assigned class.')
        if student_id:
            row=db().execute('SELECT c.name FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.id=?',(student_id,)).fetchone()
            if not row or row['name'] != current_user()['assigned_class']:
                raise ValueError('The selected student is outside your assigned class.')
    event_date=payload.get('event_date') or payload.get('application_date') or payload.get('publish_date') or payload.get('request_date')
    amount=payload.get('amount_cedis')
    status=payload.get('attendance_status') or payload.get('application_status') or payload.get('announcement_status') or payload.get('approval_status') or payload.get('employment_status') or payload.get('boarding_status') or payload.get('transport_status') or payload.get('case_status') or payload.get('transaction_type') or 'Recorded'
    now=date.today().isoformat()
    if record_id:
        old=db().execute('SELECT id FROM school_records WHERE id=? AND module_key=?',(record_id,key)).fetchone()
        if not old: abort(404)
        db().execute('UPDATE school_records SET title=?,payload_json=?,student_id=?,class_name=?,event_date=?,amount_cedis=?,status=?,updated_by=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND module_key=?',
          (title,json.dumps(payload,ensure_ascii=False),student_id,class_name,event_date,amount,status,current_user()['id'],record_id,key))
        audit('update',key,record_id,f"Updated {cfg['label']} record")
    else:
        cur=db().execute('INSERT INTO school_records(module_key,title,payload_json,student_id,class_name,event_date,amount_cedis,status,created_by,updated_by) VALUES(?,?,?,?,?,?,?,?,?,?)',
          (key,title,json.dumps(payload,ensure_ascii=False),student_id,class_name,event_date,amount,status,current_user()['id'],current_user()['id']))
        record_id=cur.lastrowid
        audit('create',key,record_id,f"Created {cfg['label']} record")
    db().commit()
    return record_id

@app.route('/modules/<key>')
@login_required
def module_list(key):
    cfg=_module_allowed(key)
    rows=_module_rows(key)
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
    return render_template('module_list.html',cfg=cfg,key=key,records=unpacked,inventory_summary=inventory_summary,search=search,selected_record=selected_record,staff_choices=staff_choices)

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
    return render_template('module_form.html',cfg=cfg,key=key,fields=fields,record=None)

@app.route('/modules/admissions/<int:record_id>/convert',methods=['POST'])
@roles_required('Administrator','Headteacher','Admissions Officer')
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
    existing=conn.execute('SELECT id FROM students WHERE lower(first_name)=lower(?) AND lower(last_name)=lower(?) AND COALESCE(dob,'')=COALESCE(?,'') LIMIT 1',(name[0],name[-1],payload.get('date_of_birth') or None)).fetchone()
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
    if current_user()['role'] in {'Class Teacher','Subject Teacher','Teacher'} and key in {'attendance','assessments','timetable'} and row['class_name'] != current_user()['assigned_class']:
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
    return render_template('module_form.html',cfg=cfg,key=key,fields=_field_definitions(cfg),record=payload,record_id=record_id)

@app.route('/modules/<key>/export.csv')
@login_required
def module_export(key):
    cfg=_module_allowed(key)
    rows=_module_rows(key)
    output=io.StringIO()
    writer=csv.writer(output)
    writer.writerow(['Record ID','Title','Date','Status','Student Admission No','Student Name','Details'])
    for r in rows:
        writer.writerow([r['id'],r['title'],r['event_date'] or '',r['status'],r['admission_no'] or '',(r['first_name'] or '')+' '+(r['last_name'] or ''),r['payload_json']])
    response=make_response('\ufeff'+output.getvalue())
    response.headers['Content-Type']='text/csv; charset=utf-8'
    response.headers['Content-Disposition']=f'attachment; filename="{key}-records.csv"'
    audit('export',key,None,f"Exported {cfg['label']} CSV")
    return response

@app.after_request
def security_headers(response):
    response.headers.setdefault('X-Content-Type-Options','nosniff')
    response.headers.setdefault('X-Frame-Options','DENY')
    response.headers.setdefault('Referrer-Policy','strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy','camera=(), microphone=(), geolocation=()')
    if session.get('user_id'):
        response.headers['Cache-Control']='no-store, private'
    return response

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
@app.errorhandler(404)
def missing(_): return render_template('error.html', code=404, message='The requested record or page was not found.'),404

init_db()
if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', host='0.0.0.0', port=int(os.environ.get('PORT','5000')))
