"""Run from the Sublime console using runpy.run_path(...)['run']()."""
import sublime, traceback, sys
from pathlib import Path

def run(done=print):
    import tempfile, subprocess
    temp = tempfile.TemporaryDirectory(prefix='writerly-trial-')
    root = Path(temp.name)
    a = root / 'target.wly'
    b = root / 'source.wly'
    a.write_text('|> Section\n    handle=distance')
    b.write_text('See >>distance.\n>>unknown\n>>\n|> Image\n    src=missing-pic.svg')
    subprocess.Popen(['/Applications/Sublime Text.app/Contents/SharedSupport/bin/subl', '-n', str(root), str(b)])

    def check():
        for _ in range(80):
            v = next((v for w in sublime.windows() for v in w.views() if v.file_name() == str(b)), None)
            if v and v.settings().get('lsp_active'):
                break
            yield 150
        if not (v and v.settings().get('lsp_active')):
            raise AssertionError('no LSP')
        w = v.window()
        yield 1600
        buffer = sys.modules['Writerly.lib.server'].buffer(v)
        if not buffer:
            raise AssertionError('missing session')
        Request = sys.modules['LSP.plugin.core.protocol'].Request
        results = {}
        for method in ('completion', 'definition', 'references', 'rename'):
            pos = {'line': 2, 'character': 2} if method == 'completion' else {'line': 0, 'character': 7}
            p = dict(textDocument=dict(uri=b.as_uri()), position=pos)
            if method == 'references':
                p['context'] = {'includeDeclaration': False}
            if method == 'rename':
                p['newName'] = 'length'
            buffer.session.send_request(Request('textDocument/' + method, p, v), lambda r, k=method: results.update({k: r}), lambda e: results.update(error=str(e)))
        for _ in range(30):
            if len(results) >= 4:
                break
            yield 100
        notes = [item['message'] for (item, _) in buffer.diagnostics]
        native = [i.message for i in sys.modules['Writerly.writerly_diagnostics']._reports[v.id()][1]]
        report = str((notes, native, results))
        if not notes == ['Undefined handle: unknown']:
            raise AssertionError(report)
        if not (len(native) == 1 and 'missing-pic.svg' in native[0]):
            raise AssertionError(report)
        if not (len(results['completion']) == 1 and results['completion'][0]['label'] == 'distance'):
            raise AssertionError(report)
        if not results['definition']['uri'] == a.as_uri():
            raise AssertionError(report)
        if not len(results['references']) == 1:
            raise AssertionError(report)
        if not sorted(map(len, results['rename']['changes'].values())) == [1, 1]:
            raise AssertionError(report)
        v.run_command('writerly_goto_error', {'errors_only': True})
        yield 100
        if not v.substr(v.sel()[0]) == 'unknown':
            raise AssertionError(str(v.sel()[0]))
        v.sel().clear()
        v.sel().add(sublime.Region(8))
        v.run_command('writerly_goto_handle')
        yield 1000
        if not w.active_view().file_name() == str(a):
            raise AssertionError(str(w.active_view().file_name()))
        state = sys.modules['Writerly.writerly_diagnostics']._windows[w.id()]
        if not state.index.assets_only:
            raise AssertionError('native handle indexing still enabled')
        w.focus_view(v)
        yield 200
        data = w.project_data() or {}
        data.setdefault('settings', {})['LSP'] = {buffer.session.config.name: {'enabled': False}}
        w.set_project_data(data)
        sys.modules['LSP.plugin.core.registry'].windows.lookup(w).get_config_manager().update()
        yield 2200
        native2 = [i.message for i in sys.modules['Writerly.writerly_diagnostics']._reports[v.id()][1]]
        if not (not sys.modules['Writerly.lib.server'].buffer(v) and len(native2) == 2):
            raise AssertionError((native2, v.settings().get('lsp_active')))
        yield ('PASS ' + str((native2, notes, native)))
    steps = check()

    def step():
        try:
            delay = next(steps)
            if isinstance(delay, int):
                sublime.set_timeout(step, delay)
                return
            msg = delay
        except Exception:
            msg = traceback.format_exc()
        for w in sublime.windows():
            if w.folders() == [str(root)] and all((v.file_name() in [str(a), str(b)] and (not v.is_dirty()) for v in w.views())):
                w.run_command('close_window')
        temp.cleanup()
        done(msg)
    sublime.set_timeout(step, 500)
