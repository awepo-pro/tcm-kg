import json
import os
import threading
import uuid as uuid_mod
from flask import Flask, request, jsonify, send_from_directory, Response, stream_with_context
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from shared.api_adapter import stream_sync
import urllib.parse
from sqlalchemy.orm import scoped_session, sessionmaker
import logging

from .deep_thinking import generate_deep_thinking, extract_tcm_concepts, get_graph_data
from .scope_validator import ScopeValidator
from .retriever import MarkdownWordRetriever

import shared.aton as aton
import shared.config as Config
from shared.aton_logging import log_manager, log_run


_scope_validator = ScopeValidator()

_word_retriever: MarkdownWordRetriever | None = None
_word_retriever_lock = threading.Lock()

def _get_word_retriever() -> MarkdownWordRetriever | None:
    global _word_retriever
    if _word_retriever is None:
        with _word_retriever_lock:
            if _word_retriever is None:
                try:
                    _word_retriever = MarkdownWordRetriever(data_dir=Config.RAG_DATA_DIR)
                except Exception as e:
                    print(f"[word_retriever] unavailable: {e}")
    return _word_retriever

log_run()
logger = log_manager.get_logger("chat-service")


# ── In-process task registry ─────────────────────────────────────────────────
# Tracks background generation tasks so the frontend can poll for progress.
# Structure: task_id → {
#   "status":  "pending" | "streaming" | "done" | "error",
#   "conv_id": int,
#   "partial": str,          # accumulated text so far (for live polling)
#   "error":   str | None,
# }
# Tasks are cleaned up after 10 minutes to avoid memory leaks.
_tasks: dict = {}
_tasks_lock = threading.Lock()

def _task_create(conv_id: int) -> str:
    task_id = str(uuid_mod.uuid4())
    with _tasks_lock:
        _tasks[task_id] = {
            "status": "pending",
            "conv_id": conv_id,
            "partial": "",
            "error": None,
        }
    return task_id

def _task_update(task_id: str, **kwargs):
    with _tasks_lock:
        if task_id in _tasks:
            _tasks[task_id].update(kwargs)

def _task_get(task_id: str) -> dict | None:
    with _tasks_lock:
        return dict(_tasks.get(task_id, {}))

def _task_cleanup(task_id: str):
    """Schedule deletion after 10 minutes so short-lived tasks don't linger."""
    def _delete():
        import time; time.sleep(600)
        with _tasks_lock:
            _tasks.pop(task_id, None)
    threading.Thread(target=_delete, daemon=True).start()

# 1. 直接指定绝对路径
current_dir = os.path.dirname(os.path.abspath(__file__))
webpages_dir = os.path.join(current_dir, 'frontend')

app = Flask(
    __name__,
    template_folder=webpages_dir,
    static_folder=webpages_dir,
    static_url_path=""
)

app.secret_key = Config.FLASK_SECRET_KEY

# Allow the Vite dev server (localhost:5173) and production origins to call this API.
# In production behind Cloudflare / Nginx this can be tightened to your exact domain.
_allowed_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://tcm.anton.solutions",
]
CORS(
    app,
    origins=_allowed_origins,
    supports_credentials=True,   # required for session cookies
    allow_headers=["Content-Type", "Authorization"],
    methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
)

# Session config for the frontend's own internal sessions (if any)
app.config.update(
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=Config.IS_PRODUCTION,
    REMEMBER_COOKIE_HTTPONLY=True,
    REMEMBER_COOKIE_SECURE=Config.IS_PRODUCTION,
    SESSION_PROTECTION='strong'
)

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "user": "web_test",       # 你的MySQL用户名
    "password": "pass123", # 你的MySQL密码
    "database": "tcm_chat_db"
}

# Configure SQLAlchemy
# Build MySQL connection string (using pymysql if available), all data store locally
driver = os.getenv('DB_DRIVER', 'pymysql')
db_user = urllib.parse.quote_plus(DB_CONFIG['user'])
db_pass = urllib.parse.quote_plus(DB_CONFIG['password'])
db_host = DB_CONFIG['host']
db_name = DB_CONFIG['database']
app.config['SQLALCHEMY_DATABASE_URI'] = f"mysql+pymysql://web_test:pass123@{db_host}/tcm_chat_db"
# app.config['SQLALCHEMY_DATABASE_URI'] = f'mysql+{driver}://{db_user}:{db_pass}@{db_host}/{db_name}'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
# Sized for 1 gunicorn worker × 16 gthread threads plus background generation
# threads. pool_pre_ping survives MySQL idle-disconnects behind load balancers.
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_size': 20,
    'max_overflow': 40,
    'pool_recycle': 1800,
    'pool_pre_ping': True,
    'pool_timeout': 10,
}

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)


