# Runs the Quad Join tests in background Blender with a temporary, isolated
# user profile (BLENDER_USER_RESOURCES), so the real user preferences and
# extensions are never touched. Do not add --factory-startup.
#
#   powershell -File tests/run_tests.ps1 [-Blender <blender.exe>] [-Installed]
#
# -Installed: build the extension zip, install it into the temporary profile
#             with "blender --command extension install-file" and run the
#             tests against the installed copy.
param(
    [string]$Blender = "blender",
    [switch]$Installed
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("quad_join_test_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force $tmp | Out-Null
$env:BLENDER_USER_RESOURCES = $tmp
try {
    if ($Installed) {
        $dist = Join-Path $tmp "dist"
        New-Item -ItemType Directory -Force $dist | Out-Null
        & $Blender --command extension build --source-dir $root --output-dir $dist
        if ($LASTEXITCODE -ne 0) { throw "build failed" }
        $zip = Get-ChildItem $dist -Filter *.zip | Select-Object -First 1
        & $Blender --command extension install-file -r user_default -e $zip.FullName
        if ($LASTEXITCODE -ne 0) { throw "install failed" }
        $env:QUAD_JOIN_INSTALLED = "1"
    }
    & $Blender -b --python-exit-code 1 --python (Join-Path $PSScriptRoot "test_quad_join.py")
    $code = $LASTEXITCODE
} finally {
    Remove-Item Env:\QUAD_JOIN_INSTALLED -ErrorAction SilentlyContinue
    Remove-Item Env:\BLENDER_USER_RESOURCES -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
exit $code
