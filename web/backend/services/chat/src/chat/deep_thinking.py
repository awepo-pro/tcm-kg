import os
import requests
from shared.api_adapter import complete_sync
from typing import Any

from llama_index.embeddings.huggingface import HuggingFaceEmbedding

# from shared.vector_search import (
#     vector_search_concepts,
#     structured_to_triplets,
#     format_vector_results_for_prompt,
# )
# Hybrid RAG: traditional document retrieval
from .retriever import TraditionalRAG, RAGResult

# Hybrid RAG: graph topology analysis
from .analyzer import ChineseKnowledgeGraphAnalyzer

import shared.aton as aton
import shared.config as shared_config
import shared.tools as tools
import logging
import threading

logger = logging.getLogger(__name__)

_embedder = None
_embedder_lock = threading.Lock()

def _get_embedder() -> HuggingFaceEmbedding:
    global _embedder
    if _embedder is None:
        with _embedder_lock:
            if _embedder is None:
                _embedder = HuggingFaceEmbedding(model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    return _embedder


SYSTEM_PROMPT = """ \
你是资深中医药专家，擅长深度分析和知识关联。
段落结构要求：
- 每个分析角度作为独立段落，段落间用两个换行符分隔
- 避免使用 markdown 符号或代码块
- 对中医概念的解析要准确、权威，引用经典著作时注明出处
"""


def _question_analyze(input, concepts) -> dict[str, str | list[str]]:
    prompt = f""" \
你是资深中医药专家，擅长深度分析和知识关联。
段落结构要求：
- 每个分析角度作为独立段落，段落间用两个换行符分隔
- 避免使用 markdown 符号或代码块
- 对中医概念的解析要准确、权威，引用经典著作时注明出处

# 问题分析
请简洁分析：
1. 用户的核心诉求是什么？
2. 问题背后的潜在需求或背景意图？
3. 涉及哪些中医药知识领域（理法方药、经络腧穴、诊断辨证、功效性味等）？
4. 这些概念之间最可能的关联方式是什么（配伍、功效比较、归经关系等）？

你需要輸出每一條問題的思考過程在下方，以 <think> 開始, </think> 結束。最後以簡短，關鍵字的形容輸出涉及的知識點. 你可以加入思考過程，最後答案必須於 <result>, </result> 之內

---

例如：
问题：五味子有什麼功用？
提取到的中医概念：五味子

针对用户询问“五味子有什么功用”，我将以资深中医药专家的视角，从其核心诉求、潜在意图、知识领域及关联逻辑四个维度进行深度剖析。
用户询问五味子的功用，其核心诉求是获取该药材在中医理论体系下的临床功效、药性特征以及具体的应用价值，即希望得到一份关于五味子药性的权威说明。
背后的潜在需求通常涉及两个方面：一是实际的应用指导，如针对久咳、自汗或肾虚精滑等具体病症寻找用药依据；二是深层的理论探索，意图了解五味子如何通过其独特的“五味”属性，实现对人体五脏（心、肝、脾、肺、肾）的全面调理，体现了对中医敛肺滋肾、生津敛汗等治疗法则的兴趣。
在知识领域方面，此问题横跨了中药学的多个核心板块。首先是性味归经，五味子因“五味俱全”而得名，尤以酸、甘为重，归肺、心、肾经；其次是功效辨析，涉及《神农本草经》中记载的“主益气，咳逆上气，劳伤羸瘦”等理论；再者是配伍应用，探讨五味子在经典方剂（如生脉散、小青龙汤）中如何通过与其他药物联动来发挥效用。
这些概念之间的关联方式主要体现为药性与功效的高度统一。其酸涩之性决定了其收敛固涩的关联逻辑，即通过“酸能收敛”的原理，将肺气、汗液、精气等固摄于体内；而在配伍关系中，它常与熟地黄、山茱萸等药形成滋肾补肺的关联，或与人参、麦冬构成益气养阴的三角关联，体现了中医“药性带动功效，功效指导配伍”的严密逻辑链条。

<think>
核心诉求：用户希望了解中药“五味子”的具体功效与临床应用价值。
潜在需求：用户可能存在久咳、虚汗、遗精或失眠等气阴不足的症状，寻求通过五味子进行食疗或药疗的理论依据；亦或是对中医“五味入五脏”的药性理论感兴趣。
涉及领域：主要涉及中药学中的“药性理论”（五味、归经）、“功效主治”以及“配伍应用”。
关联方式：以“收敛固涩”为核心功能，衍生出对肺、心、肾三脏的生理关联，并通过“配伍”体现其在补气、养阴、固精等不同维度的转化。
</think>

<result>
五味子的功效
五味子的性味归经
五味子的药理作用
五味子的经典配伍
五味子的临床应用
</result>

---

用户问题：{input}
提取到的中医概念：{concepts}
"""



    try:
        result = complete_sync(
            [{"role": "system", "content": prompt}],
            temperature=0.3,
        ).strip()
    except Exception as e:
        aton.error_print(e, '[_question_analyze] LLM call failed')
        return {'think': '', 'analysis': []}

    think = tools.parse(result, tools.think_pattern)[0]
    raw_analysis = tools.parse(result, tools.result_pattern)[0]

    # Fallback: if the model omitted <result> tags, treat the whole reply as analysis.
    source = raw_analysis if raw_analysis.strip() else result
    analysis = [x.strip() for x in source.split('\n') if x.strip()]

    if not analysis:
        aton.error_print(result, '[_question_analyze] empty analysis after parsing')

    return {
        'think': think,
        'analysis': analysis,
    }

def get_graph_data(concepts, depth=1, limit=20):
    concept_list = concepts if isinstance(concepts, list) else [concepts]
    embeddings = [_get_embedder().get_text_embedding(c) for c in concept_list]

    payload = {
        'concepts': concept_list,
        'embeddings': embeddings,
        'depth': depth,
        'limit': limit,
    }

    graph_api_url = os.getenv('GRAPH_API_URL', 'http://127.0.0.1:5000')
    response = aton.try_result(requests.post(f'{graph_api_url}/api/internal/graph_data', json=payload))

    if not response:
        aton.error_print(response)
        return None
    
    response = response.unwrap()

    if response.status_code != 200:
        aton.error_print(response)
        return None
    
    return response.json()


def _graph_rag(concepts: list) -> dict[str, list[dict] | str]:
    triplets = aton.try_result(get_graph_data(concepts, depth=1, limit=20))

    kg_triplets = triplets.unwrap_or([])

    if kg_triplets:
        triplets_text = aton.try_result(format_triplets_for_prompt(kg_triplets))

        if not triplets_text:
            aton.debug_print(triplets_text)

        triplets_text = triplets_text.unwrap_or("（知识图谱三元组检索失败）")
    else:
        triplets_text = "（知识图谱三元组检索失败）"

    return {
        'kg_triplets': kg_triplets, 
        'triplets_text': triplets_text
    }

def _article_rag(concepts: list[str], analysis):
    # Traditional RAG — guided by focused search_queries
    rag = aton.try_result(_get_rag())

    if not rag:
        aton.debug_print('RAG is disabled')
        return "（文档检索未启用）"
    
    concepts_str = ' '.join(concepts)
    analysis = [concepts_str * 5 + ' ' + an for an in analysis]

    aton.debug_print(analysis)
    
    result = aton.try_result(_rag_retrieve(analysis, rag.unwrap()))

    if not result:
        aton.debug_print(result)
        return 

    return result.unwrap()

_CONCEPT_TAG_PATTERN = r"<concept_analysis>(.*?)</concept_analysis>"
_THEORY_TAG_PATTERN = r"<theory_connection>(.*?)</theory_connection>"
_LEARNING_TAG_PATTERN = r"<learning_path>(.*?)</learning_path>"


def _combined_analysis(question, think, concepts, triplet, article) -> dict[str, str]:
    """
    Single LLM call producing the three downstream sections at once:
      - 概念解析 (concept_analysis)
      - 理论关联 (theory_connection)
      - 学习建议 (learning_path)

    Replaces the previous three sequential calls. All inputs are already
    available after retrieval, so a unified prompt avoids redundant context
    re-uploads and lets the model produce internally consistent output.
    """
    system_prompt = """\
你是资深中医药专家，擅长深度分析和知识关联。基于「用户问题」「问题分析」「知识图谱三元组」「文献原文」，你需要在一次回复中产出三段独立内容：

1. 概念解析：逐一解读核心概念（性味归经、功效主治、典型应用场景），权威、准确，必要时引用经典著作并注明出处。
2. 理论关联：将概念、三元组、文献内容与用户问题串联，论述其中医理论关联与配伍逻辑，体现"药性—功效—配伍"的完整链条。
3. 学习建议：给出 2-3 条具体建议，包括推荐典籍（注明书名与章节）、学习路径或研究方向、相关中医理论模块。

格式要求：
- 可以在标签外加入思考过程
- 最终答案必须按以下三个标签分别输出，缺一不可：
  <concept_analysis>……</concept_analysis>
  <theory_connection>……</theory_connection>
  <learning_path>……</learning_path>
- 各段落之间用两个换行符分隔；避免使用 markdown 代码块包裹标签
- 三段内容彼此呼应但不重复

示例：
用户问题：五味子有什麼功用？
概念：五味子

<concept_analysis>
五味子 --- 味酸甘性温，归肺、心、肾经，主要功效为收敛固涩、益气生津、补肾宁心，典型应用场景包括久咳虚喘、自汗盗汗、遗精滑精、久泻不止、津伤口渴、内热消渴、心悸失眠等病证。
</concept_analysis>

<theory_connection>
五味子（Schisandra）作為一種功能廣博的收斂藥，其核心功用在於「固攝」能力，包含「對外固表」與「對內固脫」兩個層面……（继续展开理论关联与配伍逻辑）
</theory_connection>

<learning_path>
1. 研读经典：黄宫绣《本草求真》收涩药章节，理解收敛固涩理论。
2. 学习路径：先掌握"气血津液学说"与"脏腑辨证"，再研究生脉散、小青龙汤等含五味子方剂。
3. 相关理论模块：收涩法与固脱理论、肺肾相生理论、气阴两虚的辨证论治。
</learning_path>
"""

    user_input = f"""\
用户问题：{question}
概念：{concepts}

# 问题分析
{think}

# 文献原文检索
## 三元組
{triplet}

## 文献
{article}

---
请严格按 <concept_analysis>、<theory_connection>、<learning_path> 三个标签输出最终答案。
"""

    message = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_input},
    ]

    result = complete_sync(message, temperature=0.3)

    def _pick(pattern: str) -> str:
        parsed = tools.parse(result, pattern)
        return parsed[0].strip() if parsed and parsed[0].strip() else ''

    return {
        'concept_analysis': _pick(_CONCEPT_TAG_PATTERN),
        'theory_connection': _pick(_THEORY_TAG_PATTERN),
        'learning_path': _pick(_LEARNING_TAG_PATTERN),
        'raw': result,
    }

