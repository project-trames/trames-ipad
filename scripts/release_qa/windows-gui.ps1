# SPDX-License-Identifier: GPL-3.0-or-later
param([string]$Executable,[string]$Ready,[string]$Stop,[int]$Seconds=900)
$ErrorActionPreference='Stop'
$p=$null
try {
 # An existing interactive launcher already owns presentation. Never close it.
 $existing=Get-CimInstance Win32_Process | Where-Object {$_.ExecutablePath -eq $Executable -and $_.CommandLine -notmatch '--presenter' -and $_.SessionId -eq (Get-Process -Id $PID).SessionId}
 if($existing){[IO.File]::WriteAllText($Ready,'existing');return}
 $p=Start-Process -FilePath $Executable -ArgumentList '--no-tray' -PassThru
 [IO.File]::WriteAllText($Ready,'owned')
 $deadline=[DateTime]::UtcNow.AddSeconds($Seconds)
 while(-not (Test-Path -LiteralPath $Stop) -and [DateTime]::UtcNow -lt $deadline -and -not $p.HasExited){Start-Sleep -Milliseconds 200}
} finally {
 if($null -ne $p -and -not $p.HasExited){$null=$p.CloseMainWindow();if(-not $p.WaitForExit(3000)){$p.Kill();$p.WaitForExit()}}
}
