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
                _embedder = HuggingFaceEmbedding(model_name="paraphrase-multilingual-MiniLM-L12-v2")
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

def _concepts_analysis(question, think, concept, article, graph_rag) -> str:
    message = [
        {'role': 'system', 'content': """\
你是资深中医药专家，擅长深度分析和知识关联。你的任務是理解以下的提示，分柝每個概念的含義。每个概念独占一行，不要编号，不要多余说明。你可以加入思考過程，最後答案必須於 <result>, </result> 之內

例子：
用户问题：五味子有什麼功用？
概念：五味子

# 问题分析
用户询问五味子的功用，其核心诉求是获取该药材在中医理论体系下的临床功效、药性特征以及具体的应用价值，即希望得到一份关于五味子药性的权威说明。
背后的潜在需求通常涉及两个方面：一是实际的应用指导，如针对久咳、自汗或肾虚精滑等具体病症寻找用药依据；二是深层的理论探索，意图了解五味子如何通过其独特的“五味”属性，实现对人体五脏（心、肝、脾、肺、肾）的全面调理，体现了对中医敛肺滋肾、生津敛汗等治疗法则的兴趣。
在知识领域方面，此问题横跨了中药学的多个核心板块。首先是性味归经，五味子因“五味俱全”而得名，尤以酸、甘为重，归肺、心、肾经；其次是功效辨析，涉及《神农本草经》中记载的“主益气，咳逆上气，劳伤羸瘦”等理论；再者是配伍应用，探讨五味子在经典方剂（如生脉散、小青龙汤）中如何通过与其他药物联动来发挥效用。
这些概念之间的关联方式主要体现为药性与功效的高度统一。其酸涩之性决定了其收敛固涩的关联逻辑，即通过“酸能收敛”的原理，将肺气、汗液、精气等固摄于体内；而在配伍关系中，它常与熟地黄、山茱萸等药形成滋肾补肺的关联，或与人参、麦冬构成益气养阴的三角关联，体现了中医“药性带动功效，功效指导配伍”的严密逻辑链条。
...

# 文献原文检索
## 三元組
五味子 (中藥名稱)
    - 用法: 米汤送服
    - 归经: 肾经 (歸經)
    - 药用部位: 干燥成熟果实 (藥用部位)
    - 英文名称：Schisandra
    ...
         
## 文献
如五味子固表止汗、乌梅全肺止咳、五倍子涩肠止酒、山茱英涩精止遗以及赤石脂固裔止带等。
虚阳上浮 ”本品大热人肝肾，能使因下元虚训所致上浮之虚阳回归故里，名上昌引火归原。用治元阳亏虚，虚阳上浮的面赤、虚喘、汗出、心人、失眠、脉微弱者; 常与山茱英、五味子、人参、牡晟等同用。
...
         
---

思考過程...

<result> 
五味子 --- 味酸甘性温，归肺、心、肾经，主要功效为收敛固涩、益气生津、补肾宁心，典型应用场景包括久咳虚喘、自汗盗汗、遗精滑精、久泻不止、津伤口渴、内热消渴、心悸失眠等病证。
</result>
         
"""},

        {'role': 'user', 'content': f"""\
用户问题：{question}
概念：{concept}

# 问题分析
{think}

# 文献原文检索
## 三元組
{graph_rag}

## 文献
{article}

---

"""
        }]

    result = complete_sync(message, temperature=0.3)
    return tools.parse(result, tools.result_pattern)[0]

