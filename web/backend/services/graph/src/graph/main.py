from flask import Flask, jsonify, request
from neo4j import GraphDatabase
from neo4j.exceptions import ServiceUnavailable
from flask_cors import CORS
import sys
import os
from dotenv import load_dotenv
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

# Vector search abstraction — handles multi-database search, triplet conversion,
# and the singleton pool so the embedding model is only loaded once.
from .vector_search import (
    vector_search_concepts,
    structured_to_triplets,
)
import json

import shared.aton as aton
import shared.config as Config
from shared.aton_logging import log_manager, log_run

load_dotenv()

# logging.basicConfig(
#     level=logging.INFO,
#     format="%(asctime)s - %(levelname)s - %(message)s",
# )

# logger = logging.getLogger('graph-service')

log_run()
logger = log_manager.get_logger('graph-service')
logger.info(f'Using LLM {Config.LLM_MODEL}')

app = Flask(__name__)

# allow /api services written in api.py to share info. prevent malicious websites make bad request using user's logged-in session,
# commented lined might be used in deployment, since localhost should not be allowed anymore
CORS(app, supports_credentials=True, resources={
    r"/api/*": {
        "origins": [
            "https://tcm.anton.solutions",
            "http://127.0.0.1:5001",   # chat server
            "http://localhost:5001",
            "http://127.0.0.1:5173",   # Vite dev server
            "http://localhost:5173",
        ]
    }
})

# Neo4j 连接配置
uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
username = "neo4j"
password = "12345678"

db_names = ['neo4j']

app.config.update(
    # 'None' is strictly required for cross-subdomain requests
    SESSION_COOKIE_SAMESITE='None' if Config.IS_PRODUCTION else 'Lax',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=Config.IS_PRODUCTION,
    REMEMBER_COOKIE_HTTPONLY=True,
    REMEMBER_COOKIE_SECURE=Config.IS_PRODUCTION,
    SESSION_PROTECTION='strong'
)

try:
    driver = GraphDatabase.driver(uri, auth=(username, password))
    driver.verify_connectivity()
    print("Successfully connected to Neo4j")
except Exception as e:
    print(f"Failed to create the Neo4j driver: {e}")

    print('[Note]: this neo4j might be first initalize, try default username and password')
    sys.exit(1)

def get_all_graph_data(concepts, depth=1, exact=False, *, limit):
    nodes = []
    edges = []
    sources = []

    for db_name in db_names:
        node, edge = get_graph_data(concepts, depth, db_name=db_name, exact=exact, limit=limit)
        nodes.extend(node)
        edges.extend(edge)

        aton.debug_print(node)

        if node:
            sources.append(db_name)

    return nodes, edges, sources

def get_graph_data(concepts, depth=1, *, db_name, limit=10, exact=False):
    aton.debug_print(limit)
    aton.debug_print(concepts)
    
    """Query Neo4j for graph data. Returns (nodes, edges).
    If Neo4j is not reachable, returns ([], [])."""

    try:
        with driver.session(database=db_name) as session:
            # 根据深度参数构建关系模式
            if depth == 'all':
                rel_pattern = '-[*]->'  # 不限制深度
            else:
                rel_pattern = f'-[*1..{depth}]->'  # 限制最大深度

            # 根据是否有概念参数动态生成查询
            params = {f"concept{i}": concept for i, concept in enumerate(concepts)}

            if exact:
                # Anchor strictly on the start node n with exact name match
                where_clauses = [f"n.name = $concept{i}" for i, _ in enumerate(concepts)]
                where_str = " OR ".join(where_clauses)
                query = f"""
                MATCH p=(n){rel_pattern}(m)
                WHERE {where_str}
                RETURN p
                LIMIT {limit}
                """
            else:
                # 创建多个关键词的匹配条件（路径中任何节点包含概念）
                where_clauses = [f"node.name CONTAINS $concept{i}" for i, _ in enumerate(concepts)]
                where_str = " OR ".join(where_clauses)
                query = f"""
                MATCH p=(n){rel_pattern}(m)
                WHERE ANY(node IN nodes(p) WHERE {where_str})
                RETURN p
                LIMIT {limit}
                """

            result = session.run(query, params)
            
            nodes = {}      # node_id is private key
            edges = []      # TODO: should use dictionary instead, since every edge is unique

            for record in result:
                path = record.get('p')
                if not path:
                    continue
                
                # 处理路径中的所有节点
                for node in path.nodes:
                    # element_id may not exist in some drivers; fall back to id()
                    node_id = getattr(node, 'element_id', None) or getattr(node, 'id', None) or id(node)
                    if node_id not in nodes:
                        nodes[node_id] = {
                            "id": node_id,
                            "label": node["name"] if "name" in node else f"{list(node.labels)[0]}_{node_id}",
                            'semantic_type': node.get('semantic_type', '')
                        }

                # 处理路径中的所有关系
                try:
                    for rel in path.relationships:
                        from_id = getattr(rel.start_node, 'element_id', None) or getattr(rel.start_node, 'id', None) or id(rel.start_node)
                        to_id = getattr(rel.end_node, 'element_id', None) or getattr(rel.end_node, 'id', None) or id(rel.end_node)
                        rel_type = rel.type
                        edges.append({
                            "from": from_id,
                            "to": to_id,
                            "label": rel_type
                        })
                except (AttributeError, IndexError, KeyError) as e:
                    print(f"提取关系时出错: {e}, 关系对象: {rel}")
        return list(nodes.values()), edges
    except ServiceUnavailable as e:
        # Neo4j is down or unreachable; return empty graph and log
        print(f"Neo4j ServiceUnavailable: {e}")
        return [], []
    except Exception as e:
        print(f"Unexpected error querying Neo4j: {e}")
        return [], []
    
