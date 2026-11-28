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
from werkzeug.security import generate_password_hash, check_password_hash

BASEDIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASEDIR, 'config.json')
SESSIONS_DIR = os.path.join(BASEDIR, 'sessions')
UPLOAD_DIR = os.path.join(BASEDIR, 'uploads')
USERS_FILE = os.path.join(BASEDIR, 'data', 'users.json')
KIRA_BASE = 'https://kiraai.vn/api/v1'

# Ensure folders exist
os.makedirs(os.path.dirname(USERS_FILE), exist_ok=True)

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

# Ensure folders exist
os.makedirs(SESSIONS_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

# ============================================================================
# User helpers
# ============================================================================
def _load_users():
    try:
        with open(USERS_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

def _save_users(users):
    with open(USERS_FILE, 'w') as f:
        json.dump(users, f, indent=2)

def _get_current_user():
    """Get the currently logged-in user from session."""
    if 'username' in session:
        users = _load_users()
        return users.get(session['username'])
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
        if not user or not user.get('is_admin', False):
            return jsonify({'error': 'Admin access required'}), 403
        return f(*args, **kwargs)
    return decorated_function

# ============================================================================
# Config / API key
# ============================================================================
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

app = Flask(__name__, static_folder=BASEDIR, static_url_path='')
app.secret_key = os.environ.get('SECRET_KEY', 'dmlm-dev-secret-change-in-production')

# Initialize admin user if not exists
def _init_admin():
    users = _load_users()
    if 'admin' not in users:
        users['admin'] = {
            'username': 'admin',
            'password_hash': generate_password_hash('admin123'),
            'is_admin': True,
            'created': int(time.time() * 1000)
        }
        _save_users(users)

_init_admin()

# ============================================================================
# Session helpers
# ============================================================================
def _sanitize_title(title):
    # Remove non-alphanumeric characters, replace spaces with underscores, and limit length
    sanitized = re.sub(r'[^a-zA-Z0-9\s-]', '', title)
    sanitized = re.sub(r'\s+', '_', sanitized).strip('_')
    return sanitized or 'New_chat'

def _find_session_file(session_id):
    # Find any file starting with session_id_
    pattern = os.path.join(SESSIONS_DIR, f'{session_id}_*.json')
    matches = glob.glob(pattern)
    if matches:
        return matches[0]
    # Fallback for old files without title suffix
    return os.path.join(SESSIONS_DIR, f'{session_id}.json')

def _session_path(session_id):
    return _find_session_file(session_id)

def _load_session_file(session_id):
    path = _find_session_file(session_id)
    try:
        with open(path) as f: return json.load(f)
    except: return None

def _save_session_file(session_id, data):
    new_title = _sanitize_title(data.get('title', 'New_chat'))
    new_path = os.path.join(SESSIONS_DIR, f'{session_id}_{new_title}.json')

    old_path = _find_session_file(session_id)

    with open(new_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)

    # If the filename changed (title changed), remove the old one
    if old_path != new_path and os.path.exists(old_path):
        try: os.remove(old_path)
        except: pass

def _list_sessions():
    sessions = {}
    for path in glob.glob(os.path.join(SESSIONS_DIR, '*.json')):
        try:
            with open(path) as f:
                data = json.load(f)
            sid = data.get('id') or os.path.basename(path)[:-5]
            sessions[sid] = data
        except: continue
    return sessions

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

    users = _load_users()
    if username in users:
        return jsonify({'error': 'Username already exists'}), 409

    users[username] = {
        'username': username,
        'password_hash': generate_password_hash(password),
        'is_admin': False,
        'created': int(time.time() * 1000)
    }
    _save_users(users)

    session['username'] = username
    return jsonify({'ok': True, 'username': username}), 201

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400

    users = _load_users()
    user = users.get(username)
    if not user or not check_password_hash(user['password_hash'], password):
        return jsonify({'error': 'Invalid username or password'}), 401

    session['username'] = username
    return jsonify({'ok': True, 'username': username, 'is_admin': user.get('is_admin', False)})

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
        'username': user['username'],
        'is_admin': user.get('is_admin', False)
    })

