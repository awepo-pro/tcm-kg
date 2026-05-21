from neo4j import GraphDatabase
from typing import Optional, Dict, Any, List
import atexit
import logging
import sys
import os
import tqdm 

# --- LAZY IMPORTS ---
def lazy_import_neo4j_graphrag():
    """Lazy import to avoid circular import issues in neo4j-graphrag."""
    import sys
    import importlib
    
    modules = {}
    
    try:
        # Import base classes first
        modules['embeddings_base'] = importlib.import_module('neo4j_graphrag.embeddings.base')
        modules['embeddings'] = importlib.import_module('neo4j_graphrag.embeddings')
        
        # Import LLM separately
        modules['llm_base'] = importlib.import_module('neo4j_graphrag.llm.base')
        modules['openai_llm'] = importlib.import_module('neo4j_graphrag.llm.openai_llm')
        
        # Import retrievers
        modules['retrievers'] = importlib.import_module('neo4j_graphrag.retrievers.vector')
        
        # Import generation
        modules['generation'] = importlib.import_module('neo4j_graphrag.generation.graphrag')
        
        return modules
    except ImportError as e:
        print(f"Error importing neo4j_graphrag modules: {e}")
        print("\nThis might be a version issue. Try:")
        print("  pip install neo4j-graphrag[sentence-transformers]>=1.10.1")
        raise


# --- CORE NEO4J FUNCTIONS ---

def check_database_structure(driver: GraphDatabase.driver, database: str = "neo4j"):
    """Check what nodes and properties exist in the database."""
    with driver.session(database=database) as session:
        result = session.run("CALL db.labels()")
        labels = [record[0] for record in result]
        
        print("\n=== Database Structure ===")
        print(f"Node labels: {labels}")
        
        for label in labels:
            result = session.run(f"MATCH (n:`{label}`) RETURN n LIMIT 1")
            node = result.single()
            if node:
                properties = list(node[0].keys())
                print(f"\n{label} properties:")
                for prop in properties:
                    print(f"  - {prop}")
                    if 'embedding' in prop.lower():
                        sample = node[0][prop]
                        if isinstance(sample, list):
                            print(f"    ✓ Array with {len(sample)} dimensions")
        
        return labels


def recreate_vector_index(
    driver: GraphDatabase.driver,
    old_index_name: str,
    new_index_name: str,
    node_label: str,
    property_name: str = "embedding",
    dimensions: int = 384,
    similarity_function: str = "cosine",
    database: str = "neo4j"
):
    """Drop old index, create new one, and clear stale embeddings when old == new."""
    with driver.session(database=database) as session:
        print(f"Dropping old index: {old_index_name}...")
        session.run(f"DROP INDEX `{old_index_name}` IF EXISTS")

        print(f"Creating new index: {new_index_name} ({dimensions} dimensions)...")
        session.run(f"""
        CREATE VECTOR INDEX `{new_index_name}` IF NOT EXISTS
        FOR (n:`{node_label}`) ON (n.`{property_name}`)
        OPTIONS {{
          indexConfig: {{
            `vector.dimensions`: {dimensions},
            `vector.similarity_function`: '{similarity_function}'
          }}
        }}
        """)
        print(f"✓ Created vector index: {new_index_name}")

        # clear embedding attributes in nodes
        if old_index_name == new_index_name:
            print(f"  old_index_name == new_index_name: clearing existing embeddings on :{node_label} for full regeneration...")
            result = session.run(
                f"MATCH (n:`{node_label}`) WHERE n.`{property_name}` IS NOT NULL "
                f"REMOVE n.`{property_name}` RETURN count(n) AS cleared"
            )
            print(f"  Cleared {result.single()['cleared']} embeddings.")


def generate_and_store_embeddings(
    driver: GraphDatabase.driver,
    embedder: Any, 
    node_label: str,
    text_property: str, 
    embedding_property: str = "embedding",
    target_dimension: int = 384,
    batch_size: int = 50,
    database: str = "neo4j"
):
    """
    Generates embeddings for a given text property on nodes and stores them.
    Updated to handle neo4j-graphrag API (no embed_documents) and use elementId.
    """
    with driver.session(database=database) as session:
        # 1. Check total nodes needing updates
        count_query = f"""
        MATCH (n:`{node_label}`)
        WHERE n.{embedding_property} IS NULL OR size(n.{embedding_property}) <> {target_dimension}
        RETURN count(n) AS total
        """
        total_nodes = session.run(count_query).single()["total"]
        
        if total_nodes == 0:
            print(f"✓ All {node_label} nodes already have correct {target_dimension}-dim embeddings.")
            return

        print(f"\nFound {total_nodes} nodes needing update. Processing...")

        pbar = tqdm.tqdm(total=total_nodes, desc=f"Embedding :{node_label}")

        while True:
            # 2. Fetch data (Using elementId to avoid deprecation warning)
            fetch_query = f"""
            MATCH (n:`{node_label}`)
            WHERE n.{embedding_property} IS NULL OR size(n.{embedding_property}) <> {target_dimension}
            RETURN elementId(n) AS id, n.{text_property} AS text_to_embed
            LIMIT {batch_size}
            """
            result = session.run(fetch_query).data()

            if not result:
                break 

            texts = [str(r["text_to_embed"]) for r in result]
            node_ids = [r["id"] for r in result]

            # 3. Generate Embeddings (API FIX)
            # neo4j-graphrag uses embed_query (single), so we map it over the list
            try:
                if hasattr(embedder, 'embed_documents'):
                    embeddings = embedder.embed_documents(texts)
                else:
                    # Fallback for neo4j-graphrag SentenceTransformerEmbeddings
                    embeddings = [embedder.embed_query(t) for t in texts]
            except Exception as e:
                print(f"\n❌ Error generating embeddings: {e}")
                raise e

            # 4. Store Embeddings (Using elementId)
            store_query = f"""
            UNWIND $batch AS item
            MATCH (n) WHERE elementId(n) = item.id
            SET n.{embedding_property} = item.embedding
            """
            
            batch = [
                {"id": node_ids[i], "embedding": embeddings[i]}
                for i in range(len(node_ids))
            ]
            
            session.run(store_query, batch=batch)
            
            pbar.update(len(result))
            
        pbar.close()
        print(f"✓ Completed embedding generation.")


