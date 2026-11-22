[CmdletBinding(DefaultParameterSetName = 'Verify')]
param(
    [Parameter(Mandatory)] [string] $Installer,
    [Parameter(Mandatory, ParameterSetName = 'Sign')]
    [ValidatePattern('^[0-9A-Fa-f]{40}$')] [string] $CertificateThumbprint,
    [Parameter(Mandatory, ParameterSetName = 'Sign')] [uri] $TimestampServer,
    [Parameter(ParameterSetName = 'Sign')] [switch] $MachineStore,
    [Parameter(ParameterSetName = 'Verify')] [switch] $WriteChecksum
)

$ErrorActionPreference = 'Stop'
$setup = Get-Item -LiteralPath $Installer
if ($setup.PSIsContainer -or $setup.Name -notmatch '^VideoWorkbench-v\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?-Windows-x64-Setup\.exe$') {
    throw 'Select a VideoWorkbench Windows Setup.exe.'
}

$signing = $PSCmdlet.ParameterSetName -eq 'Sign'
if ($signing) {
    if (!$TimestampServer.IsAbsoluteUri -or $TimestampServer.Scheme -notin @('http', 'https')) {
        throw 'Use the certificate issuer''s RFC 3161 timestamp URL.'
    }
    $store = if ($MachineStore) { 'Cert:\LocalMachine\My' } else { 'Cert:\CurrentUser\My' }
    $certificate = Get-Item -LiteralPath (Join-Path $store $CertificateThumbprint) -ErrorAction SilentlyContinue
    $now = Get-Date
    if (!$certificate -or !$certificate.HasPrivateKey -or $certificate.NotBefore -gt $now -or
        $certificate.NotAfter -lt $now -or $certificate.EnhancedKeyUsageList.ObjectId -notcontains '1.3.6.1.5.5.7.3.3') {
        throw 'The specified active code-signing certificate with its private key is unavailable.'
    }
    $signTool = (Get-Command signtool.exe -ErrorAction SilentlyContinue).Source
    if (!$signTool) {
        $kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
        $signTool = Get-Item -Path "$kits\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
            Sort-Object { [version] $_.Directory.Parent.Name } -Descending |
            Select-Object -ExpandProperty FullName -First 1
    }
    if (!$signTool) { throw 'Install SignTool from the Windows SDK.' }
    $storeArgs = if ($MachineStore) { @('/sm') } else { @() }
    $signArgs = @('sign', '/fd', 'SHA256', '/s', 'My') + @($storeArgs) +
        @('/sha1', $CertificateThumbprint, '/tr', $TimestampServer.AbsoluteUri, '/td', 'SHA256', $setup.FullName)
    & $signTool @signArgs
    if ($LASTEXITCODE) { throw "SignTool failed with exit code $LASTEXITCODE." }
}

$signature = Get-AuthenticodeSignature -LiteralPath $setup.FullName
if ($signature.Status -ne 'Valid' -or $signature.SignatureType -ne 'Authenticode' -or !$signature.TimeStamperCertificate) {
    throw "Expected a trusted, timestamped Authenticode signature. Windows returned $($signature.Status)."
}
if ($signing -and $signature.SignerCertificate.Thumbprint -ne $CertificateThumbprint) {
    throw 'The signer does not match the requested certificate.'
}
$digest = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
$checksumFile = $setup.FullName + '.sha256'
$checksumLine = "$digest  $($setup.Name)"
if ($signing -or $WriteChecksum) {
    Set-Content -LiteralPath $checksumFile -Value $checksumLine -Encoding ASCII
} elseif ((Get-Content -LiteralPath $checksumFile -Raw -Encoding ASCII).Trim() -cne $checksumLine) {
    throw 'The installer SHA-256 does not match the published checksum.'
}
Write-Output "Publisher: $($signature.SignerCertificate.Subject)"
Write-Output "SHA-256: $digest"
