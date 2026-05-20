# This script has been moved to load_tcm/vector_index.py
# It is a one-time data maintenance tool and does not belong in the graph service.
# Run it from the data-loader container or manually against Neo4j when rebuilding the vector index.
raise ImportError(
    "vector_index has been moved to load_tcm/vector_index.py. "
    "Do not import it from the graph service."
)
