# SPDX-License-Identifier: GPL-3.0-or-later
param([string]$Token,[string]$Output,[switch]$Close,[string]$Title,[switch]$ExpectAbsent,[string]$InputBase64,[switch]$Resize,[switch]$UnicodeInput)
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
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern bool PostMessageW(IntPtr h,uint m,IntPtr w,IntPtr l);
 [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int w,int hgt,uint flags);
 [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
 [DllImport("user32.dll",SetLastError=true)] public static extern uint SendInput(uint n,Input[] p,int size);
 [StructLayout(LayoutKind.Sequential)] public struct Input {public uint type;public InputUnion u;}
 [StructLayout(LayoutKind.Explicit)] public struct InputUnion {[FieldOffset(0)]public Keyboard keyboard;[FieldOffset(0)]public Mouse mouse;}
 [StructLayout(LayoutKind.Sequential)] public struct Mouse {public int dx,dy;public uint data,flags,time;public UIntPtr extra;}
 [StructLayout(LayoutKind.Sequential)] public struct Keyboard {public ushort key,scan;public uint flags,time;public UIntPtr extra;}
 [DllImport("user32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)]public static extern short VkKeyScanW(char c);
 [DllImport("user32.dll",ExactSpelling=true)]public static extern uint MapVirtualKeyW(uint code,uint kind);
 public static bool Type(string text) {foreach(char c in text) {short key=VkKeyScanW(c);if(c>127||key<0||(key>>8)!=0)return false;ushort scan=(ushort)MapVirtualKeyW((uint)key,0);if(scan==0||!Key(0,scan,8)||!Key(0,scan,10))return false;}return Key(0,28,8)&&Key(0,28,10);}
 public static bool TypeUnicode(string text) {foreach(char c in text) {if(!Key(0,c,4)||!Key(0,c,6))return false;}return Key(0,28,8)&&Key(0,28,10);}
 static bool Key(ushort key,ushort scan,uint flags){var p=new Input();p.type=1;p.u.keyboard.key=key;p.u.keyboard.scan=scan;p.u.keyboard.flags=flags;return SendInput(1,new[]{p},Marshal.SizeOf(typeof(Input)))==1;}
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
$before=[QAWindow+Rect]::new();[QAWindow]::GetWindowRect($h,[ref]$before)|Out-Null
if($Resize){if(-not [QAWindow]::SetWindowPos($h,[IntPtr]::Zero,0,0,900,600,0x0006)){throw 'Native window resize failed'}}
if($InputBase64){if([QAWindow]::GetForegroundWindow() -ne $h){throw 'QA window did not receive keyboard focus; no input sent'};$text=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($InputBase64));$typed=if($UnicodeInput){[QAWindow]::TypeUnicode($text)}else{[QAWindow]::Type($text)};if(-not $typed){throw 'Native keyboard input failed'}}
if($Resize -or $InputBase64){Start-Sleep -Milliseconds 300}
$r=[QAWindow+Rect]::new();[QAWindow]::GetWindowRect($h,[ref]$r)|Out-Null
[IO.File]::WriteAllText(($Output+'.metadata.json'),(@{dpi=[QAWindow]::GetDpiForWindow($h);width=$r.Right-$r.Left;height=$r.Bottom-$r.Top;before_width=$before.Right-$before.Left;before_height=$before.Bottom-$before.Top;resize_requested=[bool]$Resize}|ConvertTo-Json -Compress))
$bitmap=[Drawing.Bitmap]::new($r.Right-$r.Left,$r.Bottom-$r.Top);$graphics=[Drawing.Graphics]::FromImage($bitmap)
try {$graphics.CopyFromScreen($r.Left,$r.Top,0,0,$bitmap.Size);$bitmap.Save($Output,[Drawing.Imaging.ImageFormat]::Png)} finally {$graphics.Dispose();$bitmap.Dispose()}

if($Close){if(-not [QAWindow]::PostMessageW($h,0x0010,[IntPtr]::Zero,[IntPtr]::Zero)){throw "Native WM_CLOSE failed"}}
