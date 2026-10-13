# The AST scorer — findings from the deterministic checker

## TL;DR

Built an independent, AST-based checker to verify LLM code-extraction
claims against real source, instead of trusting a model to grade its own
output — the same self-check flaw this whole project exists to replace.
Most of what first looked like model failures turned out to be bugs in
the checker itself; the checker had to survive the same scrutiny it was
applying to the models before any verdict meant anything. Five such bugs
found and fixed. What was left after that:

| Model  | Matched | Fabricated | Missed | Precision | Recall |
|---|---|---|---|---|---|
| haiku  | 38 | 3 | 23 | 92.7% | 62.3% |
| sonnet | 60 | 0  | 1  | 100%  | 98.4% |
| opus   | 60 | 0  | 1  | 100%  | 98.4% |

Sonnet and opus: zero fabrications anywhere in the three-file corpus;
their single remaining gap is a spec ambiguity (whether a type-checking
`@overload` stub counts as "a function"), not an extraction failure. A
one-line prompt clarification, not a model problem. Haiku: real, confirmed
errors that survived hand-verification against the source — attributing
existence from textual proximity rather than the actual `def`/`raise`
relationship, and missing roughly a third of real functions on the
largest file in clusters, not scattered randomly. Not a prompting gap:
the same category of "be more literal" fix already failed to move haiku
on this exact kind of error once, in the first runs.

## Background

