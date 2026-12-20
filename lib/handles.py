"""Writerly symbols and asset references. All offsets are Unicode characters."""
from collections import defaultdict, namedtuple
import os
from os.path import basename, dirname, join, normpath
import re
import unicodedata

from .diagnostics import Problem, TAG, recover, valid_handle

Site = namedtuple("Site", "path row start end name kind preview")
Report = namedtuple("Report", "errors unused missing links")
ATTRIBUTE_HANDLE = re.compile(r"handle=\s*([^\s#|]+)")
SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
ASSETS = set("original poster cover image thumbnail preview logo icon favicon background file source".split())
SKIP = {"node_modules", "build", "dist", "out", "__pycache__"}


def escaped(line, pos):
    i = pos
    while i and line[i-1] == "\\":
        i -= 1
    return (pos - i) % 2


def letter(c):
    return unicodedata.category(c)[0] in "LNM"


def inline(line):
    # Walk backwards from each marker. Consume a same-line value eagerly.
    floor = 0
    after_value = False
    for marker in re.finditer("##<<", line):
        if marker.start() < floor:
            continue
        i = marker.start()
        while i > floor and line[i-1] not in " {([" and line[i-2:i] != "##":
            i -= 1
        if i == floor and floor and not after_value:
            continue
        name, *decorators = line[i:marker.start()].split("#")
        if not valid_handle(name) or any(
                not item or any(c not in "_:'-" and not letter(c) for c in item)
                for item in decorators):
            continue
        yield i, name
        floor = marker.end()
        closer = line.find(">>##", floor)
        while closer >= 0 and escaped(line, closer):
            closer = line.find(">>##", closer + 4)
        after_value = closer >= 0
        if after_value:
            floor = closer + 4


def indexed_file(path, stamp, text, assets_only=False):
    tags = set()
    entries = tuple(sites(path, text, tags, assets_only))
    return stamp, entries, frozenset(tags)


def sites(path, text, tags=None, assets_only=False):
    lines = text.split("\n")
    kinds = {}
    recover(lines, kinds)
    offset = 0
    for row, line in enumerate(lines):
        base = offset
        offset += len(line) + 1
        kind = kinds.get(row)
        if kind == "tag":
            if tags is not None:
                name = line.lstrip(" ")[2:].strip()
                if TAG.fullmatch(name):
                    tags.add(name)
            continue
        if kind in ("opening", "closing") or not ("=" in line or ">>" in line or "##<<" in line):
            continue
        content = line.lstrip(" ")
        start = base + len(line) - len(content)
        comment = content.startswith("!!") and kind != "code"
        preview = content[:140]
        if kind == "attribute":
            match = ATTRIBUTE_HANDLE.match(content)
            if not assets_only and match and valid_handle(match[1]):
                yield Site(path, row, start + match.start(1), start + match.end(1),
                           match[1], "def", preview)
            key, _, value = content.partition("=")
            value = value.strip()
            if ((key.lower().endswith("src") or key.lower() in ASSETS) and value
                    and not re.search(r"\s", value) and not value.startswith("#")
                    and not SCHEME.match(value)):
                pos = start + content.index(value, len(key)+1)
                yield Site(path, row, pos, pos+len(value), value, "asset", preview)
        elif not assets_only and kind in (None, "code") and not comment and "##<<" in line:
            for pos, name in inline(content):
                yield Site(path, row, start+pos, start+pos+len(name), name, "def", preview)
        if assets_only or kind == "code":
            continue
        for marker in re.finditer(">>", content):
            if escaped(content, marker.start()):
                continue
            end = marker.end()
            while end < len(content) and (content[end] in "_.:'-^" or letter(content[end])):
                end += 1
            name = content[marker.end():end].rstrip(".:-")
            if name:
                yield Site(path, row, start+marker.start(), start+marker.end()+len(name),
                           name, "comment" if comment else "use", preview)


def parents(path):
    while dirname(path) != path:
        path = dirname(path)
        yield path


def workspace(path, folders):
    for folder in folders:
        if path.startswith(folder + os.sep):
            return folder
    root = dirname(path)
    for parent in parents(path):
        if parent in (os.path.expanduser("~"), "/", "/tmp", "/private/tmp"):
            break
        if os.path.exists(join(parent, ".git")):
            return parent
        if os.path.isfile(join(parent, "__parent.wly")):
            root = parent
    return root


def distance(root, directory):
    relative = os.path.relpath(directory, root)
    return relative.split(os.sep).count("..")


