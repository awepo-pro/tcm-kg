import edc.utils.llm_utils as llm_utils
from pydantic import BaseModel, Field


class SemanticTypeResult(BaseModel):
    entity: list[tuple[str, str]] = Field([], description='The result should be returned in list[tuple[str, str]]')


class SemanticExtractor:
    # The class to handle the last stage: Schema Canonicalization
    def __init__(self, previous_FET_definition_dict, openai_model=None) -> None:
        # The canonicalizer uses an embedding model to first fetch candidates from the target schema, then uses a verifier schema to decide which one to canonicalize to or not
        # canonoicalize at all.

        assert openai_model is not None 
        self.openai_model = openai_model

        self.previous_FET_definition_dict = previous_FET_definition_dict

    def _parse_FET_result(self, completion: str) -> tuple[dict[str, str], dict[str, str]]:
        entity_FET_dict = {}
        FET_definition_dict = {}
        completion_list = list(map(lambda x: x.strip(), completion.split('\n')))

        try:
            entity_classification_start = completion_list.index('Entity Classifications:') + 1
            entity_classification_end = completion_list.index('FET Definitions:')

            for line in completion_list[entity_classification_start:entity_classification_end]:
                if not line:
                    continue

                result = line.split(': ')
                if len(result) != 2:
                    print(f'Error: cannot parse {result} in word and defintion')
                    continue

                word, FET = result[0], result[1]
                entity_FET_dict[word] = FET

            for line in completion_list[entity_classification_end + 1:]:
                if not line:
                    continue

                result = line.split(': ')
                if len(result) != 2:
                    print(f'Error: cannot parse {result} in word and FET')
                    continue

                FET, definition = result[0], result[1]
                if FET not in FET_definition_dict:
                    FET_definition_dict[FET] = definition

                if FET not in self.previous_FET_definition_dict:
                    self.previous_FET_definition_dict[FET] = definition

            return entity_FET_dict, FET_definition_dict
        except Exception as e:
            print(f"Error: cannot parse FET definitions - {e}")
            return {}, {}

    
    def verifier(self, list1, list2) -> bool:
        for entity in list1:
            if entity not in list2:
                print(f"Warning: {entity} from list1 not found in list 2")
                return False
            
        return True

    async def extract_FET(self, input_text_dict: dict, few_shot_examples_str: str, prompt_template_str: str) -> tuple[dict[str, str], dict[str, str]]:
        current_sentence = input_text_dict['current_context']
        main_entity = input_text_dict['main_entity']
        entity_definition_dict = input_text_dict['entity_definition_dict']

        filled_prompt = prompt_template_str.format_map({
            "few_shot_examples": few_shot_examples_str,
            "original_sentence": f'{main_entity} - {current_sentence}',
            'entity': list(entity_definition_dict.keys()),
            'entity_definition_list': list(entity_definition_dict.items()),
            'previous_FET_definition_list': list(self.previous_FET_definition_dict.keys())
        })

        assert self.openai_model is not None
        completion = await llm_utils.openai_chat_completion(self.openai_model, filled_prompt)
        entity_FET_dict, FET_definition_dict = self._parse_FET_result(str(completion))

        if not self.verifier(list(entity_definition_dict.keys()), list(entity_FET_dict.keys())):
            pass

        if not self.verifier(list(entity_FET_dict.values()), list(FET_definition_dict.keys())):
            pass

        return entity_FET_dict, FET_definition_dict

    async def extract_semantic(self, input_text_dict: dict, few_shot_examples_str: str, prompt_template_str: str) -> list[tuple[str, str]] | None:
        previous_sentence = input_text_dict['previous_context']
        current_sentence = input_text_dict['current_context']
        current_title = input_text_dict['current_title']
        main_entity = input_text_dict['main_entity']
        basic_info = input_text_dict['basic_info']
        triplet = input_text_dict['triplet']


        filled_prompt = prompt_template_str.format_map({
            "few_shot_examples": few_shot_examples_str,
            "basic_info": basic_info,
            "main_entity": main_entity,
            'current_title': current_title,
            'previous_context': previous_sentence, 
            "current_context": current_sentence, 
            'triplet': triplet
        })

        assert self.openai_model is not None
        # if self.openai_model != 'gpt-3.5-turbo' and self.openai_model.startswith('gpt'):
        #     completion = await llm_utils.openai_chat_completion(self.openai_model, filled_prompt, return_type=SemanticTypeResult)

        #     assert not isinstance(completion, str)
        #     return completion.entity if completion else None
        # else:
        # deepseek
        completion = await llm_utils.openai_chat_completion(self.openai_model, filled_prompt)
        extracted_entities = llm_utils.parse_raw_semantic_entities(str(completion))
        return extracted_entities
    
    async def extract_semantic_v2(self, input_text_dict: dict, few_shot: str, prompt: str) -> list[tuple[str, str]] | None:
        filled_prompt = prompt.format_map({
            "few_shot_examples": few_shot,
            **input_text_dict,
        })

        assert self.openai_model is not None

        completion = await llm_utils.openai_chat_completion(self.openai_model, filled_prompt)
        extracted_entities = llm_utils.parse_raw_semantic_entities(str(completion))

        input_text_dict.update({'FET': extracted_entities})
        
        return extracted_entities
