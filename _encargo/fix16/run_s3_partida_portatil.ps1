#Requires -Version 5.1
# PARTIDA DIAG de S3 en el PORTATIL (DESKTOP-L49Q27C), con Expansion: m1_gate spike S3 --both --build diag --part run
# --pbo <PBO> --evidence <Ev> --server-profile <S> --client-profile <C> --peer-timeout 600, con DSBX_QA_EXP_PBO=<PBO de
# Expansion> y servidor y cliente DayZDiag (brief S3 :251-252). Calco del lanzador de S-tiempo (ee86a40) adaptado a S3
# (e54e3be). A diferencia de S-tiempo, S3 SI tiene pasos de operador: el runner pide por AWAITING_OPERATOR.json
# (f03_common.await_operator) reiniciar el servidor sin Expansion (S8_restart_no_expansion) y con Expansion
# (S9_restore_expansion, y S0_ensure_expansion si al empezar no hay backend). Este lanzador los hace solo: cierra SU
# servidor por WM_CLOSE, cierra los CrashReporter hijos, espera los puertos y arranca otro servidor con el modset
# pedido; el cliente sigue vivo (s3_run.py:296). El paso lo cierra el runner al ver el hello del servidor nuevo
# (s3_run.py:310-328): este lanzador no escribe OPERATOR_DONE.
# Corre desde la carpeta del paquete ($PSScriptRoot; en el portatil C:\dsbx-m1\s3_partida_e54e3be\). Sin rutas de
# Willy, sin lease de GPU, sin AddonBuilder y sin modificar el repo git.
#
# Lo que lleva el paquete (todo comprobado contra manifiesto.sha256 antes de hacer nada):
#   dsbx\                 clon superficial del repo en e54e3be (claude/s3-impl24), con su .git. El runner necesita
#                         git: lee git_head y git_dirty (gate_core.py; en diag, git_dirty distinto de false da
#                         INCONCLUSO) y los sellos en el commit (f03_common.compute_probe_stamp_at_commit y
#                         s3_eval.compute_exp_stamp_at_commit). Este lanzador solo LEE con git (rev-parse y status).
#   mods\@DayZSandbox_QA\Addons\DayZSandbox_QA.pbo                       nucleo sellado (dad5d0ec1756237e).
#   mods\@DayZSandbox_QA_Expansion\Addons\DayZSandbox_QA_Expansion.pbo   adaptador sellado (43c11f56bacdbbf6).
#   b1\                   la mision b1 ya preparada (Rag en vez de BandageDressing, CE callado, sin storage_* ni
#                         dayz_mcp.json*) y SIN las patrullas de Expansion (AIPatrolSettings "Enabled": 0).
#   lib_reinicio_caja.ps1                            cierre de CrashReporter hijos propios sin enviar nada y puertos.
#   comprobar_compilacion_dayzdiag.ps1 y fixtures\compilacion\*   comprobacion de compilacion (smapa-scam v2).
#   herramientas\dependencias.py y fixtures\*.RPT    de la sonda combinada v4 (dsbx-m1-sonda-combinada.zip).
# Del portatil: DayZDiag y los cinco mods del Workshop (CF, Dabs Framework, Expansion Core, Animations y AI).
#
# -mod= (en este orden, como compilar-portatil-exp y la sonda v11): CF 1559212036, Dabs Framework 2545327648, Expansion
#   Core 2291785308, Expansion Animations 2793893086, Expansion AI 2792982069, @DayZSandbox_QA, @DayZSandbox_QA_Expansion.
#   El cliente siempre con ese -mod=. El servidor sin Expansion (S8) solo con @DayZSandbox_QA (brief S3 :153).
#
# -Previa (obligatoria antes de cada real; no abre DayZ): pasos 1-6 de la real hasta justo antes de abrir DayZ y la
#   comprobacion previa: sellos de los dos PBO, requiredAddons de los dos -mod= (con y sin Expansion; dependencias.py),
#   rutas y configuraciones de la mision copiada (patrullas apagadas incluidas), Python (version y arranque de
#   m1_gate.py --help), git, puertos, el detector de bloqueos sobre los tres RPT de fixtures\ (corta en la linea 687 del
#   de la v2 y en ningun sitio de los otros dos), los cuatro casos del atasco y el mapa de acciones del operador.
#   La real y el seco hacen la misma comprobacion; en real, si falla, no se abre DayZ (salida 20).
# Detector de bloqueos (copia de la sonda combinada v4: ClasificarRpt y EsAtasco tal cual), en marcha durante la real
#   sobre el servidor (cada uno de los que arranca) y el cliente. Solo corta ante "requires addon" en un RPT, el dialogo
#   "Compile error" o un atasco al arrancar (a los 180 s sin "[DSBX_QA] config" y con el script log quieto 60 s): cierra
#   lo suyo por WM_CLOSE y sale con 12. Los demas "Warning Message:" solo se cuentan. Sin -freezecheck, como la v4.
#
# Real (solo con el OK de Guillermo):
#   1. paquete contra el manifiesto; Python; git (HEAD = e54e3be y arbol limpio); DayZDiag;
#   2. caja: ningun DayZ* (lanzadores incluidos) ni CrashReporter, una base UDP libre (base y base+2) y Steam abierto;
#   3. mision desechable en run_<UTC>\b1 copiada de b1\ y comprobada contra el manifiesto, y comprobacion previa;
#   4. runner m1_gate (--build diag --part run --peer-timeout 600); cuando escribe las dos configs, arranca servidor y
#      cliente DayZDiag por WMI (un DayZ arrancado desde las shells de la app no encuentra Steam);
#   5. espera hasta que acabe el runner (tope -MaxMin), atendiendo los reinicios del operador y vigilando errores de
#      Steam (salida 8) y bloqueos (salida 12);
#   6. cierra SOLO sus PID por WM_CLOSE comparando la hora de arranque, y los CrashReporter hijos sin enviar nada;
#   7. resultados en <Resultados>\s3_partida_e54e3be_<UTC>\ y su zip con .sha256; al final, las lineas de Steam.
# -Dry: todo el lanzador salvo arrancar DayZ: corre m1_gate spike S3 --both --build offline --part run --pbo <PBO> con
#   sus peers falsos propios (fake_peer.py + fake_ext_actor.py; en offline los reinicios los simula el runner,
#   s3_run.py:319, y AWAITING_OPERATOR.json no se escribe), comprobando VEREDICTO parte run: PASA e identidad e54e3be
#   con git_dirty False y los dos sellos.
#
# Salida: 0 real: el runner termino solo y hay zip de resultados (el veredicto va en evidence\run\verdict.json y se
#   imprime; el agregado del spike sale INCONCLUSO porque solo se juega la parte run, brief S3 :516); seco correcto.
#   1 seco con fallos. 3 hay DayZ* o CrashReporter abiertos: no se lanzo. 5 paquete, git, Python, mision o DayZDiag
#   mal: no se lanzo. 6 sin base UDP libre. 7 Steam no esta abierto. 8 errores de Steam en los logs: partida parada.
#   9 partida cortada (tope, configs o excepcion; el motivo sale antes). 10 el runner termino pero fallo el zip de
#   resultados. 12 bloqueo de DayZ (requires addon, Compile error o atasco): cerrado lo suyo por WM_CLOSE. 20 la
#   comprobacion previa fallo: no se abre DayZ. -Previa sale con 0 (compila: en real se puede lanzar), 20 (fallo de
#   la previa) o, si la previa esta bien pero la caja no deja lanzar ahora, con 3, 6 o 7 (sin compilar).
#   -Previa y -Compilar, ademas: 14 errores de compilacion (la real NO se lanza). 15 bloqueo al compilar. 16
#   compilacion inconclusa. 11 queda vivo un proceso propio tras WM_CLOSE. 17 equipo no permitido. -Compilar con el
#   paquete, Python, git o la mision mal: 5.
# e54e3be: COMPROBACION DE COMPILACION (comprobar_compilacion_dayzdiag.ps1, la pieza de smapa-scam v2 y S-perf 4ed9146,
#   mismo sha256) como ULTIMO paso de -Previa, y suelta con -Compilar (pasos 1-6 y la compilacion, sin el resto de la
#   previa). Arranca SOLO el servidor DayZDiag por WMI con el -mod= con Expansion, la mision copiada y el serverDZ.cfg de
#   la real, en un perfil propio (run_<UTC>\profiles\compilar); espera a "Module: Mission" en el script log o a un error
#   de compilacion, y cierra SOLO su PID por WM_CLOSE comparando la hora de arranque. Resultados en
#   <resultados>\compilacion\. Solo corre en DESKTOP-L49Q27C (en otro equipo sale 17 sin abrir DayZ). Por eso -Previa
#   ya SI abre DayZ (solo el servidor, 1-2 min) y lleva el mismo OK que la real.
param([switch]$Dry, [switch]$Previa, [switch]$Compilar, [int]$CompilarMaxMin = 6, [int]$MaxMin = 90, [string]$Resultados = 'C:\dsbx-m1\resultados',
      [string]$Python = (Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\python.exe'),
      [string]$DayZDir = 'C:\Program Files (x86)\Steam\steamapps\common\DayZ')
$ErrorActionPreference = 'Continue'
# Ojo: PowerShell no distingue mayusculas: $S, $C, $Py y $Pkg no se reutilizan con otro sentido.
$Pkg = $PSScriptRoot
if (-not $Pkg) { $Pkg = Split-Path -Parent $MyInvocation.MyCommand.Path }
$CommitEsperado = 'e54e3be8d8a2149a7e67de126fe3c387a183995b'
$SelloEsperado = 'dad5d0ec1756237e'
$SelloExpEsperado = '43c11f56bacdbbf6'
$Corto = $CommitEsperado.Substring(0, 7)
$Real = -not ($Dry -or $Previa -or $Compilar)
$SinRunners = $Previa -or $Compilar
$CompilarPs1 = "$Pkg\comprobar_compilacion_dayzdiag.ps1"
$FixCompilar = "$Pkg\fixtures\compilacion"
$script:CompRc = $null; $script:CompRes = ''
$Tree = "$Pkg\dsbx"
$DZ = "$Tree\DayZSandbox_dev"
$Py = $Python
$LibReinicio = "$Pkg\lib_reinicio_caja.ps1"
$B1src = "$Pkg\b1"
$ModDir = "$Pkg\mods\@DayZSandbox_QA"
$PboPath = "$ModDir\Addons\DayZSandbox_QA.pbo"
$ModDirExp = "$Pkg\mods\@DayZSandbox_QA_Expansion"
$PboExpPath = "$ModDirExp\Addons\DayZSandbox_QA_Expansion.pbo"
# Workshop del portatil, en el orden de compilar-portatil-exp (run_compilar_portatil_exp.ps1:49-51) y de la sonda v11.
$Wk = 'C:\Program Files (x86)\Steam\steamapps\workshop\content\221100'
$ModsWk = @("$Wk\1559212036", "$Wk\2545327648", "$Wk\2291785308", "$Wk\2793893086", "$Wk\2792982069")
$ModListConExp = @($ModsWk) + @($ModDir, $ModDirExp)
$ModListSinExp = @($ModDir)
$ModConExp = $ModListConExp -join ';'
$ModSinExp = $ModListSinExp -join ';'
# Acciones del operador del runner (s3_run.py:317) -> modset del servidor que se arranca.
$AccionModset = @{ 'restart_server_with_expansion' = 'con'; 'restart_server_without_expansion' = 'sin' }
$Manifiesto = "$Pkg\manifiesto.sha256"
$DiagExe = Join-Path $DayZDir 'DayZDiag_x64.exe'
$Port = 0  # se elige en las comprobaciones previas (primera base con base y base+2 sin endpoint UDP)
$Utc = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$Sufijo = if ($Compilar) { "${Utc}_compilar" } elseif ($Previa) { "${Utc}_previa" } elseif ($Dry) { "${Utc}_seco" } else { $Utc }
$ResDir = Join-Path $Resultados "s3_partida_${Corto}_$Sufijo"
$Out = Join-Path $Pkg "run_$Sufijo"
$S = "$Out\profiles\server"; $C = "$Out\profiles\client"
$B1 = "$Out\b1"
$Mission = "$B1\mpmissions\dayzOffline.chernarusplus"
$ServerWaitS = 120
New-Item -ItemType Directory -Force $ResDir, $Out, $S, $C | Out-Null
$ResDir = (Resolve-Path -LiteralPath $ResDir).Path
$ZipRes = "$ResDir.zip"
$Ev = "$ResDir\evidence"
$PartDir = "$Ev\run"
$Log = "$ResDir\run.log"

# ------------------------------------------------------------------ registro (UTF-8 sin BOM, LF)
$script:Utf8SinBom = New-Object System.Text.UTF8Encoding($false)
function EscribirLF([string]$Path, [string]$Texto, [switch]$Anadir) {
  $t = ($Texto -replace "`r`n", "`n")
  if (-not $t.EndsWith("`n")) { $t = $t + "`n" }
  if ($Anadir) { [System.IO.File]::AppendAllText($Path, $t, $script:Utf8SinBom) } else { [System.IO.File]::WriteAllText($Path, $t, $script:Utf8SinBom) }
}
$script:LogAbierto = $true
function L([string]$m) {
  $line = "$(Get-Date -Format 'HH:mm:ss.fff') $m"
  if ($script:LogAbierto) { EscribirLF $Log $line -Anadir }
  Write-Host $line
}
function P([string]$m) { Write-Host "$(Get-Date -Format 'HH:mm:ss.fff') $m" }

# ------------------------------------------------------------------ ventanas, WMI y procesos
# Ventanas de un PID y WM_CLOSE (mismo tipo que S-persist y compilar-portatil).
if (-not ('DsbxPartWin' -as [type])) {
  Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class DsbxPartWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  public static List<IntPtr> WindowsOf(uint pid) {
    var list = new List<IntPtr>();
    EnumWindows((h, l) => { uint p; GetWindowThreadProcessId(h, out p); if (p == pid && IsWindowVisible(h)) list.Add(h); return true; }, IntPtr.Zero);
    return list;
  }
  public static string Clase(IntPtr h) { var sb = new StringBuilder(256); GetClassName(h, sb, 256); return sb.ToString(); }
  public static string Titulo(IntPtr h) { var sb = new StringBuilder(256); GetWindowText(h, sb, 256); return sb.ToString(); }
}
'@
}