class Index:
    """One serial worker owns the cache. Publish only immutable results."""
    def __init__(self, assets_only=False):
        self.assets_only = assets_only
        self.files = {}
        self.assets = defaultdict(list)
        self.directories = defaultdict(list)
        self.roots = {}
        self.islands = {}
        self.symbols = defaultdict(dict)
        self.folders = None
        self.overlays = set()

    def scan(self, folders, buffers):
        self.assets.clear()
        self.directories.clear()
        paths = set(buffers)
        roots = {workspace(path, folders) for path in buffers}
        for root in sorted(roots):
            if any(p in roots for p in parents(root)):
                continue
            for directory, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".")]
                self.directories[basename(directory)].append(directory)
                for name in files:
                    path = join(directory, name)
                    self.assets[name].append(path)
                    if name.endswith(".wly"):
                        paths.add(path)
        for path in paths - buffers.keys():
            try:
                stat = os.stat(path)
                stamp = (stat.st_mtime_ns, stat.st_size)
                if self.files.get(path, (None,))[0] != stamp:
                    with open(path, encoding="utf-8-sig") as stream:
                        self.files[path] = indexed_file(path, stamp, stream.read(), self.assets_only)
            except (OSError, UnicodeError):
                self.files.pop(path, None)
        for path in self.files.keys() - paths:
            del self.files[path]
        containers = {dirname(path) for path in paths}
        self.roots = {}
        self.islands = {}
        self.symbols.clear()
        for path in sorted(paths):
            chain = list(reversed(list(parents(path))))
            self.roots[path] = next(p for p in chain if p in containers)
            self.islands[path] = tuple(p for p in chain + [path] if basename(p).startswith("#"))
            if path in self.files:
                self.add(path)
        self.trees = set(self.roots.values())

    def add(self, path):
        root = self.roots[path]
        for site in self.files[path][1]:
            if site.kind != "asset":
                self.symbols[root, site.name].setdefault(path, []).append(site)

    def update(self, folders, buffers, refresh=False):
        # A buffer stamp is distinct from a disk stamp even after a save.
        if refresh or folders != self.folders or buffers.keys() != self.overlays:
            self.scan(folders, buffers)
            self.folders = folders
            self.overlays = set(buffers)
        for path, (version, text) in buffers.items():
            stamp = ("buffer", version)
            if self.files.get(path, (None,))[0] == stamp:
                continue
            for old in self.files.get(path, (None, ()))[1]:
                key = self.roots[path], old.name
                if key in self.symbols:
                    self.symbols[key].pop(path, None)
                    if not self.symbols[key]:
                        del self.symbols[key]
            self.files[path] = indexed_file(path, stamp, text, self.assets_only)
            self.add(path)
        return {path: self.report(path) for path in buffers}

    def resolve(self, path, name):
        groups = defaultdict(list)
        uses = []
        for entries in self.symbols.get((self.roots[path], name), {}).values():
            for entry in entries:
                if entry.kind == "def":
                    groups[self.islands[entry.path]].append(entry)
                else:
                    uses.append(entry)
        island = self.islands[path]
        accessible = []
        for depth in range(len(island), -1, -1):
            matches = groups.get(island[:depth], ())
            if len(matches) == 1:
                return tuple(matches), None, tuple(sorted(uses)), len(groups.get(island, ()))
            accessible.extend(matches)
        message = "Ambiguous" if accessible else "Inaccessible" if groups else "Undefined"
        targets = accessible or [s for group in groups.values() for s in group]
        return tuple(sorted(targets)), message, tuple(sorted(uses)), len(groups.get(island, ()))

    def asset_warning(self, path, value):
        if value.startswith("./"):
            base = workspace(path, self.folders)
            target = normpath(join(base, value))
            if target.startswith(base + os.sep) and target in self.assets.get(basename(target), ()):
                return
        elif os.path.isabs(value) or value.startswith("../"):
            if os.path.isfile(join(dirname(path), value)):
                return
        else:
            suffix = os.sep + normpath(value)
            matches = [p for p in self.assets.get(basename(value), ()) if p.endswith(suffix)]
            if matches:
                if len(matches) != 1 or not dirname(value) or len(self.trees) < 2:
                    return
                root = self.roots[path]
                directory = dirname(matches[0])
                depth = distance(root, directory)
                if not any(distance(other, directory) < depth for other in self.trees):
                    return
                folder = dirname(normpath(value))
                closer = [(distance(root, p), p) for p in self.directories.get(basename(folder), ())
                          if p.endswith(os.sep + folder) and distance(root, p) < depth]
                if closer:
                    nearest = [p for d, p in closer if d == min(closer)[0]]
                    if len(nearest) == 1:
                        return "File only found at {}. Missing from {}".format(matches[0], nearest[0])
                return
        return "Local file not found: " + value

    def report(self, path):
        errors, unused, missing, links = [], [], [], []
        cache = {}
        for site in self.files[path][1]:
            name = site.name
            if site.kind == "asset":
                warning = self.asset_warning(path, name)
                if warning:
                    missing.append(Problem(site.start, site.end, warning))
                continue
            if name not in cache:
                cache[name] = self.resolve(path, name)
            defs, error, uses, count = cache[name]
            links.append((site, defs, uses))
            if site.kind == "def":
                if count > 1:
                    errors.append(Problem(site.start, site.end, "Duplicate handle: " + name))
                elif not any(u.kind == "use" for u in uses):
                    unused.append(Problem(site.start, site.end, "Unused handle: " + name))
            elif site.kind == "use" and error:
                errors.append(Problem(site.start, site.end, error + " handle: " + name))
        return Report(tuple(errors), tuple(unused), tuple(missing), tuple(links))
