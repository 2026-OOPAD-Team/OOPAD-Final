"""BM25 relevance ranking for course search results.

Pure-domain implementation (stdlib only). The tokenizer is injected as
a callable — the apps layer passes a jieba-backed tokenizer, unit tests
pass a trivial one — mirroring how :mod:`llm_parser` injects the
Anthropic call so the domain stays framework- and dependency-free.

Usage::

    index = BM25Index.build(documents={code: text, ...}, tokenizer=fn)
    ranked_codes = index.rank(query_tokens)
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

Tokenizer = Callable[[str], list[str]]

# Standard Okapi BM25 constants — k1 controls term-frequency saturation,
# b controls document-length normalization. Course names are short and
# similar in length, so the defaults work fine.
_K1 = 1.5
_B = 0.75


@dataclass
class BM25Index:
    """Inverted index over a small corpus of course texts."""

    doc_tokens: dict[str, Counter] = field(default_factory=dict)
    doc_lengths: dict[str, int] = field(default_factory=dict)
    doc_freq: Counter = field(default_factory=Counter)
    avg_doc_length: float = 0.0

    @classmethod
    def build(
        cls,
        documents: dict[str, str],
        tokenizer: Tokenizer,
    ) -> BM25Index:
        """Tokenize ``documents`` ({doc_id: text}) into an index."""
        index = cls()
        total_length = 0
        for doc_id, text in documents.items():
            tokens = [t for t in tokenizer(text) if t.strip()]
            counts = Counter(tokens)
            index.doc_tokens[doc_id] = counts
            index.doc_lengths[doc_id] = len(tokens)
            total_length += len(tokens)
            for token in counts:
                index.doc_freq[token] += 1
        if index.doc_tokens:
            index.avg_doc_length = total_length / len(index.doc_tokens)
        return index

    def score(self, doc_id: str, query_tokens: Iterable[str]) -> float:
        """Okapi BM25 score of one document against the query tokens."""
        counts = self.doc_tokens.get(doc_id)
        if not counts:
            return 0.0
        n_docs = len(self.doc_tokens)
        doc_length = self.doc_lengths.get(doc_id, 0)
        score = 0.0
        for token in query_tokens:
            tf = counts.get(token, 0)
            if tf == 0:
                continue
            df = self.doc_freq.get(token, 0)
            idf = math.log(1 + (n_docs - df + 0.5) / (df + 0.5))
            denominator = tf + _K1 * (
                1 - _B + _B * doc_length / (self.avg_doc_length or 1.0)
            )
            score += idf * (tf * (1 + _K1)) / denominator
        return score

    def rank(
        self,
        doc_ids: Iterable[str],
        query_tokens: list[str],
    ) -> list[str]:
        """Return ``doc_ids`` reordered by descending BM25 relevance.

        Stable for ties (and zero-score documents), so the caller's
        existing ordering survives as the secondary sort key.
        """
        if not query_tokens:
            return list(doc_ids)
        return sorted(
            doc_ids,
            key=lambda doc_id: -self.score(doc_id, query_tokens),
        )
