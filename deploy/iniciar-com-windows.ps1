<#
Liga o bot sozinho quando você entra no Windows, escondido (sem terminal),
e religa se ele cair. Rode na pasta do projeto:

  .\deploy\iniciar-com-windows.ps1            instala e já liga
  .\deploy\iniciar-com-windows.ps1 -Status    está rodando?
  .\deploy\iniciar-com-windows.ps1 -Log       últimas mensagens do bot (ao vivo; Ctrl+C sai)
  .\deploy\iniciar-com-windows.ps1 -Parar     para agora (volta no próximo login)
  .\deploy\iniciar-com-windows.ps1 -Ligar     liga agora
  .\deploy\iniciar-com-windows.ps1 -Reiniciar para e liga (use depois de mudar o código)
  .\deploy\iniciar-com-windows.ps1 -Remover   desfaz tudo (não liga mais sozinho)
#>
param([switch]$Status, [switch]$Log, [switch]$Parar, [switch]$Ligar, [switch]$Reiniciar, [switch]$Remover)
$ErrorActionPreference = "Stop"
$raiz = Split-Path $PSScriptRoot -Parent
$tarefa = "AgenteGastos"
$pythonw = Join-Path $raiz ".venv\Scripts\pythonw.exe"
$logFile = Join-Path $raiz "data\bot.log"

function Get-BotProcess {
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -match '-m app(\s|"|$)' -and $_.CommandLine -notmatch '-m app sim' }
}

function Stop-Bot {
    Stop-ScheduledTask -TaskName $tarefa -ErrorAction SilentlyContinue
    # vigia primeiro (senão ele religa o bot), depois o bot
    $procs = @(Get-BotProcess | Sort-Object { if ($_.CommandLine -match 'vigia') { 0 } else { 1 } })
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
    foreach ($p in @(Get-BotProcess)) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Show-Status {
    $t = Get-ScheduledTask -TaskName $tarefa -ErrorAction SilentlyContinue
    if (-not $t) { Write-Host "Início automático: NÃO instalado." -ForegroundColor Yellow }
    else { Write-Host "Início automático: instalado (tarefa '$tarefa', estado: $($t.State))." }
    $procs = @(Get-BotProcess)
    if ($procs.Count) {
        $inicio = ($procs | Sort-Object CreationDate | Select-Object -First 1).CreationDate
        Write-Host "Bot: RODANDO desde $inicio" -ForegroundColor Green
    } else { Write-Host "Bot: PARADO" -ForegroundColor Yellow }
    if (Test-Path $logFile) { Write-Host "`nÚltimas linhas do log:"; Get-Content $logFile -Tail 5 -Encoding UTF8 }
}

if ($Status) { Show-Status; return }
if ($Log) {
    if (-not (Test-Path $logFile)) { Write-Host "Ainda não há log em $logFile"; return }
    Get-Content $logFile -Tail 30 -Wait -Encoding UTF8
    return
}
if ($Parar) { Stop-Bot; Write-Host "Bot parado. Ele volta sozinho no próximo login (ou use -Ligar)."; return }
if ($Ligar -or $Reiniciar) {
    if ($Reiniciar) { Stop-Bot }
    if (@(Get-BotProcess).Count) { Write-Host "O bot já está rodando."; return }
    Start-ScheduledTask -TaskName $tarefa
    Start-Sleep -Seconds 5
    Show-Status
    return
}
if ($Remover) {
    Stop-Bot
    Unregister-ScheduledTask -TaskName $tarefa -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Início automático removido e bot parado. Para usar, volte a rodar: python -m app"
    return
}

# ---- instalar
if (-not (Test-Path $pythonw)) { throw "Não achei $pythonw. Crie o ambiente (.venv) antes (veja o README)." }
if (@(Get-BotProcess).Count) {
    Write-Host "Parando o bot que está aberto (terminal) para ele passar a rodar escondido…"
    Stop-Bot
}

$usuario = "$env:USERDOMAIN\$env:USERNAME"
$acao = New-ScheduledTaskAction -Execute $pythonw -Argument "-m app vigia" -WorkingDirectory $raiz
$gatilho = New-ScheduledTaskTrigger -AtLogOn -User $usuario
$config = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$quem = New-ScheduledTaskPrincipal -UserId $usuario -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $tarefa -Action $acao -Trigger $gatilho -Settings $config `
    -Principal $quem -Description "Bot de gastos do Telegram (agente-gastos)" -Force | Out-Null

Start-ScheduledTask -TaskName $tarefa
Start-Sleep -Seconds 6
Write-Host ""
Show-Status
Write-Host ""
Write-Host "Pronto: o bot liga sozinho sempre que você entrar no Windows." -ForegroundColor Green
Write-Host "Depois de mudar o código: .\deploy\iniciar-com-windows.ps1 -Reiniciar"
