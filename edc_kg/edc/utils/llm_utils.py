import os
from openai import AsyncOpenAI, OpenAI
import ast
import gc
import logging
import asyncio
import openai
import json
from pathlib import Path
import numpy as np
from openai import OpenAI

logger = logging.getLogger(__name__)


def cosine_similarity(vec1: np.ndarray, vec2: np.ndarray):
    vec1 = np.array(vec1)
    vec2 = np.array(vec2)
    
    dot_product = np.dot(vec1, vec2)
    norm_vec1 = np.linalg.norm(vec1)
    norm_vec2 = np.linalg.norm(vec2)
    
    if norm_vec1 == 0 or norm_vec2 == 0:
        return 0.0  # avoid division by zero
    
    return dot_product / (norm_vec1 * norm_vec2)

def to_embedding(token: str) -> np.ndarray:
    with OpenAI() as client:
        response = client.embeddings.create(
            model="text-embedding-3-small",  # Or "text-embedding-3-large"
            input=token,
            encoding_format="float"
        )
    return np.array(response.data[0].embedding, dtype=np.float32)

async def ato_embedding(token: str) -> np.ndarray:
    async with AsyncOpenAI() as client:
        response = await client.embeddings.create(
            model="text-embedding-3-small",  # Or "text-embedding-3-large"
            input=token,
            encoding_format="float"
        )
    return np.array(response.data[0].embedding, dtype=np.float32)


def get_embedding_e5mistral(model, tokenizer, sentence, task=None):
    model.eval()
    device = model.device

    if task is not None:
        # It's a query to be embed
        sentence = get_detailed_instruct(task, sentence)

    sentence = [sentence]

    max_length = 4096
    # Tokenize the input texts
    batch_dict = tokenizer(
        sentence, max_length=max_length - 1, return_attention_mask=False, padding=False, truncation=True
    )
    # append eos_token_id to every input_ids
    batch_dict["input_ids"] = [input_ids + [tokenizer.eos_token_id] for input_ids in batch_dict["input_ids"]]
    batch_dict = tokenizer.pad(batch_dict, padding=True, return_attention_mask=True, return_tensors="pt")

    batch_dict.to(device)

    embeddings = model(**batch_dict).detach().cpu()

    assert len(embeddings) == 1

    return embeddings[0]


def get_detailed_instruct(task_description: str, query: str) -> str:
    return f"Instruct: {task_description}\nQuery: {query}"


def get_embedding_sts(model, text: str, prompt_name=None, prompt=None):
    embedding = model.encode(text, prompt_name=prompt_name, prompt=prompt)
    return embedding


def parse_raw_entities(raw_entities: str):
    """converted str(['Entity1', 'Entity2', ....]) -> ['Entity1', 'Entity2', ....] """
    parsed_entities = []
    try:
        left_bracket_idx = raw_entities.index("[")
        right_bracket_idx = raw_entities.index("]")
        parsed_entities = ast.literal_eval(raw_entities[left_bracket_idx : right_bracket_idx + 1])
    except Exception as e:
        pass
    logging.debug(f"Entities {raw_entities} parsed as {parsed_entities}")
    return parsed_entities

def parse_raw_semantic_entities(raw_semantic_entities: str):
    """
    Parse a string representation of a list of tuples into actual list of tuples.
    
    Args:
        raw_semantic_entities: String representation like  "[('Entity1', 'SemanticType1'), ('Entity2', 'SemanticType2')]"
    
    Returns:
        List of tuples containing entity-semantic type pairs
    
    Raises:
        ValueError: If the string cannot be safely parsed as a list of tuples
        TypeError: If the parsed structure doesn't match expected format
    """
    try:
        # Use ast.literal_eval for safe parsing (only allows literals, no code execution)
        # raw_semantic_entities = re.sub(r'<< Output >>', r'', raw_semantic_entities)
        left_bracket_idx = raw_semantic_entities.index("[")
        right_bracket_idx = raw_semantic_entities.index("]")
        raw_semantic_entities = raw_semantic_entities[left_bracket_idx:right_bracket_idx+1]

        parsed = ast.literal_eval(raw_semantic_entities.strip())
        
        # Validate that we got a list
        if not isinstance(parsed, list):
            raise TypeError(f"Expected a list, got {type(parsed).__name__}")
        
        # Validate that each item is a tuple with exactly 2 string elements
        result: list[tuple[str, str]] = []
        for i, item in enumerate(parsed):
            if not isinstance(item, tuple):
                raise TypeError(f"Item {i} is not a tuple: {type(item).__name__}")
            
            if len(item) != 2:
                raise TypeError(f"Item {i} should have exactly 2 elements, got {len(item)}")
            
            entity, semantic_type = item
            if not isinstance(entity, str) or not isinstance(semantic_type, str):
                raise TypeError(f"Item {i} should contain two strings, got ({type(entity).__name__}, {type(semantic_type).__name__})")
            
            result.append((entity, semantic_type))
        
        return result
        
    except (ValueError, SyntaxError) as e:
        logger.error(f"Invalid string format for semantic entities: {e}, parsing: {raw_semantic_entities.strip()}'")
        return []

        
    except TypeError as e:
        logger.error(f"Invalid data structure: {e}, parsing: {raw_semantic_entities.strip()}")
        return []

