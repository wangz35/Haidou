# From the source root after installing PyInstaller into .venv.
param([string]$Output = 'dist')
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $target = Join-Path $Output 'Haidou'
    if (Test-Path -LiteralPath $target) {
        throw "Directory already exists. Use -Output with a new path: $target"
    }
    & .\.venv\Scripts\python.exe -m PyInstaller --name Haidou --onedir --windowed `
        --distpath $Output --specpath build --workpath build --noupx `
        --collect-data rapidocr_onnxruntime --collect-binaries onnxruntime `
        --exclude-module pytest --exclude-module tkinter main.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
    foreach ($name in @('run.cmd','preview.cmd','preview-draft.cmd','preview-four.cmd',
                        'roi.example.json','README.md','preview.png','preview-draft.png','preview-four.png','models')) {
        if (Test-Path -LiteralPath $name) {
            Copy-Item -LiteralPath $name -Destination $target -Recurse
        }
    }
    if (Test-Path -LiteralPath 'cache/current.json') {
        $version = (Get-Content -Raw -Encoding UTF8 -LiteralPath 'cache/current.json' | ConvertFrom-Json).dataVersion
        if ($version -notmatch '^\d+(\.\d+)+$') { throw 'Unexpected dataVersion' }
        $data = New-Item -ItemType Directory -Path (Join-Path $target 'cache')
        foreach ($name in @('current.json','icons','aramkit',$version)) {
            $path = Join-Path 'cache' $name
            if (Test-Path -LiteralPath $path) {
                Copy-Item -LiteralPath $path -Destination $data.FullName -Recurse
            }
        }
    }
} finally {
    Pop-Location
}
