"""Integration checks for use inside Sublime Text's plugin host."""
import sublime


def check():
    window = sublime.active_window()
    panel = "writerly_syntax_check_6b7e"
    if window.find_output_panel(panel):
        raise RuntimeError("Tests already running")
    view = window.create_output_panel(panel, unlisted=True)
    results = []
    try:
        syntax = sublime.find_syntax_for_file("sample.wly")
        if not syntax or syntax.scope != "source.writerly":
            raise ValueError(str(syntax))
        view.assign_syntax(syntax)

        def put(text):
            view.run_command("select_all")
            if text:
                view.run_command("insert", {"characters": text})
            else:
                view.run_command("right_delete")
            return view.substr(sublime.Region(0, view.size()))

        source = """|> Chapter
    title=Example
    !! disabled
    handle=first
    |> Child
        x=π
    psi = atan2(B, A)
    src=prose
    \\|> literal
    >>first αβ##<<value>>##next##<<
    $\\alpha + 2$ prose
    $$
    \\beta + 4
    $$
    text
    ```gleam
    |> literal
        ```
    !! raw
    ```
    !! outside
|> Last

    key=text
    $$
    unfinished
    |> Recovered
    \\>>inactive
    \\\\>>active"""
        view.settings().set("auto_indent", False)
        if put(source) != source:
            raise ValueError(view.substr(sublime.Region(0, view.size())))
        view.settings().set("auto_indent", True)
        yield 500
        for word, expected in [
            ("Chapter", "entity.name.tag"), ("title", "entity.other.attribute-name"),
            ("Example", "string.unquoted"), ("disabled", "comment.line"),
            ("handle", "entity.other.attribute-name"), ("Child", "entity.name.tag"),
            ("x=", "entity.other.attribute-name"), ("psi", "-entity.other.attribute-name"),
            ("src", "-entity.other.attribute-name"), ("\\|>", "constant.character.escape"),
            ("first α", "variable.other.reference"), ("αβ", "entity.name.function"),
            ("value", "string.unquoted.handle-value"), ("next", "entity.name.function"),
            ("alpha", "meta.math.inline"), ("prose\n    $$", "-meta.math.inline"),
            ("beta", "meta.math.block"), ("text\n", "-meta.math.block"),
            ("raw", "markup.raw.block"), ("outside", "comment.line"),
            ("Recovered", "entity.name.tag"),
            ("inactive", "-variable.other.reference"),
            (">active", "punctuation.definition.reference"),
            ("Last", "entity.name.tag"), ("key=", "-entity.other.attribute-name"),
        ]:
            point = source.index(word)
            scope = view.scope_name(point)
            if (expected.lstrip("-") in scope) == expected.startswith("-"):
                results.append((word, expected, scope))
        put("|> Chapter")
        view.run_command("insert", {"characters": "\n"})
        after = view.substr(sublime.Region(0, view.size()))
        if after != "|> Chapter\n    ":
            results.append(("indent", after))
        prefix = "    or at least Euclideanly. (If we depart from the "
        put(prefix + "Euclidean")
        view.sel().clear()
        view.sel().add(sublime.Region(len(prefix)))
        view.run_command("insert", {"characters": "\n"})
        after = view.substr(sublime.Region(0, view.size()))
        if after.split("\n")[-1] != "    Euclidean":
            results.append(("parenthesis indentation", after))
        put("a line")
        view.run_command("toggle_comment", {"block": False})
        after = view.substr(sublime.Region(0, view.size()))
        if after != "!! a line":
            results.append(("comment", after))
        view.run_command("toggle_comment", {"block": False})
        if view.substr(sublime.Region(0, view.size())) != "a line":
            results.append("uncomment")
        for spaces in range(1, 14):
            for suffix in ("abc", ""):
                put(" " * spaces + suffix)
                view.run_command("writerly_unindent")
                actual = view.substr(sublime.Region(0, view.size()))
                if actual != " " * ((spaces - 1) // 4 * 4) + suffix:
                    results.append(("unindent", spaces, suffix, actual))
        for spaces in range(14):
            for suffix in ("abc", ""):
                put(" " * spaces + suffix)
                view.run_command("writerly_indent")
                actual = view.substr(sublime.Region(0, view.size()))
                if actual != " " * ((spaces // 4 + 1) * 4) + suffix:
                    results.append(("indent", spaces, suffix, actual))
        view.settings().set("auto_indent", False)
        for text, selections, expected in [
            ("abc", [(0, 0)], "    abc"),
            ("abc", [(1, 1), (2, 2)], "    abc"),
            ("abc\n     def\nend", [(1, 13)], "    abc\n        def\nend"),
            ("abc\n", [(4, 4)], "abc\n    "),
        ]:
            put(text)
            view.sel().clear()
            view.sel().add_all([sublime.Region(a, b) for a, b in selections])
            view.run_command("writerly_indent")
            actual = view.substr(sublime.Region(0, view.size()))
            if actual != expected:
                results.append(("indent selection", text, actual))
            view.run_command("undo")
            if view.substr(sublime.Region(0, view.size())) != text:
                results.append(("indent undo", text))
        # Exercise the palette entries against a mixed diagnostic report.
        import json
        from Writerly import writerly_diagnostics as plugin
        commands = json.loads(sublime.load_resource("Packages/Writerly/Default.sublime-commands"))
        nav = {item["caption"].split(": ")[1]: item.get("args", {}) for item in commands
               if item["command"] == "writerly_goto_error"}
        assert set(nav) == {"Next Problem", "Previous Problem", "Next Error"}
        put("0w0e0w0e")
        issues = [plugin.diagnostics.Problem(n, n+1, "test") for n in (1, 3, 5, 7)]
        view.sel().clear()
        view.sel().add(sublime.Region(0))
        try:
            plugin._reports[view.id()] = (view.change_count(), issues, issues[1::2])
            for name, expected in [("Next Problem", 1), ("Previous Problem", 7),
                                   ("Next Problem", 1), ("Next Error", 3),
                                   ("Next Error", 7), ("Next Error", 3)]:
                view.run_command("writerly_goto_error", nav[name])
                view.hide_popup()
                if view.sel()[0].begin() != expected:
                    results.append((name, expected, view.sel()[0].begin()))
            plugin._reports[view.id()] = (view.change_count(), issues[::2], [])
            view.run_command("writerly_goto_error", nav["Next Error"])
            if view.sel()[0].begin() != 3:
                results.append(("Next Error moved on warnings only",))
        finally:
            plugin._reports.pop(view.id(), None)
        yield results
    finally:
        window.destroy_output_panel(panel)

def run():
    steps = check()

    def advance():
        result = next(steps)
        if isinstance(result, int):
            sublime.set_timeout(advance, result)
        else:
            steps.close()
            print("Writerly checks:", result or "passed")

    advance()
