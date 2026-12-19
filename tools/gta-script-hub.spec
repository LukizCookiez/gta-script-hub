from pathlib import Path

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / 'app.py')],
    pathex=[str(root)],
    binaries=[],
    datas=[(str(root / 'web'), 'web'), (str(root / 'data'), 'data'), (str(root / 'assets' / 'autofish'), 'assets/autofish'), *[(str(path), 'scripts') for path in (root / 'scripts').glob('*.py')]],
    hiddenimports=['webview.platforms.edgechromium', 'webview.platforms.winforms', 'autofish.hub', 'autofish.engine', 'autofish.diagnostics'],
    hookspath=[],
    excludes=['tkinter', 'PyQt5', 'PyQt6', 'PySide6', 'pytest', 'playwright'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='gta-script-hub', debug=False,
          bootloader_ignore_signals=False, strip=False, upx=False, console=False,
          disable_windowed_traceback=False, runtime_tmpdir=None,
          icon=str(root / 'assets' / 'command-hub.ico'),
          version=str(root / 'tools' / 'version_info.txt'))
