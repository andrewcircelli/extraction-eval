# C-4 s1 — findings from the first real runs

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
deterministic scorer (s2) is the real instrument for settling it: it will
say with certainty whether haiku's 20 is wrong against the actual AST, not
just conspicuously different from the other two models' answers.
