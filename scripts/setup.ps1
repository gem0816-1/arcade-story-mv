param(
    [switch]$Acoustic,
    [switch]$Spatial,
    [string]$Environment = (Join-Path $env:LOCALAPPDATA 'arcade-story-mv\venv'),
    [string]$Python = ''
)
$ErrorActionPreference = 'Stop'
if ($Environment -and -not [IO.Path]::IsPathRooted($Environment)) {
    $Environment = [IO.Path]::GetFullPath($Environment)
}
$exe = Join-Path $Environment 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    if ($Python) {
        & $Python -m venv $Environment
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3.12 -m venv $Environment
    } else {
        & python -m venv $Environment
    }
    if ($LASTEXITCODE -ne 0) { throw 'Create the environment with Python 3.11 or 3.12. Use -Python to select an executable.' }
}
& $exe -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Base dependencies did not install.' }
if ($Spatial) {
    & $exe -m pip install --disable-pip-version-check 'moderngl==5.13.0'
    if ($LASTEXITCODE -ne 0) { throw 'Spatial camera dependencies did not install.' }
}
if ($Acoustic) {
    $hasTorch = & $exe -c "import importlib.util as u; print(int(u.find_spec('torch') is not None and u.find_spec('torchaudio') is not None))"
    if ($hasTorch -ne '1') {
        & $exe -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.8.0' 'torchaudio==2.8.0'
        if ($LASTEXITCODE -ne 0) { throw 'Torch / Torchaudio did not install.' }
    }
    & $exe -m pip install 'pypinyin==0.55.0'
    if ($LASTEXITCODE -ne 0) { throw 'Pinyin support did not install.' }
    & $exe -c 'import torch,torchaudio,pypinyin; assert torchaudio.pipelines.MMS_FA'
    if ($LASTEXITCODE -ne 0) { throw 'Check that Torch and Torchaudio are compatible versions.' }
}
Write-Output $exe

