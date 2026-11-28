#!/usr/bin/env python3
"""
Flask server for DMLM - chat (with token streaming) + image generation + file-backed sessions.
"""

import json
import os
import sys
import glob
import time
import base64
import re
from functools import wraps

import requests
from flask import Flask, Response, jsonify, request, send_from_directory, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

BASEDIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASEDIR, 'config.json')
SESSIONS_DIR = os.path.join(BASEDIR, 'sessions')
UPLOAD_DIR = os.path.join(BASEDIR, 'uploads')
USERS_FILE = os.path.join(BASEDIR, 'data', 'users.json')
KIRA_BASE = 'https://kiraai.vn/api/v1'

# ============================================================================
# Database Configuration
# ============================================================================
app = Flask(__name__, static_folder=BASEDIR, static_url_path='')
app.secret_key = os.environ.get('SECRET_KEY', 'dmlm-dev-secret-change-in-production')

db_url = os.environ.get('DATABASE_URL')
if db_url:
    # Render provides postgres:// urls, which SQLAlchemy needs as postgresql://
    if db_url.startswith('postgres://'):
        db_url = db_url.replace('postgres://', 'postgresql://', 1)
else:
    db_url = f"sqlite:///{os.path.join(BASEDIR, 'dmlm.db')}"

app.config['SQLALCHEMY_DATABASE_URI'] = db_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# ============================================================================
# Database Models
# ============================================================================
class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    created = db.Column(db.BigInteger, default=lambda: int(time.time() * 1000))

    def to_dict(self):
        return {
            'username': self.username,
            'is_admin': self.is_admin,
            'created': self.created
        }

class ChatSession(db.Model):
    __tablename__ = 'chat_sessions'
    id = db.Column(db.String(128), primary_key=True) # sid
    title = db.Column(db.String(256), default='New chat')
    messages = db.Column(db.Text, default='[]') # JSON string
    model = db.Column(db.String(128))
    files = db.Column(db.Text, default='[]') # JSON string
    username = db.Column(db.String(80), nullable=True, index=True)
    ts = db.Column(db.BigInteger, default=lambda: int(time.time() * 1000))

    def to_dict(self):
        try: msgs = json.loads(self.messages) if self.messages else []
        except: msgs = []
        try: fls = json.loads(self.files) if self.files else []
        except: fls = []
        res = {
            'id': self.id,
            'title': self.title,
            'messages': msgs,
            'ts': self.ts,
            'model': self.model,
            'files': fls
        }
        if self.username:
            res['username'] = self.username
        return res

# ============================================================================
# User helpers
# ============================================================================
def _load_user(username):
    return User.query.filter_by(username=username).first()

def _get_current_user():
    """Get the currently logged-in user from session."""
    if 'username' in session:
        return _load_user(session['username'])
    return None

def login_required(f):
    """Decorator to require login for API endpoints."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'username' not in session:
            return jsonify({'error': 'Authentication required'}), 401
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    """Decorator to require admin role for API endpoints."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'username' not in session:
            return jsonify({'error': 'Authentication required'}), 401
        user = _get_current_user()
        if not user or not user.is_admin:
            return jsonify({'error': 'Admin access required'}), 403
        return f(*args, **kwargs)
    return decorated_function

# ============================================================================
# Config / API key
# ============================================================================
DEFAULT_CONFIG = {
    'api_key': '',
    'default_model': 'deepseek-v4.1-flash-1017-free',
    'image_model': 'kira_35fbc41b272edf5df4c16e566d086ec1',
    'port': 5000,
}

MODELS = [
    'deepseek-v4.1-flash-1017-free',
    'deepseek-v4-flash-sale',
    'deepseek-v4-aoi',
    'claude-3.5-sonnet',
    'qwen4-max-free'
]

def load_config():
    try:
        with open(CONFIG_FILE) as f:
            cfg = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        cfg = {}
    return {**DEFAULT_CONFIG, **(cfg or {})}

def save_config(cfg):
    with open(CONFIG_FILE, 'w') as f:
        json.dump(cfg, f, indent=2)

def mask_key(key):
    if not key: return ''
    if len(key) <= 12: return key[:2] + '***'
    return key[:10] + '...' + key[-4:]

