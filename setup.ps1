# Content factory - Windows installer.
# Easiest: double-click "Install.bat" (it runs this file). Safe to re-run: finished steps are skipped,
# interrupted downloads resume.
#   powershell -ExecutionPolicy Bypass -File setup.ps1                 # install (asks which tier)
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -Tier standard  # lite | standard | max
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -Check          # only show what is missing
# NOTE: written for Windows 10/11 64-bit; not yet tested on real Windows hardware - please report problems.
param([string]$Tier = "", [switch]$Check, [string]$Backend = "auto")
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$Root = $PSScriptRoot
$env:PYTHONUTF8 = "1"
$Py = Join-Path $Root ".venv\Scripts\python.exe"

function Say($t)  { Write-Host "`n== $t ==" -ForegroundColor Cyan }
function Ok($t)   { Write-Host "  [ok] $t" -ForegroundColor Green }
function Miss($t) { Write-Host "  [ - ] $t" -ForegroundColor Yellow }
function Die($t)  { Write-Host "`n  [X] $t" -ForegroundColor Red; Read-Host "Press Enter to close"; exit 1 }
function Has($c)  { [bool](Get-Command $c -ErrorAction SilentlyContinue) }
function Refresh-Path {
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
  foreach ($p in @("$env:LOCALAPPDATA\Programs\Ollama", "$env:USERPROFILE\.local\bin", "$env:ProgramFiles\nodejs")) {
    if ((Test-Path $p) -and ($env:Path -notlike "*$p*")) { $env:Path += ";$p" }
  }
}

if ($Check) {
  Say "Status"
  foreach ($c in @("git", "ffmpeg", "node", "uv", "ollama")) { if (Has $c) { Ok $c } else { Miss "$c (run Install.bat)" } }
  if (Test-Path $Py) { Ok "python env (.venv)"; & $Py scripts\factory.py doctor } else { Miss "python env (.venv) - run Install.bat" }
  exit 0
}

if (-not [Environment]::Is64BitOperatingSystem) { Die "A 64-bit Windows 10 or 11 is required." }
if (-not (Has "winget")) { Die "winget is missing. Install 'App Installer' from the Microsoft Store, then run Install.bat again." }

# 1. system tools ------------------------------------------------------------------------------------
Say "1/7  System tools (Git, FFmpeg, Node.js, uv, Ollama)"
$tools = @(
  @{ cmd = "git";    id = "Git.Git" },
  @{ cmd = "ffmpeg"; id = "Gyan.FFmpeg" },
  @{ cmd = "node";   id = "OpenJS.NodeJS.LTS" },
  @{ cmd = "uv";     id = "astral-sh.uv" },
  @{ cmd = "ollama"; id = "Ollama.Ollama" }
)
foreach ($t in $tools) {
  if (Has $t.cmd) { Ok "$($t.cmd) present"; continue }
  Write-Host "  installing $($t.id) ..."
  winget install --id $t.id -e --silent --accept-package-agreements --accept-source-agreements | Out-Host
  Refresh-Path
  if (Has $t.cmd) { Ok "$($t.cmd) installed" } else { Die "$($t.cmd) did not install. Close this window, open a new one and run Install.bat again." }
}

# 2. python env ----------------------------------------------------------------------------------------
Say "2/7  Python environment"
if (-not (Test-Path $Py)) { uv venv --quiet --python 3.13 .venv; if ($LASTEXITCODE) { Die "creating .venv failed" } }
uv pip install --quiet --python $Py -r requirements.txt; if ($LASTEXITCODE) { Die "pip install failed (re-run)" }
Ok "python env ready"
[Environment]::SetEnvironmentVariable("PYTHONUTF8", "1", "User")

# 3. HyperFrames + skills ---------------------------------------------------------------------------------
Say "3/7  HyperFrames (video renderer)"
npm install --no-audit --no-fund --loglevel=error; if ($LASTEXITCODE) { Die "npm install failed (re-run)" }
$skills = Join-Path $env:USERPROFILE ".agents\skills"
New-Item -ItemType Directory -Force -Path $skills | Out-Null
Get-ChildItem vendor\agents-skills -Exclude LICENSE, NOTICE.md, .skill-lock.json | Copy-Item -Destination $skills -Recurse -Force
$lock = Join-Path $env:USERPROFILE ".agents\.skill-lock.json"
if (-not (Test-Path $lock)) { Copy-Item vendor\agents-skills\.skill-lock.json $lock -ErrorAction SilentlyContinue }
npx.cmd --yes hyperframes browser ensure | Out-Null
if ($LASTEXITCODE) { Miss "render browser will download on the first render" } else { Ok "render browser ready" }

