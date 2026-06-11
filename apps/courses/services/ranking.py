"""jieba-backed BM25 ranking over the live course catalog.

The pure BM25 implementation lives in :mod:`domain.search.bm25` with
the tokenizer injected as a callable; this module supplies the jieba
tokenizer and a process-level index cache so the 13K-row catalog is
tokenized once per process instead of once per request.
"""
from __future__ import annotations

from domain.search.bm25 import BM25Index

# (cache key, index). The catalog only changes on import / seed runs,
# so (row count, max id) is a sufficient invalidation key — both move
# whenever rows are added, and test databases differ in max id even at
# equal counts.
_index_cache: tuple[tuple[int, int], BM25Index] | None = None


def _tokenize(text: str) -> list[str]:
    import jieba  # noqa: PLC0415 — lazy import keeps startup fast

    return [
        token.strip().lower()
        for token in jieba.cut_for_search(text or "")
        if token.strip()
    ]


def _catalog_index() -> BM25Index:
    global _index_cache
    from apps.core.models import CourseRecord

    rows = list(
        CourseRecord.objects
        .select_related("teacher")
        .values_list("id", "code", "name", "teacher__name")
    )
    key = (len(rows), max((row[0] for row in rows), default=0))
    if _index_cache is not None and _index_cache[0] == key:
        return _index_cache[1]
    documents = {
        code: f"{name or ''} {teacher_name or ''}"
        for _id, code, name, teacher_name in rows
    }
    index = BM25Index.build(documents, _tokenize)
    _index_cache = (key, index)
    return index


def rank_courses(courses, query_phrases: list[str]):
    """Reorder domain ``courses`` by BM25 relevance to ``query_phrases``.

    Phrases are jieba-tokenized the same way the corpus was. The sort
    is stable, so zero-score courses keep their incoming order behind
    the scored ones.
    """
    tokens: list[str] = []
    for phrase in query_phrases:
        tokens.extend(_tokenize(phrase))
    if not tokens:
        return list(courses)
    index = _catalog_index()
    by_code = {c.code: c for c in courses}
    ranked_codes = index.rank(list(by_code.keys()), tokens)
    return [by_code[code] for code in ranked_codes]