def _theory_connection(question, concepts, triplet, article, concept_analysis) -> str:
    prompt = """\
你是资深中医药专家，擅长深度分析和知识关联。你的任務為根據以下提示，找出提示與用戶問題的关联。你可以加入思考過程，最後答案必須於 <result>, </result> 之內。注意，在概念解析，每一個知識點需要隔行。

用户问题：五味子有什麼功用？
概念：五味子

# 文献原文检索
## 三元組
五味子 (中藥名稱)
    - 用法: 米汤送服
    - 归经: 肾经 (歸經)
    - 药用部位: 干燥成熟果实 (藥用部位)
    - 英文名称：Schisandra
         
## 文献
如五味子固表止汗、乌梅全肺止咳、五倍子涩肠止酒、山茱英涩精止遗以及赤石脂固裔止带等。
虚阳上浮 ”本品大热人肝肾，能使因下元虚训所致上浮之虚阳回归故里，名上昌引火归原。用治元阳亏虚，虚阳上浮的面赤、虚喘、汗出、心人、失眠、脉微弱者; 常与山茱英、五味子、人参、牡晟等同用。
         
# 概念解析
五味子 --- 味酸甘性温，归肺、心、肾经，主要功效为收敛固涩、益气生津、补肾宁心，典型应用场景包括久咳虚喘、自汗盗汗、遗精滑精、久泻不止、津伤口渴、内热消渴、心悸失眠等病证。

---

思考過程......

<result>
五味子（Schisandra）作為一種功能廣博的收斂藥，其乾燥成熟果實蘊含著調和五臟的深厚藥性。從中醫理論來看，五味子的核心功用在於其強大的「固攝」能力，這種特質體現在「對外固表」與「對內固脫」兩個層面。在對外方面，它能有效止汗，改善因體虛導致的自汗或盜汗；在對內方面，它歸入腎經，不僅能澀腸止瀉，解決脾腎虛寒帶來的久瀉問題，更能固攝腎氣，改善遺精與滑精的症狀。
除了固澀作用，五味子在呼吸系統與體液調節上也扮演著重要角色。它具備斂肺止咳與平喘的功效，特別擅長處理肺虛久咳或是腎不納氣所引起的虛喘。同時，它能益氣生津，對於津傷口渴或是內熱消渴（如糖尿病症狀）有顯著的緩解作用。而在精神層面，五味子透過補益心腎之氣，發揮寧心安神的功能，是治療心悸、失眠及多夢的常用良藥。
在處理極為危重的病症時，五味子更是不可或缺的「守護者」。當人體處於元陽虧虛、虛陽上浮的狀態時，它常與人參、山茱萸等藥材協同配伍，發揮收斂元氣、引火歸位的關鍵作用。在實際應用上，文獻記載可選用米湯送服，以溫和的方式發揮其藥效。
......
</result>
        
"""

    input = f"""\
用户问题：{question}
概念：{concepts}

# 文献原文检索
## 三元組
{triplet}
         
## 文献
{article}
         
# 概念解析
{concept_analysis}

"""

    message = [
        {'role': 'system', 'content': prompt},
        {'role': 'user', 'content': input}
    ]

    result = complete_sync(message, temperature=0.3)
    return tools.parse(result, tools.result_pattern)[0]

def _learning_path(question, concepts, triplet, article, concept_analysis):
    system_prompt = """\
你是资深中医药专家，擅长深度分析和知识关联。你的任務為根據以下提示，给出2-3条具体学习建议：
- 推荐相关经典典籍（注明书名和相关章节）
- 建议的学习路径或研究方向
- 与该问题最相关的中医理论模块

你可以加入思考過程，最後答案必須於 <result>, </result> 之內。

用户问题：五味子有什麼功用？
概念：五味子

# 文献原文检索
## 三元組
五味子 (中藥名稱)
    - 用法: 米汤送服
    - 归经: 肾经 (歸經)
    - 药用部位: 干燥成熟果实 (藥用部位)

## 文献
如五味子固表止汗、乌梅全肺止咳、五倍子涩肠止酒、山茱英涩精止遗以及赤石脂固裔止带等。

# 概念解析
五味子 --- 味酸甘性温，归肺、心、肾经，主要功效为收敛固涩、益气生津、补肾宁心。

---

思考過程......

<result>
**学习建议：**

1.  **研读经典，理解补法精髓**：
    *   **推荐典籍**：清代黄宫绣的《本草求真》。此书开创了按中药功效分类的体例，对人参等补虚药的功效、主治、宜忌有精辟论述。
    *   **相关章节**：重点研读”收涩药”章节中五味子的条目。

2.  **明确学习路径，从理论到应用**：
    *   **第一步：掌握基础理论**：深入学习”气血津液学说”和”脏腑辨证”，这是理解五味子”补气”、”益脾肺”、”生津”功用的理论基石。
    *   **第二步：研究经典方剂**：重点学习生脉散、小青龙汤等含五味子的方剂。

3.  **相关中医理论模块**：
    *   收涩法与固脱理论、肺肾相生理论、气阴两虚的辨证论治。
</result>
"""

    user_input = f"""\
用户问题：{question}
概念：{concepts}

# 文献原文检索
## 三元組
{triplet}

## 文献
{article}

# 概念解析
{concept_analysis}

---
"""

    message = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_input},
    ]

    result = complete_sync(message, temperature=0.3)
    parsed = tools.parse(result, tools.result_pattern)
    # Fall back to raw result if the model omits <result> tags
    return parsed[0] if parsed and parsed[0].strip() else result

