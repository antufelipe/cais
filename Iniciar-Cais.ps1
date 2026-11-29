# Cais - inicia (a partir do codigo-fonte) o app (janela nativa, sem console).
# Uso:
#   Clique direito > "Executar com o PowerShell"   ou   powershell -ExecutionPolicy Bypass -File ".\Iniciar-Cais.ps1"
#   -Atalho    cria/atualiza o atalho "Cais" na Area de Trabalho (com o icone do app) e registra o
#              protocolo cais:// em HKCU\Software\Classes\cais (clicar no aviso do Windows leva a aba)
#   -RemoverProtocolo  apaga HKCU\Software\Classes\cais (so se for do Cais) e sai, sem abrir o app
#   -Console   abre com console (para ver erros)
#   -Navegador abre no navegador padrao em vez da janela nativa
# Dados: %LOCALAPPDATA%\Cais (override: variavel CO_DATA_DIR). Na primeira execucao, se existir
# o banco do Centro de Operacoes (%LOCALAPPDATA%\CentroOperacoes\centro.db), ele e COPIADO para
# a pasta do Cais (o original fica intacto), entao seus projetos e conversas aparecem.
param(
    [switch]$Atalho,
    [switch]$Console,
    [switch]$Navegador,
    [switch]$RemoverProtocolo
)
$ErrorActionPreference = "Continue"
$app = $PSScriptRoot
$venv = Join-Path $app ".venv"
$py = Join-Path $venv "Scripts\python.exe"
$pyw = Join-Path $venv "Scripts\pythonw.exe"

function Sair-ComErro([string]$msg) {
    Write-Host ""
    Write-Host "ERRO: $msg" -ForegroundColor Red
    Read-Host "Pressione Enter para fechar" | Out-Null
    exit 1
}

# 0. -RemoverProtocolo: so desfaz o registro do cais:// e sai (nao prepara ambiente nem abre o app)
if ($RemoverProtocolo) {
    if (Test-Path $py) {
        & $py (Join-Path $app "co\protocolo.py") --remover
        exit $LASTEXITCODE
    }
    # sem o ambiente Python: o mesmo cuidado (so apaga se o comando registrado tem exatamente a forma que o
    # handler do Cais grava; mesma regex de _COMANDO_RE em co\protocolo.py)
    $chave = "HKCU:\Software\Classes\cais"
    if (-not (Test-Path $chave)) { Write-Host "protocolo cais:// nao estava registrado"; exit 0 }
    $cmd = (Get-ItemProperty -Path "$chave\shell\open\command" -ErrorAction SilentlyContinue).'(default)'
    $formaCais = '^"[^"]+\\pythonw?\.exe" "[^"]+\\co\\protocolo\.py" --data-dir "([^"]+)" "%1"$'
    if (-not $cmd -or $cmd -notmatch $formaCais) { Write-Warning "HKCU\Software\Classes\cais nao e do Cais: nada removido"; exit 1 }
    Remove-Item -Path $chave -Recurse -Force
    Write-Host "protocolo cais:// removido"
    exit 0
}

# 1. Ambiente virtual + dependencias (so na primeira vez ou quando requirements muda)
if (-not (Test-Path $py)) {
    $base = Get-Command python -ErrorAction SilentlyContinue
    if (-not $base) { $base = Get-Command py -ErrorAction SilentlyContinue }
    if (-not $base) { Sair-ComErro "Python 3.12+ nao encontrado no PATH. Instale em https://www.python.org/downloads/ e marque 'Add to PATH'." }
    Write-Host "Preparando o Cais pela primeira vez (ambiente Python)..."
    & $base.Source -m venv $venv
    if ($LASTEXITCODE -ne 0) { Sair-ComErro "Falha ao criar o ambiente virtual." }
}
$req = Join-Path $app "requirements.txt"
$marca = Join-Path $venv ".requirements.sha256"
$hashReq = (Get-FileHash $req -Algorithm SHA256).Hash
if (-not (Test-Path $marca) -or (Get-Content $marca -ErrorAction SilentlyContinue) -ne $hashReq) {
    Write-Host "Instalando dependencias..."
    & $py -m pip install -q --disable-pip-version-check -r $req
    if ($LASTEXITCODE -ne 0) { Sair-ComErro "Falha ao instalar as dependencias (requirements.txt)." }
    Set-Content -Path $marca -Value $hashReq -Encoding ascii
}

