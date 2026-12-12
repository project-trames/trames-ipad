# SPDX-License-Identifier: GPL-3.0-or-later
param([string]$Token,[string]$Output,[switch]$Close,[string]$Title,[switch]$ExpectAbsent)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
Add-Type @'
using System;using System.Text;using System.Runtime.InteropServices;
public static class QAWindow {
 public delegate bool EnumProc(IntPtr h,IntPtr p);
 [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc c,IntPtr p);
 [DllImport("user32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] public static extern int GetWindowTextW(IntPtr h,StringBuilder text,int n);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h,out Rect r);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern bool PostMessageW(IntPtr h,uint m,IntPtr w,IntPtr l);
 public struct Rect {public int Left,Top,Right,Bottom;}
}
'@
[QAWindow]::SetProcessDPIAware()|Out-Null
$deadline=[DateTime]::UtcNow.AddSeconds(25)
$found=[System.Collections.Generic.List[IntPtr]]::new()
do {
 $found.Clear()
 $callback=[QAWindow+EnumProc]{param($h,$p);$text=[Text.StringBuilder]::new(1024);[QAWindow]::GetWindowTextW($h,$text,1024)|Out-Null;if([QAWindow]::IsWindowVisible($h) -and (($Title -and $text.ToString() -ceq $Title) -or (-not $Title -and $text.ToString().Contains('TramesQA:'+$Token)))){$found.Add($h)};return $true}
 [QAWindow]::EnumWindows($callback,[IntPtr]::Zero)|Out-Null
 if($ExpectAbsent){if($found.Count -ne 0){throw 'An existing matching window prevents safe QA ownership'};exit 0};if($found.Count -gt 0){break};Start-Sleep -Milliseconds 100
} while([DateTime]::UtcNow -lt $deadline)
if($found.Count -ne 1){throw 'Expected exactly one visible native QA window'}
$h=$found[0];[QAWindow]::SetForegroundWindow($h)|Out-Null;Start-Sleep -Milliseconds 300
$r=[QAWindow+Rect]::new();[QAWindow]::GetWindowRect($h,[ref]$r)|Out-Null
$bitmap=[Drawing.Bitmap]::new($r.Right-$r.Left,$r.Bottom-$r.Top);$graphics=[Drawing.Graphics]::FromImage($bitmap)
try {$graphics.CopyFromScreen($r.Left,$r.Top,0,0,$bitmap.Size);$bitmap.Save($Output,[Drawing.Imaging.ImageFormat]::Png)} finally {$graphics.Dispose();$bitmap.Dispose()}

if($Close){if(-not [QAWindow]::PostMessageW($h,0x0010,[IntPtr]::Zero,[IntPtr]::Zero)){throw "Native WM_CLOSE failed"}}