def parse_raw_triplets(raw_triplets: str):
    # Look for enclosing brackets
    unmatched_left_bracket_indices = []
    matched_bracket_pairs = []

    collected_triples = []
    for c_idx, c in enumerate(raw_triplets):
        if c == "[":
            unmatched_left_bracket_indices.append(c_idx)
        if c == "]":
            if len(unmatched_left_bracket_indices) == 0:
                continue
            # Found a right bracket, match to the last found left bracket
            matched_left_bracket_idx = unmatched_left_bracket_indices.pop()
            matched_bracket_pairs.append((matched_left_bracket_idx, c_idx))
    for l, r in matched_bracket_pairs:
        bracketed_str = raw_triplets[l : r + 1]
        try:
            parsed_triple = ast.literal_eval(bracketed_str)
            if len(parsed_triple) == 3 and all([isinstance(t, str) for t in parsed_triple]):
                if all([e != "" and e != "_" for e in parsed_triple]):
                    collected_triples.append(parsed_triple)
            elif not all([type(x) is type(parsed_triple[0]) for x in parsed_triple]):
                for e_idx, e in enumerate(parsed_triple):
                    if isinstance(e, list):
                        parsed_triple[e_idx] = ", ".join(e)
                collected_triples.append(parsed_triple)
        except Exception as e:
            pass
    logger.debug(f"Triplets {raw_triplets} parsed as {collected_triples}")
    return collected_triples


def parse_relation_definition(raw_definitions):
    descriptions = raw_definitions.split("\n")
    relation_definition_dict = {}

    for description in descriptions:
        if ":" not in description:
            continue
        index_of_colon = description.index(":")
        relation = description[:index_of_colon].strip()

        relation_description = description[index_of_colon + 1 :].strip()

        if relation == "Answer":
            continue

        relation_definition_dict[relation] = relation_description
    logger.debug(f"Relation Definitions {raw_definitions} parsed as {relation_definition_dict}")
    return relation_definition_dict

def parse_list(raw_list: str, Return_T=None):
    try:
        # Find the list boundaries
        left_bracket_idx = raw_list.index("[")
        right_bracket_idx = raw_list.rindex("]")
        raw_list = raw_list[left_bracket_idx:right_bracket_idx+1]

        # Use ast.literal_eval for safe parsing
        parsed: list = ast.literal_eval(raw_list.strip())

        # Validate that we got a list
        if not isinstance(parsed, list):
            print(f'{type(parsed)=}')
            raise TypeError(f"Expected a list, got {type(parsed).__name__}")
        
        # Pass the parsed list directly to the Pydantic constructor
        # This approach assumes your Pydantic model can handle the raw tuples
        result = Return_T(data=parsed) if Return_T else parsed
        return result
        
    except (ValueError, SyntaxError) as e:
        print(f"Invalid string format for list: {e}, parsing: '{raw_list.strip()!r}'")
        
    except TypeError as e:
        print(f"Invalid data structure: {e}, parsing: '{raw_list.strip()!r}'")

    print('try again......')
    return None



def is_model_openai(model_name):
    return "gpt" in model_name or 'deepseek' in model_name

async def _ask(client, messages, model, temperature, max_tokens, response_format=None):
    response = None
    retry_delay = 5  # seconds
    response = None

    while response is None:
        try:
            response = await client(
                model=model,
                messages=messages,
                temperature=temperature,
                # max_tokens=max_tokens,
                response_format=response_format
            )
            break

        except openai.RateLimitError:
            print("Rate limit exceeded. Retrying after a short delay...")
            await asyncio.sleep(retry_delay)

        except openai.BadRequestError as e:
            # if '"Unsupported value: \'temperature\'' in str(e):
            #     print("Temperature parameter is not supported.")

            try:
                response = await client(
                    model=model,
                    messages=messages,
                    response_format=response_format
                )
                break
            except Exception as e:
                print(f'{e=}')
                print(messages)
                await asyncio.sleep(retry_delay)

        except Exception as e:
            print(f'{e=}')
            print(messages)
            await asyncio.sleep(retry_delay)

        finally:
            await asyncio.sleep(1)  # brief pause to avoid hitting rate limits
    
    return response.choices[0].message

