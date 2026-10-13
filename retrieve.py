"""The search step. Sits in front of extraction.

One index ("store") holds chunks from ALL the corpus files. For each
question, embed the question, compare it against every chunk, and keep the
k closest. The model is shown only those chunks.

Retrieving across several files is the real problem: the retriever has to
find the right file as well as the right place in it. Retrieving inside a
single file that already fits in the model's context would just be
trimming the input.

No vector database. The store is a Python list of dicts, and "search" is
comparing one question vector against every chunk vector.
"""

import ast
import math

import voyageai

# Voyage's code-specific embedding model. These are Python files.
EMBED_MODEL = "voyage-code-3"

# How many chunks to keep per question, out of ~43 in the corpus.
TOP_K = 5

DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def chunk_source(source_text: str, filename: str) -> list[dict]:
    """Split one file into chunks along the AST's own boundaries.

    Every top-level function or class is one chunk. Any other top-level
    code (imports, constants) between two of them is grouped into one
    chunk. Each chunk records the file and the line span it came from, so
    score.py can tell exactly which real items the model was shown.
    """
    lines = source_text.splitlines()
    chunks = []
    loose = []  # (start, end) of other top-level code since the last def/class

    def add(start: int, end: int) -> None:
        # The "# file:" line tells both the embedding and the model which
        # file the code came from. The span stays in the file's own lines.
        text = f"# file: {filename}\n" + "\n".join(lines[start - 1 : end])
        chunks.append({"file": filename, "start": start, "end": end, "text": text})

    for node in ast.parse(source_text).body:
        start = node.lineno
        if isinstance(node, DEFS) and node.decorator_list:
            start = node.decorator_list[0].lineno  # keep decorators with their def
        if isinstance(node, DEFS):
            if loose:
                add(loose[0][0], loose[-1][1])
                loose = []
            add(start, node.end_lineno)
        else:
            loose.append((start, node.end_lineno))
    if loose:
        add(loose[0][0], loose[-1][1])
    return chunks


def cosine(a: list[float], b: list[float]) -> float:
    """How closely two vectors point the same way: 1.0 same, 0 unrelated."""
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def build_store(sources: dict[str, str]) -> list[dict]:
    """Chunk every file and embed every chunk. sources = {filename: text}."""
    store = []
    for filename, source_text in sources.items():
        store += chunk_source(source_text, filename)
    vo = voyageai.Client()  # reads VOYAGE_API_KEY from the environment
    vectors = vo.embed(
        [c["text"] for c in store], model=EMBED_MODEL, input_type="document"
    ).embeddings
    for chunk, vector in zip(store, vectors):
        chunk["vector"] = vector
    return store


def retrieve(store: list[dict], question: str, k: int = TOP_K) -> list[dict]:
    """The k chunks most similar to the question, in corpus order."""
    vo = voyageai.Client()
    query_vector = vo.embed([question], model=EMBED_MODEL, input_type="query").embeddings[0]
    for chunk in store:
        chunk["score"] = cosine(query_vector, chunk["vector"])
    best = sorted(range(len(store)), key=lambda i: store[i]["score"], reverse=True)[:k]
    return [store[i] for i in sorted(best)]


# `python3 retrieve.py` shows what the retriever picks for every task,
# before any Claude call: each kept chunk's score, file, first line, and
# whether it holds part of the AST answer.
if __name__ == "__main__":
    from harness import TARGET_FILES, _read_source
    from score import task_truth, was_shown
    from tasks import TASKS

    store = build_store({f: _read_source(f) for f in TARGET_FILES})
    print(f"store: {len(store)} chunks from {len(TARGET_FILES)} files, keeping {TOP_K}")
    for task in TASKS:
        kept = retrieve(store, task["question"])
        truth = task_truth(task)
        print(f"\n{task['id']}  ({task['type']}, answer in {task['file']})")
        for c in sorted(kept, key=lambda c: c["score"], reverse=True):
            span = [(c["file"], c["start"], c["end"])]
            hits = sum(was_shown(lines, task["file"], span) for lines in truth.values())
            first_line = c["text"].splitlines()[1][:50]
            print(f"  {c['score']:.3f}  {c['file']:15} {hits:2} answer items  {first_line}")
        spans = [(c["file"], c["start"], c["end"]) for c in kept]
        shown = sum(was_shown(lines, task["file"], spans) for lines in truth.values())
        print(f"  retrieval recall: {shown}/{len(truth)}")
