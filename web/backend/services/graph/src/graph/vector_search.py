"""
vector_search.py
----------------
Abstraction layer for Neo4j vector search.

NO ML dependencies. Uses only the neo4j driver.
Embeddings are computed externally (by the chat service) and passed in as float lists.
"""

from neo4j import GraphDatabase
from typing import Optional, Dict, Any, List
import atexit
import os

# --- CONFIGURATION ---
NEO4J_URI      = os.getenv("NEO4J_URI",      "neo4j://localhost:7687")
NEO4J_USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "12345678")

NEO4J_DATABASES = os.getenv("NEO4J_DATABASES", "neo4j,").split(",")

INDEX_NAME = "vector_index_384"


# ---------------------------------------------------------------------------
# Core search class
# ---------------------------------------------------------------------------

class Neo4jVectorSearch:
    """
    Vector search against a single Neo4j database.
    Uses db.index.vector.queryNodes() directly — no ML dependency needed.
    Callers must supply a pre-computed embedding vector.
    """

    def __init__(
        self,
        uri: str,
        username: str,
        password: str,
        index_name: str,
        database: str,
    ):
        self.driver     = GraphDatabase.driver(uri, auth=(username, password))
        self.index_name = index_name
        self.database   = database
        print(f"[VectorSearch] Ready | DB: {self.database}")
        atexit.register(self.close)

    _RETRIEVAL_QUERY = """
CALL db.index.vector.queryNodes($index_name, $top_k, $embedding)
YIELD node, score

OPTIONAL MATCH (node)-[r]-(m)
WITH node, score,
     collect({
         connected_name:          m.name,
         connected_properties:    properties(m),
         connected_labels:        labels(m),
         relationship_type:       type(r),
         relationship_properties: properties(r),
         direction: CASE
             WHEN (node)-[r]->(m) THEN "outgoing"
             WHEN (node)<-[r]-(m) THEN "incoming"
             ELSE null
         END
     })[0..10] AS relationships
RETURN
    node.name          AS name,
    properties(node)   AS node_properties,
    labels(node)       AS node_labels,
    relationships,
    score
ORDER BY score DESC
"""

    def search(self, embedding: List[float], top_k: int = 5) -> List[Dict[str, Any]]:
        """
        Run vector search using a pre-computed embedding vector.
        Returns structured result dicts.
        """
        with self.driver.session(database=self.database) as session:
            records = session.run(
                self._RETRIEVAL_QUERY,
                index_name=self.index_name,
                top_k=top_k,
                embedding=embedding,
            )
            results = []
            for record in records:
                node_props = dict(record["node_properties"])
                relationships = [
                    dict(rel) for rel in (record["relationships"] or [])
                    if rel.get("connected_name") is not None
                ]

                clean_node_props = {k: v for k, v in node_props.items() if k != "embedding"}
                clean_rels = []
                for rel in relationships:
                    conn_props = {
                        k: v for k, v in (rel.get("connected_properties") or {}).items()
                        if k != "embedding"
                    }
                    clean_rels.append({
                        "type":              rel.get("relationship_type", ""),
                        "direction":         rel.get("direction", "unknown"),
                        "original_relation": (rel.get("relationship_properties") or {}).get("original_relation", ""),
                        "connected_node": {
                            "name":       rel.get("connected_name", ""),
                            "labels":     list(rel.get("connected_labels") or []),
                            "properties": conn_props,
                        },
                        "properties": dict(rel.get("relationship_properties") or {}),
                    })

                results.append({
                    "rank":    len(results) + 1,
                    "score":   float(record["score"]),
                    "dataset": self.database,
                    "node": {
                        "name":       record["name"] or "Unknown",
                        "labels":     list(record["node_labels"] or []),
                        "properties": clean_node_props,
                    },
                    "relationships": clean_rels,
                })

        return results

    def close(self):
        try:
            self.driver.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Multi-database pool
# ---------------------------------------------------------------------------