def get_api_key():
    if os.environ.get('KIRA_API_KEY'): return os.environ.get('KIRA_API_KEY')
    if os.environ.get('API_KEY'): return os.environ.get('API_KEY')
    cfg = load_config()
    if len(sys.argv) > 1: return sys.argv[1]
    return cfg.get('api_key', '')

KIRA_KEY = get_api_key()
CONFIG = load_config()
PORT = int(os.environ.get('PORT') or CONFIG.get('port') or 5000)

# ============================================================================
# Database Helpers & Migration
# ============================================================================
def _load_session(session_id):
    s = ChatSession.query.filter_by(id=session_id).first()
    return s.to_dict() if s else None

def _save_session(session_id, data):
    s = ChatSession.query.filter_by(id=session_id).first()
    msgs_json = json.dumps(data.get('messages', []))
    files_json = json.dumps(data.get('files', []))
    title = data.get('title', 'New chat')
    ts = data.get('ts') or int(time.time() * 1000)
    model = data.get('model', CONFIG.get('default_model'))
    username = data.get('username')

    if not s:
        s = ChatSession(
            id=session_id,
            title=title,
            messages=msgs_json,
            model=model,
            files=files_json,
            username=username,
            ts=ts
        )
        db.session.add(s)
    else:
        s.title = title
        s.messages = msgs_json
        s.model = model
        s.files = files_json
        s.ts = ts
        if username:
            s.username = username

    db.session.commit()

def _delete_session(session_id):
    s = ChatSession.query.filter_by(id=session_id).first()
    if s:
        db.session.delete(s)
        db.session.commit()

def _list_sessions():
    sessions = ChatSession.query.order_by(ChatSession.ts.desc()).all()
    return {s.id: s.to_dict() for s in sessions}

def _init_db_and_migrate():
    with app.app_context():
        db.create_all()
        # Default admin check
        if not User.query.filter_by(username='admin').first():
            admin_user = User(
                username='admin',
                password_hash=generate_password_hash('admin123'),
                is_admin=True,
                created=int(time.time() * 1000)
            )
            db.session.add(admin_user)
            db.session.commit()

        # Migrate users.json if exists
        if os.path.exists(USERS_FILE):
            try:
                with open(USERS_FILE) as f:
                    users_data = json.load(f)
                for uname, udata in users_data.items():
                    if not User.query.filter_by(username=uname).first():
                        u = User(
                            username=uname,
                            password_hash=udata.get('password_hash'),
                            is_admin=udata.get('is_admin', False),
                            created=udata.get('created', int(time.time() * 1000))
                        )
                        db.session.add(u)
                db.session.commit()
                # Rename instead of delete to be safe
                os.rename(USERS_FILE, USERS_FILE + '.bak')
            except Exception as e:
                print(f"Error migrating users.json: {e}")

        # Migrate sessions/*.json if exists
        migration_count = 0
        for path in glob.glob(os.path.join(SESSIONS_DIR, '*.json')):
            if path.endswith('.json'):
                try:
                    with open(path, encoding='utf-8') as f:
                        sdata = json.load(f)
                    sid = sdata.get('id') or os.path.basename(path)[:-5]
                    if not ChatSession.query.filter_by(id=sid).first():
                        _save_session(sid, sdata)
                        migration_count += 1
                    # Move to bak
                    os.rename(path, path + '.bak')
                except Exception as e:
                    print(f"Error migrating session file {path}: {e}")
        if migration_count > 0:
            print(f"Migrated {migration_count} session files to database.")

_init_db_and_migrate()

# ============================================================================
# API Endpoints
# ============================================================================
@app.route('/settings', methods=['GET'])
def get_settings():
    cfg = load_config()
    key = cfg.get('api_key', '')
    return jsonify({'api_key_set': bool(key), 'api_key_masked': mask_key(key)})

@app.route('/settings', methods=['POST'])
def post_settings():
    global KIRA_KEY
    data = request.json or {}
    key = (data.get('api_key') or '').strip()
    cfg = load_config()
    cfg['api_key'] = key
    save_config(cfg)
    KIRA_KEY = key
    return jsonify({'ok': True, 'api_key_masked': mask_key(key)})

