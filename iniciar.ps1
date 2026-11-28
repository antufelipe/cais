# Cais - onde seus agentes de IA atracam.
# Projetos + agentes de IA de terminal (Claude Code, Codex CLI, Cursor Agent, Gemini CLI,
# comandos personalizados) em abas + histórico de conversas.
# Uso (de qualquer pasta):
#   .\centro-operacoes\iniciar.ps1              janela nativa (WebView2)
#   .\centro-operacoes\iniciar.ps1 -Browser     abre no navegador padrão
#   .\centro-operacoes\iniciar.ps1 -Port 8765   porta fixa
#   .\centro-operacoes\iniciar.ps1 -Testes      roda a suíte de testes e sai
param(
    [switch]$Browser,
    [int]$Port = 0,
    [switch]$Testes
)
# Continue: no Windows PowerShell 5.1, stderr de executável nativo (pip, unittest) vira
# erro fatal com "Stop". O resultado de cada passo é checado por $LASTEXITCODE.
$ErrorActionPreference = "Continue"
$app = $PSScriptRoot
$venv = Join-Path $app ".venv"
$py = Join-Path $venv "Scripts\python.exe"

Write-Host "Cais - onde seus agentes de IA atracam."

if (-not (Test-Path $py)) {
    $base = Get-Command python -ErrorAction SilentlyContinue
    if (-not $base) { $base = Get-Command py -ErrorAction SilentlyContinue }
    if (-not $base) { throw "Python 3.12+ não encontrado no PATH (python ou py)." }
    Write-Host "Criando ambiente virtual em $venv ..."
    & $base.Source -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Falha ao criar o ambiente virtual." }
}
& $py -m pip install -q --disable-pip-version-check -r (Join-Path $app "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar as dependências (requirements.txt)." }

if ($Testes) {
    Push-Location $app
    try { & $py -m unittest discover -s tests -t . } finally { Pop-Location }
    exit $LASTEXITCODE
}

# Agentes conhecidos (os comandos personalizados ficam de fora: são cadastrados no app).
$agentes = @("claude", "codex", "cursor-agent", "gemini")
$achados = @($agentes | Where-Object { Get-Command $_ -CommandType Application -ErrorAction SilentlyContinue })
if ($env:CO_CLAUDE_BIN -and (Get-Command $env:CO_CLAUDE_BIN -CommandType Application -ErrorAction SilentlyContinue)) {
    $achados += "claude (CO_CLAUDE_BIN)"
}
if ($achados.Count -eq 0) {
    Write-Warning ("Nenhum agente conhecido no PATH (" + ($agentes -join ", ") + "). " +
        "O app abre, mas os agentes aparecem como 'não encontrado'. " +
        "Instale um deles, defina CO_CLAUDE_BIN ou cadastre um comando personalizado no app.")
} else {
    Write-Host ("Agentes encontrados: " + ($achados -join ", "))
}

$argsApp = @((Join-Path $app "app.py"))
if ($Browser) { $argsApp += "--browser" }
if ($Port -gt 0) { $argsApp += @("--port", "$Port") }
& $py @argsApp