class User(db.Model, UserMixin):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Conversation(db.Model):
    __tablename__ = 'conversations'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship('User', backref=db.backref('conversations', lazy=True))
    messages = db.relationship('Message', backref=db.backref('conversation', lazy=True), cascade='all, delete-orphan')

class Message(db.Model):
    __tablename__ = 'messages'
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey('conversations.id'), nullable=True)
    role = db.Column(db.String(50), nullable=False)
    graph_link = db.Column(db.Boolean, default=False)
    content = db.Column(db.Text, nullable=False)
    meta = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# Ensure tables exist (create now for compatibility with this Flask version)
# New way (context-aware)
# --- Application Context Initialization ---
with app.app_context():
    try:
        # 1. Create tables if they don't exist
        db.create_all()
        print("[DEBUG]: Database tables initialized successfully.")

        # 2. Add the administrative/backdoor account correctly
        admin_username = 'anton'
        if not User.query.filter_by(username=admin_username).first():
            # Use generate_password_hash so check_password() works later
            hashed_pw = generate_password_hash('123')
            backdoor = User(username=admin_username, password_hash=hashed_pw)
            
            db.session.add(backdoor)
            db.session.commit()
            print(f"User '{admin_username}' created successfully!")
        else:
            print(f"User '{admin_username}' already exists.")

    except Exception as e:
        print(f"Error during initialization: {e}")


@app.route('/')
def serve_index():
    return send_from_directory(webpages_dir, 'index.html')

@app.route(rule='/<path:filename>')
def serve_static(filename):
    return send_from_directory(current_dir, filename)

@login_manager.user_loader
def load_user(user_id):
    try:
        return User.query.get(int(user_id))
    except Exception as e:
        logger.error(e)
        return None



SYSTEM_MARKDOWN = (
    """段落结构要求：
        - 每个分析角度作为独立的段落
        - 段落之间用两个换行符分隔
        - 段落内部可以用单个换行符进行详细说明
        - 使用自然的中文标题来标识每个分析角度
        - 避免使用markdown符号
        """
)

def _save_message(role, content, owner_type, owner_id, graph_link=False, meta=None):
    
     try:
        aton.debug_print("_save_message: role=" + str(role) + ", owner_type=" + str(owner_type) + ", owner_id=" + str(owner_id))
        aton.debug_print("graph_link=" + str(graph_link))
        aton.debug_print("_save_message content: " + str(content)[:200])
        
        # Ensure meta is properly serialized to JSON string
        if meta is not None:
            if isinstance(meta, dict):
                meta_json = json.dumps(meta, ensure_ascii=False)
            elif isinstance(meta, str):
                # If it's already a string, try to validate it's proper JSON
                try:
                    json.loads(meta)  # Validate it's proper JSON
                    meta_json = meta
                except json.JSONDecodeError:
                    # If it's not valid JSON, wrap it as a string value
                    meta_json = json.dumps({"content": meta}, ensure_ascii=False)
            else:
                # For any other type, convert to string and wrap
                meta_json = json.dumps({"value": str(meta)}, ensure_ascii=False)
        else:
            meta_json = None

        # aton.debug_print("_save_message meta_json: " + str(meta_json)[:500])
        
        msg = Message(
            conversation_id=owner_id,
            role=role,
            content=content,
            graph_link=graph_link,
            meta=meta_json
        )
        conv = db.session.get(Conversation, owner_id)
        if conv:
            conv.updated_at = datetime.utcnow()

        db.session.add(msg)
        db.session.commit()

     except Exception as e:
        aton.debug_print("ERROR: Failed to save message: " + str(e))
        aton.debug_print("ERROR: Meta that caused issue: " + str(meta)[:300])
        db.session.rollback()
        raise e

