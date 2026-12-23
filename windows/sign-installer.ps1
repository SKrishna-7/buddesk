# Run on the publisher's Windows signing machine with Windows SDK SignTool on PATH.
param(
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{40}$')][string]$Thumbprint,
    [Parameter(Mandatory)][uri]$TimestampUrl
)
$ErrorActionPreference = 'Stop'
$path = (Resolve-Path -LiteralPath $Installer).ProviderPath
$tool = (Get-Command signtool.exe -CommandType Application).Source
& $tool sign /s My /sha1 $Thumbprint /fd SHA256 /tr $TimestampUrl.AbsoluteUri /td SHA256 $path
if ($LASTEXITCODE -ne 0) { throw 'Installer signing failed.' }
& $tool verify /pa /all /tw $path
if ($LASTEXITCODE -ne 0) { throw 'Installer signature or timestamp verification failed.' }
$signature = Get-AuthenticodeSignature -LiteralPath $path
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $Thumbprint) {
    throw 'Installer does not have the expected trusted publisher signature.'
}
