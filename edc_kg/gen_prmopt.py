from openai_chat import Chat, ChatResult, _ChatResult
from pathlib import Path
from dataloader import DataLoaderResult
import os
from typing import TextIO
import asyncio
from logging_manager import LoggingManager
from typing import Literal
import re
import podbug.tools as aton
import sys


fet_example = """\
# 中医哲学理论语义类型体系指导
## 1. 哲学核心概念类型

**精气概念 (ESSENCE_QI_CONCEPT)**
定义：古代哲学中关于"精"或"气"的基本概念、内涵、属性的描述，包括精气、元气、天地之气、冲气、阴阳之气、清气、浊气、精粹、烦气等哲学范畴的气的概念。

**阴阳概念 (YIN_YANG_CONCEPT)**
定义：阴阳学说中的核心概念，包括阴、阳及其相关的哲学内涵，如阴阳二气、天之阳气、地之阴气、阳刚、阴柔等概念性表述。

**五行概念 (FIVE_ELEMENTS_CONCEPT)**
定义：五行学说中的基本概念，包括金、木、水、火、土五种元素及其相生相克关系的哲学表述。

**道论概念 (DAO_CONCEPT)**
定义：道家哲学中关于"道"的概念及其衍生理论，如道、太易、太初、太始、太素、太虚、无形、有形等哲学术语。

## 2. 哲学运动规律类型

**气的运动形式 (QI_MOVEMENT_FORM)**
定义：描述气运动的具体形式和方式，包括升、降、出、入、聚、散、凝、化、氤氲、交感、相错、相荡等运动形态。

**气化过程 (QI_TRANSFORMATION_PROCESS)**
定义：气的运动产生的各种变化过程，包括气化、变化、化生、转化、气生形、形化气、形与形转化、量变、质变等过程性概念。

**阴阳运动规律 (YIN_YANG_MOVEMENT_LAW)**
定义：阴阳二气的运动、交感、转化规律，如阴阳交感、阴阳合和、阴阳二气相错、天地感应等动态过程。
...
"""

entity_example = """\
# 中醫理論與哲學實體抽取類型定義

## 1. 核心哲學概念類型

**哲學學說 (PHILOSOPHICAL_THEORY)**
定義：中國古代用於解釋世界本原和發展變化的系統性思想體系。如精氣學說、陰陽學說、五行學說、元氣一元論、氣一元論等。

**基本物質 (FUNDAMENTAL_SUBSTANCE)**
定義：構成宇宙及人體本原的微細物質或概念。包括精、氣、精氣、元氣、衝氣、天地之氣、煩氣、陰陽二氣等。

**宇宙本原 (ORIGIN_OF_UNIVERSE)**
定義：描述宇宙生成起點或初始狀態的概念。如道、太易、太初、太始、太素、太虛、無形、有形等。

**自然現象 (NATURAL_PHENOMENON)**
定義：自然界中存在的具體現象或物質形態，常被用於“觀物取象”的比喻。如天、地、雲氣、風氣、水氣、冰、霧霜雨雪、日月、潮汐等。

## 2. 運動與變化類型

**運動形式 (MOVEMENT_FORM)**
定義：氣或物質在宇宙及人體中的運動方式。包括升、降、聚、散、出、入、升降出入、交感、絪縕、合和等。

**變化過程 (TRANSFORMATION_PROCESS)**
定義：物質或氣發生的性質改變或轉化過程。包括氣化、化（量變）、變（質變）、形化氣、氣生形、生長化收藏、生長壯老已等。
...
"""

oie_example = """\
# 中医哲学理论专业规则：

1. **概念体系完整性**：完整抽取"精→气→精气→元气"等概念演化链条
2. **理论溯源准确性**：准确标注理论观点的文献来源，如《周易·系辞上》提出"精气为物"
3. **时代发展脉络**：体现理论从先秦到两汉的发展演变过程
...

---

# 分块提取流程：

## 第一步：识别核心理论主体
* 确定文本涉及的主要哲学学说（精气学说/阴阳学说/五行学说）
* 识别具体的哲学概念（精、气、元气、道等）
* 标注文献来源和历史时期

## 第二步：概念关系分析
* 抽取概念的定义关系
* 抽取概念间的演化、发展、同化关系
* 抽取概念的属性和特征
...
"""


