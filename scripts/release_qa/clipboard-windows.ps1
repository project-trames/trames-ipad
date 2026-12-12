# SPDX-License-Identifier: GPL-3.0-or-later
param([string]$Configuration)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
$c=Get-Content -Raw -Encoding UTF8 -LiteralPath $Configuration | ConvertFrom-Json
$original=[Windows.Forms.Clipboard]::GetDataObject()
$saved=[Windows.Forms.DataObject]::new()
if($null -ne $original){foreach($format in $original.GetFormats($false)){$data=$original.GetData($format,$false);if($null -eq $data){throw 'Cannot preserve every original clipboard format'};$saved.SetData($format,$false,$data)}}
function Guest([string]$arguments,[string]$inputText='') {
 $info=[Diagnostics.ProcessStartInfo]::new();$info.FileName=$c.cli;$info.Arguments=$arguments
 $info.UseShellExecute=$false;$info.CreateNoWindow=$true;$info.RedirectStandardInput=$true;$info.RedirectStandardOutput=$true;$info.RedirectStandardError=$true
 $info.StandardOutputEncoding=[Text.UTF8Encoding]::new($false);$info.StandardErrorEncoding=[Text.UTF8Encoding]::new($false)
 $p=[Diagnostics.Process]::Start($info)
 try {
  $bytes=[Text.Encoding]::UTF8.GetBytes($inputText);$p.StandardInput.BaseStream.Write($bytes,0,$bytes.Length);$p.StandardInput.Close()
  $stdout=$p.StandardOutput.ReadToEndAsync();$stderr=$p.StandardError.ReadToEndAsync()
  if(-not $p.WaitForExit(30000)){$p.Kill();$p.WaitForExit();throw 'Guest clipboard command timed out'}
  if($p.ExitCode -ne 0){throw ('Guest clipboard command failed: '+$p.ExitCode+' '+$stderr.Result)}
  return $stdout.Result
 } finally {$p.Dispose()}
}
$changed=$false;$code=1
try {
 [Windows.Forms.Clipboard]::SetText($c.host_text);$changed=$true
 if((Guest $c.get_arguments) -cne $c.host_text){throw 'Host to guest clipboard bytes differ'}
 $null=Guest $c.set_arguments $c.guest_text
 if([Windows.Forms.Clipboard]::GetText() -cne $c.guest_text){throw 'Guest to host clipboard bytes differ'}
 $code=0
} catch {$_ | Out-String | Set-Content -Encoding UTF8 -LiteralPath ($Configuration+'.error.log')}
finally {
 if($changed){$text=[Windows.Forms.Clipboard]::GetText();if($text -ceq $c.host_text -or $text -ceq $c.guest_text){[Windows.Forms.Clipboard]::SetDataObject($saved,$true)}else{$code=3}}
 [IO.File]::WriteAllText($Configuration+'.result',[string]$code)
}
exit $code
