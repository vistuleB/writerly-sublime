"""File resolution and preflight for Writerly workspace edits."""
from collections import namedtuple
import os
from os.path import basename, dirname, join, normpath, splitext
import re
from collections import Counter
import shutil

from .diagnostics import TAG
from .handles import ASSETS, distance, workspace, escaped, valid_handle

TOKEN = re.compile(r"""[^\s'"=\[\]{}();!<>|]+""")
IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif", ".bmp"}
ATTRS = ASSETS | {"href", "srcset", "data", "path", "url", "uri", "use"}
PARENT = "__parent.wly"
Change = namedtuple("Change", "before edits")
TreeRow = namedtuple("TreeRow", "path depth muted severity")


def token(line, point):
    return next((m for m in TOKEN.finditer(line) if m.start() <= point <= m.end()), None)


def completion_context(prefix):
    content = prefix.lstrip(" ")
    if content.startswith("!!"):
        return
    if content.startswith("|>"):
        typed = content[2:].lstrip(" \t")
        if not typed or TAG.fullmatch(typed):
            return "tag", typed
        return
    pos = prefix.rfind(">>")
    if pos >= 0 and not escaped(prefix, pos) and valid_handle(prefix[pos+2:] + "_"):
        return "handle", prefix[pos+2:]
    attr = re.match(r"\s*([\w.:-]+)=\s*(\S*)$", prefix)
    if attr and (attr[1].lower() in ATTRS or attr[1].lower().endswith("src")):
        return "path", attr[2]
    link = re.search(r"\]\(([^()\s]*)$", prefix)
    if link:
        return "path", link[1]


def require_name(name):
    if not TOKEN.fullmatch(name) or name in (".", "..") or any(c in name for c in "/\\\0"):
        raise ValueError("Expected a single valid Writerly filename.")


def closest(paths, origin, directory=False):
    if not paths:
        return None
    if len(paths) == 1:
        return paths[0]
    ranked = sorted((distance(origin, p if directory else dirname(p)), p) for p in paths)
    if ranked[0][0] == ranked[1][0]:
        raise ValueError("Ambiguous path. Equally close matches:\n" +
                         "\n".join(p for d, p in ranked if d == ranked[0][0]))
    return ranked[0][1]


class Catalog:
    """Copy directory listings for read-only use outside the index worker."""
    def __init__(self, index):
        self.assets = dict(index.assets)
        self.dirs = dict(index.directories)
        self.roots = index.roots.copy()
        self.trees = set(self.roots.values())
        bases = {root: workspace(join(root, "__parent.wly"), index.folders)
                 for root in self.trees}
        self.workspaces = {p: bases[root] for p, root in self.roots.items()}
        self.tags = {}
        for path, (_, _, tags) in index.files.items():
            root = self.roots[path]
            self.tags.setdefault(root, {}).setdefault(index.islands[path], set()).update(tags)
        self.names = {}
        for (root, name), paths in index.symbols.items():
            for p, entries in paths.items():
                count = sum(s.kind == "def" for s in entries)
                if count:
                    self.names.setdefault(root, {}).setdefault(name, Counter())[index.islands[p]] += count
        self.islands = index.islands.copy()

    def tag_names(self, path):
        island = self.islands[path]
        names = set()
        for scope, tags in self.tags.get(self.roots[path], {}).items():
            if island[:len(scope)] == scope:
                names.update(tags)
        return sorted(names, key=str.casefold)

    def visible(self, path):
        island = self.islands[path]
        return [n for n, scopes in self.names.get(self.roots[path], {}).items()
                if any(count == 1 and island[:len(s)] == s for s, count in scopes.items())]

    def includes(self, origin, candidate):
        return candidate.startswith(self.workspaces[origin] + os.sep)

    def matches(self, path, value, directory=False):
        base = self.workspaces[path]
        value = value.rstrip("/")
        if not value or "\0" in value:
            return []
        if value == "." or value.startswith("./"):
            target = normpath(join(base, value))
            if target == base and directory:
                return [base]
            return [p for p in (self.dirs if directory else self.assets).get(basename(target), ())
                    if p == target and p.startswith(base + os.sep)]
        if value.startswith("../"):
            direct = normpath(join(dirname(path), value))
            if self.includes(path, direct) and direct in (self.dirs if directory else self.assets).get(basename(direct), ()):
                return [direct]
            while value.startswith("../"):
                value = value[3:]
        value = normpath(value)
        pool = [p for p in (self.dirs if directory else self.assets).get(basename(value), ())
                if self.includes(path, p)]
        if value in pool:
            return [value]
        return [p for p in pool if p.endswith(os.sep + value.lstrip(os.sep))]

    def resolve(self, path, value, directory=False, move=False):
        paths = self.matches(path, value, directory)
        origin = dirname(path)
        if move and len(paths) > 1:
            origin = self.roots[path]
            closest(paths, origin, True)
            paths = [p for p in paths if not any(distance(other, p) < distance(origin, p)
                                                  for other in self.trees)]
        return closest(paths, origin, directory)

    def destination(self, path, value, move=False):
        if not TOKEN.fullmatch(value) or "\\" in value:
            raise ValueError("Invalid destination folder.")
        folder = self.resolve(path, value, True, move)
        if not folder:
            raise ValueError("No matching destination folder for " + value)
        return folder

    def templates(self, path, value, setting, text, position):
        name = basename(value)
        require_name(name)
        ext = splitext(name)[1]
        if not ext:
            raise ValueError("The new filename needs an extension.")
        folder = self.destination(path, dirname(value) or ".")
        target = join(folder, name)
        if os.path.lexists(target):
            raise ValueError("File already exists: " + target)
        choices = {}
        if not setting and self.matches(path, "./img-templates", True):
            setting = "./img-templates"
        if setting:
            template = self.destination(path, setting)
            paths = [p for files in self.assets.values() for p in files
                     if p.startswith(template + os.sep) and p.endswith(ext)]
            for p in sorted(paths, key=lambda p: (-len(os.path.commonprefix(
                    [basename(p)[::-1], name[::-1]])), p)):
                choices[p] = "Template"
        refs = [m for m in TOKEN.finditer(text) if m[0].endswith(ext)]
        for label, candidates in (("Previous", reversed([m for m in refs if m.end() < position])),
                                  ("Next", [m for m in refs if m.start() > position])):
            for m in candidates:
                try:
                    p = self.resolve(path, m[0])
                except ValueError:
                    continue
                if p:
                    choices.setdefault(p, label)
                    break
        similar = [p for files in self.assets.values() for p in files
                   if dirname(p) == folder and p.endswith(ext)]
        if similar:
            p = min(similar, key=lambda p: (-len(os.path.commonprefix([basename(p), name])), p))
            choices.setdefault(p, "Similar name")
        if not choices:
            raise ValueError("No matching templates. Set writerly_template_files_directory.")
        return target, tuple(choices.items())