async def openai_chat_completion(model, system_prompt, history=[], temperature=0, max_tokens=512, return_type=None):
    base_url = None
    api_key = None

    local_setting_path = Path('.env')
    local_env_setting = {}

    if local_setting_path.exists():
        with local_setting_path.open('r') as f: 
            local_env_setting = json.load(f)

    if model.startswith('gpt'):
        base_url = None
        api_key = os.environ.get('OPENAI_API_KEY', None) or local_env_setting.get('OPENAI_API_KEY', None)
    elif model.startswith('deepseek'):
        base_url = 'https://api.deepseek.com'
        api_key = os.environ.get('DEEPSEEK_API_KEY', None) or local_env_setting.get('DEEPSEEK_API_KEY', None)
    else:
        base_url = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
        api_key = os.environ.get('DASHSCOPE_API_KEY', None) or local_env_setting.get('DASHSCOPE_API_KEY', None)

    if api_key is None:
        print("""API is missing. You might add your api key in .env file. For example,
              {
                "OPENAI_API_KEY": "...",
                "DEEPSEEK_API_KEY": "...",
                "DASHSCOPE_API_KEY": "..."
              }
              """)
        
        exit()

    import httpx 

    limits = httpx.Limits(
        max_connections=20,
        max_keepalive_connections=10,
        keepalive_expiry=60
    )

    if system_prompt is not None:
        messages = [{"role": "system", "content": system_prompt}] + history
    else:
        messages = history

    async with httpx.AsyncClient(limits=limits, timeout=60.0) as http_client:
        aclient = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=60,
            http_client=http_client
        )

        response = None
        while response is None:
            if return_type:
                response = await _ask(aclient.chat.completions.parse, messages, model, temperature, max_tokens, return_type)
                logging.debug(f"Model: {model}\nPrompt:\n {messages}\n openaiResult: {response}")
                if response.refusal:
                    return None
                return response.parsed
            else:
                response = await _ask(aclient.chat.completions.create, messages, model, temperature, max_tokens)
                response = response.content
                logging.debug(f"Model: {model}\nPrompt:\n {messages}\n openaiResult: {response}")
                return str(response)
    

def fast_openai_chat_completion(model, system_prompt, history=[], temperature=0, max_tokens=None):
    base_url = None
    api_key = None

    local_setting_path = Path('.env')
    local_env_setting = {}

    if local_setting_path.exists():
        with local_setting_path.open('r') as f: 
            local_env_setting = json.load(f)

    if model.startswith('gpt'):
        base_url = None
        api_key = os.environ.get('OPENAI_API_KEY', None) or local_env_setting.get('OPENAI_API_KEY', None)
    elif model.startswith('deepseek'):
        base_url = 'https://api.deepseek.com'
        api_key = os.environ.get('DEEPSEEK_API_KEY', None) or local_env_setting.get('DEEPSEEK_API_KEY', None)
    else:
        base_url = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
        api_key = os.environ.get('DASHSCOPE_API_KEY', None) or local_env_setting.get('DASHSCOPE_API_KEY', None)

    if api_key is None:
        print("""API is missing. You might add your api key in .env file. For example,
              {
                "OPENAI_API_KEY": "...",
                "DEEPSEEK_API_KEY": "...",
                "DASHSCOPE_API_KEY": "..."
              }
              """)
        
        exit()
    
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=60,
    )

    response = None
    messages = [{
        'role': 'system',
        'content': system_prompt
    }] + history

    while response is None:
        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            break

        except openai.RateLimitError:
            print("Rate limit exceeded. Retrying after a short delay...")

        except openai.BadRequestError as e:
            # if '"Unsupported value: \'temperature\'' in str(e):
            #     print("Temperature parameter is not supported.")

            try:
                response = client.chat.completions.create(
                    model=model,
                    messages=messages,
                )
                break
            except Exception as e:
                print(f'{e=}')
                print(messages)

        except Exception as e:
            print(f'{e=}')
            print(messages)

    logging.debug(f"Model: {model}\nPrompt:\n {messages}\n openaiResult: {response.choices[0].message}")
    
    return response.choices[0].message
