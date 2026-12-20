import unittest

import os
from lib.diagnostics import PARSER, parse, validate


class WriterlyTests(unittest.TestCase):
    def check(self, text, *expected):
        nodes = parse(text)
        errors = validate(text, nodes)
        self.assertEqual(errors, validate(text, None))
        self.assertEqual(len(errors), len(expected), errors)
        for p, (source, hint) in zip(errors, expected):
            self.assertEqual(text[p.start:p.end], source)
            self.assertIn(hint, p.message)

    def test_indentation(self):
        self.check("    text", ("    ", "too large"))
        self.check("|> T\n  bad", ("  ", "multiple"))
        self.check("|> T\n    \ttext", ("\t", "Tabs"))
        self.check("|> T\n    \n    !! fine\n    body")
        self.check("|> T\n    x=y\n        child", ("        ", "too large"))

    def test_tags(self):
        self.check("π🙂\n|> ", ("|>", "Empty"))
        self.check("|> 1bad", ("1bad", "Invalid"))
        self.check("|> bad name", ("bad name", "Invalid"))
        self.check("|> :a-b.c\n    \\|> bad name\n    !! |> 42")

    def test_code(self):
        self.check("``` python\n```", (" python", "begin with a space"))
        self.check("```\nπ🙂", ("```", "Unclosed"), ("π🙂", "closing"))
        self.check("```js\n```bad\n```", ("bad", "annotation"))
        self.check("|> T\n    ```\nless\n    ```", ("less", "too low"))
        self.check("```gleam", ("```", "Unclosed"))
        self.check("```c&title=two words\n  ```\n|> broken tag\n\\```\n```")
        self.check("```c&1bad=abc\n```", ("&1bad", "Invalid"))

    def test_attributes(self):
        pad = " " * 101
        self.check("|> T\n    key=" + pad + "x", (pad, "100"))
        self.check("|> T\n    key=" + " " * 100 + "x")
        self.check("|> T\n\n    key=" + pad + "x")
        self.check("|> T\n    psi = atan2(B, A)\n    key=" + pad + "x")
        self.check("|> T\n    !!" + pad + "x", (pad, "100"))
        self.check("|> T\n    handle=bad!name", ("bad!name", "Invalid"))
        self.check("|> T\n    handle=élève^2 <<a>>\n    a=b\n    a=c")

    @unittest.skipUnless(os.path.isfile(PARSER), "optional native parser")
    def test_tree_sitter(self):
        self.assertEqual(parse("|> T\n    a=b\n\n    a=b"), {1: "attribute"})
        self.assertIsNone(parse("  wrong"))


if __name__ == "__main__":
    unittest.main()