# 4. pick a tier -------------------------------------------------------------------------------------
Say "4/7  Choose what this PC can run"
$rec = & $Py scripts\get_models.py --recommend | ConvertFrom-Json
Write-Host "  This PC: $($rec.why)"
Write-Host "  1) Lite      any 64-bit PC, 8 GB RAM     AI pictures + stock photos/footage      ~$($rec.sizes_gb.lite) GB download"
Write-Host "  2) Standard  16 GB RAM + 6 GB GPU         + best picture model + AI music          ~$($rec.sizes_gb.standard) GB download"
Write-Host "  3) Max       32 GB RAM + 12 GB NVIDIA GPU + moving AI video clips (needs HF token) ~$($rec.sizes_gb.max) GB download"
if (-not $Tier) {
  $num = @{ lite = "1"; standard = "2"; max = "3" }[$rec.tier]
  $pick = Read-Host "  Type 1, 2 or 3 and press Enter [recommended: $num]"
  if (-not $pick) { $pick = $num }
  $Tier = @{ "1" = "lite"; "2" = "standard"; "3" = "max" }[$pick]
  if (-not $Tier) { $Tier = $rec.tier }
}
if ($Tier -eq "max" -and -not (Test-Path factory\state\hf.token)) {
  Write-Host ""
  Write-Host "  The AI video model (LTX-2.5) needs a free Hugging Face token:"
  Write-Host "   1. Sign up at https://huggingface.co"
  Write-Host "   2. Open https://huggingface.co/Lightricks/LTX-2.5 and click 'Agree and access repository'"
  Write-Host "   3. https://huggingface.co/settings/tokens -> Create new token -> type Read -> copy it (starts with hf_)"
  $tok = Read-Host "  Paste the token (or press Enter to install Standard instead)"
  if ($tok) { New-Item -ItemType Directory -Force factory\state | Out-Null; Set-Content -NoNewline -Path factory\state\hf.token -Value $tok.Trim() }
  else { $Tier = "standard"; Write-Host "  OK - installing Standard." }
}
Ok "tier: $Tier"

# 5. models --------------------------------------------------------------------------------------------
Say "5/7  AI models (this is the long part - leave it running; re-run to resume)"
Refresh-Path
if (-not (Get-Process ollama -ErrorAction SilentlyContinue)) { Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden; Start-Sleep 4 }
& $Py scripts\get_models.py --tier $Tier --engine sdcpp --backend $Backend
if ($LASTEXITCODE) { Die "a model download failed - run Install.bat again to resume" }

# 6. keys ----------------------------------------------------------------------------------------------
Say "6/7  Keys + voice check"
New-Item -ItemType Directory -Force factory\state | Out-Null
if (-not (Test-Path factory\state\pixabay.key)) {
  $key = Read-Host "  Paste your free Pixabay API key (pixabay.com/api/docs - real photos + stock footage), or press Enter to skip"
  if ($key) { Set-Content -NoNewline -Path factory\state\pixabay.key -Value $key.Trim(); Ok "Pixabay key saved" }
}
if (-not (Test-Path factory\brain\brand.json)) {
  $bname = Read-Host "  Your page's name (e.g. Space Facts Daily), or press Enter to set it later"
  if ($bname) {
    $bhandle = Read-Host "  Your Instagram @handle (e.g. @space.facts.daily)"
    if (-not $bhandle) { $bhandle = "@your.handle" }
    & $Py scripts\factory.py brand "$bname" "$bhandle"
  }
}
& $Py -c "import sys; sys.path.insert(0, 'scripts'); import brandkit; brandkit.ensure()"
$env:HYPERFRAMES_PYTHON = $Py
npx.cmd hyperframes tts "Setup check." --voice af_heart --output "$Root\factory\state\setup-check.wav" | Out-Null
if ($LASTEXITCODE) { Miss "voice model will download on the first video" } else { Ok "voice (Kokoro) works" }
Remove-Item factory\state\setup-check.wav -ErrorAction SilentlyContinue

# 7. start ---------------------------------------------------------------------------------------------
Say "7/7  Starting the factory"
& $Py scripts\factory.py install-watchdog
& $Py scripts\factory.py resume
Start-Sleep 3
Start-Process "http://127.0.0.1:8765"
& $Py scripts\factory.py doctor
Write-Host "`nDone! The dashboard is open in your browser (http://127.0.0.1:8765)." -ForegroundColor Green
Write-Host "Next time just double-click 'Start Factory.bat'. Keep the PC awake (Settings > Power: never sleep when plugged in)."
Read-Host "Press Enter to close"
