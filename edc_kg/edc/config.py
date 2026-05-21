import warnings
from dataclasses import dataclass, asdict
from pathlib import Path


@dataclass
class EDCConfig:
    # Which dataset folder to process (name relative to ./datasets/)
    dataset: str

    # Models
    new_OIE_model: str = "deepseek-chat"
    new_entity_extraction_model: str = "deepseek-chat"
    new_semantic_type_extraction_model: str = "deepseek-chat"
    hkg_extraction_model: str = "deepseek-chat"

    # Behaviour
    refinement_iterations: int = 0
    enrich_schema: bool = True
    logging_debug: bool = True

    # Project-wide few-shot / refined-template paths (no dataset dependency)
    noie_entity_few_shots_file_path: str = "few_shot_examples/TCM/boie_entity_examples.txt"
    noie_semantic_few_shots_file_path: str = "few_shot_examples/TCM/boie_semantic_examples.txt"
    noie_entity_refined_template_file_path: str = "prompt/TCM/refined/noie_entity.txt"

    def __post_init__(self):
        if Path(self.dataset).suffix:
            warnings.warn(
                f"dataset '{self.dataset}' looks like a file "
                f"(has extension '{Path(self.dataset).suffix}'). Expected a folder name.",
                UserWarning,
                stacklevel=2,
            )

    # --- Dataset-derived paths (same structure as original configuration.json) ---

    @property
    def input_dir(self) -> Path:
        return Path("./datasets") / self.dataset

    @property
    def output_dir(self) -> Path:
        return Path("./output") / self.dataset

    @property
    def target_schema_path(self) -> Path:
        return Path("./schemas") / self.dataset / "schema.csv"

    def chapter_template_dir(self, chapter_name: str) -> Path:
        """Directory containing the prompt templates for a specific chapter."""
        return Path("prompt/TCM") / self.dataset / chapter_name

    def chapter_output_dir(self, chapter_name: str) -> Path:
        """Output directory for a specific chapter."""
        return self.output_dir / chapter_name

    def to_dict(self) -> dict:
        """Base dict for EDC — chapter-specific paths (templates, output_dir)
        must be injected by the caller before constructing EDC(**args)."""
        d = asdict(self)
        d["output_dir"] = str(self.output_dir)
        return d