output_rule = """\
僅記，最後答案一定要用 ```answer 和 ``` 把它包起來。例如，答案是 

This is the answer 

你應該輸出 

```answer 
This is the answer 
``` 
"""

def gen_prompt(content, target: Literal['entity', 'triplet', 'fet']):
    if target == 'entity':
        A = '....理論實體抽取類型定義'
        B = '實體 (entity)'
        C = entity_example
    elif target == 'fet':
        A = '抽取类型定义'
        B = '實體含義 (semantic type)'
        C = fet_example
    elif target == 'triplet':
        A = '抽取规则, 分块提取流程'
        B = '三元組 (triplets)'
        C = oie_example
    
    prompt = f"""\
你是一個提示詞生成博士，你的任務是根據以下的內容和規則，生成{A}提示詞用作教導你的學生。
以下有一段文章，我需要組成一個知識圖譜，為此我需要你根據以下文章，按照文章主題生産一段提示詞，用來抽取**{B}**.

<IMPORTANT>关系必须是有意义的，在中医药上独特的。不要用以下作关系
**是** 没有特别意义，过于广泛
**目的是** 应用`目的`取代。关系䀆可能是名词。可把动词输名词
**察看的对象是** 应用`察看对象`取代，去除多余字眼
**可以导致** 应用`导致`取代，去除多余字眼
</IMPORTANT>

<IMPORTANT>實體不能是句子，字數必須小於6個字，除了化學名或英文以外</IMPORTANT>

以下為提示詞的例子，不過它用來抽取其他主題，
```
{C}
```

---

{output_rule}

---

以下為該文章，

```
{content}
```
    """

    return prompt

def whole_prompt(meta: dict) -> str:
    if meta['extract_type'] == 'entity':
        return f"""\
你的任务是从中医理论文献中提取知识，识别并抽取所有具有语义意义的实体，输出为实体列表。        

# 输入格式：
* 文本：具体内容
* 參考實體：可用作實體抽取的參考

---

{meta['entity_ans']}

---

<IMPORTANT>實體不能是句子，字數必須小於6個字，除了化學名或英文以外</IMPORTANT>

# 实体抽取规则：
1. 主实体优先：所有代词（此气、其等）需结合上下文理解，若能替换为具体名词则提取名词，否则忽略。
2. 语义一致性：所抽取实体需明确对应上述语义类型之一。
3. 保持原文表述：概念、書名、人名等必须使用原文原词。
4. 允许提取非主实体信息：只要具有明确语义类别（例如文中的現代科學名詞）。
5. 包含關係處理：若一個詞組包含另一個實體（如《素問·五運行大論》），優先提取最完整的實體名稱。
6. 動詞處理：僅提取具有特定術語意義的動詞名詞化概念（如“升降出入”、“氣化”），普通動詞不提取。

# 输出格式要求：

* 格式：仅输出 Python list 格式，如：`['实体1', '实体2', '实体3']`
* 纯实体：每个实体应为文本中出现的原文内容，避免抽象描述或总结性语言
* 不输出关系或三元组
* 不添加注释或说明

# 分块处理流程：
## 第一步：提取實體
從句子中按`中醫理論與哲學實體抽取類型定義`提取實體

## 第二步：纯实体输出
将所有语义实体按出现顺序提取为 Python list，按规则输出

<< Input >>
文本：{{article}}

<< Output >>
"""

    elif meta['extract_type'] == 'fet':

        return f"""\
你的任务是对给定的中医哲学基础理论实体进行语义分类。请根据中医哲学信息学标准中的语义类型体系，为每个实体分配一个最合适的语义类别。每个实体必须且只能对应一个语义类型。

---

{meta['fet_ans']}

---

**规则说明：**

* 只能从上述语义类型中选择
* 类型名称必须使用全称，不得缩写
* 同义表述请归为同一类型
* 只要语义明确，即可分类，无需句子完整
* 保持实体原文，不做翻译或改写
* 输出格式：输出一个 Python 列表，每个元素为一个二元组 `(实体, 语义类型)`

<IMPORTANT>关系必须是有意义的，在中医药上独特的。不要用以下作关系
**是** 没有特别意义，过于广泛
**目的是** 应用`目的`取代。关系䀆可能是名词。可把动词输名词
**察看的对象是** 应用`察看对象`取代，去除多余字眼
**可以导致** 应用`导致`取代，去除多余字眼
</IMPORTANT>

<< Input >>
文本：{{article}}
实体：{{entity}}

<< Output >>
     
"""
    
    elif meta['extract_type'] == 'triplet':
        return f"""\
你的任务是从中医基础理论文献中提取知识，将给定的文本转换为中医哲学理论语义图，形式为三元组列表。每个三元组的格式必须为 `[实体1，关系，实体2]`。

# 输入格式：
* **文本**：具体内容
* **实体和语义提示**: 该内容的实体和其语意的提示

---

{meta['fet_ans']}

---

{meta['triplet_ans']}

---

## 输出格式要求：

* **格式**：严格输出 Python list 格式，例如：`[['实体1', '关系1', '实体2'], ['实体3', '关系2', '实体4']]`
* **多层次抽取**：同时抽取哲学概念间关系、哲学与中医的关系、文献引证关系
* **概念准确性**：保持哲学概念的原始表述，不简化或改写
* **关系明确性**：清晰区分"提出"、"影响"、"应用"、"发展"等不同关系类型
* **代词替换**：所有代词替换为具体的哲学概念或理论名称
* **无额外内容**：只输出纯 Python list 格式的三元组

---

<IMPORTANT>`关系`必须是有意义的，在中医药上独特的。不要用以下作`关系`
**是** 没有特别意义，过于广泛
**目的是** 应用`目的`取代。`关系`䀆可能是名词。可把动词输名词
**察看的对象是** 应用`察看对象`取代，去除多余字眼
**可以导致** 应用`导致`取代，去除多余字眼

`关系`不能是一个字，必须两个以上。
</IMPORTANT>

<IMPORTANT>`實體`不能是句子，字數必須小於6個字，除了化學名或英文以外</IMPORTANT>

---

## 分块提取指令：
* 请从以下输入中提取三元组。
* 必须运用中医哲学理论语意类型体系偏为三元组的"关系"!!!
* “关系” 不能是英文
* 在提取三元组时，必须先考虑运用提供的实体

<< Input >>
文本：{{article}}
实体和语义提示：{{FET}}

<< Output >>
"""

    
def find_file_name(extract_type):
    if extract_type == 'entity':
        return 'boie_entity_template'
    elif extract_type == 'fet':
        return 'boie_semantic_template'
    elif extract_type == 'triplet':
        return 'boie_template'
    
    return ''

