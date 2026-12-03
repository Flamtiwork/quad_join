# Builds dist/quad_join-<version>.zip with "blender --command extension build".
#   powershell -File tools/build.ps1 [-Blender <blender.exe>]
param([string]$Blender = "blender")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root "dist"
New-Item -ItemType Directory -Force $dist | Out-Null
& $Blender --command extension validate $root
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $Blender --command extension build --source-dir $root --output-dir $dist
exit $LASTEXITCODE