def create(source, target):
    with open(source, "rb") as src, open(target, "xb") as dest:
        try:
            shutil.copyfileobj(src, dest)
            dest.flush()
        except Exception:
            os.unlink(target)
            raise


def read_text(path, buffers):
    if path in buffers:
        return buffers[path]
    with open(path, encoding="utf-8", newline="") as stream:
        return stream.read()


def handle_plan(index, buffers, origin, name, new):
    if not valid_handle(new) or new == name:
        raise ValueError("Choose a different valid handle name.")
    root = index.roots[origin]
    if (root, new) in index.symbols and any(
            s.kind == "def" for sites in index.symbols[root, new].values() for s in sites):
        raise ValueError("Handle already defined: " + new)
    changes = {}
    for path, entries in index.symbols[root, name].items():
        text = read_text(path, buffers)
        # The index counts normalized newlines and strips the UTF-8 BOM.
        extra = [int(path not in buffers and text.startswith("\ufeff"))]
        for line in text.split("\n"):
            extra.append(extra[-1] + int(line.endswith("\r")))
        edits = []
        for site in entries:
            end = site.end + extra[site.row]
            if text[end-len(name):end] != name:
                raise ValueError("File changed during rename: " + path)
            edits.append((end-len(name), end, new))
        changes[path] = Change(text, sorted(set(edits)))
    return {}, changes


def file_plan(cat, buffers, origin, values, new, move):
    if not move:
        require_name(new)
    dest = cat.destination(origin, new, True) if move else None
    moves = {}
    replacements = {}
    for value in values:
        source = cat.resolve(origin, value)
        if not source:
            raise ValueError("File not found: " + value)
        target = join(dest, basename(source)) if move else join(dirname(source), new)
        if os.path.lexists(target) or target in buffers:
            raise ValueError("Destination already exists: " + target)
        moves[source] = target
        updated = join(new, basename(value)) if move else join(dirname(value), new)
        replacements[value] = (source, updated.replace(os.sep, "/"))
    if len({dirname(p) for p in moves}) != 1:
        raise ValueError("Select files in the same folder.")
    if len(set(moves.values())) != len(moves):
        raise ValueError("Conflicting destination paths.")
    changes = {}
    for path in cat.roots:
        if not cat.includes(origin, path):
            continue
        text = read_text(path, buffers)
        edits = []
        for match in TOKEN.finditer(text):
            old = match[0]
            if old not in replacements:
                continue
            source, updated = replacements[old]
            if cat.resolve(path, old) == source:
                edits.append((match.start(), match.end(), updated))
        if edits:
            changes[path] = Change(text, edits)
    return moves, changes


