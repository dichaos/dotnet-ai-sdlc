[CmdletBinding()]
param([int]$KeepDays = 10)

$ReportsRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Dated = Get-ChildItem -Path $ReportsRoot -Directory |
    Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}$' } |
    Sort-Object Name -Descending

if ($Dated.Count -gt $KeepDays) {
    $Dated | Select-Object -Skip $KeepDays | ForEach-Object {
        Write-Host "[cleanup-reports] Removing old report archive: $($_.FullName)"
        Remove-Item $_.FullName -Recurse -Force
    }
}
