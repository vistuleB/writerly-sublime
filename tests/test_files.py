import os
from pathlib import Path
import tempfile
import unittest

from lib import files as f
from lib.handles import Index


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = self.write('one/__parent.wly', 'x##<<\nsrc=images/a.svg\n(images/b.svg)')
        self.b = self.write('one/sub/content.wly', '\ufeffπ\r\n>>x\r\n!! images/a.svg  \r\n')
        self.other = self.write('two/doc.wly', '>>x\nimages/a.svg')
        self.image = self.write('one/images/a.svg', 'A')
        self.second = self.write('one/images/b.svg', 'B')
        self.write('two/images/a.svg', 'Other')
        self.write('one/new/keep', '')
        self.write('one/#draft.wly', '>>x')
        self.refresh()

    def write(self, name, text):
        p = self.root / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_bytes(text.encode())
        return str(p)

    def refresh(self):
        self.index = Index()
        self.index.update((str(self.root),), {self.a: (1, Path(self.a).read_text())})
        self.cat = f.Catalog(self.index)

    def apply(self, plan):
        f.commit(*plan, {}, None, None)

    def test_token_and_resolution(self):
        self.assertEqual(f.token("    src=images/a.svg", 20)[0], "images/a.svg")
        self.assertEqual(self.cat.resolve(self.a, "images/a.svg"), self.image)
        self.assertEqual(self.cat.destination(self.a, "./one/new"), str(self.root / 'one/new'))
        self.write('one/also/images/a.svg', '')
        self.refresh()
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            self.cat.resolve(self.a, 'images/a.svg')

    def test_move(self):
        self.apply(f.file_plan(self.cat, {}, self.a, ['images/a.svg', 'images/b.svg'], 'new', True))
        self.assertEqual((self.root / 'one/new/a.svg').read_text(), 'A')
        self.assertEqual((self.root / 'one/new/b.svg').read_text(), 'B')
        self.assertIn('(new/b.svg)', Path(self.a).read_text())
        self.assertTrue(Path(self.b).read_bytes().endswith(b'!! new/a.svg  \r\n'))
        self.assertIn('images/a.svg', Path(self.other).read_text())
        self.assertFalse(Path(self.image).exists())

    def test_rename(self):
        self.apply(f.file_plan(self.cat, {}, self.a, ['images/a.svg'], 'z.svg', False))
        self.assertEqual((self.root / 'one/images/z.svg').read_text(), 'A')
        self.assertIn('images/z.svg', Path(self.a).read_text())

    def test_conflict(self):
        plan = f.file_plan(self.cat, {}, self.a, ['images/a.svg', 'images/b.svg'], 'new', True)
        self.write('one/new/b.svg', 'keep')
        with self.assertRaises(FileExistsError):
            self.apply(plan)
        self.assertEqual(Path(self.image).read_text(), 'A')
        self.assertFalse((self.root / 'one/new/a.svg').exists())
        self.assertIn('images/a.svg', Path(self.a).read_text())

    def test_rollback(self):
        buffers = {self.b: Path(self.b).read_text()}
        plan = f.file_plan(self.cat, buffers, self.a, ['images/a.svg'], 'z.svg', False)
        def fail(*args):
            raise ValueError('blocked')
        with self.assertRaisesRegex(ValueError, 'blocked'):
            f.commit(*plan, buffers, fail, None)
        self.assertTrue(Path(self.image).exists())
        self.assertIn('images/a.svg', Path(self.a).read_text())
        self.assertFalse((self.root / 'one/images/z.svg').exists())

    def test_template(self):
        template = self.write("tpl/star.svg", "template")
        self.refresh()
        target, choices = self.cat.templates(self.a, "new/star.svg", "./tpl",
                                             "images/b.svg\nnew/star.svg", 13)
        self.assertEqual(choices, ((template, "Template"), (self.second, "Previous")))
        f.create(template, target)
        with self.assertRaises(FileExistsError):
            f.create(template, target)
        self.assertEqual(Path(target).read_text(), "template")

    def test_handle(self):
        self.apply(f.handle_plan(self.index, {}, self.a, 'x', 'π'))
        self.assertTrue(Path(self.b).read_bytes().startswith('\ufeffπ\r\n>>π\r\n'.encode()))
        self.assertIn('>>x', Path(self.other).read_text())

    def test_tree(self):
        rows = f.tree(self.index, self.a, False)
        self.assertEqual([r.path for r in rows], [self.a, self.b])
        self.assertEqual(f.step(rows, 0, "child"), 1)
        self.assertEqual(f.step(rows, 1, "parent"), 0)
        self.assertEqual(len(f.tree(self.index, self.a, True)), 3)

    def test_ambiguous_handle_completion(self):
        self.write("one/duplicate.wly", "x##<<")
        self.refresh()
        self.assertNotIn("x", self.cat.visible(self.a))

    def test_completions(self):
        self.assertEqual(f.completion_context('x >>ab'), ('handle', 'ab'))
        self.assertEqual(f.completion_context('    src=images/'), ('path', 'images/'))
        self.assertEqual(f.completion_context('![hi](a'), ('path', 'a'))
        self.assertEqual(self.cat.visible(self.a), ['x'])
        self.assertIn(('images/a.svg','images'), f.completions(self.cat, self.a, "images/a"))

    def test_separate_standalone_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp, "other.wly")
            other.write_text("images/a.svg")
            Path(tmp, "stray.svg").write_text("")
            self.index.update((str(self.root),),
                              {self.a: (1, Path(self.a).read_text()), str(other): (2, "images/a.svg")})
            cat = f.Catalog(self.index)
            self.assertFalse(cat.resolve(str(other), "images/a.svg"))
            self.assertFalse(f.completions(cat, self.a, "stray"))
            self.assertEqual(f.completions(cat, str(other), "stray"), [("stray.svg", "")])
            self.assertNotIn(str(other), f.file_plan(cat, {}, self.a, ["images/a.svg"], "z.svg", False)[1])

    def test_completion_contexts(self):
        for prefix in ("|>", "    |> ", "  |>\t"):
            self.assertEqual(f.completion_context(prefix), ("tag", ""))
        self.assertEqual(f.completion_context("    |> Sec"), ("tag", "Sec"))
        self.assertEqual(f.completion_context("    original=images/a"), ("path", "images/a"))
        for prefix in (r"\|> ", r"    \|> ", "prose |> ", "!! |> ", "!! >>",
                       r"\>>", "plain words", "|> bad name", "    title=Text"):
            self.assertIsNone(f.completion_context(prefix), prefix)

    def test_tag_catalog(self):
        self.write("one/other.wly", "|> Image\n    |> Child\n|> Image\n!! |> Muted\n"
                   "\\|> Literal\ntext |> Mid\n|> Bad Tag\n" + chr(96)*3 + "\n|> Code\n" + chr(96)*3)
        self.write("one/#draft.wly", "|> Draft")
        self.write("two/doc.wly", "|> Unrelated")
        self.refresh()
        self.assertEqual(self.cat.tag_names(self.a), ["Child", "Image"])
        self.index.update((str(self.root),), {self.a: (2, "|> Example")})
        self.assertEqual(f.Catalog(self.index).tag_names(self.a), ["Child", "Example", "Image"])
