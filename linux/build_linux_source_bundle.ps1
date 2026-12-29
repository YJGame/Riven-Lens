# Package a clean, zero-personal-data Linux Wayland source bundle.
# Outputs:
#   - release\RivenLens_Linux_Wayland_Source.tar.gz
#   - release\RivenLens_Linux_Wayland_Source.zip

$ErrorActionPreference = "Stop"

$Root = "d:\Antigravity"
$StageRoot = Join-Path $Root "build\_linux_source_stage"
$StageDir = Join-Path $StageRoot "RivenLens_Linux_Wayland_Source"
$ReleaseDir = Join-Path $Root "release"

New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
if (Test-Path $StageRoot) { Remove-Item $StageRoot -Recurse -Force }
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

$copyItems = @(
    "main.py",
    "README.md",
    "README_CN.md",
    "README_EN.md",
    "LICENSE",
    "version.json",
    "requirements-linux.txt",
    "RivenOverlay_linux.spec",
    "src",
    "locales",
    "assets",
    "tests",
    "linux"
)

foreach ($item in $copyItems) {
    $srcPath = Join-Path $Root $item
    if (Test-Path $srcPath) {
        Copy-Item -Path $srcPath -Destination (Join-Path $StageDir $item) -Recurse -Force
    }
}

# Copy clean baseline data JSONs & static icons only (never copy personal user_settings.json / roi_profiles.json / ocr_models)
$dataDst = Join-Path $StageDir "data"
New-Item -ItemType Directory -Force -Path $dataDst | Out-Null
foreach ($jsonName in @(
    "arcanes_catalog.json",
    "archimedea_dict.json",
    "baro_catalog.json",
    "bounty_challenges.json",
    "build_rules.json",
    "builds_sp_default.json",
    "custom_riven_stats.json",
    "incarnon_evolutions.json",
    "mod_stats.json",
    "optimizer_catalog.json",
    "prime_prices.json",
    "recommended_tiers.json",
    "relic_overrides.json",
    "resources_wiki.json",
    "riven_attributes.json",
    "sol_nodes.json",
    "weapons.json",
    "weapons_riven.json",
    "wfsim_benchmark_top.json",
    "wm_items_dict.json"
)) {
    $jp = Join-Path (Join-Path $Root "data") $jsonName
    if (Test-Path $jp) {
        Copy-Item -Path $jp -Destination (Join-Path $dataDst $jsonName) -Force
    }
}
$buildDataSrc = Join-Path (Join-Path $Root "data") "Build\companion_and_frame_templates.json"
if (Test-Path $buildDataSrc) {
    $buildDataDstDir = Join-Path $dataDst "Build"
    New-Item -ItemType Directory -Force -Path $buildDataDstDir | Out-Null
    Copy-Item -Path $buildDataSrc -Destination (Join-Path $buildDataDstDir "companion_and_frame_templates.json") -Force
}
$iconsSrc = Join-Path (Join-Path $Root "data") "icons"
if (Test-Path $iconsSrc) {
    Copy-Item -Path $iconsSrc -Destination (Join-Path $dataDst "icons") -Recurse -Force
}

# Strip any __pycache__ / *.pyc / *.log inside staging tree
Get-ChildItem -Path $StageDir -Directory -Filter "__pycache__" -Recurse -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
Get-ChildItem -Path $StageDir -File -Include "*.pyc","*.pyo","*.log" -Recurse -ErrorAction SilentlyContinue | Remove-Item -Force

# Ensure shell scripts & .desktop files use LF line endings for Linux!
foreach ($shFile in (Get-ChildItem -Path (Join-Path $StageDir "linux") -Include "*.sh","*.desktop" -Recurse)) {
    $txt = [System.IO.File]::ReadAllText($shFile.FullName).Replace("`r`n", "`n")
    [System.IO.File]::WriteAllText($shFile.FullName, $txt, [System.Text.UTF8Encoding]::new($false))
}

$tgzOut = Join-Path $ReleaseDir "RivenLens_Linux_Wayland_Source.tar.gz"
$zipOut = Join-Path $ReleaseDir "RivenLens_Linux_Wayland_Source.zip"
if (Test-Path $tgzOut) { Remove-Item $tgzOut -Force }
if (Test-Path $zipOut) { Remove-Item $zipOut -Force }

Push-Location $StageRoot
try {
    & tar -czf $tgzOut "RivenLens_Linux_Wayland_Source"
    if ($LASTEXITCODE -ne 0) { throw "tar failed ($LASTEXITCODE)" }
} finally {
    Pop-Location
}

$sevenZip = "C:\Program Files\7-Zip\7z.exe"
if (Test-Path $sevenZip) {
    Push-Location $StageRoot
    try {
        & $sevenZip a -tzip -mx=7 -mmt=on $zipOut "RivenLens_Linux_Wayland_Source" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "7z zip failed ($LASTEXITCODE)" }
    } finally {
        Pop-Location
    }
} else {
    Compress-Archive -Path $StageDir -DestinationPath $zipOut -Force
}

Remove-Item $StageRoot -Recurse -Force -ErrorAction SilentlyContinue

Write-Output "=== Linux Wayland Source Bundles Ready ==="
Get-ChildItem $ReleaseDir -Filter "RivenLens_Linux_Wayland_Source.*" | Select-Object FullName, @{N="SizeMB";E={[math]::Round($_.Length/1MB, 2)}}, LastWriteTime
