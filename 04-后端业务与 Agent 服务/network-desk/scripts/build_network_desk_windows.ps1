# Local build tweak: PS 5.1 turns native stderr (PyInstaller INFO logs) into terminating errors.
# CI uses PowerShell 7; keep Stop semantics out here and rely on explicit artifact checks instead.
$ErrorActionPreference = 'Continue'
Set-Location (Join-Path $PSScriptRoot '..')

python -m PyInstaller --noconfirm --clean --onefile --name network-sidecar `
    --icon "$(Resolve-Path frontend/src-tauri/icons/icon.ico)" `
    --distpath build/network-desk-windows --workpath build/network-sidecar `
    --specpath build/network-sidecar --paths . `
    --add-data "$(Resolve-Path contract/schema.json):contract" `
    --add-data "$(Resolve-Path contract/fixtures.json):contract" `
    --add-data "$(Resolve-Path contract/agent-tools.json):contract" backend/sidecar.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }

npm --prefix frontend run tauri -- build --no-bundle -- --locked
if ($LASTEXITCODE -ne 0) { throw 'Tauri build failed' }

$stage = New-Item -ItemType Directory -Force dist/network-desk/windows
$targetDir = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { 'frontend/src-tauri/target' }
Copy-Item (Join-Path $targetDir 'release/network-desk.exe') (Join-Path $stage NetworkDesk.exe) -ErrorAction Stop
Copy-Item build/network-desk-windows/network-sidecar.exe $stage
$pfxPath = $null
if ($env:NETWORK_DESK_WINDOWS_PFX -and $env:NETWORK_DESK_WINDOWS_PFX_PASSWORD) {
    $pfxPath = Join-Path ([System.IO.Path]::GetTempPath()) ('networkdesk-' + [guid]::NewGuid().ToString() + '.p12')
    [System.IO.File]::WriteAllBytes($pfxPath, [Convert]::FromBase64String($env:NETWORK_DESK_WINDOWS_PFX))
    $password = ConvertTo-SecureString $env:NETWORK_DESK_WINDOWS_PFX_PASSWORD -AsPlainText -Force
    $certificate = Import-PfxCertificate -FilePath $pfxPath -Password $password -CertStoreLocation 'Cert:\CurrentUser\My'
    $expected = (Get-Content frontend/src-tauri/signing/windows-cert.sha256 -Raw).Trim()
    $actual = $certificate.GetCertHashString([System.Security.Cryptography.HashAlgorithmName]::SHA256).ToLowerInvariant()
    if ($actual -ne $expected) { throw 'Project signing certificate identity mismatch' }
} else {
    $certificate = New-SelfSignedCertificate -Type CodeSigningCert -Subject 'CN=Network Desk Candidate' `
        -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddYears(1)
    Write-Warning 'Temporary candidate signer: stable project PFX was not supplied.'
}
try {
    foreach ($file in Get-ChildItem -LiteralPath $stage -Filter '*.exe') {
        $signature = Set-AuthenticodeSignature -FilePath $file.FullName -Certificate $certificate -HashAlgorithm SHA256
        if ($signature.SignerCertificate.Thumbprint -ne $certificate.Thumbprint -or
            $signature.Status -in @('NotSigned', 'HashMismatch', 'NotSupportedFileFormat', 'Incompatible')) {
            throw "Signing failed for $($file.Name): $($signature.StatusMessage)"
        }
    }
} finally {
    Remove-Item "Cert:\CurrentUser\My\$($certificate.Thumbprint)"
    if ($pfxPath) { Remove-Item -LiteralPath $pfxPath }
}
$version = (Get-Content frontend/src-tauri/tauri.conf.json -Raw | ConvertFrom-Json).version -replace '\.0\.0$', ''
$archive = "dist/network-desk/一网通-Windows-x64-v$version.zip"
@{ product = 'NetworkDesk'; version = (Get-Content frontend/src-tauri/tauri.conf.json -Raw | ConvertFrom-Json).version } | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $stage 'networkdesk-version.json')
Compress-Archive -Path (Join-Path $stage '*.exe'), (Join-Path $stage 'networkdesk-version.json') -DestinationPath $archive -Force
python scripts/make_checksum.py $archive
