# extraction-eval

An independent, source-anchored checker for LLM code extraction — built to answer one question honestly: when a model tells you what it found in a file, how do you know it's actually there?

## Why this exists

At work, a pipeline extracts structured data out of legacy source and has the same model that produced the extraction check its own output against a checklist. That catches carelessness. It doesn't catch blindness — a model that never noticed something in the source won't notice it's missing from its own summary either, because it's grading itself against its own read of the file, not the file.

This repo rebuilds that argument on public code so it's shareable: three Claude models (`haiku-4-5`, `sonnet-5`, `opus-5`) read real source files from the installed `anthropic` Python SDK and extract three things — every function's signature, every exception type raised, every config/env value read. Then, separately, `score.py` computes the *actual* answer straight from the file's AST — no LLM involved in scoring, at all — and diffs the model's claim against it. A claim that's really there is a match. A claim that isn't is a fabrication. A real thing the model never mentioned is a miss.

## What I found

|        | Precision | Recall | Cost (this run) |
|--------|-----------|--------|------------------|
| haiku  | 92.7%     | 62.3%  | $0.017 |
| sonnet | 100%      | 98.4%  | $0.087 |
| opus   | 100%      | 98.4%  | $0.158 |

Sonnet and opus are indistinguishable on this corpus — same precision, same recall, zero fabrications, every file. Opus costs 81% more to get there. Haiku is cheapest by far, but it's not efficient, it's just wrong more often — it misses a third of the real functions in the largest file (clustered around a whole group of property methods, not scattered randomly) and attributes things it saw in an `except` clause or a type annotation to `raise`, not just once.

The more interesting finding is about the checker, not the models. The first few runs looked like haiku was the only unreliable one and sonnet/opus were clean. They weren't — the AST scorer had five of its own bugs (dropped keyword-only args, dropped `*args`/`**kwargs`, an unguarded `None`, an over-broad rule that counted `TypeVar` declarations and `__all__` as "config," a schema gap that let three models format the same claim three different ways). Every one of those bugs looked, at first glance, exactly like a model fabrication — until I checked it against the source instead of trusting the diff. Building an independent checker doesn't mean it's automatically correct. It means it's checkable, and it has to survive the same scrutiny it applies to everything else before its verdict is worth anything. That's the actual thesis, and it only showed up because I went and looked.

Full write-ups, including the counterexample that falsified my first theory about haiku's one confirmed error, are in [`findings-first-runs.md`](findings-first-runs.md), [`findings-scorer.md`](findings-scorer.md), and [`findings-cost.md`](findings-cost.md).

**If a search step fails, would you notice?** I added a search step that sends the model only the 5 most relevant pieces of code, and graded against the code itself. On the largest file, the models reported 13–14 of the 14 items search showed them, yet the file has 46. A normal check would have called the system fine. For narrow lookups, search was accurate and about 70% cheaper. Write-up in [`findings-search.md`](findings-search.md).

## Running it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in ANTHROPIC_API_KEY, VOYAGE_API_KEY and LangSmith keys

python3 harness.py     # extracts from all 3 files x 3 models, writes results.json
python3 score.py       # scores results.json against the real AST, prints per-record verdicts + cost

# search vs. whole files
python3 retrieve.py              # shows what the search picks for each question, no Claude calls
python3 harness.py --search      # 9 questions x 3 models x 2 modes, writes results-search.json (~$1.46)
python3 score.py --search        # scores results-search.json, splits every miss into search vs. model
```

The search step uses Voyage (`voyage-code-3`) to turn code into numbers. Without a payment method on the Voyage account, its rate limit is too low for this corpus; with one, the free token allowance still covers it.

`harness.py` makes real API calls (a few cents at these token counts); `score.py` re-scores whatever's already in `results.json` for free, so it's the one to iterate on.

## What's here

- `harness.py` — extraction schema, prompt, and the per-(model, file) call, traced with LangSmith
- `score.py` — the AST-based scorer: real ground truth + matched/fabricated/missed + cost
- `results.json` — one saved extraction record per (model, file)
- `retrieve.py` — search step: cuts files into pieces at function/class boundaries, scores them against a question, keeps the top 5
- `tasks.py` — search comparison: the nine questions (3 "list everything", 6 narrow) and where each answer lives
- `results-search.json` — search comparison records, each with the line ranges the model was shown
- `findings-first-runs.md` / `findings-scorer.md` / `findings-cost.md` / `findings-search.md` — what each build session actually found, written as I found it, bugs included

## Scope

Three files, one SDK, three models — small on purpose, so every claim in the findings docs is something I could and did check by hand against the source. This is built on the raw Anthropic SDK plus real LangSmith tracing, not the LangChain framework — there's no `langchain` import anywhere in here, and I'm not going to imply otherwise.

There's no LLM-judge layer (planned, never built). I didn't build it because I didn't need it: all three categories here — functions, exceptions raised, config reads — turned out to be fully checkable against the AST once the ground truth was actually correct. A judge layer earns its place the day a category shows up that's genuinely a matter of interpretation, not structure. That day hasn't come in this corpus.
