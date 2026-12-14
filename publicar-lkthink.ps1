[CmdletBinding()]
param(
    [string]$Version,
    [switch]$SkipTests,
    [switch]$Publish,
    [switch]$TestPyPI
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$PyProject = Join-Path $ProjectRoot "pyproject.toml"
if (-not (Test-Path $PyProject)) {
    throw "pyproject.toml não encontrado em: $ProjectRoot"
}

Write-Host "`n=== LKThink Agent | Release ===" -ForegroundColor Cyan

$Toml = Get-Content $PyProject -Raw
$VersionMatch = [regex]::Match($Toml, '(?m)^\s*version\s*=\s*["'']([^"'']+)["'']')
if (-not $VersionMatch.Success) {
    throw "Não foi possível localizar version = `"x.y.z`" no pyproject.toml."
}

$CurrentVersion = $VersionMatch.Groups[1].Value
if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = $CurrentVersion
}
elseif ($Version -ne $CurrentVersion) {
    throw "A versão informada ($Version) não corresponde à do pyproject.toml ($CurrentVersion). Atualize o pyproject.toml primeiro."
}

Write-Host "Versão: $Version" -ForegroundColor Green

Write-Host "`n[1/7] Instalando/atualizando ferramentas..." -ForegroundColor Yellow
python -m pip install --upgrade build twine
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar build/twine." }

if (-not $SkipTests) {
    Write-Host "`n[2/7] Executando testes..." -ForegroundColor Yellow
    python -m pytest -v
    if ($LASTEXITCODE -ne 0) { throw "Os testes falharam. Publicação cancelada." }
}
else {
    Write-Host "`n[2/7] Testes ignorados por parâmetro -SkipTests." -ForegroundColor DarkYellow
}

Write-Host "`n[3/7] Limpando artefatos antigos..." -ForegroundColor Yellow
$PathsToRemove = @(
    (Join-Path $ProjectRoot "dist"),
    (Join-Path $ProjectRoot "build"),
    (Join-Path $ProjectRoot "src\lkthink_agent.egg-info")
)
foreach ($Path in $PathsToRemove) {
    if (Test-Path $Path) { Remove-Item $Path -Recurse -Force }
}

Write-Host "`n[4/7] Gerando wheel e source distribution..." -ForegroundColor Yellow
python -m build
if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar os pacotes." }

Write-Host "`n[5/7] Validando os pacotes..." -ForegroundColor Yellow
$DistFiles = @(Get-ChildItem (Join-Path $ProjectRoot "dist") -File | ForEach-Object { $_.FullName })
if ($DistFiles.Count -lt 2) { throw "Esperados wheel e source distribution em dist/." }
python -m twine check @DistFiles
if ($LASTEXITCODE -ne 0) { throw "Validação do Twine falhou." }

if ($Publish) {
    Write-Host "`n[6/7] Publicando versão $Version..." -ForegroundColor Yellow
    if ($TestPyPI) {
        python -m twine upload --repository testpypi @DistFiles
    }
    else {
        python -m twine upload @DistFiles
    }
    if ($LASTEXITCODE -ne 0) { throw "Upload falhou." }
}
else {
    Write-Host "`n[6/7] Publicação não executada. Use -Publish para enviar ao repositório." -ForegroundColor DarkYellow
}

if ($Publish -and -not $TestPyPI) {
    Write-Host "`n[7/7] Instalando versão publicada para conferência..." -ForegroundColor Yellow
    python -m pip install --upgrade "lkthink-agent==$Version"
    if ($LASTEXITCODE -ne 0) { throw "Upload concluído, mas a instalação de verificação falhou." }
    python -m pip show lkthink-agent
}
elseif ($Publish -and $TestPyPI) {
    Write-Host "`n[7/7] Publicado no TestPyPI. Teste em ambiente virtual separado." -ForegroundColor Cyan
}
else {
    Write-Host "`n[7/7] Build e validação concluídos. Nenhum upload foi feito." -ForegroundColor Green
}

Write-Host "`nProcesso concluído." -ForegroundColor Green
