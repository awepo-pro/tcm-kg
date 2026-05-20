from neo4j import GraphDatabase
import json
import ast
import re
from tqdm import tqdm
import atexit


class ChineseKnowledgeGraphLoader:
    def __init__(self, uri, user, password, db_name):
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.db_name = db_name

        atexit.register(self.close)
        self.ensure_database_exists()

    def ensure_database_exists(self):
        """
        Create the target database if it does not already exist.
        This is required when running Neo4j in Docker, which does not
        auto-create databases the way Neo4j Desktop does.
        Must be run against the 'system' database.
        """
        with self.driver.session(database="system") as session:
            existing = session.run(
                "SHOW DATABASES YIELD name WHERE name = $name RETURN name",
                {"name": self.db_name}
            ).data()

            if not existing:
                print(f"Database '{self.db_name}' not found. Creating it...")
                session.run(f"CREATE DATABASE `{self.db_name}` IF NOT EXISTS")
                print(f"Database '{self.db_name}' created successfully.")

                # Wait until the database comes online
                import time
                for attempt in range(30):
                    status = session.run(
                        "SHOW DATABASES YIELD name, currentStatus "
                        "WHERE name = $name RETURN currentStatus",
                        {"name": self.db_name}
                    ).data()
                    if status and status[0].get("currentStatus") == "online":
                        print(f"Database '{self.db_name}' is online.")
                        break
                    time.sleep(1)
                else:
                    raise RuntimeError(
                        f"Database '{self.db_name}' did not come online within 30 seconds."
                    )
            else:
                print(f"Database '{self.db_name}' exists.")

    def close(self):
        self.driver.close()
        
    def execute_query(self, query, parameters=None):
        """Execute a Cypher query"""
        with self.driver.session(database=self.db_name) as session:
            result = session.run(query, parameters)
            return [record for record in result]
    
    def clear_database(self):
        """Clear all nodes and relationships"""
        query = "MATCH (n) DETACH DELETE n"
        self.execute_query(query)
        print("数据库已清空!")
    
    def create_constraints(self):
        """Create unique constraints for better performance"""
        constraints = [
            "CREATE CONSTRAINT entity_name IF NOT EXISTS FOR (e:Entity) REQUIRE e.name IS UNIQUE"
        ]
        
        for constraint in constraints:
            try:
                self.execute_query(constraint)
                print("创建约束成功")
            except Exception as e:
                print(f"约束已存在或出错: {e}")
    
    def normalize_relation_name(self, relation):
        """Normalize relation name for Neo4j (remove spaces, special chars)"""
        normalized = re.sub(r'[^\w]', '_', relation)
        normalized = re.sub(r'_+', '_', normalized)
        normalized = normalized.strip('_')
        if normalized and not normalized[0].isalpha():
            normalized = 'REL_' + normalized
        return normalized or 'RELATED_TO'

    def _build_label_string(self, labels: list) -> str:
        """Convert a label list to a Cypher colon-joined string for f-string insertion.

        E.g. ["Entity", "Disease"] -> "Entity:Disease".
        Always ensures "Entity" appears first; falls back to "Entity" if empty/None.
        """
        if not labels:
            return "Entity"
        seen = ["Entity"] if "Entity" in labels else []
        for lbl in labels:
            if lbl != "Entity" and lbl not in seen:
                seen.append(lbl)
        return ":".join(seen) if seen else "Entity"
    
    def count_unique_list(self, all_triples: list):
        return len(set(tuple(triplet) for triplet in all_triples))
    
    def load_triples_from_file(self, file_path):
        """Load knowledge triples from file"""
        all_triples = []
        
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read().strip()
            lines = content.split('\n')
            for line_num, line in enumerate(lines, 1):
                if line.strip():
                    try:
                        triples_list = ast.literal_eval(line.strip())
                        all_triples.extend(triples_list)
                        print(f"第{line_num}行: 加载了{len(triples_list)}个三元组")
                    except Exception as e:
                        print(f"第{line_num}行解析错误: {e}")
                        print(f"内容: {line[:100]}...")
        
        print(f"\n总共加载了 {len(all_triples)} 个三元组")
        print(f'no of unique triplets: {self.count_unique_list(all_triples)}')
        return all_triples
    
    def create_entity_node(self, entity_name, semantic_type=None, labels=None):
        """
        Create or merge an entity node with semantic_type and optional labels.

        Args:
            entity_name: Name of the entity
            semantic_type: Semantic type of the entity (None if not specified)
            labels: List of Neo4j labels to apply (defaults to ["Entity"])
        """
        label_str = self._build_label_string(labels or ["Entity"])
        query = f"""
        MERGE (e:Entity {{name: $name}})
        ON CREATE SET e.created = datetime(), e.semantic_type = $semantic_type
        ON MATCH SET e.semantic_type = CASE
            WHEN $semantic_type IS NOT NULL THEN $semantic_type
            ELSE e.semantic_type
        END
        WITH e
        SET e:{label_str}
        RETURN e
        """

        result = self.execute_query(query, {
            'name': entity_name,
            'semantic_type': semantic_type
        })
        return result
    
    def create_relationship_from_triple(self, subject, relation, obj, 
                                       subject_semantic_type=None, 
                                       obj_semantic_type=None,
                                       dataset=None):
        """
        Create a relationship from a knowledge triple with semantic types and dataset
        
        Args:
            subject: Subject entity name
            relation: Relation name
            obj: Object entity name
            subject_semantic_type: Semantic type for subject (None if not specified)
            obj_semantic_type: Semantic type for object (None if not specified)
            dataset: Dataset identifier for the relationship (part of private key)
        """
        normalized_relation = self.normalize_relation_name(relation)
        
        # Create/merge nodes with semantic types
        self.create_entity_node(subject, subject_semantic_type)
        self.create_entity_node(obj, obj_semantic_type)
        
        # Include dataset in the MERGE clause only if it's not null
        # Neo4j doesn't allow null values in MERGE property patterns
        if dataset is not None:
            query = f"""
            MATCH (s {{name: $subject}}), (o {{name: $object}})
            MERGE (s)-[r:{normalized_relation} {{dataset: $dataset}}]->(o)
            ON CREATE SET r.original_relation = $original_relation, r.created = datetime()
            RETURN r
            """
        else:
            query = f"""
            MATCH (s {{name: $subject}}), (o {{name: $object}})
            MERGE (s)-[r:{normalized_relation}]->(o)
            ON CREATE SET r.original_relation = $original_relation, r.created = datetime()
            ON MATCH SET r.dataset = NULL
            RETURN r
            """
        
        parameters = {
            'subject': subject,
            'object': obj,
            'original_relation': relation,
            'dataset': dataset
        }
        
        try:
            result = self.execute_query(query, parameters)
            return result
        except Exception as e:
            print(f"创建关系失败: {subject} -{relation}-> {obj} (dataset: {dataset})")
            print(f"错误: {e}")
            return None
        
    def _is_valid_triplet(self, triple):
        if len(triple) != 3:
            print(f"跳过无效三元组: {triple}")
            return False
        
        subject, relation, obj = triple
        
        if not all([subject, relation, obj]):
            print(f"跳过空值三元组: {triple}")
            return False
        
        return True

    def insert_triple(self, subject, relation, obj, 
                     subject_semantic_type=None, obj_semantic_type=None, dataset=None):
        """
        Insert a single triple into the existing knowledge graph
        
        Args:
            subject: The subject entity
            relation: The relationship/predicate
            obj: The object entity
            subject_semantic_type: Semantic type for subject
            obj_semantic_type: Semantic type for object
            dataset: Dataset identifier for the relationship
            
        Returns:
            bool: True if successful, False otherwise
        """
        if not self._is_valid_triplet([subject, relation, obj]):
            return False
        
        result = self.create_relationship_from_triple(
            subject, relation, obj, 
            subject_semantic_type, obj_semantic_type, dataset
        )
        if result is not None:
            print(f"成功插入: {subject} -{relation}-> {obj} (dataset: {dataset})")
            return True
        else:
            print(f"插入失败: {subject} -{relation}-> {obj} (dataset: {dataset})")
            return False
    
    def insert_triples(self, triples, dataset=None):
        """
        Insert multiple triples into the existing knowledge graph
        
        Args:
            triples: List of triples, where each triple is [subject, relation, object]
            dataset: Optional dataset identifier to apply to all relationships
            
        Returns:
            dict: Statistics about the insertion (success_count, error_count)
        """
        print(f"开始插入 {len(triples)} 个三元组...")
        
        success_count = 0
        error_count = 0
        
        for triple in tqdm(triples, desc="插入三元组", unit="个"):
            if not self._is_valid_triplet(triple):
                error_count += 1
                continue
            
            subject, relation, obj = triple
            result = self.create_relationship_from_triple(
                subject, relation, obj, dataset=dataset
            )
            
            if result is not None:
                success_count += 1
            else:
                error_count += 1
        
        print(f"\n插入完成!")
        print(f"成功: {success_count} 个三元组")
        print(f"失败: {error_count} 个三元组")
        
        return {
            'success_count': success_count,
            'error_count': error_count,
            'total': len(triples)
        }
    
    def insert_from_file(self, file_path, dataset=None):
        """Insert triples from a file into the existing knowledge graph
        
        Args:
            file_path: Path to the file containing triples
            dataset: Optional dataset identifier to apply to all relationships
        """
        print(f"从文件插入三元组: {file_path}")
        
        triples = self.load_triples_from_file(file_path)
        
        if not triples:
            print("没有找到有效的三元组数据")
            return {'success_count': 0, 'error_count': 0, 'total': 0}
        
        return self.insert_triples(triples, dataset=dataset)
    
    def insert_from_json(self, json_data, default_dataset=None):
        """Insert triples from JSON data
        
        Args:
            json_data: JSON data as string or dict
            default_dataset: Default dataset identifier if not specified in relationships
        """
        try:
            if isinstance(json_data, str):
                data = json.loads(json_data)
            else:
                data = json_data
            
            # Handle relationships with dataset info
            if isinstance(data, dict) and 'relationships' in data:
                success_count = 0
                error_count = 0
                total = len(data['relationships'])
                
                print(f"从JSON数据中解析出 {total} 个关系")
                
                for rel in tqdm(data['relationships'], desc="插入关系", unit="个"):
                    subject = rel.get('subject')
                    relation = rel.get('relation')
                    obj = rel.get('object')
                    dataset = rel.get('dataset', default_dataset)
                    
                    if subject and relation and obj:
                        result = self.create_relationship_from_triple(
                            subject, relation, obj, dataset=dataset
                        )
                        if result is not None:
                            success_count += 1
                        else:
                            error_count += 1
                    else:
                        error_count += 1
                
                return {
                    'success_count': success_count,
                    'error_count': error_count,
                    'total': total
                }
            
            # Fall back to simple triples format
            triples = []
            if isinstance(data, list):
                triples = data
            elif isinstance(data, dict) and 'triples' in data:
                triples = data['triples']
            
            print(f"从JSON数据中解析出 {len(triples)} 个三元组")
            return self.insert_triples(triples, dataset=default_dataset)
            
        except Exception as e:
            print(f"JSON解析错误: {e}")
            return {'success_count': 0, 'error_count': 0, 'total': 0}
    
    def load_knowledge_graph(self, file_path, dataset=None):
        """Load complete knowledge graph from triples file
        
        Args:
            file_path: Path to the file containing triples
            dataset: Optional dataset identifier to apply to all relationships
        """
        print("开始加载知识图谱...")
        
        triples = self.load_triples_from_file(file_path)
        
        if not triples:
            print("没有找到有效的三元组数据")
            return
        
        self.create_constraints()
        
        success_count = 0
        error_count = 0
        
        for triple in tqdm(triples, desc="加载三元组", unit="个"):
            if not self._is_valid_triplet(triple):
                error_count += 1
                continue
            
            subject, relation, obj = triple
            result = self.create_relationship_from_triple(
                subject, relation, obj, dataset=dataset
            )
            
            if result is not None:
                success_count += 1
            else:
                error_count += 1
        
        print(f"\n知识图谱加载完成!")
        print(f"成功: {success_count} 个三元组")
        print(f"失败: {error_count} 个三元组")
    
    def get_graph_statistics(self):
        """Get statistics about the loaded graph"""
        queries = {
            'total_entities': "MATCH (e) RETURN count(e) as count",
            'total_relationships': "MATCH ()-[r]->() RETURN count(r) as count",
            'unique_relations': """
                MATCH ()-[r]->()
                RETURN r.original_relation as relation, count(*) as frequency
                ORDER BY frequency DESC
            """,
            'most_connected_entities': """
                MATCH (e)
                OPTIONAL MATCH (e)-[r]-()
                WITH e, count(r) as connections
                WHERE connections > 0
                RETURN e.name as entity, connections
                ORDER BY connections DESC
                LIMIT 10
            """
        }
        
        stats = {}
        for stat_name, query in queries.items():
            try:
                result = self.execute_query(query)
                if stat_name in ['total_entities', 'total_relationships']:
                    stats[stat_name] = result[0]['count'] if result else 0
                else:
                    stats[stat_name] = result
            except Exception as e:
                print(f"统计查询错误 {stat_name}: {e}")
                stats[stat_name] = []
        
        return stats
    
    def search_entity(self, entity_name):
        """Search for an entity and its relationships"""
        query = """
        MATCH (e {name: $name})
        OPTIONAL MATCH (e)-[r_out]->(target)
        OPTIONAL MATCH (source)-[r_in]->(e)
        RETURN e,
               collect(DISTINCT {relation: r_out.original_relation, target: target.name}) as outgoing,
               collect(DISTINCT {relation: r_in.original_relation, source: source.name}) as incoming
        """
        
        result = self.execute_query(query, {'name': entity_name})
        return result
    
    def find_related_entities(self, entity_name, max_hops=2):
        """Find entities related to a given entity within max_hops"""
        query = f"""
        MATCH path = (start {{name: $name}})-[*1..{max_hops}]-(related)
        WHERE related <> start
        WITH related, min(length(path)) as distance
        RETURN related.name as entity, distance
        ORDER BY distance, related.name
        LIMIT 20
        """
        
        result = self.execute_query(query, {'name': entity_name})
        return result
    
    def load_from_folder(self, folder_path, clear_existing=False, target_db=None):
        """Load knowledge graph from a folder containing metadata.json and iter0/result_at_each_stage.json"""
        import os
        
        original_db = self.db_name
        if target_db:
            self.db_name = target_db
            print(f"切换到目标数据库: {target_db}")
        
        print(f"开始从文件夹加载: {folder_path}")
        print(f"目标数据库: {self.db_name}")
        
        try:
            if clear_existing:
                print("清空现有数据...")
                self.clear_database()
            
            self.create_constraints()
            
            metadata_path = os.path.join(folder_path, 'metadata.json')
            if not os.path.exists(metadata_path):
                print(f"错误: 找不到 metadata.json 文件: {metadata_path}")
                return None
            
            with open(metadata_path, 'r', encoding='utf-8') as f:
                metadata = json.load(f)
            
            dataset_name = metadata.get('Setting', {}).get('dataset', 'unknown')
            print(f"数据集: {dataset_name}")
            
            result_path = os.path.join(folder_path, 'iter0', 'result_at_each_stage.json')
            if not os.path.exists(result_path):
                print(f"错误: 找不到 result_at_each_stage.json 文件: {result_path}")
                return None
            
            with open(result_path, 'r', encoding='utf-8') as f:
                results = json.load(f)
            
            print(f"加载了 {len(results)} 条记录")
            
            # Build FET mapping
            fet_mapping = {}
            total_fets = 0
            
            for record in results:
                if 'FET' in record and record['FET']:
                    for fet_pair in record['FET']:
                        if len(fet_pair) == 2:
                            entity_name, semantic_type = fet_pair
                            fet_mapping[entity_name] = semantic_type
                            total_fets += 1
            
            print(f"提取了 {len(fet_mapping)} 个唯一实体的语义类型")
            
            success_count = 0
            error_count = 0
            entities_with_attributes = set()
            total_triplets = 0
            
            for record in tqdm(results, desc="处理记录", unit="条"):
                if 'triplets' not in record or not record['triplets']:
                    continue
                
                triplets = record['triplets']
                total_triplets += len(triplets)
                
                for triple in triplets:
                    if not self._is_valid_triplet(triple):
                        error_count += 1
                        continue
                    
                    subject, relation, obj = triple
                    
                    # Get semantic types (None if not found)
                    subject_semantic_type = fet_mapping.get(subject, None)
                    obj_semantic_type = fet_mapping.get(obj, None)
                    
                    # Create entities with attributes
                    subject_attributes = {
                        'dataset': dataset_name,
                        'semantic_type': subject_semantic_type
                    }
                    obj_attributes = {
                        'dataset': dataset_name,
                        'semantic_type': obj_semantic_type
                    }
                    
                    self.create_entity_with_attributes(subject, subject_attributes)
                    self.create_entity_with_attributes(obj, obj_attributes)
                    
                    if subject_semantic_type:
                        entities_with_attributes.add(subject)
                    if obj_semantic_type:
                        entities_with_attributes.add(obj)
                    
                    result = self.create_relationship_from_triple(subject, relation, obj)
                    
                    if result is not None:
                        success_count += 1
                    else:
                        error_count += 1
            
            print(f"\n加载完成!")
            print(f"  - 处理记录数: {len(results)}")
            print(f"  - 总三元组数: {total_triplets}")
            print(f"  - 成功创建关系: {success_count}")
            print(f"  - 失败: {error_count}")
            print(f"  - 带语义类型的实体: {len(entities_with_attributes)}")
            print(f"  - 数据集: {dataset_name}")
            
            return {
                'records_processed': len(results),
                'total_triplets': total_triplets,
                'relationships_success': success_count,
                'relationships_error': error_count,
                'entities_with_semantic_type': len(entities_with_attributes),
                'dataset': dataset_name,
                'target_database': self.db_name
            }
            
        except Exception as e:
            print(f"加载错误: {e}")
            import traceback
            traceback.print_exc()
            if target_db:
                self.db_name = original_db
            return None
    
    def create_entity_with_attributes(self, entity_name, attributes=None, labels=None):
        """
        Create or merge an entity node with attributes and optional labels.
        Ensures semantic_type is always set (None if not provided).

        Args:
            entity_name: Name of the entity
            attributes: Dictionary of attributes to set on the entity
            labels: List of Neo4j labels to apply (defaults to ["Entity"])
        """
        if attributes is None:
            attributes = {}

        # Ensure semantic_type is always in attributes
        if 'semantic_type' not in attributes:
            attributes['semantic_type'] = None

        label_str = self._build_label_string(labels or ["Entity"])

        set_clauses = ["e.created = datetime()"]
        parameters = {'name': entity_name}

        for key, value in attributes.items():
            set_clauses.append(f"e.{key} = ${key}")
            parameters[key] = value

        set_clause = ", ".join(set_clauses)

        query = f"""
        MERGE (e:Entity {{name: $name}})
        ON CREATE SET {set_clause}
        ON MATCH SET {set_clause}
        WITH e
        SET e:{label_str}
        RETURN e
        """

        result = self.execute_query(query, parameters)
        return result
    
    def switch_database(self, new_db_name):
        """Switch to a different database"""
        old_db = self.db_name
        self.db_name = new_db_name
        print(f"数据库切换: {old_db} -> {new_db_name}")
        return old_db
    
    def get_entity_dataset(self, entity_name):
        """Get the dataset attribute from an entity node
        
        Args:
            entity_name: Name of the entity
            
        Returns:
            str or None: The dataset value of the entity, or None if not found
        """
        query = """
        MATCH (e {name: $name})
        RETURN e.dataset as dataset
        """
        result = self.execute_query(query, {'name': entity_name})
        if result and len(result) > 0:
            return result[0].get('dataset')
        return None
    
    def infer_relationship_dataset(self, subject, obj, prefer='subject'):
        """Infer the dataset for a relationship based on its connected entities
        
        Args:
            subject: Subject entity name
            obj: Object entity name
            prefer: Which entity to prefer if both have datasets ('subject' or 'object' or 'common')
                   'common' will only return a dataset if both entities have the same one
            
        Returns:
            str or None: The inferred dataset
        """
        subject_dataset = self.get_entity_dataset(subject)
        obj_dataset = self.get_entity_dataset(obj)
        
        if prefer == 'common':
            # Only return dataset if both entities have the same one
            if subject_dataset and obj_dataset and subject_dataset == obj_dataset:
                return subject_dataset
            return None
        elif prefer == 'object':
            return obj_dataset or subject_dataset
        else:  # prefer == 'subject' (default)
            return subject_dataset or obj_dataset
    
    def update_relationships_with_inferred_datasets(self, prefer='subject', batch_size=1000):
        """Update all relationships without datasets by inferring from connected entities
        
        Args:
            prefer: Which entity to prefer when inferring ('subject', 'object', or 'common')
            batch_size: Number of relationships to process in each batch
            
        Returns:
            dict: Statistics about the update
        """
        print(f"开始为关系推断数据集...")
        
        # Get all relationships without dataset or with null dataset
        query = """
        MATCH (s)-[r]->(o)
        WHERE r.dataset IS NOT NULL
        RETURN id(r) as rel_id, s.name as subject, o.name as object,
               type(r) as rel_type, s.dataset as subject_dataset, o.dataset as object_dataset
        LIMIT $batch_size
        """
        
        updated_count = 0
        skipped_count = 0
        total_processed = 0
        
        while True:
            relationships = self.execute_query(query, {'batch_size': batch_size})
            
            if not relationships:
                break
            
            for rel in tqdm(relationships, desc="更新关系数据集", unit="个"):
                subject_dataset = rel.get('subject_dataset')
                object_dataset = rel.get('object_dataset')
                
                # Infer dataset based on preference
                if prefer == 'common':
                    dataset = subject_dataset if (subject_dataset and object_dataset and subject_dataset == object_dataset) else None
                elif prefer == 'object':
                    dataset = object_dataset or subject_dataset
                else:  # prefer == 'subject'
                    dataset = subject_dataset or object_dataset
                
                if dataset:
                    # Update the relationship
                    update_query = """
                    MATCH ()-[r]->()
                    WHERE id(r) = $rel_id
                    SET r.dataset = $dataset
                    """
                    self.execute_query(update_query, {
                        'rel_id': rel['rel_id'],
                        'dataset': dataset
                    })
                    updated_count += 1
                else:
                    skipped_count += 1
                
                total_processed += 1
            
            # Check if we've processed all relationships
            if len(relationships) < batch_size:
                break
        
        print(f"\n更新完成!")
        print(f"  - 已更新: {updated_count} 个关系")
        print(f"  - 跳过(无法推断): {skipped_count} 个关系")
        print(f"  - 总处理: {total_processed} 个关系")
        
        return {
            'updated': updated_count,
            'skipped': skipped_count,
            'total_processed': total_processed
        }
    
    def export_to_json(self, output_file):
        """Export the complete knowledge graph to JSON format including all entity attributes"""
        print(f"开始导出知识图谱到: {output_file}")
        
        # Get all constraints
        constraints_query = "SHOW CONSTRAINTS"
        try:
            constraints_result = self.execute_query(constraints_query)
            constraints = []
            for constraint in constraints_result:
                constraints.append({
                    'name': constraint.get('name', ''),
                    'type': constraint.get('type', ''),
                    'entityType': constraint.get('entityType', ''),
                    'labelsOrTypes': constraint.get('labelsOrTypes', []),
                    'properties': constraint.get('properties', [])
                })
        except Exception as e:
            print(f"获取约束信息出错: {e}")
            constraints = []
        
        # Get all nodes with ALL their properties and labels
        entities_query = """
        MATCH (e)
        RETURN e, labels(e) as node_labels
        """
        entities_result = self.execute_query(entities_query)

        # Extract all properties from entity nodes
        entities = []
        for record in entities_result:
            entity_node = record['e']
            entity_dict = dict(entity_node)

            # Include the node's labels so they can be restored on import
            entity_dict['labels'] = list(record['node_labels'])

            # Convert datetime objects to strings
            if 'created' in entity_dict and entity_dict['created']:
                entity_dict['created'] = str(entity_dict['created'])

            entities.append(entity_dict)

        # Get all relationships with their properties
        relationships_query = """
        MATCH (s)-[r]->(o)
        RETURN s.name as subject,
               type(r) as relation_type,
               r.original_relation as original_relation,
               o.name as object,
               r.dataset as dataset,
               r.created as created
        """
        relationships = self.execute_query(relationships_query)
        
        # Prepare data
        graph_data = {
            'metadata': {
                'export_date': str(self.execute_query("RETURN datetime() as dt")[0]['dt']),
                'database': self.db_name,
                'total_entities': len(entities),
                'total_relationships': len(relationships),
                'total_constraints': len(constraints)
            },
            'constraints': constraints,
            'entities': entities,
            'relationships': [
                {
                    'subject': rel['subject'],
                    'relation': rel['original_relation'],
                    'relation_type': rel['relation_type'],
                    'object': rel['object'],
                    'dataset': rel['dataset'],
                    'created': str(rel['created']) if rel['created'] else None
                }
                for rel in relationships
            ]
        }
        
        # Save to JSON
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(graph_data, f, ensure_ascii=False, indent=2)
        
        print(f"知识图谱导出完成!")
        print(f"  - 实体数: {len(entities)}")
        print(f"  - 关系数: {len(relationships)}")
        print(f"  - 约束数: {len(constraints)}")
        print(f"  - 文件: {output_file}")
    
    def import_from_json(self, input_file, clear_existing=False, target_db=None):
        """
        Import knowledge graph from JSON format including all entity attributes
        
        Args:
            input_file: Path to the JSON file
            clear_existing: If True, clear the database before importing
            target_db: Target database name (if None, uses current db_name)
            
        Returns:
            dict: Statistics about the import
        """
        original_db = self.db_name
        if target_db:
            self.db_name = target_db
            print(f"切换到目标数据库: {target_db}")
        
        print(f"开始从JSON文件导入: {input_file}")
        print(f"目标数据库: {self.db_name}")
        
        try:
            # Load JSON file
            with open(input_file, 'r', encoding='utf-8') as f:
                graph_data = json.load(f)
            
            # Clear database if requested
            if clear_existing:
                print("清空现有数据...")
                self.clear_database()
            
            # Import constraints first
            if 'constraints' in graph_data and graph_data['constraints']:
                print(f"\n导入 {len(graph_data['constraints'])} 个约束...")
                self.create_constraints()
            else:
                print("\n创建默认约束...")
                self.create_constraints()
            
            # Import entities with ALL their attributes
            entities = graph_data.get('entities', [])
            print(f"\n导入 {len(entities)} 个实体...")
            
            entity_count = 0
            for entity in tqdm(entities, desc="导入实体", unit="个"):
                if isinstance(entity, dict):
                    entity_name = entity.get('name')
                    if not entity_name:
                        continue

                    # Restore original node labels; fall back to Entity for older dumps
                    labels = entity.get('labels', ['Entity']) or ['Entity']

                    # Extract all attributes except 'name', 'created', and 'labels'
                    attributes = {k: v for k, v in entity.items()
                                 if k not in ['name', 'created', 'labels']}

                    # Ensure semantic_type exists (set to None if not present)
                    if 'semantic_type' not in attributes:
                        attributes['semantic_type'] = None

                    self.create_entity_with_attributes(entity_name, attributes, labels=labels)
                    entity_count += 1

                elif isinstance(entity, str):
                    # If entity is just a string, create with semantic_type=None
                    self.create_entity_with_attributes(entity, {'semantic_type': None})
                    entity_count += 1
            
            print(f"实体导入完成: {entity_count} 个")
            
            # Import relationships
            relationships = graph_data.get('relationships', [])
            print(f"\n导入 {len(relationships)} 个关系...")
            
            # Build a map of entity name -> dataset for inference
            entity_dataset_map = {}
            for entity in entities:
                if isinstance(entity, dict):
                    entity_name = entity.get('name')
                    entity_dataset = entity.get('dataset')
                    if entity_name and entity_dataset:
                        entity_dataset_map[entity_name] = entity_dataset
            
            success_count = 0
            error_count = 0
            
            for rel in tqdm(relationships, desc="导入关系", unit="个"):
                subject = rel.get('subject')
                relation = rel.get('relation')
                obj = rel.get('object')
                dataset = rel.get('dataset')  # Get dataset from relationship
                
                # If relationship doesn't have dataset, try to infer from entities
                if dataset is None and subject in entity_dataset_map:
                    dataset = entity_dataset_map.get(subject)
                    # Optionally, you could also check if object has same dataset
                    # obj_dataset = entity_dataset_map.get(obj)
                    # if obj_dataset and obj_dataset != dataset:
                    #     # Handle conflict - for now we use subject's dataset
                    #     pass
                
                if subject and relation and obj:
                    result = self.create_relationship_from_triple(
                        subject, relation, obj, dataset=dataset
                    )
                    if result is not None:
                        success_count += 1
                    else:
                        error_count += 1
                else:
                    error_count += 1
            
            print(f"\n导入完成!")
            print(f"  - 实体: {entity_count}")
            print(f"  - 关系成功: {success_count}")
            print(f"  - 关系失败: {error_count}")
            
            # Display metadata if available
            if 'metadata' in graph_data:
                print(f"\n源文件信息:")
                metadata = graph_data['metadata']
                print(f"  - 导出日期: {metadata.get('export_date', 'N/A')}")
                print(f"  - 源数据库: {metadata.get('database', 'N/A')}")
                print(f"  - 原始实体数: {metadata.get('total_entities', 'N/A')}")
                print(f"  - 原始关系数: {metadata.get('total_relationships', 'N/A')}")
            
            return {
                'entities_imported': entity_count,
                'relationships_success': success_count,
                'relationships_error': error_count,
                'total_relationships': len(relationships),
                'target_database': self.db_name
            }
            
        except FileNotFoundError:
            print(f"错误: 文件不存在 - {input_file}")
            if target_db:
                self.db_name = original_db
            return None
        except json.JSONDecodeError as e:
            print(f"错误: JSON格式错误 - {e}")
            if target_db:
                self.db_name = original_db
            return None
        except Exception as e:
            print(f"导入错误: {e}")
            import traceback
            traceback.print_exc()
            if target_db:
                self.db_name = original_db
            return None
        finally:
            if target_db:
                self.db_name = original_db


