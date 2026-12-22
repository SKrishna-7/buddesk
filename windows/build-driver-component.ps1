# Run on a Windows release machine with the WDK SignTool and NSIS on PATH.
param(
    [Parameter(Mandatory=$true)][string]$DriverDirectory,
    [Parameter(Mandatory=$true)][string]$OutputFile
)
$ErrorActionPreference = 'Stop'
$directory = (Resolve-Path -LiteralPath $DriverDirectory).Path
$catalog = Join-Path $directory 'NTPodsAAP.cat'
$signature = Get-AuthenticodeSignature -LiteralPath $catalog
if ($signature.Status -ne 'Valid' -or
    $signature.SignerCertificate.Subject -notmatch '(^|, )O=Microsoft Corporation(,|$)') {
    throw 'Expected a trusted Microsoft production driver catalog.'
}
foreach ($name in 'NTPodsAAP.inf','NTPodsAAP.sys') {
    & signtool.exe verify /kp /c $catalog (Join-Path $directory $name)
    if ($LASTEXITCODE -ne 0) { throw "Kernel-policy catalog verification failed for $name" }
}
$outputPath = [IO.Path]::GetFullPath($OutputFile)
& makensis.exe "/DDRIVER_DIR=$directory" "/DDRIVER_SETUP=$outputPath" (Join-Path $PSScriptRoot 'aap-driver-setup.nsi')
if ($LASTEXITCODE -ne 0) { throw 'Driver component compilation failed' }
