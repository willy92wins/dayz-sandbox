# Lanzador de la partida de ambiente B7 (brief 2026-12-02 §7).
# Calca run_f4_partida.ps1: caja ocupada = no se arranca nada, servidor y
# cliente DayZDiag por WMI via f2p_server_ctl.ps1, cierre por WM_CLOSE
# solo de PID propios con su hora de arranque (amb_pids_final.json).
#
# -Dry:  corre qa/live/amb_partida.py --dry (peer falso, sin DayZ).
# -Real: un servidor y un cliente DayZDiag conectados, -mod solo con
#        @DayZSandbox en servidor y cliente (sin Expansion ni sonda).
#        Ventana 1280x720. La copia desechable de la mision lleva
#        serverTimeAcceleration=1, serverNightTimeAcceleration=1 y
#        serverTimePersistent=0 en su serverDZ.cfg.
#
# Ningun JSON de evidencia lo escribe PowerShell: lo escribe el runner.
[CmdletBinding()]
param(
    [switch]$Dry,
    [switch]$Real,
    [string]$Python = 'python',
    [string]$ResultsDir = 'C:\dsbx-amb\resultados',
    [string]$WorkRoot = 'C:\dsbx-amb\trabajo',
    [string]$DayZServerDir = '',
    [string]$ServerExe = '',
    [string]$MissionB1 = '',
    [string]$ModsRoot = '',
    [string]$DayZVersion = '',
    [int]$Port = 2302
)

$ErrorActionPreference = 'Stop'
$script:AllPids = @()
$script:PidStart = @{}

function L([string]$Msg) { Write-Host ("[amb] {0}" -f $Msg) }

function RegisterOwn([int]$ProcessId) {
    if (-not $ProcessId) { return }
    $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    $script:AllPids += $ProcessId
    if ($proc) { $script:PidStart[[string]$ProcessId] = $proc.StartTime.ToUniversalTime().ToString('o') }
}

function CloseOwn {
    # WM_CLOSE solo a PID propios con la misma hora de arranque; nunca matar.
    $ordenCierre = @($script:AllPids)
    [array]::Reverse($ordenCierre)
    foreach ($pidValue in $ordenCierre) {
        $proc = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
        if (-not $proc) { L ("PID {0} ya no vive: parada valida" -f $pidValue); continue }
        $started = $script:PidStart[[string]$pidValue]
        if ($started -and $proc.StartTime.ToUniversalTime().ToString('o') -ne $started) {
            L ("PID {0} reutilizado; no se toca" -f $pidValue); continue
        }
        $deadline = (Get-Date).AddSeconds(90)
        $nextClose = Get-Date
        while ((Get-Date) -lt $deadline) {
            $proc.Refresh()
            if ($proc.HasExited) { break }
            if ((Get-Date) -ge $nextClose -and $proc.MainWindowHandle -ne 0) {
                [void]$proc.CloseMainWindow()
                $nextClose = (Get-Date).AddSeconds(5)
            }
            Start-Sleep -Milliseconds 500
        }
        if (Get-Process -Id $pidValue -ErrorAction SilentlyContinue) {
            L ("PID {0} sigue vivo tras WM_CLOSE acotado: se anota, no se mata" -f $pidValue)
        } else {
            L ("PID {0} cerrado por WM_CLOSE" -f $pidValue)
        }
    }
}

function Set-AmbServerCfg([string]$CfgPath) {
    # La cfg sale de la copia de la mision b1 (como en run_f4_partida.ps1);
    # aqui se fijan los tres valores del contrato en la copia desechable.
    $t = Get-Content $CfgPath -Raw
    foreach ($pair in @(@('serverTimeAcceleration', '1'),
                        @('serverNightTimeAcceleration', '1'),
                        @('serverTimePersistent', '0'))) {
        $name = $pair[0]; $value = $pair[1]
        $re = [regex]("(?im)^(\s*" + $name + "\s*=\s*)[^;]*(;)")
        if ($re.IsMatch($t)) {
            # Con '$1' seguido de un digito, .NET lee el grupo 11 y deja "$11;" en la cfg: el servidor moria al arrancar.
            $t = $re.Replace($t, ('${1}' + $value + '${2}'), 1)
        } else {
            $m = [regex]'(?im)^(\s*class\s+Missions)'
            if ($m.IsMatch($t)) {
                $t = $m.Replace($t, ($name + ' = ' + $value + ";`r`n" + '$1'), 1)
            } else {
                $t = ($name + ' = ' + $value + ";`r`n") + $t
            }
        }
    }
    foreach ($linea in 'serverTimeAcceleration\s*=\s*1;', 'serverNightTimeAcceleration\s*=\s*1;', 'serverTimePersistent\s*=\s*0;') {
        if ($t -notmatch $linea) { throw ("serverDZ.cfg sin {0}" -f $linea) }
    }
    [IO.File]::WriteAllText($CfgPath, $t, (New-Object Text.UTF8Encoding $false))
}

if ($Dry -eq $Real) {
    Write-Host '[amb] elige exactamente uno: -Dry o -Real'
    exit 2
}

$liveDir = $PSScriptRoot
$runnerPy = Join-Path $liveDir 'amb_partida.py'

if ($Dry) {
    $stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
    $out = Join-Path $ResultsDir ("dry-" + $stamp)
    New-Item -ItemType Directory -Path $out -Force | Out-Null
    & $Python -B $runnerPy --dry --out $out
    $rc = $LASTEXITCODE
    L ("seco: runner salio con {0}; evidencia en {1}" -f $rc, $out)
    exit $rc
}

