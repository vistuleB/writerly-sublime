"""Sublime UI for Writerly workspace commands."""
import base64
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from html import escape
import os
from os.path import basename, dirname, join, splitext
import subprocess
import sys
import tempfile
import traceback

import sublime
import sublime_plugin

from .lib import files, handles, server

_worker = ThreadPoolExecutor(max_workers=1)
_suggestions = ThreadPoolExecutor(max_workers=1)
_trees = {}
_running = True
PANEL = "writerly_tree"


def background(work, done, quiet=False):
    def run():
        try:
            result = work()
        except Exception as exc:
            if not quiet:
                traceback.print_exc()
                sublime.set_timeout(lambda message=str(exc): sublime.error_message("Writerly\n" + message))
        else:
            sublime.set_timeout(lambda: done(result) if _running else None)
    _worker.submit(run)


def writerly(view):
    return bool(view and view.file_name() and view.match_selector(0, "source.writerly")
                and not view.settings().get("is_widget"))


def contents(view):
    return view.substr(sublime.Region(0, view.size()))


def lookup(view, point):
    line = view.line(point)
    match = files.token(view.substr(line), point - line.a)
    if match:
        return match[0], line.a + match.start()
    return "", point


def publish_catalog(wid, catalog):
    if _running:
        files.catalogs[wid] = catalog


def run_index(view, work, done):
    # Commands need a consistent snapshot even during the typing debounce.
    window = view.window()
    folders = tuple(window.folders())
    snapshots = {v.file_name(): ((v.buffer_id(), v.change_count()), contents(v))
                 for v in window.views() if writerly(v) and not v.is_loading()}
    origin = view.file_name()

    def collect():
        index = handles.Index()
        index.update(folders, snapshots, True)
        catalog = files.Catalog(index)
        return catalog, work(index, catalog, {p: t for p, (_, t) in snapshots.items()})

    def finish(pair):
        if not window.is_valid() or not view.is_valid() or view.file_name() != origin:
            return
        if view.change_count() != snapshots[origin][0][1]:
            sublime.status_message("Writerly source changed. Try again.")
            return
        publish_catalog(window.id(), pair[0])
        done(pair[1])
    background(collect, finish)


def external(path, reveal=False):
    if sys.platform == "darwin":
        command = ["/usr/bin/open"] + (["-R"] if reveal else []) + [path]
    elif sys.platform == "win32":
        os.startfile(dirname(path) if reveal else path)
        return
    else:
        command = ["xdg-open", dirname(path) if reveal else path]
    subprocess.run(command, check=True, timeout=10)


@lru_cache(maxsize=24)
def raster(path, stamp, width):
    with tempfile.TemporaryDirectory() as folder:
        target = join(folder, "image.png")
        if path.lower().endswith(".svg"):
            binary = next((p for p in ("/opt/homebrew/bin/inkscape", "/usr/local/bin/inkscape",
                                       "/Applications/Inkscape.app/Contents/MacOS/inkscape")
                           if os.path.isfile(p)), "inkscape")
            command = [binary, "--export-type=png", "--export-width=" + str(width),
                       "--export-filename=" + target, path]
        else:
            command = ["/usr/bin/sips", "-s", "format", "png", "-Z", str(width), path, "--out", target]
        subprocess.run(command, check=True, timeout=15, capture_output=True)
        with open(target, "rb") as stream:
            return "data:image/png;base64," + base64.b64encode(stream.read()).decode("ascii")


def picture(path, width):
    return '<img src="{}">'.format(raster(path, os.stat(path).st_mtime_ns, width))


def open_path(window, path, mode):
    if not path or not os.path.isfile(path):
        sublime.error_message("Writerly could not find that file.")
        return
    if os.path.getsize(path) > 100 * 1024**2 and not sublime.ok_cancel_dialog(
            "This file exceeds 100 MB. Open it anyway?"):
        return
    if mode in ("default", "reveal"):
        background(lambda: external(path, mode == "reveal"), lambda _: None)
    elif mode == "image":
        if splitext(path)[1].lower() not in files.IMAGE:
            sublime.error_message("Unsupported image type.")
        elif sys.platform == "darwin":
            background(lambda: picture(path, 1600),
                       lambda html: window.new_html_sheet(basename(path), html) if window.is_valid() else None)
        else:
            window.open_file(path)
    else:
        window.open_file(path)


