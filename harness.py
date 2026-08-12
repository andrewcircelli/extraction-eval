"""C-4 s1 — the extraction harness. (1 of however many files this becomes.)

THE THESIS, kept in front of this file on purpose: at the day job, an
extraction step checked its own work -- the same model that produced a
record marked its own checklist. That catches carelessness, not blindness:
a model that never noticed a field in the source won't notice it's missing
from its own record either. This repo is the shareable rebuild of the
independent, source-anchored checker that replaces that self-check. This
file is NOT that checker -- it's the thing the checker will later grade.
Don't let this session become "build an eval harness tutorial." It's one
piece of a specific argument.

SPEC for this session:

  1. Given a source file from the corpus, extract a structured record:
     every function's signature, every exception type it raises, every
     config/env value it reads. Same three categories the day-job pipeline
     extracts (branch logic/failure modes/config flags), same idea, applied
     to public Python source instead of legacy voice-app source.
  2. The output shape must be IDENTICAL across every model compared, or
     nothing downstream (the deterministic scorer, the cost-vs-fidelity
     report) can compare them on equal footing. Structured outputs, not
     "ask nicely and hope."
  3. Every model call is wrapped for LangSmith -- token/cost/latency per run
     lands in the dashboard instead of being hand-tracked.
  4. Results persist to disk in a form the NEXT session (the deterministic
     scorer) can load without re-running anything. Extraction is expensive
     (API calls); scoring should be free to iterate on.
  5. One file, one model, one extraction is a single unit of work. The
     harness's job is running every (model, file) combination and
     collecting them -- not judging any of them. Judging is s2 and s3.

WHAT'S GIVEN: corpus resolution (same idea as tools.py in react-agent),
the model list, which files to start with, the results-file writer, and the
orchestration loop's shell.

WHAT YOU WRITE: the extraction schema, the prompt, and the actual per-call
extraction function the loop calls.
"""

import json
from pathlib import Path

import anthropic
from anthropic import Anthropic
from dotenv import load_dotenv
from langsmith import get_current_run_tree, traceable
from langsmith.wrappers import wrap_anthropic
from pydantic import BaseModel, Field

load_dotenv(override=True)
client = wrap_anthropic(Anthropic())

# ---------------------------------------------------------------------------
# GIVEN — corpus + which files to start with. Not the drill.
# ---------------------------------------------------------------------------

CORPUS_ROOT = Path(anthropic.__file__).parent.resolve()

# Start small. Both are real, non-trivial files you already know from
# tonight -- _exceptions.py defines the exception hierarchy the extraction
# schema below has to name accurately; _constants.py is small enough to
# sanity-check a first run against by eye before trusting the harness on
# something bigger.
TARGET_FILES = ["_exceptions.py", "_constants.py", "_response.py"]

# Comparing within the Anthropic family, not across providers -- swapping
# the model string is the point (per the cadence doc: "C-4 compares models
# deliberately, so fluency swapping the model string is itself a prep goal").
MODELS = ["claude-haiku-4-5", "claude-sonnet-5", "claude-opus-5"]

RESULTS_PATH = Path("results.json")