# ============================================================================
# Auth Endpoints
# ============================================================================
@app.route('/api/signup', methods=['POST'])
def signup():
    data = request.json or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    if len(username) < 3:
        return jsonify({'error': 'Username must be at least 3 characters'}), 400
    if len(password) < 6:
        return jsonify({'error': 'Password must be at least 6 characters'}), 400

    if User.query.filter_by(username=username).first():
        return jsonify({'error': 'Username already exists'}), 409

    new_user = User(
        username=username,
        password_hash=generate_password_hash(password),
        is_admin=False,
        created=int(time.time() * 1000)
    )
    db.session.add(new_user)
    db.session.commit()

    session['username'] = username
    return jsonify({'ok': True, 'username': username}), 201

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400

    user = User.query.filter_by(username=username).first()
    if not user or not check_password_hash(user.password_hash, password):
        return jsonify({'error': 'Invalid username or password'}), 401

    session['username'] = username
    return jsonify({'ok': True, 'username': username, 'is_admin': user.is_admin})

@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'ok': True})

@app.route('/api/me', methods=['GET'])
def me():
    user = _get_current_user()
    if not user:
        return jsonify({'logged_in': False})
    return jsonify({
        'logged_in': True,
        'username': user.username,
        'is_admin': user.is_admin
    })

# ============================================================================
# Admin Endpoints
# ============================================================================
@app.route('/api/admin/stats', methods=['GET'])
@login_required
def admin_stats():
    user = _get_current_user()
    if not user.is_admin:
        return jsonify({'error': 'Admin access required'}), 403

    users = User.query.all()
    # Compute stats per user
    user_stats = []
    total_msgs = 0
    total_sess = ChatSession.query.count()

    for u in users:
        # Get session count and total messages for this user
        user_sessions = ChatSession.query.filter_by(username=u.username).all()
        s_count = len(user_sessions)
        m_count = 0
        last_act = 0
        for s in user_sessions:
            try: msgs = json.loads(s.messages)
            except: msgs = []
            m_count += len(msgs)
            if s.ts > last_act: last_act = s.ts

        total_msgs += m_count
        user_stats.append({
            'username': u.username,
            'is_admin': u.is_admin,
            'created': u.created,
            'session_count': s_count,
            'total_messages': m_count,
            'last_active': last_act
        })

    # Sort by last_active desc
    user_stats.sort(key=lambda x: x['last_active'], reverse=True)

    totals = {
        'users': len(users),
        'sessions': total_sess,
        'messages': total_msgs
    }

    return jsonify({'users': user_stats, 'totals': totals})

@app.route('/api/admin/users', methods=['GET'])
@login_required
def admin_users():
    user = _get_current_user()
    if not user.is_admin:
        return jsonify({'error': 'Admin access required'}), 403

    users = User.query.all()
    return jsonify({'users': [u.to_dict() for u in users]})

@app.route('/sessions', methods=['GET'])
@login_required
def list_sessions_route():
    user = _get_current_user()
    is_admin = user.is_admin
    username = session['username']

    if is_admin:
        sessions = ChatSession.query.order_by(ChatSession.ts.desc()).all()
    else:
        # Regular users see only their own sessions (or legacy unassigned)
        sessions = ChatSession.query.filter(
            (ChatSession.username == username) | (ChatSession.username == None)
        ).order_by(ChatSession.ts.desc()).all()

    return jsonify([s.to_dict() for s in sessions])

@app.route('/sessions', methods=['POST'])
@login_required
def create_session_route():
    data = request.json or {}
    sid = data.get('id') or ('c_' + str(int(time.time() * 1000)) + '_' + os.urandom(4).hex())
    session_data = {
        'id': sid,
        'title': data.get('title', 'New chat'),
        'messages': [],
        'ts': int(time.time() * 1000),
        'model': data.get('model', CONFIG.get('default_model')),
        'files': [],
        'username': session['username']
    }
    _save_session(sid, session_data)
    return jsonify(session_data), 201

@app.route('/sessions/<sid>', methods=['GET', 'PUT', 'DELETE'])
@login_required
def session_route(sid):
    user = _get_current_user()
    is_admin = user.is_admin
    username = session['username']

    s = ChatSession.query.filter_by(id=sid).first()
    if not s: return (jsonify({'error': 'Not found'}), 404)

    # Check access
    if not is_admin and s.username != username:
        return (jsonify({'error': 'Not found'}), 404)

    if request.method == 'GET':
        return jsonify(s.to_dict())

    if request.method == 'PUT':
        data = request.json
        s.title = data.get('title', s.title)
        if 'messages' in data:
            s.messages = json.dumps(data['messages'])
        if 'ts' in data:
            s.ts = data['ts']
        if 'model' in data:
            s.model = data['model']
        if 'files' in data:
            s.files = json.dumps(data['files'])
        db.session.commit()
        return jsonify(s.to_dict())

    if request.method == 'DELETE':
        db.session.delete(s)
        db.session.commit()
        return jsonify({'ok': True})