# 6. 智能对话接口
@app.route('/api/chat_con', methods=['POST'])
@login_required
def chat_con():
    """
    Disconnect-proof chat endpoint.

    Design:
    ┌─────────────────────────────────────────────────────────────────────┐
    │ Request arrives                                                      │
    │   1. Validate scope                                                  │
    │   2. Save user message to DB immediately                             │
    │   3. Start background thread (deep_think + LLM stream + DB save)    │
    │   4. Return {task_id, status_url} immediately — HTTP request done    │
    │                                                                      │
    │ Background thread (runs independently of HTTP connection):           │
    │   a. generate_deep_thinking() if enabled                            │
    │   b. Stream from DeepSeek, accumulate in _tasks[task_id]["partial"] │
    │   c. Save assistant message to DB                                    │
    │   d. Set task status → "done"                                        │
    │                                                                      │
    │ Frontend polls GET /api/conversations/<id>/status?task=<task_id>    │
    │   Returns {status, partial} — frontend renders partial as it grows  │
    │   On "done": frontend calls GET /api/conversations/<id>/messages    │
    └─────────────────────────────────────────────────────────────────────┘
    """
    if Config.DEBUG_MODE:
        return jsonify({"task_id": "debug", "status": "done", "debug": True})

    data = request.get_json() or {}
    message_text = data.get("message")
    conv_id      = data.get("conversation_id")
    deepthink_enabled = data.get("deepthink", False)

    if not message_text:
        return jsonify({"error": "缺少消息内容"}), 400

    # ── 1. Scope validation (fast, synchronous) ───────────────────────────
    try:
        is_allowed, rejection_reason, relevance_score = _scope_validator.validate_question_scope(message_text)
        if not is_allowed:
            return jsonify({
                "error": "question_out_of_scope",
                "message": rejection_reason,
                "relevance_score": relevance_score,
            }), 400
    except Exception as e:
        print(f"Scope validation error: {e}")
        return jsonify({"error": "范围验证失败"}), 500

    extracted_concepts = extract_tcm_concepts(message_text)
    graphlink = len(extracted_concepts) > 0

    # ── 2. Resolve / create conversation ─────────────────────────────────
    if conv_id:
        try:
            conv = db.session.get(Conversation, int(conv_id))
            if not conv or conv.user_id != current_user.id:
                return jsonify({"error": "对话不存在"}), 404
            owner_id = conv.id
        except Exception as e:
            print(f"Conversation lookup error: {e}")
            return jsonify({"error": "对话查找失败"}), 500
    else:
        new_conv = Conversation(user_id=current_user.id, title=message_text[:80])
        db.session.add(new_conv)
        db.session.commit()
        owner_id = new_conv.id

    # ── 3. Save user message immediately ─────────────────────────────────
    # Saved NOW so it persists regardless of what happens during generation.
    user_meta_dict = {
        "extracted_concepts": extracted_concepts,
        "deep_thinking": None,   # will be updated by background thread
        "relevance_score": relevance_score,
    }
    try:
        session_save = scoped_session(sessionmaker(bind=db.engine))
        user_msg_obj = Message(
            conversation_id=owner_id,
            role='user',
            content=message_text,
            graph_link=graphlink,
            meta=json.dumps(user_meta_dict, ensure_ascii=False),
        )
        session_save.add(user_msg_obj)
        session_save.commit()
        session_save.remove()
    except Exception as e:
        print(f"Failed to save user message: {e}")
        return jsonify({"error": "消息保存失败"}), 500

    # ── 4. Create task and start background generation thread ─────────────
    task_id = _task_create(owner_id)
    _task_cleanup(task_id)  # schedule auto-cleanup after 10 min

    # Capture everything the thread needs — no Flask request context inside thread
    _thread_kwargs = dict(
        task_id=task_id,
        message_text=message_text,
        conv_id=owner_id,
        deepthink_enabled=deepthink_enabled,
        extracted_concepts=extracted_concepts,
        graphlink=graphlink,
        relevance_score=relevance_score,
    )

    def _generation_thread(**kwargs):
        _run_generation_background(**kwargs)

    t = threading.Thread(target=_generation_thread, kwargs=_thread_kwargs, daemon=True)
    t.start()

    return jsonify({
        "task_id": task_id,
        "conv_id": owner_id,
        "status":  "pending",
    })


