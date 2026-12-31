import json
import uuid
from typing import Protocol

from langchain_core.embeddings import Embeddings
from openinference.semconv.trace import OpenInferenceSpanKindValues as Kind
from openinference.semconv.trace import SpanAttributes as Attr
from qdrant_client import QdrantClient, models

from ..tracing import record_documents, span


class VectorStore(Protocol):
    def upsert(self, source: str, chunks: list[str]) -> None: ...
    def search(self, query: str, k: int = 4) -> list[tuple[str, str]]: ...


class QdrantStore:
    def __init__(self, client: QdrantClient, embeddings: Embeddings, collection: str):
        self.client, self.embeddings, self.collection = client, embeddings, collection

    def upsert(self, source: str, chunks: list[str]) -> None:
        if not chunks:
            return
        with span("embed", Kind.EMBEDDING, **{Attr.EMBEDDING_MODEL_NAME: self.model_name,
                                              "embedding.count": len(chunks)}):
            vectors = self.embeddings.embed_documents(chunks)
        if not self.client.collection_exists(self.collection):
            params = models.VectorParams(size=len(vectors[0]), distance=models.Distance.COSINE)
            self.client.create_collection(self.collection, vectors_config=params)
        # Drop the old version first, so a shorter document leaves no stale chunks.
        same = models.FieldCondition(key="source", match=models.MatchValue(value=source))
        self.client.delete(self.collection, models.Filter(must=[same]))
        self.client.upsert(self.collection, [
            models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source}#{i}")),
                vector=v,
                payload={"source": source, "text": t},
            )
            for i, (t, v) in enumerate(zip(chunks, vectors))
        ])

    def search(self, query: str, k: int = 4) -> list[tuple[str, str]]:
        meta = json.dumps({"collection": self.collection, "k": k})
        with span("retrieve", Kind.RETRIEVER, **{Attr.INPUT_VALUE: query, Attr.METADATA: meta}) as s:
            if not self.client.collection_exists(self.collection):
                return []
            with span("embed", Kind.EMBEDDING, **{Attr.EMBEDDING_MODEL_NAME: self.model_name}):
                vector = self.embeddings.embed_query(query)
            hits = self.client.query_points(self.collection, query=vector, limit=k).points
            record_documents(s, hits)
            return [(h.payload["source"], h.payload["text"]) for h in hits]

    @property
    def model_name(self) -> str:
        return getattr(self.embeddings, "model", None) or type(self.embeddings).__name__


def default_store(s) -> QdrantStore:
    from langchain_ollama import OllamaEmbeddings

    embeddings = OllamaEmbeddings(model=s.embed_model, base_url=s.ollama_base_url)
    return QdrantStore(QdrantClient(url=s.qdrant_url), embeddings, s.qdrant_collection)
