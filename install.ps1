[CmdletBinding()]
param(
    [switch]$RegisterAntigravity,
    [string]$WriteConfig = "",
    [switch]$WindowMode
)

$ErrorActionPreference = 'Stop'

$McpScript = (Resolve-Path (Join-Path $PSScriptRoot "sketchpad_mcp.py")).Path

$PythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    throw "Python was not found on PATH. Install Python 3.10+ first."
}

& python -c "import PIL" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Pillow is required. Install with: python -m pip install --user Pillow"
}

& python $McpScript --version
& python $McpScript --self-check

$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

if ($RegisterAntigravity) {
    $PluginDir = Join-Path $env:USERPROFILE ".gemini\config\plugins\sketchpad"
    New-Item -ItemType Directory -Force -Path $PluginDir | Out-Null

    $PluginJson = @{
        name             = "sketchpad"
        displayName      = "Sketchpad"
        version          = "0.1.0"
        description      = "Minimal inline flipbook sketchpad MCP App for quick pen-tablet motion, angle, and VFX sketches with automatic AI cataloging."
        suggestedPrompts = @(
            "Open the sketchpad so I can sketch a motion arc",
            "Read my latest sketch and confirm the movement",
            "Search my saved sketches and reopen one to edit"
        )
    } | ConvertTo-Json -Depth 4

    $McpJson = @{
        mcpServers = @{
            sketchpad = @{
                command = "python"
                args    = @("-u", $McpScript)
            }
        }
    } | ConvertTo-Json -Depth 5

    [System.IO.File]::WriteAllText((Join-Path $PluginDir "plugin.json"), $PluginJson + "`n", $Utf8NoBom)
    [System.IO.File]::WriteAllText((Join-Path $PluginDir "mcp_config.json"), $McpJson + "`n", $Utf8NoBom)
    Write-Host "Registered Antigravity MCP App plugin at $PluginDir -> $McpScript"
}

if ($WriteConfig) {
    $CfgPath = $WriteConfig
    $CfgDir = Split-Path -Parent $CfgPath
    if ($CfgDir) { New-Item -ItemType Directory -Force -Path $CfgDir | Out-Null }

    $Data = @{}
    if (Test-Path -LiteralPath $CfgPath) {
        $Raw = Get-Content -LiteralPath $CfgPath -Raw -Encoding UTF8
        if ($Raw -and $Raw.Trim()) {
            $Parsed = $Raw | ConvertFrom-Json
            foreach ($Prop in $Parsed.PSObject.Properties) { $Data[$Prop.Name] = $Prop.Value }
        }
    }

    $Servers = @{}
    if ($Data.ContainsKey("mcpServers") -and $null -ne $Data["mcpServers"]) {
        foreach ($Prop in $Data["mcpServers"].PSObject.Properties) { $Servers[$Prop.Name] = $Prop.Value }
    }
    $Entry = @{
        command = "python"
        args    = @("-u", $McpScript)
    }
    if ($WindowMode) { $Entry["env"] = @{ SKETCHPAD_MODE = "window" } }
    $Servers["sketchpad"] = $Entry
    $Data["mcpServers"] = $Servers

    $JsonText = ($Data | ConvertTo-Json -Depth 6) + "`n"
    [System.IO.File]::WriteAllText($CfgPath, $JsonText, $Utf8NoBom)
    Write-Host "Merged mcpServers.sketchpad (windowMode=$([bool]$WindowMode)) into $CfgPath"
}

if (-not $RegisterAntigravity -and -not $WriteConfig) {
    $Escaped = $McpScript -replace '\\', '\\'
    Write-Host "Antigravity (inline MCP App plugin):  powershell -ExecutionPolicy Bypass -File .\install.ps1 -RegisterAntigravity"
    Write-Host "JSON MCP host merge (inline):         powershell -ExecutionPolicy Bypass -File .\install.ps1 -WriteConfig <path\to\mcp_config.json>"
    Write-Host "CLI MCP host merge (window fallback): powershell -ExecutionPolicy Bypass -File .\install.ps1 -WriteConfig <path\to\mcp_config.json> -WindowMode"
    Write-Host "`nGeneric MCP JSON snippet:"
    Write-Host "{`n  `"mcpServers`": {`n    `"sketchpad`": {`n      `"command`": `"python`",`n      `"args`": [`"-u`", `"$Escaped`"]`n    }`n  }`n}"
}