def _run_generation_background(task_id, message_text, conv_id,
                                 deepthink_enabled, extracted_concepts,
                                 graphlink, relevance_score):
    """
    Runs entirely in a background thread.
    No Flask request context — uses explicit app context for DB operations.
    Browser can reload/disconnect freely; this function continues unaffected.
    """
    _task_update(task_id, status="streaming")

    # ── a. Deep thinking (synchronous, can be slow) ───────────────────────
    deep_thinking = None
    if deepthink_enabled and extracted_concepts:
        try:
            deep_thinking = generate_deep_thinking(message_text, extracted_concepts)
            print(f"[task {task_id}] deep_thinking done: {len(deep_thinking or '')} chars")
            # Signal to polling clients that deep thinking phase finished
            _task_update(task_id, partial="[DEEP_THINKING_DONE]")
        except Exception as e:
            print(f"[task {task_id}] deep_thinking error: {e}")
            deep_thinking = None

    # ── a2. Keyword word retrieval (always active, no deepthink required) ──
    word_rag_context = None
    _wr = _get_word_retriever()
    if _wr and extracted_concepts:
        try:
            wr_results = []
            for concept in extracted_concepts:
                wr_results.extend(_wr.search(concept, max_results=3))
                
            # deduplicate by title, preserve rank order
            seen: set[str] = set()
            unique = []

            for r in wr_results:
                if r.title not in seen:
                    seen.add(r.title)
                    unique.append(r)

            if unique:
                parts = [f"【{r.title}】\n{r.content[:400]}" for r in unique[:5]]
                word_rag_context = "\n\n".join(parts)
                aton.debug_print(parts)
                logger.info(f"[task {task_id}] word_retriever: {len(unique)} chunks matched")
            else:
                logger.info(f'No chunks matched the concepts {extracted_concepts}')
        except Exception as e:
            print(f"[task {task_id}] word_retriever error: {e}")

    # ── b. LLM streaming — accumulate into task partial buffer ────────────
    system_prompt = _build_system_prompt("chat_con", deep_thinking, word_rag_context=word_rag_context)

    # Build history from DB so it's always up to date.
    # Explicitly remove() the session so its DB connection is returned to the
    # pool before the long LLM streaming phase below — otherwise this thread
    # would hold a pooled connection for the full duration of the stream.
    with app.app_context():
        try:
            msgs_db = Message.query.filter_by(conversation_id=conv_id).order_by(Message.created_at.asc()).all()
            history_msgs = [
                {"role": m.role if m.role != "assistant" else "assistant",
                 "content": m.content}
                for m in msgs_db if m.role in ("user", "assistant")
            ]
        except Exception:
            history_msgs = [{"role": "user", "content": message_text}]
        finally:
            db.session.remove()

    openai_messages = [
        {"role": "system", "content": system_prompt},
        *history_msgs,
    ]

    assistant_chunks = []
    try:
        for chunk in stream_sync(openai_messages, temperature=0.7):
            assistant_chunks.append(chunk)
            _task_update(task_id, partial=''.join(assistant_chunks))
    except Exception as e:
        print(f"[task {task_id}] LLM error: {e}")
        _task_update(task_id, status="error", error=str(e))
        return

    assistant_text = ''.join(assistant_chunks)
    if not assistant_text:
        _task_update(task_id, status="error", error="模型返回空回复")
        return

    # ── c. Save assistant message to DB ──────────────────────────────────
    try:
        is_safe, safe_output = _scope_validator.check_medical_advice_scope(
            message_text, assistant_text)
        final_text = safe_output if not is_safe else ScopeValidator.generate_safe_response(message_text, assistant_text, relevance_score)

        assistant_meta = json.dumps({
            "relevance_score": relevance_score,
            "extracted_concepts": extracted_concepts,
            "deep_thinking": deep_thinking,
            "word_rag_context": word_rag_context,
        }, ensure_ascii=False)

        with app.app_context():
            session2 = scoped_session(sessionmaker(bind=db.engine))
            try:
                asst_msg = Message(
                    conversation_id=conv_id,
                    role='assistant',
                    content=final_text,
                    graph_link=graphlink,
                    meta=assistant_meta,
                )
                conv_obj = session2.get(Conversation, conv_id)
                if conv_obj:
                    conv_obj.updated_at = datetime.utcnow()
                session2.add(asst_msg)
                session2.commit()
                print(f"[task {task_id}] assistant message saved for conv {conv_id}")
            except Exception as db_e:
                session2.rollback()
                print(f"[task {task_id}] DB save error: {db_e}")
                _task_update(task_id, status="error", error=str(db_e))
                return
            finally:
                session2.remove()
    except Exception as e:
        print(f"[task {task_id}] post-processing error: {e}")
        _task_update(task_id, status="error", error=str(e))
        return

    _task_update(task_id, status="done", partial=final_text)
    print(f"[task {task_id}] done")


