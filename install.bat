@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PY=%LOCALAPPDATA%\InterviewCopilot\venv\Scripts\python.exe"
if exist "%PY%" goto existing
where.exe py.exe >nul 2>&1
if errorlevel 1 goto fallback
py.exe -3.12 -I -B scripts\prepare.py
goto checked
:fallback
python.exe -I -B scripts\prepare.py
goto checked
:existing
"%PY%" -I -B scripts\prepare.py
:checked
if errorlevel 1 goto fail
"%PY%" -B -X utf8 -m unittest discover -s tests -v
if errorlevel 1 goto fail
"%PY%" -B -X utf8 main.py --self-test
if errorlevel 1 goto fail
echo Setup and desktop self-test passed. Open start.bat to begin.
popd
exit /b 0
:fail
echo Setup did not finish. Check Python 3.12 x64 and the messages above.
popd
if /i not "%~1"=="--no-pause" pause
exit /b 1
