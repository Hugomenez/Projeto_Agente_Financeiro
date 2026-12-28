<#
Envia o projeto para o servidor e (re)instala o bot. Rode na pasta do projeto:

  Primeira vez (leva o seu banco de dados junto):
    .\deploy\enviar.ps1 -Servidor 123.45.67.89 -Chave C:\caminho\chave.key -ComBanco

  Depois de cada mudança no código (servidor e chave ficam lembrados):
    .\deploy\enviar.ps1

  Ver o que o bot está fazendo / estado / parar / ligar:
    .\deploy\enviar.ps1 -Log
    .\deploy\enviar.ps1 -Status
    .\deploy\enviar.ps1 -Parar
    .\deploy\enviar.ps1 -Ligar

  Trazer o banco do servidor para o PC (para abrir no DB Browser):
    .\deploy\enviar.ps1 -BaixarBanco
#>
param(
    [string]$Servidor,
    [string]$Chave,
    [string]$Usuario = "ubuntu",
    [switch]$ComBanco,
    [switch]$Log,
    [switch]$Status,
    [switch]$Parar,
    [switch]$Ligar,
    [switch]$BaixarBanco
)
$ErrorActionPreference = "Stop"
$raiz = Split-Path $PSScriptRoot -Parent
$cfgFile = Join-Path $PSScriptRoot ".servidor.json"

# ---- lembra servidor/chave da última vez
if (Test-Path $cfgFile) {
    $cfg = Get-Content $cfgFile -Raw | ConvertFrom-Json
    if (-not $Servidor) { $Servidor = $cfg.Servidor }
    if (-not $Chave) { $Chave = $cfg.Chave }
    if (-not $PSBoundParameters.ContainsKey("Usuario") -and $cfg.Usuario) { $Usuario = $cfg.Usuario }
}
if (-not $Servidor -or -not $Chave) {
    throw "Informe -Servidor (IP público) e -Chave (arquivo .key baixado na criação da máquina)."
}
if (-not (Test-Path $Chave)) { throw "Chave não encontrada: $Chave" }
@{ Servidor = $Servidor; Chave = (Resolve-Path $Chave).Path; Usuario = $Usuario } |
    ConvertTo-Json | Set-Content $cfgFile -Encoding utf8

# O SSH do Windows recusa chave que outros usuários podem ler
icacls $Chave /inheritance:r /grant:r "$($env:USERNAME):R" | Out-Null

$destino = "$Usuario@$Servidor"
$sshOpts = @("-i", $Chave, "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20")
function Invoke-Remoto([string]$cmd) {
    & ssh @sshOpts $destino $cmd
    if ($LASTEXITCODE -ne 0) { throw "Comando no servidor falhou (código $LASTEXITCODE)." }
}

# ---- atalhos
if ($Log) { & ssh @sshOpts $destino "journalctl -u agente-gastos -n 50 -f --no-pager"; return }
if ($Status) { Invoke-Remoto "systemctl status agente-gastos --no-pager -n 15"; return }
if ($Parar) { Invoke-Remoto "sudo systemctl stop agente-gastos && echo 'Bot parado no servidor.'"; return }
if ($Ligar) { Invoke-Remoto "sudo systemctl start agente-gastos && echo 'Bot ligado no servidor.'"; return }
if ($BaixarBanco) {
    $saida = Join-Path $raiz "data\gastos-servidor.db"
    Invoke-Remoto "sqlite3 ~/agente-gastos/data/gastos.db '.backup /tmp/gastos-copia.db'"
    & scp @sshOpts "${destino}:/tmp/gastos-copia.db" $saida
    Write-Host "Banco do servidor salvo em $saida (abra no DB Browser)."
    return
}

# ---- o bot não pode rodar no PC e no servidor ao mesmo tempo
$local = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -match '-m app(\s|$)' -and $_.CommandLine -notmatch ' sim' }
if ($local) {
    Write-Host "O bot está rodando neste PC. Feche-o (Ctrl+C no terminal dele) antes de enviar." -ForegroundColor Yellow
    Write-Host "Se ele roda escondido: .\deploy\iniciar-com-windows.ps1 -Remover"
    Write-Host "Duas cópias ligadas = mensagens respondidas em dobro."
    exit 1
}

# ---- empacota só o necessário (sem .venv, banco, backups)
$tmp = Join-Path $env:TEMP "agente-gastos-envio"
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
New-Item -ItemType Directory $tmp | Out-Null
foreach ($item in "app", "tests", "deploy", "requirements.txt", "pytest.ini", ".env") {
    Copy-Item (Join-Path $raiz $item) $tmp -Recurse
}
Get-ChildItem $tmp -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Remove-Item (Join-Path $tmp "deploy\.servidor.json") -ErrorAction SilentlyContinue
$pacote = Join-Path $env:TEMP "agente-gastos.tgz"
tar -czf $pacote -C $tmp .
if ($LASTEXITCODE -ne 0) { throw "Falha ao empacotar." }

Write-Host ">> Enviando para $Servidor"
Invoke-Remoto "mkdir -p ~/agente-gastos/data"
& scp @sshOpts $pacote "${destino}:/tmp/agente-gastos.tgz"
if ($LASTEXITCODE -ne 0) { throw "Falha no envio (scp)." }

if ($ComBanco) {
    $db = Join-Path $raiz "data\gastos.db"
    if (-not (Test-Path $db)) { throw "Banco local não encontrado: $db" }
    Write-Host ">> Levando o banco de dados do PC (o do servidor vira backup)"
    Invoke-Remoto ("sudo systemctl stop agente-gastos 2>/dev/null || true; " +
        "[ -f ~/agente-gastos/data/gastos.db ] && cp ~/agente-gastos/data/gastos.db " +
        "~/agente-gastos/data/gastos-antes-do-envio-`$(date +%Y%m%d%H%M).db || true")
    & scp @sshOpts $db "${destino}:agente-gastos/data/gastos.db"
    if ($LASTEXITCODE -ne 0) { throw "Falha ao enviar o banco." }
}

Write-Host ">> Instalando no servidor (a primeira vez leva alguns minutos)"
Invoke-Remoto ("cd ~/agente-gastos && tar -xzf /tmp/agente-gastos.tgz && " +
    "sed -i 's/\r$//' deploy/setup.sh .env && bash deploy/setup.sh")

Remove-Item $tmp -Recurse -Force
Remove-Item $pacote -Force
Write-Host ""
Write-Host "Pronto! O bot está rodando no servidor 24h. Mande uma mensagem no Telegram para testar." -ForegroundColor Green
Write-Host "Logs: .\deploy\enviar.ps1 -Log    |    Estado: .\deploy\enviar.ps1 -Status"