@app.route('/api/conversations/<int:conv_id>/status', methods=['GET'])
@login_required
def conversation_status(conv_id):
    """
    Poll endpoint for generation progress.
    GET /api/conversations/<id>/status?task=<task_id>

    Returns:
      { status: "pending"|"streaming"|"done"|"error",
        partial: "<text so far>",
        error: null | "<message>" }

    The frontend calls this every ~800ms while status != "done"/"error".
    On "done" it fetches /messages to get the canonical DB version.
    """
    task_id = request.args.get("task")
    if not task_id:
        return jsonify({"error": "task param required"}), 400

    # Verify conversation belongs to current user
    conv = db.session.get(Conversation, conv_id)
    if not conv or conv.user_id != current_user.id:
        return jsonify({"error": "not found"}), 404

    task = _task_get(task_id)
    if not task:
        # Task expired or unknown — tell client to just fetch messages
        return jsonify({"status": "done", "partial": "", "expired": True})

    return jsonify({
        "status":  task.get("status", "pending"),
        "partial": task.get("partial", ""),
        "error":   task.get("error"),
    })

@app.route('/api/conversations/<int:conv_id>/stream', methods=['GET'])
@login_required
def conversation_stream(conv_id):
    """
    SSE endpoint — replaces the 800ms polling loop.
    GET /api/conversations/<id>/stream?task=<task_id>

    Events emitted:
      event: partial  data: {"partial": "<text>"}
      event: done     data: {"status": "done"}   (or {"expired": true})
      event: error    data: {"error": "<msg>"}
    """
    import time
    task_id = request.args.get("task")
    if not task_id:
        return jsonify({"error": "task param required"}), 400

    conv = db.session.get(Conversation, conv_id)
    if not conv or conv.user_id != current_user.id:
        return jsonify({"error": "not found"}), 404

    # Release the pooled DB connection BEFORE entering the long-lived
    # generator. Without this (and without dropping stream_with_context
    # below), the Flask-SQLAlchemy session stays checked out for the
    # whole stream and the connection pool drains within a few users.
    db.session.close()

    def generate():
        last_partial = None
        POLL_INTERVAL = 0.25       # internal check every 250ms, emit only on change
        MAX_STREAM_SECONDS = 600   # hard ceiling: no single stream holds a worker forever
        start = time.time()

        while True:
            if time.time() - start > MAX_STREAM_SECONDS:
                yield f"event: done\ndata: {json.dumps({'timeout': True})}\n\n"
                return

            task = _task_get(task_id)

            if not task:
                yield f"event: done\ndata: {json.dumps({'expired': True})}\n\n"
                return

            current_partial = task.get("partial", "")
            status = task.get("status", "pending")

            # Emit only when content has changed
            if current_partial != last_partial:
                last_partial = current_partial
                yield f"event: partial\ndata: {json.dumps({'partial': current_partial})}\n\n"

            if status == "done":
                yield f"event: done\ndata: {json.dumps({'status': 'done'})}\n\n"
                return

            if status == "error":
                yield f"event: error\ndata: {json.dumps({'error': task.get('error')})}\n\n"
                return

            time.sleep(POLL_INTERVAL)

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )

### Authentication endpoints ###
@app.route('/auth/register', methods=['POST'])
def register():
    data = request.get_json() or {}
    username = data.get('username')
    password = data.get('password')
    if not username or not password:
        return jsonify({'error': 'username and password required'}), 400

    if User.query.filter_by(username=username).first():
        return jsonify({'error': 'username already exists'}), 400
    
    if Config.IS_PRODUCTION:
        return jsonify({'error': 'debugging, connect pohiulam123@gmail.com for more details'}), 400

    user = User(username=username, password_hash=generate_password_hash(password))
    db.session.add(user)
    db.session.commit()
    login_user(user)
    return jsonify({'message': 'registered', 'user_id': user.id})


