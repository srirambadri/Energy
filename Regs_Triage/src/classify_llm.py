"""The LLM classifier.

The policy lives in `rubric.md`, not here. This module turns that file into a
cached system prompt, asks Claude for one structured decision per record, and
refuses to accept an answer it cannot trace back to the source text.

Three things make it a classifier rather than a chat call:

  structured output   a Pydantic schema, validated by the SDK, not parsed prose
  grounding           the quoted span must appear verbatim in what we sent, or
                      the answer is downgraded to `abstain`
  abstention          a real fourth outcome, because a wrong `none` costs far
                      more than an escalation (see rubric.md, "Which errors
                      matter")

Run `evaluate.py` against the baselines in `classify_baseline.py` before
believing any of it.
"""

from __future__ import annotations

import os
from pathlib import Path

import anthropic
from anthropic.types import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request
from pydantic import BaseModel, Field

from .records import ABSTAIN, LABELS, SEVERITY, Prediction, Record
from .retrieve import PrecedentIndex, exemplar_block

MODEL = "claude-opus-5"
RUBRIC = Path(__file__).resolve().parent.parent / "rubric.md"

INSTRUCTIONS = """\
You are triaging GB energy industry code modifications and regulatory \
publications for a business-to-business electricity and gas supplier.

The policy below is the whole of your instruction. Apply it literally.

Return exactly one label. Quote, in `evidence`, the span of the supplied text \
that drove the decision — verbatim, copied character for character, not \
paraphrased. If no span in the supplied text supports a decision, return \
`abstain` with an empty `evidence`.

Status overrides topic: a rejected or withdrawn modification is `none` however \
material its subject matter would otherwise be.

When genuinely torn between two labels, return the more urgent of the two.
"""


class Triage(BaseModel):
    """What the model must return. The SDK validates against this."""

    label: str = Field(description=f"one of {', '.join(LABELS)}, or {ABSTAIN}")
    clause: str = Field(description="the rubric bullet this decision rests on")
    evidence: str = Field(description="verbatim span from the supplied text")
    confidence: float = Field(ge=0.0, le=1.0)
    second_choice: str | None = Field(
        default=None, description="the next most likely label, if close"
    )


def system_prompt() -> list[dict]:
    """Frozen prefix: instructions + rubric, cached across every record.

    Nothing volatile goes in here — no timestamps, no record ids, no run
    counter. One byte of drift and every subsequent call pays full price.
    """
    return [
        {
            "type": "text",
            "text": f"{INSTRUCTIONS}\n\n---\n\n{RUBRIC.read_text()}",
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        }
    ]


def user_turn(record: Record, index: PrecedentIndex | None, k: int) -> str:
    """The per-record half of the prompt: retrieved precedent, then the item.

    Everything volatile lives here and nothing volatile lives in
    `system_prompt()`. That split is what keeps the rubric prefix cacheable
    while still letting each call carry context chosen for it.
    """
    if index is None or k <= 0:
        return record.as_prompt_block()
    hits = index.search(record, k=k)
    return exemplar_block(hits) + record.as_prompt_block()


def _ground(record: Record, triage: Triage) -> Prediction:
    """Accept the decision only if it is traceable. Otherwise abstain.

    The model is asked to quote. A quote that is not in the source is either a
    paraphrase or an invention, and neither is reviewable — so the label is
    thrown away rather than the evidence. This is the guard that makes the
    output auditable in seconds instead of re-reading the modification.
    """
    label = triage.label if triage.label in (*LABELS, ABSTAIN) else ABSTAIN
    reason = triage.clause

    if label != ABSTAIN:
        # Deliberately the record alone, never the retrieved precedent. A past
        # decision may inform this one; it may not be the evidence for it, or
        # the agent would be free to justify a label by quoting a different
        # modification entirely.
        source = record.as_prompt_block()
        if not triage.evidence.strip():
            label, reason = ABSTAIN, "no evidence span returned"
        elif triage.evidence.strip() not in source:
            label, reason = ABSTAIN, "evidence span not found verbatim in source"

    # A close second choice that is more severe wins: the rubric's error costs
    # are asymmetric, so ties collapse upward rather than toward silence.
    if (
        label in LABELS
        and triage.second_choice in LABELS
        and triage.confidence < 0.6
        and SEVERITY[triage.second_choice] > SEVERITY[label]
    ):
        label, reason = triage.second_choice, f"{reason} (tie broken upward)"

    return Prediction(
        uid=record.uid,
        label=label,
        confidence=triage.confidence,
        evidence=triage.evidence,
        reason=reason,
        classifier=f"llm:{MODEL}",
        raw=triage.model_dump(),
    )


