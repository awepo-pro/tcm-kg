from neo4j import GraphDatabase
import pandas as pd
import json

class ChineseKnowledgeGraphAnalyzer:
    def __init__(self, uri, user, password, database=''):
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.database = database
        
    def close(self):
        self.driver.close()
        
    def execute_query(self, query, parameters=None):
        """Execute a Cypher query"""
        with self.driver.session(database=self.database) as session:
            result = session.run(query, parameters)
            return [record for record in result]
    
    def find_entity_by_keyword(self, keyword) -> list[dict[str, str]]:
        """Find entities containing a specific keyword"""
        query = """
        MATCH (e:Entity)
        WHERE e.name CONTAINS $keyword
        RETURN e.name as entity, e.dataset as dataset, e.semantic_type as type
        ORDER BY e.name
        """
        
        result = self.execute_query(query, {'keyword': keyword})

        return [dict(field.items()) for field in result]
    
    def get_entity_relationships(self, entity_name, direction='both'):
        """Get all relationships for a specific entity"""
        if direction == 'both':
            query = """
            MATCH (e:Entity {name: $name})
            OPTIONAL MATCH (e)-[r_out]->(target)
            OPTIONAL MATCH (source)-[r_in]->(e)
            RETURN 
                collect(DISTINCT {
                    direction: 'outgoing', 
                    relation: r_out.original_relation, 
                    entity: target.name
                }) + 
                collect(DISTINCT {
                    direction: 'incoming', 
                    relation: r_in.original_relation, 
                    entity: source.name
                }) as relationships
            """
        elif direction == 'outgoing':
            query = """
            MATCH (e:Entity {name: $name})-[r]->(target)
            RETURN collect({
                direction: 'outgoing', 
                relation: r.original_relation, 
                entity: target.name
            }) as relationships
            """
        else:  # incoming
            query = """
            MATCH (source)-[r]->(e:Entity {name: $name})
            RETURN collect({
                direction: 'incoming', 
                relation: r.original_relation, 
                entity: source.name
            }) as relationships
            """
        
        result = self.execute_query(query, {'name': entity_name})
        return result[0]['relationships'] if result else []
    
    # def find_path_between_entities(self, start_entity, end_entity, max_length=5):
    #     """Find path between two entities"""
    #     query = f"""
    #     MATCH (start:Entity {{name: $start}}), (end:Entity {{name: $end}})
    #     MATCH path = shortestPath((start)-[*1..{max_length}]-(end))
    #     WITH path, relationships(path) as rels, nodes(path) as nodes
    #     RETURN [n in nodes | n.name] as entities,
    #            [r in rels | r.original_relation] as relations,
    #            length(path) as path_length
    #     ORDER BY path_length
    #     LIMIT 5
    #     """
        
    #     result = self.execute_query(query, {'start': start_entity, 'end': end_entity})
    #     return result
    
    # def analyze_relation_types(self):
    #     """Analyze different types of relations in the graph"""
    #     query = """
    #     MATCH ()-[r]->()
    #     RETURN r.original_relation as relation_type, count(*) as frequency
    #     ORDER BY frequency DESC
    #     """
        
    #     result = self.execute_query(query)
    #     return result
    
    def find_entities_by_relation(self, relation_type, limit=20):
        """Find entities connected by a specific relation type"""
        query = """
        MATCH (s:Entity)-[r]->(o:Entity)
        WHERE r.original_relation = $relation
        RETURN s.name as subject, o.name as object
        ORDER BY s.name
        LIMIT $limit
        """
        
        result = self.execute_query(query, {'relation': relation_type, 'limit': limit})
        return result
    
    def get_entity_clusters_by_relation(self, relation_type):
        """Get clusters of entities connected by the same relation type"""
        query = """
        MATCH (s:Entity)-[r]->(o:Entity)
        WHERE r.original_relation = $relation
        WITH s.name as subject, collect(o.name) as objects
        RETURN subject, objects, size(objects) as object_count
        ORDER BY object_count DESC
        """
        
        result = self.execute_query(query, {'relation': relation_type})
        return result
    
    def find_similar_entities(self, entity_name, similarity_threshold=2):
        """Find entities similar to a given entity based on shared relations"""
        query = """
        MATCH (target:Entity {name: $name})-[r1]->(common)<-[r2]-(similar:Entity)
        WHERE target <> similar
        WITH similar, count(common) as shared_connections, 
             collect(DISTINCT common.name) as shared_entities
        WHERE shared_connections >= $threshold
        RETURN similar.name as similar_entity, 
               shared_connections, 
               shared_entities
        ORDER BY shared_connections DESC
        LIMIT 10
        """
        
        result = self.execute_query(query, {
            'name': entity_name, 
            'threshold': similarity_threshold
        })
        return result
    
    # def analyze_entity_importance(self):
    #     """Analyze entity importance based on connectivity"""
    #     query = """
    #     MATCH (e:Entity)
    #     WITH e, 
    #         COUNT { (e)-[]->() } AS outgoing_count,
    #         COUNT { ()-[]->(e) } AS incoming_count,
    #         COUNT { (e)--() } AS total_connections
    #     WHERE total_connections > 0
    #     RETURN e.name as entity,
    #         outgoing_count,
    #         incoming_count, 
    #         total_connections,
    #         round(toFloat(incoming_count) / total_connections, 2) as authority_score,
    #         round(toFloat(outgoing_count) / total_connections, 2) as hub_score
    #     ORDER BY total_connections DESC
    #     LIMIT 20
    #     """

        
    #     result = self.execute_query(query)
    #     return result
    
    # def get_knowledge_domain_summary(self):
    #     """Get a summary of knowledge domains in the graph"""
    #     query = """
    #     MATCH (e:Entity)
    #     WITH e.name as entity_name
    #     RETURN 
    #         count(*) as total_entities,
    #         collect(entity_name)[0..10] as sample_entities
    #     """
        
    #     entities_result = self.execute_query(query)
        
    #     relations_query = """
    #     MATCH ()-[r]->()
    #     WITH r.original_relation as relation
    #     RETURN 
    #         count(*) as total_relations,
    #         collect(DISTINCT relation) as unique_relations
    #     """
        
    #     relations_result = self.execute_query(relations_query)
        
    #     return {
    #         'entities': entities_result[0] if entities_result else {},
    #         'relations': relations_result[0] if relations_result else {}
    #     }
    
    def export_entity_report(self, entity_name, output_file=None):
        """Generate a comprehensive report for a specific entity"""
        # Get basic info
        relationships = self.get_entity_relationships(entity_name)
        
        # Find similar entities
        similar = self.find_similar_entities(entity_name)
        
        # Create report
        report = {
            'entity': entity_name,
            'total_relationships': len([r for r in relationships if r['entity']]),
            'outgoing_relationships': [
                f"{r['relation']} -> {r['entity']}" 
                for r in relationships 
                if r['direction'] == 'outgoing' and r['entity']
            ],
            'incoming_relationships': [
                f"{r['entity']} -> {r['relation']}" 
                for r in relationships 
                if r['direction'] == 'incoming' and r['entity']
            ],
            'similar_entities': [
                {
                    'entity': s['similar_entity'],
                    'shared_connections': s['shared_connections'],
                    'shared_entities': s['shared_entities']
                }
                for s in similar
            ]
        }
        
        if output_file:
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
            print(f"实体报告已保存到: {output_file}")
        
        return report
    
    def query_by_pattern(self, subject_pattern=None, relation_pattern=None, object_pattern=None):
        """Query the graph using patterns (supports partial matching)"""
        conditions = []
        params = {}
        
        if subject_pattern:
            conditions.append("s.name CONTAINS $subject_pattern")
            params['subject_pattern'] = subject_pattern
        
        if relation_pattern:
            conditions.append("r.original_relation CONTAINS $relation_pattern")
            params['relation_pattern'] = relation_pattern
        
        if object_pattern:
            conditions.append("o.name CONTAINS $object_pattern")
            params['object_pattern'] = object_pattern
        
        where_clause = " AND ".join(conditions) if conditions else "true"
        
        query = f"""
        MATCH (s:Entity)-[r]->(o:Entity)
        WHERE {where_clause}
        RETURN s.name as subject, r.original_relation as relation, o.name as object
        ORDER BY s.name, r.original_relation
        LIMIT 50
        """
        
        result = self.execute_query(query, params)
        return result
    
    # def generate_graph_summary(self):
    #     """Generate a comprehensive summary of the knowledge graph"""
    #     summary = {}
        
    #     # Basic statistics
    #     basic_stats = self.get_knowledge_domain_summary()
    #     summary['basic_statistics'] = basic_stats
        
    #     # Relation analysis
    #     relations = self.analyze_relation_types()
    #     summary['top_relations'] = relations[:10]
        
    #     # Important entities
    #     important_entities = self.analyze_entity_importance()
    #     summary['important_entities'] = important_entities[:10]
        
    #     return summary