async def gen_prompts(input_files: list[str | Path]) -> None:
    conversations = []

    extract_types = ['entity', 'fet', 'triplet']


    MODEL_NAME = 'deepseek-chat'
    chatter = Chat(MODEL_NAME, prompt='')

    for input_file in input_files:
        storage = {}
        input_file = Path(input_file)

        if input_file.suffix == '.jsonl':
            continue

        assert input_file.suffix == '.md', f'{input_file} suffix != md'

        for extract_type in extract_types:
            input_file = Path(input_file)

            output_folder = Path(f'./prompt/TCM/{input_file.parent.name}/{input_file.stem}')
            output_file = (output_folder / find_file_name(extract_type)).with_suffix('.txt')

            aton.debug_print(output_file)

            assert input_file.exists(), f'{input_file=} doesn\'t not exist'
            os.makedirs(name=output_folder, exist_ok=True)

            assert input_file.exists(), f'{input_file=} not exist'

            with open(input_file, 'r') as input:
                data = input.read()[:1500]

            prompt = gen_prompt(data, extract_type)

            conversations = [[prompt]]

            result: list[list[ChatResult]] = await chatter.achat(conversations)

            content = result[0][0]
            answer = clean_text(content.answer)
            storage[f'{extract_type}_ans'] = answer

            prompt = whole_prompt({'data': data, 'extract_type': extract_type, **storage})
            
            with open(output_file, 'w') as output:
                output.write(prompt + '\n')

            

def clean_text(text):
    text = re.sub(r'^```answer', '', text)
    text = re.sub(r'^```', '', text)
    text = re.sub(r'```$', '', text)
    return text



async def main() -> None:
    LoggingManager().build()

    all_files = list(Path('datasets/方剂学 中医药出版社 十版 大学教材').iterdir())
    await gen_prompts(all_files)

if __name__ == '__main__':
    asyncio.run(main())
