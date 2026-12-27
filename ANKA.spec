# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for packaging ANKA as a lightweight Windows desktop app."""

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=[(".env.example", ".")],
    hiddenimports=[
        "keyring.backends.Windows",
        "win32com.client",
        "pythoncom",
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan.on",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ANKA",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="ANKA",
)