# Example usage
if __name__ == "__main__":
    URI = "bolt://localhost:7687"
    USERNAME = "neo4j"
    PASSWORD = "12345678"
    DB_NAME = "neo4j"
    
    loader = ChineseKnowledgeGraphLoader(URI, USERNAME, PASSWORD, DB_NAME)
    
    try:
        # Example 1: Insert entities with semantic types and dataset
        print("=== 示例1: 插入带语义类型和数据集的三元组 ===")
        loader.insert_triple('香港', '位于', '中国', 
                           subject_semantic_type='城市', 
                           obj_semantic_type='国家',
                           dataset='geo_dataset')
        
        # Example 2: Export to JSON (includes all attributes including dataset)
        print("\n=== 示例2: 导出到JSON ===")
        loader.export_to_json('knowledge_graph_export.json')
        
        # Example 3: Import from JSON (preserves all attributes including dataset)
        print("\n=== 示例3: 从JSON导入 ===")
        stats = loader.import_from_json('knowledge_graph_export.json', 
                                       clear_existing=False,
                                       target_db='neo4j')
        
        print("\n=== 图谱统计 ===")
        stats = loader.get_graph_statistics()
        print(f"实体总数: {stats['total_entities']}")
        print(f"关系总数: {stats['total_relationships']}")
        
    except Exception as e:
        print(f"错误: {e}")
        import traceback
        traceback.print_exc()
    finally:
        loader.close()
