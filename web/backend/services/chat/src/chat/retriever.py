import os
import json
import logging
import re
from pathlib import Path

from llama_index.core import (
    VectorStoreIndex,
    SummaryIndex,
    SimpleDirectoryReader,
    StorageContext,
    load_index_from_storage,
)
from llama_index.core.settings import Settings
from llama_index.core.text_splitter import SentenceSplitter
from llama_index.core.retrievers import BaseRetriever
from llama_index.core.schema import NodeWithScore, QueryBundle
from llama_index.core import set_global_handler

# LLM: DeepSeek via OpenAI-compatible interface
from llama_index.llms.openai import OpenAI as LlamaOpenAI

# Embeddings: SentenceTransformer (local, no API cost, no OpenAI dependency)
# DeepSeek does not provide an embedding endpoint — using local model instead.
from llama_index.embeddings.huggingface import HuggingFaceEmbedding

from pydantic import BaseModel
from shared.aton_logging import log_manager

set_global_handler("simple")

logger = log_manager.get_logger(__name__)

class RAGResult(BaseModel):
    content: str
    metadata: dict
    score: float

    def __repr__(self):
        return f"RAGResult(content={self.content[:50]}, metadata={self.metadata}, score={self.score:.4f})"


class TraditionalRAG:
    def __init__(
        self,
        *,
        index_dir: str | Path = "./faiss_storage",
        data_dir: str | Path = "./test_data",
        # Default embedding model matches the one used in vector_search.py
        # so the same local weights are reused without downloading twice.
        embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        llm_model: str = "deepseek-chat",
        similarity_threshold: float = 0.65,
        temperature: float = 0.7,
        memory_token_limit: int | None = None,
        verbose: bool = True,
    ):
        logger.info('Initializing TraditionalRAG...')
        """
        Initialize the TCM Translation RAG system.

        Args:
            index_dir:            Directory to store/load the vector index.
                                  Each subfolder of data_dir gets its own
                                  subdirectory here (e.g. faiss_storage/folder_1/).
            data_dir:             Directory containing TCM documents, organised
                                  into subfolders — one index is built per subfolder.
            embedding_model:      SentenceTransformer model name (local, no API key needed)
                                  Default matches vector_search.py so weights load once.
            llm_model:            DeepSeek model name (deepseek-chat / deepseek-reasoner)
            similarity_threshold: Minimum cosine similarity for retrieved chunks
            temperature:          LLM temperature for generation
            memory_token_limit:   Token limit for conversation memory (unused, kept for API compat)
            verbose:              Enable verbose logging
        """
        self.index_dir = Path(index_dir)
        self.data_dir = Path(data_dir)
        self.embedding_model = embedding_model
        self.similarity_threshold = similarity_threshold
        self.temperature = temperature
        self.llm_model = llm_model
        self.memory_token_limit = memory_token_limit
        self.verbose = verbose

        # self.index  — first/default index (backward compat)
        # self.indexes — dict[folder_name, VectorStoreIndex]
        self.index = None
        self.indexes: dict[str, VectorStoreIndex] = {}

        self._setup_logging()
        self._validate_environment()
        self._init()

        logger.info(self.info())

    def _setup_logging(self):
        self.logger = logging.getLogger(__name__)

    def _validate_environment(self):
        """Validate required environment variables and directories."""
        assert os.environ.get("DEEPSEEK_API_KEY") is not None, (
            "DEEPSEEK_API_KEY environment variable is not set"
        )
        # data_dir is only needed when building indexes from scratch;
        # skip the check if index_dir already has persisted indexes.
        index_ready = self.index_dir.exists() and any(
            d.is_dir() and any(d.iterdir())
            for d in self.index_dir.iterdir()
        )
        if not index_ready:
            assert self.data_dir.exists(), (
                f"data_dir does not exist: {self.data_dir}"
            )

    def _init_index(self):
        # --- Embeddings: local SentenceTransformer ---
        Settings.embed_model = HuggingFaceEmbedding(
            model_name=self.embedding_model,
        )
        logger.info(f"Embedding model: {self.embedding_model} (local SentenceTransformer)")

        # ── Discover what lives directly inside data_dir ───────────────────
        all_entries = sorted(self.data_dir.iterdir())
        subfolders  = [p for p in all_entries if p.is_dir()]
        root_files  = [p for p in all_entries if p.is_file()]

        if not subfolders and not root_files:
            logger.info(f"data_dir is empty: {self.data_dir}")
            return 

        logger.info(f"Found {len(subfolders)} subfolder(s): {[f.name for f in subfolders]}")
        if root_files:
            logger.info(f"Found {len(root_files)} root-level file(s): {[f.name for f in root_files]}")

        # Helper: build or load one index for a given index_subdir + document list
        def _build_or_load(index_subdir: Path, documents) -> VectorStoreIndex:
            if index_subdir.exists() and any(index_subdir.iterdir()):
                logger.info(f"  📂 Loading index from: {index_subdir}")
                storage_context = StorageContext.from_defaults(
                    persist_dir=str(index_subdir)
                )
                return load_index_from_storage(storage_context)

            logger.info(f"  🔨 Building index → {index_subdir}")
            index_subdir.mkdir(parents=True, exist_ok=True)
            splitter = SentenceSplitter(chunk_size=1024, chunk_overlap=20)
            nodes = splitter.get_nodes_from_documents(documents)
            idx = VectorStoreIndex(nodes)
            idx.storage_context.persist(persist_dir=str(index_subdir))
            logger.info(f"  ✅ Index saved to: {index_subdir}")
            return idx

        # ── Index each subfolder ───────────────────────────────────────────
        for folder in subfolders:
            folder_index_dir = self.index_dir / folder.name

            if not (folder_index_dir.exists() and any(folder_index_dir.iterdir())):
                documents = SimpleDirectoryReader(input_dir=str(folder)).load_data()
                if not documents:
                    logger.info(f"  ⚠️  No documents found in '{folder.name}', skipping.")
                    continue
            else:
                documents = []  # won't be used — index already persisted

            self.indexes[folder.name] = _build_or_load(folder_index_dir, documents)

        # ── Index loose files at the root of data_dir (key: "_root") ──────
        ROOT_KEY = "_root"
        root_index_dir = self.index_dir / ROOT_KEY

        if root_files:
            if not (root_index_dir.exists() and any(root_index_dir.iterdir())):
                documents = SimpleDirectoryReader(
                    input_files=[str(f) for f in root_files]
                ).load_data()
                if not documents:
                    logger.info("  ⚠️  Root-level files produced no documents, skipping.")
                else:
                    self.indexes[ROOT_KEY] = _build_or_load(root_index_dir, documents)
            else:
                self.indexes[ROOT_KEY] = _build_or_load(root_index_dir, [])

        if not self.indexes:
            raise RuntimeError(
                "No indexes were built. Check that data_dir contains readable files."
            )

        # Keep self.index pointing to the first index for backward compatibility
        self.index = next(iter(self.indexes.values()))
        logger.info(f"Built {len(self.indexes)} index(es): {list(self.indexes.keys())}")

    def _init(self):
        """Setup the RAG system by creating or loading per-folder VectorStoreIndexes."""
        logger.info("Setting up RAG System")
        self._init_index()

        # --- LLM: DeepSeek via OpenAI-compatible endpoint ---
        Settings.llm = LlamaOpenAI(
            model=self.llm_model,
            temperature=self.temperature,
            api_key=os.environ["DEEPSEEK_API_KEY"],
            api_base="https://api.deepseek.com/v1",
        )
        logger.info(f"LLM: {self.llm_model} via DeepSeek API")

    def _create_custom_retriever(self, index: VectorStoreIndex, max_chunks: int = 5):
        """Create a retriever with similarity score filtering for the given index."""

        class CustomSimilarityRetriever(BaseRetriever):
            def __init__(self, index, similarity_threshold, max_chunks, logger):
                self.index: VectorStoreIndex | SummaryIndex = index
                self.similarity_threshold = similarity_threshold
                self.max_chunks = max_chunks
                self.logger = logger
                self.base_retriever = self.index.as_retriever(similarity_top_k=10)

            def _retrieve(self, query_bundle: QueryBundle) -> list[NodeWithScore]:
                return self._filter_nodes(self.base_retriever.retrieve(query_bundle))

            def _filter_nodes(self, nodes):
                filtered_nodes = []
                for node in nodes:
                    if hasattr(node, "score") and node.score >= self.similarity_threshold:
                        filtered_nodes.append(node)
                        self.logger.debug(f"✅ Included chunk with score: {node.score:.4f}")
                    elif hasattr(node, "score"):
                        self.logger.debug(f"❌ Filtered out chunk with score: {node.score:.4f}")

                filtered_nodes.sort(
                    key=lambda x: x.score if hasattr(x, "score") else 0,
                    reverse=True,
                )
                final_nodes = filtered_nodes[: self.max_chunks]
                logger.info(
                    f"📊 Retrieval: {len(nodes)} -> {len(filtered_nodes)} -> {len(final_nodes)} chunks"
                )
                return final_nodes

        return CustomSimilarityRetriever(
            index, self.similarity_threshold, max_chunks, self.logger
        )

    def query(self, tcm_term: str, folder: str | None = None) -> list[RAGResult]:
        """
        Retrieve relevant document chunks for a TCM term/query.

        Args:
            tcm_term: The query string.
            folder:   Optional subfolder name to restrict retrieval to a single
                      index (e.g. "folder_1"). When None, all indexes are searched
                      and results are merged and re-ranked by score.

        Returns:
            A list of RAGResult objects sorted by similarity score (highest first).
        """
        if folder is not None:
            if folder not in self.indexes:
                raise ValueError(
                    f"Unknown folder '{folder}'. Available: {list(self.indexes.keys())}"
                )
            target_indexes = {folder: self.indexes[folder]}
        else:
            target_indexes = self.indexes

        all_results: list[RAGResult] = []

        for folder_name, idx in target_indexes.items():
            retriever = self._create_custom_retriever(idx)
            response = retriever.retrieve(tcm_term)
            for result in response:
                all_results.append(
                    RAGResult(
                        content=result.get_content(),
                        metadata={**result.metadata, "_source_folder": folder_name},
                        score=result.get_score(),
                    )
                )

        # Re-rank across all folders
        all_results.sort(key=lambda r: r.score, reverse=True)
        return all_results

    def info(self) -> dict:
        return {
            "index_dir":            str(self.index_dir),
            "data_dir":             str(self.data_dir),
            "embedding_model":      self.embedding_model,
            "embedding_backend":    "SentenceTransformer (local)",
            "llm_model":            self.llm_model,
            "llm_backend":          "DeepSeek API",
            "similarity_threshold": self.similarity_threshold,
            "temperature":          self.temperature,
            "indexes":              list(self.indexes.keys()),
            "index_loaded":         bool(self.indexes),
        }