def get_all_similar_data(concepts, depth=1, similarity_threshold=0.7, *, limit):
    nodes = []
    edges = []
    sources = []

    for db_name in db_names:
        node, edge = get_similar_graph_data(concepts, depth, db_name=db_name, limit=limit)
        nodes.extend(node)
        edges.extend(edge)

        if node:
            sources.append(db_name)

    return nodes, edges, sources

# 修改 get_similar_data 函数以支持深度参数和多个概念查询
def get_similar_graph_data(concepts, depth=1, similarity_threshold=0.7, *, db_name, limit=10):
    """Query Neo4j for graph data. Returns (nodes, edges).
    If Neo4j is not reachable, returns ([], [])."""
    try:
        with driver.session(database=db_name) as session:
            # 根据深度参数构建关系模式
            if depth == 'all':
                rel_pattern = '-[*]->'  # 不限制深度
            else:
                rel_pattern = f'-[*1..{depth}]->'  # 限制最大深度

            # 创建多个关键词的匹配条件（路径中任何节点包含概念）
            where_clauses = []
            params = {}

            for i, concept in enumerate(concepts):
                # substring match
                where_clauses.append(f"node.name CONTAINS $concept{i}")
                params[f"concept{i}"] = concept

            where_str = " OR ".join(where_clauses)
            params["concepts_list"] = concepts

            query = f"""
            MATCH p=(n){rel_pattern}(m)
            WHERE ANY(node IN nodes(p) WHERE {where_str})
            RETURN p,
                    [node IN nodes(p) WHERE ANY(c IN $concepts_list WHERE node.name CONTAINS c) | node.name] as matched_names
            LIMIT {limit}
            """
            result = session.run(query, params)

            nodes = {}
            edges = []

            for record in result:
                path = record.get('p')
                if not path:
                    continue
                
                # 处理路径中的所有节点
                for node in path.nodes:
                    # element_id may not exist in some drivers; fall back to id()
                    node_id = getattr(node, 'element_id', None) or getattr(node, 'id', None) or id(node)
                    if node_id not in nodes:
                        nodes[node_id] = {
                            "id": node_id,
                            "label": node["name"] if "name" in node else f"{list(node.labels)[0]}_{node_id}"
                        }
                
                # 处理路径中的所有关系
                try:
                    for rel in path.relationships:
                        from_id = getattr(rel.start_node, 'element_id', None) or getattr(rel.start_node, 'id', None) or id(rel.start_node)
                        to_id = getattr(rel.end_node, 'element_id', None) or getattr(rel.end_node, 'id', None) or id(rel.end_node)
                        rel_type = rel.type
                        edges.append({
                            "from": from_id,
                            "to": to_id,
                            "label": rel_type
                        })
                except (AttributeError, IndexError, KeyError) as e:
                    print(f"提取关系时出错: {e}, 关系对象: {rel}")
        return list(nodes.values()), edges
    except ServiceUnavailable as e:
        # Neo4j is down or unreachable; return empty graph and log
        print(f"Neo4j ServiceUnavailable: {e}")
        return [], []
    except Exception as e:
        print(f"Unexpected error querying Neo4j: {e}")
        return [], []
 

