# The first runs — what the models disagreed on, judged by eye

## TL;DR

Compared `claude-haiku-4-5`, `claude-sonnet-5`, and `claude-opus-5`
extracting structured data (functions, exceptions, config reads) from two
real Anthropic SDK source files, judged by eye — no independent checker
existed yet at this point (that's what the AST scorer is for). Two real,
model-attributable disagreements surfaced:

- **Config reads on `_constants.py`**: haiku=0, sonnet=0, opus=10 — a
  genuine prompt ambiguity (was config scoped to "what a function reads,"
  leaving a file with zero functions but real constants ambiguous?).
  Clarifying the prompt to make config reads explicitly file-level fixed
  it instantly: sonnet converged to opus's exact 10-item answer. **Haiku
  did not move.**
- **Functions on `_exceptions.py`**: haiku=20, sonnet=opus=5 — haiku
  reporting one entry per exception class, including inherited `__init__`s
  never actually defined in that class's own body. The identical category
  of prompt fix ("literal `def` only, not inherited") that worked for
  sonnet's config reads had **zero effect** on haiku here.

The same category of fix producing two different outcomes on the same
model, in the same run, is the actual finding — not every gap is
prompt-fixable, and chasing this one further with more prompt tuning
risked manufacturing agreement instead of surfacing what was really
happening. Settled with certainty by the AST scorer instead of
by eye — see `findings-scorer.md`. Both gaps recur there
and both are confirmed real, not scorer artifacts — though getting to a
trustworthy verdict on either one first required fixing several unrelated
bugs in the checker itself.

## Background

Two real, model-attributable gaps surfaced from running the harness against
`_exceptions.py` and `_constants.py` across `claude-haiku-4-5`,
`claude-sonnet-5`, and `claude-opus-5`. One turned out to be a prompt bug.
The other didn't.

## Config reads on `_constants.py`

**First run** (prompt scoped config reads to "what a function reads"):
haiku=0, sonnet=0, opus=10.

`_constants.py` has zero functions and is made entirely of module-level
constants (`DEFAULT_TIMEOUT`, `DEFAULT_MAX_RETRIES`, `INITIAL_RETRY_DELAY`,
...). The prompt's function-scoped framing left it ambiguous whether a
constant with no function attached counted at all. Haiku and sonnet
apparently read that literally — no functions, nothing to report. Opus
reported the constants anyway.

Rewrote the prompt to make config reads explicitly file-level, independent
of function association — matching what the schema already allowed, since
`config_reads` was never actually nested under a function in the data model.

**Second run:** sonnet converged to opus's answer exactly (10, matching
item for item). **Haiku did not move — still 0.**

## Functions on `_exceptions.py`

**First run:** haiku=20, sonnet=5, opus=5. Sonnet and opus's 5 line up with
the handful of exception classes that define their own `__init__`; haiku's
20 is one per exception class in the file, including many that inherit
`__init__` from a shared base rather than defining their own. Confirmed by
hand: `BadRequestError` has no literal `__init__` in its own class body.

Rewrote the prompt to explicitly require a literal `def` in the file for a
function to count, and to explicitly exclude inherited methods.

**Second run: no change.** Haiku still reports 20; sonnet and opus still
report 5. Haiku's input token count barely moved (2013 → 2143), consistent
with the model not actually reacting to the new instruction at all.

## Reading this

The config-reads gap looks like it really was a prompt bug — sonnet
responded correctly to the clarification, on the same run that fixed
nothing else about how it was being prompted.

The functions gap looks different in kind. The same category of fix — be
more literal, don't infer, don't attribute — worked on sonnet for config
reads and had zero effect on haiku for functions, in the same prompt, same
run. That's not what an ambiguous-instruction problem looks like. It looks
like haiku not reliably tracking which methods a class actually defines
versus inherits from a parent, even when told directly to check for exactly
that.

Not chasing this further with prompt tuning — that risks manufacturing
agreement instead of reporting the result that's actually there. The
deterministic AST scorer is the real instrument for settling it: it will
say with certainty whether haiku's 20 is wrong against the actual AST, not
just conspicuously different from the other two models' answers.
