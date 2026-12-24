@echo off
rem Starts ObjectMap AI. The program goes to "program", the data to "data", both next to this file.
rem System settings are not changed. Needs Python 3.12 or newer; internet only for the first start.
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist "release\start.py" goto unpack
py -3 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 (
  py -3 "release\start.py"
  goto end
)
python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 (
  python "release\start.py"
  goto end
)
type "release\need_python.txt"
goto end
:unpack
echo Unpack the whole archive first, then start this file from the unpacked folder.
:end
pause
