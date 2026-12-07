from pgvector.sqlalchemy import Vector

# 1024 dimensions fit both voyage-3.5 (hosted) and BAAI/bge-m3 (local, multilingual).
# Changing it requires a migration and re-embedding all rows.
EMBEDDING_DIM = 1024


def embedding_column_type() -> Vector:
    return Vector(EMBEDDING_DIM)
