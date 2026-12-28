@echo off
rem Duplo clique: abre o Cais a partir do codigo-fonte. Tudo acontece em cais.py; opcoes: Iniciar-Cais.cmd --help
setlocal
set "CAIS=%~dp0cais.py"
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" "%CAIS%" %*
  goto fim
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%CAIS%" %*
  goto fim
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%CAIS%" %*
  goto fim
)
echo Python 3.12+ nao encontrado. Instale em https://www.python.org/downloads/ e marque "Add to PATH".
pause
exit /b 1
:fim
if errorlevel 1 pause
