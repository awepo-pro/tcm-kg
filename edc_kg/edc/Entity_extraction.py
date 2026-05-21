import edc.utils.llm_utils as llm_utils
from pydantic import BaseModel, Field
from deprecated import deprecated


class ExtractEntityResult(BaseModel):
    entity: list[str] = Field([], description='The result should be returned in list[str]')


class EntityExtractor:
    # The class to handle the last stage: Schema Canonicalization
    def __init__(self, openai_model=None) -> None:
        # The canonicalizer uses an embedding model to first fetch candidates from the target schema, then uses a verifier schema to decide which one to canonicalize to or not
        # canonoicalize at all.

        assert openai_model is not None 
        self.openai_model = openai_model

    @deprecated(reason="use extract_entities() instead")
    async def extract_entities_v1(self, input_text_dict: dict, few_shot_examples_str: str, prompt_template_str: str) -> list[str] | None:
        previous_sentence = input_text_dict['previous_context']
        current_sentence = input_text_dict['current_context']
        titles = input_text_dict['current_title']

        filled_prompt = prompt_template_str.format_map(
            {"few_shot_examples": few_shot_examples_str, "input_text": current_sentence, 'previous_context': previous_sentence, 'titles': titles}
        )
        messages = [{"role": "user", "content": filled_prompt}]

        assert self.openai_model is not None
        if self.openai_model.startswith('gpt'):
            completion = await llm_utils.openai_chat_completion(self.openai_model, None, messages, return_type=ExtractEntityResult)
            assert not isinstance(completion, str)

            return completion.entity if completion else None
        else:
            completion = await llm_utils.openai_chat_completion(self.openai_model, None, messages)
            extracted_entities = llm_utils.parse_raw_entities(str(completion))
            return extracted_entities
        
    async def extract_entities(self, input_text_dict: dict, few_shot: str, prompt_template: str) -> list[str] | None:
        filled_prompt = prompt_template.format_map(
            {"few_shot_examples": few_shot, **input_text_dict}
        )
        messages = [{"role": "user", "content": filled_prompt}]

        assert self.openai_model is not None
        if self.openai_model.startswith('gpt'):
            completion = await llm_utils.openai_chat_completion(self.openai_model, None, messages, return_type=ExtractEntityResult)
            assert not isinstance(completion, str)

            # input_text_dict['entity'] = completion.entity if completion else None
            input_text_dict.update({'entity': completion.entity if completion else None})

            return completion.entity if completion else None
        else:
            completion = await llm_utils.openai_chat_completion(self.openai_model, None, messages)
            extracted_entities = llm_utils.parse_raw_entities(str(completion))

            # input_text_dict['entity'] = extracted_entities
            input_text_dict.update({'entity': extracted_entities})
            
            return extracted_entities


    async def merge_entities(
        self, input_text: str, entity_list_1: list[str], entity_list_2: list[str], prompt_template_str: str
    ):
        filled_prompt = prompt_template_str.format_map(
            {"input_text": input_text, "entity_list_1": entity_list_1, "entity_list_2": entity_list_2}
        )
        messages = [{"role": "user", "content": filled_prompt}]

        assert self.openai_model is not None
        if self.openai_model.startswith('gpt'):
            completion = await llm_utils.openai_chat_completion(self.openai_model, None, messages, return_type=ExtractEntityResult)
            assert not isinstance(completion, str)
            
            return completion.entity if completion else None
        else:
            completion = await llm_utils.openai_chat_completion(self.openai_model, None, messages)
            extracted_entities = llm_utils.parse_raw_entities(str(completion))
            return extracted_entities
