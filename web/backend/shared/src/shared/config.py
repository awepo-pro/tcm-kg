import os
from dotenv import load_dotenv

load_dotenv()


FLASK_ENV = os.getenv('FLASK_ENV', 'development')   # 'development' or 'production'
IS_PRODUCTION = FLASK_ENV == 'production'
DEBUG_MODE = False
IS_EXPERIMENTAL=False

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
FLASK_SECRET_KEY = os.getenv('FLASK_SECRET_KEY', 'dev-secret-change-me')

# ── LLM ───────────────────────────────────────────────────────────────────────
# Model used for all LLM calls. Change here to switch providers.
# deepseek-chat          → DeepSeek  (requires DEEPSEEK_API_KEY)
# gpt-4o / gpt-4o-mini   → OpenAI    (requires OPENAI_API_KEY)
# qwen-plus / qwen-turbo → DashScope (requires DASHSCOPE_API_KEY)
LLM_MODEL = "deepseek-chat"

# ── RAG ───────────────────────────────────────────────────────────────────────
# Defaults assume CWD is `backend/` (see CLAUDE.md). Docker overrides via env
# because the container's WORKDIR is /app/services/chat, where the data sits
# at ./data/test_data instead.
RAG_INDEX_DIR = os.getenv("RAG_INDEX_DIR", "./services/chat/data/faiss_storage")
RAG_DATA_DIR  = os.getenv("RAG_DATA_DIR",  "./services/chat/data/test_data")