def generate_deep_thinking(input_text: str, extracted_concepts: list) -> str | None:
    """
    Hybrid deep-thinking pipeline — collapsed to two LLM calls.

    Data flow
    ---------
    Step 1: 问题分析  (one LLM call — must run first, its `analysis` field
                       drives the RAG query set)
        ▼
    Retrieval (no LLM):
        A. KG triplets   — graph traversal
        B. RAG passages  — document retrieval using analysis-guided queries
        ▼
    Step 2: 合并生成  (one LLM call producing 概念解析 / 理论关联 / 学习建议
                       via <concept_analysis>/<theory_connection>/<learning_path> tags)

    Step 1 cannot be merged into Step 2 because Step 2 needs the retrieved
    triplets and article passages as grounding, and retrieval itself needs
    Step 1's analysis to form focused queries.
    """

    intermediate_states: list[tuple[str, Any]] = []

    try:
        concepts_str = ', '.join(extracted_concepts) if extracted_concepts else '（无）'

        # Step 1 — 问题分析 (drives downstream retrieval)
        step1_result: dict = _question_analyze(input_text, concepts_str)
        tools.save_state(intermediate_states, step1_result=step1_result)

        # Retrieval phase — guided by step1 analysis
        graph_rag_result: dict = _graph_rag(extracted_concepts)
        tools.save_state(intermediate_states, graph_rag_result=graph_rag_result)

        article_text = _article_rag(extracted_concepts, analysis=step1_result['analysis'])
        tools.save_state(intermediate_states, article_text=article_text)

        # Step 2 — single merged LLM call: 概念解析 + 理论关联 + 学习建议
        try:
            combined = _combined_analysis(
                input_text,
                think=step1_result['think'],
                concepts=concepts_str,
                triplet=graph_rag_result['triplets_text'],
                article=article_text,
            )
            tools.save_state(intermediate_states, combined=combined)
        except Exception as e2:
            print(f"深度思考合并步骤失败，返回 Step1: {e2}")
            return "\n\n".join([
                f"# 问题分析\n{step1_result['think']}",
                f'# metadata\n##triplets {graph_rag_result["triplets_text"]}\n\n##article\n{article_text}'
            ])

        aton.debug_print(intermediate_states)

        final = "\n\n".join([
            f"# 问题分析\n{step1_result['think']}",
            f"# 概念解析\n{combined['concept_analysis']}",
            f"# 理论关联\n{combined['theory_connection']}",
            f"# 学习建议\n{combined['learning_path']}",
            f'# metadata\n##triplets {graph_rag_result["triplets_text"]}\n\n##article\n{article_text}'
        ])

        return final

    except Exception as e:
        aton.debug_print(intermediate_states)
        print(f"深度思考生成失败: {e}")
        return None
    
