# PyInstaller recipe: bundles Python, Plant Monitor and everything it needs into dist/PlantMonitor/.
#   pyinstaller --noconfirm packaging/windows/plantmon.spec
# Produces two programs that share one folder:
#   PlantMonitor.exe  the control panel window (what the Start menu shortcut opens)
#   plantmon.exe      the web server / command-line tool the window runs in the background
# The Inno Setup script (installer.iss) then packs the folder into PlantMonitor-Setup-<version>.exe.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent.parent  # the project folder
ICON = str(ROOT / "packaging" / "windows" / "plantmon.ico")

datas = [
    (str(ROOT / "plantmon" / "web"), "plantmon/web"),   # the web pages
    (str(ROOT / "config" / "demo-plant.yaml"), "config"),  # used by the control panel's New... button
    (str(ROOT / "config" / "plant.example.yaml"), "config"),
    (str(ROOT / "docs"), "docs"),
    (str(ROOT / "README.md"), "."),
]
datas += collect_data_files("tzdata")  # time zones: Windows has no built-in zoneinfo database

hidden = collect_submodules("uvicorn") + collect_submodules("pycomm3") + collect_submodules("plantmon")


def analysis(script):
    return Analysis([str(ROOT / "packaging" / "windows" / script)], pathex=[str(ROOT)], datas=datas,
                    hiddenimports=hidden, excludes=["pytest"], noarchive=False)


gui = analysis("gui_entry.py")
cli = analysis("cli_entry.py")

gui_exe = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name="PlantMonitor", icon=ICON,
              console=False, upx=False)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="plantmon", icon=ICON,
              console=True, upx=False)

COLLECT(gui_exe, gui.binaries, gui.datas, cli_exe, cli.binaries, cli.datas, name="PlantMonitor", upx=False)