# --- MAIN GRAPH RAG CLASS (Abbreviated) ---

class Neo4jGraphRAGQuery:
    """GraphRAG implementation with support for multiple embedding providers."""
    
    def __init__(
        self,
        uri: str,
        username: str,
        password: str,
        index_name: str,
        database: str = "neo4j",
        embedding_provider: str = "sentence-transformers",
        embedding_model: Optional[str] = None,
        llm_provider: str = "openai",
        llm_model: str = "gpt-4o",
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        verify_index: bool = True
    ):
        """Initialize Neo4j GraphRAG components."""
        self.modules = lazy_import_neo4j_graphrag()
        self.driver = GraphDatabase.driver(uri, auth=(username, password))
        self.index_name = index_name
        self.database = database
        
        if verify_index:
            self._verify_or_list_indexes()
        
        self.embedder = self._initialize_embedder(
            embedding_provider, embedding_model, api_key, base_url
        )
        
        # LLM and Retriever initialization logic would go here...
        # Simplified for this fix to avoid circular issues in explanation
        
        atexit.register(self.exit)

    def _initialize_embedder(
        self, 
        provider: str, 
        model: Optional[str],
        api_key: Optional[str],
        base_url: Optional[str]
    ):
        """Initialize the embedding model based on provider."""
        
        if provider == "sentence-transformers":
            model = model or "all-MiniLM-L6-v2"
            print(f"Using local SentenceTransformer model: {model}")
            SentenceTransformerEmbeddings = self.modules['embeddings'].SentenceTransformerEmbeddings
            return SentenceTransformerEmbeddings(model=model)
        
        # ... (Other providers omitted for brevity) ...

    def _verify_or_list_indexes(self):
        # Verification logic...
        pass

    def close(self):
        self.driver.close()
    
    def exit(self):
        self.close()


def regenerate_index(driver, old_index_name, new_index_name, database):
    TEXT_CONTENT_PROPERTY = "name"
    OLD_INDEX_NAME = old_index_name
    NEW_INDEX_NAME = new_index_name
    DIMENSIONS = 384
    EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"
    DATABASE = database

    try:
        # Step 1: Check database structure
        print("=== Checking Database Structure ===")
        labels = check_database_structure(driver, DATABASE)

        if not labels:
            labels = ["Entity"]

        property_name = "embedding"

        # Step 2: Initialize the embedder once for all labels
        modules = lazy_import_neo4j_graphrag()
        SentenceTransformerEmbeddings_GraphRAG = modules['embeddings'].SentenceTransformerEmbeddings
        embedder = SentenceTransformerEmbeddings_GraphRAG(model=EMBEDDING_MODEL)

        # Step 3: Process every label
        for i, node_label in enumerate(labels):
            label_index_name = NEW_INDEX_NAME if len(labels) == 1 else f"{NEW_INDEX_NAME}_{node_label.lower()}"
            label_old_index_name = OLD_INDEX_NAME if len(labels) == 1 else f"{OLD_INDEX_NAME}_{node_label.lower()}"

            print("\n" + "="*60)
            print(f"PROCESSING LABEL {i+1}/{len(labels)}: {node_label}")
            print(f"  Source Text: {node_label}.{TEXT_CONTENT_PROPERTY}")
            print(f"  Target Vector: {node_label}.{property_name}")
            print(f"  Model: {EMBEDDING_MODEL}")
            print("="*60)

            # Step 4: Recreate the index structure for this label
            recreate_vector_index(
                driver=driver,
                old_index_name=label_old_index_name,
                new_index_name=label_index_name,
                node_label=node_label,
                property_name=property_name,
                dimensions=DIMENSIONS,
                database=DATABASE
            )

            # Step 5: Generate and store new embeddings for this label
            generate_and_store_embeddings(
                driver=driver,
                embedder=embedder,
                node_label=node_label,
                text_property=TEXT_CONTENT_PROPERTY,
                embedding_property=property_name,
                target_dimension=DIMENSIONS,
                database=DATABASE
            )

        print(f"\n✓ All {len(labels)} label(s) processed.")

    finally:
        driver.close()
        print("\nDriver connection closed.")

def main():
    # --- CONFIGURATION (UPDATE THESE) ---
    URI = os.getenv("NEO4J_URI", "neo4j://localhost:7687")
    USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
    PASSWORD = os.getenv("NEO4J_PASSWORD", "12345678")

    DATABASE = f"herbaltcm"
    print(f'Database: {DATABASE}')
    
    OLD_INDEX_NAME = "vector_index"
    NEW_INDEX_NAME = "vector_index_384"
    
    driver = GraphDatabase.driver(URI, auth=(USERNAME, PASSWORD))
    
    regenerate_index(driver, OLD_INDEX_NAME, NEW_INDEX_NAME, DATABASE)


# --- EXECUTION ---

if __name__ == "__main__":
    
    main()
