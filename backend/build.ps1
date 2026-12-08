# Builds Lambda deployment zips into backend/build/ (Linux x86_64 wheels, Python 3.12)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
python (Join-Path $Root "build.py")
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
