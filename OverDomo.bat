@echo off
setlocal
cd /d "%~dp0"
set "VENV=%USERPROFILE%\.overdomo\venv"
if not exist "%VENV%\Scripts\python.exe" (
  echo Premiere utilisation : installation en cours...
  py -3 -m venv "%VENV%" || goto :erreur
)
"%VENV%\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || goto :erreur
"%VENV%\Scripts\python.exe" -m overdomo %*
if errorlevel 1 goto :erreur
exit /b 0
:erreur
echo.
echo Une erreur est survenue. Voir le message ci-dessus.
pause
exit /b 1
