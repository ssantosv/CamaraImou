@echo off
cd /d "%~dp0"
py -3 -m venv .venv
if errorlevel 1 goto error
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto error
echo Preparado. Ejecuta abrir.bat
pause
exit /b 0
:error
 echo Error. Comprueba que Python 3 este instalado con el lanzador py.
pause
exit /b 1
