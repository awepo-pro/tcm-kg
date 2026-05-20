#!/usr/bin/env python3
"""
Export the TCM Neo4j knowledge graph to a JSON dump file.

The output is written to dump/ by default and can be re-imported with
loader3.ChineseKnowledgeGraphLoader.import_from_json().

Usage:
    python export_tcm.py [options]

Options:
    --uri       Neo4j bolt URI  (default: bolt://localhost:7687)
    --user      Neo4j username  (default: neo4j)
    --password  Neo4j password  (default: 12345678)
    --db        Target database (default: neo4j)
    --output    Output file path (default: dump/tcm_export_<YYYYMMDD_HHMMSS>.json)
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from loader3 import ChineseKnowledgeGraphLoader


def parse_args():
    parser = argparse.ArgumentParser(
        description="Export TCM Neo4j knowledge graph to JSON"
    )
    parser.add_argument("--uri", default="bolt://localhost:7687",
                        help="Neo4j bolt URI (default: bolt://localhost:7687)")
    parser.add_argument("--user", default="neo4j",
                        help="Neo4j username (default: neo4j)")
    parser.add_argument("--password", default="12345678",
                        help="Neo4j password (default: 12345678)")
    parser.add_argument("--db", default="neo4j",
                        help="Target database name (default: neo4j)")
    parser.add_argument("--output", default=None,
                        help="Output file path (default: dump/tcm_export_<timestamp>.json)")
    return parser.parse_args()


def main():
    args = parse_args()

    dump_dir = Path(__file__).parent / "dump"
    dump_dir.mkdir(exist_ok=True)

    if args.output:
        output_path = Path(args.output)
    else:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = dump_dir / f"tcm_export_{ts}.json"

    print(f"Connecting to Neo4j at {args.uri} (database: {args.db})")
    loader = ChineseKnowledgeGraphLoader(args.uri, args.user, args.password, args.db)

    try:
        loader.export_to_json(str(output_path))
        print(f"Export written to: {output_path}")
    finally:
        loader.close()


if __name__ == "__main__":
    main()
