@echo off
rem Mo app AudioLink (bam dup file nay). Lan dau tu cai thu vien con thieu.
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Chua cai Python. Tai o python.org, luc cai tick "Add python.exe to PATH".
  pause & exit /b 1
)

rem Tu cai thu vien neu thieu (chi lan dau)
python -c "import webview, pyaudiowpatch, numpy, pycaw" >nul 2>nul
if errorlevel 1 (
  echo Dang cai thu vien lan dau, doi mot chut...
  python -m pip install --quiet --disable-pip-version-check pywebview PyAudioWPatch numpy pycaw comtypes
)

start "" pythonw "%~dp0AudioLink.pyw"
