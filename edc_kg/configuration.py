from edc.config import EDCConfig

config = EDCConfig(
    dataset="方剂学 中医药出版社 十版 大学教材",
    new_OIE_model="deepseek-chat",
    new_entity_extraction_model="deepseek-chat",
    new_semantic_type_extraction_model="deepseek-chat",
    hkg_extraction_model="deepseek-chat",
    refinement_iterations=0,
    enrich_schema=True,
    logging_debug=True,
    noie_entity_few_shots_file_path="few_shot_examples/TCM/boie_entity_examples.txt",
    noie_semantic_few_shots_file_path="few_shot_examples/TCM/boie_semantic_examples.txt",
    noie_entity_refined_template_file_path="prompt/TCM/refined/noie_entity.txt",
)
