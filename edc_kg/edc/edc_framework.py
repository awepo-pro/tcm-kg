import os
import csv
from pathlib import Path
import logging
from importlib import reload
import json
import asyncio
from concurrent.futures import ThreadPoolExecutor
from tqdm.asyncio import tqdm as async_tqdm

import edc.Entity_extraction as nee
import edc.Semantic_extraction as nst
import edc.OIE as OIE

import atexit


reload(logging)
logger = logging.getLogger(__name__)

class EDC:
    def _init_setting(self, edc_configuration):
        self.new_OIE_model = edc_configuration.get('new_OIE_model', 'deepseek-chat')
        self.new_entity_extraction_model = edc_configuration.get('new_entity_extraction_model', 'deepseek-chat')
        self.new_semantic_type_extraction_model = edc_configuration.get('new_semantic_type_extraction_model', 'deepseek-chat')
        # self.hkg_extraction_model = edc_configuration.get('hkg_extraction_model', 'deepseek-chat')

        # few shot file path 
        self.entity_few_shots = edc_configuration['noie_entity_few_shots_file_path']
        self.entity_semantic_few_shots = edc_configuration['noie_semantic_few_shots_file_path']
        # self.hkg_few_shots = edc_configuration['hkg_few_shots_file_path']

        # template file path
        self.entity_template = edc_configuration['noie_entity_template_file_path']
        self.entity_semantic_template = edc_configuration['noie_semantic_template_file_path']
        self.oie_template = edc_configuration['oie_template']
        # self.hkg_template = edc_configuration['hkg_template_file_path']

        # refinement file path
        # self.noie_entity_refined_template_file_path = edc_configuration['noie_entity_refined_template_file_path']

        # refinement few shot file path
        # self.noie_entity_refined_few_shots_file_path = edc_configuration['noie_entity_refined_few_shots_file_path']

        self.refinement_iterations = edc_configuration['refinement_iterations']
        self.output_dir = edc_configuration['output_dir']

        self.previous_FET_definition_dict = {}

        atexit.register(self.exit)

    def __init__(self, **edc_configuration) -> None:
        self._init_setting(edc_configuration) 

        # Load the needed models and tokenizers
        self.needed_model_set = set([self.new_OIE_model, self.new_entity_extraction_model, self.new_semantic_type_extraction_model])

        logging.basicConfig(
            filename="log/edc.log",
            filemode="a",
            level=logging.DEBUG,
            format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
            datefmt="%m/%d/%Y %H:%M:%S",
        )

        logger.info(f"Model used: {self.needed_model_set}")
        # Add concurrency control

        self.max_concurrent_requests = edc_configuration.get("max_concurrent_requests", 5)
        self.semaphore = asyncio.Semaphore(self.max_concurrent_requests)
        
        # Thread pool for CPU-bound operations
        self.thread_pool = ThreadPoolExecutor(max_workers=4)

    async def _sem_wrap(self, coro):
        """Run a coroutine under the per-instance concurrency semaphore."""
        async with self.semaphore:
            return await coro

    def exit(self):
        """Clean up thread pool on deletion"""
        if hasattr(self, 'thread_pool'):
            self.thread_pool.shutdown(wait=True)

        self.save_current_status()


    async def noie_v2(
        self, input_text_list: list[dict]
    ) -> list[tuple[str, str, str]]:
        extractor = OIE.Extractor(openai_model=self.new_OIE_model)

        # First round OIE
        logger.info("Running OIE...")
        
        with open(self.oie_template, 'r') as f:
            template = f.read()

        logger.info('ready to extract......')

        # Process all items concurrently, bounded by self.semaphore
        tasks = [
            self._sem_wrap(extractor.extract_without_definition(input_text, '', template))
            for input_text in input_text_list
        ]

        oie_triples_list: list[tuple[str, str, str]] = await async_tqdm.gather(*tasks, desc="Processing OIE")
        logger.info("OIE finished.")

        return oie_triples_list or []

    async def nee(self, input_text_list):
        extractor = nee.EntityExtractor(openai_model=self.new_entity_extraction_model)

        with open(self.entity_template, 'r') as f, open(self.entity_few_shots, 'r') as g:
            template = f.read()
            few_shots = g.read()

        tasks = [
            self._sem_wrap(extractor.extract_entities(input_text_dict, few_shots, template))
            for input_text_dict in input_text_list
        ]

        await async_tqdm.gather(*tasks, desc="Processing entity extraction")
        assert all('entity' in input_text_dict for input_text_dict in input_text_list), 'entity is not stored'

        semantic_extractor = nst.SemanticExtractor(previous_FET_definition_dict=self.previous_FET_definition_dict, openai_model=self.new_semantic_type_extraction_model)

        with open(self.entity_semantic_template, 'r') as f, open(self.entity_semantic_few_shots, 'r') as g:
            template = f.read()
            few_shots = g.read()

        tasks = [
            self._sem_wrap(semantic_extractor.extract_semantic_v2(input_text_dict, few_shots, template))
            for input_text_dict in input_text_list
        ]

        await async_tqdm.gather(*tasks, desc="Processing semantic type extraction")

    # async def HKG_extraction(self, input_text_list, oie_triplets_list):

    #     extractor1 = hkg.HKGExtractor(openai_model=self.hkg_extraction_model)
        
    #     assert Path(self.hkg_template).exists() and Path(self.hkg_few_shots).exists(), "HKG template or examples file not found"
    #     with open(self.hkg_template, 'r') as f, \
    #          open(self.hkg_few_shots, 'r') as g:
    #         template = f.read()
    #         few_shots = g.read()

    #     tasks = [
    #         extractor1.extract_hkg(
    #             input_text_dict={**input_text_dict, 'triplet': triplet},
    #             few_shot_examples_str=few_shots,
    #             prompt_template_str=template
    #         )
    #         for input_text_dict, triplet in zip(input_text_list, oie_triplets_list)
    #     ]

    #     return await async_tqdm.gather(*tasks, desc="processing HKG")

    def save_current_status(self):
        with open(Path(self.iteration_result_dir) / 'result_at_each_stage.json', 'w', encoding='utf-8') as entity_out:
            entity_out.write(json.dumps(self.input_text_list, ensure_ascii=False, indent=2))

    async def extract_kg(self, input_text_list: list[dict]):
        logger.info("EDC starts running...")
        self.input_text_list = input_text_list

        canon_triplets_list = []
        
        for iteration in range(self.refinement_iterations + 1):
            self.iteration_result_dir = f"{self.output_dir}/iter{iteration}"
            Path(self.iteration_result_dir).mkdir(parents=True, exist_ok=True)
            logger.info(f"Iteration {iteration}:")

            # `entity_list_list` entities for each sentence
            await self.nee(self.input_text_list)

            # Extract triplets
            self.oie_triplets_list: list[tuple[str, str, str]] = await self.noie_v2(self.input_text_list)

            # HKG prmopt is incompleted
            # self.hkg_list = await self.HKG_extraction(self.input_text_list, self.oie_triplets_list)

            self.non_null_triplets_list = [
                [triple for triple in triplets if triple] 
                for triplets in self.oie_triplets_list
            ]

        return canon_triplets_list
