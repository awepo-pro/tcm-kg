import re
import string

def add_2_previous_context_into(current_sentences: list[str]) -> list[tuple[str, str]]:
    """Add 2 previous sentences as context for each sentence."""
    contexts = []

    for i in range(len(current_sentences)):
        if i == 0:
            contexts.append(('', current_sentences[i]))
        elif i == 1:
            contexts.append((current_sentences[i - 1], current_sentences[i]))
        else: 
            contexts.append((current_sentences[i - 2] + current_sentences[i - 1], current_sentences[i]))

    return contexts


def split_into_sentences(content: str) -> list[str]:
    if not content:
        return []
    
    sentences = re.split(r'[。！？；\n]', content)
    return [s.strip() for s in sentences if s.strip('"')]

def extract_content(text: str | list[dict], level=1) -> list:
    if level == 4 and isinstance(text, str):
        return split_into_sentences(text)
    
    if level == 1 or level == 2:
        if isinstance(text, str):
            return []
        
        results = []
        for t in text:
            results.append(extract_content(t['child'], level + 1))

        return results

    if level == 3:
        if isinstance(text, str):
            return None # type: ignore
        
        results = []
        
        for t in text:
            # main_entity, current_context, previous_context, current_title = extract_content(t['child'])
            main_entity = t['title']
            basic_info = t['content']

            # H4
            for tt in t['child']:
                sentence_list = split_into_sentences(tt['content'])

                for i in range(len(sentence_list)):
                    current_context = sentence_list[i].strip()
                    previous_context = f'{sentence_list[i - 1] if i >= 1 else ''}\n{sentence_list[i - 2] if i >= 2 else ''}'.strip()
                    
                    results.append({
                        'main_entity': main_entity,
                        'current_context': current_context,
                        'previous_context': previous_context,
                        'current_title': tt['title'],
                        'basic_info': basic_info
                    })

        return results

    assert False

def extract_content_v2(data: list):
    result = []
    for d in data:
        for sentence in d['answer'].split('\n'):
            if sentence.strip(string.punctuation):
                result.append({'article': sentence.strip(string.punctuation)})

    return result
