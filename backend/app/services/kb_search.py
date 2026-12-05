"""Knowledge-base search (Step 15).

Uses the database function lq.kb_hybrid_search() unchanged: meaning search (embeddings,
pgvector) and word search (PostgreSQL full text) combined by rank fusion, active documents
only, expired ones left out, filtered to the programme (general documents always included).

One correction is made here, not in the database: the function's word search uses
websearch_to_tsquery, which requires EVERY word, small ones too ("and", "ka"). So the question
is turned into "any of the meaningful words" first: "online MBA fees and EMI" ->
"online or mba or fees or emi". Pieces with more of the words still rank higher.

With the fake (offline) embedding model the fingerprints carry no meaning, so the search runs
on words only (same filters as the function) and says so in `mode`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import KbChunk, KbDocument
from app.models.enums import KbStatus
from app.services.kb_words import keyword_query, vector_literal

MAX_QUERY_CHARS = 500
FAKE_API = "fake"


@dataclass
class Hit:
    chunk_id: int
    document_id: int
    title: str
    content: str
    page_no: int | None
    section: str | None
    score: float
    programme_code: str | None = None
    language: str | None = None
    valid_until: date | None = None
    rank: int = 0


@dataclass
class SearchResult:
    query: str
    words: str
    mode: str  # hybrid | words
    embedding_model: str
    programme_code: str | None
    hits: list[Hit] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def model_id(gateway) -> str:
    """Which embedding model new pieces and questions are embedded with, e.g. openai:emb-3-small."""
    provider = gateway.embed_provider
    return f"{provider.api}:{provider.model}"


def stale_pieces(session: Session, current_model: str) -> int:
    """Active pieces embedded with another model (or not embedded): their meaning search is off."""
    return (
        session.scalar(
            select(func.count(KbChunk.id))
            .join(KbDocument, KbDocument.id == KbChunk.document_id)
            .where(KbDocument.status == KbStatus.ACTIVE)
            .where((KbChunk.embedding_model.is_(None)) | (KbChunk.embedding_model != current_model))
        )
        or 0
    )


_HYBRID = text(
    "SELECT chunk_id, document_id, title, content, page_no, section, score "
    "FROM lq.kb_hybrid_search(CAST(:embedding AS vector), CAST(:words AS text), "
    "CAST(:limit AS integer), CAST(:programme AS text))"
)
# Words only: the same filters as lq.kb_hybrid_search(), its keyword ranking, nothing else.
_WORDS = text(
    """
    SELECT c.id AS chunk_id, c.document_id, d.title, c.content, c.page_no, c.section,
           ts_rank_cd(c.tsv, q)::double precision AS score
    FROM lq.kb_chunk c
    JOIN lq.kb_document d ON d.id = c.document_id,
         websearch_to_tsquery('simple', CAST(:words AS text)) AS q
    WHERE d.status = 'active'
      AND (d.valid_until IS NULL OR d.valid_until >= current_date)
      AND (CAST(:programme AS text) IS NULL OR d.programme_code IS NULL
           OR d.programme_code = CAST(:programme AS text))
      AND c.tsv @@ q
    ORDER BY score DESC, c.id
    LIMIT CAST(:limit AS integer)
    """
)


def search(
    session: Session,
    gateway,
    question: str,
    *,
    programme_code: str | None = None,
    limit: int = 6,
) -> SearchResult:
    question = (question or "").strip()
    if len(question) < 2:
        raise ValueError("The question is too short.")
    question = question[:MAX_QUERY_CHARS]
    current = model_id(gateway)
    words = keyword_query(question)
    params = {"words": words, "limit": limit, "programme": programme_code}
    result = SearchResult(question, words, "hybrid", current, programme_code)
    if gateway.embed_provider.api == FAKE_API:
        result.mode = "words"
        result.warnings.append(
            "Offline (fake) embedding model: words only. Real meaning search needs "
            "AI_PROVIDER=foundry and AI_EMBED_DEPLOYMENT."
        )
        rows = session.execute(_WORDS, params).mappings().all()
    else:
        embedding = gateway.embed(question, purpose="kb_search").vectors[0]
        rows = (
            session.execute(_HYBRID, {**params, "embedding": vector_literal(embedding)})
            .mappings()
            .all()
        )
        stale = stale_pieces(session, current)
        if stale:
            result.warnings.append(
                f"{stale} pieces were embedded with another model and are found by words only: "
                "run scripts\\kb_reindex.ps1"
            )
    documents = (
        {
            doc.id: doc
            for doc in session.scalars(
                select(KbDocument).where(
                    KbDocument.id.in_(sorted({r["document_id"] for r in rows}))
                )
            )
        }
        if rows
        else {}
    )
    for rank, row in enumerate(rows, start=1):
        doc = documents.get(row["document_id"])
        result.hits.append(
            Hit(
                chunk_id=row["chunk_id"],
                document_id=row["document_id"],
                title=row["title"],
                content=row["content"],
                page_no=row["page_no"],
                section=row["section"],
                score=float(row["score"] or 0),
                programme_code=doc.programme_code if doc else None,
                language=doc.language if doc else None,
                valid_until=doc.valid_until if doc else None,
                rank=rank,
            )
        )
    return result
