import edc.utils.llm_utils as llm_utils
import logging

logger = logging.getLogger(__name__)

class Extractor:
    # The class to handle the first stage: Open Information Extraction
    def __init__(self, openai_model=None) -> None:
        assert openai_model is not None
        self.openai_model = openai_model

    def _parse_answer(self, completion: str):
        import re
        parse_pattern = re.compile(r'```answer\s*(.*?)\s*```', re.DOTALL)
        parsed = parse_pattern.search(completion)

        if not parsed:
            return completion
        
        return parsed.group(1).strip()
    

    def parse(self, text: str) -> list[tuple[str, str, str]]:
        text = self._parse_answer(text)
        results = []

        for t in text.split('\n'):
            if not t.strip():
                continue

            result = t.split(', ')

            if not result:
                logger.warning(f'Failed to parse triplet: {t}')
                continue

            results.append(result)

        return results

    async def extract_without_definition(self, input_text_dict, few_shot: str, prompt_template: str):
        # article = input_text_dict['article']
        # entity_list = input_text_dict['FET']

        filled_prompt = prompt_template.format_map(
            {
                'few_shot_examples': few_shot,
                **input_text_dict
            }
        )

        assert self.openai_model is not None
        completion = await llm_utils.openai_chat_completion(self.openai_model, filled_prompt)
        extracted_triplets = llm_utils.parse_list(str(completion))

        input_text_dict.update({'triplets': extracted_triplets})

        return extracted_triplets or []
