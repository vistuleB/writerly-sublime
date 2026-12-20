"""Optional LSP 2.16+ bridge. Standalone Writerly has no required packages."""
import json
import sublime

try:
    from LSP.plugin import LspPlugin, PluginStartError
except ImportError:
    LspPlugin = None

from .lib.download import install

_registered = False
if LspPlugin:
    class WriterlyServer(LspPlugin):
        @classmethod
        def on_pre_start_async(cls, context):
            try:
                release = json.loads(sublime.load_resource("Packages/Writerly/server-release.json"))
                binary = install(cls.plugin_storage_path, sublime.platform(), sublime.arch(), release)
                context.configuration.command = [binary]
            except Exception as exc:
                raise PluginStartError("Writerly will use built-in features. " + str(exc)) from exc


def plugin_loaded():
    global _registered
    if LspPlugin:
        clients = sublime.load_settings("LSP.sublime-settings").get("clients", {})
        if not clients.get("writerly-lsp", {}).get("enabled"):
            WriterlyServer.register()
            _registered = True


def plugin_unloaded():
    if _registered:
        WriterlyServer.unregister()
