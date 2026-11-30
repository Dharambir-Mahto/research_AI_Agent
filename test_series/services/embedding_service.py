"""
Embedding Service for UPSC RAG Pipeline.
Uses SentenceTransformer when available, falls back to ChromaDB's ONNX MiniLM-L6-v2
embedder, and finally a deterministic 384-dim numpy hash embedder if offline without cache.
"""
import hashlib
from typing import List, Union
import numpy as np

_model_instance = None
_model_kind = None
EMBEDDING_DIM = 384


class _HashEmbedder:
    """Deterministic 384-dim normalized word/trigram hash embedder (offline fallback)."""

    def __init__(self, dim: int = EMBEDDING_DIM):
        self.dim = dim

    def encode(self, texts: List[str]) -> List[List[float]]:
        vectors = []
        for text in texts:
            vec = np.zeros(self.dim, dtype=np.float32)
            tokens = (text or "").lower().split()
            for tok in tokens:
                digest = hashlib.sha256(tok.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec /= norm
            vectors.append(vec.tolist())
        return vectors


def get_embedding_model():
    """Lazily load the embedding backend (SentenceTransformer -> Chroma ONNX -> Hash fallback)."""
    global _model_instance, _model_kind
    if _model_instance is not None:
        return _model_instance

    try:
        from sentence_transformers import SentenceTransformer
        try:
            _model_instance = SentenceTransformer(
                "sentence-transformers/all-MiniLM-L6-v2",
                local_files_only=True
            )
        except Exception:
            _model_instance = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
        _model_kind = "sentence_transformer"
        return _model_instance
    except Exception:
        pass

    try:
        from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
        ef = DefaultEmbeddingFunction()
        # Probe once to verify ONNX model is available/cached
        ef(["warmup"])
        _model_instance = ef
        _model_kind = "chroma_onnx"
        return _model_instance
    except Exception:
        pass

    _model_instance = _HashEmbedder(dim=EMBEDDING_DIM)
    _model_kind = "hash"
    return _model_instance


def embed_texts(texts: List[str]) -> List[List[float]]:
    """Generate dense embeddings for a list of strings."""
    if not texts:
        return []
    model = get_embedding_model()
    if _model_kind == "sentence_transformer":
        embeddings = model.encode(texts, convert_to_numpy=True, show_progress_bar=False)
        return embeddings.tolist()
    if _model_kind == "chroma_onnx":
        return [list(map(float, v)) for v in model(texts)]
    return model.encode(texts)


def embed_query(query: str) -> List[float]:
    """Generate embedding for a single search query."""
    res = embed_texts([query])
    return res[0] if res else [0.0] * EMBEDDING_DIM


# Chroma Embedding Function Adapter
class ChromaSentenceTransformerEF:
    """ChromaDB compatible embedding function adapter."""
    def __init__(self):
        self.model = get_embedding_model()

    @staticmethod
    def name() -> str:
        return "sentence-transformers/all-MiniLM-L6-v2"

    def default_space(self) -> str:
        return "cosine"

    def supported_spaces(self) -> List[str]:
        return ["cosine", "l2", "ip"]

    def get_config(self) -> dict:
        return {"model_name": "all-MiniLM-L6-v2"}

    @staticmethod
    def build_from_config(config: dict) -> "ChromaSentenceTransformerEF":
        return ChromaSentenceTransformerEF()

    def __call__(self, input: Union[List[str], str]) -> List[List[float]]:
        if isinstance(input, str):
            input = [input]
        return embed_texts(list(input))

    def embed_query(self, input: Union[List[str], str]) -> List[List[float]]:
        return self.__call__(input)
