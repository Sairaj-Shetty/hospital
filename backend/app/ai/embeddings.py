"""Embedding providers.

`auto` uses an OpenAI-compatible embeddings endpoint when an API key is
configured, otherwise falls back to a deterministic local hashing embedder so
the retrieval pipeline works fully offline (and in CI without paid API calls).
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from abc import ABC, abstractmethod
from typing import Dict, List

import httpx

from backend.app.config import Settings

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Common English stopwords — removing them markedly improves retrieval
# precision for short natural-language queries ("what are the visiting hours").
_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "of", "to", "in", "on", "for",
    "with", "is", "are", "was", "were", "be", "been", "being", "do", "does",
    "did", "i", "you", "he", "she", "it", "we", "they", "me", "him", "her",
    "us", "them", "my", "your", "our", "their", "this", "that", "these",
    "those", "at", "by", "from", "as", "not", "no", "so", "what", "which",
    "who", "whom", "how", "when", "where", "why", "can", "could", "will",
    "would", "shall", "should", "may", "might", "must", "have", "has", "had",
    "about", "into", "over", "under", "up", "down", "out", "off", "again",
    "more", "most", "some", "such", "than", "too", "very", "just", "there",
    "here", "then", "also", "any", "all", "each", "every", "am", "pm", "oh",
}


def _tokenize(text: str) -> List[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]


class EmbeddingProvider(ABC):
    name: str = "base"

    @abstractmethod
    def embed(self, texts: List[str]) -> List[List[float]]:
        """Return one vector per input text."""


class HashingEmbedder(EmbeddingProvider):
    """Local, dependency-free TF hashing embedder (deterministic, offline).

    Not a semantic model — but with shared domain vocabulary (department
    names, policy keywords) it retrieves relevant hospital documents reliably
    without any external service.
    """

    name = "hashing"

    def __init__(self, dim: int = 384):
        self.dim = dim

    def embed(self, texts: List[str]) -> List[List[float]]:
        return [self._embed_one(t) for t in texts]

    def _embed_one(self, text: str) -> List[float]:
        vec = [0.0] * self.dim
        tokens = _tokenize(text)
        if not tokens:
            return vec
        counts: Dict[str, int] = {}
        for tok in tokens:
            counts[tok] = counts.get(tok, 0) + 1
        for tok, count in counts.items():
            digest = hashlib.md5(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            # sublinear term frequency
            vec[idx] += sign * (1.0 + math.log(count))
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec


class OpenAICompatibleEmbedder(EmbeddingProvider):
    name = "openai"

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float = 30.0):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def embed(self, texts: List[str]) -> List[List[float]]:
        payload = {"model": self.model, "input": texts}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{self.base_url}/embeddings", json=payload, headers=headers
                )
                resp.raise_for_status()
                data = resp.json()["data"]
                data_sorted = sorted(data, key=lambda d: d["index"])
                return [item["embedding"] for item in data_sorted]
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Embedding API request failed: {exc}") from exc


def get_embedding_provider(settings: Settings) -> EmbeddingProvider:
    mode = settings.embedding_provider
    if mode in ("auto", "openai") and settings.llm_api_key.strip():
        return OpenAICompatibleEmbedder(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.embedding_model,
            timeout=settings.llm_timeout_seconds,
        )
    if mode == "openai" and not settings.llm_api_key.strip():
        logger.warning("EMBEDDING_PROVIDER=openai but no LLM_API_KEY set; using hashing embedder")
    return HashingEmbedder(dim=settings.embedding_dim)