def apply(window, plan):
    moves, changes = plan
    views = {}
    try:
        for w in sublime.windows():
            for v in w.views():
                p = v.file_name()
                if p in moves.values():
                    raise ValueError("Destination already open: " + p)
                if p not in changes and p not in moves:
                    continue
                if v.is_loading() or v.is_read_only() or (p in views and views[p].buffer_id() != v.buffer_id()):
                    raise ValueError("File is busy, read-only or open in multiple buffers: " + p)
                views[p] = v

        def update(path, change):
            v = views[path]
            if change is None:
                v.run_command("undo")
                return
            v.run_command("writerly_replace_ranges", {"edits": change.edits})
            if contents(v) != files.rewritten(change):
                raise ValueError("Could not apply edits in " + path)

        def retarget(old, new):
            views[old].retarget(new)
            views[new] = views.pop(old)

        buffers = {p: contents(v) if p in changes else "" for p, v in views.items()}
        # Scratch buffers can report clean even with unsaved text.
        save_after = [views[p] for p in changes.keys() & views.keys()
                      if not views[p].is_dirty() and not views[p].is_scratch()
                      and os.path.isfile(p)]
        files.commit(moves, changes, buffers, update, retarget)
        # Wait until all edits and moves have succeeded so rollback never saves.
        for view in save_after:
            view.run_command("save")
    except Exception as exc:
        sublime.error_message("Writerly\n" + str(exc))
        return
    window.run_command("writerly_refresh_index")
    sublime.status_message("Writerly updated {} files and {} buffers".format(
        len(moves) + len(changes.keys() - buffers.keys()), len(changes.keys() & buffers.keys())))


class WriterlyReplaceRangesCommand(sublime_plugin.TextCommand):
    def run(self, edit, edits):
        for a, b, new in reversed(edits):
            self.view.replace(edit, sublime.Region(a, b), new)


class WriterlyFileCommand(sublime_plugin.TextCommand):
    def is_enabled(self, action):
        return bool(self.view.file_name()) if action == "current" else writerly(self.view)

    def run(self, edit, action):
        view = self.view
        window = view.window()
        path = view.file_name()
        if action == "current":
            open_path(window, path, "default")
            return
        selections = list(view.sel())
        if not selections:
            return
        point = selections[0].b
        value, start = lookup(view, point)
        if action == "symbol":
            site = next((s for s in files.sites(path, contents(view))
                         if s.kind != "asset" and s.start <= point <= s.end), None)
            if site and server.buffer(view):
                view.run_command("lsp_symbol_rename")
                return
            if site:
                action, value = "handle", site.name
            else:
                action = "move" if point - start <= value.rfind("/") else "rename"
        if not value:
            sublime.status_message("Place the caret on a file reference.")
            return
        if action in ("text", "default", "image"):
            run_index(view, lambda i, c, b: c.resolve(path, value),
                      lambda p: open_path(window, p, action))
            return
        if action == "create":
            setting = view.settings().get("writerly_template_files_directory", "")
            run_index(view, lambda i, c, b: c.templates(path, value, setting, b[path], start),
                      lambda result: choose_template(window, *result))
            return
        labels = {"handle": ("New handle", value), "rename": ("New filename", basename(value)),
                  "move": ("Destination folder", dirname(value))}
        values = [lookup(view, s.b)[0] for s in selections] if action == "move" else [value]
        version = view.change_count()

        def submit(new):
            if not new or new == labels[action][1]:
                return
            if not view.is_valid() or version != view.change_count() or path != view.file_name():
                sublime.status_message("Writerly source changed. Try again.")
                return

            def build(index, cat, buffers):
                if action == "handle":
                    return files.handle_plan(index, buffers, path, value, new)
                return files.file_plan(cat, buffers, path, values, new, action == "move")
            run_index(view, build, lambda plan: apply(window, plan))

        panel = window.show_input_panel(*labels[action], submit, None, None)
        panel.run_command("select_all")


def choose_template(window, target, choices):
    def select(i):
        if i < 0:
            return

        def finished(_):
            window.run_command("writerly_refresh_index")
            sublime.status_message("Created " + target)
        background(lambda: files.create(choices[i][0], target), finished)
    if len(choices) == 1:
        select(0)
    else:
        window.show_quick_panel([[label + " · " + basename(p), p] for p, label in choices], select)


