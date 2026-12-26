@echo off
rem ============================================================================
rem BUILD SCRIPT: ATELIER SILICON KERNELS (C++20 MSVC & RUST SOBERANO)
rem Estandar 2030: Compilacion in-situ con Exit Code 0 y cero dependencias externas
rem ============================================================================

setlocal enabledelayedexpansion

echo ============================================================================
echo COMPILANDO ATELIER SILICON KERNELS
echo ============================================================================

rem 1. Compilar Rust Kernel (overflow-checks habilitados en release)
echo [+] 1. Compilando Kernel Rust (rustc -O -C overflow-checks=yes)...
rustc -O -C overflow-checks=yes -D warnings atelier_stiefel.rs -o atelier_stiefel_rs.exe
if %ERRORLEVEL% NEQ 0 (
    echo [-] Error al compilar Rust kernel.
    exit /b %ERRORLEVEL%
)
echo     [OK] atelier_stiefel_rs.exe generado.

rem 2. Localizar MSVC via vswhere (con fallback ordenado) y compilar C++20 endurecido
echo [+] 2. Configurando entorno MSVC y compilando Kernel C++20 endurecido...
set "VCVARS="
call :find_vcvars
if not defined VCVARS (
    echo [-] Error: no se encontro vcvars64.bat de MSVC BuildTools/Community.
    exit /b 1
)
echo     [INFO] Usando MSVC: "%VCVARS%"
call "%VCVARS%" > nul
if %ERRORLEVEL% NEQ 0 (
    echo [-] Error inicializando entorno MSVC.
    exit /b %ERRORLEVEL%
)
cl.exe /nologo /std:c++20 /O2 /arch:AVX /EHsc /utf-8 /GS /guard:cf /sdl /W4 atelier_stiefel.cpp /Fe:atelier_stiefel_cpp.exe /link /DYNAMICBASE /NXCOMPAT /GUARD:CF
if %ERRORLEVEL% NEQ 0 (
    echo [-] Error al compilar C++20 kernel con MSVC.
    exit /b %ERRORLEVEL%
)
echo     [OK] atelier_stiefel_cpp.exe generado.

echo ============================================================================
echo COMPILACION EXITOSA (EXIT CODE 0)
echo ============================================================================
exit /b 0

:find_vcvars
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" (
    for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do (
        call :try_vs_root "%%i"
    )
)
if not defined VCVARS call :try_vcvars "C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if not defined VCVARS call :try_vcvars "C:\Program Files\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if not defined VCVARS call :try_vcvars "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if not defined VCVARS call :try_vcvars "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
exit /b 0

:try_vs_root
if defined VCVARS exit /b 0
call :try_vcvars "%~1\VC\Auxiliary\Build\vcvars64.bat"
exit /b 0

:try_vcvars
if not defined VCVARS if exist "%~1" set "VCVARS=%~1"
exit /b 0
