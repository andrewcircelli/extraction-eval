# C-4 s2 — findings from the deterministic scorer

s1 could only say haiku's function count on `_exceptions.py` (20) looked
suspiciously different from sonnet and opus (5 each) — same category of fix
that resolved the config-reads gap (be more literal, don't infer) had zero
effect on haiku here, which looked like a real, not-prompt-fixable gap. s2
builds the independent AST-based checker to settle it with certainty instead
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

## Reading this

The scorer needed two rounds of real debugging — a schema ambiguity and an
AST bug — before its output could be trusted, and both bugs manifested as
identical-looking failures across all three models, which is itself the
tell that distinguishes a ground-truth bug from genuine model disagreement:
independent models don't converge on the same wrong answer by coincidence.
Once both were fixed, the result is unambiguous: sonnet and opus are
verifiably correct on this file's functions, and haiku's single error is
real, confirmed against the source, and not explained by the first (or
second) plausible story — which is a more useful and more honest result
than s1's "haiku's number looks off" could ever have been on its own.

Scope: functions only, one file (`_exceptions.py`); `_constants.py` has zero
functions and all three models correctly reported empty sets, so nothing to
report there. `exceptions_raised` and `config_reads` are still unscored —
next drill.