def extract_tcm_concepts(message_text):
    """
    使用AI模型检查消息中是否包含可能与知识图谱相关的中医药概念
    
    Args:
        message_text (str): 需要分析的用户消息
        
    Returns:
        list: 提取出的中医药相关概念词汇列表，如果没有相关概念则返回空列表
    """
    if not message_text or not message_text.strip():
        return []
    
    try:
        llm_response = complete_sync(
            [
                {
                    "role": "system",
                    "content": """你是中医药领域的专家，负责从用户问题中提取中医药相关概念。

                                任务要求：
                                1. 仔细分析用户问题，识别所有与中医药相关的概念词汇
                                2. 这些概念可能包括：中药名称、穴位、经络、证候、治法、方剂、中医理论术语等
                                3. 只返回提取到的概念词汇列表，每个词汇用逗号分隔
                                4. 如果没有找到相关概念，返回"无相关概念"
                                5. 不要包含任何其他解释或文本

                                示例：
                                用户问题："感冒了吃什么中药好？"
                                返回："感冒,中药"

                                用户问题："今天天气真好"
                                返回："无相关概念"""
                },
                {
                    "role": "user",
                    "content": f"请从以下问题中提取中医药相关概念：{message_text}"
                },
            ],
            temperature=0.1,  # 降低随机性，使输出更稳定
        ).strip()
        print(f"LLM Response: {llm_response}")
        
        # 解析返回结果
        if llm_response == "无相关概念" or not llm_response:
            return []
        
        concepts = [concept.strip() for concept in llm_response.split(',') if concept.strip()]
        print(f"Extracted concepts: {concepts}")
        return concepts
        
    except requests.exceptions.RequestException as e:
        print(f"知识图谱API请求失败: {e}")
        return []
    except Exception as e:
        print(f"检查知识图谱概念时出错: {e}")
        return []