# ============================================================================
# Admin Endpoints
# ============================================================================
@app.route('/api/admin/stats', methods=['GET'])
@login_required
def admin_stats():
    user = _get_current_user()
    if not user.get('is_admin', False):
        return jsonify({'error': 'Admin access required'}), 403

    users = _load_users()
    all_sessions = _list_sessions()

    # Compute stats per user
    user_stats = {}
    for username, udata in users.items():
        user_stats[username] = {
            'username': username,
            'is_admin': udata.get('is_admin', False),
            'created': udata.get('created', 0),
            'session_count': 0,
            'total_messages': 0,
            'last_active': 0
        }

    # Aggregate from sessions
    for sid, sdata in all_sessions.items():
        sess_user = sdata.get('username', 'unknown')
        if sess_user not in user_stats:
            user_stats[sess_user] = {
                'username': sess_user,
                'is_admin': False,
                'created': 0,
                'session_count': 0,
                'total_messages': 0,
                'last_active': 0
            }
        user_stats[sess_user]['session_count'] += 1
        msgs = sdata.get('messages', [])
        user_stats[sess_user]['total_messages'] += len(msgs)
        sess_ts = sdata.get('ts', 0)
        if sess_ts > user_stats[sess_user]['last_active']:
            user_stats[sess_user]['last_active'] = sess_ts

    # Convert to list and sort by last_active desc
    stats_list = list(user_stats.values())
    stats_list.sort(key=lambda x: x['last_active'], reverse=True)

    totals = {
        'users': len(users),
        'sessions': len(all_sessions),
        'messages': sum(u['total_messages'] for u in stats_list)
    }

    return jsonify({'users': stats_list, 'totals': totals})

@app.route('/api/admin/users', methods=['GET'])
@login_required
def admin_users():
    user = _get_current_user()
    if not user.get('is_admin', False):
        return jsonify({'error': 'Admin access required'}), 403

    users = _load_users()
    # Return safe user list (no password hashes)
    safe_users = []
    for udata in users.values():
        safe_users.append({
            'username': udata['username'],
            'is_admin': udata.get('is_admin', False),
            'created': udata.get('created', 0)
        })
    return jsonify({'users': safe_users})

@app.route('/sessions', methods=['GET'])
@login_required
def list_sessions_route():
    user = _get_current_user()
    is_admin = user.get('is_admin', False)
    username = session['username']

    all_sessions = _list_sessions()

    if is_admin:
        # Admin sees all sessions
        filtered = list(all_sessions.values())
    else:
        # Regular users see only their own sessions (or legacy unassigned)
        filtered = [s for s in all_sessions.values() if s.get('username') == username or 'username' not in s]

    return jsonify(sorted(filtered, key=lambda s: s.get('ts', 0), reverse=True))

@app.route('/sessions', methods=['POST'])
@login_required
def create_session_route():
    data = request.json or {}
    sid = data.get('id') or ('c_' + str(int(time.time() * 1000)) + '_' + os.urandom(4).hex())
    session_data = {
        'id': sid,
        'title': data.get('title', 'New chat'),
        'messages': data.get('messages', []),
        'ts': int(time.time() * 1000),
        'model': data.get('model', CONFIG.get('default_model')),
        'files': [],
        'username': session['username']
    }
    _save_session_file(sid, session_data)
    return jsonify(session_data), 201

@app.route('/sessions/<sid>', methods=['GET', 'PUT', 'DELETE'])
@login_required
def session_route(sid):
    user = _get_current_user()
    is_admin = user.get('is_admin', False)
    username = session['username']

    if request.method == 'GET':
        s = _load_session_file(sid)
        if not s: return (jsonify({'error': 'Not found'}), 404)
        # Check access
        if not is_admin and s.get('username') != username:
            return (jsonify({'error': 'Not found'}), 404)
        return jsonify(s)
    if request.method == 'PUT':
        s = _load_session_file(sid)
        if not s: return jsonify({'error': 'Not found'}), 404
        # Check access
        if not is_admin and s.get('username') != username:
            return jsonify({'error': 'Not found'}), 404
        s.update({k: v for k, v in request.json.items() if k in ('title', 'messages', 'ts', 'model', 'files')})
        _save_session_file(sid, s)
        return jsonify(s)
    if request.method == 'DELETE':
        s = _load_session_file(sid)
        if not s: return jsonify({'error': 'Not found'}), 404
        # Check access
        if not is_admin and s.get('username') != username:
            return jsonify({'error': 'Not found'}), 404
        try: os.remove(_session_path(sid))
        except: pass
        return jsonify({'ok': True})

@app.route('/upload', methods=['POST'])
@login_required
def upload_files():
    user = _get_current_user()
    is_admin = user.get('is_admin', False)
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
        s = _load_session_file(sid)
        if s:
            # Check access
            if not is_admin and s.get('username') != username:
                return jsonify({'error': 'Not found'}), 404
            if 'files' not in s: s['files'] = []
            for n in saved:
                if n not in s['files']: s['files'].append(n)
            _save_session_file(sid, s)
    return jsonify({'ok': True, 'files': saved})

@app.route('/v1/chat/completions', methods=['POST'])
@login_required
def chat_completions():
    user = _get_current_user()
    is_admin = user.get('is_admin', False)
    username = session['username']

    data = request.json or {}
    sid = data.get('sessionId')
    messages = data.get('messages') or []
    model = data.get('model') or CONFIG.get('default_model')

    # Inject file context
    file_context = ""
    if sid:
        s = _load_session_file(sid)
        if s:
            # Check access
            if not is_admin and s.get('username') != username:
                return jsonify({'error': 'Not found'}), 404
            if s.get('files'):
                file_context = "Context from uploaded files:\n"
                for fname in s['files']:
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
