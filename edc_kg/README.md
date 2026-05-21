# TCM Knowledge Graph Construction Pipeline

A pipeline for building Traditional Chinese Medicine (TCM) knowledge graphs from textbook content, using LLM-based extraction and Neo4j storage.

## Pipeline

```mermaid
graph LR
    A[gen_prmopt.py] --> B[configuration.py]
    B --> C[run.py]
    C --> D[build_neo4j.py]
```

### Step 0 — Generate Prompts (`gen_prmopt.py`)

Generates LLM prompt templates for the three extraction stages — entity extraction, semantic type (FET) classification, and triplet (OIE) extraction. Reads raw markdown files from `datasets/<dataset>`, queries an LLM to produce domain-specific extraction prompts, and writes them to `prompt/TCM/<chapter>/`.

This step is needed once per new dataset. Pre-generated prompts are committed and reused.

### Step 1 — Configure (`configuration.py`)

Sets dataset name, LLM models for each extraction stage, file paths for few-shot examples and prompt templates. Edit this file to switch datasets or models.

### Step 2 — Extract KG (`run.py`)

Reads chapter-split JSONL input from `datasets/<dataset>/<chapter>/*.jsonl`, runs the EDC (Extract-Decide-Consolidate) framework across all chapters concurrently, and writes extracted entities, semantic types, and triplets to `output/<dataset>/chapter_<N>/`.

### Step 3 — Load into Neo4j (`build_neo4j.py`)

Loads all chapter output folders into a Neo4j database using `ChineseKnowledgeGraphLoader`.

## Quick Start

```bash
# Install uv (if not already)
# https://docs.astral.sh/uv/getting-started/installation/

# Setup environment
uv venv .venv
source .venv/bin/activate
uv sync

# Set your API key
echo 'DEEPSEEK_API_KEY="sk-..."' > .env
```

## CLI Usage

All pipeline steps are controlled through `main.py`:

```bash
# List available datasets
uv run main.py --list-datasets

# List chapters in the default dataset
uv run main.py --list-chapters

# Show current configuration
uv run main.py --show-config

# Generate prompt templates (for a new dataset)
uv run main.py --gen-prompt

# Run KG extraction
uv run main.py --extract

# Run extraction on a specific dataset and chapters
uv run main.py --extract --dataset "04中医基础理论" --chapters "chapter 1,chapter 2"

# Load results into Neo4j
uv run main.py --load-neo4j

# Load into a specific Neo4j database, clearing existing data first
uv run main.py --load-neo4j --neo4j-db mydb --neo4j-uri neo4j://localhost:7687 --clear-neo4j

# Run the full pipeline
uv run main.py --all
```

## CLI Reference

| Flag | Description |
|---|---|
| `--gen-prompt` | Generate LLM prompt templates from markdown dataset files |
| `--extract` | Run KG extraction on JSONL chapter input |
| `--load-neo4j` | Load extracted KG output into Neo4j |
| `--all` | Run full pipeline: gen-prompt → extract → load-neo4j |
| `--list-datasets` | List available datasets |
| `--list-chapters [DATASET]` | List chapters in a dataset |
| `--show-config` | Show current pipeline configuration |
| `--dataset DATASET` | Override dataset name |
| `--chapters CHAPTERS` | Comma-separated chapter filter |
| `--neo4j-uri URI` | Neo4j URI (default: neo4j://localhost:7687) |
| `--neo4j-user USER` | Neo4j user (default: neo4j) |
| `--neo4j-password PASSWORD` | Neo4j password (default: 12345678) |
| `--neo4j-db DB` | Neo4j database name |
| `--clear-neo4j` | Clear Neo4j database before loading |

## Project Structure

| Path | Purpose |
|---|---|
| `main.py` | CLI entry point for the entire pipeline |
| `gen_prmopt.py` | Prompt template generation |
| `configuration.py` | EDC framework configuration |
| `run.py` | KG extraction logic |
| `build_neo4j.py` | Neo4j loader script |
| `dataloader.py` | Text batching utility |
| `logging_manager.py` | Logging setup |
| `datasets/` | Raw textbook JSONL input |
| `prompt/` | Generated LLM prompt templates |
| `output/` | Extracted KG output per chapter |
| `edc/` | EDC framework core |
| `neo4j_database/` | Neo4j loader/analyzer modules |
| `schemas/` | KG schema definitions |
