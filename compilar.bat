@echo off
setlocal
cd /d "%~dp0"
where cmake >nul 2>nul || (echo Falta CMake. Instala Visual Studio Build Tools con C++ y CMake.& pause & exit /b 1)
where git >nul 2>nul || (echo Falta Git para Windows.& pause & exit /b 1)
if not defined VCPKG_ROOT set "VCPKG_ROOT=%LOCALAPPDATA%\CamaraImou-vcpkg"
if not exist "%VCPKG_ROOT%\vcpkg.exe" (
 if not exist "%VCPKG_ROOT%\.git" git clone https://github.com/microsoft/vcpkg.git "%VCPKG_ROOT%"
 if errorlevel 1 goto fail
 call "%VCPKG_ROOT%\bootstrap-vcpkg.bat" -disableMetrics
 if errorlevel 1 goto fail
)
cmake -S . -B build -A x64 "-DCMAKE_TOOLCHAIN_FILE=%VCPKG_ROOT%\scripts\buildsystems\vcpkg.cmake"
if errorlevel 1 goto fail
cmake --build build --config Release --parallel
if errorlevel 1 goto fail
echo.
echo Listo. Copia TODA la carpeta build\Release al equipo de destino.
echo Edita config.ini y ejecuta CamaraImou.exe. Unity Capture debe estar instalado.
pause
exit /b 0
:fail
echo Error de compilacion. Copia el mensaje de error para diagnosticarlo.
pause
exit /b 1
