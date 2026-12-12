# SPDX-License-Identifier: GPL-3.0-or-later
param([string]$Configuration)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Drawing
Add-Type @'
using System;using System.Runtime.InteropServices;
public static class FirstLaunchWindow {
 [DllImport("user32.dll")]public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")]public static extern bool GetWindowRect(IntPtr h,out Rect r);
 [DllImport("user32.dll")]public static extern bool SetProcessDPIAware();
 public struct Rect {public int Left,Top,Right,Bottom;}
}
'@
[FirstLaunchWindow]::SetProcessDPIAware()|Out-Null
$c=Get-Content -Raw -Encoding UTF8 -LiteralPath $Configuration | ConvertFrom-Json
$output=$c.output;$gui=$null;$stage='initial';$result=@{status='failed';name=$c.name};$terminalOwned=$false;$upgrading=$c.mode -eq 'upgrade'
function Invoke-QACommand {
 param([string[]]$arguments)
 foreach($arg in $arguments){if($arg -notmatch '^[A-Za-z0-9_./-]+$'){throw ('Unexpected QA command argument: '+($arguments|ConvertTo-Json -Compress))}}
 $info=[Diagnostics.ProcessStartInfo]::new();$info.FileName=$c.cli;$info.Arguments=($arguments -join ' ')
 $info.UseShellExecute=$false;$info.CreateNoWindow=$true;$info.RedirectStandardOutput=$true;$info.RedirectStandardError=$true
 $info.StandardOutputEncoding=[Text.UTF8Encoding]::new($false);$info.StandardErrorEncoding=[Text.UTF8Encoding]::new($false)
 $p=[Diagnostics.Process]::Start($info)
 try {
  $stdout=$p.StandardOutput.ReadToEndAsync();$stderr=$p.StandardError.ReadToEndAsync()
  if(-not $p.WaitForExit(30000)){$p.Kill();$p.WaitForExit();throw 'QA CLI timed out'}
  $message=$stderr.Result
  if($message){[IO.File]::AppendAllText((Join-Path $output 'cli.stderr.log'),$message,[Text.UTF8Encoding]::new($false))}
  if($p.ExitCode -ne 0){throw ('QA CLI '+($arguments -join ' ')+' failed '+$p.ExitCode+': '+$message)}
  return $stdout.Result
 } finally {$p.Dispose()}
}
function Snapshot {return (Invoke-QACommand -arguments @('env','list')|ConvertFrom-Json).environments}
function FindId([string]$id){$root.FindFirst([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,$id))}
function FindButton([string[]]$names){$buttons=$root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Button));foreach($button in $buttons){foreach($name in $names){if($button.Current.Name.EndsWith($name,[StringComparison]::Ordinal) -and $button.Current.IsEnabled -and -not $button.Current.IsOffscreen){return $button}}};return $null}
function WaitFor([scriptblock]$query,[int]$seconds=30) {$end=[DateTime]::UtcNow.AddSeconds($seconds);do{$value=& $query;if($value){return $value};Start-Sleep -Milliseconds 100}while([DateTime]::UtcNow -lt $end);throw ('QA UI condition timed out at '+$script:stage)}
function Invoke($element){if($null -eq $element){throw ('Missing UI control at '+$stage)};([Windows.Automation.InvokePattern]$element.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)).Invoke()}
function Primary {Invoke (WaitFor {$item=FindId 'PrimaryButton';if($null -ne $item -and $item.Current.IsEnabled){$item}})}
function Stage([string]$value){$script:stage=$value;[IO.File]::WriteAllText((Join-Path $output 'stage.log'),$value)}
function Capture([string]$name){$null=[FirstLaunchWindow]::SetForegroundWindow($gui.MainWindowHandle);Start-Sleep -Milliseconds 300;$r=[FirstLaunchWindow+Rect]::new();if(-not [FirstLaunchWindow]::GetWindowRect($gui.MainWindowHandle,[ref]$r)){throw 'No native manager geometry'};$b=[Drawing.Bitmap]::new($r.Right-$r.Left,$r.Bottom-$r.Top);$g=[Drawing.Graphics]::FromImage($b);try{$g.CopyFromScreen($r.Left,$r.Top,0,0,$b.Size);$b.Save((Join-Path $output ($name+'.png')),[Drawing.Imaging.ImageFormat]::Png)}finally{$g.Dispose();$b.Dispose()}}
try {
 if(-not $upgrading -and @(Snapshot).Count -ne 0){throw 'Fresh Dev registry is not empty'}
 # Match launching from the desktop: Task Scheduler's job can reject the
 # resident's CREATE_BREAKAWAY_FROM_JOB, so the UI must be Explorer's child.
 $launched=[DateTime]::UtcNow
 (New-Object -ComObject Shell.Application).ShellExecute($c.manager,'--no-tray',(Split-Path $c.manager -Parent),'open',1)
 $gui=WaitFor {Get-Process 'Trames.WinUI' -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $c.manager -and $_.StartTime.ToUniversalTime() -ge $launched}}
 [IO.File]::WriteAllText((Join-Path $output 'native-manager.json'),(@{pid=$gui.Id;start_ticks=[string]$gui.StartTime.ToUniversalTime().Ticks}|ConvertTo-Json -Compress))
 $null=WaitFor {$gui.Refresh();if($gui.MainWindowHandle -ne [IntPtr]::Zero){return $true}}
 $root=[Windows.Automation.AutomationElement]::FromHandle($gui.MainWindowHandle)
 Stage 'first-launch';Capture 'first-launch'
 if($upgrading){
  Stage 'legacy-fields';$rows=@(Snapshot)
  [IO.File]::WriteAllText((Join-Path $output 'upgrade-list.json'),($rows|ConvertTo-Json -Depth 12),[Text.UTF8Encoding]::new($false))
  if($rows.Count -ne 1 -or $null -ne $rows[0].error -or $rows[0].config.environment.name -ne $c.name){throw 'Current Dev rejected Stable-created data with retired/unknown fields'}
 }else{
 Invoke (WaitFor {FindButton @('新建环境…','New Environment…','新建环境...','New Environment...')})
 Stage 'source';$source=WaitFor {FindId 'environment.create.source.alpine'};Invoke $source;Primary
 Stage 'configuration';$name=WaitFor {FindId 'environment.create.name'}
 ([Windows.Automation.ValuePattern]$name.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)).SetValue($c.name)
 Primary
 Stage 'review'
 $checkbox=$root.FindFirst([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::CheckBox))
 if($null -ne $checkbox){$toggle=[Windows.Automation.TogglePattern]$checkbox.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern);if($toggle.Current.ToggleState -eq [Windows.Automation.ToggleState]::On){$toggle.Toggle()}}
 Capture 'create-review';Primary
 Stage 'creating-environment'
 $null=WaitFor {@(Snapshot | Where-Object {$_.config.environment.name -eq $c.name -and $null -eq $_.error}).Count -eq 1} 240
 Capture 'environment-created'
 }
 Stage 'finding-start';Invoke (WaitFor {$script:root=[Windows.Automation.AutomationElement]::FromHandle($gui.MainWindowHandle);FindButton @('启动环境','Start Environment')})
 Stage 'waiting-for-running'
 $null=WaitFor {@(Snapshot | Where-Object {$_.config.environment.name -eq $c.name -and $_.running}).Count -eq 1} 60
 Stage 'first-cli-command'
 $nonce='tramesqa'+$c.token
 if((Invoke-QACommand -arguments @('env','exec',$c.name,'--no-pty','--','/bin/echo',$nonce)).TrimEnd("`r","`n") -cne $nonce){throw 'Fresh guest CLI command bytes differ'}
 $result=@{status='blocked';name=$c.name;reason='Native Windows Terminal UI input is not bound in this runner; GUI first launch/create/start and the CLI first command were verified.';assertions=@{empty_first_launch=$true;gui_create=$true;gui_start=$true;cli_first_command=$true;native_terminal_command=$false};scope='actual installed Dev data path with denied host grants; no package-installer or native Terminal typing claim'}
 $wt=Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\wt.exe'
 if($upgrading){
  $result=@{status='completed';name=$c.name;assertions=@{native_ui_visible=$true;legacy_fields_accepted=$true;old_environment_started=$true;command_output=$true};scope='Actual Stable-created data and retired fields loaded by current Dev GUI, native GUI start and exact CLI nonce; no package-installer claim'}
 }elseif(Test-Path -LiteralPath $wt){
  Stage 'native-terminal-command'
  $terminalTitle='TramesQA:'+$c.token
  $terminalImage=Join-Path $output 'native-terminal.png'
  # Always a new native Terminal window; never add a QA tab to a user window.
  (New-Object -ComObject Shell.Application).ShellExecute($wt,('-w new new-tab --title '+$terminalTitle+' --suppressApplicationTitle "'+$c.cli+'" env shell '+$c.name),(Split-Path $c.cli -Parent),'open',1)
  $terminalOwned=$true
  $command='echo '+$nonce+'; touch /tmp/'+$nonce
  $encoded=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($command))
  & powershell -NoProfile -ExecutionPolicy Bypass -File $c.terminal_capture -Token $c.token -Title $terminalTitle -Output $terminalImage -InputBase64 $encoded -UnicodeInput
  if($LASTEXITCODE -ne 0){throw 'Native Windows Terminal keyboard/capture failed'}
  $null=WaitFor {try{$null=Invoke-QACommand -arguments @('env','exec',$c.name,'--no-pty','--','/bin/busybox','test','-f',('/tmp/'+$nonce));$true}catch{$false}} 15
  & powershell -NoProfile -ExecutionPolicy Bypass -File $c.terminal_capture -Token $c.token -Title $terminalTitle -Output (Join-Path $output 'native-terminal-before-close.png') -Close
  if($LASTEXITCODE -ne 0){throw 'Native Windows Terminal close failed'}
  $terminalOwned=$false
  $result.status='completed';$result.reason='';$result.assertions.native_terminal_command=$true
  $result.scope='actual Dev empty data path, GUI creation/start, native Windows Terminal with Windows Unicode text input, exact guest sentinel, original data restored; no package-installer or IME composition claim'
 }else{$result.reason='Windows Terminal is not installed; GUI first launch/create/start and CLI first command verified'}
} catch {
 $result=@{status='failed';name=$c.name;reason=($_|Out-String);stage=$stage}
 try {Capture 'failure';$nodes=$root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition);$tree=@(foreach($node in $nodes){@{id=$node.Current.AutomationId;name=$node.Current.Name;enabled=$node.Current.IsEnabled;offscreen=$node.Current.IsOffscreen;type=$node.Current.ControlType.ProgrammaticName}});[IO.File]::WriteAllText((Join-Path $output 'failure-controls.json'),($tree|ConvertTo-Json -Depth 4),[Text.UTF8Encoding]::new($false));[IO.File]::WriteAllText((Join-Path $output 'failure-environments.json'),(Invoke-QACommand -arguments @('env','list')),[Text.UTF8Encoding]::new($false))}catch{}
}
finally {
 if($terminalOwned){try{& powershell -NoProfile -ExecutionPolicy Bypass -File $c.terminal_capture -Token $c.token -Title $terminalTitle -Output (Join-Path $output 'native-terminal-cleanup.png') -Close}catch{}}
 if($null -ne $gui -and -not $gui.HasExited){$null=$gui.CloseMainWindow();if(-not $gui.WaitForExit(10000)){$gui.Kill();$gui.WaitForExit()}}
 [IO.File]::WriteAllText((Join-Path $output 'native-result.json'),($result|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
}
exit $(if($result.status -eq 'failed'){1}else{0})