The first runs could only say haiku's function count on `_exceptions.py` (20) looked
suspiciously different from sonnet and opus (5 each) — same category of fix
that resolved the config-reads gap (be more literal, don't infer) had zero
effect on haiku here, which looked like a real, not-prompt-fixable gap. This
session builds the independent AST-based checker to settle it with certainty instead
of by eye. Getting there required fixing two bugs first — one in the
extraction schema, one in the scorer's own ground truth — before the numbers
could be trusted at all.

## Bug 1 — the schema never pinned down a string convention

First real run, comparing each model's claimed `(name, params)` against
`real_functions`'s AST-derived set, came back with **zero matches for every
model**, for two different reasons:

- **haiku** qualified every name with its class (`APIConnectionError.__init__`),
  while `real_functions` — `ast.walk()` flattening the tree with no concept
  of the enclosing class — only ever produces bare `__init__`.
- **sonnet** kept full parameter declarations (`'message: str'`,
  `'*'`, `'body: object | None'`), while the AST side extracts bare arg
  names.

Neither model was "wrong" — the extraction schema (`FunctionRecord`) typed
`name` and `parameters` as bare `str` / `list[str]` with no constraint on
content, and the prompt said "every function's name and parameters" without
ever specifying the string shape. Three models resolved that silence three
different ways. Fixed by adding `Field(description=...)` to `FunctionRecord`
telling the model explicitly: bare identifier, no class qualifier, no type
annotation or default. Rerunning the harness produced clean bare names and
bare params across all three models — confirmed by inspecting `results.json`
directly, not just by the scorer's output.

## Bug 2 — the AST walk silently dropped keyword-only parameters

Second run, same file, produced a new symptom: **haiku, sonnet, and opus all
had byte-identical `fabricated` and `missed` sets.** Three independently-run
models converging on the exact same wrong answer is not what model
disagreement looks like — it's what a ground-truth bug looks like.

`real_functions` built its parameter tuple from `node.args.args` only:

```python
tuple(a.arg for a in node.args.args if a.arg != "self")
```

`node.args.args` covers positional-or-keyword parameters. It does not cover
`node.args.kwonlyargs` — everything after a bare `*` — and `_exceptions.py`
uses that pattern throughout, e.g.
`APIStatusError.__init__(self, message, *, response, body)`. The AST walk
was reporting that signature as `('message',)`, silently dropping `response`
and `body`, while every model correctly reported all three. Ground truth was
wrong, not the models. Fixed by extending the comprehension to
`node.args.args + node.args.kwonlyargs`.

## Clean result: functions on `_exceptions.py`

With both bugs fixed:

- **sonnet: 5/5 matched, 0 fabricated, 0 missed.**
- **opus: 5/5 matched, 0 fabricated, 0 missed.**
- **haiku: 5/5 matched, 1 fabricated (`('__init__', ())`), 0 missed.**

Confirmed by hand against the actual source: exactly five classes in
`_exceptions.py` define a literal `__init__` —  `APIError`,
`APIResponseValidationError`, `APIStatusError`, `APIConnectionError`,
`APITimeoutError` — matching the matched set exactly. Every other exception
class inherits `__init__` with no override. Sonnet and opus are provably
correct on this file. Haiku claims one extra.

## The phantom `__init__`

Haiku's raw claim list for `_exceptions.py`, in order:

```
['message', 'request', 'body']     → APIError
['response', 'body', 'message']    → APIResponseValidationError
[]                                  → (phantom)
['message', 'response', 'body']    → APIStatusError
['message', 'request']             → APIConnectionError
['request']                        → APITimeoutError
```

The phantom sits third — the exact file position of `APIWebhookValidationError`,
whose entire body is `pass`. First hypothesis: haiku picked up the nearest
parent's `__init__` (`APIWebhookValidationError(APIError)`, and `APIError`
does define one). That doesn't hold up on its own: if haiku were copying the
parent's signature, the claimed params would be `('message', 'request',
'body')`, not `()`.

Second, sharper hypothesis: any pass-only class whose parent defines its own
`__init__` gets a phantom entry. Falsified by a direct counterexample in the
same file: `InternalServerError(APIStatusError)` is structurally identical —
literal `pass` body, parent one level up with a real `__init__` — and it was
**not** flagged. 13 other `APIStatusError` subclasses in this file satisfy
the same "parent has `__init__`" condition and none of them produced a
phantom entry either.

What actually distinguishes `APIWebhookValidationError` is position, not
structure: it's sandwiched directly between two classes that each define
their own `__init__` in the source (`APIResponseValidationError` right
before, `APIStatusError` right after). `InternalServerError` sits at the
tail of a long, uniform run of a dozen near-identical
`class X(APIStatusError): status_code = N` siblings, none of which have an
`__init__`. The best-supported read is a single, context-proximity-driven
slip, not a consistent (if wrong) rule being applied. That's a weaker
finding than "haiku confuses inheritance" would have been — a consistent
wrong heuristic is at least predictable. This looks like isolated
inconsistency tied to local surrounding text, which is harder to guard
against with prompting alone.

## Reading this — functions only (mid-session checkpoint)

The scorer needed two rounds of real debugging — a schema ambiguity and an
AST bug — before its output could be trusted, and both bugs manifested as
identical-looking failures across all three models, which is itself the
tell that distinguishes a ground-truth bug from genuine model disagreement:
independent models don't converge on the same wrong answer by coincidence.
Once both were fixed, the result is unambiguous: sonnet and opus are
verifiably correct on this file's functions, and haiku's single error is
real, confirmed against the source, and not explained by the first (or
second) plausible story — which is a more useful and more honest result
than the first runs' "haiku's number looks off" could ever have been on its own.

Scope at that point: functions only, one file. The sections below extend the
same scorer to `exceptions_raised` and `config_reads`, across the full
three-file corpus (`_exceptions.py`, `_constants.py`, and the much larger
`_response.py`), and catch two more ground-truth bugs of the same shape as
the kwonlyargs one above.

## `exceptions_raised`: same pattern, new category

`real_exceptions` walks `ast.Raise` nodes and resolves `node.exc` to a type
name (`ast.Call`/`ast.Name`/`ast.Attribute` shapes). Once resolved, `_response.py`
gave the first non-trivial exceptions data in the corpus (`_exceptions.py`
defines the hierarchy but never raises any of it; `_constants.py` has no
control flow at all): 6 real raised types, and sonnet/opus hit 6/6 clean.

Haiku fabricated `httpx.StreamConsumed`, `Exception`, and (in an earlier run)
`BaseException` — confirmed by hand that none of these are ever raised in the
file; all three appear only in `except` clauses or, for `BaseException`, a
`type[BaseException] | None` type annotation on `__exit__`/`__aexit__`. Same
failure shape in every case: haiku counts an exception type as "raised" if
it's textually present anywhere in the file, not specifically inside a
`raise`. This reproduced (in kind, not in exact identity) across two
independent runs, which argues it's a real pattern and not sampling noise.

## `config_reads`: two ground-truth bugs, one real cross-validated finding

**Bug: missing `None` guard.** `real_configs` called `_config_name(node)` on
every `ast.Call` in the file and added the result unconditionally — for any
call that wasn't `os.getenv`/`os.environ.get` (i.e. nearly every call in the
file), `_config_name` returns `None`, and `None` was landing in the ground
truth set as if it were a real config name. Same missing-guard shape as a
latent bug in `real_exceptions` (line `found.add(name)` sitting outside the
`if name is not None:` block) — `_response.py` just never triggered it there
because it has no bare re-raises. Fixed by only adding non-`None` results.

**Scope gap: module-level `Assign` is too broad a rule.** The literal rule
("any top-level `NAME = value` counts") correctly finds real constants but
also catches things that are assignments without being configuration:
`_response.py`'s `P = ParamSpec("P")` / `R = TypeVar("R")` /
`_T = TypeVar("_T")` etc., and `_exceptions.py`'s `__all__ = [...]`. Neither
is config; both are Python-idiom module-level assignments. Fixed by skipping
assignments whose value is a `TypeVar`/`ParamSpec` call, and separately
skipping any dunder-named target (`__all__`, and by the same rule
`__version__`, `__author__`, etc. if they show up later) — one general rule
instead of accumulating a special case per file.

**The finding underneath the bugs, once both were fixed:** `_constants.py`
reproduces the first runs' result exactly, now with certainty instead of by
eye — sonnet and opus both match all 10 real constants precisely; haiku's
`config_reads` claim for this file is still empty. That's the same haiku=0
gap the first runs found before any of this session's fixes existed, unmoved by every
intervening prompt and schema change. `_response.py` and `_exceptions.py`
both have zero real config reads, and all three models correctly reported
empty sets for both — independently verified by checking `real_configs()`'s
output against every model's raw claim directly, not just the diffed
result.

## A third AST-completeness bug, caught by fact-checking a "fabrication"

Before trusting a "sonnet and opus fabricated `wrapped`" result, checked it
against the source instead of taking the scorer's label at face value —
worth doing on principle in this file specifically, since four separate
prior findings in this doc turned out to be ground-truth bugs wearing a
model-failure costume. This one was a fifth: every real `wrapped` in
`_response.py` is defined as `def wrapped(*args: P.args, **kwargs: P.kwargs)`.
Sonnet and opus reported `('wrapped', ('args', 'kwargs'))` — correct.
`real_functions` was wrong: it only ever read `node.args.args` and
`node.args.kwonlyargs`, never `node.args.vararg`/`node.args.kwarg`, so it
reported `('wrapped', ())` for a function that genuinely takes `*args,
**kwargs`. Fixed by including both fields. This resolved both the
"fabricated" and the "missed" `wrapped` entries at once, since they were two
symptoms of the same one ground-truth gap, not two separate model mistakes.

**One remaining discrepancy, and it's a spec ambiguity, not a bug.**
`_response.py` has three literal `def parse` statements in one class: two
`@overload`-decorated type-checking stubs (`...` bodies, never actually
executed) and the real implementation. `ast.walk()` correctly counts all
three as literal `def`s per the prompt's own stated rule ("a function counts
only if this file contains a literal `def` statement for it") — so ground
truth includes the zero-arg overload stub. All three models declined to
report it, which reads as defensible behavior (a stub with no runtime body
arguably isn't "a function" in any sense that matters), not a shared
comprehension failure — the prompt never said how to treat `@overload`
stubs one way or the other. Left as-is rather than "fixed," since fixing
which way requires a product decision, not a code change.

## Results across the full corpus, verified numbers

Computed directly from `score.py`'s own scorers (not eyeballed from printed
output), matched/fabricated/missed summed across all three categories per
(model, file):

| Model | File | Matched | Fabricated | Missed | Precision | Recall | Clean |
|---|---|---|---|---|---|---|---|
| haiku  | `_exceptions.py` | 5  | 1 | 0  | 83.3%  | 100%  | ✗ |
| sonnet | `_exceptions.py` | 5  | 0 | 0  | 100%   | 100%  | ✓ |
| opus   | `_exceptions.py` | 5  | 0 | 0  | 100%   | 100%  | ✓ |
| haiku  | `_constants.py`  | 0  | 0 | 10 | n/a    | 0%    | ✗ |
| sonnet | `_constants.py`  | 10 | 0 | 0  | 100%   | 100%  | ✓ |
| opus   | `_constants.py`  | 10 | 0 | 0  | 100%   | 100%  | ✓ |
| haiku  | `_response.py`   | 33 | 2 | 13 | 94.3%  | 71.7% | ✗ |
| sonnet | `_response.py`   | 45 | 0 | 1  | 100%   | 97.8% | ✗ |
| opus   | `_response.py`   | 45 | 0 | 1  | 100%   | 97.8% | ✗ |

**Whole-corpus rollup per model:**

| Model | Matched | Fabricated | Missed | Precision | Recall |
|---|---|---|---|---|---|
| haiku  | 38 | 3 | 23 | 92.7% | 62.3% |
| sonnet | 60 | 0 | 1  | 100%  | 98.4% |
| opus   | 60 | 0 | 1  | 100%  | 98.4% |

Sonnet and opus are indistinguishable from each other everywhere in this
corpus, and their only shortfall is the `@overload`-stub ambiguity above —
not a fabrication anywhere, once the ground truth itself was fully correct.
Haiku's gaps are not ground-truth artifacts (checked by hand, repeatedly,
throughout this doc) — they're real: a phantom `__init__`, exception types
attributed from `except`/annotation context rather than `raise`, an entire
category of config reads missed outright on one file, and roughly a third
of real functions missed on the largest file, clustered around simple
property-style getters rather than scattered randomly.

## Reading this — overall

Every fabrication this session initially attributed to a model turned out,
on inspection, to split into two very different categories: five were
actually ground-truth bugs in the scorer itself (class-qualified names,
annotated params, dropped kwonlyargs, dropped vararg/kwarg, an unguarded
`None`) — and a smaller number were real model errors, confirmed only after
the ground truth was fully trustworthy. That split is the actual output of
this exercise: a "the model is wrong" claim is worth exactly nothing until
the independent check has itself survived the same scrutiny it's applying
to the model — which took four separate rounds of debugging in this file
alone, on a scorer whose entire premise is being the trustworthy party.

Once that bar was cleared, sonnet and opus come out clean: zero fabrications
across 60 correctly-matched items in the whole corpus, and their one gap is
a specification question (how to treat `@overload` stubs), not an
extraction failure. Haiku's gaps survive the same scrutiny and are real —
recall drops to 62.3% on the largest file, driven by whole clusters of
missed methods rather than scattered misses, plus attribution errors that
don't appear in sonnet or opus at all.
