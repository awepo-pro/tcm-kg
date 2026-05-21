from neo4j import GraphDatabase
from typing import Optional, Dict, Any, List
import atexit
import os
import sys

# Import the configuration and lazy loader from the index management file
from .vector_index import lazy_import_neo4j_graphrag, regenerate_index

# --- CONFIGURATION (Must match index_management.py) ---
URI = os.getenv("NEO4J_URI", "neo4j://localhost:7687")
USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
PASSWORD = os.getenv("NEO4J_PASSWORD", "12345678")
DATABASE = "tcmteachbook2"
NEW_INDEX_NAME = "vector_index_384"
EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"


# --- PURE RETRIEVER QUERY CLASS ---

class Neo4jVectorSearch:
    """Provides direct access to the VectorCypherRetriever for combined search."""
    
    def __init__(
        self,
        uri: str,
        username: str,
        password: str,
        index_name: str,
        database: str = "neo4j",
        embedding_model: Optional[str] = None,
    ):
        """Initialize Neo4j connection and VectorCypherRetriever."""
        self.modules = lazy_import_neo4j_graphrag()
        
        self.driver = GraphDatabase.driver(uri, auth=(username, password))
        self.index_name = index_name
        self.database = database
        
        self.embedder = self._initialize_embedder(embedding_model)
        
        # Initialize retrievers (VECTOR CYPHER RETRIEVER)
        VectorCypherRetriever = self.modules['retrievers'].VectorCypherRetriever
        
        # Get RetrieverResultItem from the retriever module
        try:
            from neo4j_graphrag.retrievers import RetrieverResultItem
        except ImportError:
            # Fallback: try to get it from the module structure
            RetrieverResultItem = self.modules['retrievers'].RetrieverResultItem
        
        self.vector_retriever = VectorCypherRetriever(
            driver=self.driver,
            index_name=self.index_name,
            embedder=self.embedder,
            neo4j_database=self.database,
            retrieval_query=self._cypher_query(),
            result_formatter=self._create_result_formatter(RetrieverResultItem)
        )
        
        atexit.register(self.exit)

    def _initialize_embedder(self, model: Optional[str]):
        """Initialize the embedding model based on provider (SentenceTransformer is hardcoded here)."""
        model = model or "all-MiniLM-L6-v2"
        print(f"Using local SentenceTransformer model: {model}")
        SentenceTransformerEmbeddings = self.modules['embeddings'].SentenceTransformerEmbeddings
        return SentenceTransformerEmbeddings(model=model)
    
    def _cypher_query(self):
        """
        Enhanced Cypher query with limited relationships per node.
        Returns top N most relevant relationships.
        """
        RELATIONSHIP_CYPHER_QUERY = """
    OPTIONAL MATCH (node)-[r]-(m)
    WITH node, score, r, m, 
        COUNT { (m)--() } as connected_degree
    ORDER BY connected_degree DESC
    LIMIT 10
    WITH node, score,
        collect({
            connected_name: m.name,
            connected_properties: properties(m),
            connected_labels: labels(m),
            relationship_type: type(r),
            relationship_properties: properties(r),
            direction: CASE 
                WHEN (node)-[r]->(m) THEN "outgoing"
                WHEN (node)<-[r]-(m) THEN "incoming"
                ELSE null
            END
        }) AS relationships
    RETURN
        node.name AS name,
        properties(node) AS node_properties,
        labels(node) AS node_labels,
        relationships,
        score
    """
        return RELATIONSHIP_CYPHER_QUERY

    def _create_result_formatter(self, RetrieverResultItem):
        """
        Create a result formatter function that properly extracts node attributes
        and relationships from the Cypher query results.
        """
        def result_formatter(record) -> RetrieverResultItem:
            # Get node properties and filter out embedding for content display
            node_props = record.get('node_properties', {})
            node_name = record.get('name', 'Unknown')
            node_labels = record.get('node_labels', [])
            relationships = record.get('relationships', [])
            score = record.get('score', 0.0)
            
            # Create a clean version of properties without embedding
            display_props = {k: v for k, v in node_props.items() if k != 'embedding'}
            
            # Format content string
            content_parts = [f"Node: {node_name}"]
            if node_labels:
                content_parts.append(f"Labels: {', '.join(node_labels)}")
            
            # Add properties to content
            if display_props:
                props_str = ", ".join([f"{k}: {v}" for k, v in display_props.items()])
                content_parts.append(f"Properties: {props_str}")
            
            content = " | ".join(content_parts)
            
            # Filter out empty relationships (from OPTIONAL MATCH)
            valid_relationships = [
                rel for rel in relationships 
                if rel.get('connected_name') is not None
            ]
            
            return RetrieverResultItem(
                content=content,
                metadata={
                    "score": score,
                    "name": node_name,
                    "node_properties": node_props,
                    "node_labels": node_labels,
                    "relationships": valid_relationships
                }
            )
        
        return result_formatter

    def search(
        self,
        query_text: str,
        top_k: int = 5,
    ):
        """
        Performs a combined vector search and Cypher traversal.
        Returns items with full node attributes.
        """
        
        retriever_result = self.vector_retriever.search(
            query_text=query_text, 
            top_k=top_k
        )

        items = getattr(retriever_result, 'items', [])
        
        return items
    
    def print_results(self, items: List):
        """
        Print the retrieval results in a readable format with all attributes.
        """
        print(f"\n{'='*80}")
        print(f"Retrieved {len(items)} results")
        print(f"{'='*80}\n")
        
        for i, item in enumerate(items, 1):
            print(f"{'─'*80}")
            print(f"Rank: {i} | Score: {item.metadata.get('score', 'N/A'):.4f}")
            print(f"{'─'*80}")
            
            # Main node information
            print(f"\n📍 Main Node:")
            print(f"   Name: {item.metadata.get('name', 'N/A')}")
            
            node_labels = item.metadata.get('node_labels', [])
            if node_labels:
                print(f"   Labels: {', '.join(node_labels)}")
            
            node_props = item.metadata.get('node_properties', {})
            if node_props:
                print(f"   Properties:")
                for key, value in node_props.items():
                    if key != 'embedding':  # Skip embedding vector for readability
                        # Handle neo4j DateTime objects
                        if hasattr(value, 'iso_format'):
                            value = value.iso_format()
                        print(f"      • {key}: {value}")
            
            # Relationships
            relationships = item.metadata.get('relationships', [])
            if relationships:
                print(f"\n🔗 Relationships ({len(relationships)}):")
                for rel in relationships:
                    direction = rel.get('direction', 'unknown')
                    direction_symbol = "→" if direction == "outgoing" else "←" if direction == "incoming" else "↔"
                    rel_type = rel.get('relationship_type', 'N/A')
                    
                    print(f"\n   {direction_symbol} [{rel_type}] ({direction})")
                    
                    conn_name = rel.get('connected_name', 'N/A')
                    print(f"   Connected Node: {conn_name}")
                    
                    conn_labels = rel.get('connected_labels', [])
                    if conn_labels:
                        print(f"      Labels: {', '.join(conn_labels)}")
                    
                    conn_props = rel.get('connected_properties', {})
                    if conn_props:
                        print(f"      Properties:")
                        for key, value in conn_props.items():
                            if key != 'embedding':
                                # Handle neo4j DateTime objects
                                if hasattr(value, 'iso_format'):
                                    value = value.iso_format()
                                print(f"         • {key}: {value}")
                    
                    rel_props = rel.get('relationship_properties', {})
                    if rel_props:
                        print(f"      Relationship Properties:")
                        for key, value in rel_props.items():
                            # Handle neo4j DateTime objects
                            if hasattr(value, 'iso_format'):
                                value = value.iso_format()
                            print(f"         • {key}: {value}")
            else:
                print(f"\n   ℹ️  No relationships found for this node")
            
            print()
    
    def get_structured_results(self, items: List) -> List[Dict[str, Any]]:
        """
        Convert retrieval results into structured dictionaries for programmatic access.
        """
        structured = []
        
        for i, item in enumerate(items, 1):
            result = {
                'rank': i,
                'score': item.metadata.get('score', 0.0),
                'node': {
                    'name': item.metadata.get('name', 'Unknown'),
                    'labels': item.metadata.get('node_labels', []),
                    'properties': {
                        k: v for k, v in item.metadata.get('node_properties', {}).items()
                        if k != 'embedding'
                    }
                },
                'relationships': []
            }
            
            for rel in item.metadata.get('relationships', []):
                relationship = {
                    'type': rel.get('relationship_type', 'N/A'),
                    'direction': rel.get('direction', 'unknown'),
                    'connected_node': {
                        'name': rel.get('connected_name', 'N/A'),
                        'labels': rel.get('connected_labels', []),
                        'properties': {
                            k: v for k, v in rel.get('connected_properties', {}).items()
                            if k != 'embedding'
                        }
                    },
                    'properties': rel.get('relationship_properties', {})
                }
                result['relationships'].append(relationship)
            
            structured.append(result)
        
        return structured
    
    def close(self):
        """Close the database connection."""
        self.driver.close()
        
    def exit(self):
        self.close()


