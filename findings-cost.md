# The cost comparison — cost vs. fidelity across the corpus

## TL;DR

Combined the AST scorer's verified accuracy numbers with real per-call token cost
(`ExtractionRecord` already captured `input_tokens`/`output_tokens`; this
session just priced them against Anthropic's live rate table and summed
by model). One clear recommendation falls out:

| Model | Cost | Precision | Recall | Cost / correct match |
|---|---|---|---|---|
| haiku  | $0.017 | 92.7%  | 62.3% | $0.00045 |
| sonnet | $0.087 | 100%   | 98.4% | $0.00146 |
| opus   | $0.158 | 100%   | 98.4% | $0.00264 |

**Sonnet and opus are tied on accuracy — identical precision, identical
recall, identical zero fabrications — but opus costs 81% more for that
same result.** Opus is even more token-efficient than sonnet on output
(3,059 vs. 5,481 output tokens for the same corpus), but its per-token
output rate is 2.5x sonnet's, so the conciseness doesn't close the gap.
On this corpus, there's no accuracy reason to pick opus over sonnet.
Haiku is by far the cheapest per correct match, but that's because it's
cheap absolutely, not because it's efficient — it misses over a third of
real functions on the largest file and still fabricates, which the AST scorer already
established isn't a prompting gap. Cheapest-per-match is not the same
question as "acceptable to deploy."

## Where the numbers come from

Pricing pulled from Anthropic's live docs
(`platform.claude.com/docs/en/about-claude/pricing`), base rates, no
caching or batch discount (the harness doesn't use either):

| Model | Input $/MTok | Output $/MTok |
|---|---|---|
| haiku  | $1 | $5  |
| sonnet | $2 | $10 |
| opus   | $5 | $25 |

Per-model totals, summed across all 9 (model × file) extraction calls in
`results.json`, verified independently against `score.py`'s own
`_run_cost`:

| Model | Input tokens | Output tokens | Cost |
|---|---|---|---|
| haiku  | 12,588 | 868   | $0.0169 |
| sonnet | 16,341 | 5,481 | $0.0875 |
| opus   | 16,341 | 3,059 | $0.1582 |

Fidelity numbers (precision/recall, matched counts) are the AST scorer's, unchanged —
this session didn't re-derive them, just joined them to cost by model
name.

## Reading this

This corpus is tiny — 9 calls, a few thousand tokens each — so the
absolute dollar amounts here don't generalize to production volume. What
does generalize is the *shape* of the result: sonnet and opus produced
byte-for-byte identical fidelity on every file in this corpus, at every
category, and that tie held regardless of which file was easy or hard.
Opus's extra cost bought nothing measurable here. That's exactly the kind
of finding a cost-vs-fidelity check is supposed to surface and a
self-reported cost/quality claim wouldn't: not "opus is better because
it's the bigger model," but "opus and sonnet are indistinguishable on
this task, so cost should decide it."

Haiku's cost-per-match number looks best in isolation and is the reason
to distrust a single collapsed metric — the first runs and the AST scorer already spent a lot of
effort establishing that haiku's errors are real, confirmed by hand
against source, and not fixable by more prompting. A report that led with
cost-per-match alone would have recommended the model already shown to be
the least reliable one in the corpus. Cost and fidelity have to be read
together, not compressed into one score — same principle as the first runs' original
complaint about a single aggregate number hiding which model did what.
