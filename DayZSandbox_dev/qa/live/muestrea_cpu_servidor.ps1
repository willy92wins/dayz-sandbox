# muestrea_cpu_servidor.ps1 - Muestreo de CPU y memoria de un proceso del servidor DayZ.
#
# Uso:
#   powershell -NoProfile -ExecutionPolicy Bypass -File muestrea_cpu_servidor.ps1 `
#       -ProcId 1234 -Inicio "2026-12-03T05:27:14.500Z" -Salida C:\ruta\cpu.csv -MaxMin 240
#
# Parametros:
#   -ProcId  pid del proceso a medir.
#   -Inicio  hora de arranque del proceso en ISO 8601 (idealmente con milisegundos y Z).
#            Se comprueba contra la hora de arranque real del proceso para no medir un
#            pid reutilizado; si difiere mas de 3 s, el script sale con codigo 2.
#   -Salida  fichero CSV de salida (se sobrescribe).
#   -MaxMin  tope de minutos de muestreo (por defecto 240). Al llegar, termina.
#
# Cada segundo escribe una fila con cabecera:
#   utc_iso,epoch_ms,cpu_s,cpu_pct,mem_mb
#     utc_iso  hora UTC con milisegundos (yyyy-MM-ddTHH:mm:ss.fffZ)
#     epoch_ms milisegundos desde 1970-01-01T00:00:00Z
#     cpu_s    segundos de CPU acumulados del proceso (TotalProcessorTime)
#     cpu_pct  porcentaje de CPU en el ultimo intervalo (100 = un nucleo entero)
#     mem_mb   memoria de trabajo del proceso en MB
#
# Termina solo cuando el proceso desaparece o se alcanza -MaxMin. No modifica, no
# suspende y no cierra el proceso. Si el proceso no existe al arrancar, o su hora de
# arranque no coincide con -Inicio, sale con codigo 2 y no escribe CSV.

param(
    [Parameter(Mandatory = $true)][int]$ProcId,
    [Parameter(Mandatory = $true)][string]$Inicio,
    [Parameter(Mandatory = $true)][string]$Salida,
    [int]$MaxMin = 240
)

$ErrorActionPreference = 'Stop'
$inv = [System.Globalization.CultureInfo]::InvariantCulture

function Get-Proceso {
    try {
        return Get-Process -Id $ProcId -ErrorAction Stop
    } catch {
        return $null
    }
}

if ($MaxMin -le 0) {
    [Console]::Error.WriteLine("MaxMin debe ser mayor que 0")
    exit 2
}

$p = Get-Proceso
if ($null -eq $p) {
    [Console]::Error.WriteLine("no existe ningun proceso con pid $ProcId")
    exit 2
}

try {
    $inicioUtc = [System.DateTimeOffset]::Parse($Inicio, $inv).UtcDateTime
    $realUtc = $p.StartTime.ToUniversalTime()
} catch {
    [Console]::Error.WriteLine("no se puede comprobar la hora de arranque del proceso $ProcId : $($_.Exception.Message)")
    exit 2
}

$desvio = [math]::Abs(($realUtc - $inicioUtc).TotalSeconds)
if ($desvio -gt 3.0) {
    $msg = [string]::Format(
        $inv,
        "la hora de arranque real del pid {0} ({1:o}) no coincide con -Inicio ({2:o}); puede ser un pid reutilizado",
        $ProcId,
        $realUtc,
        $inicioUtc
    )
    [Console]::Error.WriteLine($msg)
    exit 2
}

$dir = Split-Path -Parent $Salida
if ($dir -and -not (Test-Path -LiteralPath $dir)) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}

$sw = New-Object System.IO.StreamWriter($Salida, $false, [System.Text.Encoding]::ASCII)
$sw.NewLine = "`n"
$sw.WriteLine("utc_iso,epoch_ms,cpu_s,cpu_pct,mem_mb")
$sw.Flush()

$prevCpu = $p.TotalProcessorTime.TotalSeconds
$prevMs = [System.DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$deadline = (Get-Date).AddMinutes($MaxMin)

try {
    while ($true) {
        Start-Sleep -Milliseconds 1000
        $p = Get-Proceso
        if ($null -eq $p) {
            break
        }
        try {
            $p.Refresh()
            $cpu = $p.TotalProcessorTime.TotalSeconds
            $memMb = $p.WorkingSet64 / 1MB
        } catch {
            break
        }
        $now = [System.DateTimeOffset]::UtcNow
        $nowMs = $now.ToUnixTimeMilliseconds()
        $dt = ($nowMs - $prevMs) / 1000.0
        if ($dt -le 0.0) {
            continue
        }
        $pct = (($cpu - $prevCpu) / $dt) * 100.0
        $utcIso = $now.UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ss.fffZ", $inv)
        $linea = [string]::Format(
            $inv,
            "{0},{1},{2},{3},{4}",
            $utcIso,
            $nowMs,
            $cpu.ToString("F3", $inv),
            $pct.ToString("F2", $inv),
            $memMb.ToString("F1", $inv)
        )
        $sw.WriteLine($linea)
        $sw.Flush()
        $prevCpu = $cpu
        $prevMs = $nowMs
        if ((Get-Date) -ge $deadline) {
            break
        }
    }
} finally {
    $sw.Close()
}

exit 0
