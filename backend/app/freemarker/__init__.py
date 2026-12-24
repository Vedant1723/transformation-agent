"""FreeMarker, understood: its language read into a tree, run without Java, and explained in words.

parse     the text of a template as a tree. Every part knows where it stands
values    what a template works with: texts, numbers, lists, objects, XML, dates. Each knows which input it comes from
builtins  the part after a question mark: ?c, ?has_content, ?string("0.00")
run       runs the tree with an input. Every piece of the output knows what wrote it, from which input, and under which conditions
language  what each directive and built-in does, in words, with its usual mistakes
explain   a template in plain words, and answers to questions about it

What this gives is compared with the real FreeMarker by tests/test_freemarker.py. The real one, behind Sculpt, always has the last word.
"""
