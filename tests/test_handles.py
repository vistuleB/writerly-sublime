import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from lib.handles import Index, sites


class HandleTests(unittest.TestCase):
    def test_fence_metadata_and_code_are_not_references(self):
        found = list(sites("sample.wly", "```Python 3.14&title=>>one\n>>two\n```\n>>three"))
        self.assertEqual([s.name for s in found], ["three"])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.index = Index()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)
        return str(path)

    def update(self, buffers, refresh=False):
        return self.index.update((str(self.root),), buffers, refresh)

    def test_assets_only(self):
        index = Index(assets_only=True)
        text = "|> Image\n    handle=x\n    src=missing.svg\n    >>y x##<<"
        path = self.write("image.wly", text)
        report = index.update((str(self.root),), {path: (1, text)})[path]
        self.assertEqual(index.files[path][2], {"Image"})
        self.assertFalse(index.symbols or report.errors or report.links or report.unused)
        self.assertEqual(len(report.missing), 1)

    def test_tokens(self):
        text = ("🙂 ##名#abc##<<value>>##two##<< >>á. \\>>skip \\\\>>yes\n"
                "!! >>inactive\n|> Section\n    !! handle=hidden\n    handle=foo <<value>>\n"
                "    title=>>bar\n\n    handle=text\n"
                "    ```\n    x##<< >>not_a_link\n    ```")
        hits = list(sites("test", text))
        self.assertEqual([(s.kind, s.name) for s in hits], [
            ("def", "名"), ("def", "two"), ("use", "á"), ("use", "yes"),
            ("comment", "inactive"), ("def", "foo"), ("use", "bar"), ("def", "x")])
        for s in hits:
            self.assertEqual(text[s.start:s.end].lstrip(">"), s.name)

    def test_scopes(self):
        main = self.write("a/book.wly", ">>x >>y >>z")
        self.write("a/sub/part.wly", "x##<<")
        local = self.write("a/#old/draft.wly", "x##<< y##<< >>x")
        self.write("b/other.wly", "x##<< z##<<")
        reports = self.update({p: (0, Path(p).read_text()) for p in (main, local)})
        self.assertEqual([p.message for p in reports[main].errors],
                         ["Inaccessible handle: y", "Undefined handle: z"])
        self.assertEqual(reports[local].links[-1][1][0].path, local)
        self.assertFalse(reports[local].errors)

    def test_edit_close_refresh(self):
        a = self.write("a.wly", ">>name")
        b = self.write("b.wly", "name##<<")
        buf = {a: (1, ">>name")}
        self.assertEqual(self.update(buf)[a].links[0][1][0].path, b)
        reports = self.update(dict(buf, **{b: (1, "new##<< !!\n!! >>new")}))
        self.assertEqual(len(reports[b].unused), 1)
        self.assertEqual(len(reports[a].errors), 1)
        reports = self.update(dict(buf, **{b: (2, "name##<< name##<<")}))
        self.assertEqual(len(reports[b].errors), 2)
        self.assertEqual(len(reports[a].links[0][1]), 2)
        self.assertIn("Ambiguous", reports[a].errors[0].message)
        self.assertFalse(self.update(buf)[a].errors)
        Path(b).unlink()
        self.assertEqual(len(self.update(buf, True)[a].errors), 1)

    def test_files(self):
        text = ("|> Image\n    src=images/a.svg\n    original=../other.svg\n"
                "    icon=https://example.org/a\n    !! src=unknown\n    cover=#foo\n"
                "    logo=gone.png\n    data-src=images/missing.svg")
        path = self.write("content/a.wly", text)
        self.write("public/images/a.svg", "")
        self.write("other.svg", "")
        buf = {path: (0, text)}
        self.assertEqual([text[p.start:p.end] for p in self.update(buf)[path].missing],
                         ["gone.png", "images/missing.svg"])
        self.write("public/images/missing.svg", "")
        self.assertEqual(len(self.update(buf, True)[path].missing), 1)

    def test_root_relative_assets(self):
        path = self.write("book/chapter/a.wly", "")
        self.write("images/one.svg", "")
        self.write("book/chapter/images/two.svg", "")
        text = "|> Image\n    src=./images/one.svg\n    original=./images/two.svg"
        warnings = self.update({path: (1, text)})[path].missing
        self.assertEqual([text[p.start:p.end] for p in warnings], ["./images/two.svg"])

    def test_other_book_asset(self):
        path = self.write("first/book.wly", "")
        self.write("first/images/x.svg", "")
        self.write("second/book.wly", "")
        self.write("second/images/y.svg", "")
        report = self.update({path: (1, "|> Image\n    src=images/y.svg")})[path]
        self.assertIn("Missing from", report.missing[0].message)
