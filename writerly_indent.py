import sublime
import sublime_plugin


def indent_lines(view, edit, backward):
    if view.is_read_only() or not view.syntax() or view.syntax().scope != "source.writerly":
        return

    # Process each touched line once, even with several carets on it.
    starts = {line.begin() for region in view.sel() for line in view.lines(region)}
    for start in sorted(starts, reverse=True):
        text = view.substr(view.line(start))
        prefix = text[:len(text) - len(text.lstrip(" \t"))]
        # A tab ends at a four-column stop. Only spaces after the
        # final tab contribute to a partial indentation level.
        spaces = len(prefix) - len(prefix.rstrip(" "))
        end = start + len(prefix)
        if not backward:
            view.insert(edit, end - spaces, " " * (4 - spaces % 4))
        elif prefix:
            remove = (spaces % 4 or 4) if spaces else 1
            view.erase(edit, sublime.Region(end - remove, end))


class WriterlyIndentCommand(sublime_plugin.TextCommand):
    def is_enabled(self):
        return self.view.match_selector(0, "source.writerly") and not self.view.is_read_only()

    def run(self, edit):
        indent_lines(self.view, edit, backward=False)


class WriterlyUnindentCommand(sublime_plugin.TextCommand):
    def is_enabled(self):
        return self.view.match_selector(0, "source.writerly") and not self.view.is_read_only()

    def run(self, edit):
        indent_lines(self.view, edit, backward=True)