# Win32_Process.Create por CIM, carpeta de trabajo la del juego (un DayZ desde las shells de la app no ve Steam).
function Start-DayZViaWmi([string]$ArgLine) {
  $cmd = '"' + $DiagExe + '" ' + $ArgLine
  $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd; CurrentDirectory = $DayZDir }
  if ($r.ReturnValue -ne 0) { throw "Win32_Process.Create returned $($r.ReturnValue)" }
  [pscustomobject]@{ pid = [int]$r.ProcessId; command = $cmd }
}

# Comillas solo si hacen falta (Start-Process de PS 5.1 junta los argumentos con espacios sin entrecomillarlos).
function Q([string]$a) {
  if ($a -eq '') { return '""' }
  if ($a -match '[\s"]') { return '"' + ($a -replace '"', '\"') + '"' }
  return $a
}

# Ejecuta y espera un proceso corto, con stdout y stderr por separado (sin los ErrorRecord de 2>&1 en PS 5.1).
function Ejecutar([string]$Exe, [string[]]$Argumentos, [string]$Dir = '') {
  try {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = (@($Argumentos | ForEach-Object { Q $_ }) -join ' ')
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    if ($Dir) { $psi.WorkingDirectory = $Dir }
    $pr = [System.Diagnostics.Process]::Start($psi)
    $to = $pr.StandardOutput.ReadToEndAsync(); $te = $pr.StandardError.ReadToEndAsync()
    $pr.WaitForExit()
    return [pscustomobject]@{ rc = $pr.ExitCode; out = $to.Result; err = $te.Result }
  } catch {
    return [pscustomobject]@{ rc = -1; out = ''; err = "no se pudo ejecutar ${Exe}: $($_.Exception.Message)" }
  }
}

$script:SrvPid = 0; $script:CliPid = 0; $script:AllPids = @(); $script:N = 0; $script:NC = 0
$script:Mod = $ModConExp; $script:ModServidor = $ModConExp; $script:Head = ''
$script:Operador = @{}; $script:OperadorHechos = 0; $script:OperadorSinHacer = 0; $script:AccionesDesconocidas = 0
# Identidad de los procesos propios: pid -> hora de arranque (un pid reutilizado por otro proceso no se toca).
$script:PidStart = @{}

function RegisterOwn([int]$ProcessId) {
  if (-not $ProcessId) { return }
  for ($i = 0; $i -lt 10 -and -not $script:PidStart.ContainsKey($ProcessId); $i++) {
    try { $script:PidStart[$ProcessId] = (Get-Process -Id $ProcessId -ErrorAction Stop).StartTime } catch { Start-Sleep -Milliseconds 200 }
  }
  if (-not $script:PidStart.ContainsKey($ProcessId)) { L "AVISO: no pude leer la hora de arranque del pid $ProcessId; el cierre no lo tocara" }
  $script:AllPids += $ProcessId
}

# $true solo si el proceso es el que lanzamos (pid registrado y misma hora de arranque). Un pid no registrado
# (el CrashReporter hijo) solo vale con el nombre esperado.
function IsOwnProcess([int]$ProcessId, $Proc, [string]$ExpectName = '') {
  if (-not $Proc) { return $false }
  if ($script:PidStart.ContainsKey($ProcessId)) {
    $st = $null
    try { $st = $Proc.StartTime } catch { $st = $null }
    if ($null -eq $st) { return $false }
    return ([math]::Abs(($st - $script:PidStart[$ProcessId]).TotalSeconds) -lt 1.0)
  }
  return ($ExpectName -ne '' -and $Proc.ProcessName -eq $ExpectName)
}

# WM_CLOSE a un PID propio; espera acotada; si sigue vivo y es DayZDiag_x64 propio, CloseMainWindow y Stop-Process de ESE pid.
function CloseOwnWaitS([string]$What) {
  if ($What -eq 'servidor') { return 60 }
  return 30
}

function CloseOwn([int]$ProcessId, [string]$What, [string]$ExpectName = '') {
  $pr = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
  if (-not $pr) { return "$What pid $ProcessId ya no estaba" }
  if (-not (IsOwnProcess $ProcessId $pr $ExpectName)) { return "$What pid $ProcessId ya no es nuestro (ahora $($pr.ProcessName)): no se toca" }
  $espera = CloseOwnWaitS $What
  foreach ($h in [DsbxPartWin]::WindowsOf([uint32]$ProcessId)) { [void][DsbxPartWin]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) }
  $nWait = [math]::Ceiling($espera / 0.5)
  for ($i = 0; $i -lt $nWait; $i++) { Start-Sleep -Milliseconds 500; if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { return "$What pid $ProcessId cerrado por WM_CLOSE" } }
  $pr2 = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
  if (-not $pr2) { return "$What pid $ProcessId cerrado por WM_CLOSE" }
  if (-not (IsOwnProcess $ProcessId $pr2 $ExpectName)) { return "$What pid $ProcessId ya no es nuestro tras WM_CLOSE: no se toca" }
  if ($pr2.ProcessName -ne 'DayZDiag_x64') { return "$What pid $ProcessId SIGUE VIVO tras WM_CLOSE (nombre $($pr2.ProcessName): no se mata)" }
  try { [void]$pr2.CloseMainWindow() } catch { }
  Start-Sleep -Seconds 5
  if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { return "$What pid $ProcessId cerrado por CloseMainWindow" }
  $pr3 = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
  if (-not $pr3) { return "$What pid $ProcessId cerrado por CloseMainWindow" }
  if (-not (IsOwnProcess $ProcessId $pr3 $ExpectName)) { return "$What pid $ProcessId ya no es nuestro antes de Stop-Process: no se toca" }
  if ($pr3.ProcessName -ne 'DayZDiag_x64') { return "$What pid $ProcessId SIGUE VIVO (nombre $($pr3.ProcessName): no se mata)" }
  Stop-Process -Id $ProcessId -ErrorAction SilentlyContinue
  $linea = "cierre_forzado_pid=$ProcessId motivo=sin_respuesta_wm_close espera_s=$espera"
  L $linea
  if ($Ev) {
    $jf = Join-Path $Ev 'cierre_forzado.json'
    $json = '{"pid":' + $ProcessId + ',"motivo":"sin_respuesta_wm_close","espera_s":' + $espera + ',"what":"' + $What + '"}'
    Set-Content -Path $jf -Value $json -Encoding ascii
  }
  if (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) { return "$What pid $ProcessId SIGUE VIVO tras cierre forzado ($linea)" }
  return "$What pid $ProcessId cerrado forzado ($linea)"
}

# Dialogo modal "Compile error" del motor (Anular/Reintentar/Omitir, no atiende WM_CLOSE): lee su texto, pulsa Anular
# (WM_COMMAND IDABORT) y devuelve el mensaje; si no, $null. Solo en real.
function CompileErrorOf([int]$ProcessId) {
  if ($Dry -or -not $ProcessId) { return $null }
  $pr = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
  if (-not (IsOwnProcess $ProcessId $pr)) { return $null }
  if (-not $pr -or $pr.MainWindowTitle -ne 'Compile error') { return $null }
  $msg = ''
  try {
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes -ErrorAction SilentlyContinue
    $el = [System.Windows.Automation.AutomationElement]::FromHandle($pr.MainWindowHandle)
    $all = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($e in $all) { if ($e.Current.ClassName -eq 'Static') { $msg += $e.Current.Name + ' ' } }
  } catch { $msg = '(no pude leer el dialogo)' }
  [void][DsbxPartWin]::PostMessage($pr.MainWindowHandle, 0x0111, [IntPtr]3, [IntPtr]::Zero)
  for ($i = 0; $i -lt 40; $i++) { Start-Sleep -Milliseconds 500; if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { break } }
  return ($msg -replace '\s+', ' ').Trim()
}

