"""The questions the search comparison runs.

Two kinds of task:

  EXHAUSTIVE -- "list everything in this file." The answer is spread across
  the whole file, so keeping only k chunks can only lose things.

  TARGETED -- a specific question whose answer sits in one place. This is
  the kind of question retrieval is built for.

None of these list their answers. score.py works out each answer from the
AST, the same way it always has, then narrows it:

  file          -- the file the answer lives in
  category      -- "function", "exception" or "config" (None = all three)
  within        -- only items inside these top-level classes/functions
  name_contains -- only items whose name contains one of these words

The targeted questions deliberately don't name a file. Finding the right
file among all three is part of the retriever's job.
"""

TASKS = [
    # --- EXHAUSTIVE: same job as the original runs, now as a question over the corpus ---
    {
        "id": "all-exceptions-file",
        "type": "exhaustive",
        "file": "_exceptions.py",
        "category": None,
        "question": "List every function (name and parameters), every exception "
        "type raised, and every config value read in the file _exceptions.py.",
    },
    {
        "id": "all-constants-file",
        "type": "exhaustive",
        "file": "_constants.py",
        "category": None,
        "question": "List every function (name and parameters), every exception "
        "type raised, and every config value read in the file _constants.py.",
    },
    {
        "id": "all-response-file",
        "type": "exhaustive",
        "file": "_response.py",
        "category": None,
        "question": "List every function (name and parameters), every exception "
        "type raised, and every config value read in the file _response.py.",
    },
    # --- TARGETED: one answer, in one place ---
    {
        "id": "parse-exceptions",
        "type": "targeted",
        "file": "_response.py",
        "category": "exception",
        # Changed AFTER the first search comparison run. This first said only
        # BaseAPIResponse, where _parse() raises five exceptions. Four of six
        # runs also reported StreamAlreadyConsumed, which looked like a
        # fabrication. It isn't: APIResponse.parse() calls self.read(), and
        # read() raises StreamAlreadyConsumed. The models were right and
        # this answer key was too narrow.
        "within": ["BaseAPIResponse", "APIResponse", "AsyncAPIResponse"],
        "question": "What exception types can be raised while parsing an HTTP "
        "response into the requested Python type?",
    },
    {
        "id": "already-consumed",
        "type": "targeted",
        "file": "_response.py",
        "category": "exception",
        # Sync and async versions both raise it; finding either one counts.
        "within": ["APIResponse", "AsyncAPIResponse"],
        "question": "What exception is raised when you try to read a response "
        "body that has already been consumed by streaming?",
    },
    {
        "id": "retry-timeout-config",
        "type": "targeted",
        "file": "_constants.py",
        "category": "config",
        "name_contains": ["RETR", "TIMEOUT"],
        "question": "What are the default timeout and retry settings? Give the "
        "names of the config values.",
    },
    {
        "id": "status-error-init",
        "type": "targeted",
        "file": "_exceptions.py",
        "category": "function",
        "within": ["APIStatusError"],
        "question": "What parameters does the constructor of the error raised "
        "for non-success HTTP status codes take?",
    },
    {
        "id": "context-manager-methods",
        "type": "targeted",
        "file": "_response.py",
        "category": "function",
        "within": ["ResponseContextManager"],
        "question": "What methods does the synchronous response context "
        "manager define, and what parameters do they take?",
    },
    {
        "id": "extract-response-type",
        "type": "targeted",
        "file": "_response.py",
        "category": "function",
        "within": ["extract_response_type"],
        "question": "What parameters does the function that works out the "
        "response type from a generic class take?",
    },
]
