"""One-off: instantiate TraditionalRAG so it auto-builds any missing per-folder FAISS indexes."""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

if not os.environ.get("DEEPSEEK_API_KEY"):
    print("ERROR: DEEPSEEK_API_KEY not set", file=sys.stderr)
    sys.exit(1)

from chat.retriever import TraditionalRAG
from shared import config as shared_config

print(f"index_dir = {shared_config.RAG_INDEX_DIR}")
print(f"data_dir  = {shared_config.RAG_DATA_DIR}")

rag = TraditionalRAG(
    index_dir=shared_config.RAG_INDEX_DIR,
    data_dir=shared_config.RAG_DATA_DIR,
    similarity_threshold=0.35,
    verbose=True,
)
print("Indexes built/loaded:", list(rag.indexes.keys()))
