import hashlib
import json
import time
from dataclasses import dataclass, field, replace
from uuid import uuid4

from sqlalchemy import text
from typing import Optional, TYPE_CHECKING
from backend.config import get_settings
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal
import os
from pymilvus import MilvusClient,AnnSearchRequest,WeightedRanker
from backend.core.reranker import RankedDocument, BGEReranker

logger = get_logger(__name__)

COLLECTION_NAME = "knowledge_domain"
_REVISION_PREFIX = "eduagent-rev-"


async def active_revisions(tenant_id: str, course_id: str | None) -> dict[str, tuple[str, str]]:
    """读取一次已发布版本，供一次问答中的所有召回共用。"""
    async with AsyncSessionLocal() as db:
        rows = await db.execute(text("""
            SELECT active_storage_id, document_id, course_id FROM knowledge_document_versions
            WHERE tenant_id = :tenant_id
              AND (CAST(:course_id AS VARCHAR) IS NULL OR course_id = :course_id)
        """), {"tenant_id": tenant_id, "course_id": course_id or None})
        return {row.active_storage_id: (row.document_id, row.course_id) for row in rows}


backend_path = os.path.dirname(os.path.dirname(__file__))

# ──────────────────────────────────────────────────────────────
# BGE-M3 本地嵌入模型（进程内单例，dense + sparse 双输出）
# ──────────────────────────────────────────────────────────────

class BGEMEmbedder:
    """
    BGE-M3 本地嵌入模型单例。

    一次推理同时输出：
      - dense 向量（1024 维浮点数组，用于语义相似度检索）
      - sparse 向量（{token_id: weight} 字典，用于关键词精确检索）

    进程内单例：首次调用 get_instance() 时加载模型（约5-15秒），
    后续调用直接返回同一实例，不重复加载。

    用法：
        embedder = BGEMEmbedder.get_instance()
        dense, sparse = embedder.encode_query("什么是 Spring IOC？")
    """

    _instance: Optional["BGEMEmbedder"] = None   # 单例持有

    def __init__(self, model_path: str):
        # ── 兼容性补丁：FlagEmbedding 1.3.x 依赖 transformers 内部函数 ──
        # transformers>=5.0 移除了 is_torch_fx_available，
        # 但当前锁定 transformers==4.51.0 不受影响。
        # 此补丁作为保险，避免未来升级时报 ImportError。
        import importlib.util as _ilu
        from transformers.utils import import_utils as _tf_iu
        if not hasattr(_tf_iu, "is_torch_fx_available"):
            _tf_iu.is_torch_fx_available = (
                lambda: _ilu.find_spec("torch.fx") is not None
            )

        import torch
        from FlagEmbedding import BGEM3FlagModel

        logger.info("bge_m3.loading", model_path=model_path)

        # ── fp16 仅在 CUDA 上启用，MPS（Apple M系列）不启用 ──
        # MPS 在 BGE-M3 attention 矩阵乘法上会触发 LLVM ERROR，
        # CPU 模式下用 fp32，速度稍慢但稳定。
        _use_fp16 = torch.cuda.is_available()

        self._model = BGEM3FlagModel(
            model_name_or_path=model_path,
            use_fp16=_use_fp16,
        )
        logger.info("bge_m3.loaded", use_fp16=_use_fp16)

    @classmethod
    def get_instance(cls):
        """获取嵌入器单例；支持 local_bge / ollama / openai_compatible 三种提供方。"""
        settings = get_settings()
        provider = (settings.embedding_provider or "local_bge").strip().lower()
        if provider in {"ollama", "openai_compatible"}:
            return RemoteEmbedder.get_instance(provider)
        if cls._instance is None:
            bge3_path = os.path.join(backend_path, settings.bge_m3_model_path)
            cls._instance = BGEMEmbedder(bge3_path)
        return cls._instance

    def encode(
        self,
        texts: list[str],
        batch_size: int = 12,
    ) -> tuple[list[list[float]], list[dict]]:
        """
        批量编码文本，同时返回 dense 和 sparse 两种向量。

        Args:
            texts:      待编码的文本列表
            batch_size: 单次推理批大小，越大速度越快但显存占用越多；
                        12 是 16GB 显存 / 统一内存下的经验值

        Returns:
            (dense_vecs, sparse_vecs)
              dense_vecs:  list of 1024-dim float 向量，每项对应 texts[i]
              sparse_vecs: list of {token_id: weight} 字典，每项对应 texts[i]
        """
        output = self._model.encode(
            texts,
            batch_size=batch_size,
            max_length=8192,            # BGE-M3 支持最长 8192 token，覆盖大多数 chunk
            return_dense=True,          # 输出稠密语义向量
            return_sparse=True,         # 输出稀疏关键词向量
            return_colbert_vecs=False,  # ColBERT 多向量表示，本项目不用
        )

        dense_vecs = output["dense_vecs"].tolist()   # numpy → Python list

        # sparse: numpy.float16 → Python float
        # 必须转换！LangGraph MemorySaver 用 msgpack 序列化 State，
        # msgpack 不支持 numpy.float16，会在运行时抛 TypeError。
        sparse_vecs = [
            {int(k): float(v) for k, v in d.items()}
            for d in output["lexical_weights"]
        ]

        return dense_vecs, sparse_vecs

    def encode_query(self, text: str) -> tuple[list[float], dict]:
        """
        编码单条查询，返回 (dense_vec, sparse_vec)。

        查询时调用此方法（而非 encode），batch_size=1 避免不必要的 padding。

        Returns:
            (dense_vec, sparse_vec)
              dense_vec:  1024-dim float 列表
              sparse_vec: {token_id: weight} 字典
        """
        dense_list, sparse_list = self.encode([text], batch_size=1)
        return dense_list[0], sparse_list[0]


