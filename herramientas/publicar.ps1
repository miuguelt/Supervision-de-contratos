#Requires -Version 7.0
<#
.SYNOPSIS
  Publica los commits pendientes: rama, pull request y fusión automática.
.DESCRIPTION
  GitHub corre las pruebas y fusiona en main solo si pasan. No hace falta esperar frente
  al equipo. Lo que no esté en un commit no se publica, y nunca se fuerza una subida.
.EXAMPLE
  ./herramientas/publicar.ps1
.EXAMPLE
  ./herramientas/publicar.ps1 -Titulo 'Corrige el saldo del trámite de pago'
.EXAMPLE
  ./herramientas/publicar.ps1 -Actualizar   # después de la fusión, vuelve a main al día
#>
[CmdletBinding()]
param(
  [string]$Titulo = '',
  # Abre el pull request sin activar la fusión automática.
  [switch]$SinFusionar,
  [switch]$Actualizar
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path $PSScriptRoot -Parent)

function Invoke-Paso {
  param([Parameter(Mandatory)][string]$Mensaje, [Parameter(Mandatory)][scriptblock]$Orden)
  $salida = & $Orden
  if ($LASTEXITCODE -ne 0) { throw $Mensaje }
  return $salida
}

if ($Actualizar) {
  Invoke-Paso 'No se pudo cambiar a main. Guarde o confirme antes los cambios pendientes.' { git switch main }
  Invoke-Paso 'main local y remoto se separaron. Revise con «git log --oneline --graph main origin/main».' { git pull --ff-only }
  return
}

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { throw 'Falta GitHub CLI: https://cli.github.com' }
$null = gh auth status 2>&1
if ($LASTEXITCODE -ne 0) { throw 'Inicie sesión una sola vez con: gh auth login' }

Invoke-Paso 'No se pudo consultar GitHub. Revise la conexión.' { git fetch origin main --quiet }
$pendientes = @(Invoke-Paso 'No se pudieron leer los commits.' { git log --format=%s origin/main..HEAD })
if ($pendientes.Count -eq 0) { Write-Host 'No hay commits por publicar.'; return }
if (-not $Titulo) { $Titulo = $pendientes[0] }

$rama = (Invoke-Paso 'No se pudo leer la rama.' { git branch --show-current })
if (-not $rama) { throw 'No hay una rama activa. Cree una con «git switch -c nombre».' }
$desdeMain = $rama -eq 'main'
if ($desdeMain) {
  $base = $Titulo.ToLowerInvariant().Normalize([Text.NormalizationForm]::FormD) -replace '\p{Mn}', '' -replace '[^a-z0-9]+', '-'
  $base = $base.Substring(0, [Math]::Min(40, $base.Length)).Trim('-')
  $rama = 'cambio/{0}-{1}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $base
  Invoke-Paso "No se pudo crear la rama $rama." { git switch --create $rama }
}

Invoke-Paso 'GitHub no recibió la rama. Sus commits siguen intactos en este equipo.' { git push --set-upstream origin $rama }
# Los commits ya están en la rama y en GitHub: main local vuelve a coincidir con el remoto.
if ($desdeMain) { Invoke-Paso 'No se pudo alinear main local.' { git branch --force main origin/main } }

$url = gh pr list --head $rama --state open --json url --jq '.[0].url'
if (-not $url) {
  $cuerpo = ($pendientes | ForEach-Object { "- $_" }) -join "`n"
  $url = Invoke-Paso 'La rama subió, pero no se pudo abrir el pull request.' { gh pr create --base main --head $rama --title $Titulo --body $cuerpo }
}
if (-not $SinFusionar) {
  Invoke-Paso 'El pull request quedó abierto, pero sin fusión automática. Actívela en GitHub.' { gh pr merge $url --auto --merge }
  Write-Host 'GitHub fusionará solo si todas las pruebas pasan.' -ForegroundColor Green
}
Write-Host "Pull request: $url"
