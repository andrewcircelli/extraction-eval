"""The deterministic scorer. (1 of however many files this becomes;
functions only for now, exceptions and config_reads follow once this works.)

THE THESIS, still in front of this file: at work, an extraction step
checked its own work -- the same model marked its own checklist. This file
is the independent, source-anchored check that replaces that self-check.
No LLM in this file, anywhere. If a check here needs a model to resolve,
it isn't a deterministic check -- it belongs in an LLM-judge layer.

SPEC for this session (functions only):

  1. For one saved ExtractionRecord, compute the REAL set of functions
     defined in that record's source file -- via ast, not by trusting the
     record. Same rule the prompt enforces: a literal `def` in the file,
     not an inherited method.
  2. Compare the record's claimed functions against that real set. A claim
     that's actually there is a match. A claim that isn't is a fabrication.
     A real function the record never mentioned is a miss.
  3. Do this for every record in results.json, and report it per record --
     not just a single aggregate number that hides which model did what.

WHAT'S GIVEN: loading results.json, re-using harness.py's corpus resolution
so this file doesn't re-implement how to find a source file, and the
top-level loop that runs your scorer over every saved record.

WHAT YOU WRITE: the AST walk that gets the real function set, and the
compare step that turns two sets into matched/fabricated/missed.
"""

import ast
import json
import sys
from collections import defaultdict
from pathlib import Path

from harness import _read_source
from tasks import TASKS

RESULTS_PATH = Path("results.json")

# Anthropic pricing per 1M tokens, for the cost line
PRICE_IN_HAIKU, PRICE_OUT_HAIKU = 1.00, 5.00
PRICE_IN_SONNET, PRICE_OUT_SONNET = 2.00, 10.00
PRICE_IN_OPUS, PRICE_OUT_OPUS = 5.00, 25.00


def load_results() -> list[dict]:
    return json.loads(RESULTS_PATH.read_text())


# ---------------------------------------------------------------------------
# TODO 1 — real functions from the source file.
#
# Same AST walk from the example a minute ago, extended:
#   - `self` needs to be dropped from parameters, same as the extraction
#     schema already does -- otherwise every method will spuriously
#     "fabricate" a parameter the record was told to omit.
#   - The prompt's own rule: only functions with a literal `def` in this
#     file's text. ast.walk() only ever sees what's literally written --
#     it has no concept of inheritance at all, so this one is actually
#     free. Confirm that for yourself once you've written it: run it
#     against _exceptions.py and check whether BadRequestError shows up.
#   - What should this function return -- and does it need to match the
#     shape you're about to compare it against in TODO 2? A set of names
#     alone is the simplest thing that could work. A set of (name,
#     tuple(params)) pairs is more rigorous -- checks the full signature,
#     not just that the name was mentioned. Your call, but decide before
#     TODO 2, since whatever you return here is exactly what gets diffed.
# ---------------------------------------------------------------------------


# Known simplification: methods are keyed on (name, params) alone, with no
# class context, since ast.walk() flattens the tree and FunctionRecord never
# captured a class name either. Two different classes with an identically
# shaped method would collapse into one set entry. Acceptable for this
# exercise's scope; a production checker would need qualified names to
# resolve it safely.
def real_functions(source_text: str) -> dict:
    """{item: [line numbers where it appears]}. The search comparison uses the lines."""
    tree = ast.parse(source_text)
    found = defaultdict(list)  # a dict where every new key starts as []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            key = (
                node.name,
                tuple(
                    a.arg
                    for a in node.args.args + node.args.kwonlyargs
                    if a.arg != "self"
                )
                + ((node.args.vararg.arg,) if node.args.vararg else ())
                + ((node.args.kwarg.arg,) if node.args.kwarg else ()),
            )
            found[key].append(node.lineno)
    return dict(found)


def real_exceptions(source_text: str) -> dict:
    """{item: [line numbers where it appears]}. The search comparison uses the lines."""
    tree = ast.parse(source_text)
    found = defaultdict(list)  # a dict where every new key starts as []
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise):
            name = _exception_name(node.exc)
            if name is not None:
                found[name].append(node.lineno)
    return dict(found)


def _exception_name(exc) -> str | None:
    match exc:
        case ast.Call(func=ast.Name(id=name)):  # Raise ValueError
            return name
        case ast.Call(func=ast.Attribute(attr=name)):  # raise module.ValueError
            return name
        case ast.Name(id=name):
            return name
        case ast.Attribute(attr=name):
            return name
        case _:
            None


