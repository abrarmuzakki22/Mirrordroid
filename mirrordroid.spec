# -*- mode: python ; coding: utf-8 -*-
# mirrordroid.spec
# Optimized PyInstaller specification for MirrorDroid.
# Lightweight, ultra-fast build with stripped bloat and guaranteed DLL resolution for PyAV.

import glob
import os
import sys

os.environ['OPENBLAS_NUM_THREADS'] = '1'
os.environ['MKL_NUM_THREADS'] = '1'
os.environ['OMP_NUM_THREADS'] = '1'

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

project_root = os.path.abspath(SPECPATH)

# Essential hidden imports for GUI, PyAV video decoder, and audio streaming
hidden_imports = [
    'PySide6.QtCore',
    'PySide6.QtGui',
    'PySide6.QtWidgets',
    'PySide6.QtMultimedia',
    'PySide6.QtMultimediaWidgets',
    'PySide6.QtNetwork',
    'av',
    'av._core',
    'av.codec',
    'av.codec.context',
    'av.video',
    'av.video.frame',
    'numpy',
    'qrcode',
    'PIL',
]
hidden_imports += collect_submodules('client')

# Data files to bundle: the server JAR plus only the adb runtime we use.
# The Android SDK build jars in tools/ (android-34.jar, r8.jar) are build-time
# only and must never ship inside the packaged app.
datas = []
for candidate_jar in [
    os.path.join(project_root, 'mirrordroid-server.jar'),
    os.path.join(project_root, 'server', 'build', 'libs', 'mirrordroid-server.jar'),
]:
    if os.path.exists(candidate_jar):
        datas.append((candidate_jar, '.'))
        datas.append((candidate_jar, 'server'))
        datas.append((candidate_jar, os.path.join('server', 'build', 'libs')))
        break

platform_tools_src = os.path.join(project_root, 'tools', 'platform-tools')
for fname in ('adb.exe', 'AdbWinApi.dll', 'AdbWinUsbApi.dll'):
    f = os.path.join(platform_tools_src, fname)
    if os.path.exists(f):
        datas.append((f, os.path.join('tools', 'platform-tools')))

# Include assets, signaling server and desktop_sender for Remote PC transmission
for folder in ('assets', 'signaling', 'desktop_sender'):
    f_path = os.path.join(project_root, folder)
    if os.path.isdir(f_path):
        datas.append((f_path, folder))

# FFmpeg and BLAS DLLs live only in their av.libs / numpy.libs folders; the
# runtime hooks register both with the Windows DLL search path. Copying them a
# second time into _internal/ doubled the package size for no benefit.
binaries = []
dup_dll_names = set()
try:
    import av
    av_libs_dir = os.path.join(os.path.dirname(os.path.dirname(av.__file__)), 'av.libs')
    if os.path.isdir(av_libs_dir):
        for dll in glob.glob(os.path.join(av_libs_dir, '*.dll')):
            dup_dll_names.add(os.path.basename(dll).lower())
            binaries.append((dll, 'av.libs'))
except Exception:
    pass

try:
    import numpy
    numpy_libs_dir = os.path.join(os.path.dirname(os.path.dirname(numpy.__file__)), 'numpy.libs')
    if os.path.isdir(numpy_libs_dir):
        for dll in glob.glob(os.path.join(numpy_libs_dir, '*.dll')):
            dup_dll_names.add(os.path.basename(dll).lower())
            binaries.append((dll, 'numpy.libs'))
except Exception:
    pass

try:
    import PySide6
    qt_plugins_base = os.path.join(os.path.dirname(PySide6.__file__), 'plugins')
    for plug_sub in ('platforms', 'styles', 'imageformats', 'iconengines', 'multimedia'):
        plug_dir = os.path.join(qt_plugins_base, plug_sub)
        if os.path.isdir(plug_dir):
            for dll in glob.glob(os.path.join(plug_dir, '*.dll')):
                binaries.append((dll, os.path.join('PySide6', 'plugins', plug_sub)))
                binaries.append((dll, plug_sub))
except Exception:
    pass

# Comprehensive exclusion list to prevent hundreds of megabytes of Qt/QML/WebEngine bloat
excludes = [
    'tkinter', 'matplotlib', 'scipy', 'torch',
    'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
    'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuick3D', 'PySide6.QtQuickWidgets',
    'PySide6.Qt3DCore', 'PySide6.Qt3DRender', 'PySide6.Qt3DInput', 'PySide6.Qt3DAnimation', 'PySide6.Qt3DLogic',
    'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtSql', 'PySide6.QtTest',
    'PySide6.QtBluetooth', 'PySide6.QtNfc', 'PySide6.QtPositioning', 'PySide6.QtSensors',
    'PySide6.QtSerialPort', 'PySide6.QtRemoteObjects', 'PySide6.QtScxml',
    'PySide6.QtPdf', 'PySide6.QtPdfWidgets', 'PySide6.QtSpatialAudio',
]

rthook_path = os.path.join(project_root, 'scripts', 'rthook_dll.py')
runtime_hooks = [rthook_path] if os.path.exists(rthook_path) else []

a = Analysis(
    [os.path.join(project_root, 'mirrordroid_view.py')],
    pathex=[project_root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=runtime_hooks,
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Strip out unnecessary large binaries and data files (QML, webengine
# translations, sqldrivers, software OpenGL, unused Qt modules) and any
# duplicate FFmpeg/BLAS DLL that PyInstaller tries to place at the bundle root.
_unwanted_parts = [
    'qml', 'quick', 'webengine', 'sqldriver', 'designer', 'virtualkeyboard',
    'qt63d', 'opengl32sw', 'qt6pdf',
    'pyside6/plugins/tls', 'pyside6/plugins/networkinformation',
]
filtered_binaries = [
    b for b in a.binaries
    if not any(x in b[0].replace('\\', '/').lower() for x in _unwanted_parts)
    and not (
        os.path.basename(b[0]).lower() in dup_dll_names
        and 'av.libs/' not in b[0].replace('\\', '/').lower()
        and 'numpy.libs/' not in b[0].replace('\\', '/').lower()
    )
]

filtered_datas = [
    d for d in a.datas
    if not any(x in d[0].replace('\\', '/').lower() for x in [
        'qml', 'translations', 'metatypes', 'qtwebengine'
    ])
]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MirrorDroid',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(project_root, 'assets', 'icon.ico'),
)

coll = COLLECT(
    exe,
    filtered_binaries,
    a.zipfiles,
    filtered_datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='MirrorDroid',
)
