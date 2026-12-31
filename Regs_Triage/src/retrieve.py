"""Retrieval over past decisions, so a new item is judged against precedent.

The rubric says what the labels mean. It cannot say how this particular body
has been writing modifications lately, or that the last three BSUoS tariff
changes were all called `urgent`. That lives in the decisions already made, and
a triage queue is only credible if it is consistent with them — the first thing
a reviewer asks is "what did we do with the last one of these".

So the corpus here is **decided records**, not the rubric.

Why not retrieve rubric clauses, which is the obvious thing to reach for:

  the prefix is frozen   `system_prompt()` is instructions + the whole rubric,
                         cached for an hour. Per-record clauses would make that
                         prefix vary and every call would pay full input price
                         (see `LlmClassifier.cost`: $5.00/MTok against $0.50
                         for a cache read).

  the policy is a whole  The four labels are mutually exclusive and the rubric
                         carries override rules across them. Deciding `urgent`
                         against `later` needs both definitions present. Top-k
                         clauses would hand the model a subset and ask it to
                         apply an exclusion rule it never saw.

  the guard cannot see   `_ground()` checks the quoted evidence against the
                         record. A retrieval miss on a clause would produce a
                         confident wrong label carrying a perfectly verbatim
                         quote, and nothing downstream would catch it.

Retrieving precedent has none of those problems: it goes in the user turn, it
adds context rather than removing it, and it is never the thing being quoted.

Lexical, not embeddings. These texts are short, dense with the exact tokens
that matter (BSUoS, reconciliation, CMP441) and the vocabulary is closed. BM25
with no dependency and no index to rebuild beats a vector store here; revisit
it when the corpus is documents rather than summaries.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .records import Record

DATA = Path(__file__).resolve().parent.parent / "data" / "register_examples.json"

# BM25 constants. k1 bounds how much a repeated term can keep earning; b is how
# hard to punish a long summary for its length. The usual defaults — there is
# no tuning set here worth fitting them on, and saying so is cheaper than
# pretending they were chosen.
K1 = 1.5
B = 0.75

# Words that carry no signal in a register. Deliberately short: anything
# domain-bearing stays, including "charge", "cost" and "settlement".
STOPWORDS = frozenset("""
a an and are as at be been by for from has have in into is it its of on or
that the this to was were will with would
""".split())

TOKEN = re.compile(r"[a-z0-9]+")


def tokenise(text: str) -> list[str]:
    """Lowercase alphanumeric runs, minus stopwords and single characters."""
    return [t for t in TOKEN.findall(text.lower())
            if len(t) > 1 and t not in STOPWORDS]


@dataclass(frozen=True)
class Precedent:
    """A record that has already been decided, and what decided it."""

    record: Record
    label: str
    clause: str = ""
    evidence: str = ""

    def as_prompt_block(self) -> str:
        lines = [f"Reference: {self.record.uid}",
                 f"Title: {self.record.title}"]
        if self.record.status:
            lines.append(f"Status: {self.record.status}")
        lines.append(f"Summary: {self.record.summary.strip()}")
        lines.append(f"Decision: {self.label}")
        if self.clause:
            lines.append(f"Rubric clause: {self.clause}")
        return "\n".join(lines)


def index_text(record: Record, status_weight: int) -> str:
    """Title, summary, and the governance status repeated `status_weight` times.

    The repetition is the cheap fielded-BM25 trick: no second scorer, the term
    simply earns more. It is here because the first run of `evaluate_retrieval`
    showed pure text matching pulling the same subject at the wrong stage —
    P478 (Assessment, urgent) retrieving UNC0908 (Modification panel, none) as
    its strongest match in the whole corpus. The rubric is explicit that status
    overrides topic, so the retriever has to see status too.
    """
    text = record.title + " " + record.summary
    if status_weight and record.status:
        text += (" " + record.status) * status_weight
    return text


class PrecedentIndex:
    """BM25 over decided records. Built in memory, rebuilt in milliseconds."""

    def __init__(self, precedents: list[Precedent], status_weight: int = 1):
        self.precedents = precedents
        self.status_weight = status_weight
        self.docs = [tokenise(index_text(p.record, status_weight))
                     for p in precedents]
        self.lengths = [len(d) for d in self.docs]
        self.avgdl = (sum(self.lengths) / len(self.docs)) if self.docs else 0.0

        self.freqs: list[dict[str, int]] = []
        df: dict[str, int] = {}
        for doc in self.docs:
            counts: dict[str, int] = {}
            for token in doc:
                counts[token] = counts.get(token, 0) + 1
            self.freqs.append(counts)
            for token in counts:
                df[token] = df.get(token, 0) + 1

        n = len(self.docs)
        self.idf = {
            token: math.log(1 + (n - freq + 0.5) / (freq + 0.5))
            for token, freq in df.items()
        }

    def __len__(self) -> int:
        return len(self.precedents)

    def _score(self, query: list[str], i: int) -> float:
        freqs, length = self.freqs[i], self.lengths[i]
        norm = K1 * (1 - B + B * (length / self.avgdl)) if self.avgdl else K1
        return sum(
            self.idf[token] * (f * (K1 + 1)) / (f + norm)
            for token in query
            if (f := freqs.get(token, 0))
        )

    def search(self, record: Record, k: int = 3,
               exclude_uid: str | None = None) -> list[tuple[Precedent, float]]:
        """Top-k precedents for this record, most similar first.

        `exclude_uid` keeps a record from retrieving itself. Leaving it out
        when the query is already in the corpus does not make the system look
        good, it makes the evaluation meaningless.
        """
        query = tokenise(index_text(record, self.status_weight))
        scored = [
            (p, self._score(query, i))
            for i, p in enumerate(self.precedents)
            if p.record.uid != (exclude_uid or record.uid)
        ]
        scored = [(p, s) for p, s in scored if s > 0]
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:k]


def exemplar_block(hits: list[tuple[Precedent, float]]) -> str:
    """The retrieved context, as it appears in the user turn.

    Explicitly framed as precedent rather than as evidence. The model is told
    these are past decisions it may reason from and may not quote, which is the
    same boundary `_ground()` enforces mechanically a moment later.
    """
    if not hits:
        return ""
    blocks = "\n\n".join(p.as_prompt_block() for p, _ in hits)
    return (
        "Previously decided items from the same registers, retrieved because "
        "they are the closest matches to the item below. Use them for "
        "consistency with past decisions. They are not evidence: quote only "
        "from the item under review.\n\n"
        f"{blocks}\n\n---\n"
    )


def load_examples(path: Path = DATA) -> list[Precedent]:
    """The shipped corpus: the same register items the demo page runs on.

    Synthetic, written in the shape of the public registers, so the retrieval
    path is runnable by anyone who clones this without the private workbook.
    """
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [
        Precedent(
            record=Record(
                uid=row["uid"],
                title=row["title"],
                code=row.get("code"),
                source=row.get("source"),
                status=row.get("status"),
                date_raised=row.get("date_raised"),
                summary=row.get("summary", ""),
            ),
            label=row["label"],
            clause=row.get("clause", ""),
            evidence=row.get("evidence", ""),
        )
        for row in rows
    ]
