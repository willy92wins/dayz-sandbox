# Lanzador de la partida F3 (adaptador Expansion AI, brief §9) para el
# portatil (DESKTOP-L49Q27C). Calca run_f2p_partida.ps1: caja ocupada =
# no se arranca nada, servidor por WMI via f2p_server_ctl.ps1, cierre
# por WM_CLOSE solo de PID propios con su hora de arranque.
#
# -Dry:  corre qa/live/f3_partida.py --dry (peer falso, sin DayZ).
# -Real: dos arranques DayZDiag (con y sin @DayZSandbox_Expansion),
#        mision b1 con Expansion, -mod con los 5 mods del Workshop de
#        Expansion (qa/fixtures/s_perf_modset.json: 1559212036,
#        2545327648, 2291785308, 2793893086, 2792982069) mas
#        @DayZSandbox y @DayZSandbox_Expansion. El runner Python
#        arranca/para/rearranca el servidor con f2p_server_ctl.ps1 y
#        escribe f3_pids_final.json en -WorkRoot; este lanzador cierra
#        cualquier PID propio que quede vivo al final (WM_CLOSE).
#
# Ningun JSON de evidencia lo escribe PowerShell: lo escribe el runner.
[CmdletBinding()]
param(
    [switch]$Dry,
    [switch]$Real,
    [string]$Python = 'python',
    [string]$ResultsDir = 'C:\dsbx-f3\resultados',
    [string]$WorkRoot = 'C:\dsbx-f3\trabajo',
    [string]$DayZServerDir = '',
    [string]$ServerExe = '',
    [string]$MissionB1 = '',
    [string]$WorkshopRoot = '',
    [string]$ModsRoot = '',
    [int]$Port = 2302
)

$ErrorActionPreference = 'Stop'
$script:AllPids = @()
$script:PidStart = @{}

function L([string]$Msg) { Write-Host ("[f3] {0}" -f $Msg) }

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
    Write-Host '[f3] elige exactamente uno: -Dry o -Real'
    exit 2
}

$liveDir = $PSScriptRoot
$runnerPy = Join-Path $liveDir 'f3_partida.py'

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
    Where-Object { $_.ProcessName -like 'DayZ*' -or $_.ProcessName -like 'CrashReporter*' })
if ($foreign.Count) {
    $desc = ($foreign | ForEach-Object { "{0}:{1}" -f $_.ProcessName, $_.Id }) -join ', '
    L ("caja ocupada, no se arranca nada: {0}" -f $desc)
    exit 3
}

if (-not $DayZServerDir -and -not $ServerExe) { throw 'falta -DayZServerDir o -ServerExe' }
if (-not $MissionB1) { throw 'falta -MissionB1 (carpeta de la mision b1 con Expansion)' }
if (-not $ModsRoot) { throw 'falta -ModsRoot (carpeta con @DayZSandbox y @DayZSandbox_Expansion)' }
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
foreach ($p in @($corePbo, $adapterPbo, $serverExe)) {
    if (-not (Test-Path $p)) { throw ("falta {0}: no se lanza" -f $p) }
}
$serverCtl = Join-Path $liveDir 'f2p_server_ctl.ps1'
if (-not (Test-Path $serverCtl)) { throw ("falta {0}" -f $serverCtl) }

New-Item -ItemType Directory -Path $WorkRoot, $ResultsDir -Force | Out-Null
$serverProfile = Join-Path $WorkRoot 'profile-server'
$missionDir = Join-Path $WorkRoot 'mission'
New-Item -ItemType Directory -Path $serverProfile -Force | Out-Null
# Cada intento copia una mision nueva desde la b1 (como run_f2p_partida.ps1).
if (Test-Path $missionDir) { Remove-Item $missionDir -Recurse -Force }
Copy-Item $MissionB1 $missionDir -Recurse
$missionPath = Join-Path $missionDir 'mpmissions\dayzOffline.chernarusplus'
$serverCfg = Join-Path $missionDir 'server\serverDZ.cfg'

$modsWith = (@($expMods) + @((Join-Path $ModsRoot '@DayZSandbox'), (Join-Path $ModsRoot '@DayZSandbox_Expansion'))) -join ';'
$modsWithout = (@($expMods) + @((Join-Path $ModsRoot '@DayZSandbox'))) -join ';'
$srvArgsWith = "-server `"-config=$serverCfg`" `"-profiles=$serverProfile`" `"-mission=$missionPath`" `"-mod=$modsWith`" -port=$Port -dologs -adminlog -freezecheck"
$srvArgsWithout = "-server `"-config=$serverCfg`" `"-profiles=$serverProfile`" `"-mission=$missionPath`" `"-mod=$modsWithout`" -port=$Port -dologs -adminlog -freezecheck"

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$out = Join-Path $ResultsDir ("f3-" + $stamp)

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
                  '--server-args-with', $srvArgsWith.Replace('"', '\"'),
                  '--server-args-without', $srvArgsWithout.Replace('"', '\"'),
                  '--mod-with', $modsWith, '--mod-without', $modsWithout,
                  '--working-dir', $serverBase, '--server-profile', $serverProfile,
                  '--core-pbo', $corePbo, '--adapter-pbo', $adapterPbo,
                  '--port', [string]$Port)
    if ($gitHead) { $orchArgs += @('--git-head', $gitHead) }
    if ($gitDirty) { $orchArgs += '--git-dirty' }
    & $Python @orchArgs
    $orchRc = $LASTEXITCODE
    L ("real: runner salio con {0}; evidencia en {1}" -f $orchRc, $out)
    $pidsFinal = Join-Path $WorkRoot 'f3_pids_final.json'
    if (Test-Path $pidsFinal) {
        $pf = Get-Content $pidsFinal -Raw | ConvertFrom-Json
        if ($pf.server.pid) { RegisterOwn ([int]$pf.server.pid) }
    }
    exit $orchRc
}
finally {
    CloseOwn
}
