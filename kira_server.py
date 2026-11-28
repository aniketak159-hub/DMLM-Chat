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

import requests
from flask import Flask, Response, jsonify, request, send_from_directory

BASEDIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASEDIR, 'config.json')
SESSIONS_DIR = os.path.join(BASEDIR, 'sessions')
UPLOAD_DIR = os.path.join(BASEDIR, 'uploads')
KIRA_BASE = 'https://kiraai.vn/api/v1'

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

@app.route('/sessions', methods=['GET'])
def list_sessions_route():
    sessions = _list_sessions()
    return jsonify(sorted(sessions.values(), key=lambda s: s.get('ts', 0), reverse=True))

@app.route('/sessions', methods=['POST'])
def create_session_route():
    data = request.json or {}
    sid = data.get('id') or ('c_' + str(int(time.time() * 1000)) + '_' + os.urandom(4).hex())
    session = {
        'id': sid,
        'title': data.get('title', 'New chat'),
        'messages': data.get('messages', []),
        'ts': int(time.time() * 1000),
        'model': data.get('model', CONFIG.get('default_model')),
        'files': []
    }
    _save_session_file(sid, session)
    return jsonify(session), 201

@app.route('/sessions/<sid>', methods=['GET', 'PUT', 'DELETE'])
def session_route(sid):
    if request.method == 'GET':
        s = _load_session_file(sid)
        return jsonify(s) if s else (jsonify({'error': 'Not found'}), 404)
    if request.method == 'PUT':
        s = _load_session_file(sid)
        if not s: return jsonify({'error': 'Not found'}), 404
        s.update({k: v for k, v in request.json.items() if k in ('title', 'messages', 'ts', 'model', 'files')})
        _save_session_file(sid, s)
        return jsonify(s)
    if request.method == 'DELETE':
        try: os.remove(_session_path(sid))
        except: pass
        return jsonify({'ok': True})

@app.route('/upload', methods=['POST'])
def upload_files():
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
            if 'files' not in s: s['files'] = []
            for n in saved:
                if n not in s['files']: s['files'].append(n)
            _save_session_file(sid, s)
    return jsonify({'ok': True, 'files': saved})

@app.route('/v1/chat/completions', methods=['POST'])
def chat_completions():
    data = request.json or {}
    sid = data.get('sessionId')
    messages = data.get('messages') or []
    model = data.get('model') or CONFIG.get('default_model')

    # Inject file context
    file_context = ""
    if sid:
        s = _load_session_file(sid)
        if s and s.get('files'):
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
