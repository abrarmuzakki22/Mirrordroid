# scripts/rthook_dll.py
# PyInstaller runtime hook executed at bootstrap before any application imports.
# Registers av.libs and numpy.libs with the Windows DLL search path so PyAV's
# av._core extension and NumPy's _core extension load flawlessly in the frozen exe.

import os
import sys

if sys.platform == "win32":
    search_dirs = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        search_dirs.append(exe_dir)
        search_dirs.append(os.path.join(exe_dir, "_internal"))
    if hasattr(sys, "_MEIPASS"):
        search_dirs.append(sys._MEIPASS)

    for base in search_dirs:
        if not os.path.isdir(base):
            continue
        for p in [os.path.join(base, "PySide6", "plugins"), os.path.join(base, "plugins")]:
            if os.path.isdir(p) and "QT_PLUGIN_PATH" not in os.environ:
                os.environ["QT_PLUGIN_PATH"] = p
        for sub in ["av.libs", "numpy.libs", "shiboken6", "PySide6", ""]:
            d = os.path.join(base, sub) if sub else base
            if os.path.isdir(d):
                try:
                    os.add_dll_directory(d)
                except Exception:
                    pass
                if d not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