def display_tree(window, origin, show_all):
    path = origin.file_name()

    warnings = origin.settings().get("writerly_unused_handle_warnings", True)
    missing = origin.settings().get("writerly_missing_file_warnings", True)

    def collect(index, cat, buffers):
        rows = files.tree(index, path, show_all, warnings, missing)
        return index.roots[path], rows

    def display(result):
        root, rows = result
        panel = window.create_output_panel(PANEL)
        panel.settings().set("writerly_tree", True)
        panel.settings().set("auto_indent", False)
        panel.settings().set("word_wrap", False)
        panel.settings().set("line_numbers", False)
        panel.settings().set("gutter", False)
        panel.settings().set("highlight_line", True)
        title = "All files" if show_all else "Active files"
        lines = [root + "    ·    " + title + "    ·    Tab to switch"]
        line = 1
        for i, row in enumerate(rows, 1):
            if row.path == path:
                line = i
            label = "    " * row.depth + basename(row.path)
            folder = os.path.relpath(dirname(row.path), root)
            lines.append(label + ("    " + folder if folder != "." else ""))
        panel.set_read_only(False)
        panel.run_command("select_all")
        panel.run_command("insert", {"characters": "\n".join(lines)})
        panel.set_read_only(True)
        for level, scope in (("comment", "comment"), ("error", "message.error"),
                             ("warning", "message.warning")):
            regions = [panel.line(panel.text_point(i, 0)) for i, r in enumerate(rows, 1)
                       if (r.muted if level == "comment" else r.severity == level)]
            panel.add_regions("writerly.tree." + level, regions, scope, "",
                              sublime.DRAW_NO_FILL | sublime.DRAW_SOLID_UNDERLINE)
        _trees[window.id()] = (panel, origin, rows, show_all)
        window.run_command("show_panel", {"panel": "output." + PANEL})
        window.focus_view(panel)
        select_row(panel, line if rows else 0)

    run_index(origin, collect, display)


def select_row(panel, line):
    pt = panel.text_point(line, 0)
    panel.sel().clear()
    panel.sel().add(sublime.Region(pt))
    panel.show(pt, animate=False)


class WriterlyDocumentTreeCommand(sublime_plugin.WindowCommand):
    def run(self, toggle=False):
        wid = self.window.id()
        if toggle and self.window.active_panel() == "output." + PANEL:
            self.window.run_command("hide_panel")
            return
        view = self.window.active_view()
        if not writerly(view) and wid in _trees:
            view = _trees[wid][1]
        if writerly(view):
            display_tree(self.window, view, any(p.startswith("#") for p in view.file_name().split(os.sep)))
        else:
            sublime.status_message("Open a Writerly file to inspect its document tree.")


class WriterlyTreeNavigateCommand(sublime_plugin.TextCommand):
    def run(self, edit, action):
        view = self.view
        window = view.window()
        session = _trees.get(window.id())
        if not session:
            return
        panel, origin, rows, show_all = session
        line = view.rowcol(view.sel()[0].b)[0]
        if action == "mode" or (line == 0 and action in ("open", "close")):
            active = window.active_view()
            display_tree(window, active if writerly(active) else origin, not show_all)
            return
        if not rows:
            return
        index = max(0, min(line - 1, len(rows) - 1))
        if action in ("open", "close"):
            if action == "close":
                window.run_command("hide_panel")
            window.focus_view(window.open_file(rows[index].path))
            return
        target = files.step(rows, index, action)
        select_row(panel, target + 1)


class WriterlyRestartCommand(sublime_plugin.ApplicationCommand):
    def run(self):
        def restart():
            for name in ("writerly_indent", "writerly_diagnostics", "writerly_files"):
                sublime_plugin.reload_plugin(__package__ + "." + name)
        sublime.set_timeout(restart)


