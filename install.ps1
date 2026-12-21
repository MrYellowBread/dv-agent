<#
.SYNOPSIS
  dv-agent 安装器 (Windows)

.DESCRIPTION
  把 skills/ 部署到宿主的 skill 根目录:
    <project>\.dsh\skills      DeepSeek Harness
    <project>\.agents\skills   agents 通用标准 (Claude Code 2.x / Codex / DSH 共用)
    <project>\.claude\skills   Claude Code
  用户级对应 ~\.dsh\skills, ~\.agents\skills, ~\.claude\skills。

  真实逻辑在 scripts\dv_install.py，本脚本只负责找 Python 并转发参数。

.EXAMPLE
  .\install.ps1
  .\install.ps1 --scope user --mode copy
  .\install.ps1 --with-config --with-mcp
  .\install.ps1 --check
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Args
)

$ErrorActionPreference = 'Stop'

function Find-Python {
    foreach ($candidate in @('python3', 'python', 'py')) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        try {
            & $candidate -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>$null
            if ($LASTEXITCODE -eq 0) { return $candidate }
        } catch { }
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    Write-Error '需要 Python 3.8 及以上版本 (python3 / python / py)。'
    exit 1
}

$installer = Join-Path $PSScriptRoot 'scripts\dv_install.py'
& $python $installer @Args
exit $LASTEXITCODE