@app.route("/api/internal/graph_data", methods=["POST"])
def graph_data_internal() -> list[dict]:
    data = request.get_json(force=True, silent=True) or {}
    concepts: list = data.get('concepts', [])
    depth = int(data.get('depth', 2))
    limit = int(data.get('limit', 50))
    fallback_to_vector = data.get('fallback_to_vector', True)
    embeddings: list = data.get('embeddings', [])

    aton.debug_print(f'received {concepts}')
    """
    Drop-in replacement for extract_kg_triplets().

    Priority order:
      1. Exact name equality + outgoing   (人參 → ...)
      2. Exact name equality + incoming   (... → 人參)  fills remaining slots
      3. Partial match outgoing/incoming  if exact yields nothing
      4. Vector fallback                  if still nothing
    """
    if not concepts:
        return []

    def _collect(mode: str) -> tuple[list, list]:
        all_out, all_in = [], []
        for db in db_names:
            out, inc = _query_triplets_from_db(
                concepts, depth, db_name=db, limit=limit, mode=mode
            )
            
            all_out.extend(out)
            all_in.extend(inc)
        # Re-sort across DBs so exact-name matches still lead after merging
        all_out.sort(key=lambda t: t['_priority'])
        all_in.sort(key=lambda t: t['_priority'])
        return all_out, all_in

    def _merge(outgoing: list, incoming: list) -> list:
        """
        Fill limit slots: outgoing first (exact-name first within outgoing),
        then incoming to backfill. Strip internal _priority key before returning.
        """
        seen: set = set()
        result: list = []

        outgoing_limit = int(limit * 0.7)
        incoming_limit = int(limit * 0.3)

        for t in outgoing[:outgoing_limit]:
            key = (t['subject'], t['predicate'], t['object'])
            if key not in seen:
                seen.add(key)
                clean = {k: v for k, v in t.items() if not k.startswith('_')}
                result.append(clean)

        for t in incoming[:incoming_limit]:
            key = (t['object'], t['predicate'], t['subject'])
            if key not in seen:
                seen.add(key)
                clean = {k: v for k, v in t.items() if not k.startswith('_')}
                result.append(clean)

        return result

    # ── 1 & 2. Exact (CONTAINS) match ───────────────────────────────────────
    out, inc = _collect("exact")
    merged = _merge(out, inc)
    print(f"[graph_data] exact → {len(out)} outgoing, {len(inc)} incoming, {len(merged)} merged, limit: {limit}")

    # ── 3. Similar (regex) match if exact found nothing ─────────────────────
    if not merged:
        out, inc = _collect("similar")
        merged = _merge(out, inc)
        print(f"[graph_data] similar → {len(out)} outgoing, {len(inc)} incoming, {len(merged)} merged")

    # ── 4. Vector fallback ───────────────────────────────────────────────────
    if not merged and fallback_to_vector and embeddings:
        print("[graph_data] falling back to vector search")
        try:
            structured = vector_search_concepts(concepts, embeddings, top_k=10)
            merged = structured_to_triplets(structured)[:limit]
        except Exception as e:
            print(f"[graph_data] vector fallback error: {e}")

    return merged


def book_info(_database: list):
    books = []

    with open(Path(__file__).parent / 'book_meta.json', 'r') as input:
        book_meta = json.load(input)

    def find_book(book) -> dict:
        for meta in book_meta:
            if meta['database'] == book:
                return meta
            
        return {}
    
    aton.debug_print(len(_database))
    for book in set(_database):
        this_book = find_book(book)
        
        if not this_book:
            logger.error(f'haven\' yet add {this_book} database into book_meta.json')
            continue

        books.append({
            'book_title': this_book['name'],
            'author': this_book['author'],
            'pdf_url': this_book['path']
        })

    return books