def _lexical_sparse_vector(text: str) -> dict[int, float]:
    """Lightweight deterministic sparse vector for remote embedding providers."""
    import re
    from collections import Counter

    tokens = re.findall(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]{1,2}", (text or "").lower())
    if not tokens:
        return {1: 1.0}
    counts = Counter(tokens)
    total = float(sum(counts.values()))
    sparse: dict[int, float] = {}
    for token, freq in counts.items():
        digest = int.from_bytes(hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest(), "big")
        key = (digest & 0x7FFFFFFF) or 1
        sparse[key] = round(sparse.get(key, 0.0) + (freq / total), 6)
    return sparse


class RemoteEmbedder:
    """Zero-local-weight embedder supporting Ollama (/api/embed) and OpenAI-compatible (/embeddings)."""

    _instances: dict[str, "RemoteEmbedder"] = {}

    def __init__(self, provider: str):
        self.provider = provider
        self._client = None

    @classmethod
    def get_instance(cls, provider: str) -> "RemoteEmbedder":
        if provider not in cls._instances:
            cls._instances[provider] = cls(provider)
            logger.info("embedder.remote_initialized", provider=provider, model=get_settings().embedding_model)
        return cls._instances[provider]

    def _http_client(self):
        if self._client is None:
            import httpx
            self._client = httpx.Client(trust_env=False, timeout=httpx.Timeout(60.0, connect=10.0))
        return self._client

    def encode(self, texts: list[str], batch_size: int = 12) -> tuple[list[list[float]], list[dict]]:
        settings = get_settings()
        client = self._http_client()
        dense_vecs: list[list[float]] = []

        for start in range(0, len(texts), max(1, batch_size)):
            batch = texts[start:start + max(1, batch_size)]
            if self.provider == "ollama":
                base = (settings.embedding_base_url or settings.ollama_base_url).rstrip("/")
                resp = client.post(f"{base}/api/embed", json={"model": settings.embedding_model, "input": batch})
                resp.raise_for_status()
                payload = resp.json()
                embeddings = payload.get("embeddings") or []
                dense_vecs.extend([[float(v) for v in vec] for vec in embeddings])
            else:
                base = (settings.embedding_base_url or settings.deepseek_base_url).rstrip("/")
                api_key = settings.embedding_api_key or settings.deepseek_api_key
                resp = client.post(
                    f"{base}/embeddings",
                    headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
                    json={"model": settings.embedding_model, "input": batch},
                )
                resp.raise_for_status()
                data = sorted(resp.json().get("data", []), key=lambda item: item.get("index", 0))
                dense_vecs.extend([[float(v) for v in item["embedding"]] for item in data])

        sparse_vecs = [_lexical_sparse_vector(item) for item in texts]
        return dense_vecs, sparse_vecs

    def encode_query(self, text: str) -> tuple[list[float], dict]:
        dense_list, sparse_list = self.encode([text], batch_size=1)
        return dense_list[0], sparse_list[0]

