import shutil
from edc.edc_framework import EDC
import os
import logging
from pathlib import Path
import asyncio
import json
import sys
import edc.utils.input_preprocess as input_preprocess
from logging_manager import LoggingManager


os.environ["TOKENIZERS_PARALLELISM"] = "false"

# Module-level logger — properly bound after lm is set up in __main__
logger = logging.getLogger(__name__)

# Shared LoggingManager instance; set in __main__ before any work begins
lm: LoggingManager | None = None


def setup_logging() -> LoggingManager:
    """Initialise LoggingManager and register component-specific loggers."""
    manager = LoggingManager()

    manager.add_logger(
        "run.init",
        level="DEBUG",
        handlers=["console", "file"],
        propagate=False,
    )
    manager.add_logger(
        "run.processor",
        level="DEBUG",
        handlers=["console", "file"],
        propagate=False,
    )
    return manager


def read_text(file_path: str | Path) -> list:
    data = []
    with open(file_path, "r", encoding="utf-8") as f:
        for line in f:
            try:
                data.append(json.loads(line))
            except Exception as e:
                logger.error(f"json.loads() failed on {file_path}: {e}")
                sys.exit(1)
    return data


async def process_file(
    base_args: dict,
    chapter_name: str,
    chapter_template_dir: Path,
    chapter_output_dir: Path,
    input_data: list,
) -> tuple[str, object]:
    """Create a chapter-scoped EDC instance and run extraction."""
    proc_logger = lm.get_logger("run.processor") if lm else logger

    # Inject per-chapter paths — each chapter has its own templates and output dir
    chapter_args = {
        **base_args,
        "output_dir": str(chapter_output_dir),
        "noie_entity_template_file_path": str(chapter_template_dir / "boie_entity_template.txt"),
        "noie_semantic_template_file_path": str(chapter_template_dir / "boie_semantic_template.txt"),
        "oie_template": str(chapter_template_dir / "boie_template.txt"),
    }

    proc_logger.info(f"[{chapter_name}] starting extraction — {len(input_data)} entries")
    edc = EDC(**chapter_args)
    result = await edc.extract_kg(input_data)
    proc_logger.info(f"[{chapter_name}] extraction complete")
    return chapter_name, result


async def main(base_args: dict, *, input_chapters_data: dict):
    logger.info(f"Processing {len(input_chapters_data)} chapter(s) concurrently")

    from configuration import config as _config

    tasks = [
        process_file(
            base_args,
            chapter_name,
            _config.chapter_template_dir(chapter_name),
            _config.chapter_output_dir(chapter_name),
            input_data,
        )
        for chapter_name, input_data in input_chapters_data.items()
    ]

    results = await asyncio.gather(*tasks, return_exceptions=True)

    for entry in results:
        if isinstance(entry, BaseException):
            logger.error(f"A chapter task raised an exception: {entry}")
        else:
            chapter_name, _ = entry
            logger.info(f"[{chapter_name}] done")

    return {
        chapter_name: result
        for chapter_name, result in results
        if not isinstance(result, BaseException)
    }


def init() -> tuple[dict, dict[str, list]]:
    init_logger = lm.get_logger("run.init") if lm else logger

    from configuration import config as _config
    base_args = _config.to_dict()

    input_dir = _config.input_dir
    output_dir = _config.output_dir

    init_logger.info(f"Input folder : {input_dir}")
    init_logger.info(f"Output folder: {output_dir}")

    # Each chapter is a subdirectory; find all that contain a .jsonl file
    chapter_dirs = sorted(d for d in input_dir.iterdir() if d.is_dir())
    if not chapter_dirs:
        init_logger.error(f"No chapter subdirectories found in {input_dir}")
        raise FileNotFoundError(f"No chapter subdirectories found in {input_dir}")

    init_logger.info(f"Found {len(chapter_dirs)} chapter(s): {[d.name for d in chapter_dirs]}")

    input_chapters_data: dict[str, list] = {}
    for chapter_dir in chapter_dirs:
        jsonl_files = list(chapter_dir.glob("*.jsonl"))
        if not jsonl_files:
            init_logger.warning(f"  [{chapter_dir.name}] no .jsonl file found — skipping")
            continue
        if len(jsonl_files) > 1:
            init_logger.warning(f"  [{chapter_dir.name}] multiple .jsonl files found — using first: {jsonl_files[0].name}")
        file_path = jsonl_files[0]
        init_logger.info(f"  [{chapter_dir.name}] reading {file_path.name}")
        input_text = read_text(file_path)
        input_data = input_preprocess.extract_content_v2(input_text)
        init_logger.info(f"  [{chapter_dir.name}] {len(input_data)} entries after preprocessing")
        input_chapters_data[chapter_dir.name] = input_data

    if not input_chapters_data:
        raise FileNotFoundError(f"No readable chapters found under {input_dir}")

    # Debug dump
    os.makedirs("log", exist_ok=True)
    with open("log/debug.log", "w") as f:
        json.dump(input_chapters_data, f, indent=2, ensure_ascii=False)
    init_logger.debug("Preprocessed input written to log/debug.log")

    # Backup existing output directory
    if output_dir.exists():
        init_logger.info("Output directory exists — backing up to archived/")
        backup_dir = output_dir.parent / "archived" / output_dir.name
        backup_dir.mkdir(parents=True, exist_ok=True)
        version = max(
            (int(p.name[1:]) for p in backup_dir.iterdir() if p.name.startswith("v")),
            default=0,
        ) + 1
        backup_version_dir = backup_dir / f"v{version}"
        backup_version_dir.mkdir(parents=True, exist_ok=True)
        for item in output_dir.iterdir():
            shutil.move(item, backup_version_dir / item.name)
        init_logger.info(f"Backup created at {backup_version_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)

    with open(output_dir / "metadata.json", "w") as f:
        json.dump({"Setting": base_args}, f, indent=2)
    init_logger.info("metadata.json written")

    return base_args, input_chapters_data


if __name__ == "__main__":
    lm = setup_logging()
    logger = lm.get_logger(__name__)

    base_args, input_chapters_data = init()

    logger.info("Starting async KG extraction")
    asyncio.run(main(base_args, input_chapters_data=input_chapters_data))
    logger.info("All chapters processed — done")
    print("finished building KG!")
