# Cais - mesmo que Iniciar-Cais.cmd, para quem prefere chamar do PowerShell. Tudo acontece em cais.py.
#   .\Iniciar-Cais.ps1 [-Atalho] [-Console] [-Navegador] [-RemoverProtocolo]
& (Join-Path $PSScriptRoot "Iniciar-Cais.cmd") @args
exit $LASTEXITCODE
