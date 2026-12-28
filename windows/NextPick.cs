using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("NextPick")]
[assembly: AssemblyProduct("NextPick")]
[assembly: AssemblyVersion("0.2.0.0")]

sealed class NextPickWindow : Form {
    static readonly string folder = AppDomain.CurrentDomain.BaseDirectory;
    static readonly bool personal = File.Exists(Path.Combine(folder,"personal.local"));
    static readonly string id = @"Local\NextPick." + (personal ? "Personal" : "Desktop");
    static readonly string origin = "http://127.0.0.1:" + (personal ? "8741" : "8742");
    readonly Color paper = Color.FromArgb(250,249,245);
    readonly NotifyIcon tray = new NotifyIcon();
    readonly WebView2 view = new WebView2();
    readonly Label status = new Label();
    readonly Process backend = new Process();
    readonly EventWaitHandle showSignal, quitSignal;
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer();
    bool closing, started, notified, ready;
    string route = "";
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    [STAThread]
    static int Main(string[] args) {
        SetProcessDPIAware();
        bool first;
        using (var mutex = new Mutex(true,id,out first))
        using (var show = new EventWaitHandle(false,EventResetMode.AutoReset,id+".Show"))
        using (var quit = new EventWaitHandle(false,EventResetMode.AutoReset,id+".Quit")) {
            bool stop = Array.IndexOf(args,"--quit")>=0;
            if (!first) {
                if(stop) quit.Set(); else show.Set();
                return 0;
            }
            if(stop) return 0;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using(var window = new NextPickWindow(show,quit)) Application.Run(window);
            return 0;
        }
    }

    NextPickWindow(EventWaitHandle show, EventWaitHandle quit) {
        showSignal=show; quitSignal=quit;
        Text="NextPick";
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        BackColor=paper;
        StartPosition=FormStartPosition.CenterScreen;
        var bounds=Screen.PrimaryScreen.WorkingArea;
        Size=new Size(Math.Min(1080,bounds.Width-48),Math.Min(900,bounds.Height-40));
        MinimumSize=new Size(460,430);
        status.Dock=DockStyle.Fill;
        status.Text="NextPick";
        status.Font=new Font("Georgia",31);
        status.TextAlign=ContentAlignment.MiddleCenter;
        status.ForeColor=Color.FromArgb(33,31,27);
        view.DefaultBackgroundColor=paper;
        view.Dock=DockStyle.Fill;
        Controls.Add(view);
        Controls.Add(status);
        status.BringToFront();

        var menu=new ContextMenuStrip();
        menu.Items.Add("打开 NextPick",null,(s,e)=>Restore(""));
        menu.Items.Add("今日推荐",null,(s,e)=>Restore("#/1"));
        menu.Items.Add("收藏",null,(s,e)=>Restore("#/saved"));
        menu.Items.Add("设置",null,(s,e)=>Restore("#/settings"));
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("创建桌面快捷方式",null,(s,e)=>Shortcut());
        menu.Items.Add("退出 NextPick",null,(s,e)=>ExitApp());
        tray.Icon=Icon;
        tray.ContextMenuStrip=menu;
        tray.Text="NextPick · 正在启动";
        tray.DoubleClick+=(s,e)=>Restore("");
        tray.Visible=true;
        timer.Interval=220;
        timer.Tick+=(s,e)=>{
            if(quitSignal.WaitOne(0)) ExitApp();
            else if(showSignal.WaitOne(0)) Restore("");
            else if(started && backend.HasExited && !closing) Fail("本地服务已停止。请重新启动 NextPick。");
        };
        Shown+=async(s,e)=>await StartAsync();
    }

