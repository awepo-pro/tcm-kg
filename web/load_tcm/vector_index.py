"""
vector_index.py
---------------
One-time maintenance script: recreates the Neo4j vector index and generates
384-dim embeddings for all Entity nodes using a local SentenceTransformer model.

Run manually when the graph data changes or the index needs to be rebuilt:
    python load_tcm/vector_index.py

Requires: neo4j, tqdm, sentence-transformers (all installed in the data-loader image)
"""

from neo4j import GraphDatabase
from typing import Any
import os
import tqdm

from sentence_transformers import SentenceTransformer


# --- CORE NEO4J FUNCTIONS ---

def check_database_structure(driver: GraphDatabase.driver, database: str = "neo4j"):
    """Check what nodes and properties exist in the database."""
    with driver.session(database=database) as session:
        result = session.run("CALL db.labels()")
        labels = [record[0] for record in result]

        print("\n=== Database Structure ===")
        print(f"Node labels: {labels}")

        for label in labels:
            result = session.run(f"MATCH (n:{label}) RETURN n LIMIT 1")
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
    """Drop old index and create new one with correct dimensions."""
    with driver.session(database=database) as session:
        print(f"Dropping old index: {old_index_name}...")
        session.run(f"DROP INDEX {old_index_name} IF EXISTS")

        print(f"Creating new index: {new_index_name} ({dimensions} dimensions)...")
        query = f"""
        CREATE VECTOR INDEX {new_index_name} IF NOT EXISTS
        FOR (n:{node_label}) ON (n.{property_name})
        OPTIONS {{
          indexConfig: {{
            `vector.dimensions`: {dimensions},
            `vector.similarity_function`: '{similarity_function}'
          }}
        }}
        """
        session.run(query)
        print(f"✓ Created vector index: {new_index_name}")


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
    """Generate embeddings for nodes that are missing them and store in Neo4j."""
    with driver.session(database=database) as session:
        count_query = f"""
        MATCH (n:{node_label})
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
            fetch_query = f"""
            MATCH (n:{node_label})
            WHERE n.{embedding_property} IS NULL OR size(n.{embedding_property}) <> {target_dimension}
            RETURN elementId(n) AS id, n.{text_property} AS text_to_embed
            LIMIT {batch_size}
            """
            result = session.run(fetch_query).data()
            if not result:
                break

            texts    = [str(r["text_to_embed"]) for r in result]
            node_ids = [r["id"] for r in result]

            vecs = embedder.encode(texts, convert_to_numpy=True)
            batch = [{"id": node_ids[i], "embedding": vecs[i].tolist()} for i in range(len(node_ids))]

            store_query = f"""
            UNWIND $batch AS item
            MATCH (n) WHERE elementId(n) = item.id
            SET n.{embedding_property} = item.embedding
            """
            session.run(store_query, batch=batch)
            pbar.update(len(result))

        pbar.close()
        print(f"✓ Completed embedding generation.")


# --- EXECUTION ---

if __name__ == "__main__":

    URI      = os.getenv("NEO4J_URI",      "neo4j://localhost:7687")
    USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
    PASSWORD = os.getenv("NEO4J_PASSWORD", "12345678")
    DATABASE = "tcmteachbook3"

    TEXT_CONTENT_PROPERTY = "name"
    OLD_INDEX_NAME        = "vector_index"
    NEW_INDEX_NAME        = "vector_index_384"
    DIMENSIONS            = 384
    EMBEDDING_MODEL       = "paraphrase-multilingual-MiniLM-L12-v2"

    driver = GraphDatabase.driver(URI, auth=(USERNAME, PASSWORD))

    try:
        print("=== Checking Database Structure ===")
        labels = check_database_structure(driver, DATABASE)

        node_label    = labels[0] if labels else "Entity"
        property_name = "embedding"

        print("\n" + "=" * 60)
        print("STARTING INDEX RECREATION AND EMBEDDING REGENERATION")
        print(f"  Target Node: {node_label}")
        print(f"  Source Text: {node_label}.{TEXT_CONTENT_PROPERTY}")
        print(f"  Target Vector: {node_label}.{property_name}")
        print(f"  Model: {EMBEDDING_MODEL}")
        print("=" * 60)

        recreate_vector_index(
            driver=driver,
            old_index_name=OLD_INDEX_NAME,
            new_index_name=NEW_INDEX_NAME,
            node_label=node_label,
            property_name=property_name,
            dimensions=DIMENSIONS,
            database=DATABASE,
        )

        embedder = SentenceTransformer(EMBEDDING_MODEL)

        generate_and_store_embeddings(
            driver=driver,
            embedder=embedder,
            node_label=node_label,
            text_property=TEXT_CONTENT_PROPERTY,
            embedding_property=property_name,
            target_dimension=DIMENSIONS,
            database=DATABASE,
        )

    finally:
        driver.close()
        print("\nDriver connection closed.")
