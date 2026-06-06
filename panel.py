import subprocess
import threading
import os
import time
import json
from collections import deque
from flask import Flask, render_template, jsonify, request
from flask_socketio import SocketIO, emit

app = Flask(__name__)
app.config['SECRET_KEY'] = 'botpanel2024secure'
socketio = SocketIO(
    app,
    cors_allowed_origins="*",
    async_mode='threading',
    ping_timeout=60,
    ping_interval=25,
    logger=False,
    engineio_logger=False
)

WORKSPACE = os.path.dirname(os.path.abspath(__file__))
BOTS_CONFIG_FILE = os.path.join(WORKSPACE, 'bots_config.json')
MAX_LOG_LINES = 500

bots = {}
bot_logs = {}  # stores last MAX_LOG_LINES per bot

def get_logs(bot_id):
    if bot_id not in bot_logs:
        bot_logs[bot_id] = deque(maxlen=MAX_LOG_LINES)
    return bot_logs[bot_id]

def push_log(bot_id, line):
    get_logs(bot_id).append(line)
    socketio.emit('log', {'bot': bot_id, 'line': line})

def load_bots_config():
    global bots
    if os.path.exists(BOTS_CONFIG_FILE):
        try:
            with open(BOTS_CONFIG_FILE, 'r') as f:
                saved = json.load(f)
            for bot_id, cfg in saved.items():
                bots[bot_id] = make_bot_entry(cfg['name'], cfg['uid'], cfg['dir'], cfg['cmd'])
            return
        except Exception:
            pass
    bots['bot1'] = make_bot_entry('Bot 1', 'Main Bot',   '.',    ['python', '-u', 'main.py'])
    bots['bot2'] = make_bot_entry('Bot 2', 'Second Bot', 'bot2', ['python', '-u', 'run_bot.py', 'bot2'])
    save_bots_config()

def make_bot_entry(name, uid, dirn, cmd):
    return {
        'name': name, 'uid': uid, 'dir': dirn, 'cmd': cmd,
        'cwd': WORKSPACE, 'process': None, 'status': 'stopped', 'thread': None,
    }

def save_bots_config():
    data = {bid: {'name': b['name'], 'uid': b['uid'], 'dir': b['dir'], 'cmd': b['cmd']}
            for bid, b in bots.items()}
    with open(BOTS_CONFIG_FILE, 'w') as f:
        json.dump(data, f, indent=2)

def stream_output(bot_id):
    bot = bots.get(bot_id)
    if not bot:
        return
    proc = bot['process']
    try:
        for line in iter(proc.stdout.readline, b''):
            if proc.poll() is not None and not line:
                break
            text = line.decode('utf-8', errors='replace').rstrip('\n')
            if text:
                push_log(bot_id, text)
    except Exception:
        pass
    finally:
        b = bots.get(bot_id)
        if b and b.get('process') and b['process'].poll() is not None:
            b['status'] = 'stopped'
            socketio.emit('status', {'bot': bot_id, 'status': 'stopped'})
            push_log(bot_id, f'>>> {b["name"]} process ended.')

def start_bot(bot_id):
    bot = bots.get(bot_id)
    if not bot:
        return {'ok': False, 'msg': 'Bot not found'}
    if bot['status'] == 'running':
        return {'ok': False, 'msg': 'Already running'}
    bot['status'] = 'starting'
    socketio.emit('status', {'bot': bot_id, 'status': 'starting'})
    push_log(bot_id, f'>>> Starting {bot["name"]}...')
    try:
        proc = subprocess.Popen(
            bot['cmd'], cwd=bot['cwd'],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0,
        )
        bot['process'] = proc
        bot['status'] = 'running'
        socketio.emit('status', {'bot': bot_id, 'status': 'running'})
        t = threading.Thread(target=stream_output, args=(bot_id,), daemon=True)
        bot['thread'] = t
        t.start()
        return {'ok': True}
    except Exception as e:
        bot['status'] = 'stopped'
        socketio.emit('status', {'bot': bot_id, 'status': 'stopped'})
        push_log(bot_id, f'>>> Error: {e}')
        return {'ok': False, 'msg': str(e)}

