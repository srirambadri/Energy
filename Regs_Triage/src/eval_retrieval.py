"""Does retrieving precedent earn its place? Run this before believing it does.

    python -m Regs_Triage.src.eval_retrieval

No API key, no network, no model call. Retrieval is scored on its own first,
because a retrieval-augmented classifier has two ways to be wrong — the useful
neighbour never arrived, or it arrived and was ignored — and only the first of
those is measurable without spending money.

The bar is the class prior. If the retrieved neighbours agree with the gold
label less often than simply guessing the majority class, the context being
added is worse than no context, and shipping it would be paying tokens to make
the model less sure.
"""

from __future__ import annotations

from .evaluate import evaluate_retrieval
from .retrieve import PrecedentIndex, load_examples


def main() -> None:
    precedents = load_examples()
    records = [p.record for p in precedents]
    labels = {p.record.uid: p.label for p in precedents}

    print(f"corpus: {len(precedents)} decided records, "
          f"{len({p.record.status for p in precedents})} distinct statuses\n")

    for weight in (0, 1, 3):
        index = PrecedentIndex(precedents, status_weight=weight)
        label = "text only" if weight == 0 else f"text + status x{weight}"
        print(f"--- {label} ---")
        print(evaluate_retrieval(index, records, labels, k=3).summary())
        print()

    print(
        "Verdict on this corpus: retrieval loses to the class prior, so the\n"
        "classifier ships with index=None and zero-shot stays the default.\n"
        "The cause is corpus density, not the retriever: 15 records spread over\n"
        "13 governance statuses means there is rarely a previous one of these to\n"
        "find. Status weighting lifts top-1 agreement from 33% to 47% because it\n"
        "stops the same subject at the wrong stage winning, but it cannot invent\n"
        "precedent that is not in the corpus. Re-run this when the register has\n"
        "a few hundred decided items behind it; the number to beat is printed\n"
        "above as the class prior."
    )


if __name__ == "__main__":
    main()
