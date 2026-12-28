"""向量化客户端：OpenAI 兼容 Embeddings API + 本地确定性哈希向量（离线可用）。"""

from __future__ import annotations

import hashlib
import math
from abc import ABC, abstractmethod

import httpx

from app.core.config import Settings
from app.core.exceptions import ExternalServiceError
from app.core.logging import get_logger
from app.services.text import embedding_features

logger = get_logger("app.embedding")


def l2_normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm <= 0:
        return vector
    return [v / norm for v in vector]


class BaseEmbedder(ABC):
    provider: str = "base"
    model: str = "base"
    dim: int = 0

    @property
    def model_key(self) -> str:
        return f"{self.provider}:{self.model}:{self.dim}"

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """批量向量化文档文本。"""

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class LocalHashEmbedder(BaseEmbedder):
    """无需外部依赖的离线向量：特征哈希（feature hashing）。

    - 英文按词、中文按 bigram + unigram 构造特征，采用 sublinear TF 加权；
    - 使用 blake2b 做稳定哈希（跨进程一致，向量可持久化到数据库）；
    - 输出 L2 归一化的稠密向量，可直接用内积计算 cosine 相似度。
    """

    provider = "local"

    def __init__(self, dim: int = 512):
        self.dim = dim
        self.model = f"local-hash-v1"

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for token, tf in embedding_features(text).items():
            # 权重：sublinear tf，避免长文档中高频词主导
            weight = 1.0 + math.log(1.0 + tf)
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            hashed = int.from_bytes(digest, "big")
            index = hashed % self.dim
            sign = 1.0 if ((hashed >> 63) & 1) == 0 else -1.0
            vector[index] += sign * weight
        return l2_normalize(vector)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class OpenAIEmbedder(BaseEmbedder):
    """OpenAI 兼容的 Embeddings 接口（OpenAI / 兼容网关 / 自建服务）。"""

    provider = "openai"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 30.0,
        batch_size: int = 32,
        dim: int | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.batch_size = batch_size
        self._dim = dim  # 首次调用后自动探测
        self._client = httpx.Client(timeout=timeout)

    @property
    def dim(self) -> int:  # type: ignore[override]
        if self._dim is None:
            probe = self._request(["dimension probe"])
            self._dim = len(probe[0])
        return self._dim

    def _request(self, texts: list[str]) -> list[list[float]]:
        try:
            resp = self._client.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json={"model": self.model, "input": texts},
            )
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"向量化服务不可用: {exc}") from exc
        if resp.status_code >= 400:
            raise ExternalServiceError(f"向量化服务返回错误 {resp.status_code}: {resp.text[:200]}")
        data = resp.json().get("data") or []
        data.sort(key=lambda item: item.get("index", 0))
        vectors = [l2_normalize([float(x) for x in item.get("embedding", [])]) for item in data]
        if len(vectors) != len(texts):
            raise ExternalServiceError("向量化服务返回数量与输入不一致")
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = [t[:8000] for t in texts[start : start + self.batch_size]]
            vectors.extend(self._request(batch))
        return vectors


def build_embedder(settings: Settings) -> BaseEmbedder:
    provider, base_url, api_key = settings.resolved_embedding()
    if provider == "local":
        logger.info("使用本地哈希向量模型 dim=%s（未配置 EMBEDDING_API_KEY）", settings.local_embedding_dim)
        return LocalHashEmbedder(dim=settings.local_embedding_dim)
    logger.info("使用远程向量模型 model=%s base=%s", settings.embedding_model, base_url)
    return OpenAIEmbedder(
        base_url=base_url or "https://api.openai.com/v1",
        api_key=api_key or "",
        model=settings.embedding_model,
    )