# ---------------------------------------------------------------------------
# Lazy singletons for RAG and graph analyzer
# (heavy to init — only created on first deep thinking call)
# ---------------------------------------------------------------------------

_rag_instance: "TraditionalRAG | None" = None
_analyzer_instance: "ChineseKnowledgeGraphAnalyzer | None" = None


def _get_rag() -> "TraditionalRAG | None":
    """Return the shared TraditionalRAG singleton, or None if unavailable."""
    global _rag_instance
    if _rag_instance is None:
        try:
            _rag_instance = TraditionalRAG(
                index_dir=shared_config.RAG_INDEX_DIR,
                data_dir=shared_config.RAG_DATA_DIR,
                # SentenceTransformer (local) — matches vector_search.py so
                # model weights are shared and only downloaded once
                embedding_model=os.getenv(
                    "RAG_EMBEDDING_MODEL",
                    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
                ),
                # DeepSeek LLM — no OpenAI API key required
                llm_model=os.getenv("DEEPSEEK_CHAT_MODEL", "deepseek-chat"),
                similarity_threshold=0.35,
                verbose=False,
            )
            print("[hybrid] RAG instance ready (DeepSeek LLM + local embeddings)")
        except Exception as e:
            print(f"[hybrid] RAG unavailable (will skip): {e}")
            _rag_instance = None
    return _rag_instance


