param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^v[0-9]+\.[0-9]+\.[0-9]+$')]
    [string]$Tag
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Allowed = @(
    '.gitignore', 'app.py', 'app.js', 'index.html', 'styles.css', 'glass.js',
    'data_store.py', 'image_transfer.py', 'updater.py', 'VERSION',
    'update_config.json', 'README.md', 'requirements.txt',
    'tests/test_data_store.py', 'tests/test_image_bridge.py',
    'tests/test_web_links.py', 'tests/test_updater.py',
    'tools/verify_mindmap.py', 'tools/verify_glass.cjs', 'tools/make_wallpapers.py',
    'tools/build_release.py', 'tools/build_exe.py', 'tools/publish_release.ps1', '.github/workflows/release.yml'
)
function Invoke-ReleaseGit {
    param([string[]]$Arguments)
    $result = & git @Arguments
    if ($LASTEXITCODE -ne 0) { throw "git $($Arguments -join ' ') failed." }
    return $result
}
function Invoke-ReleasePython {
    param([string[]]$Arguments)
    & python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Python $($Arguments -join ' ') failed." }
}
Push-Location $Root
try {
    $top = Invoke-ReleaseGit @('rev-parse', '--show-toplevel')
    if ((Resolve-Path $top).Path -ne (Resolve-Path $Root).Path) { throw 'Unexpected repository root.' }
    $origin = Invoke-ReleaseGit @('remote', 'get-url', 'origin')
    if ($origin -notmatch '^https://github\.com/staryx123/FuxiangMindMap(?:\.git)?$') {
        throw 'Origin must be https://github.com/staryx123/FuxiangMindMap.git'
    }
    $pushOrigin = @(Invoke-ReleaseGit @('remote', 'get-url', '--push', '--all', 'origin'))
    if ($pushOrigin.Count -ne 1 -or $pushOrigin[0] -ne $origin) {
        throw 'Push URL must match origin.'
    }
    $branch = Invoke-ReleaseGit @('branch', '--show-current')
    if ($branch -ne 'main') { throw 'Release requires the main branch.' }
    $version = (Get-Content -Raw -Encoding UTF8 VERSION).Trim()
    if ($Tag -ne "v$version") { throw 'Tag does not match VERSION.' }
    $config = Get-Content -Raw -Encoding UTF8 update_config.json | ConvertFrom-Json
    if ($config.repository -ne 'staryx123/FuxiangMindMap') { throw 'Unexpected update repository.' }
    $tracked = @(Invoke-ReleaseGit @('ls-files'))
    # Allow a v1.1 checkout to record the one-time rename to app.py.
    $legacy = 'app.pyw'
    $renaming = ($tracked -ccontains $legacy) -and !(Test-Path -LiteralPath $legacy)
    foreach ($file in $tracked) {
        if ($renaming -and $file -ceq $legacy) { continue }
        if ($Allowed -cnotcontains $file) { throw "Tracked file outside whitelist: $file" }
    }
    $staged = @(Invoke-ReleaseGit @('diff', '--cached', '--name-only'))
    if ($staged.Count -gt 0) { throw 'Index must be empty before publishing.' }
    $remoteTag = Invoke-ReleaseGit @('ls-remote', '--tags', 'origin', "refs/tags/$Tag")
    if ($remoteTag) { throw 'Remote tag already exists.' }
    Invoke-ReleasePython @('-m', 'unittest', 'discover', '-s', 'tests', '-v')
    Invoke-ReleasePython @('tools/verify_mindmap.py')
    $tempDir = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
    try {
        Invoke-ReleasePython @('tools/build_release.py', '--output-dir', $tempDir, '--repository', 'staryx123/FuxiangMindMap')
    } finally {
        if (Test-Path -LiteralPath $tempDir) { Remove-Item -LiteralPath $tempDir -Recurse -Force }
    }
    $files = @($Allowed | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    if ($files.Count -ne $Allowed.Count) { throw 'A required release source file is missing.' }
    if ($renaming) { $files += $legacy }
    $committed = $false
    try {
        $null = Invoke-ReleaseGit (@('add', '-A', '--') + $files)
        $changes = @(Invoke-ReleaseGit @('diff', '--cached', '--name-only'))
        foreach ($file in $changes) {
            if ($renaming -and $file -ceq $legacy) { continue }
            if ($Allowed -cnotcontains $file) { throw "Unexpected staged file: $file" }
        }
        if ($changes.Count -gt 0) {
            $null = Invoke-ReleaseGit @('commit', '-m', "Release $Tag")
            $committed = $true
        }
        $null = Invoke-ReleaseGit @('push', 'origin', 'main')
    } catch {
        if (-not $committed) { $null = Invoke-ReleaseGit @('reset', '--') }
        throw
    }
} finally {
    Pop-Location
}
