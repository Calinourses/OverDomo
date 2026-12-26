@echo off
setlocal
cd /d "%~dp0"
set "VENV=%USERPROFILE%\.overdomo-dev\venv"
if not exist "%VENV%\Scripts\python.exe" py -3 -m venv "%VENV%" || goto :erreur
"%VENV%\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r outils\requirements.txt || goto :erreur
"%VENV%\Scripts\python.exe" outils\compiler.py %* || goto :erreur
exit /b 0
:erreur
echo.
echo La compilation a echoue. Voir le message ci-dessus.
pause
exit /b 1