def real_configs(source_text: str) -> dict:
    """{item: [line numbers where it appears]}. The search comparison uses the lines."""
    tree = ast.parse(source_text)
    found = defaultdict(list)  # a dict where every new key starts as []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if (
                isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id in {"TypeVar", "ParamSpec"}
            ):
                continue  # skip this assignment entirely, don't collect its target
            for target in node.targets:
                if isinstance(target, ast.Name) and not (
                    target.id.startswith("__") and target.id.endswith("__")
                ):
                    found[target.id].append(node.lineno)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _config_name(node)
            if name is not None:
                found[name].append(node.lineno)
    return dict(found)


def _config_name(node) -> str | None:
    match node:
        case ast.Call(
            func=ast.Attribute(value=ast.Name(id="os"), attr="getenv")
        ):  # os.getenv(...)
            return node.args[0].value
        case ast.Call(
            func=ast.Attribute(
                value=ast.Attribute(value=ast.Name(id="os"), attr="environ"), attr="get"
            )
        ):  # os.environ.get(...)
            return node.args[0].value
        case _:
            None


# ---------------------------------------------------------------------------
# TODO 2 — score one record's functions claim.
#
# matched / fabricated / missed, the same three set operations from the
# example. `record["functions"]` is a list of {"name": ..., "parameters":
# [...]} dicts -- if TODO 1 returned bare names, you'll need to reduce the
# claimed side to match; if it returned (name, params) pairs, the claimed
# side needs the same shape, tuple(...) included since lists aren't
# hashable and can't go in a set.
# ---------------------------------------------------------------------------


def score_functions(record: dict) -> dict:
    actual = set(real_functions(_read_source(record["file_name"])))  # just the items
    claimed = {(f["name"], tuple(f["parameters"])) for f in record["functions"]}
    return {
        "matched": claimed & actual,
        "fabricated": claimed - actual,
        "missed": actual - claimed,
    }


def score_exceptions(record: dict) -> dict:
    actual = set(real_exceptions(_read_source(record["file_name"])))  # just the items
    claimed = {e for e in record["exceptions_raised"]}
    return {
        "matched": claimed & actual,
        "fabricated": claimed - actual,
        "missed": actual - claimed,
    }


def score_configs(record: dict) -> dict:
    actual = set(real_configs(_read_source(record["file_name"])))  # just the items
    claimed = {e for e in record["config_reads"]}
    return {
        "matched": claimed & actual,
        "fabricated": claimed - actual,
        "missed": actual - claimed,
    }


# ---------------------------------------------------------------------------
# The search comparison — scoring it.
#
# With retrieval, a miss has two possible causes. Either the item was never
# in the chunks the retriever picked (the model had no chance), or it was
# there and the model still missed it. Every record saves the line spans of
# the chunks it was shown, and every real item keeps the lines where it
# appears, so telling the two apart is a line-number check.
# ---------------------------------------------------------------------------

SEARCH_RESULTS_PATH = Path("results-search.json")


def all_items(source_text: str) -> dict:
    """Every real item in a file, tagged with its category, with its lines."""
    items = {}
    for item, lines in real_functions(source_text).items():
        items[("function", item)] = lines
    for item, lines in real_exceptions(source_text).items():
        items[("exception", item)] = lines
    for item, lines in real_configs(source_text).items():
        items[("config", item)] = lines
    return items


def task_truth(task: dict) -> dict:
    """The real answer to one task: {(category, item): [lines]}, from the AST."""
    source_text = _read_source(task["file"])
    items = all_items(source_text)
    if task["type"] == "exhaustive":
        return items

    # Line spans of the top-level classes/functions the answer must sit in.
    spans = []
    for node in ast.parse(source_text).body:
        if getattr(node, "name", None) in task.get("within", []):
            spans.append((node.lineno, node.end_lineno))

    truth = {}
    for (category, item), lines in items.items():
        if category != task["category"]:
            continue
        if spans:
            lines = [n for n in lines if any(s <= n <= e for s, e in spans)]
        if "name_contains" in task and not any(w in item for w in task["name_contains"]):
            continue
        if lines:
            truth[(category, item)] = lines
    return truth


def claimed_items(record: dict, category: str | None) -> set:
    """What the model said, in the same (category, item) shape as the truth."""
    claimed = set()
    if category in (None, "function"):
        for f in record["functions"]:
            claimed.add(("function", (f["name"], tuple(f["parameters"]))))
    if category in (None, "exception"):
        for e in record["exceptions_raised"]:
            claimed.add(("exception", e))
    if category in (None, "config"):
        for c in record["config_reads"]:
            claimed.add(("config", c))
    return claimed


