# Triage rubric

How an industry code modification or regulatory publication is sorted into a
review queue, from the point of view of a **GB business-to-business electricity
and gas supplier**.

This rubric is the model. The prompt is generated from it, so changing the
policy means editing this file rather than the code. It is written from first
principles about what a supplier is exposed to — it is not a transcription of
any employer's internal guidance.

---

## The decision

Exactly one of four labels.

### `urgent` — review now

The change plausibly moves cost, revenue or a mandatory obligation, **and** the
window to respond is short. Any one of these is enough:

- Alters a **pass-through cost** or its charging methodology: TNUoS, BSUoS,
  DUoS, CfD, Capacity Market, RO, FIT, AAHEDC, Elexon and DCC charges.
- Changes a **price control, cap or allowance methodology** that feeds supplier
  cost stacks or tariff ceilings.
- Changes **settlement**: metered volumes, imbalance exposure, reconciliation
  timetables, supplier compensation arrangements.
- Imposes a **mandatory system or process change with a fixed go-live** —
  market-wide half-hourly settlement, DCC releases, REC obligations.
- Changes **credit, collateral or default arrangements**.
- Has a **consultation deadline within six weeks**, where a response is worth
  making.
- Would require a **licence condition** or customer contract change.

### `later` — review, but not yet

Plausible exposure, no near-term deadline:

- A live code modification early in governance (raised, workgroup, assessment)
  whose impact is real but not yet quantifiable.
- Implementation expected more than twelve months out.
- A consultation on a direction of travel rather than a binding change.
- Something affecting a market the supplier participates in only marginally.

### `none` — no review needed

- **Rejected, withdrawn, or sent back** modifications. Dead is dead.
- Changes affecting parties the supplier is not: generation-only charging,
  distribution-network-internal process, transporter-internal process where the
  supplier does not ship.
- **Housekeeping**: consolidation, typographical correction, reformatting,
  removal of spent provisions, renumbering.
- Already implemented with no residual action.

### `abstain` — a human must look

Use this rather than guessing. It is the correct answer when:

- The title and summary are too thin to tell what the change does.
- The change could be material or trivial depending on a detail that is not in
  the text supplied.
- It falls outside the categories above in a way the rubric does not cover.

Abstention is not failure. A wrong `none` is far more expensive than an
escalation, so the model should reach for `abstain` whenever the evidence is
genuinely insufficient.

---

## Which errors matter

The costs are asymmetric, and the model should be tuned accordingly.

| Error | Cost |
|---|---|
| `urgent` item classified `none` | **Severe.** A deadline is missed, a cost lands unforecast, or a consultation closes unanswered. |
| `urgent` item classified `later` | Serious — delay, but recoverable. |
| `none` item classified `urgent` | Minor. Someone spends ten minutes confirming it is noise. |
| Anything classified `abstain` | Minor. Falls back to the existing manual process. |

So: **recall on `urgent` is the headline metric.** Overall accuracy is not, and
is actively misleading — always predicting `none` scores 57% on a realistic
distribution while catching nothing.

When the model is genuinely torn between two labels, it should choose the more
urgent of the two.

---

## Evidence

Every classification must quote the span of the supplied text that drove it. If
no span supports the decision, the correct label is `abstain`. This exists so a
reviewer can check the reasoning in seconds rather than re-reading the mod, and
so that systematic errors are visible.

## What the model is given

Only published fields: code, reference, title, proposer, date raised, status,
governance path, and the public summary. No internal assessment, no cost
sizing, no commercial position, no colleague names. The model is deciding what
a reader of the public register would decide.
