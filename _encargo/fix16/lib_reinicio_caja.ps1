# Reinicio de la caja tras una caida al cerrar (22-nov). La carga run_diag_spersist.ps1 con dot-source y la prueba
# aislada del filtro (prueba_filtro_crashreporter.ps1). Usa del que la carga: L, CloseOwn, $script:AllPids,
# $script:PidStart y $script:Port.
# Motivo: el motor se cae al cerrar si queda un callback REST de script pendiente (A/B de F2, 22-nov: 4 de 5
# arranques con T3 y 3 de 5 con la base; tambien en la sonda de S-mapa). El CrashReporter hijo hereda los sockets
# del servidor caido (partida 2 del 16-nov: 2602 y 2604 tomados), asi que rearrancar en el mismo puerto puede fallar.
# Condiciones de la principal (22-nov): solo CrashReporter hijos de PID propios y arrancados despues que su padre;
# WM_CLOSE sin enviar el informe; si no cierra en un tiempo acotado, no se mata: se anota y se sigue; espera acotada
# a que la base y base+2 queden libres y, si no, otra base libre, con la vieja, la nueva y el motivo en el log.

# CrashReporter.exe hijos de un PID propio. Devuelve los elegidos; anota los que ve y no elige, y por que.
function OwnCrashReporters([string]$Paso) {
  $elegidos = @()
  foreach ($cr in @(Get-CimInstance Win32_Process -Filter "Name='CrashReporter.exe'" -ErrorAction SilentlyContinue)) {
    $crPid = [int]$cr.ProcessId
    $parent = [int]$cr.ParentProcessId
    if ($script:AllPids -notcontains $parent) { L "${Paso}: CrashReporter pid $crPid (padre $parent) no es hijo de un proceso propio: no se toca"; continue }
    if (-not $script:PidStart.ContainsKey($parent)) { L "${Paso}: CrashReporter pid $crPid (padre $parent) sin hora de arranque del padre registrada: no se toca"; continue }
    $crStart = $null
    if ($cr.CreationDate -is [datetime]) { $crStart = $cr.CreationDate }
    else { try { $crStart = [Management.ManagementDateTimeConverter]::ToDateTime([string]$cr.CreationDate) } catch { $crStart = $null } }
    if ($null -eq $crStart) { L "${Paso}: CrashReporter pid $crPid (padre $parent) sin hora de arranque legible: no se toca"; continue }
    if ($crStart -le $script:PidStart[$parent]) { L "${Paso}: CrashReporter pid $crPid (padre $parent) arranco antes que el proceso propio con ese pid ($($crStart.ToString('HH:mm:ss.fff')) <= $($script:PidStart[$parent].ToString('HH:mm:ss.fff'))): pid reutilizado, no se toca"; continue }
    $elegidos += $cr
  }
  return ,$elegidos
}

# Cierra por WM_CLOSE (sin enviar nada) los CrashReporter hijos de PID propios. CloseOwn espera acotada (30 s para
# no-servidor); un CrashReporter no se mata (nombre distinto de DayZDiag_x64). Devuelve cuantos encontro.
function CloseOwnCrashReporters([string]$Paso) {
  $crs = OwnCrashReporters $Paso
  foreach ($cr in $crs) {
    # En seco CloseOwn para con Stop-Process (peers falsos); a un CrashReporter no se le mata nunca: solo se anota.
    if ($Dry) { L "${Paso}: (seco) CrashReporter pid $([int]$cr.ProcessId), hijo del pid propio $([int]$cr.ParentProcessId): se cerraria por WM_CLOSE"; continue }
    L "${Paso}: $(CloseOwn ([int]$cr.ProcessId) "CrashReporter del pid propio $([int]$cr.ParentProcessId)" 'CrashReporter')"
  }
  if ($crs.Count -eq 0) { L "${Paso}: ningun CrashReporter hijo de un proceso propio" }
  return $crs.Count
}

function UdpPortsInUse {
  return @(Get-NetUDPEndpoint -ErrorAction SilentlyContinue | ForEach-Object { [int]$_.LocalPort })
}

# Antes de rearrancar: espera acotada a que $script:Port y $script:Port+2 queden libres. Si no, otra base de la misma
# lista que la eleccion inicial con base, base+1 y base+2 libres; servidor y cliente usan los dos $Port. Devuelve
# $true si queda una base usable.
function EnsureServerPortsFree([string]$Paso, [int]$EsperaS = 30) {
  $vieja = [int]$script:Port
  $sw = [Diagnostics.Stopwatch]::StartNew()
  do {
    $usados = UdpPortsInUse
    if (($usados -notcontains $vieja) -and ($usados -notcontains ($vieja + 2))) {
      L ("${Paso}: puertos $vieja y $($vieja + 2) libres ({0:N1} s)" -f $sw.Elapsed.TotalSeconds)
      return $true
    }
    Start-Sleep -Seconds 1
  } while ($sw.Elapsed.TotalSeconds -lt $EsperaS)
  $usados = UdpPortsInUse
  $tomados = @(($vieja, ($vieja + 2)) | Where-Object { $usados -contains $_ })
  foreach ($cand in 2702, 2802, 2902, 3002, 3102, 3202, 3302) {
    if ($cand -eq $vieja) { continue }
    if (($usados -notcontains $cand) -and ($usados -notcontains ($cand + 1)) -and ($usados -notcontains ($cand + 2))) {
      $script:Port = $cand
      L "${Paso}: cambio de puerto base $vieja -> $cand (motivo: $($tomados -join ' y ') seguian tomados tras $EsperaS s)"
      return $true
    }
  }
  L "${Paso}: AVISO: $($tomados -join ' y ') siguen tomados tras $EsperaS s y no hay otra base libre: se rearranca en $vieja"
  return $false
}
