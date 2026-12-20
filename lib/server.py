"""Optional bridge to the Sublime LSP package. Keep standalone installs working."""
import sys


def buffer(view):
    if not view.file_name() or not view.settings().get("lsp_active"):
        return None
    registry = sys.modules.get("LSP.plugin.core.registry")
    if registry:
        listener = registry.windows.listener_for_view(view)
        if listener:
            for item in listener.session_buffers_async():
                if item.session.config.name in ("writerly-lsp", "Writerly"):
                    return item
    return None