@app.route('/auth/login', methods=['POST'])
def login():
    data = request.get_json() or {}
    username = data.get('username')
    password = data.get('password')
    if not username or not password:
        return jsonify({'error': 'username and password required'}), 400


    user = aton.try_result(User.query.filter_by(username=username).first())

    if not user:
        aton.debug_print(f'no such user {username}')
        return jsonify({'error': 'invalid credentials'}), 401

    user = user.unwrap()
    
    if not user or not user.check_password(password):
        return jsonify({'error': 'invalid credentials'}), 401

    print(f'[DEBUG]: Welcome {username} login!!!')
    login_user(user)
    return jsonify({'message': 'logged_in', 'user_id': user.id})


@app.route('/auth/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    return jsonify({'message': 'logged_out'})


@app.route('/auth/me', methods=['GET'])
def auth_me():
    print(f'{current_user=}, {not current_user=}, {not getattr(current_user, "is_authenticated", False)=}')
    if not current_user or not getattr(current_user, 'is_authenticated', False):
        return jsonify({'authenticated': False}), 401
    return jsonify({'authenticated': True, 'user': {'id': current_user.id, 'username': current_user.username}})

@app.route('/api/conversations', methods=['GET'])
@login_required
def list_conversations():

    convs = Conversation.query.filter_by(user_id=current_user.id).order_by(Conversation.updated_at.desc()).all()
    result = []
    for c in convs:
        last_msg = Message.query.filter_by(conversation_id=c.id).order_by(Message.created_at.desc()).first()
        result.append({
            'id': c.id,
            'title': c.title or (last_msg.content[:80] if last_msg else ''),
            'created_at': c.created_at.isoformat(),
            'updated_at': c.updated_at.isoformat()
        })
    return jsonify({'conversations': result})


@app.route('/api/conversations/cleanup', methods=['POST'])
@login_required
def cleanup_empty_conversations():
    """Explicit endpoint to purge empty conversations for the current user."""
    try:
        convs = Conversation.query.filter_by(user_id=current_user.id).all()
        deleted_ids = []
        for c in convs:
            msg_count = Message.query.filter_by(conversation_id=c.id).count()
            if msg_count == 0:
                deleted_ids.append(c.id)
                db.session.delete(c)
        if deleted_ids:
            db.session.commit()
        return jsonify({'deleted': deleted_ids, 'count': len(deleted_ids)})
    except Exception as e:
        db.session.rollback()
        logger.error(f"Cleanup endpoint error: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/conversations', methods=['POST'])
@login_required
def create_conversation():
    data = request.get_json() or {}
    title = data.get('title', '新对话')
    first_message = data.get('first_message')
    
    conv = Conversation(
        title=title, 
        user_id=current_user.id
    )
    db.session.add(conv)
    db.session.commit()

    if first_message:
        msg = Message(
            conversation_id=conv.id, 
            content=first_message.get('content', ''), 
            role=first_message.get('role','user')
        )
        db.session.add(msg)
        if not conv.title:
            conv.title = first_message.get('content','')[:80]
        db.session.commit()

    return jsonify({
        'conversation_id': conv.id, 
        'title': conv.title
    })

### Conversation management ###
@app.route('/api/conversations/<int:conv_id>', methods=['DELETE'])
@login_required
def delete_conversation(conv_id):
    conv = Conversation.query.get(conv_id)
    if not conv or conv.user_id != current_user.id:
        return jsonify({'error': 'conversation not found'}), 404
    db.session.delete(conv)
    db.session.commit()
    return jsonify({'message': 'deleted'})


### Message persistence ###
@app.route('/api/conversations/<int:conv_id>/messages', methods=['GET'])
@login_required
def list_messages(conv_id):
    # If consult_id is provided in query params and not null, do not return messages
    consult_id = request.args.get('consult_id')
    if consult_id is not None and consult_id != "":
        return jsonify({'messages': []})

    conv = Conversation.query.get(conv_id)
    if not conv or conv.user_id != current_user.id:
        return jsonify({'error': 'conversation not found'}), 404
    msgs = Message.query.filter_by(conversation_id=conv.id).order_by(Message.created_at.asc()).all()
    result = [{'id': m.id, 
               'role': m.role, 
               'content': m.content, 
               'created_at': m.created_at.isoformat(),
                'graph_link': m.graph_link,
                'meta': m.meta
               } for m in msgs]
    return jsonify({'messages': result})


@app.route('/api/conversations/<int:conv_id>/messages', methods=['POST'])
@login_required
def add_message(conv_id):
    conv = Conversation.query.get(conv_id)
    if not conv or conv.user_id != current_user.id:
        return jsonify({'error': 'conversation not found'}), 404
    data = request.get_json() or {}
    content = data.get('content')
    role = data.get('role', 'user')
    if not content:
        return jsonify({'error': 'content required'}), 400
    msg = Message(conversation_id=conv.id, content=content, role=role)
    db.session.add(msg)
    # auto-title if empty and this is the first message
    if not conv.title:
        conv.title = content[:80]
    db.session.commit()
    return jsonify({'message_id': msg.id, 'conversation_id': conv.id})

    

@app.route('/api/extract_concepts', methods=['POST'])
@login_required
def api_extract_concepts():
    """Return extracted TCM concepts for a given text using the same extractor used server-side."""
    data = request.get_json() or {}
    text = data.get('text', '')
    if not text or not text.strip():
        return jsonify({'concepts': []})
    try:
        concepts = extract_tcm_concepts(text)
        return jsonify({'concepts': concepts})
    except Exception as e:
        print(f"extract_concepts error: {e}")
        return jsonify({'concepts': [], 'error': str(e)}), 500



def _build_system_prompt(task_type, deep_thinking, source_lang=None, target_lang=None, word_rag_context=None):
    """Build the system prompt for the given task type."""
    base = (
        "你是一位知识问答助手，需要根据用户提出的问题进行相应分析解答或者解释相关概念。\n\n"
        "请用纯中文回复，遵循以下要求：\n"
        "1. 绝对不要使用任何代码块、流程图代码或编程语言\n"
        "2. 不要使用 ```mermaid``` 或任何其他代码标记\n"
        "3. 用自然的中文段落和列表来组织内容\n"
        "4. 可以用文字描述逻辑关系，但不要生成图表代码\n"
        "5. 保持专业、易懂的中医建议风格\n\n"
        "请用纯文本格式回复，确保内容清晰易读。"
    )

    if word_rag_context:
        base += (
            "\n\n以下是从原典文献中检索到的相关条目，请参考：\n\n"
            + word_rag_context
        )

    if deep_thinking:
        base = (
            base + "\n\n"
            "以下是针对当前用户问题的深度思考分析，请参考这些分析来生成更专业、更全面的回答：\n\n"
            + deep_thinking
        )

    if task_type == "chat_con":
        return base + SYSTEM_MARKDOWN
    elif task_type == "chat":
        return (
            "你是一位专业的中医问诊助手，擅长根据用户描述的症状提供中医方面的建议和解答。"
            "回答要专业、易懂，并且提醒用户如果症状严重应及时线下就医。"
            + SYSTEM_MARKDOWN
        )
    elif task_type == "translate":
        return (
            f"你是专业的中医术语翻译助手，需将{source_lang}的中医文本准确翻译为{target_lang}。只输出翻译后的词语。"
            "要求：1.中医术语翻译准确；2.保留原义，不增删内容；3.语言简洁自然；"
            f"4.提供翻译词汇在{source_lang}中的解释；5.如果适用，提供{source_lang}中的其他翻译选择；"
            f"6.在{source_lang}中说明你选择该翻译的理由。"
            + SYSTEM_MARKDOWN
        )
    return "你是一位AI助手。" + SYSTEM_MARKDOWN


def _save_messages_to_db(conv_id, input_text, assistant_text, graph_link,
                          user_meta, relevance_score, extracted_concepts, deep_thinking):
    """
    Persist user + assistant messages atomically.
    Uses a dedicated scoped session so it works both inside and outside
    a Flask request context (e.g. called from a background thread).
    Returns True on success, False on failure.
    """
    try:
        is_safe, safe_output = _scope_validator.check_medical_advice_scope(input_text, assistant_text)
        final_text = safe_output if not is_safe else \
            ScopeValidator.generate_safe_response(input_text, assistant_text, relevance_score)

        assistant_meta = json.dumps({
            "relevance_score": relevance_score,
            "extracted_concepts": extracted_concepts,
            "deep_thinking": deep_thinking,
        }, ensure_ascii=False)

        with app.app_context():
            session = scoped_session(sessionmaker(bind=db.engine))
            try:
                user_msg = Message(
                    conversation_id=conv_id, role='user',
                    content=input_text, graph_link=graph_link, meta=user_meta,
                )
                assistant_msg = Message(
                    conversation_id=conv_id, role='assistant',
                    content=final_text, graph_link=graph_link, meta=assistant_meta,
                )
                conv = session.get(Conversation, conv_id)
                if conv:
                    conv.updated_at = datetime.utcnow()
                session.add(user_msg)
                session.add(assistant_msg)
                session.commit()
                aton.debug_print(f"_save_messages_to_db: saved for conv {conv_id}")
                return True
            except Exception as db_e:
                session.rollback()
                print(f"ERROR: DB commit failed: {db_e}")
                return False
    except Exception as e:
        print(f"ERROR: _save_messages_to_db outer exception: {e}")
        return False


def _stream_response(input_text, history, conv_id, task_type="chat_con",
                     source_lang=None, target_lang=None, user_id=None,
                     owner_type='conversation', graph_link=False,
                     relevance_score=0.0, extracted_concepts=None,
                     deep_thinking=None, user_meta=None):
    """
    Save-first, stream-second approach.

    Problem with the old approach (stream-then-save):
        When the browser closes the connection mid-stream (page reload,
        tab close, network drop), Python receives a BrokenPipeError on
        the next `yield`, which exits the generator immediately — the
        save block is never reached and both messages are lost.

    New approach:
        1. Run the full LLM generation, collecting ALL chunks in memory.
        2. Save user + assistant messages to DB atomically.
        3. THEN stream the saved text back to the client chunk by chunk.

    The client receives the same streaming UX. The data is safe regardless
    of whether the browser stays connected. On page reload the frontend
    fetches from /api/conversations/:id/messages and gets the full reply.

    Trade-off: the first token is delayed until the full response is ready.
    For typical TCM responses (~500 chars) this adds <2s latency.
    """
    if Config.DEBUG_MODE:
        yield "DEBUGGING"
        return

    conversation = [
        {"role": "user" if msg.get("type") == "user" else "assistant",
         "content": msg.get("text")}
        for msg in history
    ]

    system_prompt = _build_system_prompt(task_type, deep_thinking, source_lang, target_lang)
    messages = [
        {"role": "system", "content": system_prompt},
        *conversation,
        {"role": "user", "content": input_text},
    ]

    with open('out.txt', 'w') as out:
        aton.debug_print(messages, out=out)

    # ── Step 1: collect the full generation ──────────────────────────────────
    assistant_chunks = []
    try:
        assistant_chunks = list(stream_sync(messages, temperature=0.7))
    except Exception as e:
        yield f"\n[ERROR]: 调用模型接口失败 ({str(e)})\n"
        return

    assistant_text = ''.join(assistant_chunks)
    if not assistant_text:
        yield "\n[ERROR]: 模型返回空回复\n"
        return

    # ── Step 2: persist to DB — browser disconnect cannot affect this ────────
    saved = _save_messages_to_db(
        conv_id, input_text, assistant_text, graph_link,
        user_meta, relevance_score, extracted_concepts, deep_thinking,
    )
    if not saved:
        yield f"\n[注意]回复保存失败，请刷新页面重试\n"
        # Still stream the text so the user sees the response this session
        for ch in assistant_chunks:
            yield ch
        return

    # ── Step 3: stream the saved text to the client ──────────────────────────
    # Simulate streaming by yielding chunks of ~20 chars so the frontend
    # renders progressively rather than dumping the whole reply at once.
    CHUNK_SIZE = 20
    for i in range(0, len(assistant_text), CHUNK_SIZE):
        yield assistant_text[i:i + CHUNK_SIZE]



def run():
    is_dev = not Config.IS_PRODUCTION
    logger.info(f'MODE: {"DEBUG" if is_dev else "PRODUCTION"}')
    # use_reloader=False keeps a single process so the in-memory _tasks
    # registry isn't duplicated by Werkzeug's stat-reloader.
    app.run(
        port=5001,
        host='0.0.0.0',
        debug=is_dev,
        threaded=True,
        use_reloader=False,
    )

if __name__ == '__main__':
    run()
