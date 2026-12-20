"""Fetch one pinned executable, independent of Sublime's UI or project settings."""
import hashlib
import os
from pathlib import Path
import tempfile
from urllib.request import urlopen


def install(storage, platform, arch, release, fetch=urlopen):
    system = {"osx": "darwin"}.get(platform, platform)
    cpu = {"x64": "amd64"}.get(arch, arch)
    asset = "writerly-lsp-{}-{}".format(system, cpu)
    if system == "windows":
        asset += ".exe"
    expected = release["sha256"].get(asset)
    if not expected:
        raise ValueError("Unsupported Writerly server platform " + asset)
    directory = Path(storage) / release["version"]
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / asset

    def valid():
        return (not target.is_symlink() and target.is_file() and
                hashlib.sha256(target.read_bytes()).hexdigest() == expected)

    if not valid():
        url = "https://github.com/vistuleB/writerly-lsp/releases/download/{}/{}".format(
            release["version"], asset)
        with fetch(url, timeout=20) as response:
            data = response.read(32 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("Writerly server SHA-256 mismatch")
        with tempfile.NamedTemporaryFile(dir=str(directory), delete=False) as handle:
            temp = Path(handle.name)
            handle.write(data)
        try:
            temp.chmod(0o700)
            os.replace(str(temp), str(target))
        except OSError:
            if not valid():
                raise
        finally:
            if temp.exists():
                temp.unlink()
    if system != "windows":
        target.chmod(0o700)
    return str(target)