@app.route('/upload', methods=['POST'])
@login_required
def upload_files():
    user = _get_current_user()
    is_admin = user.is_admin
    username = session['username']

    files = request.files.getlist('files')
    sid = request.form.get('sessionId')
    saved = []
    for f in files:
        if f.filename:
            name = os.path.basename(f.filename)
            f.save(os.path.join(UPLOAD_DIR, name))
            saved.append(name)
    if sid:
        s = ChatSession.query.filter_by(id=sid).first()
        if s:
            # Check access
            if not is_admin and s.username != username:
                return jsonify({'error': 'Not found'}), 404

            fls = json.loads(s.files) if s.files else []
            for n in saved:
                if n not in fls: fls.append(n)
            s.files = json.dumps(fls)
            db.session.commit()
    return jsonify({'ok': True, 'files': saved})

@app.route('/v1/chat/completions', methods=['POST'])
@login_required
def chat_completions():
    user = _get_current_user()
    is_admin = user.is_admin
    username = session['username']

    data = request.json or {}
    sid = data.get('sessionId')
    messages = data.get('messages') or []
    model = data.get('model') or CONFIG.get('default_model')

    # Inject file context
    file_context = ""
    if sid:
        s = ChatSession.query.filter_by(id=sid).first()
        if s:
            # Check access
            if not is_admin and s.username != username:
                return jsonify({'error': 'Not found'}), 404

            fls = json.loads(s.files) if s.files else []
            if fls:
                file_context = "Context from uploaded files:\n"
                for fname in fls:
                    fpath = os.path.join(UPLOAD_DIR, fname)
                    if not os.path.exists(fpath):
                        continue
                    ext = os.path.splitext(fname)[1].lower()
                    if ext == '.pdf':
                        try:
                            import pypdf
                            reader = pypdf.PdfReader(fpath)
                            text_parts = []
                            for i, page in enumerate(reader.pages):
                                if i >= 20:
                                    text_parts.append("\n[... PDF truncated at page 20 ...]")
                                    break
                                pt = page.extract_text()
                                if pt:
                                    text_parts.append(pt)
                            pdf_text = "\n".join(text_parts).strip()
                            file_content = pdf_text[:12000] if pdf_text else "[PDF file attached, but no text could be extracted]"
                        except Exception as e:
                            file_content = f"[Error reading PDF: {str(e)}]"
                    else:
                        try:
                            with open(fpath, 'r', encoding='utf-8', errors='ignore') as f:
                                file_content = f.read(8000)
                        except Exception as e:
                            file_content = f"[Error reading file: {str(e)}]"

                    file_context += f"\n--- File: {fname} ---\n{file_content}\n"

    if file_context:
        messages.insert(0, {'role': 'system', 'content': file_context})

    def generate():
        try:
            r = requests.post(f'{KIRA_BASE}/chat/completions',
                headers={'Authorization': f'Bearer {KIRA_KEY}', 'Content-Type': 'application/json'},
                json={'model': model, 'messages': messages, 'stream': True},
                stream=True, timeout=120)
            for line in r.iter_lines(decode_unicode=True):
                if line: yield f"{line}\n\n"
        except Exception as e: yield f"data: {json.dumps({'error': str(e)})}\n\n"

    return Response(generate(), mimetype='text/event-stream')

@app.route('/kira', methods=['POST'])
@login_required
def generate_image():
    import subprocess
    data = request.json or {}
    cmd = [sys.executable, 'kira_image.py', KIRA_KEY, data.get('prompt'), data.get('model', 'kira-3.0-image'), data.get('aspect', '16:9')]
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=180, cwd=BASEDIR)
        return jsonify({'ok': True})
    except Exception as e: return jsonify({'error': str(e)}), 500

@app.route('/output.png')
def output_image(): return send_from_directory(BASEDIR, 'output.png')

@app.route('/')
def serve_ui(): return send_from_directory(BASEDIR, 'index.html')

if __name__ == '__main__':
    print(f"DMLM Server on http://localhost:{PORT}")
    app.run(host='0.0.0.0', port=PORT, debug=False)
