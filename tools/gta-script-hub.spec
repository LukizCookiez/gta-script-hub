from pathlib import Path

root = Path(SPECPATH).parent

DATA_FILES = ("config.json", "autofish-config.json", "scripts.json")
WEB_FILES = (
    "index.html",
    "styles.css",
    "app.js",
    "lucide.min.js",
    "command-hub.svg",
    "LUCIDE-LICENSE.txt",
)
SCRIPT_FILES = ("auto_fish.py", "auto_mine.py", "standalone_template.py")
AUTOMINE_ASSETS = (
    "close.png",
    "prompt_mine.png",
    "prompt_smelt.png",
    "radar.png",
    "rock.png",
    "scanner.png",
    "smelter.png",
    "success.png",
)
AUTOFISH_ASSETS = (
    "bait_cacing.png",
    "bar_memancing.png",
    "bar_menggigit.png",
    "inv_gunakan.png",
    "inv_title.png",
    "key_alt.png",
    "key_n.png",
    "key_y.png",
)

datas = [
    *[(str(root / "web" / name), "web") for name in WEB_FILES],
    *[(str(root / "data" / name), "data") for name in DATA_FILES],
    *[(str(root / "assets" / "automine" / name), "assets/automine") for name in AUTOMINE_ASSETS],
    *[
        (str(root / "assets" / "autofish" / name), "assets/autofish")
        for name in AUTOFISH_ASSETS
    ],
    *[(str(root / "scripts" / name), "scripts") for name in SCRIPT_FILES],
]

a = Analysis(
    [str(root / "app.py")],
    pathex=[str(root)],
    binaries=[],
    datas=datas,
    hiddenimports=["webview.platforms.edgechromium", "webview.platforms.winforms", "autofish.hub", "autofish.engine", "autofish.diagnostics", "automine.hub"],
    hookspath=[],
    excludes=["tkinter", "PyQt5", "PyQt6", "PySide6", "pytest", "playwright", "PIL"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="gta-script-hub", debug=False,
          bootloader_ignore_signals=False, strip=False, upx=False, console=False,
          disable_windowed_traceback=False, runtime_tmpdir=None,
          icon=str(root / "assets" / "command-hub.ico"),
          version=str(root / "tools" / "version_info.txt"))