# ──────────────────────────────────────────────────────────────
# 数据类：DocumentChunk（建库写入 Milvus 的数据结构）
# ──────────────────────────────────────────────────────────────

@dataclass
class DocumentChunk:
    """
    准备写入 Milvus 的单个文档块，字段与 Milvus Schema 一一对应。

    id:               全局唯一 ID（MD5 of content + document_id + chunk_index）
    content:          chunk 文本（Contextual RAG 模式下含 LLM 生成的上下文描述前缀）
    embedding:        Dense 向量（BGE-M3，1024 维）
    sparse_embedding: Sparse 向量（{token_id: weight}，BGE-M3 lexical weights）
    source_name:      来源标注（检索结果展示用，如 "Java notes > Dependency injection"）
    """
    id:               str
    content:          str
    embedding:        list[float]
    sparse_embedding: dict
    course_id:        str
    document_id:      str
    source_name:      str
    chunk_type:       str                  # "text" / "code" / "table"
    chunk_index:      int
    version:          str
    tenant_id:        str = "tenant_default"
    updated_at:       int = field(default_factory=lambda: int(time.time()))


# ──────────────────────────────────────────────────────────────
# 工具函数
# ──────────────────────────────────────────────────────────────

def _stored_content(content: str) -> str:
    return content.encode("utf-8")[:4096].decode("utf-8", errors="ignore")


def generate_chunk_id(content: str, document_id: str, chunk_index: int) -> str:
    """
    生成 chunk 全局唯一 ID（MD5 散列）。

    用 document_id + chunk_index + content 前缀组合，确保：
    - 同一文档不同位置的 chunk 不冲突
    - 内容不变时 ID 稳定（幂等重建时不会重复插入）

    注意：此函数后续会作为 KnowledgeBaseClient 的静态方法提供，
    届时 build_knowledge_base.py 会改为调用 KnowledgeBaseClient.generate_chunk_id()。
    """
    raw = f"{document_id}_{chunk_index}_{content[:50]}"
    return hashlib.md5(raw.encode()).hexdigest()

# RankedDocument 仅用于类型注解（RetrievalResult），运行时不需要真导入。
# reranker.py 在 5.8 节才创建，这里用 TYPE_CHECKING 避免本文件在 5.8 之前 import 失败。
if TYPE_CHECKING:
    from backend.core.reranker import RankedDocument

@dataclass
class RetrievalResult:
    """完整检索结果（Hybrid 召回 + Reranker 精排后）"""
    documents:          list[RankedDocument]
    confidence:         float    # Reranker Top-1 相关性概率 [0,1]
    is_high_confidence: bool     # confidence >= 0.75
    domain_hits:        int      # Hybrid 召回的原始候选数