def _read_source(filename: str) -> str:
    return (CORPUS_ROOT / filename).read_text(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# TODO 1 — the extraction schema.
#
# This is the single most consequential decision in this file. Everything
# downstream -- the deterministic scorer's job, the LLM-judge's job, whether
# "correct" is even checkable -- depends on what shape you commit to here.
#
# Three categories, from the spec: functions, exceptions raised, config/env
# values read. For each, what does a structured record actually need to
# capture so that s2 can check it against the AST without ambiguity?
#
#   - A function signature: name alone, or name + parameter names? What
#     happens to a method's `self`?
#   - An exception: just the type name, or the type name AND whether it's
#     raised directly vs. propagated (`raise X` vs `raise X from Y`)? Does
#     that distinction matter for what you're trying to prove?
#   - A config/env read: `os.environ.get(...)`, `os.getenv(...)`, and a
#     module-level constant assignment are three different things. Which of
#     these counts as "reads config," and does the schema need to say which
#     kind each hit is, or is presence enough?
#
# Use Pydantic (BaseModel) -- it's what output_config.format /
# client.messages.parse() consumes, and it's the same "declare the shape,
# don't hope for it" instinct as the tool schemas in react-agent.
# ---------------------------------------------------------------------------


class FunctionRecord(BaseModel):
    name: str = Field(description="bare function name only, no class qualifier")
    parameters: list[str] = Field(
        description="bare parameter names only, no type annotations, defaults, or *"
    )


#   try:
#       FunctionRecord(name="foo")
#       print("FAIL: should have rejected a missing required field")
#   except Exception as e:
#       print("correctly rejects missing 'parameters':", type(e).__name__)
#   print()


class ExtractionContent(BaseModel):
    functions: list[FunctionRecord]
    exceptions_raised: list[str]
    config_reads: list[str]


class ExtractionRecord(BaseModel):
    file_name: str
    model_name: str
    input_tokens: int
    output_tokens: int
    functions: list[FunctionRecord]
    exceptions_raised: list[str]
    config_reads: list[str]


# ---------------------------------------------------------------------------
# TODO 2 — the prompt.
#
# The model sees the raw source and nothing else -- no tools, no search.
# One shot, same as the actual day-job extraction step. What does the
# instruction need to say to get consistent, honest extraction rather than
# a model padding out fields it isn't sure about? (Consider: what happens
# to a file with zero exceptions raised -- does the model invent one rather
# than return an empty list, if you don't tell it emptiness is a valid,
# expected answer?)
# ---------------------------------------------------------------------------

SYSTEM = """You are a code-extraction agent working over a single raw Python
source file.

You have no tools and no search -- you see exactly one file's content in this
message and nothing else. Do not answer from prior knowledge of this file or
this SDK, even if you are confident -- the raw source in this message is the
only thing that counts, and it may differ from what you remember.

Extract three things from the file:

1. Every function's name and parameters (skip `self`). A function counts only
   if this file contains a literal `def` statement for it. A subclass that
   does not override a method does not get its own entry for that method,
   even though it effectively has the method through inheritance -- report
   only what this file actually writes out, not what a class inherits.

2. Every exception type each function raises.

3. Every external configuration value referenced anywhere in the file. This
   is file-level, not tied to any function: a module-level constant
   assignment counts on its own whether or not any function in the file
   uses it, and so does any environment variable read (os.environ.get,
   os.getenv), wherever it appears.

An empty list is a valid, expected answer for any of the three -- functions,
exceptions raised, and config reads are independent, and a file may genuinely
have none of one or more of them. Report what is actually there. Do not
invent an entry to avoid returning an empty list.
"""


# ---------------------------------------------------------------------------
# TODO 3 — the extraction call for one (model, file) pair.
#
#   - client.messages.parse() with output_format=ExtractionRecord is the
#     structured-outputs path -- it validates the response against your
#     schema for you. What does it hand back, and where does the parsed
#     object actually live on the response?
#   - wrap_anthropic already wraps `client` -- you don't need to do anything
#     extra for the call to be traced. But LangSmith's dashboard groups by
#     project (LANGSMITH_PROJECT in .env) and by whatever run name you give
#     it. Does @traceable on this function, naming it something specific to
#     the (model, file) pair, make the dashboard more useful once there are
#     6 runs (3 models x 2 files) sitting in it side by side?
#   - What do you need to return, besides the extracted record itself, for
#     s4's cost-vs-fidelity report to be possible later? (Usage isn't
#     optional here the way it felt optional in a single-agent trace --
#     this is the whole point of the harness.)
# ---------------------------------------------------------------------------


@traceable(name="extract")
def extract(model: str, filename: str) -> dict:

    source_text = _read_source(filename)
    run = get_current_run_tree()
    if run:
        run.name = f"extract {model} x {filename}"

    response = client.messages.parse(
        model=model,
        max_tokens=8000,
        system=SYSTEM,
        messages=[{"role": "user", "content": source_text}],
        output_format=ExtractionContent,  # parse expects a BaseModel class
    )

    content = response.parsed_output  # a Validated ExtractionContent
    record = ExtractionRecord(
        file_name=filename,
        model_name=model,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        functions=content.functions,
        exceptions_raised=content.exceptions_raised,
        config_reads=content.config_reads,
    )
    return record.model_dump()


# ---------------------------------------------------------------------------
# GIVEN — persist results. Mechanical, not the drill.
# ---------------------------------------------------------------------------


def save_results(results: list[dict]) -> None:
    RESULTS_PATH.write_text(json.dumps(results, indent=2))
    print(f"\nWrote {len(results)} results to {RESULTS_PATH}")


# ---------------------------------------------------------------------------
# GIVEN — orchestration shell. The loop body calls your extract().
# ---------------------------------------------------------------------------


def run() -> None:
    results = []
    for filename in TARGET_FILES:
        for model in MODELS:
            print(f"extracting: {model} x {filename}")
            result = extract(model, filename)
            results.append(result)
    save_results(results)


if __name__ == "__main__":
    run()
