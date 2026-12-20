"""Live Writerly checks. Only immutable text snapshots leave the UI thread."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from html import escape
import os
import subprocess
import traceback

import sublime
import sublime_plugin

from .lib import diagnostics, handles, files, server


KEY = "writerly.errors"
FLAGS = sublime.DRAW_SQUIGGLY_UNDERLINE | sublime.DRAW_NO_FILL | sublime.DRAW_NO_OUTLINE
_worker = ThreadPoolExecutor(max_workers=1)
_index_worker = ThreadPoolExecutor(max_workers=1)
_windows = {}
_local = {}
_links = {}
WARNING = "writerly.warnings"
_pending = {}
_reports = {}
_running = True
_warned = False


def writerly(view):
    syntax = view.syntax()
    return syntax and syntax.scope == "source.writerly" and not view.settings().get("is_widget")


def enabled(view):
    return writerly(view) and view.settings().get("writerly_diagnostics", True)


def clear(view):
    _pending.pop(view.id(), None)
    _reports.pop(view.id(), None)
    _local.pop(view.id(), None)
    _links.pop(view.id(), None)
    view.erase_regions(WARNING)
    view.erase_regions(KEY)
    view.erase_status(KEY)


def schedule(view, delay=180):
    if not _running or not view.is_valid():
        return
    key = view.id()
    if not enabled(view):
        if key in _reports or key in _pending:
            clear(view)
        return
    if server.buffer(view):
        _local.pop(key, None)
        _pending.pop(key, None)
        render(view)
        return
    version = view.change_count()
    if key in _local and _local[key][0] == version:
        return
    if key in _reports:
        clear(view)
    ticket = object()
    _pending[key] = ticket

    def current():
        return (_running and _pending.get(key) is ticket and view.is_valid()
                and view.change_count() == version and enabled(view))

    def publish(problems):
        if not current():
            return
        _pending.pop(key, None)
        _local[key] = (version, problems)
        render(view)

    def analyze(text):
        global _warned
        try:
            nodes = diagnostics.parse(text)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            if not _warned:
                print("Writerly: using line validation without Tree-sitter:", exc)
                _warned = True
            nodes = None
        problems = diagnostics.validate(text, nodes)
        sublime.set_timeout(partial(publish, problems), 0)

    def snapshot():
        if current():
            _worker.submit(analyze, view.substr(sublime.Region(0, view.size())))

    sublime.set_timeout(snapshot, delay)


def show_problem(view, problem, point):
    view.show_popup("<body><b>Writerly</b><br>{}</body>".format(escape(problem.message)),
                    flags=sublime.HIDE_ON_MOUSE_MOVE_AWAY, location=point, max_width=520)


def render(view):
    key = view.id()
    version = view.change_count()
    if not enabled(view):
        view.erase_regions(KEY)
        view.erase_regions(WARNING)
        view.erase_status(KEY)
        _reports.pop(key, None)
        return
    remote = server.buffer(view)
    errors = [] if remote else list(_local.get(key, (None, ()))[1])
    warnings = []
    report = _links.get(key)
    if report:
        if not remote:
            errors.extend(report.errors)
            if view.settings().get("writerly_unused_handle_warnings", True):
                warnings.extend(report.unused)
        if view.settings().get("writerly_missing_file_warnings", True):
            warnings.extend(report.missing)
    problems = sorted(errors + warnings)
    result = (version, problems, sorted(errors))
    if _reports.get(key) == result:
        return
    _reports[key] = result
    counts = []
    for issues, region, level in ((errors, KEY, "error"), (warnings, WARNING, "warning")):
        if issues:
            regions = [sublime.Region(p.start, p.end) for p in issues]
            view.add_regions(region, regions, "message." + level, "dot", FLAGS)
            counts.append("{} {}{}".format(len(issues), level, "" if len(issues) == 1 else "s"))
        else:
            view.erase_regions(region)
    if counts:
        view.set_status(KEY, "Writerly: " + ", ".join(counts))
    else:
        view.erase_status(KEY)


class WindowState:
    def __init__(self):
        self.index = handles.Index()
        self.snapshots = {}
        self.refresh = True
        self.ticket = None
        self.jump = None


def reindex(window, refresh=False, jump=None):
    if not _running or not window or not window.is_valid():
        return
    wid = window.id()
    state = _windows.setdefault(wid, WindowState())
    state.refresh |= refresh
    if jump:
        state.jump = jump
    ticket = state.ticket = object()

    def current():
        return _running and _windows.get(wid) is state and state.ticket is ticket

    def publish(views, results, catalog):
        if not current():
            return
        files.catalogs[wid] = catalog
        state.ticket = None
        for view, path, version in views:
            if (view.is_valid() and view.file_name() == path and writerly(view)
                    and view.change_count() == version):
                _links[view.id()] = results[path]
                render(view)
        if state.jump:
            view, version, point, usages = state.jump
            state.jump = None
            if (view.is_valid() and view.change_count() == version and view.sel()
                    and view.sel()[0].b == point and window.active_view() == view):
                navigate(view, point, usages)

    def analyze(folders, snapshots, scan, views, assets_only):
        try:
            if state.index.assets_only != assets_only:
                state.index = handles.Index(assets_only=assets_only)
                scan = True
            results = state.index.update(folders, snapshots, scan)
            catalog = files.Catalog(state.index)
        except Exception:
            traceback.print_exc()
            sublime.set_timeout(lambda: sublime.status_message("Writerly index failed. See console."))
            return
        sublime.set_timeout(partial(publish, views, results, catalog))

    def snapshot():
        if not current() or not window.is_valid():
            return
        snapshots = {}
        views = []
        for view in window.views():
            path = view.file_name()
            if not path or view.is_loading() or not writerly(view):
                continue
            version = view.change_count()
            views.append((view, path, version))
            token = (view.buffer_id(), version)
            cached = state.snapshots.get(path)
            snapshots[path] = (cached if cached and cached[0] == token else
                               (token, view.substr(sublime.Region(0, view.size()))))
        if not views:
            files.catalogs.pop(wid, None)
            _windows.pop(wid, None)
            return
        state.snapshots = snapshots
        assets_only = all(server.buffer(view) for view, _, _ in views)
        _index_worker.submit(analyze, tuple(window.folders()), snapshots, state.refresh, views, assets_only)
        state.refresh = False

    sublime.set_timeout(snapshot, 0 if jump else 180)


def visit(window, site):
    if not window.is_valid():
        return
    view = window.find_open_file(site.path) or window.open_file(site.path)
    window.focus_view(view)

    def select(attempt=0):
        if not view.is_valid() or not _running:
            return
        if view.is_loading() and attempt < 100:
            sublime.set_timeout(partial(select, attempt + 1), 30)
            return
        region = sublime.Region(site.start, site.end)
        expected = site.name if site.kind == "def" else ">>" + site.name
        if view.substr(region) != expected:
            sublime.status_message("Writerly target changed. Try again.")
            return
        view.sel().clear()
        view.sel().add(region)
        view.show_at_center(region, animate=False)

    select()


def navigate(view, point, usages):
    report = _links.get(view.id())
    for site, definitions, references in report.links if report else ():
        if site.start <= point <= site.end:
            to_uses = usages or site.kind == "def"
            targets = references if to_uses else definitions
            if not targets:
                what = "usages" if to_uses else "definition"
                sublime.status_message("No {} for {}".format(what, site.name))
            elif len(targets) == 1:
                visit(view.window(), targets[0])
            else:
                window = view.window()
                base = os.path.commonpath([os.path.dirname(t.path) for t in targets])
                items = [["{}:{}".format(os.path.relpath(t.path, base), t.row + 1),
                          t.preview] for t in targets]
                window.show_quick_panel(items, lambda i: visit(window, targets[i]) if i >= 0 else None)
            return
    sublime.status_message("Place the caret on a Writerly handle")


class WriterlyGotoHandleCommand(sublime_plugin.TextCommand):
    def run(self, edit, usages=False):
        view = self.view
        if view.sel() and server.buffer(view):
            point = view.sel()[0].b
            if not usages and any(site.kind == "def" and site.start <= point <= site.end
                                  for site in handles.sites(view.file_name(), view.substr(sublime.Region(0, view.size())))):
                usages = True
            view.run_command("lsp_symbol_references" if usages else "lsp_symbol_definition")
            return
        if view.sel():
            reindex(view.window(), refresh=True,
                    jump=(view, view.change_count(), view.sel()[0].b, usages))

    def is_enabled(self, usages=False):
        return bool(self.view.file_name() and writerly(self.view))


class WriterlyRefreshIndexCommand(sublime_plugin.WindowCommand):
    def run(self):
        reindex(self.window, refresh=True)


def plugin_loaded():
    for window in sublime.windows():
        for view in window.views():
            schedule(view)
        reindex(window, refresh=True)


class WriterlyServerListener(sublime_plugin.ViewEventListener):
    @classmethod
    def is_applicable(cls, settings):
        return (settings.get("syntax") or "").endswith("Writerly.sublime-syntax")

    def __init__(self, view):
        super().__init__(view)
        self.active = False
        view.settings().add_on_change("writerly.lsp", self.sync)
        self.sync()

    def sync(self):
        active = bool(server.buffer(self.view))
        if active != self.active:
            self.active = active
            sublime.set_timeout(self.refresh)

    def refresh(self):
        if self.view.is_valid():
            schedule(self.view, 0)
            reindex(self.view.window())

    def on_close(self):
        self.view.settings().clear_on_change("writerly.lsp")


class WriterlyDiagnosticsListener(sublime_plugin.EventListener):
    def on_init(self, views):
        for view in views:
            schedule(view)
            reindex(view.window())

    def on_load(self, view):
        schedule(view, 0)
        if view.file_name() and writerly(view):
            reindex(view.window(), refresh=True)

    def on_activated(self, view):
        schedule(view, 0)
        if view.file_name() and writerly(view):
            reindex(view.window(), refresh=True)

    def on_modified(self, view):
        schedule(view)
        if view.file_name() and writerly(view):
            reindex(view.window())

    def on_post_save(self, view):
        if view.window() and (enabled(view) or view.window().id() in _windows):
            reindex(view.window(), refresh=True)

    def on_revert(self, view):
        schedule(view, 0)
        if view.file_name() and writerly(view):
            reindex(view.window(), refresh=True)

    def on_pre_close(self, view):
        if view.file_name() and writerly(view):
            reindex(view.window(), refresh=True)
        if view.id() in _pending or view.id() in _reports or view.id() in _links:
            clear(view)

    def on_pre_close_window(self, window):
        _windows.pop(window.id(), None)

    def on_hover(self, view, point, zone):
        if zone not in (sublime.HOVER_TEXT, sublime.HOVER_GUTTER) or point < 0:
            return
        report = _reports.get(view.id())
        if not report or report[0] != view.change_count():
            return
        for problem in report[1]:
            if (problem.start <= point < problem.end or
                    (zone == sublime.HOVER_GUTTER and view.line(point).contains(problem.start))):
                show_problem(view, problem, point)
                break


class WriterlyGotoErrorCommand(sublime_plugin.TextCommand):
    # Keep existing F8 bindings navigating all problems by default.
    def run(self, edit, backward=False, errors_only=False):
        view = self.view
        report = _reports.get(view.id())
        if not report or report[0] != view.change_count():
            schedule(view, 0)
            sublime.status_message("Writerly is checking this file")
            return
        problems = list(report[2] if errors_only else report[1])
        remote = server.buffer(view)
        if remote and remote.has_latest_diagnostics():
            for item, region in remote.diagnostics:
                if item.get("severity", 1) <= (1 if errors_only else 2):
                    problems.append(diagnostics.Problem(region.begin(), region.end(), item["message"]))
            problems.sort()
        if not problems:
            label = "errors" if errors_only else "problems"
            sublime.status_message("No Writerly {} in this file".format(label))
            return
        point = view.sel()[0].begin()
        if backward:
            target = next((p for p in reversed(problems) if p.start < point), problems[-1])
        else:
            target = next((p for p in problems if p.start > point), problems[0])
        view.sel().clear()
        view.sel().add(sublime.Region(target.start, target.end))
        view.show(target.start, animate=False)
        show_problem(view, target, target.start)

    def is_enabled(self, backward=False, errors_only=False):
        return bool(enabled(self.view))


def plugin_unloaded():
    global _running
    _running = False
    _worker.shutdown(wait=False)
    _index_worker.shutdown(wait=False)
    _windows.clear()
    for window in sublime.windows():
        for view in window.views():
            if view.id() in _reports:
                clear(view)
    _pending.clear()
