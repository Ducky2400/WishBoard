<#
.SYNOPSIS
  用 GitHub Personal Access Token 创建公开仓库、设置 topics，并把当前本地仓库推送上去。

.DESCRIPTION
  适用于没有安装 gh CLI 的情况。Token 需要 classic PAT 的 repo 权限，或 fine-grained PAT 的
  "Administration: read & write" + "Contents: read & write"。脚本不会保存 Token。

.EXAMPLE
  $env:GITHUB_TOKEN = "github_pat_xxx"
  pwsh scripts/create-github-repo.ps1 -RepoName wishboard

.EXAMPLE
  pwsh scripts/create-github-repo.ps1 -Token $env:GITHUB_TOKEN -RepoName wishboard -Private
#>
param(
  [string]$Token = $env:GITHUB_TOKEN,
  [string]$RepoName = "wishboard",
  [string]$Description = "许愿板 WishBoard — 一句话到可下单 PCB 的托管式硬件 Agent（嘉立创EDA AI生态热身赛）",
  [string[]]$Topics = @("lceda", "easyeda", "ai-hardware", "pcb", "eda", "mcp", "agent-skill"),
  [switch]$Private
)

$ErrorActionPreference = "Stop"

if (-not $Token) {
  throw "缺少 GitHub Token：请设置环境变量 GITHUB_TOKEN，或用 -Token 传入。"
}

$headers = @{
  Authorization          = "Bearer $Token"
  "User-Agent"           = "wishboard-script"
  Accept                 = "application/vnd.github+json"
  "X-GitHub-Api-Version" = "2022-11-28"
}

# 1. 确认当前用户
$me = Invoke-RestMethod -Uri "https://api.github.com/user" -Headers $headers
Write-Host "GitHub 用户: $($me.login)"

# 2. 创建仓库（已存在则复用）
$payload = @{
  name        = $RepoName
  description = $Description
  private     = [bool]$Private
  has_issues  = $true
  has_wiki    = $false
  auto_init   = $false
} | ConvertTo-Json -Depth 4

$repo = $null
try {
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($payload)
  $repo = Invoke-RestMethod -Method Post -Uri "https://api.github.com/user/repos" -Headers $headers -Body $bytes -ContentType "application/json; charset=utf-8"
  Write-Host "已创建仓库: $($repo.html_url)"
} catch {
  $resp = $_.ErrorDetails.Message
  if ($resp -match "already exists") {
    $repo = Invoke-RestMethod -Uri "https://api.github.com/repos/$($me.login)/$RepoName" -Headers $headers
    Write-Host "仓库已存在，直接复用: $($repo.html_url)"
  } else {
    throw
  }
}

# 3. 设置 topics
try {
  $topicBody = @{ names = $Topics } | ConvertTo-Json -Depth 3
  $topicBytes = [System.Text.Encoding]::UTF8.GetBytes($topicBody)
  Invoke-RestMethod -Method Put -Uri "https://api.github.com/repos/$($me.login)/$RepoName/topics" -Headers $headers -Body $topicBytes -ContentType "application/json; charset=utf-8" | Out-Null
  Write-Host "已设置 topics: $($Topics -join ', ')"
} catch {
  Write-Warning "设置 topics 失败（不影响仓库创建）: $($_.Exception.Message)"
}

# 4. 绑定 remote 并推送 main
$url = "https://github.com/$($me.login)/$RepoName.git"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
  $existing = git remote
  if ($existing -contains "origin") {
    git remote set-url origin $url
  } else {
    git remote add origin $url
  }
  git push -u origin main
  Write-Host "推送完成: $($repo.html_url)"
} finally {
  Pop-Location
}