# ---------------------------------------------------------------------------
# Markdown-based keyword retriever (no vector search)
# ---------------------------------------------------------------------------

class MarkdownChunk(BaseModel):
    title: str        # breadcrumb, e.g. "第八章 解表药 / 第一节 发散风寒药 / 麻黄 Mahuang"
    content: str      # body text under that heading
    source_file: str  # relative path of the originating .md file


_HEADING_RE = re.compile(r'^(#{1,6})\s+(.*)')


class MarkdownWordRetriever:
    """
    Preprocesses markdown files in *data_dir* into heading-delimited chunks,
    then provides fast substring (keyword) search ranked by occurrence count.

    Processing is done once at init time and the result is cached to a JSON
    file so subsequent startups skip the parse step.
    """

    CACHE_FILENAME = "_word_index_cache.json"

    def __init__(self, data_dir: str | Path, cache_file: str | Path | None = None):
        self.data_dir = Path(data_dir)
        self.cache_file = Path(cache_file) if cache_file else self.data_dir / self.CACHE_FILENAME
        self._chunks: list[MarkdownChunk] = []
        self._load_or_build()

    # ------------------------------------------------------------------
    # Init helpers
    # ------------------------------------------------------------------

    def _md_files(self) -> list[Path]:
        return sorted(self.data_dir.rglob("*.md"))

    def _cache_is_fresh(self) -> bool:
        if not self.cache_file.exists():
            logger.info('folder data/ doesn"t exist')
            return False
        cache_mtime = self.cache_file.stat().st_mtime
        for md in self._md_files():
            if md.stat().st_mtime > cache_mtime:
                return False
        return True

    def _load_or_build(self):
        if self._cache_is_fresh():
            logger.info(f"[MarkdownWordRetriever] Loading from cache: {self.cache_file}")
            with open(self.cache_file, encoding="utf-8") as f:
                raw = json.load(f)
            self._chunks = [MarkdownChunk(**item) for item in raw]
            logger.info(f"[MarkdownWordRetriever] {len(self._chunks)} chunks loaded")
        else:
            logger.info(f"[MarkdownWordRetriever] Building index from: {self.data_dir}")
            self._build_index()
            self._save_cache()
            logger.info(f"[MarkdownWordRetriever] {len(self._chunks)} chunks indexed, cache saved")

    def _build_index(self):
        self._chunks = []
        for md_path in self._md_files():
            rel = str(md_path.relative_to(self.data_dir))
            text = md_path.read_text(encoding="utf-8", errors="replace")
            self._chunks.extend(self._parse_markdown(text, rel))

    @staticmethod
    def _parse_markdown(text: str, source_file: str) -> list[MarkdownChunk]:
        chunks: list[MarkdownChunk] = []
        heading_stack: list[str] = [""] * 6  # indices 0-5 → h1-h6
        current_depth: int = 0
        content_lines: list[str] = []

        def _flush(depth: int):
            content = "\n".join(content_lines).strip()
            if content:
                title = " / ".join(h for h in heading_stack[:depth] if h)
                chunks.append(MarkdownChunk(title=title, content=content, source_file=source_file))
            content_lines.clear()

        for line in text.splitlines():
            m = _HEADING_RE.match(line)
            if m:
                _flush(current_depth)
                depth = len(m.group(1))          # 1-6
                heading_stack[depth - 1] = m.group(2).strip()
                # Clear deeper levels
                for i in range(depth, 6):
                    heading_stack[i] = ""
                current_depth = depth
            else:
                content_lines.append(line)

        _flush(current_depth)
        return chunks

    def _save_cache(self):
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.cache_file, "w", encoding="utf-8") as f:
            json.dump([c.model_dump() for c in self._chunks], f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def search(self, query: str, max_results: int = 5) -> list[MarkdownChunk]:
        """
        Return up to *max_results* chunks that contain *query* (case-insensitive),
        ranked by the number of occurrences of the query in title+content.
        """
        q = query.lower()
        scored: list[tuple[int, MarkdownChunk]] = []
        for chunk in self._chunks:
            haystack = (chunk.title + "\n" + chunk.content).lower()
            count = haystack.count(q)
            if count > 0:
                scored.append((count, chunk))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [chunk for _, chunk in scored[:max_results]]
