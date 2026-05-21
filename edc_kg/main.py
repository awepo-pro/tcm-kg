"""CLI entry point for the TCM KG construction pipeline.

Usage:
    uv run main.py --all
    uv run main.py --extract
    uv run main.py --extract --dataset "04中医基础理论" --chapters "chapter 1,chapter 2"
    uv run main.py --load-neo4j --neo4j-db mydb --chapters chapter_1,chapter_2
    uv run main.py --gen-prompt
    uv run main.py --list-datasets
    uv run main.py --list-chapters
"""

import argparse
import asyncio
import sys
from pathlib import Path
from logging_manager import LoggingManager


# ── helpers ─────────────────────────────────────────────────────────────


def _make_manager() -> LoggingManager:
    manager = LoggingManager()
    manager.add_logger("main", level="DEBUG", handlers=["console", "file"], propagate=False)
    return manager


def _override_dataset(dataset: str | None) -> None:
    """Override configuration.dataset in-place when --dataset is passed."""
    if not dataset:
        return
    from configuration import config as _config
    _config.dataset = dataset
    from edc.config import EDCConfig
    # Re-run post_init validation since dataset changed
    EDCConfig.__post_init__(_config)


# ── info commands ───────────────────────────────────────────────────────


def list_datasets():
    datasets_dir = Path("datasets")
    if not datasets_dir.exists():
        print("No datasets/ directory found.")
        return
    for d in sorted(datasets_dir.iterdir()):
        if d.is_dir():
            jsonl_count = len(list(d.rglob("*.jsonl")))
            md_count = len(list(d.rglob("*.md")))
            print(f"  {d.name}  ({jsonl_count} jsonl, {md_count} md files)")


def list_chapters(dataset: str):
    dataset_path = Path("datasets") / dataset
    if not dataset_path.exists():
        print(f"Dataset '{dataset}' not found.")
        return
    for d in sorted(dataset_path.iterdir()):
        if d.is_dir():
            files = [f.name for f in d.iterdir()]
            print(f"  {d.name}/  {files}")
        elif d.suffix in (".jsonl", ".md"):
            print(f"  {d.name}")


def show_config():
    from configuration import config
    for k, v in config.to_dict().items():
        print(f"  {k}: {v}")


# ── pipeline commands ───────────────────────────────────────────────────


def cmd_gen_prompt(_args):
    from gen_prmopt import main as gen_main
    print("Generating prompt templates...")
    asyncio.run(gen_main())
    print("Done.")


def cmd_extract(args):
    import run as run_mod

    lm = _make_manager()
    run_mod.lm = lm  # run.py's module-level lm must be set before init()

    logger = lm.get_logger("main")
    logger.info("Starting KG extraction...")

    _override_dataset(args.dataset)

    base_args, input_chapters_data = run_mod.init()

    if args.chapters:
        selected = set(args.chapters.split(","))
        input_chapters_data = {
            k: v for k, v in input_chapters_data.items() if k in selected
        }
        logger.info(f"Filtered to {len(input_chapters_data)} chapter(s): {list(input_chapters_data.keys())}")

    if not input_chapters_data:
        logger.error("No chapters to process after filtering.")
        sys.exit(1)

    results = asyncio.run(run_mod.main(base_args, input_chapters_data=input_chapters_data))
    logger.info(f"Extraction complete — {len(results)} chapter(s) processed.")
    print("finished building KG!")


def cmd_load_neo4j(args):
    from neo4j_database.loader2 import ChineseKnowledgeGraphLoader
    from configuration import config as _config

    _override_dataset(args.dataset)

    uri = args.neo4j_uri or "neo4j://localhost:7687"
    user = args.neo4j_user or "neo4j"
    password = args.neo4j_password or "12345678"
    db_name = args.neo4j_db or "tcmknowledgegraph"

    loader = ChineseKnowledgeGraphLoader(uri, user, password, db_name=db_name)

    if args.clear_neo4j:
        print("Clearing existing database...")
        loader.clear_database()

    output_base = _config.output_dir
    if args.chapters:
        chapter_ids = args.chapters.split(",")
    else:
        chapter_ids = sorted(
            d.name for d in output_base.iterdir() if d.is_dir()
        )

    for ch in chapter_ids:
        folder = output_base / ch
        if not folder.exists():
            print(f"  Skipping {ch} (not found)")
            continue
        print(f"  Loading {ch}...")
        stats = loader.load_from_folder(str(folder), clear_existing=False)
        print(f"  {stats}")

    print("Done loading into Neo4j.")


def cmd_all(args):
    print("=== Step 1: Generate Prompts ===")
    cmd_gen_prompt(args)

    print("\n=== Step 2: KG Extraction ===")
    cmd_extract(args)

    print("\n=== Step 3: Load into Neo4j ===")
    cmd_load_neo4j(args)

    print("\nAll done.")


# ── CLI parser ──────────────────────────────────────────────────────────


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="TCM Knowledge Graph Construction Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    # Mutually exclusive action group
    action = parser.add_argument_group("actions (pick one)")
    action.add_argument("--gen-prompt", action="store_true", help="Generate LLM prompt templates from markdown dataset files")
    action.add_argument("--extract", action="store_true", help="Run KG extraction on JSONL chapter input")
    action.add_argument("--load-neo4j", action="store_true", help="Load extracted KG output into Neo4j")
    action.add_argument("--all", action="store_true", help="Run full pipeline: gen-prompt → extract → load-neo4j")
    action.add_argument("--list-datasets", action="store_true", help="List available datasets")
    action.add_argument("--list-chapters", type=str, nargs="?", const="", metavar="DATASET", help="List chapters in a dataset")
    action.add_argument("--show-config", action="store_true", help="Show current pipeline configuration")

    # Options
    parser.add_argument("--dataset", help="Override dataset name (default: from configuration.py)")
    parser.add_argument("--chapters", help="Chapter filter, comma-separated (e.g. 'chapter_1,chapter_2')")
    parser.add_argument("--neo4j-uri", help="Neo4j URI (default: neo4j://localhost:7687)")
    parser.add_argument("--neo4j-user", help="Neo4j user (default: neo4j)")
    parser.add_argument("--neo4j-password", help="Neo4j password (default: 12345678)")
    parser.add_argument("--neo4j-db", help="Neo4j database name")
    parser.add_argument("--clear-neo4j", action="store_true", help="Clear Neo4j database before loading")

    return parser.parse_args(argv)


def main():
    args = parse_args()

    if args.list_datasets:
        list_datasets()
        return

    if args.list_chapters is not None:
        from configuration import config
        dataset = args.list_chapters if args.list_chapters else config.dataset
        list_chapters(dataset)
        return

    if args.show_config:
        show_config()
        return

    if args.gen_prompt:
        cmd_gen_prompt(args)
    elif args.extract:
        cmd_extract(args)
    elif args.load_neo4j:
        cmd_load_neo4j(args)
    elif args.all:
        cmd_all(args)
    else:
        print("No action specified. Use --help for usage.")
        sys.exit(1)


if __name__ == "__main__":
    main()
