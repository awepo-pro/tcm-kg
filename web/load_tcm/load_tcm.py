import sys
from pathlib import Path

# Allow running as a standalone script (not inside a package)
sys.path.insert(0, str(Path(__file__).parent))
from loader3 import ChineseKnowledgeGraphLoader

dump_folder = Path('./load_tcm/dump')  # ← updated path

loader = ChineseKnowledgeGraphLoader(
    "bolt://database:7687",
    "neo4j",
    "12345678",
    db_name="neo4j"  # always the default DB
)

# Skip if database already has data
count = loader.execute_query("MATCH (n) RETURN count(n) AS count")[0]["count"]
if count != 0:
    print(f"Database neo4j already has {count} nodes, Now start over again")

for dump_path in dump_folder.iterdir():
    db_name = dump_path.stem

    print(f'importing {dump_path}')
    loader.import_from_json(dump_path)


count = loader.execute_query("MATCH (n) RETURN count(n) AS count")[0]["count"]
print(count)
