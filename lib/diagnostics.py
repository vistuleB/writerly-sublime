"""Writerly diagnostics. Offsets count characters in a Sublime buffer."""
from collections import namedtuple
import os
import re
import subprocess
import unicodedata


Problem = namedtuple("Problem", "start end message")
TAG = re.compile(r"[a-zA-Z_:][-a-zA-Z0-9._:]*\Z")
KEY = re.compile(r"[a-zA-Z_][-a-zA-Z0-9._:]*\Z")
ATTRIBUTE = re.compile(r"[a-zA-Z_][-a-zA-Z0-9._:]*=")
PADDING = re.compile(r"[ \t]{101,}")
ANNOTATION = re.compile(r"\\.|(&)")
PARSER = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                      "bin", "writerly-parse")


def parse(text):
    if not os.path.isfile(PARSER):
        return None
    # A single snapshot per invocation. No workspace access or persistent state.
    output = subprocess.check_output([PARSER], input=text.encode("utf-8"),
                                     timeout=3).decode("ascii").splitlines()
    if not output:
        raise ValueError("Empty Writerly parser output")
    status = output.pop()
    if status == "recover":
        return None
    if status != "ok":
        raise ValueError("Unexpected Writerly parser output")
    return {int(row): kind for row, kind in (line.split() for line in output)}


def valid_handle(name):
    return (bool(name) and name[-1] not in ".:-" and
            all(c in "_.:'-^" or unicodedata.category(c)[0] in "LNM" for c in name))


def check_padding(value, start, problems):
    padding = PADDING.match(value)
    if padding:
        problems.append(Problem(start, start + padding.end(),
                                "More than 100 spaces or tabs before an attribute value"))


def check_attribute(content, start, problems):
    key, _, value = content.partition("=")
    offset = start + len(key) + 1
    check_padding(value, offset, problems)
    if key == "handle":
        match = re.match(r"\s*([^\s#|]+)", value)
        if match and not valid_handle(match.group(1)):
            problems.append(Problem(offset + match.start(1), offset + match.end(1),
                                    "Invalid handle name: " + match.group(1)))


def check_info(info, start, problems):
    if info.startswith(" "):
        problems.append(Problem(start, start + len(info),
                                "Code block info must not begin with a space"))
    separators = [m.start() for m in ANNOTATION.finditer(info) if m.group(1)]
    for i, end in zip(separators, separators[1:] + [len(info)]):
        key, sep, value = info[i + 1:end].partition("=")
        if not KEY.match(key.strip()):
            problems.append(Problem(start + i, start + i + 1 + len(key),
                                    "Invalid code block annotation key"))
        elif sep:
            check_padding(value, start + i + len(key) + 2, problems)


def check_node(kind, content, start, problems):
    if kind == "attribute":
        check_attribute(content, start, problems)
    elif kind == "commented_attribute":
        spaces = len(content[2:]) - len(content[2:].lstrip(" "))
        if spaces > 100:
            problems.append(Problem(start + 2, start + 2 + spaces,
                                    "More than 100 spaces after !! in an attribute"))
    elif kind == "opening_fence":
        check_info(content[3:].rstrip(), start + 3, problems)


def recover(lines, kinds=None):
    # Replay line state after a parse error. Tree-sitter can otherwise consume
    # a following tag as the missing name, leaving errors on unrelated lines.
    problems = []
    maximum = 0
    attributes = False
    fence = None
    offset = 0
    for row, line in enumerate(lines):
        base = offset
        offset += len(line) + 1
        content = line.lstrip(" ")
        indent = len(line) - len(content)
        start = base + indent
        if not content:
            if fence is None:
                attributes = False
            elif kinds is not None:
                kinds[row] = "code"
            continue
        if fence is not None:
            if kinds is not None:
                kinds[row] = "code"
            depth, opening = fence
            if indent < depth:
                # Stay inside the fence so its closing line is not mistaken
                # for another opener while the user fixes the indentation.
                problems.append(Problem(base, base + min(depth, len(line)),
                                        "Indentation too low for code block"))
                continue
            elif indent == depth and content.startswith("```"):
                if kinds is not None:
                    kinds[row] = "closing"
                if content[3:].strip():
                    problems.append(Problem(start + 3, base + len(line),
                                            "Closing code fence cannot have an annotation"))
                else:
                    fence = None
                continue
            else:
                continue
        if indent > maximum:
            problems.append(Problem(base, start, "Indentation too large"))
        elif indent % 4:
            problems.append(Problem(base, start, "Indentation must be a multiple of 4"))
        if content.startswith("\t"):
            tabs = len(content) - len(content.lstrip("\t"))
            problems.append(Problem(start, start + tabs, "Tabs in initial whitespace"))
        if attributes and indent == maximum:
            if content.startswith("!!"):
                if kinds is not None:
                    kinds[row] = "comment"
                check_node("commented_attribute", content, start, problems)
                continue
            if ATTRIBUTE.match(content):
                if kinds is not None:
                    kinds[row] = "attribute"
                check_node("attribute", content, start, problems)
                continue
        attributes = False
        maximum = min(indent, maximum)
        if content.startswith("|>"):
            if kinds is not None:
                kinds[row] = "tag"
            name = content[2:].strip()
            if not name:
                problems.append(Problem(start, start + 2, "Empty tag"))
            elif not TAG.match(name):
                end = start + len(content.rstrip())
                problems.append(Problem(end - len(name), end, "Invalid tag name"))
            maximum += 4
            attributes = True
        elif content.startswith("```"):
            fence = (indent, start)
            if kinds is not None:
                kinds[row] = "opening"
            check_node("opening_fence", content, start, problems)
    if fence is not None:
        opening = fence[1]
        problems.append(Problem(opening, opening + 3, "Unclosed code block"))
        end = offset - 1
        if end - len(lines[-1]) > opening:
            problems.append(Problem(end - max(1, len(lines[-1])), end,
                                    "Expected a closing code fence"))
    return sorted(problems)


def validate(text, nodes):
    lines = text.split("\n")
    if nodes is None:
        return recover(lines)
    problems = []
    start = 0
    for row, line in enumerate(lines):
        if row in nodes:
            content = line.lstrip(" ")
            check_node(nodes[row], content, start + len(line) - len(content), problems)
        start += len(line) + 1
    return problems
