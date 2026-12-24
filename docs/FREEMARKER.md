# FreeMarker

What Biller AI knows about FreeMarker, and how we know that it is right.

| File in `backend/app/freemarker` | What it does |
|---|---|
| `parse.py` | Reads a template into a tree: every directive, expression, macro, and both kinds of brackets. A mistake says what is wrong, where, and what would be right |
| `values.py`, `builtins.py` | Texts, numbers, dates, lists, objects and XML, and all built-ins (`?string`, `?replace`, `?matches`, …) |
| `run.py` | Runs a template. Every piece of the output knows what wrote it, from which input fields, and which conditions decided it |
| `language.py` | What every directive and built-in does, in a sentence, with an example and its result |
| `explain.py` | Why a field has its value, what would be different with another input, when a template stops, what is wrong with it and what puts it right |

`app/services/template_questions.py` understands the questions. The renderer (Sculpt) always has the last word: every template is still tested with it before it can be saved.

## The exam

`local-app/freemarker_exam.py` sends the same templates through the real FreeMarker 2.3.32 and through ours. Both have to write the same, character by character, or both have to stop.

```
cd local-app && java -cp "renderer/lib/*" LocalRenderer 8097     # the real one, see README.md there
python local-app/freemarker_exam.py                              # a fresh exam
python local-app/freemarker_exam.py --seed 7 --more 10           # other templates, and ten times as many
python local-app/freemarker_exam.py --keep                       # what the real one wrote becomes the test data
```

What the real one wrote is kept in `backend/tests/freemarker_exam.json`, so `tests/test_freemarker.py` needs no Java. After a new version of FreeMarker, or
when a template is found that behaves differently, add it to `local-app/freemarker_exam_cases.txt` and run the exam with `--keep`.

## What it does not do

- `<#include>` and `<#import>` need other templates, and only the server has those. `<#visit>`, `<#recurse>`, `?new` and `?api` are read and explained, and not run.
- Dates without a format are written the way Java does it in English. Newer versions of Java write a narrow space before AM and PM.
- The time zone is that of the server, as in the renderer.