def generate_deep_thinking(input_text: str, extracted_concepts: list) -> str | None:
    """
    Hybrid multi-step deep thinking pipeline.

    Key design: Step 1 (问题分析) runs FIRST and its output is PARSED into a
    structured question_analysis dict. That dict then drives all downstream
    retrieval — RAG queries are sharpened with domain context, graph paths
    are limited to concept pairs the question actually cares about, and
    relation filtering focuses graph neighbours on the relevant edge type.

    Data flow
    ---------
    raw concepts
        │
        ▼
    Step 1: 问题分析
        │  understand, and expand the topic from user's question
        ▼
    Retrieval (all guided by question_analysis):
        A. KG triplets     — graph traversal (app.py)
        B. Vector search   — semantic neighbours (vector_search.py)
        C. RAG             — document passages using focused search_queries

        ▼
    Step 2: 概念解析  (RAG passages as grounding evidence)
        ▼
    Step 3: 理论关联  (all four retrieval sources injected)
        ▼
    Step 4: 学习建议  (full memory of all prior steps)
    """

    intermediate_states: list[tuple[str, Any]] = []

    try:
        concepts_str = ', '.join(extracted_concepts) if extracted_concepts else '（无）'

        # ==================================================================
        # Step 1 — 问题分析
        # Must run BEFORE retrieval so its output can guide all searches.
        # ==================================================================
        
        # step1_resul = {'think': str, 'analysis': list[str]}
        step1_result: dict = _question_analyze(input_text, concepts_str)
        tools.save_state(intermediate_states, step1_result=step1_result)

        # ==================================================================
        # Retrieval phase — all sources guided by question_analysis
        # ==================================================================

        # A. KG triplets (graph traversal via app.py)
        # step2_result = {'kg_triplets': dict, 'triplets_text': str}
        graph_rag_result: dict = _graph_rag(extracted_concepts)
        tools.save_state(intermediate_states, graph_rag_result=graph_rag_result)

        article_text = _article_rag(extracted_concepts, analysis=step1_result['analysis'])
        tools.save_state(intermediate_states, article_text=article_text)

        # if IS_EXPERIMENTAL:
        #     # B. Vector search (semantic neighbourhood)
        #     try:
        #         # Use focused search_queries from question_analysis instead of raw concepts
        #         vector_results  = vector_search_concepts(
        #             extracted_concepts, top_k=1
        #         )
        #         vector_triplets = structured_to_triplets(vector_results)
        #         vector_text     = format_vector_results_for_prompt(vector_results)

        #         aton.debug_print(vector_text)
                
        #         merged_triplets = kg_triplets + [
        #             t for t in vector_triplets
        #             if (t['subject'], t['predicate'], t['object'])
        #             not in {(x['subject'], x['predicate'], x['object']) for x in kg_triplets}
        #         ]
        #     except Exception as e:
        #         aton.error_print(f"[hybrid] Vector search failed: {e}")
        #         vector_text, merged_triplets = "（向量检索失败）", kg_triplets

        #     # D. Graph topology — guided by relation_filter + focus_pairs
        #     if analyzer := _get_analyzer():
        #         graph_hints = _graph_concept_hints(extracted_concepts, question_analysis, analyzer)
        #         aton.debug_print(graph_hints)
        #     else:
        #         graph_hints = "（图谱拓扑分析未启用）"
        #         aton.error_print('analyer is disabled')

        # ==================================================================
        # Step 2 — 概念解析
        # Grounded in RAG passages scoped to the question's domain focus.
        # ==================================================================

        step2_result: str | None = None
        try:
            step2_result = _concepts_analysis(
                input_text,
                think=step1_result['think'],
                concept=concepts_str,
                article=article_text,
                graph_rag=graph_rag_result['triplets_text'])
            tools.save_state(intermediate_states, step2_result=step2_result)
        except Exception as e2:
            print(f"深度思考 Step2 失败，返回 Step1: {e2}")
            return "\n\n".join([
                f"# 问题分析\n{step1_result['think']}",
                f'# metadata\n##triplets {graph_rag_result["triplets_text"]}\n\n##article\n{article_text}'
            ])

        # ==================================================================
        # Step 3 — 理论关联
        # All four retrieval sources, with graph hints already focused by
        # question analysis (relation-filtered neighbours + priority paths).
        # ==================================================================

        step3_result: str | None = None
        try:
            step3_result = _theory_connection(
                input_text,
                concepts_str,
                graph_rag_result['triplets_text'],
                article_text,
                step2_result
            )
            tools.save_state(intermediate_states, step3_result=step3_result)
        except Exception as e3:
            print(f"深度思考 Step3 失败，返回 Step1+2: {e3}")
            return "\n\n".join([
                f"# 问题分析\n{step1_result['think']}",
                f"# 概念解析\n{step2_result}",
                f'# metadata\n##triplets {graph_rag_result["triplets_text"]}\n\n##article\n{article_text}'
            ])

        # ==================================================================
        # Step 4 — 学习建议 (full memory of all prior steps)
        # ==================================================================

        step4_result = _learning_path(
            input_text,
            concepts_str,
            graph_rag_result['triplets_text'],
            article_text,
            step3_result
        )

        aton.debug_print(intermediate_states)

        tools.save_state(intermediate_states, step4_result=step4_result)

        # ==================================================================
        # Assemble
        # ==================================================================
        final = "\n\n".join([
            f"# 问题分析\n{step1_result['think']}",
            f"# 概念解析\n{step2_result}",
            f"# 理论关联\n{step3_result}",
            f"# 学习建议\n{step4_result}",
            f'# metadata\n##triplets {graph_rag_result["triplets_text"]}\n\n##article\n{article_text}'
        ])

        # aton.debug_print(intermediate_states)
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
                    "paraphrase-multilingual-MiniLM-L12-v2",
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