def _get_analyzer() -> "ChineseKnowledgeGraphAnalyzer | None":
    """Return the shared graph analyzer singleton, or None if unavailable."""
    global _analyzer_instance
    if _analyzer_instance is None:
        try:
            _analyzer_instance = ChineseKnowledgeGraphAnalyzer(
                uri=os.getenv("NEO4J_URI",      "bolt://localhost:7687"),
                user=os.getenv("NEO4J_USERNAME", "neo4j"),
                password=os.getenv("NEO4J_PASSWORD", "12345678"),
            )
            print("[hybrid] Graph analyzer instance ready")
        except Exception as e:
            print(f"[hybrid] Graph analyzer unavailable (will skip): {e}")
            _analyzer_instance = None
    return _analyzer_instance


# ---------------------------------------------------------------------------
# Retrieval helpers — now accept question_analysis as a guide
# ---------------------------------------------------------------------------

def _rag_retrieve(
    question_analysis: list[str],
    rag: "TraditionalRAG",
) -> str:
    """
    Query the RAG index using *focused queries derived from question analysis*
    rather than bare concept strings.

    question_analysis["search_queries"] contains concept+domain pairs like
    "五味子 功效" so retrieved passages are already scoped to what the user
    actually wants to know.
    """
    sections = []
    seen_snippets: set[str] = set()

    for query in question_analysis:
        try:
            results: list[RAGResult] = rag.query(query)
            if not results:
                continue

            passages = []
            for r in results[:2]:
                snippet = r.content[:300].replace('\n', ' ').strip()
                if snippet in seen_snippets:
                    continue
                seen_snippets.add(snippet)
                source = r.metadata.get('file_name') or r.metadata.get('source', '文档')
                passages.append(f"  [{source} | 相关度 {r.score:.2f}] {snippet}…")

            if passages:
                sections.append(f"「{query}」检索结果：\n" + "\n".join(passages))

        except Exception as e:
            aton.debug_print(f"[hybrid] RAG query failed for '{query}': {e}")
            raise e

    return "\n\n".join(sections) if sections else "（无相关原文检索结果）"


