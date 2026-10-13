# If a search step fails, would you notice?

**The design question:** I build a pipeline at work that translates legacy
code with an AI model. It sends the model the full code. A common
alternative is to add a search step that sends only the pieces that look
relevant: cheaper, and the standard approach (often called RAG). Before
choosing it, the question that matters isn't "is search cheaper?" It's
**"if search drops something, would we notice?"**

**The answer: not with a normal check.** The models got almost everything
they were shown right, so grading the model on what it was given said the
system was fine. Grading against the actual code showed that most of the
answer never reached the model.

**The design rules that come out of it:**
1. **Grade against the source, not against what the model was given.**
   Otherwise a search step's losses are invisible.
2. **Record what each model was shown,** so a failure can be traced to the
   right part of the system.
3. **Use search for lookups and full code for completeness.** Search is the
   right tool for one job and the wrong tool for the other.

## The test

- **The code:** three real Python files from Anthropic's SDK.
- **The questions:** nine in total.
  - **3 "list everything in this file" questions.** Every function, every
    error it raises, every config value. That's the shape of a translation
    job.
  - **6 narrow lookups,** for example "what are the default timeout and
    retry settings?"
- **The models:** Claude Haiku, Sonnet and Opus.
- **Two ways to ask each question:**
  - **Full code:** the model sees all three files.
  - **Search:** the code is cut into 43 pieces at function and class
    boundaries, and the model sees only the 5 pieces most similar to the
    question.
- **Grading:** the right answers come straight from Python's own parser
  reading the code, with no AI involved. Every answer records exactly which
  lines the model was shown, so each miss can be traced: either search never
  sent that code, or the model saw it and missed it.

## The evidence

**1. The failure was invisible from the model's side.** On "list everything"
for the largest file, search sent the model 14 of the 46 real items.

| | Shown | Reported | Score on what it was shown | Score on the real file |
|---|---|---|---|---|
| Haiku | 14 | 14 | 100% | 30% |
| Sonnet | 14 | 14 | 100% | 30% |
| Opus | 14 | 13 | 93% | 28% |

Graded on what they were given, all three models look excellent. Graded on
the file, they found under a third of it. None of the answers said "I only
saw part of the file." Across all three "list everything" questions, only
25 of 61 real items ever reached a model.

**2. Without tracing, the first run blamed the wrong part.** In the first
run, with the full code, Sonnet scored 84% and Opus 98%. It looked like
Opus was the better model, worth twice the price. The trace showed every
Sonnet miss was one file, `_constants.py`, where it had returned nothing.
The cause was my prompt: I'd rewritten it and dropped a sentence saying
constants count. With the sentence restored and everything re-run, Sonnet
scored 100% and Opus 98%. Without the trace, I'd have paid for the wrong
model.

**3. Search is right for lookups.** On the 6 narrow questions, search found
the right code every time. Sonnet and Opus scored 100% with search versus
94% with the full code, at about 70% less cost (Sonnet: $0.18 → $0.06 for
these six questions).

## Limits

- Three files.
- One run per combination.
- 5 pieces kept per question.
- One answer key was too narrow on the first run: it marked a correct answer
  as made up. It was fixed before the clean re-run.
- One question, "list every config value" in the constants file, came back
  empty in 2 of 6 runs.
