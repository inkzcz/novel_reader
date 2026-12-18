<#
.SYNOPSIS
    构建并导出仅含单一版本号 Tag 的 novel_reader Docker 镜像 .tar 包（适配极空间 ZOS NAS 导入）。

.DESCRIPTION
    严格仅打单一版本号 Tag（如 novel_reader:0.3.0），绝不生成或附带 latest Tag，
    确保导入极空间 NAS 后镜像列表中只出现单一版本镜像。

.PARAMETER Version
    镜像版本号（默认 0.3.0）。

.PARAMETER Arch
    目标架构：amd64（默认，适配 x86_64 NAS）或 arm64。

.PARAMETER OutputDir
    导出 .tar 文件存放目录（默认当前脚本所在目录）。

.EXAMPLE
    .\export_image.ps1
    .\export_image.ps1 -Version 0.3.0 -Arch amd64
    .\export_image.ps1 -Version 0.3.0 -Arch arm64
#>

param(
    [string]$Version = "0.3.0",
    [ValidateSet("amd64", "arm64")]
    [string]$Arch = "amd64",
    [string]$OutputDir = ""
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = $ScriptDir
}

$CleanVersion = $Version.Trim().TrimStart("v", "V")
if ([string]::IsNullOrWhiteSpace($CleanVersion)) {
    throw "Version 参数不能为空。"
}

$ImageName = "novel_reader"
$SingleTag = "${ImageName}:${CleanVersion}"
$Platform = "linux/${Arch}"

if (-not (Test-Path -LiteralPath $OutputDir)) {
    New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
}
$ResolvedOutDir = (Resolve-Path -LiteralPath $OutputDir).Path
$TarFileName = "${ImageName}-v${CleanVersion}-${Arch}.tar"
$TarFilePath = Join-Path $ResolvedOutDir $TarFileName

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " 构建并导出单一版本标签镜像" -ForegroundColor Cyan
Write-Host " 镜像标签 : $SingleTag (严禁 latest)" -ForegroundColor Cyan
Write-Host " 目标平台 : $Platform" -ForegroundColor Cyan
Write-Host " 输出文件 : $TarFilePath" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 若本地曾残留 latest 标签，主动移除该标签引用，杜绝污染
$ExistingLatest = @(docker images -q "${ImageName}:latest")
if ($ExistingLatest.Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($ExistingLatest[0])) {
    Write-Host "检测到本地存在 ${ImageName}:latest，正在移除 latest 标签..." -ForegroundColor Yellow
    docker rmi "${ImageName}:latest" | Out-Null
}

if (Test-Path -LiteralPath $TarFilePath) {
    Remove-Item -LiteralPath $TarFilePath -Force
}

Push-Location $ScriptDir
try {
    $HostArchRaw = ((docker info --format "{{.Architecture}}") -join "").Trim()
    $IsNativeAmd64 = ($Arch -eq "amd64" -and ($HostArchRaw -eq "x86_64" -or $HostArchRaw -eq "amd64"))
    $IsNativeArm64 = ($Arch -eq "arm64" -and ($HostArchRaw -eq "aarch64" -or $HostArchRaw -eq "arm64"))

    if ($IsNativeAmd64 -or $IsNativeArm64) {
        # 原生架构：禁用 provenance/SBOM 多重附加索引，加载到本地 Docker 并仅以单一版本号 Tag 保存 .tar
        docker buildx build --platform $Platform --provenance=false --sbom=false -t $SingleTag --load .
        if ($LASTEXITCODE -ne 0) {
            throw "Docker 镜像构建失败。"
        }
        docker save -o $TarFilePath $SingleTag
        if ($LASTEXITCODE -ne 0) {
            throw "docker save 导出失败。"
        }
    }
    else {
        # 跨架构构建：禁用 provenance/SBOM 多重附加索引，直接输出单 Tag .tar 包
        docker buildx build --platform $Platform --provenance=false --sbom=false -t $SingleTag --output "type=docker,dest=$TarFilePath" .
        if ($LASTEXITCODE -ne 0) {
            throw "跨架构 Docker 镜像构建导出失败。"
        }
    }
}
finally {
    Pop-Location
}

# 校验导出的 .tar 包内 manifest.json 的 RepoTags 严格仅含单一版本号 Tag
Write-Host "`n正在校验导出包 RepoTags..." -ForegroundColor Cyan
$ManifestRaw = tar -xf $TarFilePath -O manifest.json
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($ManifestRaw)) {
    throw "无法读取导出 .tar 包内的 manifest.json。"
}

$ManifestObj = $ManifestRaw | ConvertFrom-Json
$RepoTags = @($ManifestObj[0].RepoTags)

if ($RepoTags.Count -ne 1 -or $RepoTags[0] -ne $SingleTag) {
    throw "RepoTags 校验未通过！实际值: $($RepoTags -join ', ')，期望唯一值: $SingleTag"
}

$FileInfo = Get-Item -LiteralPath $TarFilePath
$SizeMB = [Math]::Round($FileInfo.Length / 1MB, 2)

Write-Host "✓ 校验通过！RepoTags 唯一值: $($RepoTags[0])" -ForegroundColor Green
Write-Host "✓ 导出路径: $($FileInfo.FullName)" -ForegroundColor Green
Write-Host "✓ 文件大小: ${SizeMB} MB ($($FileInfo.Length) bytes)" -ForegroundColor Green