def _query_triplets_from_db(
    concepts: list,
    depth: int,
    db_name: str,
    limit: int = 50,
    mode: str = "exact",
) -> tuple[list, list]:
    """
    Query triplets from a single DB, anchored on the START node n only.
    Returns (outgoing_triplets, incoming_triplets).

    Ordering within each direction:
      1. Exact name equality   (n.name IN $exact_names)
      2. Partial/regex match   (n.name CONTAINS / =~ pattern)

    mode: "exact"   → CONTAINS match
          "similar" → case-insensitive regex match
    """
    if depth == 'all':
        rel_pattern_out = '-[*]->'
        rel_pattern_in  = '<-[*]-'
    else:
        rel_pattern_out = f'-[*1..{depth}]->'
        rel_pattern_in  = f'<-[*1..{depth}]-'

    params: dict = {"exact_names": concepts}  # used for priority ordering

    if mode == "exact":
        # n.name must equal concept exactly (full equality)
        where_clauses = [f"n.name = $concept{i}" for i, _ in enumerate(concepts)]
        for i, c in enumerate(concepts):
            params[f"concept{i}"] = c
    else:
        # similar — substring match (CONTAINS)
        where_clauses = [f"n.name CONTAINS $concept{i}" for i, _ in enumerate(concepts)]
        for i, c in enumerate(concepts):
            params[f"concept{i}"] = c

    where_str = " OR ".join(where_clauses)

    # Priority score: 1 if n.name is an exact concept match, else 0
    # → exact-name nodes always surface before partial-match nodes
    priority_expr = "CASE WHEN n.name IN $exact_names THEN 0 ELSE 1 END"

    query_out = f"""
    MATCH p=(n){rel_pattern_out}(m)
    WHERE {where_str}
    RETURN p, {priority_expr} AS priority
    ORDER BY priority ASC
    LIMIT {limit}
    """
    query_in = f"""
    MATCH p=(n){rel_pattern_in}(m)
    WHERE {where_str}
    RETURN p, {priority_expr} AS priority
    ORDER BY priority ASC
    LIMIT {limit}
    """

    def _extract(session, query, direction_label) -> list:
        triplets = []
        try:
            for record in session.run(query, params):
                path = record.get('p')
                if not path:
                    continue
                for i, rel in enumerate(path.relationships):
                    start_node = path.nodes[i]
                    end_node   = path.nodes[i + 1]
                    triplets.append({
                        'subject':      start_node.get('name') or '',
                        'subject_type': start_node.get('semantic_type') or '',
                        'predicate':    rel.get('original_relation') or rel.type,
                        'object':       end_node.get('name') or '',
                        'object_type':  end_node.get('semantic_type') or '',
                        'dataset':      db_name,
                        'direction':    direction_label,
                        # carry priority through so _merge can re-sort across DBs
                        '_priority':    record.get('priority', 1),
                    })
        except Exception as e:
            print(f"[_query_triplets_from_db] {db_name} ({mode}, {direction_label}): {e}")
        return triplets

    try:
        with driver.session(database=db_name) as session:
            outgoing = _extract(session, query_out, 'outgoing')
            incoming = _extract(session, query_in,  'incoming')
    except Exception as e:
        print(f"[_query_triplets_from_db] {db_name} session error: {e}")
        return [], []

    return outgoing, incoming


# ====================================== API ========================================

# 修改 graph_data 路由以处理深度参数和多个概念参数
@app.route("/api/search/nodes")
def _search_nodes():
    """Return node names matching a prefix (autocomplete)."""
    prefix = request.args.get('prefix', '').strip()
    limit = min(int(request.args.get('limit', '20')), 100)

    if not prefix:
        return jsonify([])

    results = []
    for db_name in db_names:
        try:
            with driver.session(database=db_name) as session:
                records = session.run(
                    "MATCH (n) WHERE n.name STARTS WITH $prefix "
                    "RETURN n.name AS name, n.semantic_type AS semantic_type "
                    "LIMIT $limit",
                    {"prefix": prefix, "limit": limit},
                )
                for r in records:
                    results.append({
                        "name": r["name"],
                        "semantic_type": r["semantic_type"] or "",
                    })
        except Exception as e:
            logger.error(f"search/nodes error ({db_name}): {e}")

    return jsonify(results[:limit])


@app.route("/api/graph")
def graph_data():
    """Return json,
    nodes: list
    edges: list
    """

    # 获取多个概念参数，支持用逗号分隔
    concept_str = request.args.get('concepts', '')
    concepts = [c.strip() for c in concept_str.split(',') if c.strip()] or None

    # 处理深度参数，默认1，支持'all'表示不限制深度
    depth_param = request.args.get('depth', '1')

    # TODO: use -1 to replace `all`
    if depth_param.lower() == 'all':
        depth = 'all'
    else:
        try:
            depth = int(depth_param)
            depth = max(1, depth)  # 确保深度至少为1
        except ValueError:
            print(f'{depth_param=} is invalid, set depth=1 by default')
    
    use_similarity = request.args.get('similarity', 'false').lower() == 'true'
    use_exact = request.args.get('exact', 'false').lower() == 'true'

    
    limit = aton.try_result(int(request.args.get('limit', '10')))

    if not limit:
        limit = 10

    if concepts:
        if use_similarity and concepts:
            nodes, edges, sources = get_all_similar_data(concepts, depth, limit=limit)
            print(f"相似度查询 - 返回节点数: {len(nodes)}, 返回关系数: {len(edges)}")
        else:
            nodes, edges, sources = get_all_graph_data(concepts, depth, exact=use_exact, limit=limit)
            print(f"{'精确名称' if use_exact else '模糊'}查询 - 返回节点数: {len(nodes)}, 返回关系数: {len(edges)}")

    books = book_info(sources)

    return jsonify({"nodes": nodes, "edges": edges, "books": books})




# ====================================== API ========================================


def run():
    print(f'using LLM {Config.LLM_MODEL}')
    app.run(debug=Config.IS_PRODUCTION, host='0.0.0.0', port=5000)


if __name__ == '__main__':
    run()
