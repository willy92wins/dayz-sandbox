# Lanzador de la partida F5.2 (GO real de la toma y desfase medido).
# Calca run_f4_partida.ps1: caja ocupada = no se arranca nada, servidor y
# cliente DayZDiag por WMI via f2p_server_ctl.ps1, cierre por WM_CLOSE
# solo de PID propios con su hora de arranque (f52_pids_final.json).
#
# -Dry:  corre qa/live/f52_partida.py --dry (peer falso, sin DayZ).
# -Real: un servidor y un cliente DayZDiag conectados, -mod con los 5
#        mods del Workshop de Expansion mas @DayZSandbox,
#        @DayZSandbox_Expansion y @DayZSandbox_QA_F52 en servidor Y
#        cliente (la sonda F52 se carga en los dos; la sonda F4 NO se
#        carga a la vez). Ventana 1280x720.
#
# Ningun JSON de evidencia lo escribe PowerShell: lo escribe el runner.
[CmdletBinding()]
param(
    [switch]$Dry,
    [switch]$Real,
    [string]$Python = 'python',
    [string]$ResultsDir = 'C:\dsbx-f52\resultados',
    [string]$WorkRoot = 'C:\dsbx-f52\trabajo',
    [string]$DayZServerDir = '',
    [string]$ServerExe = '',
    [string]$MissionB1 = '',
    [string]$WorkshopRoot = '',
    [string]$ModsRoot = '',
    [string]$DayZVersion = '',
    [string]$Tomas = '',
    [switch]$TeclaMotor,
    [switch]$TeclaManual,
    [switch]$P1Diag,
    [int]$Port = 2302
)

$ErrorActionPreference = 'Stop'
$script:AllPids = @()
$script:PidStart = @{}

function L([string]$Msg) { Write-Host ("[f52] {0}" -f $Msg) }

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

if ($Dry -eq $Real) {
    Write-Host '[f52] elige exactamente uno: -Dry o -Real'
    exit 2
}

$liveDir = $PSScriptRoot
$runnerPy = Join-Path $liveDir 'f52_partida.py'

if ($Dry) {
    $stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
    $out = Join-Path $ResultsDir ("dry-" + $stamp)
    New-Item -ItemType Directory -Path $out -Force | Out-Null
    $dryArgs = @('-B', $runnerPy, '--dry', '--out', $out)
    if ($Tomas) { $dryArgs += @('--tomas', $Tomas) }
    & $Python @dryArgs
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
if (-not $ModsRoot) { throw 'falta -ModsRoot (carpeta con @DayZSandbox, @DayZSandbox_Expansion y @DayZSandbox_QA_F52)' }
$serverExe = $ServerExe
if (-not $serverExe) { $serverExe = Join-Path $DayZServerDir 'DayZDiag_x64.exe' }
$serverBase = Split-Path $serverExe
if (-not $WorkshopRoot) {
    $WorkshopRoot = 'C:\Program Files (x86)\Steam\steamapps\workshop\content\221100'
}
$workshopIds = @('1559212036', '2545327648', '2291785308', '2793893086', '2792982069')
$expMods = @($workshopIds | ForEach-Object { Join-Path $WorkshopRoot $_ })
foreach ($m in $expMods) {
    if (-not (Test-Path $m)) { throw ("falta el mod del Workshop {0}: no se lanza" -f $m) }
}
$corePbo = Join-Path $ModsRoot '@DayZSandbox\addons\DayZSandbox.pbo'
$adapterPbo = Join-Path $ModsRoot '@DayZSandbox_Expansion\addons\DayZSandbox_Expansion.pbo'
$qaPbo = Join-Path $ModsRoot '@DayZSandbox_QA_F52\addons\DayZSandbox_QA_F52.pbo'
foreach ($p in @($corePbo, $adapterPbo, $qaPbo, $serverExe)) {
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

$modsServer = (@($expMods) + @((Join-Path $ModsRoot '@DayZSandbox'), (Join-Path $ModsRoot '@DayZSandbox_Expansion'), (Join-Path $ModsRoot '@DayZSandbox_QA_F52'))) -join ';'
$modsClient = (@($expMods) + @((Join-Path $ModsRoot '@DayZSandbox'), (Join-Path $ModsRoot '@DayZSandbox_Expansion'), (Join-Path $ModsRoot '@DayZSandbox_QA_F52'))) -join ';'
$srvArgs = "-server `"-config=$serverCfg`" `"-profiles=$serverProfile`" `"-mission=$missionPath`" `"-mod=$modsServer`" -port=$Port -dologs -adminlog -freezecheck"
$cliArgs = "`"-mod=$modsClient`" -connect=127.0.0.1 -port=$Port `"-profiles=$clientProfile`" -name=DSBXQA -window -x=1280 -y=720 -noPause"

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$out = Join-Path $ResultsDir ("f52-" + $stamp)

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
                  '--server-args', $srvArgs.Replace('"', '\"'),
                  '--client-exe', $serverExe,
                  '--client-args', $cliArgs.Replace('"', '\"'),
                  '--mod-server', $modsServer, '--mod-client', $modsClient,
                  '--working-dir', $serverBase,
                  '--server-profile', $serverProfile,
                  '--client-profile', $clientProfile,
                  '--core-pbo', $corePbo, '--adapter-pbo', $adapterPbo,
                  '--qa-pbo', $qaPbo,
                  '--port', [string]$Port)
    if ($DayZVersion) { $orchArgs += @('--dayz-version', $DayZVersion) }
    if ($Tomas) { $orchArgs += @('--tomas', $Tomas) }
    if ($gitHead) { $orchArgs += @('--git-head', $gitHead) }
    if ($gitDirty) { $orchArgs += '--git-dirty' }
    if ($TeclaManual) { $orchArgs += '--tecla-manual' }
    if ($TeclaMotor) { $orchArgs += '--tecla-motor' }
    if ($P1Diag) { $orchArgs += '--p1-diag' }
    & $Python @orchArgs
    $orchRc = $LASTEXITCODE
    L ("real: runner salio con {0}; evidencia en {1}" -f $orchRc, $out)
    $pidsFinal = Join-Path $WorkRoot 'f52_pids_final.json'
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