# ------------------------------------------------------------------ Steam
# Lineas que hablan de Steam: "steam" sin contar las rutas (\Steam\ y steamapps salen en cada carga de un PBO).
$PatronSteam = '(?i)(?<![\\/])steam(?!apps)(?![\\/])'
# Error de Steam: linea de Steam con palabra de fallo, o kick de autenticacion de Steam (EClientKicked AUTH_* o STEAM_AUTH).
$PatronFalloSteam = '(?i)(fail|error|not\s+running|not\s+logged|not\s+connected|denied|kick|invalid|unable|cannot|can''t|could\s+not|banned|\bban\b|elsewhere|another\s+computer|licen[cs]e|expired|timeout|timed\s+out)'
$PatronAuthSteam = '(?i)\b0x000400[ABC][0-9A-F]\b|STEAM_AUTH'
$script:LecturaOff = @{}; $script:LecturaResto = @{}
$script:SteamErrores = @(); $script:SteamParada = $false

# Lineas completas nuevas de un log que DayZ tiene abierto (FileShare ReadWrite|Delete, sin bloquearlo).
function LineasNuevas([string]$Path) {
  if (-not $script:LecturaOff.ContainsKey($Path)) { $script:LecturaOff[$Path] = [long]0; $script:LecturaResto[$Path] = '' }
  $fs = $null
  try {
    $share = [System.IO.FileShare]([System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete)
    $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, $share)
    $off = [long]$script:LecturaOff[$Path]
    if ($fs.Length -le $off) { return @() }
    [void]$fs.Seek($off, [System.IO.SeekOrigin]::Begin)
    $n = [int]($fs.Length - $off)
    $buf = New-Object byte[] $n
    $leidos = $fs.Read($buf, 0, $n)
    $script:LecturaOff[$Path] = $off + $leidos
    $txt = $script:LecturaResto[$Path] + [System.Text.Encoding]::UTF8.GetString($buf, 0, $leidos)
    $corte = $txt.LastIndexOf("`n")
    if ($corte -lt 0) { $script:LecturaResto[$Path] = $txt; return @() }
    $script:LecturaResto[$Path] = $txt.Substring($corte + 1)
    return @($txt.Substring(0, $corte + 1) -split "`r?`n" | Where-Object { $_ -ne '' })
  } catch { return @() } finally { if ($fs) { $fs.Dispose() } }
}

function EsErrorSteam([string]$Linea) {
  return ((($Linea -match $PatronSteam) -and ($Linea -match $PatronFalloSteam)) -or ($Linea -match $PatronAuthSteam))
}

# ------------------------------------------------------------------ detector de bloqueos (copia de la sonda combinada v4)
# ClasificarRpt y EsAtasco son los de run_sonda_combinada_portatil.ps1 (v4, 24-nov) tal cual, con sus umbrales.
$AtascoArranqueS = 180
$AtascoQuietoS = 60
$MarcaInicio = '[DSBX_QA] config'

# Clasifica lo nuevo del RPT. Corta solo ante "requires addon"; los demas "Warning Message:" se cuentan y no cortan.
function ClasificarRpt([string]$Trozo) {
  $res = @{ corta = $null; linea = 0; avisos = 0; ejemplos = @() }
  $n = 0
  foreach ($ln in ($Trozo -split "`n")) {
    $n = $n + 1
    if ($ln -match 'requires addon') { $res.corta = $ln.Trim(); $res.linea = $n; return $res }
    if ($ln -match 'Warning Message:') {
      $res.avisos = $res.avisos + 1
      if ($res.ejemplos.Count -lt 3) { $res.ejemplos += $ln.Trim() }
    }
  }
  return $res
}

# Atasco al arrancar: pasados $AtascoArranqueS del arranque, sin la linea INICIO de la sonda y con el script log sin
# crecer desde hace $AtascoQuietoS.
function EsAtasco([double]$SegArranque, [bool]$Inicio, [double]$SegSinCrecer) {
  return ($SegArranque -ge $AtascoArranqueS -and -not $Inicio -and $SegSinCrecer -ge $AtascoQuietoS)
}

# Ventanas visibles de un PID propio: titulo, clase y el texto de las de clase #32770. Solo lee (VentanasDe de la v4).
function VentanasDe([int]$ProcessId) {
  $out = @()
  $pr = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
  if (-not (IsOwnProcess $ProcessId $pr)) { return 'pid ya no vive o no es nuestro' }
  foreach ($h in [DsbxPartWin]::WindowsOf([uint32]$ProcessId)) {
    $cls = [DsbxPartWin]::Clase($h)
    $tit = [DsbxPartWin]::Titulo($h)
    $msg = ''
    if ($cls -eq '#32770') {
      try {
        Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes -ErrorAction SilentlyContinue
        $el = [System.Windows.Automation.AutomationElement]::FromHandle($h)
        $all = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($elem in $all) { if ($elem.Current.ClassName -eq 'Static') { $msg += $elem.Current.Name + ' ' } }
      } catch { $msg = '(no pude leer la ventana)' }
    }
    $txt = "ventana '$tit' clase $cls"
    if ($msg) { $txt = $txt + ': ' + (($msg -replace '\s+', ' ').Trim()) }
    if ($txt.Length -gt 300) { $txt = $txt.Substring(0, 300) }
    $out += $txt
  }
  if (-not $out.Count) { return 'sin ventanas visibles' }
  return ($out -join ' | ')
}

$script:Vigilados = @{}   # pid -> @{ rol; perfil; inicio }: los DayZ propios que vigila el detector (solo en real)
$script:LogInicio = @{}   # script log -> $true en cuanto sale la linea de inicio de la sonda
$script:LogCrece = @{}    # log -> ultima vez que crecio
$script:AvisosRpt = 0
$script:Bloqueo = ''      # motivo del corte del detector (salida 12)

function Vigilado([int]$ProcessId, [string]$Rol, [string]$Perfil) {
  if (-not $Real -or -not $ProcessId) { return }
  $t = Get-Date
  if ($script:PidStart.ContainsKey($ProcessId)) { $t = $script:PidStart[$ProcessId] }
  $script:Vigilados[$ProcessId] = @{ rol = $Rol; perfil = $Perfil; inicio = $t }
}

# Lee una sola vez lo nuevo de cada RPT y script log de cliente y servidor y lo pasa por los filtros: errores de Steam,
# "requires addon" (ClasificarRpt) y la linea de inicio de la sonda. Devuelve cuantos errores de Steam nuevos hay.
function RevisarLogs([string]$Momento) {
  $nuevos = @()
  $roles = [ordered]@{ cliente = $C; servidor = $S }
  foreach ($rol in $roles.Keys) {
    $dirRol = $roles[$rol]
    if (-not (Test-Path -LiteralPath $dirRol)) { continue }
    foreach ($f in @(Get-ChildItem -LiteralPath $dirRol -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -like 'script_*.log' -or $_.Name -like '*.RPT' })) {
      $lineas = @(LineasNuevas $f.FullName)
      if (-not $lineas.Count) { continue }
      $script:LogCrece[$f.FullName] = Get-Date
      foreach ($lin in $lineas) { if (EsErrorSteam $lin) { $nuevos += "$rol $($f.Name): $($lin.Trim())" } }
      if ($f.Name -like '*.RPT') {
        $cl = ClasificarRpt ($lineas -join "`n")
        if ($cl.avisos -gt 0 -and $script:AvisosRpt -eq 0) { foreach ($x in $cl.ejemplos) { L "aviso del motor en el RPT de $rol (no corta): $x" } }
        $script:AvisosRpt = $script:AvisosRpt + $cl.avisos
        if ($cl.corta -and -not $script:Bloqueo) { $script:Bloqueo = "requires addon en el RPT de $rol ($($f.Name)): $($cl.corta)" }
      } elseif (-not $script:LogInicio.ContainsKey($f.FullName)) {
        if (@($lineas | Where-Object { $_.Contains($MarcaInicio) }).Count) { $script:LogInicio[$f.FullName] = $true; L "${rol}: linea de inicio de la sonda en $($f.Name)" }
      }
    }
  }
  foreach ($x in $nuevos) { L "STEAM ($Momento): $x" }
  $script:SteamErrores += $nuevos
  return $nuevos.Count
}

# Detector durante la real: errores de Steam (salida 8) y bloqueos de los DayZ propios vivos (salida 12: requires
# addon, Compile error o atasco). Si corta, lanza una excepcion; el finally cierra lo propio por WM_CLOSE.
function Vigilar([string]$Momento) {
  if (-not $Real) { return }
  if ((RevisarLogs $Momento) -gt 0) { $script:SteamParada = $true; throw "errores de Steam en los logs ($Momento)" }
  foreach ($vp in @($script:Vigilados.Keys)) {
    if ($script:Bloqueo) { break }
    $v = $script:Vigilados[$vp]
    if (-not (IsOwnProcess $vp (Get-Process -Id $vp -ErrorAction SilentlyContinue))) { continue }
    $ce = CompileErrorOf $vp
    if ($ce) { EscribirLF "$ResDir\compile_error.txt" $ce -Anadir; $script:Bloqueo = "Compile error en $($v.rol) (pid $vp, Anular pulsado): $ce"; break }
    $sl = Get-ChildItem -LiteralPath $v.perfil -Filter 'script_*.log' -File -ErrorAction SilentlyContinue | Where-Object { $_.CreationTime -ge $v.inicio.AddSeconds(-5) } | Sort-Object CreationTime | Select-Object -Last 1
    $visto = $false
    $tCrece = $v.inicio
    if ($sl) {
      $visto = $script:LogInicio.ContainsKey($sl.FullName)
      if ($script:LogCrece.ContainsKey($sl.FullName)) { $tCrece = $script:LogCrece[$sl.FullName] }
    }
    $seg = ((Get-Date) - $v.inicio).TotalSeconds
    $quieto = ((Get-Date) - $tCrece).TotalSeconds
    if (EsAtasco $seg $visto $quieto) { $script:Bloqueo = "atasco en $($v.rol) (pid $vp): a los $([int]$seg) s del arranque no hay linea de inicio de la sonda y el script log no crece desde hace $([int]$quieto) s" }
  }
  if ($script:Bloqueo) {
    L "BLOQUEO ($Momento): $($script:Bloqueo)"
    foreach ($vp in @($script:Vigilados.Keys)) {
      if (IsOwnProcess $vp (Get-Process -Id $vp -ErrorAction SilentlyContinue)) { L "   ventanas de $($script:Vigilados[$vp].rol) (pid $vp): $(VentanasDe $vp)" }
    }
    throw "bloqueo: $($script:Bloqueo)"
  }
}