def was_shown(lines: list[int], filename: str, spans: list) -> bool:
    """Was any line of this item inside a chunk the model was shown?"""
    return any(f == filename and s <= n <= e for n in lines for f, s, e in spans)


def run_search() -> None:
    tasks = {t["id"]: t for t in TASKS}
    # One row per (model, context mode, task type), summed across tasks.
    rows = defaultdict(lambda: defaultdict(float))

    print(f"{'model':18} {'mode':9} {'task':24} shown  match  fab  miss")
    for record in json.loads(SEARCH_RESULTS_PATH.read_text()):
        task = tasks[record["task_id"]]
        truth = task_truth(task)
        claimed = claimed_items(record, task["category"])

        if record["context_mode"] == "full":
            shown = set(truth)  # the model saw every file whole
        else:
            spans = record["retrieved_spans"]
            shown = {i for i, lines in truth.items() if was_shown(lines, task["file"], spans)}

        matched = claimed & set(truth)
        print(
            f"{record['model_name']:18} {record['context_mode']:9} {task['id']:24} "
            f"{len(shown):2}/{len(truth):<2} {len(matched):5} "
            f"{len(claimed - set(truth)):4} {len(set(truth) - claimed):5}"
        )

        r = rows[(record["model_name"], record["context_mode"], task["type"])]
        r["truth"] += len(truth)
        r["shown"] += len(shown)
        r["matched"] += len(matched)
        r["matched_shown"] += len(matched & shown)
        r["fabricated"] += len(claimed - set(truth))
        r["cost"] += _run_cost(
            record["model_name"], record["input_tokens"], record["output_tokens"]
        )
        for f, _, _ in record["retrieved_spans"]:
            r["chunks"] += 1
            r["chunks_right_file"] += f == task["file"]

    print(
        f"\n{'model':18} {'mode':9} {'task type':10} {'retr.recall':>11} "
        f"{'model|shown':>11} {'precision':>9} {'recall':>6} {'right file':>10} {'cost':>7}"
    )
    for (model, mode, task_type), r in rows.items():
        claimed_total = r["matched"] + r["fabricated"]
        precision = r["matched"] / claimed_total if claimed_total else 1.0
        right_file = f"{r['chunks_right_file'] / r['chunks']:.0%}" if r["chunks"] else "-"
        print(
            f"{model:18} {mode:9} {task_type:10} "
            f"{r['shown'] / r['truth']:11.0%} "  # retrieval recall
            f"{r['matched_shown'] / r['shown']:11.0%} "  # model recall, given what it was shown
            f"{precision:9.0%} "
            f"{r['matched'] / r['truth']:6.0%} "  # end-to-end recall
            f"{right_file:>10} "  # retrieval precision: chunks from the target file
            f"${r['cost']:6.3f}"
        )


# ---------------------------------------------------------------------------
# GIVEN — run every saved record through your scorer.
# ---------------------------------------------------------------------------


def run() -> None:
    cost_by_model: dict[str, float] = {}
    for record in load_results():
        result = {
            "functions": score_functions(record),
            "exceptions": score_exceptions(record),
            "configs": score_configs(record),
        }
        print(f"{record['model_name']:20} {record['file_name']:16} {result}")
        cost = _run_cost(
            record["model_name"], record["input_tokens"], record["output_tokens"]
        )
        model = record["model_name"]
        cost_by_model[model] = cost_by_model.get(model, 0.0) + cost
    for model, total in cost_by_model.items():
        print(f"{model:20} total cost ~ ${total:.3f}")


def _run_cost(model, input_tokens, output_tokens) -> float | None:
    match model:
        case "claude-haiku-4-5":
            return (
                input_tokens * PRICE_IN_HAIKU / 1e6
                + output_tokens * PRICE_OUT_HAIKU / 1e6
            )
        case "claude-sonnet-5":
            return (
                input_tokens * PRICE_IN_SONNET / 1e6
                + output_tokens * PRICE_OUT_SONNET / 1e6
            )
        case "claude-opus-5":
            return (
                input_tokens * PRICE_IN_OPUS / 1e6
                + output_tokens * PRICE_OUT_OPUS / 1e6
            )


if __name__ == "__main__":
    if "--search" in sys.argv:
        run_search()
    else:
        run()