# 2. Pasta de dados propria (nao conflita com a versao antiga, o "Centro de Operacoes", se aberta)
# Aberto de dentro de um terminal da versao antiga, CO_DATA_DIR herdado aponta para os dados dela:
# ignorar, senao os dois apps dividem banco e hook-settings.json.
if ($env:CO_DATA_DIR -and ((Split-Path $env:CO_DATA_DIR -Leaf) -eq "CentroOperacoes")) { $env:CO_DATA_DIR = $null }
if (-not $env:CO_DATA_DIR) { $env:CO_DATA_DIR = Join-Path $env:LOCALAPPDATA "Cais" }
New-Item -ItemType Directory -Force -Path $env:CO_DATA_DIR | Out-Null
$dbNovo = Join-Path $env:CO_DATA_DIR "centro.db"
$dbAntigo = Join-Path $env:LOCALAPPDATA "CentroOperacoes\centro.db"
if (-not (Test-Path $dbNovo) -and (Test-Path $dbAntigo)) {
    Write-Host "Copiando seus projetos e conversas do Centro de Operacoes..."
    $copia = "import sqlite3,sys; a=sqlite3.connect(sys.argv[1]); b=sqlite3.connect(sys.argv[2]); a.backup(b); a.close(); b.close()"
    & $py -c $copia $dbAntigo $dbNovo
    if ($LASTEXITCODE -ne 0) { Write-Warning "Nao foi possivel copiar o banco antigo; o Cais abre vazio." }
}

# 3. Aviso se nenhum agente conhecido estiver no PATH
$agentes = @("claude", "codex", "cursor-agent", "gemini") | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue }
if (-not $agentes) { Write-Warning "Nenhum agente (claude, codex, cursor-agent, gemini) encontrado no PATH. O Cais abre, mas so o Terminal funciona." }

# 4. Atalho opcional na Area de Trabalho
if ($Atalho) {
    $lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Cais.lnk"
    $sh = New-Object -ComObject WScript.Shell
    $s = $sh.CreateShortcut($lnk)
    $s.TargetPath = "powershell.exe"
    $s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""
    $s.WorkingDirectory = $app
    $s.IconLocation = (Join-Path $app "assets\cais.ico")
    $s.Description = "Cais - onde seus agentes de IA atracam"
    $s.Save()
    # Mesmo AppUserModelID da janela (co/icone.py APP_ID = Cais.App): fixado na barra de tarefas, o
    # atalho e a janela aberta viram um botao so.
    & $py (Join-Path $app "co\icone.py") --atalho $lnk
    if ($LASTEXITCODE -ne 0) { Write-Warning "Nao foi possivel gravar o AppUserModelID no atalho." }
    Write-Host "Atalho criado: $lnk"
    # Protocolo cais:// (HKCU, sem admin): o clique no aviso do Windows abre co\protocolo.py, que leva a aba
    # no Cais aberto nesta pasta de dados. Desfazer: Iniciar-Cais.ps1 -RemoverProtocolo
    # Pasta com barra no fim: o PowerShell 5.1 poe aspas num argumento com espaco e a barra antes da aspa vira
    # aspa literal no lado nativo. "\." no lugar da barra da a mesma pasta (abspath normaliza, raiz de drive inclusa).
    $dadosArg = $env:CO_DATA_DIR
    if ($dadosArg.EndsWith("\")) { $dadosArg = $dadosArg.TrimEnd("\") + "\." }
    & $py (Join-Path $app "co\protocolo.py") --registrar --data-dir $dadosArg
    if ($LASTEXITCODE -ne 0) { Write-Warning "Nao foi possivel registrar o protocolo cais://." }
}

# 5. Abre o app
$argsApp = @("`"$(Join-Path $app 'app.py')`"")
if ($Navegador) { $argsApp += "--browser" }
if ($Console -or $Navegador) {
    & $py @argsApp
} else {
    Start-Process -FilePath $pyw -ArgumentList $argsApp -WorkingDirectory $app
}
