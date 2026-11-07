$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
Set-Location (Join-Path $PSScriptRoot '..')

python -m PyInstaller --noconfirm --clean --onefile --name network-sidecar `
    --distpath build/network-desk-windows --workpath build/network-sidecar `
    --specpath build/network-sidecar --paths . `
    --add-data "$(Resolve-Path contract/schema.json):contract" `
    --add-data "$(Resolve-Path contract/fixtures.json):contract" `
    --add-data "$(Resolve-Path contract/agent-tools.json):contract" backend/sidecar.py

npm --prefix frontend run tauri -- build --no-bundle -- --locked

$stage = New-Item -ItemType Directory -Force dist/network-desk/windows
Copy-Item frontend/src-tauri/target/release/network-desk.exe (Join-Path $stage NetworkDesk.exe)
Copy-Item build/network-desk-windows/network-sidecar.exe $stage
$certificate = New-SelfSignedCertificate -Type CodeSigningCert -Subject 'CN=Network Desk' `
    -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddYears(3)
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
}
$version = (Get-Content frontend/src-tauri/tauri.conf.json -Raw | ConvertFrom-Json).version -replace '\.0\.0$', ''
$archive = "dist/network-desk/NetworkDesk-Windows-x64-v$version.zip"
@{ product = 'NetworkDesk'; version = (Get-Content frontend/src-tauri/tauri.conf.json -Raw | ConvertFrom-Json).version } | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $stage 'networkdesk-version.json')
Compress-Archive -Path (Join-Path $stage '*.exe'), (Join-Path $stage 'networkdesk-version.json') -DestinationPath $archive -Force
python scripts/make_checksum.py $archive