def stop_bot(bot_id):
    bot = bots.get(bot_id)
    if not bot:
        return {'ok': False, 'msg': 'Bot not found'}
    if not bot['process'] or bot['status'] == 'stopped':
        return {'ok': False, 'msg': 'Not running'}
    push_log(bot_id, f'>>> Stopping {bot["name"]}...')
    try:
        bot['process'].terminate()
        try:
            bot['process'].wait(timeout=5)
        except subprocess.TimeoutExpired:
            bot['process'].kill()
    except Exception:
        pass
    bot['process'] = None
    bot['status'] = 'stopped'
    socketio.emit('status', {'bot': bot_id, 'status': 'stopped'})
    push_log(bot_id, f'>>> {bot["name"]} stopped.')
    return {'ok': True}

# ── ROUTES ──

@app.route('/')
def index():
    bots_data = {k: {'name': v['name'], 'uid': v['uid'], 'status': v['status']} for k, v in bots.items()}
    return render_template('index.html', bots=bots_data)

@app.route('/api/bots')
def api_bots():
    return jsonify({k: {'name': v['name'], 'uid': v['uid'], 'status': v['status']} for k, v in bots.items()})

@app.route('/api/<bot_id>/start', methods=['POST'])
def api_start(bot_id):
    if bot_id not in bots:
        return jsonify({'ok': False, 'msg': 'Unknown bot'}), 404
    return jsonify(start_bot(bot_id))

@app.route('/api/<bot_id>/stop', methods=['POST'])
def api_stop(bot_id):
    if bot_id not in bots:
        return jsonify({'ok': False, 'msg': 'Unknown bot'}), 404
    return jsonify(stop_bot(bot_id))

@app.route('/api/<bot_id>/restart', methods=['POST'])
def api_restart(bot_id):
    if bot_id not in bots:
        return jsonify({'ok': False, 'msg': 'Unknown bot'}), 404
    stop_bot(bot_id)
    time.sleep(1)
    return jsonify(start_bot(bot_id))

@app.route('/api/<bot_id>/remove', methods=['POST'])
def api_remove(bot_id):
    if bot_id not in bots:
        return jsonify({'ok': False, 'msg': 'Unknown bot'}), 404
    if bot_id in ('bot1', 'bot2'):
        return jsonify({'ok': False, 'msg': 'Cannot remove default bots'})
    stop_bot(bot_id)
    del bots[bot_id]
    bot_logs.pop(bot_id, None)
    save_bots_config()
    socketio.emit('bot_removed', {'bot': bot_id})
    return jsonify({'ok': True})

@app.route('/api/add_bot', methods=['POST'])
def api_add_bot():
    data = request.json or {}
    uid      = data.get('uid', '').strip()
    password = data.get('password', '').strip()
    name     = data.get('name', '').strip() or f'Bot {len(bots) + 1}'
    if not uid or not password:
        return jsonify({'ok': False, 'msg': 'UID aur Password dono required hain'})
    bot_id = f'bot{len(bots) + 1}'
    while bot_id in bots:
        bot_id = f'bot{int(bot_id[3:]) + 1}'
    bot_dir = os.path.join(WORKSPACE, bot_id)
    os.makedirs(bot_dir, exist_ok=True)
    with open(os.path.join(bot_dir, 'bot.txt'), 'w') as f:
        f.write(f'uid={uid},password={password}\n')
    import shutil
    for fname in ['emotes.json', 'full_squad_1766157883.json']:
        src = os.path.join(WORKSPACE, fname)
        dst = os.path.join(bot_dir, fname)
        if os.path.exists(src) and not os.path.exists(dst):
            shutil.copy2(src, dst)
    bots[bot_id] = make_bot_entry(name, uid, bot_id, ['python', '-u', 'run_bot.py', bot_id])
    save_bots_config()
    socketio.emit('bot_added', {'bot': bot_id, 'name': name, 'uid': uid, 'status': 'stopped'})
    return jsonify({'ok': True, 'bot_id': bot_id, 'name': name})

@app.route('/api/<bot_id>/logs')
def api_logs(bot_id):
    return jsonify({'logs': list(get_logs(bot_id))})

# ── SOCKET EVENTS ──

@socketio.on('connect')
def on_connect():
    # Send current status for all bots
    for bot_id, bot in bots.items():
        emit('status', {'bot': bot_id, 'status': bot['status']})
    # Replay stored logs for each bot so refresh shows history
    for bot_id in bots:
        logs = list(get_logs(bot_id))
        if logs:
            emit('log_history', {'bot': bot_id, 'lines': logs})

if __name__ == '__main__':
    load_bots_config()
    print("🖥️  Bot Control Panel starting...")
    threading.Timer(1,  lambda: start_bot('bot1')).start()
    threading.Timer(31, lambda: start_bot('bot2')).start()
    port = int(os.environ.get('PORT', 5000))
    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)
