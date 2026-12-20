from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from lib.download import install


class DownloadTest(TestCase):
    def test_verify_before_install_and_reuse_offline(self):
        with TemporaryDirectory() as storage:
            release = {"version": "v0.1.0", "sha256": {
                "writerly-lsp-darwin-arm64": sha256(b"server").hexdigest()}}
            def run(data):
                return Path(install(storage, "osx", "arm64", release,
                                    lambda url, timeout: BytesIO(data)))
            with self.assertRaises(ValueError):
                run(b"wrong")
            target = run(b"server")
            self.assertEqual(run(b"wrong"), target)
            target.write_bytes(b"broken")
            with self.assertRaises(ValueError):
                run(b"wrong")
            self.assertEqual(run(b"server").read_bytes(), b"server")
