$ErrorActionPreference = "Stop"
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @"
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Diagnostics;
using System.Runtime.InteropServices;

public class SeerWindow {
    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int x, y, right, bottom; }
    [StructLayout(LayoutKind.Sequential)]
    struct LastInput { public uint size, tick; }
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h, out Rect r);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out int id);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h, ref Point point);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out Point point);
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LastInput info);
    [DllImport("user32.dll")] static extern void mouse_event(uint flags, int dx, int dy, int data, UIntPtr extra);
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);

    readonly IntPtr window;
    readonly int process;
    readonly Stopwatch age = new Stopwatch();
    readonly byte[] pixels = new byte[1600 * 900 * 3];
    uint last;
    bool armed, started;
    public SeerWindow(IntPtr handle, int id) {
        SetThreadDpiAwarenessContext(new IntPtr(-4));
        window = handle;
        process = id;
    }
    void CheckWindow() {
        int id;
        Rect r;
        if (GetWindowThreadProcessId(window, out id) == 0 || id != process ||
            IsIconic(window) || !IsWindowVisible(window) ||
            !GetClientRect(window, out r) || r.right != 1600 || r.bottom != 900)
            throw new Exception("need the original visible 1600x900 Seer window");
    }
    uint LastEvent() {
        var info = new LastInput { size = 8 };
        if (!GetLastInputInfo(ref info)) throw new Exception("cannot check input");
        return info.tick;
    }
    public void Capture() {
        armed = false;
        CheckWindow();
        if (started && last != LastEvent()) throw new Exception("operator input detected");
        last = LastEvent();
        age.Restart();
        bool active = GetForegroundWindow() == window;
        using (var bitmap = new Bitmap(1600, 900, PixelFormat.Format24bppRgb)) {
            using (var graphics = Graphics.FromImage(bitmap)) {
                IntPtr dc = graphics.GetHdc();
                try {
                    if (!PrintWindow(window, dc, 3)) throw new Exception("cannot read game window");
                } finally { graphics.ReleaseHdc(dc); }
            }
            var data = bitmap.LockBits(new Rectangle(0,0,1600,900), ImageLockMode.ReadOnly, bitmap.PixelFormat);
            try { Marshal.Copy(data.Scan0, pixels, 0, pixels.Length); }
            finally { bitmap.UnlockBits(data); }
        }
        armed = active && GetForegroundWindow() == window;
        Console.WriteLine(armed ? "active" : "inactive");
        var stream = Console.OpenStandardOutput();
        stream.Write(pixels, 0, pixels.Length);
        stream.Flush();
    }
    Point Guard(int x, int y) {
        CheckWindow();
        var point = new Point(x,y);
        if (age.ElapsedMilliseconds > 900 || GetForegroundWindow() != window ||
            !ClientToScreen(window, ref point) || WindowFromPoint(point) != window)
            throw new Exception("stale view, lost focus or obstructed target");
        foreach (int key in new int[] {1, 2, 4, 16, 17, 18, 27, 91, 92})
            if (GetAsyncKeyState(key) < 0) throw new Exception("operator input");
        return point;
    }
    public void Act(string op, int y) {
        if (!armed) throw new Exception("no fresh foreground frame");
        armed = false;
        int x, drag = 0;
        switch (op) {
        case "replay":
            if (y < 195 || y > 798) throw new Exception("clipped row");
            x = 1492; break;
        case "leave": x=923; y=830; break;
        case "draft": x=800; y=804; break;
        case "up": case "down":
            x = 1319; drag = op == "up" ? 260 : -260;
            y = 489 - drag/2; break;
        default: throw new Exception("unknown control");
        }
        Point p = Guard(x,y);
        if (last != LastEvent() || !SetCursorPos(p.X,p.Y)) throw new Exception("pointer in use");
        System.Threading.Thread.Sleep(85);
        Point actual;
        if (Guard(x,y) != p || !GetCursorPos(out actual) || actual != p)
            throw new Exception("pointer moved");
        mouse_event(2,0,0,0,UIntPtr.Zero);
        try {
            System.Threading.Thread.Sleep(70);
            if (drag != 0) {
                var start = p;
                for (int i=1; i<=20; i++) {
                    var next = new Point(start.X, start.Y + drag*i/20);
                    if (GetForegroundWindow() != window || WindowFromPoint(next) != window ||
                        !GetCursorPos(out actual) || actual != p || GetAsyncKeyState(27)<0)
                        throw new Exception("interrupted scroll");
                    if (!SetCursorPos(next.X,next.Y)) throw new Exception("scroll interrupted");
                    p=next;
                    System.Threading.Thread.Sleep(16);
                }
                System.Threading.Thread.Sleep(200);
            }
        } finally { mouse_event(4,0,0,0,UIntPtr.Zero); }
        System.Threading.Thread.Sleep(90);
        if (!GetCursorPos(out actual) || p != actual || GetForegroundWindow() != window)
            throw new Exception("lost focus or mouse control");
        started = true;
        last = LastEvent();
        Console.WriteLine("done");
    }
}
"@
$clients = @(Get-Process -Name Seer | Where-Object {
    $_.MainWindowHandle -ne 0 -and $_.Path.EndsWith("\NewSeer\Seer.exe", [StringComparison]::OrdinalIgnoreCase)
})
if ($clients.Count -ne 1) { throw "expected one NewSeer client" }
$client = [SeerWindow]::new($clients[0].MainWindowHandle, $clients[0].Id)
[Console]::WriteLine("ready")
while ($null -ne ($line = [Console]::ReadLine())) {
    try {
        if ($line -eq "capture") { $client.Capture() }
        elseif ($line -match "^([a-z]+) ([0-9]{1,3})$") { $client.Act($Matches[1], [int]$Matches[2]) }
        else { throw "invalid request" }
    } catch {
        [Console]::WriteLine($_.Exception.GetBaseException().Message)
        break
    }
}
