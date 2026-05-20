import re
from . import aton as aton

think_pattern = r"<think>(.*?)</think>"
result_pattern = r"<result>(.*?)</result>"

def parse(text, pattern) -> list[str]:
    result = aton.try_result(re.findall(pattern, text, re.DOTALL))
    return result.unwrap_or(['']) 

def save_state(container: list, **intermediate_states):
    for k, v in intermediate_states.items():
        container.append((k, v))
