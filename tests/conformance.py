"""Exercise the Python recovery path and, if built, the native path."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.diagnostics import PARSER, parse, recover, validate

native = os.path.isfile(PARSER)
print("Sublime adapters:", "Python + native" if native else "Python only")
for name, case in json.load(sys.stdin).items():
    source, expected = case["source"], case["kinds"]
    lines = source.split("\n")
    kinds = {}
    problems = recover(lines, kinds)
    if bool(problems) != (expected is None):
        raise AssertionError((name, problems))
    if expected is not None:
        actual = []
        for row, line in enumerate(lines):
            content = line.lstrip(" ")
            kind = kinds.get(row)
            if kind == "comment":
                kind = "attribute_comment"
            if kind is None:
                kind = "blank" if not content else "comment" if content.startswith("!!") else "text"
            actual.append(kind)
        if actual != expected:
            raise AssertionError((name, expected, actual))
    if native:
        nodes = parse(source)
        if expected is not None and nodes is None:
            raise AssertionError(name + " unexpectedly needed recovery")
        if validate(source, nodes) != problems:
            raise AssertionError(name + " native and Python diagnostics differ")
