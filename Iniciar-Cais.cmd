@echo off
rem Duplo clique: inicia o Cais (chama o Iniciar-Cais.ps1 sem exigir mudanca de ExecutionPolicy).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Iniciar-Cais.ps1" %*