# ------------------------------------------------------------------ DayZ (solo real)
function StartServer {
  $script:N++
  $srv = Start-DayZViaWmi "-server `"-config=$B1\server\serverDZ.cfg`" `"-profiles=$S`" `"-mission=$Mission`" `"-mod=$($script:ModServidor)`" -port=$($script:Port) -dologs -adminlog"
  $script:SrvPid = [int]$srv.pid
  RegisterOwn $script:SrvPid
  Vigilado $script:SrvPid 'servidor' $S
  $conExp = if ($script:ModServidor -eq $ModConExp) { 'con Expansion' } else { 'SIN Expansion (solo @DayZSandbox_QA)' }
  L "servidor arrancado (n=$($script:N), pid=$($script:SrvPid), puerto $($script:Port), $conExp)"
  L "   $($srv.command)"
}

# Paso de operador del runner (AWAITING_OPERATOR.json, f03_common.py:1212-1226): reinicia SOLO el servidor propio con
# el modset pedido; el cliente sigue vivo (s3_run.py:296). No escribe OPERATOR_DONE: lo cierra el predicado del runner
# con el hello del servidor nuevo (s3_run.py:313-315), con un tope de 300 s desde que publica la peticion.
function AtenderOperador($Req) {
  $acc = [string]$Req.action
  if (-not $AccionModset.ContainsKey($acc)) { $script:AccionesDesconocidas++; L "operador: accion desconocida '$acc' (paso $($Req.step)): no hago nada"; return }
  $sw = [Diagnostics.Stopwatch]::StartNew()
  L "operador: paso $($Req.step) ($acc), pedido $($Req.started_utc), tope $($Req.timeout_s) s; instrucciones: $($Req.instructions)"
  # Como el reinicio de S-persist: 3 s antes de parar, para no cortar un poll a medias del bridge.
  Start-Sleep -Seconds 3
  if ($script:SrvPid) {
    $ce = CompileErrorOf $script:SrvPid
    if ($ce) { L "operador: el servidor tenia el dialogo de compilacion (Anular pulsado): $ce" }
    $m = CloseOwn $script:SrvPid 'servidor'
    L "operador: $m"
    if ($m -like '*SIGUE VIVO*' -or $m -like '*no es nuestro*') { $script:OperadorSinHacer++; L "operador: $($Req.step) SIN HACER: el servidor propio no se cerro; el runner dara operator_timeout"; return }
    $script:Vigilados.Remove($script:SrvPid)
    $script:SrvPid = 0
  }
  $null = CloseOwnCrashReporters $Req.step
  $null = EnsureServerPortsFree $Req.step
  $script:ModServidor = if ($AccionModset[$acc] -eq 'con') { $ModConExp } else { $ModSinExp }
  Start-Sleep -Seconds 3
  StartServer
  $script:OperadorHechos++
  L ("operador: {0} lanzado en {1:N0} s; lo cierra el hello del servidor nuevo" -f $Req.step, $sw.Elapsed.TotalSeconds)
}

# Mira si el runner publico un paso de operador nuevo (clave paso|hora) y lo atiende. Solo en real.
function RevisarOperador {
  if (-not $Real) { return }
  $aw = "$PartDir\AWAITING_OPERATOR.json"
  if (-not (Test-Path -LiteralPath $aw)) { return }
  $req = $null
  try { $req = Get-Content -LiteralPath $aw -Raw -ErrorAction Stop | ConvertFrom-Json } catch { $req = $null }
  if (-not $req) { return }
  $key = "$($req.step)|$($req.started_utc)"
  if ($script:Operador.ContainsKey($key)) { return }
  $script:Operador[$key] = $true
  AtenderOperador $req
}

function StartClient {
  $script:NC++
  $cli = Start-DayZViaWmi "`"-mod=$($script:Mod)`" -connect=127.0.0.1 -port=$($script:Port) `"-profiles=$C`" -name=DSBXQA -window -x=1280 -y=720 -noPause"
  $script:CliPid = [int]$cli.pid
  RegisterOwn $script:CliPid
  Vigilado $script:CliPid 'cliente' $C
  L "cliente arrancado (n=$($script:NC), pid=$($script:CliPid))"
  L "   $($cli.command)"
}

function PlayerConnectedCount {
  $n = 0
  foreach ($f in @(Get-ChildItem -LiteralPath $S -Filter 'script_*.log' -ErrorAction SilentlyContinue)) {
    $n += @(Select-String -LiteralPath $f.FullName -SimpleMatch 'Player connected' -ErrorAction SilentlyContinue).Count
  }
  return $n
}

# Espera en tramos de 5 s con el detector en marcha (Steam y bloqueos; solo real). Corta si el runner ya salio.
function EsperarVigilando([int]$Segundos, [string]$Momento, $DrvProc = $null) {
  if (-not $Real) { Start-Sleep -Seconds $Segundos; return }
  $sw = [Diagnostics.Stopwatch]::StartNew()
  while ($sw.Elapsed.TotalSeconds -lt $Segundos) {
    if ($DrvProc -and $DrvProc.HasExited) { return }
    Start-Sleep -Seconds ([math]::Min(5, [math]::Max(1, [int]($Segundos - $sw.Elapsed.TotalSeconds))))
    Vigilar $Momento
  }
}

# Arranca servidor y espera 120 s antes del cliente; si en 150 s no sale "Player connected", reintenta cliente hasta 3 veces.
function StartBoth($DrvProc = $null) {
  if (-not $script:SrvPid) { StartServer }
  EsperarVigilando $ServerWaitS 'arranque del servidor' $DrvProc
  if ($DrvProc -and $DrvProc.HasExited) { return }
  for ($try = 1; $try -le 3; $try++) {
    $n0 = PlayerConnectedCount
    StartClient
    $connected = $false
    for ($i = 0; $i -lt 30; $i++) {
      if ($DrvProc -and $DrvProc.HasExited) { return }
      Start-Sleep -Seconds 5
      Vigilar "conexion del cliente, intento $try"
      if ((PlayerConnectedCount) -gt $n0) { $connected = $true; break }
    }
    if ($connected) { L "cliente conectado (intento $try)"; return }
    L "el cliente no conecto en 150 s (intento $try): se reinicia"
    if ($script:CliPid) { L (CloseOwn $script:CliPid 'cliente sin conectar'); $script:CliPid = 0 }
    if ($try -lt 3) { Start-Sleep -Seconds 10 }
  }
  L 'el cliente no conecto tras 3 intentos'
}

# ------------------------------------------------------------------ comprobaciones previas (solo lectura)
# Cada fichero del manifiesto ("sha256  ruta/relativa", LF) contra $Raiz (opcionalmente filtrado por $Prefijo).
function ComprobarManifiesto([string]$Raiz = $Pkg, [string]$Prefijo = '') {
  $motivos = @()
  $n = 0
  if (-not (Test-Path -LiteralPath $Manifiesto)) { return @(0, @("falta $Manifiesto")) }
  foreach ($ln in [System.IO.File]::ReadAllLines($Manifiesto)) {
    if (-not $ln.Trim()) { continue }
    $partes = $ln -split '  ', 2
    if ($partes.Count -ne 2) { $motivos += "linea rara en el manifiesto: $ln"; continue }
    $esperado = $partes[0].Trim().ToLower()
    $rel = $partes[1].Trim()
    if ($Prefijo -and -not $rel.StartsWith($Prefijo)) { continue }
    $relLocal = $rel
    if ($Prefijo) { $relLocal = $rel.Substring($Prefijo.Length) }
    $ruta = Join-Path $Raiz ($relLocal -replace '/', '\')
    if (-not (Test-Path -LiteralPath $ruta -PathType Leaf)) { $motivos += "falta $rel"; continue }
    $hh = (Get-FileHash -LiteralPath $ruta -Algorithm SHA256).Hash.ToLower()
    if ($hh -ne $esperado) { $motivos += "sha256 distinto: $rel ($hh, esperado $esperado)" }
    $n++
  }
  return @($n, $motivos)
}

# Procesos DayZ* (lanzadores incluidos) y CrashReporter abiertos. Devuelve los motivos.
function ComprobarProcesos {
  $mot = @()
  $dz = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like 'DayZ*' })
  if ($dz.Count) { $mot += "hay procesos DayZ* abiertos ($(($dz | ForEach-Object { "$($_.ProcessName):$($_.Id)" }) -join ', '))" }
  $cr = @(Get-Process -Name 'CrashReporter' -ErrorAction SilentlyContinue)
  if ($cr.Count) { $mot += "hay CrashReporter abiertos ($(($cr | ForEach-Object { $_.Id }) -join ', '))" }
  return $mot
}

# Procesos, puertos y Steam. Devuelve los motivos por los que NO se lanzaria; elige $script:Port si hay base libre.
function ComprobarCaja {
  $mot = @(ComprobarProcesos)
  $usadosUdp = @(Get-NetUDPEndpoint -ErrorAction SilentlyContinue | ForEach-Object { [int]$_.LocalPort })
  $script:Port = 0
  foreach ($cand in 2702, 2802, 2902, 3002, 3102) { if (($usadosUdp -notcontains $cand) -and ($usadosUdp -notcontains ($cand + 2))) { $script:Port = $cand; break } }
  if (-not $script:Port) { $mot += 'puerto UDP: ninguna base libre entre 2702 y 3102 (base y base+2)' }
  $steam = @(Get-Process -Name 'steam' -ErrorAction SilentlyContinue)
  if (-not $steam.Count) { $mot += 'Steam no esta abierto (DayZDiag lo necesita)' } else { L "Steam abierto (pid $(($steam | ForEach-Object { $_.Id }) -join ', '))" }
  return , $mot
}

# Codigo de salida de la caja: 3 DayZ* o CrashReporter abiertos, 6 puertos, 7 Steam cerrado.
function CodigoCaja($Motivos) {
  $c = 0
  if (@($Motivos).Count) { $c = 7 }
  if (@($Motivos | Where-Object { $_ -like 'puerto*' }).Count) { $c = 6 }
  if (@($Motivos | Where-Object { $_ -like 'hay *' }).Count) { $c = 3 }
  return $c
}

