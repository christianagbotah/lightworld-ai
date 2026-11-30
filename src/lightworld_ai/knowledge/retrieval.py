"""Lexical + vector hybrid retrieval over permission-checked source chunks.

Permission enforcement reuses the ORIGINAL fail-closed contract from
``lightworld_ai.source_policy``: every candidate chunk's source must be a
``SourceApproval`` that explicitly permits ``Use.RETRIEVAL`` or it is excluded,
regardless of any status flag. Retrieval therefore cannot bypass the canonical
permission contract.

The vector side uses a deterministic hashing embedder (signed hashing trick),
which keeps tests offline and reproducible; pgvector and a real embedding
provider are a P1-004 upgrade behind the same interfaces.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Iterable
from itertools import pairwise

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.gateway.base import EmbeddingProvider, RetrievedChunk, SourceInfo
from lightworld_ai.models import SourceChunkModel, SourceModel
from lightworld_ai.source_policy import SourceApproval, Use

_TOKEN = re.compile(r"[\w']+", re.UNICODE)
_DIM = 128

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
        "has", "he", "in", "is", "it", "its", "of", "on", "or", "that",
        "the", "to", "was", "were", "will", "with", "what", "which", "who",
        "whom", "when", "where", "why", "how", "this", "these", "those",
    }
)


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text) if t.lower() not in _STOPWORDS]


def content_terms(text: str) -> list[str]:
    """All tokens including stopwords (used for embedding)."""
    return [t.lower() for t in _TOKEN.findall(text)]


class HashingEmbedder(EmbeddingProvider):
    """Deterministic offline embedding: signed feature hashing to _DIM dims."""

    name = "hashing-128-v1"

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * _DIM
        terms = content_terms(text)
        grams = terms + [f"{a}_{b}" for a, b in pairwise(terms)]
        for gram in grams:
            digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % _DIM
            sign = 1 if digest[4] & 1 else -1
            vec[bucket] += float(sign)
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def lexical_scores(query: str, chunks: Iterable[tuple[int, str]]) -> dict[int, float]:
    """Overlap-based lexical affinity between query and chunk text."""
    query_terms = set(tokenize(query))
    chunk_list = list(chunks)
    if not query_terms:
        return {chunk_id: 0.0 for chunk_id, _ in chunk_list}
    doc_freq: Counter[str] = Counter()
    for _, text in chunk_list:
        doc_freq.update(set(tokenize(text)))
    total_docs = max(len(chunk_list), 1)
    scores: dict[int, float] = {}
    for chunk_id, text in chunk_list:
        terms = tokenize(text)
        if not terms:
            scores[chunk_id] = 0.0
            continue
        tf = Counter(terms)
        score = 0.0
        for term in query_terms:
            if term in tf:
                idf = math.log((1 + total_docs) / (1 + doc_freq[term])) + 1.0
                score += tf[term] * idf
        scores[chunk_id] = score / math.sqrt(len(terms))
    return scores


class HybridRetriever:
    """Hybrid retrieval: normalized lexical + cosine(vector) with rank fusion.

    DIRECTIVE 008 Task 3: a deterministic RERANK stage (query phrase
    coverage, term coverage, numeric match, proximity density, length
    normalization) is fused with the base hybrid score, and a bounded
    freshness decay (tier-documented, never zeroing) is applied before
    the top-k selection. Ranking therefore prefers passages that cover
    the query's phrases AND numbers and are fresher - while the
    fail-closed permission contract is unchanged.
    """

    def __init__(
        self,
        embedder: EmbeddingProvider | None = None,
        top_k: int = 4,
        min_score: float = 0.10,
        lexical_weight: float = 0.5,
        vector_weight: float = 0.5,
        rerank_enabled: bool = True,
        rerank_weight: float = 0.3,
    ) -> None:
        self.embedder = embedder or HashingEmbedder()
        self.top_k = top_k
        self.min_score = min_score
        self.lexical_weight = lexical_weight
        self.vector_weight = vector_weight
        self.rerank_enabled = rerank_enabled
        self.rerank_weight = rerank_weight

    def permission_for(self, source_row: SourceModel) -> SourceApproval:
        """Rebuild the canonical SourceApproval for a registry row."""
        return SourceApproval(
            source_id=source_row.source_id,
            license_reference=source_row.license_reference,
            reviewer=source_row.reviewer,
            approved_uses=frozenset(Use(u) for u in source_row.approved_uses or []),
        )

    async def retrieve(
        self, session: AsyncSession, query: str
    ) -> tuple[list[RetrievedChunk], int]:
        """Return (ranked_chunks, candidate_count_before_permission_filter).

        DIRECTIVE 009 Task 2 serving gate: synthetic fixture sources are
        exempt (labelled development data); REAL sources serve only their
        current content version when that version carries an APPROVED
        human review (fail-closed: unreviewed or rejected content is
        never served).
        """
        stmt = (
            select(SourceChunkModel, SourceModel)
            .join(SourceModel, SourceChunkModel.source_id == SourceModel.source_id)
            .where(SourceModel.status == "approved")
        )
        rows = (await session.execute(stmt)).all()

        from lightworld_ai.knowledge.engine import content_serving_allowed

        candidates: list[tuple[SourceChunkModel, SourceModel]] = []
        candidate_count = len(rows)
        for chunk_row, source_row in rows:
            approval = self.permission_for(source_row)
            if not approval.permits(Use.RETRIEVAL):
                continue  # fail-closed: unpermitted sources are excluded
            if not await content_serving_allowed(session, source_row):
                continue  # fail-closed: unreviewed real content is not served
            candidates.append((chunk_row, source_row))

        if not candidates:
            return [], candidate_count

        texts = [(chunk.id, chunk.content) for chunk, _ in candidates]
        lex_raw = lexical_scores(query, texts)
        query_vec = self.embedder.embed(query)

        max_lex = max(lex_raw.values()) or 1.0
        scored: list[tuple[float, SourceChunkModel, SourceModel]] = []
        for chunk_row, source_row in candidates:
            lex = lex_raw.get(chunk_row.id, 0.0) / max_lex
            chunk_vec = list(chunk_row.embedding or self.embedder.embed(chunk_row.content))
            vec = cosine(query_vec, chunk_vec)
            combined = self.lexical_weight * lex + self.vector_weight * vec
            if self.rerank_enabled:
                from lightworld_ai.knowledge.advanced import (
                    freshness_decay,
                    freshness_tier,
                    rerank_score,
                )

                rerank_component = rerank_score(query, chunk_row.content)
                tier = freshness_tier(
                    source_row.refreshed_at.isoformat()
                    if source_row.refreshed_at
                    else None
                )
                combined = (
                    (1.0 - self.rerank_weight) * combined
                    + self.rerank_weight * rerank_component
                ) * freshness_decay(tier)
            scored.append((combined, chunk_row, source_row))

        scored.sort(key=lambda item: (-item[0], item[1].id))

        results: list[RetrievedChunk] = []
        for combined, chunk_row, source_row in scored[: self.top_k]:
            if combined < self.min_score:
                continue
            results.append(
                RetrievedChunk(
                    chunk_id=chunk_row.id,
                    source_id=source_row.source_id,
                    ordinal=chunk_row.ordinal,
                    content=chunk_row.content,
                    score=round(combined, 4),
                    source=SourceInfo(
                        source_id=source_row.source_id,
                        title=source_row.title,
                        publisher=source_row.publisher,
                        url=source_row.url,
                        license_reference=source_row.license_reference,
                        synthetic=source_row.synthetic,
                        content_version=source_row.content_version,
                        refreshed_at=(
                            source_row.refreshed_at.isoformat()
                            if source_row.refreshed_at
                            else ""
                        ),
                    ),
                )
            )
        return results, candidate_count
