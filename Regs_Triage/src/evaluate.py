"""Scoring, arranged around the error that actually costs money.

Recall on `urgent` leads. Accuracy is reported but deliberately demoted: on this
distribution, always answering `none` scores 57% and catches nothing.

Abstentions are excluded from accuracy and counted separately — a model that
abstains on everything is useless, but one that abstains on the genuinely
ambiguous 10% is better than one that guesses.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .records import ABSTAIN, LABELS, Prediction, Record


@dataclass
class Report:
    classifier: str
    n: int
    n_scored: int
    n_abstained: int
    accuracy: float
    urgent_recall: float
    urgent_precision: float
    missed_urgent: list[str] = field(default_factory=list)
    severe_misses: list[str] = field(default_factory=list)   # urgent called none
    per_class: dict = field(default_factory=dict)
    confusion: dict = field(default_factory=dict)
    macro_f1: float = 0.0

    def to_dict(self) -> dict:
        from dataclasses import asdict
        return asdict(self)

    def summary(self) -> str:
        lines = [
            f"{self.classifier}",
            f"  urgent recall     {self.urgent_recall:6.1%}   <- the metric that matters",
            f"  urgent precision  {self.urgent_precision:6.1%}",
            f"  severe misses     {len(self.severe_misses):6d}   (urgent called none)",
            f"  macro F1          {self.macro_f1:6.3f}",
            f"  accuracy          {self.accuracy:6.1%}   (of {self.n_scored} scored)",
            f"  abstained         {self.n_abstained:6d}",
        ]
        return "\n".join(lines)


def evaluate(predictions: list[Prediction], labels: dict[str, str],
             records: list[Record] | None = None) -> Report:
    by_uid = {r.uid: r for r in (records or [])}
    truth_pred = [(labels[p.uid], p.label, p.uid) for p in predictions if p.uid in labels]

    abstained = [t for t in truth_pred if t[1] == ABSTAIN]
    scored = [t for t in truth_pred if t[1] != ABSTAIN]

    correct = sum(1 for truth, pred, _ in scored if truth == pred)
    accuracy = correct / len(scored) if scored else 0.0

    confusion = defaultdict(Counter)
    for truth, pred, _ in truth_pred:
        confusion[truth][pred] += 1

    per_class = {}
    f1s = []
    for label in LABELS:
        tp = sum(1 for t, p, _ in scored if t == label and p == label)
        fp = sum(1 for t, p, _ in scored if t != label and p == label)
        fn = sum(1 for t, p, _ in scored if t == label and p != label)
        recall = tp / (tp + fn) if tp + fn else 0.0
        precision = tp / (tp + fp) if tp + fp else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"support": tp + fn, "precision": round(precision, 4),
                            "recall": round(recall, 4), "f1": round(f1, 4)}
        f1s.append(f1)

    missed = [uid for t, p, uid in truth_pred if t == "urgent" and p != "urgent"]
    severe = [uid for t, p, uid in truth_pred if t == "urgent" and p == "none"]

    return Report(
        classifier=predictions[0].classifier if predictions else "",
        n=len(truth_pred),
        n_scored=len(scored),
        n_abstained=len(abstained),
        accuracy=round(accuracy, 4),
        urgent_recall=round(per_class["urgent"]["recall"], 4),
        urgent_precision=round(per_class["urgent"]["precision"], 4),
        missed_urgent=[by_uid[u].title[:90] if u in by_uid else u for u in missed],
        severe_misses=[by_uid[u].title[:90] if u in by_uid else u for u in severe],
        per_class=per_class,
        confusion={k: dict(v) for k, v in confusion.items()},
        macro_f1=round(sum(f1s) / len(f1s), 4),
    )


@dataclass
class RetrievalReport:
    """Retrieval scored on its own, before anything is credited to the model.

    A retrieval-augmented classifier has two ways to be wrong and they need
    separating: the passage never arrived, or it arrived and the model ignored
    it. End-task accuracy alone cannot tell those apart, so the first number
    here is about the neighbourhood the retriever returns, not about labels the
    model produced.
    """

    k: int
    n: int
    label_match_at_k: float      # share of retrieved precedents sharing the gold label
    top1_match: float            # share of queries whose nearest precedent matches
    any_match_at_k: float        # share with at least one same-label precedent
    empty: int                   # queries that retrieved nothing at all
    baseline_prior: float        # what the majority class alone would give you

    def summary(self) -> str:
        lift = self.label_match_at_k - self.baseline_prior
        return "\n".join([
            f"retrieval @k={self.k}  (n={self.n})",
            f"  label match@k     {self.label_match_at_k:6.1%}   <- the metric that matters",
            f"  top-1 match       {self.top1_match:6.1%}",
            f"  any match@k       {self.any_match_at_k:6.1%}",
            f"  class prior       {self.baseline_prior:6.1%}   (majority label share)",
            f"  lift over prior   {lift:+6.1%}",
            f"  empty retrievals  {self.empty:6d}",
        ])


def evaluate_retrieval(index, records: list[Record], labels: dict[str, str],
                       k: int = 3) -> RetrievalReport:
    """Leave-one-out: every record queries a corpus that excludes itself.

    Without the exclusion each item retrieves its own decision and scores 100%,
    which measures nothing except that the index can find what it was given.
    """
    matches, top1, any_match, empty = [], 0, 0, 0
    for record in records:
        gold = labels.get(record.uid)
        if gold is None:
            continue
        hits = index.search(record, k=k, exclude_uid=record.uid)
        if not hits:
            empty += 1
            continue
        hit_labels = [p.label for p, _ in hits]
        matches.extend(1 if lab == gold else 0 for lab in hit_labels)
        top1 += int(hit_labels[0] == gold)
        any_match += int(gold in hit_labels)

    n = sum(1 for r in records if r.uid in labels)
    prior = (Counter(labels[r.uid] for r in records if r.uid in labels)
             .most_common(1)[0][1] / n) if n else 0.0
    return RetrievalReport(
        k=k,
        n=n,
        label_match_at_k=round(sum(matches) / len(matches), 4) if matches else 0.0,
        top1_match=round(top1 / n, 4) if n else 0.0,
        any_match_at_k=round(any_match / n, 4) if n else 0.0,
        empty=empty,
        baseline_prior=round(prior, 4),
    )


def cross_validate(builder, records: list[Record], labels: dict[str, str],
                   folds: int = 5, seed: int = 7) -> Report:
    """Stratified k-fold, so a 20-item class does not vanish from a fold."""
    import random

    buckets = defaultdict(list)
    for record in records:
        buckets[labels[record.uid]].append(record)
    rng = random.Random(seed)
    for bucket in buckets.values():
        rng.shuffle(bucket)

    assignment: dict[str, int] = {}
    for bucket in buckets.values():
        for i, record in enumerate(bucket):
            assignment[record.uid] = i % folds

    predictions: list[Prediction] = []
    for fold in range(folds):
        train = [r for r in records if assignment[r.uid] != fold]
        test = [r for r in records if assignment[r.uid] == fold]
        if not test:
            continue
        predictions.extend(builder().fit(train, labels).predict(test))
    return evaluate(predictions, labels, records)


def stability(runs: list[list[Prediction]]) -> dict:
    """How often repeated runs on the same input return the same label.

    Cheap to measure, rarely measured, and the first thing worth knowing about a
    non-deterministic classifier before anyone relies on it.
    """
    if len(runs) < 2:
        return {"runs": len(runs), "note": "need at least two runs"}
    by_uid = defaultdict(list)
    for run in runs:
        for prediction in run:
            by_uid[prediction.uid].append(prediction.label)
    stable = sum(1 for labels_ in by_uid.values() if len(set(labels_)) == 1)
    churned = {uid: Counter(v).most_common()
               for uid, v in by_uid.items() if len(set(v)) > 1}
    return {
        "runs": len(runs),
        "items": len(by_uid),
        "fully_stable": stable,
        "stability_rate": round(stable / len(by_uid), 4) if by_uid else 0.0,
        "churned": churned,
    }


def write_report(reports: list[Report], path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps([r.to_dict() for r in reports], indent=1))