# Comprobacion previa: despues de copiar la mision y antes de abrir DayZ. Sello del PBO, dependencias del -mod=, rutas
# y configuraciones de la mision copiada, Python (import del runner), puertos y el detector de bloqueos sobre fixtures\.
function ComprobacionPrevia {
  $mal = @()
  # 1. El PBO lleva el sello esperado (sin comprimir: el texto de DSBX_QA_Stamp.c esta tal cual).
  $txtPbo = ''; try { $txtPbo = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($PboPath)) } catch { $txtPbo = '' }
  $selloOk = $txtPbo.Contains("const string DSBX_QA_STAMP = `"$SelloEsperado`";")
  L "previa, sello del PBO: $(if ($selloOk) { "$SelloEsperado (commit $CommitEsperado)" } else { "NO cuadra con $SelloEsperado" })"
  if (-not $selloOk) { $mal += 'sello del PBO' }
  $txtPboExp = ''; try { $txtPboExp = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($PboExpPath)) } catch { $txtPboExp = '' }
  $selloExpOk = $txtPboExp.Contains("const string DSBX_QA_EXP_STAMP = `"$SelloExpEsperado`";")
  L "previa, sello del PBO de Expansion: $(if ($selloExpOk) { "$SelloExpEsperado (commit $CommitEsperado)" } else { "NO cuadra con $SelloExpEsperado" })"
  if (-not $selloExpOk) { $mal += 'sello del PBO de Expansion' }
  # 2. Los requiredAddons de cada PBO de los dos -mod= (con Expansion y sin ella) frente a los CfgPatches que se cargan.
  foreach ($caso in @(@('con Expansion', 'dependencias.txt', $ModListConExp), @('sin Expansion', 'dependencias_sin_expansion.txt', $ModListSinExp))) {
    $dep = Ejecutar $Py (@('-I', '-B', "$Pkg\herramientas\dependencias.py", "$ResDir\$($caso[1])") + @($caso[2]))
    $resDep = @(@($dep.out -split "`r?`n") | Where-Object { $_ -like 'DEPENDENCIAS *' } | Select-Object -Last 1)
    L "previa, dependencias del -mod= $($caso[0]) (exit $($dep.rc)): $($resDep -join '') (detalle en $($caso[1]))"
    foreach ($x in @(@($dep.out -split "`r?`n") | Where-Object { $_ -like 'vanilla:*' -or $_ -like 'mod *' -or $_ -like '   requiredAddons*' -or $_ -like 'FALTA *' -or $_ -like 'ILEGIBLE *' } | Select-Object -First 16)) { L "   $x" }
    if ($dep.err.Trim()) { L "   stderr: $($dep.err.Trim())" }
    if ($dep.rc -ne 0 -or -not $resDep.Count -or ($resDep[0] -notlike 'DEPENDENCIAS OK*')) { $mal += "dependencias $($caso[0]): $($resDep -join '') (exit $($dep.rc))" }
  }
  # 3. Rutas de la linea de comandos y configuraciones de la mision copiada.
  $rutas = @($DiagExe, "$B1\server\serverDZ.cfg", $Mission, "$Mission\init.c", "$Mission\db\types.xml", "$Mission\db\economy.xml",
    "$Mission\expansion\settings\AIPatrolSettings.json", $PboPath, $PboExpPath, $S, $C, "$DZ\qa\m1_gate.py", "$DZ\qa\s3_run.py",
    "$DZ\qa\s3_eval.py", "$DZ\qa\s3_mutants.py", "$DZ\qa\fake_peer.py", "$DZ\qa\fake_ext_actor.py", $LibReinicio) + @($ModsWk)
  $falta = @($rutas | Where-Object { -not (Test-Path -LiteralPath $_) })
  foreach ($x in $falta) { $mal += "falta $x" }
  $txtCfg = ''; try { $txtCfg = [System.IO.File]::ReadAllText("$B1\server\serverDZ.cfg") } catch { $txtCfg = '' }
  if ($txtCfg -notmatch 'template\s*=\s*"dayzOffline\.chernarusplus"') { $mal += 'serverDZ.cfg sin la mision dayzOffline.chernarusplus' }
  $txtInit = ''; try { $txtInit = [System.IO.File]::ReadAllText("$Mission\init.c") } catch { $txtInit = '' }
  if (-not $txtInit.Contains('CreateInInventory( "Rag" )') -or $txtInit.Contains('CreateInInventory( "BandageDressing" )')) { $mal += 'init.c sin el cambio de prep (Rag por BandageDressing)' }
  $txtEco = ''; try { $txtEco = [System.IO.File]::ReadAllText("$Mission\db\economy.xml") } catch { $txtEco = '' }
  if (-not $txtEco.Contains('<dynamic init="0" load="1" respawn="0" save="1"/>')) { $mal += 'economy.xml sin el CE callado de prep' }
  if (Test-Path -LiteralPath "$Mission\storage_1") { $mal += 'la mision copiada ya trae storage_1' }
  $txtPat = ''; try { $txtPat = [System.IO.File]::ReadAllText("$Mission\expansion\settings\AIPatrolSettings.json") } catch { $txtPat = '' }
  $mPat = [regex]::Match($txtPat, '"Enabled"\s*:\s*(\d+)')
  $patTxt = if ($mPat.Success) { $mPat.Groups[1].Value } else { '?' }
  if ($patTxt -ne '0') { $mal += "patrullas de Expansion no apagadas (AIPatrolSettings Enabled = $patTxt)" }
  foreach ($pf in $S, $C) { if (@(Get-ChildItem -LiteralPath $pf -Force -ErrorAction SilentlyContinue).Count) { $mal += "el perfil $pf no esta vacio" } }
  L "previa, rutas y configuraciones: $($rutas.Count) rutas ($($falta.Count) faltan, los 5 mods del Workshop incluidos); serverDZ.cfg, init.c, economy.xml, patrullas de Expansion (Enabled = $patTxt), sin storage_1 y perfiles vacios revisados"
  L "previa, -mod= del cliente y del servidor con Expansion: $ModConExp"
  L "previa, -mod= del servidor sin Expansion (S8): $ModSinExp"
  # 3b. Mapa de acciones del operador: las dos que pide s3_run.py (:317) y nada mas.
  $accOk = ($AccionModset.Count -eq 2) -and ($AccionModset['restart_server_with_expansion'] -eq 'con') -and ($AccionModset['restart_server_without_expansion'] -eq 'sin')
  $txtRun = ''; try { $txtRun = [System.IO.File]::ReadAllText("$DZ\qa\s3_run.py") } catch { $txtRun = '' }
  $accEnRunner = $txtRun.Contains('"restart_server_with_expansion" if expansion else "restart_server_without_expansion"')
  L "previa, operador: acciones restart_server_with_expansion -> con Expansion y restart_server_without_expansion -> sin Expansion; las mismas que pide s3_run.py: $accEnRunner"
  if (-not ($accOk -and $accEnRunner)) { $mal += 'mapa de acciones del operador' }
  # 4. Python: el runner arranca con este Python (m1_gate.py --help importa gate_core y sale 0).
  $mh = Ejecutar $Py @("$DZ\qa\m1_gate.py", '--help') $DZ
  L "previa, Python: $Py con el runner (m1_gate.py --help exit $($mh.rc))"
  if ($mh.rc -ne 0) { $mal += "el runner no arranca con ${Py}: $((@($mh.err.Trim() -split "`n") | Select-Object -Last 1))" }
  # 5. Puertos: la base del paso 5, libre ahora (si no, la caja da 6).
  $usados = @(Get-NetUDPEndpoint -ErrorAction SilentlyContinue | ForEach-Object { [int]$_.LocalPort })
  if ($script:Port -and ($usados -notcontains $Port) -and ($usados -notcontains ($Port + 2))) { L "previa, puertos: UDP $Port y $($Port + 2) libres" } else { L 'previa, puertos: sin base libre (lo dice la caja, salida 6)' }
  # 6. Detector: la misma ClasificarRpt de la real sobre los tres RPT de fixtures\ (v4) y los cuatro casos del atasco.
  $casos = @(@('fixtures\rpt_v2_requires_addon.RPT', 687), @('fixtures\rpt_v3_no_entry.RPT', 0), @('fixtures\rpt_lease_ok.RPT', 0))
  foreach ($cs in $casos) {
    $f = Join-Path $Pkg $cs[0]
    if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { $mal += "falta $($cs[0])"; continue }
    $cl = ClasificarRpt ([System.IO.File]::ReadAllText($f))
    $lin = 0
    if ($cl.corta) { $lin = $cl.linea }
    $txtCl = 'no corta'
    if ($cl.corta) { $txtCl = "corta (salida 12) en la linea $($lin): $($cl.corta)" }
    $txtEsp = 'no corta'
    if ($cs[1]) { $txtEsp = "corta en la linea $($cs[1])" }
    $okCl = ($lin -eq $cs[1])
    L "previa, detector sobre $($cs[0]): $txtCl; avisos que no cortan: $($cl.avisos); esperado: $txtEsp -> $(if ($okCl) { 'OK' } else { 'MAL' })"
    if (-not $okCl) { $mal += "detector sobre $($cs[0])" }
  }
  $casosA = @(@(200, $false, 61, $true), @(200, $true, 61, $false), @(100, $false, 100, $false), @(200, $false, 30, $false))
  $malA = @($casosA | Where-Object { (EsAtasco $_[0] $_[1] $_[2]) -ne $_[3] })
  L "previa, detector de atasco: $($casosA.Count) casos, $($malA.Count) mal"
  if ($malA.Count) { $mal += 'detector de atasco' }
  # 8. Clasificador de la comprobacion de compilacion sobre sus fixtures (no abre DayZ).
  $pc = Ejecutar 'powershell.exe' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $CompilarPs1, '-Probar', $FixCompilar)
  foreach ($x in @(@($pc.out -split "`r?`n") | Where-Object { $_ -match 'probar, |COMPILACION' })) { L "previa, compilacion: $(($x -replace '^\d\d:\d\d:\d\d\.\d{3} ', ''))" }
  if ($pc.rc -ne 0) { $mal += "clasificador de la compilacion sobre fixtures\compilacion (exit $($pc.rc))" }
  return $mal
}

# Comprobacion de compilacion: solo el servidor DayZDiag, con el -mod= con Expansion, la mision y el serverDZ.cfg de la
# real, en un perfil propio. Devuelve la salida de comprobar_compilacion_dayzdiag.ps1 (0 compilo, 14 errores, ...).
# Calco de S-perf 4ed9146 (y smapa-scam v2).
function LeerClaves([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
  $h = @{}
  try { $lin = [System.IO.File]::ReadAllLines($Path) } catch { return $null }
  foreach ($ln in $lin) { $i = $ln.IndexOf('='); if ($i -gt 0) { $h[$ln.Substring(0, $i).Trim()] = $ln.Substring($i + 1).Trim() } }
  return $h
}
function PasoCompilar {
  $perf = "$Out\profiles\compilar"
  $sal = "$ResDir\compilacion"
  L "compilacion: SOLO el servidor DayZDiag con -mod=$ModConExp, mision $Mission y $B1\server\serverDZ.cfg (las de la real), perfil $perf, puerto $Port, tope $CompilarMaxMin min"
  L "compilacion: $CompilarPs1 sha256 $((Get-FileHash -LiteralPath $CompilarPs1 -Algorithm SHA256).Hash.ToLower())"
  $sw = [Diagnostics.Stopwatch]::StartNew()
  & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $CompilarPs1 -Mod $ModConExp -Perfiles $perf -Config "$B1\server\serverDZ.cfg" -Mision $Mission -Puerto $Port -MaxMin $CompilarMaxMin -Salida $sal -LibReinicio $LibReinicio -DayZDir $DayZDir 2>&1 | ForEach-Object { L "   [compilacion] $_" }
  $rc = $LASTEXITCODE
  $sw.Stop()
  $kv = LeerClaves "$sal\resultado.txt"
  $res = '(sin resultado.txt)'; $sMis = '?'; $sSen = '?'
  if ($kv) { $res = $kv['resultado']; $sMis = $kv['segundos_hasta_mission']; $sSen = $kv['segundos_hasta_senal'] }
  L "COMPILACION: $res; salida $rc; Module: Mission a los $sMis s del arranque (hora del script log), senal vista a los $sSen s; $([int]$sw.Elapsed.TotalSeconds) s en total con el cierre"
  $script:CompRes = $res
  return [int]$rc
}

# ================================================================== inicio
$modo = if ($Compilar) { '(COMPROBACION DE COMPILACION: solo servidor)' } elseif ($Previa) { '(COMPROBACION PREVIA con compilacion: solo servidor)' } elseif ($Dry) { '(PRUEBA EN SECO: no arranca DayZ)' } else { '(real)' }
L "PARTIDA DIAG S3 (con Expansion), PORTATIL $modo; arbol $CommitEsperado, sello $SelloEsperado, sello_exp $SelloExpEsperado"
L "equipo $env:COMPUTERNAME, usuario $env:USERNAME, PowerShell $($PSVersionTable.PSVersion); hora local $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), UTC $Utc"
L "paquete $Pkg; trabajo $Out; resultados $ResDir; tope $MaxMin min"
if ($PSCommandPath) { L "lanzador $PSCommandPath sha256 $((Get-FileHash -LiteralPath $PSCommandPath -Algorithm SHA256).Hash.ToLower())" }
$fallosSeco = 0
$codigoPrevio = 0
$puedeSeguir = $true
$previaMal = @()

# ------------------------------------------------------------------ 1. paquete
$cm = ComprobarManifiesto $Pkg ''
$nPkg = $cm[0]; $motPkg = @($cm[1])
L "paso 1, paquete: $nPkg ficheros comprobados contra manifiesto.sha256; $($motPkg.Count) problemas"
foreach ($x in @($motPkg | Select-Object -First 40)) { L "   $x" }
$paqueteOk = ($motPkg.Count -eq 0) -and ($nPkg -gt 0)
if (Test-Path -LiteralPath $Manifiesto) { L "manifiesto.sha256 sha256 $((Get-FileHash -LiteralPath $Manifiesto -Algorithm SHA256).Hash.ToLower())" }
if (Test-Path -LiteralPath $PboPath) { L "pbo: $PboPath sha256 $((Get-FileHash -LiteralPath $PboPath -Algorithm SHA256).Hash.ToLower())" } else { L "FALTA el pbo $PboPath"; $paqueteOk = $false }
if (Test-Path -LiteralPath $PboExpPath) { L "pbo_exp: $PboExpPath sha256 $((Get-FileHash -LiteralPath $PboExpPath -Algorithm SHA256).Hash.ToLower())" } else { L "FALTA el pbo $PboExpPath"; $paqueteOk = $false }

# ------------------------------------------------------------------ 2. Python
$pyOk = $false
$pv = Ejecutar $Py @('--version')
$pyTxt = (($pv.out + ' ' + $pv.err).Trim())
if ($pv.rc -eq 0 -and $pyTxt -match 'Python (\d+)\.(\d+)') { $pyOk = ([int]$Matches[1] -eq 3 -and [int]$Matches[2] -ge 11) }
L "paso 2, Python: $Py -> $pyTxt (exit $($pv.rc)); $(if ($pyOk) { 'vale' } else { 'NO VALE (hace falta 3.11 o mas)' })"

# ------------------------------------------------------------------ 3. git (solo lectura: rev-parse y status)
# Sin bloqueos opcionales: git status no reescribe dsbx\.git\index (lo heredan el runner y sus git).
$env:GIT_OPTIONAL_LOCKS = '0'
$gitOk = $false
$gitCmd = Get-Command git -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $gitCmd) {
  L 'paso 3, git: no hay git en el PATH; el runner lo necesita (git_head, git_dirty y sello)'
} else {
  $gv = Ejecutar $gitCmd.Source @('--version')
  $gt = Ejecutar $gitCmd.Source @('-C', $Tree, 'rev-parse', '--show-toplevel')
  $gh = Ejecutar $gitCmd.Source @('-C', $Tree, 'rev-parse', 'HEAD')
  # Los mismos argumentos que gate_core.git_harness.
  $gs = Ejecutar $gitCmd.Source @('-C', $Tree, 'status', '--porcelain', '--', '.', ':(exclude)DayZSandbox_dev/evidence')
  $script:Head = $gh.out.Trim()
  $topNorm = ($gt.out.Trim() -replace '/', '\').TrimEnd('\')
  $treeNorm = ((Resolve-Path -LiteralPath $Tree -ErrorAction SilentlyContinue).Path -replace '/', '\').TrimEnd('\')
  L "paso 3, git: $($gitCmd.Source) ($($gv.out.Trim())); toplevel '$($gt.out.Trim())' (exit $($gt.rc)); HEAD $($script:Head) (exit $($gh.rc)); status exit $($gs.rc), $(@($gs.out -split "`n" | Where-Object { $_.Trim() }).Count) lineas"
  foreach ($e in @($gt.err, $gh.err, $gs.err)) { if ($e.Trim()) { L "   git stderr: $($e.Trim())" } }
  foreach ($x in @(@($gs.out -split "`n" | Where-Object { $_.Trim() }) | Select-Object -First 20)) { L "   status: $x" }
  $gitOk = ($gt.rc -eq 0) -and ($topNorm -ieq $treeNorm) -and ($gh.rc -eq 0) -and ($script:Head -eq $CommitEsperado) -and ($gs.rc -eq 0) -and (-not $gs.out.Trim())
  L "paso 3, git: $(if ($gitOk) { "arbol dsbx limpio en $CommitEsperado" } else { "NO VALE (esperado HEAD $CommitEsperado, toplevel $treeNorm y status vacio)" })"
}

# ------------------------------------------------------------------ 4. DayZDiag
$diagOk = Test-Path -LiteralPath $DiagExe
if ($diagOk) { L "paso 4, DayZDiag: $DiagExe (version $((Get-Item -LiteralPath $DiagExe).VersionInfo.FileVersion))" } else { L "paso 4, DayZDiag: FALTA $DiagExe" }

# ------------------------------------------------------------------ 5. caja
$motCaja = ComprobarCaja
$Port = $script:Port
if ($motCaja.Count) { L "paso 5, caja: $(if (-not $Real) { 'en real NO lanzaria ahora' } else { 'no lanzo' }): $($motCaja -join ' | ')" } else { L "paso 5, caja: ningun DayZ* ni CrashReporter, Steam abierto, puerto base $Port (y $($Port + 2)) libre" }
if (-not $Port) { $Port = 2702 }  # en seco no se usa el puerto del juego

$paqueteEntero = $paqueteOk -and $pyOk -and $gitOk -and (Test-Path -LiteralPath $LibReinicio) -and (Test-Path -LiteralPath $B1src)
if (-not $paqueteEntero) {
  L 'el paquete, Python o git no estan bien: no sigo'
  $puedeSeguir = $false
  if ($SinRunners) { $previaMal += 'paquete, Python o git (pasos 1-3)' } elseif ($Dry) { $fallosSeco++ } else { $codigoPrevio = 5 }
} elseif (-not $diagOk) {
  if ($SinRunners) { $previaMal += "falta $DiagExe" }
  elseif ($Real) { L 'falta DayZDiag: no lanzo'; $codigoPrevio = 5; $puedeSeguir = $false }
} elseif ($Real -and $motCaja.Count) {
  $codigoPrevio = CodigoCaja $motCaja
  $puedeSeguir = $false
}

# ------------------------------------------------------------------ 6-8. mision, previa y partida
$drv = $null
$motivo = ''
$script:RunnerRc = $null
$runnerTermino = $false
$runnerStart = $null
$copiaOk = $false
if ($puedeSeguir) {
  # Reinicio tras una caida al cerrar: CrashReporter hijos de PID propios, sin enviar nada.
  . $LibReinicio
  # Sin .pyc en el arbol del paquete (dsbx\ queda intacto para la siguiente corrida).
  $env:PYTHONDONTWRITEBYTECODE = '1'
  # --- copia desechable de b1\ (ya preparada) comprobada contra manifiesto.sha256
  try {
    Copy-Item -LiteralPath $B1src -Destination $B1 -Recurse -ErrorAction Stop
    $cb = ComprobarManifiesto $B1 'b1/'
    $copiaOk = (@($cb[1]).Count -eq 0) -and ($cb[0] -gt 0)
    L "paso 6, mision: copiada a $B1 y comprobada contra el manifiesto ($($cb[0]) ficheros, $(@($cb[1]).Count) problemas)"
    foreach ($x in @(@($cb[1]) | Select-Object -First 10)) { L "   $x" }
  } catch { L "paso 6, mision: fallo la copia: $($_.Exception.Message)" }
  if ($copiaOk -and -not $Compilar) {
    # --- comprobacion previa (no en -Compilar); en real, si falla, no se abre DayZ (salida 20)
    $previaMal += @(ComprobacionPrevia | Where-Object { $_ -is [string] })
    if ($previaMal.Count) { L "PREVIA MAL: $($previaMal -join ' | ')" } else { L 'PREVIA OK: sello, dependencias, rutas y configuraciones, Python, git, puertos, detector y clasificador de compilacion' }
  }
  if (-not $copiaOk -or $SinRunners -or ($Real -and $previaMal.Count)) {
    if (-not $copiaOk) {
      L 'no pude copiar la mision desechable: no sigo'
      if ($SinRunners) { $previaMal += 'mision desechable (copia de b1)' } elseif ($Dry) { $fallosSeco++ } else { $codigoPrevio = 5 }
    } elseif ($SinRunners) {
      if ($previaMal.Count) { L 'la comprobacion previa fallo: no se compila (no se abre DayZ)' }
      elseif ($motCaja.Count) { L "compilacion: NO se hace: la caja no deja lanzar ahora ($($motCaja -join ' | '))" }
      else { $script:CompRc = PasoCompilar }
    }
    else { $codigoPrevio = 20; L 'la comprobacion previa fallo: no se abre DayZ (salida 20)' }
  } else {
    if ($Dry -and $previaMal.Count) { $fallosSeco++ }
    try {
      if ($Real) {
        # Segunda mirada justo antes de arrancar: si aparecio algun DayZ* o CrashReporter, no se lanza.
        $motAhora = @(ComprobarProcesos)
        if ($motAhora.Count) { $codigoPrevio = 3; throw "caja ocupada justo antes de arrancar: $($motAhora -join ' | ')" }
      }
      $buildArg = if ($Dry) { 'offline' } else { 'diag' }
      $gateArgs = @('spike', 'S3', '--both', '--build', $buildArg, '--part', 'run',
        '--pbo', $PboPath, '--evidence', $Ev, '--server-profile', $S, '--client-profile', $C, '--peer-timeout', '600')
      $argList = @("$DZ\qa\m1_gate.py") + $gateArgs
      # El segundo PBO por variable de entorno (brief S3 :252; s3_run.py:31-47), heredada por el runner.
      $env:DSBX_QA_EXP_PBO = $PboExpPath
      L "paso 7, DSBX_QA_EXP_PBO=$PboExpPath"
      # e54e3be: s3_run.py corre solo las fases de DSBX_QA_FASES (S0..S9, por comas); sin definir, la partida entera.
      L "paso 7, DSBX_QA_FASES=$(if ($env:DSBX_QA_FASES) { $env:DSBX_QA_FASES } else { '(sin definir: partida entera S0..S9)' })"
      $drv = Start-Process -FilePath $Py -ArgumentList ((@($argList | ForEach-Object { Q $_ })) -join ' ') -WorkingDirectory $DZ `
        -RedirectStandardOutput "$ResDir\gate_stdout.txt" -RedirectStandardError "$ResDir\gate_stderr.txt" -PassThru -WindowStyle Hidden
      $null = $drv.Handle  # sin esto, ExitCode sale vacio al terminar (PowerShell 5.1)
      try { $runnerStart = $drv.StartTime } catch { $runnerStart = $null }
      L "paso 7, runner pid=$($drv.Id) (m1_gate --build $buildArg): $Py $((@($argList | ForEach-Object { Q $_ })) -join ' ')"

      if ($Real) {
        # Esperar a que PartContext escriba las dos configs de los peers (hasta 120 s).
        for ($i = 0; $i -lt 240; $i++) { if ((Test-Path -LiteralPath "$S\dsbx_qa.json") -and (Test-Path -LiteralPath "$C\dsbx_qa.json")) { break }; if ($drv.HasExited) { break }; Start-Sleep -Milliseconds 500 }
        if (-not ((Test-Path -LiteralPath "$S\dsbx_qa.json") -and (Test-Path -LiteralPath "$C\dsbx_qa.json"))) { throw 'el runner no escribio las configs: no lanzo DayZ' }
        L 'configs escritas'
        if ($drv.HasExited) {
          L "el runner ya termino (exit $($drv.ExitCode)) antes de arrancar los peers: no lanzo DayZ"
        } else {
          # Arranque inicial de servidor (con Expansion) y cliente DayZDiag; los reinicios los pide el runner.
          $script:ModServidor = $ModConExp
          StartBoth $drv
        }
      }

      # Espera hasta que acabe el runner (tope -MaxMin), con detector de Steam y bloqueos en real.
      $deadline = (Get-Date).AddMinutes($MaxMin)
      $lastBeat = Get-Date; $lastSteam = Get-Date; $lastAviso = Get-Date
      $t0 = Get-Date
      while (-not $drv.HasExited -and (Get-Date) -lt $deadline) {
        RevisarOperador
        if ($Real -and ((Get-Date) - $lastSteam).TotalSeconds -ge 5) { $lastSteam = Get-Date; Vigilar 'partida' }
        if ($Real -and ((Get-Date) - $lastBeat).TotalSeconds -ge 60) {
          $lastBeat = Get-Date
          foreach ($pp in @($script:SrvPid, $script:CliPid)) { if ($pp -and -not (Get-Process -Id $pp -ErrorAction SilentlyContinue)) { L "pid $pp ya no vive" } }
        }
        if (((Get-Date) - $lastAviso).TotalMinutes -ge 5) {
          $lastAviso = Get-Date
          L ("en curso: {0:N0} min de partida; runner vivo; servidor pid {1}, cliente pid {2}; pasos de operador hechos {3}" -f ((Get-Date) - $t0).TotalMinutes, $script:SrvPid, $script:CliPid, $script:OperadorHechos)
        }
        Start-Sleep -Milliseconds $(if ($Dry) { 250 } else { 500 })
      }
      if ($drv.HasExited) { $runnerTermino = $true; $script:RunnerRc = $drv.ExitCode; L "runner termino (exit $($script:RunnerRc))" }
      else { $motivo = "el runner sigue vivo tras $MaxMin min (tope)"; L $motivo }
      if ($Real) { L "operador: $($script:Operador.Count) pasos pedidos, $($script:OperadorHechos) hechos, $($script:OperadorSinHacer) sin hacer, $($script:AccionesDesconocidas) acciones desconocidas" }
    } catch {
      $motivo = "$($_.Exception.Message)"
      L "AVISO: partida cortada: $motivo"
    } finally {
      # ---------------------------------------------------------- cierre (solo lo propio)
      if ($Real) {
        # Cierra primero cliente y luego servidor (y cualquier otro PID propio registrado), solo por WM_CLOSE.
        $cerrarLista = @(@($script:CliPid, $script:SrvPid) + @($script:AllPids) | Where-Object { $_ } | Select-Object -Unique)
        foreach ($pp in $cerrarLista) {
          if (Get-Process -Id $pp -ErrorAction SilentlyContinue) {
            $ce = CompileErrorOf ([int]$pp)
            if ($ce) { L "pid $pp tenia el dialogo de compilacion (Anular pulsado): $ce" }
            if (Get-Process -Id $pp -ErrorAction SilentlyContinue) {
              $etq = if ([int]$pp -eq $script:CliPid) { 'cliente' } elseif ([int]$pp -eq $script:SrvPid) { 'servidor' } else { 'propio' }
              L "cierre: $(CloseOwn ([int]$pp) $etq)"
            }
          }
        }
      }
      if ($drv -and -not $drv.HasExited) {
        # El runner es un python propio sin ventana: solo se para si es el mismo proceso (pid y hora de arranque).
        $rp = Get-Process -Id $drv.Id -ErrorAction SilentlyContinue
        $mismo = $false
        if ($rp -and $runnerStart) { try { $mismo = ([math]::Abs(($rp.StartTime - $runnerStart).TotalSeconds) -lt 1.0) } catch { $mismo = $false } }
        if ($mismo) { Stop-Process -Id $drv.Id -Force -ErrorAction SilentlyContinue; L "runner propio detenido (pid $($drv.Id))" }
        else { L "runner pid $($drv.Id): no lo reconozco como propio; no se toca" }
      } elseif ($drv -and -not $runnerTermino) {
        $runnerTermino = -not $script:SteamParada -and -not $script:Bloqueo -and -not $motivo
        $script:RunnerRc = $drv.ExitCode
        L "runner ya habia terminado (exit $($script:RunnerRc))"
      }
      $gs2 = Get-Content "$ResDir\gate_stdout.txt" -Tail 5 -ErrorAction SilentlyContinue
      if ($gs2) { L "runner stdout (cola): $($gs2 -join ' | ')" }
      $ge2 = Get-Content "$ResDir\gate_stderr.txt" -Tail 5 -ErrorAction SilentlyContinue
      if ($ge2) { L "runner stderr (cola): $($ge2 -join ' | ')" }
      if ($Real) {
        # CrashReporter hijos de PID propios: WM_CLOSE sin enviar el informe (enviarlo necesita el OK de Guillermo).
        $null = CloseOwnCrashReporters 'final'
        $udpTras = @(Get-NetUDPEndpoint -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -in $Port, ($Port + 2) })
        L "puertos $Port y $($Port + 2) tras el cierre: $(if ($udpTras.Count) { "OCUPADOS ($(($udpTras | ForEach-Object { "$($_.LocalPort) pid $($_.OwningProcess)" }) -join ', '))" } else { 'libres' })"
        $dzTras = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like 'DayZ*' -or $_.ProcessName -eq 'CrashReporter' })
        L "procesos DayZ*/CrashReporter tras el cierre: $(if ($dzTras.Count) { ($dzTras | ForEach-Object { "$($_.ProcessName):$($_.Id)" }) -join ', ' } else { 'ninguno' })"
      }
    }
  }
}

# ------------------------------------------------------------------ 9. recogida
$roles = [ordered]@{ server = $S; client = $C }
foreach ($role in $roles.Keys) {
  $dirRol = $roles[$role]
  if (-not (Test-Path -LiteralPath $dirRol)) { continue }
  foreach ($pat in 'script_*.log', 'crash*.log', '*.RPT', '*.ADM', '*.mdmp') {
    foreach ($f in @(Get-ChildItem -LiteralPath $dirRol -Filter $pat -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime)) {
      Copy-Item -LiteralPath $f.FullName -Destination "$ResDir\$role-$($f.Name)" -Force; L "${role}: $($f.Name) $($f.Length) bytes"
    }
  }
  $errs = @()
  foreach ($sl in @(Get-ChildItem -LiteralPath $dirRol -Filter 'script_*.log' -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime)) {
    $errs += @(Select-String -LiteralPath $sl.FullName -Pattern 'SCRIPT\s+\(E\)|Can''t compile|Compile error|cannot compile|NULL pointer|DSBX_QA' | Select-Object -First 200)
  }
  if ($Real -or $errs.Count) {
    L "${role}: $($errs.Count) lineas de error/DSBX_QA en los script_*.log"
    EscribirLF "$ResDir\$role-errores.txt" (($errs | ForEach-Object { "  $($_.Filename): $($_.Line)" }) -join "`n")
  }
}

# ------------------------------------------------------------------ 10. veredicto e identidad
$verdictRun = $null; $verdictSpike = $null; $identOk = $false
try { $verdictRun = Get-Content "$PartDir\verdict.json" -Raw -ErrorAction Stop | ConvertFrom-Json } catch { $verdictRun = $null }
try { $verdictSpike = Get-Content "$Ev\verdict.json" -Raw -ErrorAction Stop | ConvertFrom-Json } catch { $verdictSpike = $null }
if ($verdictSpike) { L "VEREDICTO spike S3 (agregado; con solo la parte run sale INCONCLUSO): $($verdictSpike.verdict) (exit_code $($verdictSpike.exit_code); motivos: $(@($verdictSpike.reasons) -join ', '))" }
if ($verdictRun) {
  L "VEREDICTO parte run: $($verdictRun.verdict) (exit_code $($verdictRun.exit_code); motivos: $(@($verdictRun.reasons) -join ', '))"
  foreach ($ck in @($verdictRun.checks)) { L "   $($ck.id): $($ck.status) ($($ck.detail))" }
} elseif (-not $SinRunners) { L 'VEREDICTO parte run: no hay evidence\run\verdict.json' }
if ($Real -and $script:AvisosRpt) { L "detector: $($script:AvisosRpt) lineas 'Warning Message:' en los RPT (solo se cuentan, no cortan)" }
if (-not $SinRunners) { try {
  $man = Get-Content "$PartDir\manifest.json" -Raw -ErrorAction Stop | ConvertFrom-Json
  $id = $man.identity
  $pboSha = if (Test-Path -LiteralPath $PboPath) { (Get-FileHash -LiteralPath $PboPath -Algorithm SHA256).Hash.ToLower() } else { '' }
  $pboExpSha = if (Test-Path -LiteralPath $PboExpPath) { (Get-FileHash -LiteralPath $PboExpPath -Algorithm SHA256).Hash.ToLower() } else { '' }
  # En offline el runner no resuelve el segundo PBO (s3_run.py:63): exp_pbo_sha256 va vacio y no se exige.
  $expShaOk = if ($Dry) { $true } else { $id.params.exp_pbo_sha256 -eq $pboExpSha }
  $identOk = ($id.git_head -eq $CommitEsperado) -and ($id.git_dirty -eq $false) -and ($id.probe_stamp -eq $SelloEsperado) -and ($id.pbo_sha256 -eq $pboSha) -and ($id.params.exp_probe_stamp -eq $SelloExpEsperado) -and $expShaOk
  L "identidad en evidence\run\manifest.json: git_head $($id.git_head), git_dirty $($id.git_dirty), probe_stamp $($id.probe_stamp), pbo_sha256 $($id.pbo_sha256), exp_probe_stamp $($id.params.exp_probe_stamp), exp_pbo_sha256 $($id.params.exp_pbo_sha256), builds servidor $($id.peer_builds.server) y cliente $($id.peer_builds.client): $(if ($identOk) { 'la esperada' } else { 'NO es la esperada' })"
} catch { L 'identidad: no hay evidence\run\manifest.json legible' } }

# ------------------------------------------------------------------ 11. lineas de Steam (todas) y errores de Steam
$steamLin = @()
foreach ($f in @(Get-ChildItem -LiteralPath $ResDir -File -ErrorAction SilentlyContinue | Where-Object { ($_.Name -like '*script_*.log' -or $_.Name -like '*.RPT') } | Sort-Object Name)) {
  $steamLin += @(Select-String -LiteralPath $f.FullName -Pattern $PatronSteam | ForEach-Object { "$($f.Name):$($_.LineNumber): $($_.Line.Trim())" })
}
EscribirLF "$ResDir\lineas_steam.txt" ($steamLin -join "`n")
$steamErrFinal = @($steamLin | Where-Object { EsErrorSteam (($_ -split ': ', 2)[1]) })
EscribirLF "$ResDir\errores_steam.txt" ((@($script:SteamErrores) + @('--- en los logs recogidos al final:') + $steamErrFinal) -join "`n")
L "Steam: $($steamLin.Count) lineas que hablan de Steam en los RPT y script logs recogidos (lineas_steam.txt); errores de Steam: $($script:SteamErrores.Count) durante la partida, $($steamErrFinal.Count) en los logs recogidos (errores_steam.txt)"

# ------------------------------------------------------------------ 12. sha256 y zip
EscribirLF "$ResDir\LEEME.txt" "PARTIDA DIAG S3 (con Expansion) $(if ($Compilar) { 'COMPROBACION DE COMPILACION' } elseif ($Previa) { 'COMPROBACION PREVIA (con compilacion)' } elseif ($Dry) { 'EN SECO' } else { 'real' }) en el portatil. Arbol dsbx en $($script:Head) (esperado $CommitEsperado). Ver run.log, compilacion\, evidence\run\verdict.json, *-errores.txt, lineas_steam.txt y sha256.txt."
L 'cierro run.log; siguen sha256.txt, el zip y, solo en pantalla, las lineas de Steam'
$script:LogAbierto = $false
$hashes = @()
foreach ($f in @(Get-ChildItem -LiteralPath $ResDir -File -Recurse | Sort-Object FullName)) {
  if ($f.FullName -eq "$ResDir\sha256.txt") { continue }
  $rel = $f.FullName.Substring($ResDir.Length + 1) -replace '\\', '/'
  $hashes += "$((Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLower())  $rel"
}
foreach ($pq in @($PboPath, $PboExpPath, $Manifiesto)) {
  if (Test-Path -LiteralPath $pq) { $hashes += "$((Get-FileHash -LiteralPath $pq -Algorithm SHA256).Hash.ToLower())  paquete:$($pq.Substring($Pkg.Length + 1) -replace '\\', '/')" }
}
EscribirLF "$ResDir\sha256.txt" ($hashes -join "`n")
$zipOk = $false
$zipHash = ''
try {
  Add-Type -AssemblyName System.IO.Compression
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $za = [System.IO.Compression.ZipFile]::Open($ZipRes, [System.IO.Compression.ZipArchiveMode]::Create)
  try {
    $raizZip = Split-Path $ResDir -Leaf
    foreach ($f in @(Get-ChildItem -LiteralPath $ResDir -File -Recurse | Sort-Object FullName)) {
      $rel = $f.FullName.Substring($ResDir.Length + 1) -replace '\\', '/'
      [void][System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($za, $f.FullName, "$raizZip/$rel", [System.IO.Compression.CompressionLevel]::Optimal)
    }
  } finally { $za.Dispose() }
  $zipHash = (Get-FileHash -LiteralPath $ZipRes -Algorithm SHA256).Hash.ToLower()
  EscribirLF "$ZipRes.sha256" "$zipHash  $(Split-Path $ZipRes -Leaf)"
  $zipOk = $true
} catch { P "AVISO: no pude crear el zip de resultados: $($_.Exception.Message)" }

# ------------------------------------------------------------------ 13. resumen en pantalla y salida
if ($zipOk) { P "resultados: $ResDir; zip $ZipRes sha256 $zipHash (y $ZipRes.sha256)" } else { P "resultados: $ResDir; SIN zip" }
P "Steam: $($steamLin.Count) lineas que hablan de Steam en los RPT y script logs$(if ($Dry) { ' (seco: no hay logs de DayZ)' }):"
foreach ($x in $steamLin) { P "   $x" }
if ($script:SteamErrores.Count -or $steamErrFinal.Count) { P "ERRORES DE STEAM: $($script:SteamErrores.Count) durante la partida, $($steamErrFinal.Count) en los logs recogidos (errores_steam.txt)" }
if ($verdictRun) { P "VEREDICTO parte run: $($verdictRun.verdict) ($(@($verdictRun.reasons) -join ', '))" }
if ($SinRunners) {
  # 20 si falla la previa (5 en -Compilar); si esta bien pero la caja no deja lanzar ahora, el codigo de la caja (3, 6
  # o 7) sin compilar; si no, el de la comprobacion de compilacion (0 compilo, 14 errores, 15, 16, 11 o 17).
  $codigo = 0
  if ($previaMal.Count) { $codigo = $(if ($Compilar) { 5 } else { 20 }) }
  elseif ($motCaja.Count) { $codigo = CodigoCaja $motCaja }
  elseif ($null -eq $script:CompRc) { $codigo = 16 }
  else { $codigo = [int]$script:CompRc }
  $nombre = if ($Compilar) { 'comprobacion de compilacion' } else { 'comprobacion previa' }
  if ($previaMal.Count) { P "$(if ($Compilar) { 'PAQUETE MAL' } else { 'PREVIA MAL' }): $($previaMal -join ' | ')" }
  elseif (-not $Compilar) { P 'PREVIA OK: sello, dependencias, rutas y configuraciones, Python, git, puertos, detector y clasificador de compilacion' }
  if ($motCaja.Count) { P "caja: NO se puede lanzar ahora (ni compilar): $($motCaja -join ' | ')" }
  if ($null -ne $script:CompRc) { P "COMPILACION: $($script:CompRes); salida $($script:CompRc) (detalle en $ResDir\compilacion\)" }
  $txt = switch ($codigo) {
    0 { if ($Compilar) { 'OK, compila' } else { 'OK, compila: en real se puede lanzar' } }
    14 { 'NO COMPILA: errores de compilacion; la real NO se lanza' }
    15 { 'bloqueo al compilar (requires addon o atasco); la real NO se lanza' }
    16 { 'compilacion inconclusa; la real NO se lanza' }
    11 { 'queda vivo un proceso propio tras WM_CLOSE: avisa; la real NO se lanza' }
    17 { 'equipo no permitido: no se compila aqui' }
    20 { 'FALLA' }
    5 { 'paquete, Python, git o mision mal' }
    default { 'bien, pero la caja no deja lanzar ahora (ni compilar)' }
  }
  P "${nombre}: $txt; salida $codigo"
  exit $codigo
}
if ($Dry) {
  $configsEscritas = (Test-Path -LiteralPath "$S\dsbx_qa.json") -and (Test-Path -LiteralPath "$C\dsbx_qa.json")
  $pasaSeco = $verdictRun -and ($verdictRun.verdict -eq 'PASA')
  # Con solo --part run el agregado sale 2 (INCONCLUSO) por las mut-* que no se juegan (brief S3 :516): vale 0, o 2
  # con todos los motivos del agregado missing_part:*.
  $soloFaltanPartes = $verdictSpike -and ([int]$verdictSpike.exit_code -eq 2) -and (@($verdictSpike.reasons).Count -gt 0) -and (@(@($verdictSpike.reasons) | Where-Object { "$_" -notlike 'missing_part:*' }).Count -eq 0)
  $rcSecoOk = ($script:RunnerRc -eq 0) -or (($script:RunnerRc -eq 2) -and $soloFaltanPartes)
  P "seco: runner exit $($script:RunnerRc); agregado $(if ($verdictSpike) { "$($verdictSpike.verdict) ($(@($verdictSpike.reasons) -join ', '))" } else { 'sin verdict.json' }); vale: $rcSecoOk"
  if (-not $puedeSeguir -or -not $copiaOk) { } # ya contado
  elseif (-not ($runnerTermino -and $rcSecoOk -and $pasaSeco -and $identOk -and $configsEscritas)) {
    $fallosSeco++
    P "seco: runner termino solo $runnerTermino (exit $($script:RunnerRc)); veredicto PASA $([bool]$pasaSeco); identidad $identOk; configs $configsEscritas$(if ($motivo) { "; motivo: $motivo" })"
  }
  if (-not $zipOk) { $fallosSeco++ }
  if ($previaMal.Count) { P "PREVIA MAL: $($previaMal -join ' | ')" }
  $listo = $paqueteEntero -and $diagOk -and ($motCaja.Count -eq 0) -and ($previaMal.Count -eq 0)
  P "LISTO PARA EL REAL: $(if ($listo) { 'si' } else { "no ($(@(@($motCaja) + @($(if (-not $paqueteEntero) { 'paquete/Python/git' })) + @($(if (-not $diagOk) { 'DayZDiag' })) + @($(if ($previaMal.Count) { 'previa' })) | Where-Object { $_ }) -join ' | '))" })"
  $codigo = if ($fallosSeco) { 1 } else { 0 }
  P "prueba en seco: $(if ($fallosSeco) { "$fallosSeco FALLOS" } else { 'OK' }); salida $codigo"
  exit $codigo
}
$codigo = 9
if ($codigoPrevio) { $codigo = $codigoPrevio }
elseif ($script:SteamParada) { $codigo = 8 }
elseif ($script:Bloqueo) { $codigo = 12; P "BLOQUEO: $($script:Bloqueo)" }
elseif ($runnerTermino -and $zipOk) { $codigo = 0 }
elseif ($runnerTermino) { $codigo = 10 }
P "runner termino solo: $runnerTermino (exit $($script:RunnerRc))$(if ($motivo) { "; motivo: $motivo" }); salida $codigo"
exit $codigo