class LlmClassifier:
    """One record, one call. Use `batch()` for the nightly sweep."""

    def __init__(self, client: anthropic.Anthropic | None = None, effort: str = "high",
                 index: PrecedentIndex | None = None, k: int = 3):
        self.client = client or anthropic.Anthropic()
        self.effort = effort
        self.index = index          # None => zero-shot, which is the A/B control
        self.k = k
        self.usage: list[anthropic.types.Usage] = []

    @property
    def name(self) -> str:  # noqa: D401 - overrides the class attribute
        suffix = f"+rag{self.k}" if self.index else ""
        return f"llm:{MODEL}{suffix}"

    def predict(self, records: list[Record]) -> list[Prediction]:
        return [self.predict_one(r) for r in records]

    def predict_one(self, record: Record) -> Prediction:
        response = self.client.messages.parse(
            model=MODEL,
            max_tokens=2048,
            system=system_prompt(),
            messages=[{"role": "user", "content": user_turn(record, self.index, self.k)}],
            output_format=Triage,
            output_config={"effort": self.effort},
        )
        self.usage.append(response.usage)
        return _ground(record, response.parsed_output)

    # ------------------------------------------------------------------
    # Batch: the register sweep is nightly, nobody is waiting on it, and
    # the Batches API is half price. Results come back unordered — key by
    # custom_id, never by position.
    # ------------------------------------------------------------------

    def submit_batch(self, records: list[Record]) -> str:
        batch = self.client.messages.batches.create(
            requests=[
                Request(
                    custom_id=r.uid,
                    params=MessageCreateParamsNonStreaming(
                        model=MODEL,
                        max_tokens=2048,
                        system=system_prompt(),
                        messages=[{"role": "user", "content": user_turn(r, self.index, self.k)}],
                        output_config={
                            "effort": self.effort,
                            "format": {
                                "type": "json_schema",
                                "schema": Triage.model_json_schema(),
                            },
                        },
                    ),
                )
                for r in records
            ]
        )
        return batch.id

    def collect_batch(self, batch_id: str, records: list[Record]) -> list[Prediction]:
        by_uid = {r.uid: r for r in records}
        predictions = []
        for entry in self.client.messages.batches.results(batch_id):
            record = by_uid[entry.custom_id]
            if entry.result.type != "succeeded":
                predictions.append(
                    Prediction(uid=record.uid, label=ABSTAIN, classifier=self.name,
                               reason=f"batch request {entry.result.type}")
                )
                continue
            text = next(b.text for b in entry.result.message.content if b.type == "text")
            predictions.append(_ground(record, Triage.model_validate_json(text)))
        return predictions

    def cost(self) -> float:
        """Dollars spent so far, at list price. Opus 5: $5/$25 per MTok."""
        return sum(
            (u.input_tokens * 5.00
             + (u.cache_creation_input_tokens or 0) * 6.25
             + (u.cache_read_input_tokens or 0) * 0.50
             + u.output_tokens * 25.00) / 1e6
            for u in self.usage
        )


if __name__ == "__main__":
    from .load_private import load

    records, _ = load(os.environ["REGS_WORKBOOK"])
    classifier = LlmClassifier()
    for prediction in classifier.predict(records[:10]):
        print(f"{prediction.uid:12} {prediction.label:8} {prediction.reason}")
    print(f"\n${classifier.cost():.4f}")
