from neo4j_database.loader2 import ChineseKnowledgeGraphLoader
# # from neo4j_database.analyzer import ChineseKnowledgeGraphAnalyzer

# # Connect to Neo4j
db_name = 'tcmteachbook9'
loader = ChineseKnowledgeGraphLoader("neo4j://localhost:7687", "neo4j", "12345678", db_name=db_name)


for i in range(1, 10):
    stats = loader.load_from_folder(
        f'output/方剂学 中医药出版社 十版 大学教材/chapter_{i}',
        clear_existing=False,
    )

    print(stats)

# loader.export_to_json(f'./dump/{db_name}.json')

# loader.import_from_json(f'./dump/{db_name}.json')
