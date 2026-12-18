"""Baselines the LLM has to beat.

Shipping an LLM classifier without these is how you end up paying per token for
something a logistic regression does for free. Three of them:

  majority     always the most common class
  structural   the code-reference pattern only, no text understanding
  tfidf        TF-IDF over title and summary into logistic regression

The first two exist to show how high accuracy climbs while catching nothing.
On a realistic distribution both reach ~57% accuracy and 0% recall on urgent.
"""

from __future__ import annotations

from collections import Counter

from .records import LABELS, Prediction, Record


class MajorityBaseline:
    name = "majority"

    def fit(self, records: list[Record], labels: dict[str, str]):
        self.label = Counter(labels[r.uid] for r in records).most_common(1)[0][0]
        return self

    def predict(self, records: list[Record]) -> list[Prediction]:
        return [Prediction(uid=r.uid, label=self.label, classifier=self.name,
                           reason="most common class in training data")
                for r in records]


class StructuralBaseline:
    """Uses only whether the title carries a code reference (P412, CMP444, …).

    Included because that pattern is the strongest non-semantic signal in the
    data: code modifications skew to later/none, while policy and consultation
    items carry no reference and skew urgent. A model can score respectably on
    that alone, which is worth knowing before crediting it with understanding.
    """

    name = "structural"

    def fit(self, records: list[Record], labels: dict[str, str]):
        self.rule = {}
        for has_ref in (True, False):
            subset = [labels[r.uid] for r in records if r.has_reference == has_ref]
            self.rule[has_ref] = (
                Counter(subset).most_common(1)[0][0] if subset else LABELS[-1]
            )
        return self

    def predict(self, records: list[Record]) -> list[Prediction]:
        return [Prediction(uid=r.uid, label=self.rule[r.has_reference],
                           classifier=self.name,
                           reason=f"has_reference={r.has_reference}")
                for r in records]


class TfidfBaseline:
    """TF-IDF over title + summary into multinomial logistic regression.

    class_weight='balanced' because the classes are skewed and the rare class is
    the one that matters.
    """

    name = "tfidf"

    def __init__(self, C: float = 1.0):
        self.C = C

    @staticmethod
    def _text(record: Record) -> str:
        parts = [record.title, record.summary or "", record.status or "",
                 record.code or "", record.change_type or ""]
        return " \n ".join(p for p in parts if p)

    def fit(self, records: list[Record], labels: dict[str, str]):
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline

        self.model = make_pipeline(
            TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True,
                            strip_accents="unicode", stop_words="english"),
            LogisticRegression(max_iter=2000, C=self.C, class_weight="balanced"),
        )
        self.model.fit([self._text(r) for r in records], [labels[r.uid] for r in records])
        return self

    def predict(self, records: list[Record]) -> list[Prediction]:
        texts = [self._text(r) for r in records]
        predicted = self.model.predict(texts)
        probabilities = self.model.predict_proba(texts)
        classes = list(self.model.classes_)
        return [
            Prediction(uid=r.uid, label=str(p), classifier=self.name,
                       confidence=float(probs[classes.index(p)]),
                       reason="tf-idf + logistic regression")
            for r, p, probs in zip(records, predicted, probabilities)
        ]


BASELINES = {
    "majority": MajorityBaseline,
    "structural": StructuralBaseline,
    "tfidf": TfidfBaseline,
}