    void Shortcut() {
        try {
            string file=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),"NextPick.lnk");
            dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            dynamic link=shell.CreateShortcut(file);
            if(File.Exists(file) && !String.Equals(link.TargetPath,Application.ExecutablePath,StringComparison.OrdinalIgnoreCase)){
                MessageBox.Show(this,"桌面已有指向其他位置的 NextPick 快捷方式，请先重命名。","NextPick");
                return;
            }
            link.TargetPath=Application.ExecutablePath;
            link.WorkingDirectory=folder;
            link.IconLocation=Application.ExecutablePath+",0";
            link.Description="打开 NextPick";
            link.Save();
            tray.ShowBalloonTip(2200,"NextPick","桌面快捷方式已就绪。",ToolTipIcon.Info);
        } catch {MessageBox.Show(this,"无法创建快捷方式，请检查桌面写入权限。","NextPick");}
    }

    async Task StartAsync() {
        try {
            var psi=new ProcessStartInfo(Path.Combine(folder,@"runtime\python.exe"),"-B -X utf8 desktop.py");
            psi.WorkingDirectory=folder;
            psi.UseShellExecute=false;
            psi.CreateNoWindow=true;
            psi.WindowStyle=ProcessWindowStyle.Hidden;
            psi.RedirectStandardInput=psi.RedirectStandardOutput=psi.RedirectStandardError=true;
            backend.StartInfo=psi;
            backend.Start();
            started=true;
            backend.BeginErrorReadLine();
            var greeting=backend.StandardOutput.ReadLineAsync();
            if(await Task.WhenAny(greeting,Task.Delay(30000))!=greeting) throw new TimeoutException();
            string result=await greeting;
            if(closing) return;
            if(result==null || !result.StartsWith("READY "+origin+"/",StringComparison.Ordinal) && result!="READY "+origin) {
                Fail("本地服务启动失败。请确认文件夹已完整解压，并关闭正在运行的旧版 NextPick。");
                return;
            }
            string url=result.Substring(6);
            var data=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"NextPick",personal?"PersonalView":"DesktopView");
            var env=await CoreWebView2Environment.CreateAsync(null,data);
            await view.EnsureCoreWebView2Async(env);
            if(closing)return;
            var web=view.CoreWebView2;
            web.Settings.IsStatusBarEnabled=false;
            web.Settings.IsPasswordAutosaveEnabled=false;
            web.Settings.IsGeneralAutofillEnabled=false;
            web.Settings.AreDevToolsEnabled=false;
            web.Settings.IsWebMessageEnabled=false;
            web.NewWindowRequested+=(s,e)=>{e.Handled=true;External(e.Uri);};
            web.NavigationStarting+=(s,e)=>{
                if(!e.Uri.StartsWith(origin+"/",StringComparison.Ordinal)){
                    e.Cancel=true;
                    if(e.IsUserInitiated)External(e.Uri);
                }
            };
            web.NavigationCompleted+=(s,e)=>{
                if(!e.IsSuccess){Fail("本地页面无法加载，请重新启动 NextPick。");return;}
                ready=true;status.Visible=false;
                tray.Text="NextPick · 正在运行";
                if(route!="" && !url.Contains("#/setup/")){var next=route;route="";Restore(next);}
            };
            web.Navigate(url);
            timer.Start();
        } catch(WebView2RuntimeNotFoundException) {
            Fail("需要 Microsoft Edge WebView2 Runtime。请安装后重新启动。");
        } catch(Exception ex) {
            if(!closing) Fail("启动失败。请检查解压目录与运行环境。\n"+ex.GetType().Name);
        }
    }

    static void External(string value) {
        Uri url;
        if(Uri.TryCreate(value,UriKind.Absolute,out url) && url.Scheme==Uri.UriSchemeHttps) {
            try{Process.Start(new ProcessStartInfo(url.AbsoluteUri){UseShellExecute=true});}catch{}
        }
    }
    void Restore(string dest) {
        Show();
        if(WindowState==FormWindowState.Minimized) WindowState=FormWindowState.Normal;
        Activate();
        if(dest!=""){
            if(ready) view.CoreWebView2.Navigate(origin+"/"+dest);
            else route=dest;
        }
        if(ready)view.Focus();
    }
    void Fail(string text) {
        timer.Stop();
        if(!closing)MessageBox.Show(text,"NextPick",MessageBoxButtons.OK,MessageBoxIcon.Error);
        ExitApp();
    }
    void ExitApp(){closing=true;Close();}
    protected override void OnFormClosing(FormClosingEventArgs e) {
        if(!closing && e.CloseReason==CloseReason.UserClosing) {
            e.Cancel=true;Hide();
            if(!notified) {
                notified=true;
                tray.ShowBalloonTip(3000,"NextPick 仍在运行","双击托盘图标恢复窗口，右键可完全退出。",ToolTipIcon.Info);
            }
            return;
        }
        closing=true;
        timer.Stop();
        tray.Visible=false;tray.Dispose();
        if(started && !backend.HasExited) {
            try {backend.StandardInput.Close();if(!backend.WaitForExit(3500))backend.Kill();} catch{}
        }
        backend.Dispose();
        base.OnFormClosing(e);
    }
}