def rewritten(change):
    text = change.before
    for a, b, new in reversed(change.edits):
        text = text[:a] + new + text[b:]
    return text


def tree(index, origin, show_all, warnings=True, missing=True):
    root = index.roots[origin]
    hierarchy = {}
    for path, container in index.roots.items():
        if root != container or (not show_all and index.islands[path]):
            continue
        node = hierarchy
        parts = os.path.relpath(path, root).split(os.sep)
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = path

    def key(name):
        anchor = name.lstrip("#")
        if anchor.endswith(PARENT):
            anchor = anchor[:-len(PARENT)]
        return anchor, (-1 if name.endswith(PARENT) else 0) if name.startswith("#") else 1, name

    def walk(node, depth):
        parents = [n[:-len(PARENT)] for n in node if not n.startswith("#") and n.endswith(PARENT)]
        for name in sorted(node, key=key):
            child = node[name]
            level = depth + sum(name.lstrip("#").startswith(p) and
                                name.lstrip("#") != p + PARENT for p in parents)
            if isinstance(child, dict):
                yield from walk(child, level)
            else:
                report = index.report(child)
                severity = ("error" if report.errors else "warning" if
                            (warnings and report.unused or missing and report.missing) else "")
                yield TreeRow(child, level, bool(index.islands[child]), severity)
    return list(walk(hierarchy, 0))


def commit(moves, changes, buffers, edit_view, retarget):
    """Stage closed files, link destinations exclusively and roll back on failure."""
    import tempfile
    import contextlib
    with contextlib.ExitStack() as clean, contextlib.ExitStack() as rollback:
        staged = {}
        for path, change in changes.items():
            if read_text(path, buffers) != change.before:
                raise ValueError("Document changed during the operation: " + path)
            if path in buffers:
                continue
            if os.path.islink(path):
                raise ValueError("Cannot replace a symbolic link: " + path)
            with tempfile.NamedTemporaryFile(dir=dirname(path), delete=False) as out:
                clean.callback(remove_if_present, out.name)
                out.write(rewritten(change).encode("utf-8"))
            shutil.copymode(path, out.name)
            staged[path] = out.name
        for old, new in moves.items():
            if old in changes or os.path.islink(old) or not os.path.isfile(old):
                raise ValueError("Cannot safely move " + old)
            os.link(old, new)
            rollback.callback(os.unlink, new)
        for path, tmp in staged.items():
            backup = tmp + ".original"
            os.link(path, backup)
            clean.callback(remove_if_present, backup)
            os.replace(tmp, path)
            rollback.callback(os.replace, backup, path)
        for path in changes.keys() & buffers.keys():
            edit_view(path, changes[path])
            rollback.callback(edit_view, path, None)
        for old, new in moves.items():
            os.unlink(old)
            rollback.callback(os.link, new, old)
            if old in buffers:
                retarget(old, new)
                rollback.callback(retarget, new, old)
        rollback.pop_all()


def remove_if_present(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def step(rows, index, action):
    if action in ("first", "last", "up", "down"):
        return {"first": 0, "last": len(rows)-1, "up": max(0, index-1),
                "down": min(len(rows)-1, index+1)}[action]
    depth = rows[index].depth
    direction = -1 if action in ("parent", "previous") else 1
    for i in range(index+direction, len(rows) if direction > 0 else -1, direction):
        if action == "child":
            return i if rows[i].depth > depth else index
        if rows[i].depth < depth:
            return i if action == "parent" else index
        if action != "parent" and rows[i].depth == depth:
            return i
    return index


def completions(cat, origin, typed):
    folder, _, prefix = typed.rpartition("/")
    result = []
    for name, paths in list(cat.assets.items()) + list(cat.dirs.items()):
        if name.startswith(".") or prefix.lower() not in name.lower():
            continue
        for path in paths:
            if not cat.includes(origin, path):
                continue
            if folder:
                if not dirname(path).endswith(os.sep + normpath(folder.lstrip("./"))) and folder != ".":
                    continue
                if folder.startswith(".") and dirname(path) != normpath(join(cat.workspaces[origin], folder)):
                    continue
                value = join(folder, name)
            else:
                value = os.path.relpath(path, cat.workspaces[origin])
            value = value.replace(os.sep, "/")
            if path in cat.dirs.get(name, ()):
                result.append((value + "/", "Folder · " + dirname(value)))
            else:
                result.append((value, dirname(value)))
    return sorted(set(result))

catalogs = {}
