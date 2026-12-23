#Requires -Version 7.0
<#
.SYNOPSIS
  Corre las pruebas que leen los contratos reales de doc/.
.DESCRIPTION
  Esos documentos no se suben a GitHub, así que la integración continua las omite. Conviene
  correrlas en este equipo cuando cambien la extracción, las reglas o las modificaciones.
  Corre toda la suite salvo la interfaz: no todas las que leen doc/ llevan la marca slow.
.EXAMPLE
  ./herramientas/pruebas_expediente.ps1
.EXAMPLE
  ./herramientas/pruebas_expediente.ps1 -Interfaz
#>
[CmdletBinding()]
param([switch]$Interfaz)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path -LiteralPath 'doc' -PathType Container)) { throw 'Falta la carpeta doc con el expediente de muestra.' }
$python = Join-Path $PWD '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Falta el entorno .venv del proyecto.' }

$alcance = if ($Interfaz) { @('tests/tier4') } else { @('tests', '--ignore=tests/tier4', '-n', '4', '--dist', 'loadfile') }
& $python -m pytest @alcance -rs --durations=10
exit $LASTEXITCODE
