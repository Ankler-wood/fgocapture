# Only use the existing release identity. No enrollment, trust changes or export.
$ErrorActionPreference = 'Stop'
$exe = Join-Path (Split-Path -Parent $PSScriptRoot) 'FGOCapture.exe'
$thumb = '2F68AC2B254BD0B848D6F654F9129E0AD5516FE4'
$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert |
    Where-Object { $_.Thumbprint -eq $thumb -and $_.HasPrivateKey -and $_.NotAfter -gt (Get-Date) -and $_.NotBefore -lt (Get-Date) }
if (-not $cert) { throw "Release signing certificate unavailable" }
if ((Get-AuthenticodeSignature -FilePath $exe).Status -ne 'NotSigned') { throw "Expected unsigned input" }
Set-AuthenticodeSignature -FilePath $exe -Certificate $cert -HashAlgorithm SHA256 | Out-Null
$sig = Get-AuthenticodeSignature -FilePath $exe
if ($sig.SignerCertificate.Thumbprint -ne $thumb -or $sig.Status -eq 'HashMismatch') { throw "Signing failed" }
Write-Output "Signing identity $thumb, Windows trust status $($sig.Status)"