class WriterlyFilesListener(sublime_plugin.EventListener):
    def on_pre_close_window(self, window):
        _trees.pop(window.id(), None)
        files.catalogs.pop(window.id(), None)

    def on_selection_modified(self, view):
        if not view.settings().get("writerly_tree") or not view.sel():
            return
        window = view.window()
        if not window or window.active_panel() != "output." + PANEL:
            return
        session = _trees.get(window.id())
        if not session or session[0] != view:
            return
        line = view.rowcol(view.sel()[0].b)[0]
        if not 1 <= line <= len(session[2]):
            return

        def preview():
            if (view.is_valid() and view.sel() and view.rowcol(view.sel()[0].b)[0] == line
                    and window.active_panel() == "output." + PANEL and
                    _trees.get(window.id()) is session):
                window.open_file(session[2][line-1].path, sublime.TRANSIENT)
                window.focus_view(view)
        sublime.set_timeout(preview, 100)

    def on_hover(self, view, point, zone):
        self.hover = None
        if zone != sublime.HOVER_TEXT or not writerly(view) or point < 0:
            return
        window = view.window()
        cat = files.catalogs.get(window.id())
        if not cat or view.file_name() not in cat.roots:
            return
        value, start = lookup(view, point)
        matches = cat.matches(view.file_name(), value)
        if len(matches) != 1:
            return
        path = matches[0]
        image = splitext(path)[1].lower() in files.IMAGE
        links = '<a href="default">Open with default</a> · <a href="text">Open in Sublime</a>'
        if image:
            links += ' · <a href="image">Open as image</a>'
        links += ' · <a href="reveal">Reveal</a>'
        body = "<body>" + escape(path) + "<br>" + links
        view.show_popup(body + "</body>", location=point, max_width=780, max_height=600,
                        flags=sublime.HIDE_ON_MOUSE_MOVE_AWAY,
                        on_navigate=lambda mode: open_path(window, path, mode))
        if image and sys.platform == "darwin":
            def update(html):
                if (view.is_valid() and view.is_popup_visible()
                        and getattr(self, "hover", None) == (view.id(), point, path)):
                    view.update_popup(body + "<br>" + html + "</body>")
            self.hover = (view.id(), point, path)
            background(lambda: picture(path, 360), update, quiet=True)

    def on_text_command(self, view, command, args):
        # A manual completion request otherwise falls back to words in the buffer.
        if command == "auto_complete" and writerly(view) and view.sel():
            if not completion_at(view, view.sel()[0].b):
                return "hide_auto_complete"

    def on_modified(self, view):
        if not writerly(view) or not view.settings().get("auto_complete", True):
            return
        version = view.change_count()

        def suggest():
            if (not _running or not view.is_valid() or view.change_count() != version
                    or not view.sel() or not view.window() or view.window().active_view() != view
                    or view.is_auto_complete_visible()):
                return
            # Sublime groups consecutive keystrokes into a single insert.
            if view.command_history(0, True)[0] != "insert":
                return
            if completion_at(view, view.sel()[0].b):
                view.run_command("auto_complete", {"disable_auto_insert": True,
                                                   "api_completions_only": True})
        sublime.set_timeout(suggest, view.settings().get("auto_complete_delay", 50))

    def on_query_completions(self, view, prefix, locations):
        syntax = view.syntax()
        if not syntax or syntax.scope != "source.writerly" or view.settings().get("is_widget"):
            return
        # An empty result must also suppress Sublime's generic word suggestions.
        flags = sublime.INHIBIT_WORD_COMPLETIONS | sublime.INHIBIT_EXPLICIT_COMPLETIONS
        self.latest = None
        empty = ([], flags)
        if not locations or not view.window():
            return empty
        context = completion_at(view, locations[0])
        if context and context[0] == "handle" and server.buffer(view):
            return None
        cat = files.catalogs.get(view.window().id())
        path = view.file_name()
        if not cat or path not in cat.roots:
            return empty
        if not context:
            return empty
        kind, typed = context
        results = sublime.CompletionList()
        self.latest = results

        def collect():
            items = []
            try:
                if self.latest is not results:
                    return
                if kind == "tag":
                    choices = [(n, "Writerly tag") for n in cat.tag_names(path) if n != typed]
                elif kind == "handle":
                    choices = [(n, "Writerly handle") for n in cat.visible(path)]
                else:
                    choices = files.completions(cat, path, typed)
                for name, label in choices:
                    if self.latest is not results or not _running:
                        items.clear()
                        break
                    items.append(sublime.CompletionItem.command_completion(
                        basename(name.rstrip("/")), "writerly_complete",
                        {"kind": kind, "name": name}, annotation=label))
            except Exception:
                traceback.print_exc()
            finally:
                results.set_completions(items, flags)
        _suggestions.submit(collect)
        return results


def completion_at(view, pos):
    start = view.line(pos).a
    prefix = view.substr(sublime.Region(start, pos))
    context = files.completion_context(prefix)
    if not context or view.match_selector(max(start, pos - 1), "comment, markup.raw.block.writerly, constant.other.language.writerly"):
        return None
    kind, typed = context
    if kind == "tag" and not view.match_selector(
            start + prefix.index("|>"), "punctuation.definition.tag.writerly"):
        return None
    if kind == "path" and prefix[:len(prefix) - len(typed)].rstrip().endswith("="):
        if not view.match_selector(start + prefix.index("="), "punctuation.separator.key-value.writerly"):
            return None
    return context


class WriterlyCompleteCommand(sublime_plugin.TextCommand):
    def run(self, edit, kind, name):
        for sel in reversed(list(self.view.sel())):
            pos = sel.b
            context = completion_at(self.view, pos)
            if context and context[0] == kind:
                start = pos - len(context[1])
                end = pos
                replacement = name
                if kind == "tag":
                    if self.view.substr(start - 1) == ">":
                        replacement = " " + name
                    if self.view.match_selector(start, "entity.name.tag.writerly"):
                        end = self.view.extract_scope(start).end()
                elif kind == "path":
                    value, offset = lookup(self.view, pos)
                    if offset == start:
                        end = start + len(value)
                self.view.replace(edit, sublime.Region(start, end), replacement)
        if name.endswith("/"):
            sublime.set_timeout(lambda: self.view.run_command("auto_complete"), 10)


def plugin_unloaded():
    global _running
    _running = False
    _worker.shutdown(wait=False)
    _suggestions.shutdown(wait=False)
    for window in sublime.windows():
        if window.id() in _trees:
            window.destroy_output_panel(PANEL)
