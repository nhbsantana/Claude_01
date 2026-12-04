# Inicia o servidor de desenvolvimento do Reflex após limpar restos da execução anterior.
#
# Uso (na raiz do projeto):  .\iniciar.cmd          (argumentos extras são repassados ao reflex run)
#
# Por quê: no Windows, o bun falha com "EEXIST: file already exists, mkdir ...\.vite-temp"
# quando a pasta temporária do Vite sobra de uma execução anterior. Processos do frontend
# que não encerraram direito também podem manter arquivos e a porta 3000 ocupados.

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$webDir  = Join-Path $PSScriptRoot '.web'
$bunDir  = Join-Path $env:LOCALAPPDATA 'reflex\bun'
$viteTmp = Join-Path $webDir 'node_modules\.vite-temp'

# 1. Encerra processos órfãos do frontend: o bun instalado pelo Reflex e o node que roda
#    a partir da pasta .web deste projeto. Outros processos node/bun não são afetados.
$orfaos = Get-CimInstance Win32_Process -Filter "Name='bun.exe' OR Name='node.exe'" |
    Where-Object {
        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($bunDir, 'OrdinalIgnoreCase')) -or
        ($_.CommandLine -and $_.CommandLine.IndexOf($webDir, [StringComparison]::OrdinalIgnoreCase) -ge 0)
    }
foreach ($p in $orfaos) {
    Write-Host "Encerrando processo anterior: $($p.Name) (PID $($p.ProcessId))"
    try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop } catch {}
}
if ($orfaos) { Start-Sleep -Seconds 1 }   # dá tempo ao Windows de liberar os arquivos

# 2. Remove a pasta temporária do Vite.
if (Test-Path -LiteralPath $viteTmp) {
    Write-Host "Removendo $viteTmp"
    Remove-Item -LiteralPath $viteTmp -Recurse -Force
}

# 3. Inicia o servidor.
reflex run @args