class VectorSearchPool:
    """
    Manages one Neo4jVectorSearch instance per database and searches all of
    them in sequence, tagging every result with its source dataset name.
    """

    def __init__(
        self,
        uri: str,
        username: str,
        password: str,
        index_name: str,
        databases: List[str],
    ):
        self._searchers: Dict[str, Neo4jVectorSearch] = {}
        for db in databases:
            try:
                self._searchers[db] = Neo4jVectorSearch(
                    uri=uri,
                    username=username,
                    password=password,
                    index_name=index_name,
                    database=db,
                )
            except Exception as e:
                print(f"[VectorSearchPool] WARNING: failed to init searcher for {db}: {e}")

        if not self._searchers:
            print("[VectorSearchPool] No databases initialised — vector search disabled")

    def search_all(self, embedding: List[float], top_k: int = 5) -> List[Dict[str, Any]]:
        """Search all databases using a pre-computed embedding, return flat list."""
        all_results = []
        for db_name, searcher in self._searchers.items():
            try:
                results = searcher.search(embedding=embedding, top_k=top_k)
                all_results.extend(results)
                print(f"[VectorSearchPool] {db_name}: {len(results)} results")
            except Exception as e:
                print(f"[VectorSearchPool] ERROR searching {db_name}: {e}")
        return all_results

    def close(self):
        for searcher in self._searchers.values():
            searcher.close()


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_pool: Optional[VectorSearchPool] = None


def get_search_pool() -> VectorSearchPool:
    """Return the shared VectorSearchPool singleton."""
    global _pool
    if _pool is None:
        _pool = VectorSearchPool(
            uri=NEO4J_URI,
            username=NEO4J_USERNAME,
            password=NEO4J_PASSWORD,
            index_name=INDEX_NAME,
            databases=NEO4J_DATABASES,
        )
    return _pool


# ---------------------------------------------------------------------------
# Public API used by main.py
# ---------------------------------------------------------------------------

def vector_search_concepts(
    concepts: List[str],
    embeddings: List[List[float]],
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """
    Search all databases for each concept using its pre-computed embedding.
    concepts and embeddings must be the same length.
    Returns deduplicated list of structured result dicts.
    """
    pool = get_search_pool()
    seen_keys: set = set()
    all_results = []

    for concept, embedding in zip(concepts, embeddings):
        for result in pool.search_all(embedding=embedding, top_k=top_k):
            key = (result["node"]["name"], result.get("dataset", ""))
            if key not in seen_keys:
                seen_keys.add(key)
                all_results.append(result)

    return all_results


def structured_to_triplets(structured_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Flatten structured results into triplet dicts compatible with
    format_triplets_for_prompt() in main.py.
    Each triplet: subject, subject_type, predicate, object, object_type, dataset
    """
    triplets = []
    for result in structured_results:
        node         = result["node"]
        dataset      = result.get("dataset", "")
        subject      = node["name"]
        subject_type = node["properties"].get("semantic_type", "")

        for rel in result["relationships"]:
            conn = rel["connected_node"]
            predicate = rel.get("original_relation") or rel["type"]
            triplets.append({
                "subject":      subject,
                "subject_type": subject_type,
                "predicate":    predicate,
                "object":       conn["name"],
                "object_type":  conn["properties"].get("semantic_type", ""),
                "dataset":      dataset,
            })

    return triplets


def format_vector_results_for_prompt(structured_results: List[Dict[str, Any]]) -> str:
    """
    Format vector search results as a prompt block,
    grouped by source dataset then node name.
    """
    if not structured_results:
        return "暂无相关向量检索数据"

    by_dataset: Dict[str, Dict[str, list]] = {}
    for result in structured_results:
        dataset = result.get("dataset", "未知来源")
        name    = result["node"]["name"]
        by_dataset.setdefault(dataset, {}).setdefault(name, [])

        for rel in result["relationships"]:
            conn      = rel["connected_node"]
            predicate = rel.get("original_relation") or rel["type"]
            conn_type = conn["properties"].get("semantic_type", "")
            conn_label = f"({conn_type})" if conn_type else ""
            by_dataset[dataset][name].append(
                f"  - {predicate} → {conn['name']}{conn_label}"
            )

    lines = []
    for dataset, nodes in by_dataset.items():
        lines.append(f"\n【数据来源: {dataset}】")
        for node_name, relations in nodes.items():
            lines.append(f"  【{node_name}】相关知识:")
            lines.extend(relations[:5] if relations else ["  - 暂无关联节点"])

    return "\n".join(lines)