def _graph_concept_hints(
    concepts: list,
    question_analysis: dict,
    analyzer: "ChineseKnowledgeGraphAnalyzer",
) -> str:
    """
    Graph topology retrieval guided by question_analysis:

    1. Direct neighbours — filtered by relation_filter when available.
       If analysis says user cares about "功效", only retrieve 功效 edges,
       reducing noise from unrelated relation types.

    2. Concept-pair paths — only the pairs in focus_pairs (determined by
       whether the user's question is about comparison/connection).

    3. Structurally similar entities — scoped to concepts that appear
       most central to the question (first 2 in focus_pairs, flattened).
    """
    from itertools import combinations

    sections = []
    relation_filter = question_analysis.get("relation_filter")
    focus_pairs     = question_analysis.get("focus_pairs", [])

    # Helper: resolve fuzzy concept → exact entity name
    def _resolve(concept: str) -> str | None:
        try:
            matches = analyzer.find_entity_by_keyword(concept)
            return matches[0] if matches else None
        except Exception:
            return None

    # --- 1. Direct neighbours, relation-filtered ---
    for concept in concepts:
        entity = _resolve(concept)
        if not entity:
            continue
        try:
            rels = analyzer.get_entity_relationships(entity, direction='both')
            valid_rels = [r for r in rels if r.get('entity')]

            # Filter by dominant relation type inferred from question analysis
            if relation_filter:
                focused_rels = [
                    r for r in valid_rels
                    if relation_filter in (r.get('relation') or '')
                ]
                # Fall back to all relations if filter is too strict
                if not focused_rels:
                    focused_rels = valid_rels
            else:
                focused_rels = valid_rels

            if not focused_rels:
                continue

            outgoing = [
                f"  → {r['relation']} → {r['entity']}"
                for r in focused_rels if r['direction'] == 'outgoing'
            ][:5]
            incoming = [
                f"  ← {r['entity']} ← {r['relation']}"
                for r in focused_rels if r['direction'] == 'incoming'
            ][:3]

            hint = f"【{entity}】"
            if relation_filter:
                hint += f"（聚焦关系类型：{relation_filter}）"
            hint += " 直接关联："
            lines = [hint] + outgoing + incoming
            sections.append("\n".join(lines))

        except Exception as e:
            print(f"[hybrid] get_entity_relationships failed for '{concept}': {e}")

    # --- 2. Concept-pair paths — only focus_pairs from question analysis ---
    for c1, c2 in focus_pairs:
        e1 = _resolve(c1)
        e2 = _resolve(c2)
        if not e1 or not e2:
            continue
        try:
            paths = analyzer.find_path_between_entities(e1, e2, max_length=4)
            if not paths:
                continue

            path_lines = [f"【{e1}】→→→【{e2}】知识路径（由问题分析确定为重点关联对）："]
            for p in paths[:2]:
                entities_str  = " → ".join(p['entities'])
                relations_str = " → ".join(r for r in p['relations'] if r)
                path_lines.append(f"  路径({p['path_length']}步): {entities_str}")
                if relations_str:
                    path_lines.append(f"  关系链: {relations_str}")
            sections.append("\n".join(path_lines))

        except Exception as e:
            print(f"[hybrid] find_path failed for '{c1}'→'{c2}': {e}")

    # --- 3. Similar entities for the most question-relevant concepts ---
    # Pull unique concepts from focus_pairs (those the question most cares about)
    priority_concepts = list(dict.fromkeys(
        c for pair in focus_pairs for c in pair
    ))[:2] or concepts[:2]

    for concept in priority_concepts:
        entity = _resolve(concept)
        if not entity:
            continue
        try:
            similar = analyzer.find_similar_entities(entity, similarity_threshold=2)
            if not similar:
                continue

            sim_lines = [f"【{entity}】结构相似实体（共享关联节点，可能具类比关系）："]
            for s in similar[:4]:
                shared = "、".join(s['shared_entities'][:3])
                sim_lines.append(
                    f"  {s['similar_entity']}（共享 {s['shared_connections']} 节点：{shared}）"
                )
            sections.append("\n".join(sim_lines))

        except Exception as e:
            print(f"[hybrid] find_similar_entities failed for '{concept}': {e}")

    return "\n\n".join(sections) if sections else "（图谱拓扑分析暂无结果）"


def format_triplets_for_prompt(triplets):
    """
    Format triplets into a readable text for the prompt
    
    Args:
        triplets: List of triplet dictionaries
    
    Returns:
        Formatted string representation of triplets
    """
    if not triplets:
        return "暂无相关知识图谱数据"
    
    # Group triplets by subject for better organization
    grouped = {}
    for t in triplets:
        direction = t['direction']
        subject = t['subject']


        if direction == 'outgoing':
            if subject not in grouped:
                grouped[subject] = []
            grouped[subject].append(t)
        else:
            object = t['object']
            t['subject'], t['object'] = object, subject

            if object not in grouped:
                grouped[object] = []
                
            grouped[object].append(t)
    
    formatted_lines = []
    for subject, relations in grouped.items():
        
        # Get subject type for the first relation (they should all be the same)
        subject_type = relations[0].get('subject_type', '')
        type_label = f"({subject_type})" if subject_type else ""
        
        formatted_lines.append(f"\n【{subject} {type_label}】相关知识:")
        for rel in relations:  # Limit relations per subject
            predicate = rel['predicate']
            obj = rel['object']
            obj_type = rel.get('object_type', '')
            obj_type_label = f"({obj_type})" if obj_type else ""
            
            formatted_lines.append(f"  - {predicate} → {obj}{obj_type_label}")
    
    return '\n'.join(formatted_lines)