# --- EXECUTION: DIRECT RETRIEVER USAGE ---
# uv run --active -m neo4j_database.retriever
if __name__ == "__main__":
    
    print("\n--- Initializing Vector Search Tool (VectorCypherRetriever) ---")
    
    try:
        search_tool = Neo4jVectorSearch(
            uri=URI,
            username=USERNAME,
            password=PASSWORD,
            index_name=NEW_INDEX_NAME, 
            database=DATABASE,
            embedding_model=EMBEDDING_MODEL,
        )
        try:
            
            query_text = "五味子"
            
            print(f"\n--- Testing Query: {query_text} ---")
            
            retrieved_items = search_tool.search(
                query_text=query_text, 
                top_k=5, 
            )

            # Print formatted results with all attributes
            search_tool.print_results(retrieved_items)
            
            # You can also access the structured data programmatically
            structured_data = search_tool.get_structured_results(retrieved_items)
            
            # Example: Access specific attributes programmatically
            if structured_data:
                print("\n--- Example: Accessing Attributes Programmatically ---")
                first_result = structured_data[0]
                print(f"First result node name: {first_result['node']['name']}")
                print(f"Node labels: {first_result['node']['labels']}")
                print(f"Number of relationships: {len(first_result['relationships'])}")
                
                if first_result['relationships']:
                    print(f"\nFirst relationship:")
                    first_rel = first_result['relationships'][0]
                    print(f"  Type: {first_rel['type']}")
                    print(f"  Direction: {first_rel['direction']}")
                    print(f"  Connected to: {first_rel['connected_node']['name']}")

        except Exception as e:
            print(f"\n❌ Error running vector search: {e}")
            import traceback
            traceback.print_exc()

            if 'No index with name' in str(e):
                regenerate_index(search_tool.driver, 'vector_index', search_tool.index_name, search_tool.database)

            
        finally:
            if 'search_tool' in locals():
                search_tool.close()
    except Exception as e:
        print(f'{e=}')
        exit(1)
