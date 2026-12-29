[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$FrontendPort = 5173
)

$ErrorActionPreference = 'Stop'

function Test-Backend {
    try {
        $schema = Invoke-RestMethod "$backendUrl/openapi.json" -TimeoutSec 3
        return ($schema.info.title -eq 'AquaCompute AI' -and
            $null -ne $schema.paths.PSObject.Properties['/api/auth/me'] -and
            $null -ne $schema.paths.PSObject.Properties['/api/applications/{app_id}/sustainability/analysis'])
    } catch { return $false }
}

function Test-Frontend {
    try {
        $page = Invoke-WebRequest "$frontendUrl/" -UseBasicParsing -TimeoutSec 3
        if ($page.Content -notmatch '<title>AquaCompute AI</title>') { return $false }
    } catch { return $false }
    try {
        Invoke-WebRequest "$frontendUrl/api/auth/me" -UseBasicParsing -TimeoutSec 3 | Out-Null
        return $false
    } catch {
        return $null -ne $_.Exception.Response -and [int]$_.Exception.Response.StatusCode -eq 401
    }
}

function Test-Listener([string]$Address, [int]$Port) {
    $connection = [System.Net.Sockets.TcpClient]::new()
    try { return $connection.ConnectAsync($Address, $Port).Wait(750) -and $connection.Connected }
    catch { return $false }
    finally { $connection.Dispose() }
}

function Wait-ForService([scriptblock]$Check, [string]$Name, [string]$Log) {
    $deadline = [DateTime]::UtcNow.AddSeconds(25)
    do {
        if (& $Check) { return }
        Start-Sleep -Milliseconds 350
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "$Name did not become ready. See $Log"
}

Push-Location $PSScriptRoot
try {
    if (!(Test-Path -LiteralPath 'node_modules/vite')) { throw 'Run npm ci before launching AquaCompute AI.' }
    $targetValue = @'
import { loadEnv } from 'vite'
const env = loadEnv('development', process.cwd(), 'AQUA_API_PROXY_TARGET')
console.log(env.AQUA_API_PROXY_TARGET || 'http://127.0.0.1:8000')
'@ | node --input-type=module
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the Vite API proxy target.' }
    $target = $null
    if (![uri]::TryCreate([string]$targetValue, [UriKind]::Absolute, [ref]$target) -or
        $target.Scheme -ne 'http' -or $target.Host -notin @('localhost', '127.0.0.1') -or
        $target.PathAndQuery -ne '/' -or $target.UserInfo -or $target.Fragment) {
        throw 'Set AQUA_API_PROXY_TARGET to a local HTTP origin such as http://127.0.0.1:8001.'
    }
    $backendUrl = $target.GetLeftPart([UriPartial]::Authority)
    $frontendUrl = "http://localhost:$FrontendPort"
    if ($target.Port -eq $FrontendPort) { throw 'Choose separate ports for Vite and FastAPI.' }
    $backendReady = Test-Backend
    $frontendReady = Test-Frontend
    if (!$backendReady -and (Test-Listener $target.Host $target.Port)) {
        throw "Port $($target.Port) is occupied by a different or older backend. Stop that server before rerunning the launcher."
    }
    if (!$frontendReady -and (Test-Listener 'localhost' $FrontendPort)) {
        throw "Port $FrontendPort is occupied by another server or its /api proxy does not reach AquaCompute FastAPI."
    }
    if ($backendReady -and $frontendReady) {
        Write-Output "Already running: $frontendUrl and $backendUrl/docs"
        return
    }

    $logs = Join-Path (Join-Path $PSScriptRoot 'startup.local') ([DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff'))
    New-Item -ItemType Directory -Path $logs -Force | Out-Null
    $priorKey = [Environment]::GetEnvironmentVariable('GEMINI_API_KEY')
    try {
        if (!$backendReady) {
            $python = @('.venv/Scripts/python.exe', '../.venv/Scripts/python.exe') |
                Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
            if (!$python) { throw 'Create a Python virtual environment and install the backend dependencies first.' }
            $python = (Resolve-Path -LiteralPath $python).Path
            & $python -B -c 'import fastapi, uvicorn'
            if ($LASTEXITCODE -ne 0) { throw 'Install FastAPI and Uvicorn in the backend virtual environment.' }

            if ([string]::IsNullOrWhiteSpace($priorKey) -and (Test-Path -LiteralPath 'backend/.env')) {
                $match = Select-String -LiteralPath 'backend/.env' -Pattern '^\s*GEMINI_API_KEY\s*=\s*(.*?)\s*$' |
                    Select-Object -First 1
                if ($match) {
                    [Environment]::SetEnvironmentVariable('GEMINI_API_KEY', $match.Matches[0].Groups[1].Value.Trim('"', "'"))
                }
            }
            $backendStart = @{
                FilePath = $python
                ArgumentList = @('-B', '-m', 'uvicorn', 'backend.main:app', '--host', $target.Host, '--port', $target.Port)
                WorkingDirectory = $PSScriptRoot
                WindowStyle = 'Hidden'
                RedirectStandardOutput = Join-Path $logs 'backend.out.log'
                RedirectStandardError = Join-Path $logs 'backend.err.log'
            }
            Start-Process @backendStart
            Wait-ForService ${function:Test-Backend} 'FastAPI' $backendStart.RedirectStandardError
        }

        if (!$frontendReady) {
            [Environment]::SetEnvironmentVariable('GEMINI_API_KEY', $null)
            $frontendStart = @{
                FilePath = $env:ComSpec
                ArgumentList = @('/d', '/c', "npm.cmd run dev -- --host localhost --port $FrontendPort --strictPort")
                WorkingDirectory = $PSScriptRoot
                WindowStyle = 'Hidden'
                RedirectStandardOutput = Join-Path $logs 'frontend.out.log'
                RedirectStandardError = Join-Path $logs 'frontend.err.log'
            }
            Start-Process @frontendStart
            Wait-ForService ${function:Test-Frontend} 'Vite and its /api proxy' $frontendStart.RedirectStandardError
        }
    } finally {
        [Environment]::SetEnvironmentVariable('GEMINI_API_KEY', $priorKey)
    }

    Write-Output "Frontend: $frontendUrl"
    Write-Output "FastAPI docs: $backendUrl/docs"
    Write-Output "Launcher logs: $logs"
} finally {
    Pop-Location
}