# --- Real: caja ocupada = salida 3 sin arrancar nada -------------------
$foreign = @(Get-Process -ErrorAction SilentlyContinue |
    Where-Object { ($_.ProcessName -like 'DayZ*' -and $_.ProcessName -notlike 'DayZTools*') -or $_.ProcessName -like 'CrashReporter*' })
if ($foreign.Count) {
    $desc = ($foreign | ForEach-Object { "{0}:{1}" -f $_.ProcessName, $_.Id }) -join ', '
    L ("caja ocupada, no se arranca nada: {0}" -f $desc)
    exit 3
}

if (-not $DayZServerDir -and -not $ServerExe) { throw 'falta -DayZServerDir o -ServerExe' }
if (-not $MissionB1) { throw 'falta -MissionB1 (carpeta de la mision b1)' }
if (-not $ModsRoot) { throw 'falta -ModsRoot (carpeta con @DayZSandbox)' }
$serverExe = $ServerExe
if (-not $serverExe) { $serverExe = Join-Path $DayZServerDir 'DayZDiag_x64.exe' }
$serverBase = Split-Path $serverExe
$corePbo = Join-Path $ModsRoot '@DayZSandbox\addons\DayZSandbox.pbo'
foreach ($p in @($corePbo, $serverExe)) {
    if (-not (Test-Path $p)) { throw ("falta {0}: no se lanza" -f $p) }
}
$serverCtl = Join-Path $liveDir 'f2p_server_ctl.ps1'
if (-not (Test-Path $serverCtl)) { throw ("falta {0}" -f $serverCtl) }

New-Item -ItemType Directory -Path $WorkRoot, $ResultsDir -Force | Out-Null
$serverProfile = Join-Path $WorkRoot 'profile-server'
$clientProfile = Join-Path $WorkRoot 'profile-client'
$missionDir = Join-Path $WorkRoot 'mission'
New-Item -ItemType Directory -Path $serverProfile, $clientProfile -Force | Out-Null
if (Test-Path $missionDir) { Remove-Item $missionDir -Recurse -Force }
Copy-Item $MissionB1 $missionDir -Recurse
$missionPath = Join-Path $missionDir 'mpmissions\dayzOffline.chernarusplus'
$serverCfg = Join-Path $missionDir 'server\serverDZ.cfg'
Set-AmbServerCfg $serverCfg

$modsServer = Join-Path $ModsRoot '@DayZSandbox'
# La sonda de camara libre va en el cliente solo para cerrar el menu de pausa, que DayZ abre al perder el foco y taparia
# las capturas. No pulsa nada sin ordenes.
$modsClient = (Join-Path $ModsRoot '@DayZSandbox') + ';' + (Join-Path $ModsRoot '@DayZSandbox_QA_FC')
$srvArgs = "-server `"-config=$serverCfg`" `"-profiles=$serverProfile`" `"-mission=$missionPath`" `"-mod=$modsServer`" -port=$Port -dologs -adminlog -freezecheck"
# Cliente DayZDiag como en run_f4_partida.ps1 (diag), sin sonda QA.
$cliArgs = "`"-mod=$modsClient`" -connect=127.0.0.1 -port=$Port `"-profiles=$clientProfile`" -name=DSBXQA -window -x=1280 -y=720 -noPause"

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$out = Join-Path $ResultsDir ("amb-" + $stamp)

$gitHead = ''
$gitDirty = $false
$repoRoot = Split-Path (Split-Path (Split-Path $liveDir))
$headOut = & git -c "safe.directory=$($repoRoot.Replace('\','/'))" -C $repoRoot rev-parse HEAD 2>$null
if ($LASTEXITCODE -eq 0 -and $headOut) {
    $gitHead = ([string]$headOut).Trim()
    $dirtyOut = & git -c "safe.directory=$($repoRoot.Replace('\','/'))" -C $repoRoot status --porcelain 2>$null
    $gitDirty = [bool]($dirtyOut -and ([string]$dirtyOut).Trim())
}

try {
    $orchArgs = @('-B', $runnerPy, '--real', '--out', $out,
                  '--work-root', $WorkRoot,
                  '--server-ctl', $serverCtl, '--server-exe', $serverExe,
                  # PowerShell 5.1 no escapa las comillas internas al pasar argumentos a un exe nativo: sin \" el
                  # argv de Python se parte en los espacios de "Program Files" (partida 01-dic: salida 2).
                  '--server-args', $srvArgs.Replace('"', '\"'),
                  '--client-exe', $serverExe,
                  '--client-args', $cliArgs.Replace('"', '\"'),
                  '--mod-server', $modsServer, '--mod-client', $modsClient,
                  '--working-dir', $serverBase,
                  '--server-profile', $serverProfile,
                  '--client-profile', $clientProfile,
                  '--core-pbo', $corePbo,
                  '--server-cfg', $serverCfg,
                  '--port', [string]$Port)
    if ($DayZVersion) { $orchArgs += @('--dayz-version', $DayZVersion) }
    if ($gitHead) { $orchArgs += @('--git-head', $gitHead) }
    if ($gitDirty) { $orchArgs += '--git-dirty' }
    & $Python @orchArgs
    $orchRc = $LASTEXITCODE
    L ("real: runner salio con {0}; evidencia en {1}" -f $orchRc, $out)
    $pidsFinal = Join-Path $WorkRoot 'amb_pids_final.json'
    if (Test-Path $pidsFinal) {
        $pf = Get-Content $pidsFinal -Raw | ConvertFrom-Json
        if ($pf.client.pid) { RegisterOwn ([int]$pf.client.pid) }
        if ($pf.server.pid) { RegisterOwn ([int]$pf.server.pid) }
    }
    exit $orchRc
}
finally {
    CloseOwn
}