# Example usage and analysis
if __name__ == "__main__":
    URI = "bolt://localhost:7687"
    USERNAME = "neo4j"
    PASSWORD = "12345678"
    
    analyzer = ChineseKnowledgeGraphAnalyzer(URI, USERNAME, PASSWORD)
    
    try:
        print("=== 中文知识图谱分析 ===")
        
        # Generate overall summary
        summary = analyzer.generate_graph_summary()
        
        print(f"\n总实体数: {summary['basic_statistics']['entities'].get('total_entities', 0)}")
        print(f"总关系数: {summary['basic_statistics']['relations'].get('total_relations', 0)}")
        
        print("\n主要关系类型:")
        for rel in summary['top_relations']:
            print(f"  {rel['relation_type']}: {rel['frequency']} 次")
        
        print("\n重要实体 (按连接度排序):")
        for entity in summary['important_entities']:
            print(f"  {entity['entity']}: {entity['total_connections']} 个连接")
        
        # Search for entities containing "澳門"
        print("\n=== 包含'澳門'的实体 ===")
        macao_entities = analyzer.find_entity_by_keyword('澳門')
        for entity in macao_entities[:10]:
            print(f"  {entity}")
        
        # Analyze "组成部分" relation
        print("\n=== '组成部分' 关系分析 ===")
        composition_relations = analyzer.find_entities_by_relation('组成部分')
        for rel in composition_relations[:10]:
            print(f"  {rel['subject']} 组成部分 {rel['object']}")
        
        # Find path between entities
        if len(macao_entities) >= 2:
            print(f"\n=== 实体间路径分析 ===")
            paths = analyzer.find_path_between_entities(macao_entities[0], '中国')
            for path in paths:
                entities_path = " -> ".join(path['entities'])
                relations_path = " -> ".join(path['relations'])
                print(f"路径长度: {path['path_length']}")
                print(f"实体路径: {entities_path}")
                print(f"关系路径: {relations_path}")
                print()
        
        # Generate detailed report for a specific entity
        if macao_entities:
            target_entity = macao_entities[0]
            print(f"\n=== '{target_entity}' 详细报告 ===")
            report = analyzer.export_entity_report(target_entity, f"{target_entity}_report.json")
            
            print(f"总关系数: {report['total_relationships']}")
            print("\n出度关系:")
            for rel in report['outgoing_relationships'][:5]:
                print(f"  {rel}")
            
            print("\n入度关系:")
            for rel in report['incoming_relationships'][:5]:
                print(f"  {rel}")
        
        # Pattern query example
        print("\n=== 模式查询示例 ===")
        pattern_results = analyzer.query_by_pattern(relation_pattern='位于')
        print("包含'位于'关系的三元组:")
        for result in pattern_results[:10]:
            print(f"  {result['subject']} {result['relation']} {result['object']}")
        
    except Exception as e:
        print(f"分析错误: {e}")
        import traceback
        traceback.print_exc()
    finally:
        analyzer.close()
