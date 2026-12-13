<#
.SYNOPSIS
    One-click Windows 11 build and verification script for PROJECT JARVIS.
.DESCRIPTION
    Validates Python 3.11/3.12, installs missing dependencies inside .venv,
    runs pytest, packages JARVIS.exe via PyInstaller, and verifies the resulting executable.
#>

param(
    [ValidateSet("onefile", "onedir")]
    [string]$Mode = "onefile",
    [switch]$Clean,
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$LogDir = Join-Path $ProjectRoot "logs"
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }
$BuildLog = Join-Path $LogDir "build.log"
"=== JARVIS Windows Build Started: $(Get-Date -Format o) ===" | Out-File -FilePath $BuildLog -Encoding utf8

function Log-Step([string]$Message) {
    $line = "[$(Get-Date -Format 'HH:mm:ss')] $Message"
    Write-Host $line -ForegroundColor Cyan
    $line | Out-File -FilePath $BuildLog -Append -Encoding utf8
}

function Invoke-Native {
    param(
        [string]$Executable,
        [string[]]$Arguments,
        [switch]$LogOutput
    )
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($LogOutput) {
            & $Executable @Arguments 2>&1 |
                ForEach-Object {
                    $line = if ($_ -is [System.Management.Automation.ErrorRecord]) {
                        $_.Exception.Message
                    } else {
                        "$_"
                    }
                    $line | Out-File -FilePath $BuildLog -Append -Encoding utf8
                    Write-Host $line
                }
        } else {
            & $Executable @Arguments | Out-Host
        }
        return [int]$LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Find-Python {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        foreach ($cmd in @("py -3.12", "py -3.11", "python")) {
            try {
                $parts = $cmd -split " "
                $ver = if ($parts.Count -eq 2) { & $parts[0] $parts[1] --version 2>&1 } else { & $parts[0] --version 2>&1 }
                if ($LASTEXITCODE -eq 0 -and ($ver -join " ") -match "Python 3\.(11|12)") {
                    return $cmd
                }
            } catch {}
        }
    } finally {
        $ErrorActionPreference = $prevEap
    }
    throw "Python 3.11 or 3.12 was not found on PATH. Install Python 3.11 or 3.12 from python.org."
}

if ($Clean) {
    Log-Step "Cleaning previous build artifacts..."
    foreach ($folder in @("build", "dist")) {
        $target = Join-Path $ProjectRoot $folder
        if (Test-Path $target) { Remove-Item -Recurse -Force $target }
    }
}

$PythonCmd = Find-Python
Log-Step "Using Python: $PythonCmd"

$VenvDir = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Log-Step "Creating virtual environment in .venv..."
    $parts = $PythonCmd -split " "
    $code = if ($parts.Count -eq 2) {
        Invoke-Native -Executable $parts[0] -Arguments @($parts[1], "-m", "venv", $VenvDir)
    } else {
        Invoke-Native -Executable $parts[0] -Arguments @("-m", "venv", $VenvDir)
    }
    if ($code -ne 0) { throw "Failed to create virtual environment." }
}

Log-Step "Validating Python dependencies..."
$pipUpExit = Invoke-Native -Executable $VenvPython -Arguments @("-m", "pip", "install", "--upgrade", "pip", "--quiet") -LogOutput
if ($pipUpExit -ne 0) { throw "pip upgrade failed. Check logs\build.log." }

$pipReqExit = Invoke-Native -Executable $VenvPython -Arguments @("-m", "pip", "install", "-r", (Join-Path $ProjectRoot "requirements.txt")) -LogOutput
if ($pipReqExit -ne 0) { throw "Dependency installation failed. Check logs\build.log." }

if (-not (Test-Path (Join-Path $ProjectRoot "assets\jarvis.ico"))) {
    Log-Step "Generating application icon asset..."
    $icoExit = Invoke-Native -Executable $VenvPython -Arguments @((Join-Path $ProjectRoot "scripts\generate_assets.py")) -LogOutput
    if ($icoExit -ne 0) { throw "Icon generation failed." }
}

if (-not $SkipTests) {
    Log-Step "Running automated pytest suite..."
    $testExit = Invoke-Native -Executable $VenvPython -Arguments @("-m", "pytest") -LogOutput
    if ($testExit -ne 0) { throw "Automated tests failed. Aborting packaging." }
}

Log-Step "Packaging JARVIS ($Mode mode) with PyInstaller..."
$env:JARVIS_BUILD_MODE = $Mode
$pyiExit = Invoke-Native -Executable $VenvPython -Arguments @("-m", "PyInstaller", "--noconfirm", "--clean", (Join-Path $ProjectRoot "packaging\JARVIS.spec")) -LogOutput
if ($pyiExit -ne 0) { throw "PyInstaller build failed (exit code $pyiExit). Inspect logs\build.log." }

$ExpectedExe = if ($Mode -eq "onedir") {
    Join-Path $ProjectRoot "dist\JARVIS\JARVIS.exe"
} else {
    Join-Path $ProjectRoot "dist\JARVIS.exe"
}

if (-not (Test-Path $ExpectedExe)) {
    throw "Packaging completed but expected executable was not found at: $ExpectedExe"
}

$FileInfo = Get-Item $ExpectedExe
if ($FileInfo.Length -lt 1000000) {
    throw "Executable size ($($FileInfo.Length) bytes) is unexpectedly small; build may be incomplete."
}

Log-Step "Running executable environment verification (--check-env)..."
$TempData = Join-Path $env:TEMP "jarvis_smoke_verify"
$env:JARVIS_DATA_DIR = $TempData
$SmokeExit = Invoke-Native -Executable $ExpectedExe -Arguments @("--check-env") -LogOutput
Remove-Item env:JARVIS_DATA_DIR -ErrorAction SilentlyContinue
if (Test-Path $TempData) { Remove-Item -Recurse -Force $TempData }
if ($SmokeExit -ne 0) { throw "Executable smoke check failed with exit code $SmokeExit." }

$SizeMB = [math]::Round($FileInfo.Length / 1MB, 2)
Log-Step "SUCCESS: Built standalone executable at $ExpectedExe ($SizeMB MB)"
exit 0
