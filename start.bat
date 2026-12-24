@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if exist "dist\InterviewCopilotPractice\InterviewCopilotPractice.exe" (
    start "" "%CD%\dist\InterviewCopilotPractice\InterviewCopilotPractice.exe"
    if errorlevel 1 goto fail
    goto done
)
set "VENV=%LOCALAPPDATA%\InterviewCopilot\venv\Scripts"
if not exist "%VENV%\pythonw.exe" (
    call install.bat --no-pause
    if errorlevel 1 goto fail
)
start "" "%VENV%\pythonw.exe" "%CD%\main.py"
if errorlevel 1 goto fail
:done
popd
exit /b 0
:fail
echo Please run install.bat and check Python 3.12 x64.
popd
pause
exit /b 1
