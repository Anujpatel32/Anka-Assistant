# Build standalone Windows executable for ANKA
.\.venv\Scripts\pip.exe install pyinstaller
.\.venv\Scripts\pyinstaller.exe --noconfirm ANKA.spec
Write-Host "Build complete: dist\ANKA\ANKA.exe"