class KnowledgeBaseClient:
    """
    Milvus 知识库客户端（MilvusClient 版）。

    单 Collection 设计（knowledge_domain），按 tenant_id 字段过滤实现多租户隔离。
    本节实现写入方法，5.6 节追加检索方法。

    单例连接：_client 是类变量，整个进程只创建一次 MilvusClient 连接。
    """

    _client: Optional["MilvusClient"] = None
    _loaded: bool = False
    # 召回与精排配置
    VECTOR_TOP_K = 10
    RERANK_TOP_K = 3
    HIGH_CONFIDENCE_THRESHOLD = 0.75
    ANN_EF = 64

    def __init__(self):
        if KnowledgeBaseClient._client is None:
            settings = get_settings()
            uri = f"http://{settings.milvus_host}:{settings.milvus_port}"
            KnowledgeBaseClient._client = MilvusClient(uri=uri, timeout=3)
            logger.info("milvus.connected", uri=uri)

        if not KnowledgeBaseClient._loaded:
            try:
                KnowledgeBaseClient._client.load_collection(COLLECTION_NAME)
            except Exception:
                logger.warning("milvus.collection_not_loaded")
            else:
                KnowledgeBaseClient._loaded = True

    # ── 写入：批量 Upsert ────────────────────────────────────

    def upsert_chunks(self, chunks: list) -> int:
        """
        批量写入文档块（Upsert：primary key 存在则更新，不存在则插入）。

        MilvusClient 行格式写入：每行一个 dict，key = 字段名，字段顺序无关。
        """
        if not chunks:
            return 0

        data = [
            {
                "id":               c.id,
                "embedding":        c.embedding,
                "sparse_embedding": c.sparse_embedding,
                "content":          _stored_content(c.content),
                "chunk_index":      c.chunk_index,
                "document_id":      c.document_id,
                "course_id":        c.course_id,
                "tenant_id":        c.tenant_id,
                "source_name":      c.source_name,
                "chunk_type":       c.chunk_type,
                "version":          c.version,
                "updated_at":       c.updated_at,
            }
            for c in chunks
        ]

        self._client.upsert(collection_name=COLLECTION_NAME, data=data)
        logger.info("knowledge_base.chunks_upserted", count=len(chunks))
        return len(chunks)

    def stage_document(self, chunks: list[DocumentChunk]) -> str:
        """写入新分片，强一致回读并核对内容与归属。"""
        if not chunks:
            raise ValueError("讲义没有可发布的分片")
        first = chunks[0]
        if first.document_id.startswith(_REVISION_PREFIX):
            raise ValueError("讲义 ID 使用了保留前缀")
        if any((chunk.tenant_id, chunk.course_id, chunk.document_id) !=
               (first.tenant_id, first.course_id, first.document_id) for chunk in chunks):
            raise ValueError("一次只能发布同租户、同课程的一份讲义")
        if len({chunk.chunk_index for chunk in chunks}) != len(chunks):
            raise ValueError("讲义分片序号重复")

        storage_id = _REVISION_PREFIX + uuid4().hex
        try:
            for start in range(0, len(chunks), 128):
                batch = [replace(chunk, id=uuid4().hex, document_id=storage_id)
                         for chunk in chunks[start:start + 128]]
                self.upsert_chunks(batch)
                fields = ("document_id", "tenant_id", "course_id", "chunk_index", "content", "version")
                expected = {
                    chunk.id: (storage_id, chunk.tenant_id, chunk.course_id, chunk.chunk_index,
                               _stored_content(chunk.content), chunk.version)
                    for chunk in batch
                }
                rows = self._client.get(COLLECTION_NAME, ids=list(expected),
                                        output_fields=list(fields), consistency_level="Strong", timeout=15)
                actual = {row["id"]: tuple(row[key] for key in fields) for row in rows}
                if actual != expected or len(rows) != len(expected):
                    raise RuntimeError("Milvus 新版分片回读校验失败")
        except Exception:
            try:
                self._client.delete(COLLECTION_NAME, filter=f'document_id == "{storage_id}"', timeout=5)
            except Exception:
                logger.warning("knowledge_base.staged_cleanup_failed", storage_id=storage_id, exc_info=True)
            raise
        return storage_id

    @staticmethod
    async def publish_document(chunk: DocumentChunk, storage_id: str) -> None:
        async with AsyncSessionLocal.begin() as db:
            await db.execute(text("""
                INSERT INTO knowledge_document_versions (tenant_id, course_id, document_id, active_storage_id)
                VALUES (:tenant_id, :course_id, :document_id, :storage_id)
                ON CONFLICT (tenant_id, course_id, document_id)
                DO UPDATE SET active_storage_id = EXCLUDED.active_storage_id
            """), {"tenant_id": chunk.tenant_id, "course_id": chunk.course_id,
                   "document_id": chunk.document_id, "storage_id": storage_id})

    # ── 工具方法 ─────────────────────────────────────────────

    @staticmethod
    def generate_chunk_id(content: str, document_id: str, chunk_index: int) -> str:
        """生成 chunk 唯一 ID（MD5）。内容+位置不变则 ID 不变，支持幂等 upsert。"""
        raw = f"{document_id}_{chunk_index}_{content[:50]}"
        return hashlib.md5(raw.encode()).hexdigest()

    def _hybrid_search(
            self,
            query_embedding: list[float],
            query_sparse: dict,
            top_k: int,
            filters: str,
            revisions: dict[str, tuple[str, str]],
    ) -> list[dict]:
        """
        对 knowledge_domain 做 Hybrid 检索（Dense + Sparse → WeightedRanker 融合）。

        两个 AnnSearchRequest 分别构造 Dense 和 Sparse 检索请求，
        由 Milvus 在服务端并行执行后，用 WeightedRanker 加权融合排序。

        Args:
            query_embedding: Dense Query 向量（1024 维，来自 encode_query）
            query_sparse:    Sparse Query 向量（{token_id: weight}，来自 encode_query）
            top_k:           每路召回数量（融合后同样取 top_k）
            filters:         Milvus bool 表达式，如 'tenant_id == "xxx"'

        Returns:
            候选文档列表，每项含 "content" / "score" / "metadata"。
            score 是 WeightedRanker 的加权排序信号，不是概率，
            直接交给 5.7 节的 Reranker 做精细打分。
        """
        try:
            # ── Dense ANN 检索请求 ─────────────────────────────────────
            # COSINE 度量匹配 BGE-M3 dense 向量（L2 归一化后等价于余弦相似度）
            # ef=64：HNSW 搜索时的候选集大小，越大精度越高，64 是精度/速度平衡点
            dense_req = AnnSearchRequest(
                data=[query_embedding],
                anns_field="embedding",
                param={
                    "metric_type": "COSINE",
                    "params": {"ef": self.ANN_EF},
                },
                limit=top_k,
                expr=filters,
            )

            # ── Sparse 关键词检索请求 ──────────────────────────────────
            # IP（内积）是 BGE-M3 lexical_weights 的标准度量
            sparse_req = AnnSearchRequest(
                data=[query_sparse],
                anns_field="sparse_embedding",
                param={"metric_type": "IP"},
                limit=top_k,
                expr=filters,
            )

            output_fields = [
                "content", "source_name", "chunk_type",
                "course_id", "document_id", "chunk_index",
            ]

            # ── WeightedRanker(0.7, 0.3) ──────────────────────────────
            # 第一个权重对应第一个请求（Dense），第二个对应第二个请求（Sparse）
            # 两路结果在 Milvus 服务端并行检索，融合后返回
            results = self._client.hybrid_search(
                collection_name=COLLECTION_NAME,
                reqs=[dense_req, sparse_req],
                ranker=WeightedRanker(0.7, 0.3),
                limit=top_k,
                output_fields=output_fields,
                consistency_level="Strong",
            )

            # ── 解析结果 ───────────────────────────────────────────────
            # MilvusClient 的 hybrid_search 结果用 distance 字段存融合后的分数
            # 这个分数是排序信号，不是概率，不做任何额外处理，直接传给 Reranker
            candidates = []
            for hit in results[0]:
                storage_id = hit["entity"].get("document_id") or ""
                candidates.append({
                    "content": hit["entity"].get("content") or "",
                    "score": hit.get("distance") or 0.0,
                    "metadata": {
                        "source_name": hit["entity"].get("source_name") or "",
                        "chunk_type": hit["entity"].get("chunk_type") or "text",
                        "course_id": hit["entity"].get("course_id") or "",
                        "document_id": revisions[storage_id][0] if storage_id in revisions else storage_id,
                        "chunk_index": hit["entity"].get("chunk_index") or 0,
                    },
                })

            logger.info(
                "knowledge_base.hybrid_search_done",
                candidates=len(candidates),
            )
            return candidates

        except Exception as e:
            logger.error("knowledge_base.hybrid_search_failed", error=str(e))
            return []

    @staticmethod
    def _build_filter(tenant_id: str, course_id: str | None,
                      revisions: dict[str, tuple[str, str]]) -> str:
        def literal(value: str) -> str:
            return json.dumps(value, ensure_ascii=False)

        scope = f"tenant_id == {literal(tenant_id)}"
        if course_id:
            scope += f" and course_id == {literal(course_id)}"

        legacy = f"not (document_id like {literal(_REVISION_PREFIX + '%')})"
        if not revisions:
            return f"{scope} and {legacy}"

        replaced: dict[str, list[str]] = {}
        for document_id, course in revisions.values():
            replaced.setdefault(course, []).append(literal(document_id))
        superseded = " or ".join(
            f"(course_id == {literal(course)} and document_id in [{', '.join(documents)}])"
            for course, documents in replaced.items()
        )
        published = ", ".join(literal(storage_id) for storage_id in revisions)
        return f"{scope} and (({legacy} and not ({superseded})) or document_id in [{published}])"


if __name__ == "__main__":
    import asyncio

    from backend.core.reranker import retrieve
    from backend.dependencies import engine

    async def main():
        try:
            candidates, _ = await retrieve("介绍下AI大模型课程大纲", "tenant_default")
            for candidate in candidates:
                print(f"{candidate.score:.4f} {candidate.metadata['source_name']} {candidate.content[:80]}")
        finally:
            await engine.dispose()

    asyncio.run(main())
