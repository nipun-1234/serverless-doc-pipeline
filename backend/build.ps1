# Builds Lambda deployment zips into backend/build/ (Linux x86_64 wheels, Python 3.12)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $Root
try {
    $BuildDir = Join-Path $Root "build"
    if (Test-Path $BuildDir) {
        Remove-Item -Recurse -Force $BuildDir
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $BuildDir "processor"), (Join-Path $BuildDir "api") | Out-Null

    python -m pip install -r processor/requirements.txt `
        --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 `
        --only-binary=:all: --target build/processor --quiet

    Copy-Item "processor/handler.py" "build/processor/"
    Copy-Item "api/handler.py" "build/api/"

    # Use Python's zipfile so archive paths always use POSIX forward slashes for AWS Lambda
    python -c @"
import os, zipfile

def zip_dir(src, dest):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(src):
            for name in files:
                full = os.path.join(root, name)
                arc = os.path.relpath(full, src).replace(os.sep, "/")
                zf.write(full, arc)

zip_dir("build/processor", "build/processor.zip")
zip_dir("build/api", "build/api.zip")
"@
    Write-Host "Built: build/processor.zip build/api.zip"
}
finally {
    Pop-Location
}
