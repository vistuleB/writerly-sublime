# Writerly for Sublime Text 4

Write and navigate [Writerly](https://github.com/vistuleB/writerly) documents in Sublime Text 4. Follow handles across files, preview illustrations, rename references, and check a document's structure as you type.

## Installation

Download **[Writerly.sublime-package](https://github.com/vistuleB/writerly-sublime/releases/latest/download/Writerly.sublime-package)**. In Sublime Text, choose **Preferences → Browse Packages**, go up one directory, and put the file in **Installed Packages**. Use only one installation at a time. If you use a source checkout instead, name its folder `Writerly` under **Packages**.

Writerly works out of the box with its built-in Python validator. For shared
language-server support, install **LSP** (2.16 or newer) via Package Control
and restart Sublime. The first time a Writerly file opens, the client downloads
the matching [Writerly server](https://github.com/vistuleB/writerly-lsp/releases/tag/v0.1.0)
from GitHub and verifies its SHA-256 before launch. It checks the local cache
on subsequent starts. Your source files stay on your machine.

## Try it

Open your project folder and save the following as `triangles.wly`.

```writerly
|> Section
    handle=hypotenuse

    The hypotenuse is the side opposite the right angle.

|> Section

    First identify the >>hypotenuse.
```

Put the caret on `>>hypotenuse` and run **Writerly: Go to Handle** in the Command Palette. Run it again on the definition to return to the usage. Try **Writerly: Rename Symbol** to change both occurrences.

## Commands and key bindings

Search for **Writerly** in the Command Palette. **Writerly: Settings** and **Writerly: Key Bindings** open side-by-side editors. Both are also available under **Preferences → Package Settings → Writerly**.

**Editor shortcuts are opt-in.** Copy the example entries you want from the left pane into the array on the right, remove the leading `//` and separate entries with commas. Only the document tree panel has active bindings by default.

| Action | Suggested keys | Sublime command | Arguments |
| --- | --- | --- | --- |
| Go to definition or usages | F12 | `writerly_goto_handle` | `{"usages": false}` |
| Find usages | Shift+F12 | `writerly_goto_handle` | `{"usages": true}` |
| Rename symbol | F2 | `writerly_file` | `{"action": "symbol"}` |
| Open referenced file externally | Cmd+Shift+O | `writerly_file` | `{"action": "default"}` |
| Next Problem | F8 | `writerly_goto_error` | — |
| Previous Problem | Shift+F8 | `writerly_goto_error` | `{"backward": true}` |
| Next Error | — | `writerly_goto_error` | `{"errors_only": true}` |
| Indent or unindent lines | Tab or Shift+Tab | `writerly_indent` or `writerly_unindent` | — |
| Inspect or toggle the tree | — | `writerly_document_tree` | `{"toggle": false}` or `{"toggle": true}` |
| Refresh index | — | `writerly_refresh_index` | — |
| Restart extension | — | `writerly_restart` | — |

Other `writerly_file` actions are `text`, `image`, `current`, `rename`, `move` and `create`. For example, to bind the template picker to Ctrl+Alt+N, add this object to your user keymap.

```json
{
    "keys": ["ctrl+alt+n"],
    "command": "writerly_file",
    "args": {"action": "create"},
    "context": [{"key": "selector", "operand": "source.writerly"}]
}
```

## Writing and indentation

Open a `.wly` file or choose **Set Syntax → Writerly**. The package uses the
active color scheme. It supports four-space indentation after tags, line
comments with `!!`, and preservation of trailing spaces. **Tab** and **Shift+Tab**
move the indentation of each selected line to the next or previous multiple
of four spaces from anywhere on the line. Tab still accepts a visible
completion or advances to the next snippet field.

The native syntax highlights nested tags, initial attributes, comments, code
fences, structural escapes, and handle definitions and references. It embeds
Sublime's LaTeX math syntax for same-line dollar pairs and display equations
delimited by lines containing `$$`. This is a highlighting convention for
math documents. Writerly itself treats these as text.

## Autocomplete

At the start of a line, after optional indentation, `|>` suggests tag names
used in the current Writerly document tree. Escaped and inline markers stay
quiet. Use `>>` for handles and path attributes such as `src=` or `original=`
for files. Markdown link targets also offer paths. Ordinary prose has no
automatic word suggestions.

## Diagnostics

Open a Writerly buffer and pause typing for 180 ms. Red underlines and gutter
markers identify errors. Hover for details. **Writerly: Next Problem** (F8)
and **Writerly: Previous Problem** (Shift+F8) visit errors and warnings in
document order. **Writerly: Next Error** skips warnings. All three commands
wrap around within the current file. The suggested F8 bindings are opt-in.

To disable checks,
set `writerly_diagnostics` to `false` in your user settings for Writerly.

A background worker checks the current buffer. Source installations with the optional Tree-sitter helper pass a snapshot to the local parser over stdin.
It parses a fresh snapshot after edits. Moving the caret does not schedule a
parse. The plugin rejects stale results. Malformed input and systems without
the helper use a line-based validator for recovery.

### Handles and files

In a saved Writerly file, press **F12** on `>>name` to visit the definition.
Press **F12** on a definition or **Shift+F12** on either end to visit usages.
Multiple matches open a picker. Commented references remain navigable and
do not count as active uses. The command palette also offers **Writerly: Go
to Handle** and **Writerly: Go to Handle Usage**.

A second worker indexes the project folder containing each open document.
Without a project, it looks for a Git root or an ancestor with
`__parent.wly`, falling back to the file's directory. Hidden directories,
node_modules and common build directories are skipped. Each topmost folder
containing a Writerly file defines a separate document tree. Definitions
inside a path component starting with `#` are private to that branch.

Unsaved edits in named buffers override disk contents in the same window.
The index updates after edits and checks disk changes on activation, save,
close and navigation. Use **Writerly: Refresh Index** after external changes.
Warnings have separate markers and participate in F8 navigation. Disable
them individually with `writerly_unused_handle_warnings` and
`writerly_missing_file_warnings` in the Writerly syntax settings.

### Diagnostic coverage

| Check | Sublime behavior |
| --- | --- |
| d1–d3 | Excess indentation, nonmultiples of four and insufficient indentation in code |
| d4 | Annotated closing fence at the opening indentation |
| d5–d6 | Unclosed fence at the opener and end of file, combined for a lone opener |
| d7–d8 | Empty and invalid tag names |
| d9 | Leading space in fence info and invalid annotation keys. Gleam allows spaces in values |
| d10 | Tabs in structural indentation |
| d11 | More than 100 leading spaces or tabs in attribute values, including fence annotations. Also checks space counts after attribute comments |
| Local handles | Invalid names in `handle=` attributes |
| Cross-file handles | Missing, inaccessible, ambiguous and duplicate handles plus unused warnings |
| Assets | Missing local files and references matching only a more distant book |

## File commands

Search the Command Palette for **Writerly**. In a saved Writerly document,
place the caret on a path. **Cmd+Shift+O** opens it with the system default.
The palette also opens the reference in Sublime or as an image, and can open
the current file externally. Hover over a unique path for open and reveal links.
On macOS image previews use sips for raster files and Inkscape for SVG.

**F2** renames a handle, renames a referenced file on its filename, or moves
the file on its directory portion. The Move command accepts multiple carets
on files from the same folder. Use an existing destination folder. Bare paths
match workspace suffixes. A leading `./` names a path from the project root.
Ties at the nearest distance stop the operation.

File operations move files on disk and rewrite matching Writerly references.
Handle renames, file renames and moves automatically save updated references
in previously saved documents. Documents with unsaved edits and scratch
buffers stay unsaved. Closed documents are updated on disk. Undo in one document
does not reverse filesystem operations. Moves require hard-link support on
the same filesystem. Existing destinations are never overwritten.

For **Create File From Template**, put the caret on the missing path. Optionally set
`writerly_template_files_directory` in the syntax or project settings. An
existing `./img-templates` folder is detected automatically. The picker includes
templates of the same extension, nearby references and a similar filename in
the destination directory.

**Inspect Document Tree** opens a panel in assembly order. Use Up/Down to
preview, Left/Right for parent/child, Option+arrows for siblings, Cmd+Up/Down
for first/last, and Tab to include or hide commented files. Return focuses a
file and Shift+Return also closes the panel. **Toggle Document Tree** hides
or shows it.

## Development

For an optional native parser, generate the C sources in a local checkout of
`tree-sitter-writerly` and run `sh tools/build.sh /path/to/tree-sitter-writerly`
from this repository. The build uses npm and a C compiler, verifies a pinned
runtime archive and creates an untracked executable in `bin/`. The public
package does not include that executable or require the grammar repository.

## Testing

Run `python3 -m unittest discover -s tests`. The native parser test is skipped if the helper is absent.

Open `tests/syntax_test_writerly.wly` and run Sublime's Syntax Tests build
system. To run the editing and highlighting checks in an unlisted panel,
paste this in the Sublime console:

```python
import runpy, os; runpy.run_path(os.path.join(sublime.packages_path(), "Writerly", "tests", "check.py"))["run"]()
```

## Shared syntax cases

Check out the Gleam `writerly` repository alongside this repository and run

```sh
python3 ../writerly/conformance/run.py tests/conformance.sha256 python3 -B tests/conformance.py
```

This checks the Python fallback and also exercises the native helper when
built. See `../writerly/conformance/README.md` for the corpus format and pin.

## Language server

With LSP installed the server handles diagnostics, handle completion, navigation
and rename. File operations, missing-file warnings, tag and path completion and
document trees remain local. Set `"enabled": false` in the Writerly settings
and restart Sublime to use the built-in providers. An existing manual
`writerly-lsp` client configuration takes precedence over automatic installation.

The initial release supports macOS and Linux on Intel/AMD x86-64 and ARM64,
and Windows on x86-64. If no server session is available, the built-in
providers remain active.

Server-assisted handle renames follow the LSP package's `refactoring_auto_save`
policy. Its default is `never`, so review and save modified buffers after a rename.
The built-in saved/unsaved behavior described above applies in native mode.

To check the live integration on macOS with this source checkout, run the
following in Sublime's console. It opens a temporary project and checks the
server session and native fallback without changing global client settings.

```python
import runpy, os; runpy.run_path(os.path.join(sublime.packages_path(), "Writerly", "tests", "check_lsp.py"))["run"]()
```
