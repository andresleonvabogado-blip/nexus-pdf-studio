param([Parameter(Mandatory=$true)][string]$OutputFile)
$ErrorActionPreference = 'Stop'
try {
    $dialog = New-Object -ComObject WIA.CommonDialog
    $image = $dialog.ShowAcquireImage(1, 0, 0, '{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}', $true, $true, $false)
    if ($null -eq $image) { exit 2 }
    $image.SaveFile($OutputFile)
    exit 0
} catch { Write-Error $_; exit 1 }
