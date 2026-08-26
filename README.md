# Vera Bot — magicpin AI Challenge Submission

## Approach

The bot is a stateful FastAPI service implementing the 5-endpoint contract (`/v1/context`,
`/v1/tick`, `/v1/reply`, `/v1/healthz`, `/v1/metadata`) described in `challenge-testing-brief.md`.
Message composition is LLM-backed (Groq, `openai/gpt-oss-120b`), but the LLM's role is
deliberately narrowed to *copy generation* — every structural decision that can be derived
deterministically from the inputs is enforced in code, not left to model judgment:

- **`TRIGGER_KIND_META`** — a routing table mapping each of the ~26 trigger kinds to an
  enforced CTA shape (`open_ended` / `binary` / `multi_choice_slot`) and a one-line framing
  hint (citation framing for research digests, slot-offering for bookings, curiosity framing
  for competitor signals, etc.). CTA shape is set in code after the LLM call returns, not
  trusted to the prompt alone.
- **`send_as` is derived, not generated** — `merchant_on_behalf` whenever `customer_id` is
  present, `vera` otherwise. Zero ambiguity, zero LLM judgment call.
- **`resolve_trigger_payload()`** replaces internal IDs (e.g. a digest item's `top_item_id`)
  with the actual human-readable object before the LLM ever sees them, and `strip_internal_ids()`
  is a regex safety net afterward — internal identifiers should never reach a merchant or
  customer, by construction rather than by instruction alone.
- **Suppression-key dedup + expiry filtering** in `/v1/tick` — a trigger is only acted on once
  per suppression key, and expired triggers are silently dropped. Restraint (returning fewer
  actions than available triggers) is treated as a feature, not a gap.
- **`/v1/reply`** uses fast, deterministic pre-filters for auto-reply detection (3-in-a-row
  match → end) and hostile-keyword short-circuiting (no LLM call needed to end a conversation
  gracefully), falling through to a context-grounded LLM call for genuine replies — including
  immediate escalation to action mode on a clear commitment signal, and staying on-mission
  through an off-topic tangent.
- **Engagement levers are named and mandated explicitly** in the composer prompt (specificity,
  loss aversion, social proof against category peer_stats, effort externalization, curiosity,
  reciprocity, asking the merchant a genuine question, single binary commitment) — social proof
  and "asking the merchant" were the two levers case-studies.md and engagement-research.md
  identified as underused by production Vera, so they're called out explicitly rather than left
  implicit.

## Tradeoffs

- **Rule-based CTA/send_as over LLM judgment.** Costs some flexibility (a genuinely unusual
  trigger might warrant a CTA shape outside the table) but buys total consistency and
  eliminates an entire class of failure mode we hit early on (the model defaulting to binary
  CTAs even for pure-information triggers).
- **Mandatory merchant-specific anchor, even when the trigger doesn't naturally need one.**
  This measurably improved Merchant Fit scoring, but risks reading as slightly bolted-on for
  triggers with no organic tie to commercial details (e.g. a compliance notice mentioning
  subscription days-remaining). We prioritized *some* personalization anchor over none, but
  this is the softest edge of the current design.
- **8s per-attempt / 20s hard-ceiling timeouts on the LLM call.** Chosen to stay safely inside
  the 30s `/v1/tick` budget even under concurrent load, at the cost of occasionally dropping a
  trigger to a plain fallback message rather than retrying longer. Discovered via testing a
  second category (pharmacies) under back-to-back load — the original unbounded call could hang
  indefinitely with no exception raised, which local single-category testing never surfaced.
- **Groq `gpt-oss-120b` over a larger frontier model**, for latency/cost reasons given the
  volume of calls a live tick-based service generates. Traded some ceiling on nuanced
  voice-matching for reliable turnaround inside the response budget.

## What additional context would have helped most

- **More worked case studies per underused lever** — case-studies.md's 10 examples are
  excellent for the "core" composition mechanics, but only lightly cover social-proof and
  ask-the-merchant framing, which is exactly where our own testing showed the most score
  volatility (Merchant Fit and Engagement moved the most across iterations, with the least
  clear signal on what "great" looks like for those two dimensions specifically).
- **A larger canonical test set with resolved ground-truth scores** would have let us
  distinguish real regressions from single-sample LLM-judge noise much faster — several
  iterations in this build were spent re-confirming whether a score change was signal or
  noise on a 2-3 sample local judge run.
- **Explicit guidance on how heavily to weight a trigger-topical anchor vs. a purely
  commercial one** (offer/subscription) when satisfying Merchant Fit would have resolved the
  one tradeoff above with more confidence than empirical trial and error allowed locally.