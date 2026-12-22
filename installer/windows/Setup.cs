// FridgeGateway-Setup.exe: one installer for the read-only Proteox fridge gateway.
//
//   Server  installs the gateway with its own Python into a folder (default C:\FridgeGateway),
//           writes the settings and DECS credentials, tests the connection (read-only), installs the
//           Windows service "FridgeGateway" (port 80 through http.sys) and opens the firewall. It also
//           maps the dashboard name to a loopback alias (default 127.80.0.1) in this PC's hosts file.
//   Viewer  maps proteox.quantcore.co.uk to a gateway PC in this PC's hosts file and adds a shortcut.
//   Remove  uninstalls (also reachable from Settings > Apps).
//
// Built by build.ps1 with the C# 5 compiler that ships with Windows (.NET Framework 4.x); the payload
// (gateway, dashboards, Python) is an embedded resource "payload.zip".
//
// Command line (for IT / scripted installs; all optional):
//   /quiet                 no wizard; log to %TEMP%\FridgeGateway-Setup.log; exit code 0 = success
//   /role=server|viewer|remove
//   /dir=C:\FridgeGateway  /mode=off|failover|always|primary  /creds=<decsvisa.env>
//   /router=ws://...  /dashboard=http://...  /history=http://...
//   /http=80 (0 = no port-80 front)  /upstream=8097  /firewall=1|0  /ranges=a/b,c/d  /host=<name>
//   /setuser=<name> /passwordfile=<file>   settings login for the dashboard (first line of the file; delete it after)
//   /localip=127.80.0.1    address the name points to in this gateway PC's hosts file ("" = no entry)
//   /server=<gateway IP> (viewer)  /shortcut=1|0  /purge (remove: also delete settings, data, logs)
//   /uninstall             same as /role=remove
//   /nosystem              testing only: skip service, firewall, hosts, ACL and registry changes
//   /screenshots=<folder>  testing only: save each wizard page as PNG and exit
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

static class K
{
    public const string Service = "FridgeGateway";
    public const string DisplayName = "Proteox fridge gateway (read-only)";
    public const string FwRule = "Fridge gateway (read-only)";
    public const string OldFwRule = "Fridge gateway read-only 8097";
    public const string RegKey = @"SOFTWARE\FridgeGateway";
    public const string UninstallKey = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\FridgeGateway";
    public const string DefaultHost = "proteox.quantcore.co.uk";
    // The gateway PC resolves the dashboard name to its own loopback alias (not 127.0.0.1 / localhost).
    public const string DefaultLocalIp = "127.80.0.1";
    public const string DefaultRanges = "130.209.0.0/16,172.20.0.0/16,172.30.0.0/16";
    public const string SetupExe = "FridgeGateway-Setup.exe";
    public const string Publisher = "OXD Fridge OS";
    // "builds" is the web folder of 1.0.0; listed so an update removes it.
    public static readonly string[] ProgramDirs = { "runtime", "web", "builds", @"backend\fridge_gateway", @"backend\tools",
                                                    @"backend\config\systems", @"backend\config\flow", @"backend\config\states" };
    public static readonly string[] ProgramFiles = { "FridgeGatewayService.exe", @"backend\config\gateway.example.json",
                                                     @"backend\README.md", "version.txt" };
}

class Options
{
    public string Role = "server";
    public string Dir = @"C:\FridgeGateway";
    public string Mode = "primary";
    public string RouterUrl = "ws://192.168.1.254:8080/ws";
    public string DashboardUrl = "http://130.209.177.88:8088";
    public string HistoryUrl = "http://130.209.177.88:8090";
    public string Creds = "file";                 // keep | file | enter | none
    public string CredsFile = "", CredsUser = "", CredsSecret = "";
    public int HttpPort = 80, Upstream = 8097;
    public bool Firewall = true;
    public string Ranges = K.DefaultRanges;
    public string HostName = K.DefaultHost;
    public string LocalIp = K.DefaultLocalIp;     // hosts entry for HostName on the gateway PC; "" = none
    public string Login = "keep";                 // settings login: keep | set | none
    public string LoginUser = "", LoginPassword = "";
    public bool DecsTest = false;
    public string ViewerServer = "";
    public int ViewerPort = 80;
    public bool ViewerHosts = true, ViewerShortcut = true;
    public bool Purge = false;
    public bool NoSystem = false;
}

// ================================================================================================
// Engine: everything that changes the machine. Used by the wizard and by /quiet.
// ================================================================================================
class Engine
{
    public Action<string> Log = delegate { };
    readonly Options o;
    public Engine(Options options) { o = options; }

    public static string Version
    {
        get
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("version.txt"))
                return s == null ? "dev" : new StreamReader(s).ReadToEnd().Trim();
        }
    }

    public static bool IsAdmin()
    {
        return new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator);
    }

    string Backend { get { return Path.Combine(o.Dir, "backend"); } }
    string Python { get { return Path.Combine(o.Dir, @"runtime\python\python.exe"); } }
    string ConfigFile { get { return Path.Combine(Backend, @"config\gateway.json"); } }
    string CredsPath { get { return Path.Combine(Backend, @".private\decsvisa.env"); } }

    // ---- process helper ---------------------------------------------------------------------------
    public static int Run(string exe, string args, string cwd, int timeoutMs, out string stdout, out string stderr, string input = null)
    {
        var psi = new ProcessStartInfo(exe, args)
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            WorkingDirectory = cwd ?? Environment.CurrentDirectory
        };
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        var so = new StringBuilder(); var se = new StringBuilder();
        using (var p = new Process { StartInfo = psi })
        {
            p.OutputDataReceived += (s, e) => { if (e.Data != null) lock (so) so.AppendLine(e.Data); };
            p.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (se) se.AppendLine(e.Data); };
            p.Start();
            if (input != null)
            {
                byte[] b = new UTF8Encoding(false).GetBytes(input + "\n");
                try { p.StandardInput.BaseStream.Write(b, 0, b.Length); p.StandardInput.BaseStream.Flush(); } catch (IOException) { }
            }
            p.StandardInput.Close();
            p.BeginOutputReadLine(); p.BeginErrorReadLine();
            if (!p.WaitForExit(timeoutMs)) { try { p.Kill(); } catch { } stdout = so.ToString(); stderr = se.ToString() + "\n(timed out)"; return -1; }
            p.WaitForExit();
            stdout = so.ToString(); stderr = se.ToString();
            return p.ExitCode;
        }
    }

    int Sys(string exe, string args, bool logOutput)
    {
        string so, se;
        int rc = Run(exe, args, null, 60000, out so, out se);
        if (logOutput || rc != 0)
            foreach (string l in (so + se).Split('\n')) if (l.Trim().Length > 0) Log("    " + l.TrimEnd());
        return rc;
    }

    // ---- ports ------------------------------------------------------------------------------------
    [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool QueryFullProcessImageName(IntPtr h, int flags, StringBuilder sb, ref int size);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);

    public static string ImagePath(int pid)
    {
        IntPtr h = OpenProcess(0x1000, false, pid);
        if (h == IntPtr.Zero) return null;
        try { var sb = new StringBuilder(1024); int n = sb.Capacity; return QueryFullProcessImageName(h, 0, sb, ref n) ? sb.ToString() : null; }
        finally { CloseHandle(h); }
    }

    /// <summary>PIDs listening on a TCP port (netstat).</summary>
    public static List<int> Listeners(int port)
    {
        var pids = new List<int>();
        string so, se;
        Run("netstat.exe", "-ano", null, 20000, out so, out se);
        foreach (string raw in so.Split('\n'))
        {
            string[] f = raw.Trim().Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            if (f.Length < 5 || f[0] != "TCP" || f[3] != "LISTENING") continue;
            int c = f[1].LastIndexOf(':'); int lp, pid;
            if (c > 0 && int.TryParse(f[1].Substring(c + 1), out lp) && lp == port && int.TryParse(f[4], out pid) && !pids.Contains(pid)) pids.Add(pid);
        }
        return pids;
    }

    /// <summary>Who blocks a port for us: null when free, shared through http.sys (PID 4) or ours.</summary>
    public static string PortBlocker(int port, string installDir, bool httpSysOk)
    {
        foreach (int pid in Listeners(port))
        {
            if (pid == 4 && httpSysOk) continue;
            string img = ImagePath(pid) ?? "";
            if (installDir.Length > 0 && img.StartsWith(Path.Combine(installDir, "runtime"), StringComparison.OrdinalIgnoreCase)) continue;
            string name = pid == 4 ? "Windows (http.sys)" : (img.Length > 0 ? img : "process " + pid);
            return name + " (PID " + pid + ")";
        }
        return null;
    }

    // ---- service ----------------------------------------------------------------------------------
    static ServiceController Svc()
    {
        return ServiceController.GetServices().FirstOrDefault(s => s.ServiceName.Equals(K.Service, StringComparison.OrdinalIgnoreCase));
    }

    void StopService()
    {
        ServiceController sc = Svc();
        if (sc == null) return;
        using (sc)
        {
            if (sc.Status == ServiceControllerStatus.Stopped) return;
            Log("Stopping the running service...");
            try { sc.Stop(); } catch (Exception e) { Log("    " + e.Message); }
            try { sc.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(40)); }
            catch { Log("    the service did not stop within 40 s"); }
        }
        Thread.Sleep(1500);
    }

    // ---- server install ---------------------------------------------------------------------------
    public void InstallServer()
    {
        o.Dir = Path.GetFullPath(o.Dir.TrimEnd('\\'));
        Log("Proteox fridge gateway " + Version + " -> " + o.Dir);
        if (!o.NoSystem)
        {
            StopService();
            string so, se;
            if (Run("schtasks.exe", "/Query /TN " + K.Service, null, 15000, out so, out se) == 0)
            {
                Log("Removing the older FridgeGateway scheduled task");
                Sys("schtasks.exe", "/End /TN " + K.Service, false);
                Sys("schtasks.exe", "/Delete /TN " + K.Service + " /F", false);
            }
            string busy = PortBlocker(o.Upstream, o.Dir, false);
            if (busy != null)
                throw new Exception("Port " + o.Upstream + " is in use by " + busy + ". Close that program (for example a start.cmd window) or choose another gateway port.");
            if (o.HttpPort > 0)
            {
                busy = PortBlocker(o.HttpPort, o.Dir, true);
                if (busy != null) throw new Exception("Port " + o.HttpPort + " is in use by " + busy + ". Choose another web port or turn the option off.");
            }
        }

        Log("Copying the gateway, dashboards and Python...");
        Extract();

        WriteCredentials();
        WriteControlTemplate();
        Configure();
        SetLogin();
        TestOnce();
        if (o.DecsTest) DecsProbe();

        if (o.NoSystem) { Log("Test mode: service, firewall and registry skipped."); return; }
        LockPrivate();
        InstallService();
        SetFirewall();
        Register();
        Log("Starting the service...");
        using (ServiceController sc = Svc())
        {
            sc.Start();
            sc.WaitForStatus(ServiceControllerStatus.Running, TimeSpan.FromSeconds(40));
        }
        WaitHealthy();
        LocalName();
    }

    // The gateway PC opens the dashboard by name too: a hosts line HostName -> LocalIp (a loopback alias such as
    // 127.80.0.1, so localhost / 127.0.0.1 stay untouched) and a desktop shortcut.
    string LocalUrl { get { return "http://" + o.HostName + (o.HttpPort > 0 ? (o.HttpPort == 80 ? "" : ":" + o.HttpPort) : ":" + o.Upstream) + "/"; } }

    public static bool IsIPv4(string s)
    {
        IPAddress a;
        return !string.IsNullOrEmpty(s) && IPAddress.TryParse(s, out a) && a.AddressFamily == AddressFamily.InterNetwork && s.Split('.').Length == 4;
    }

    void LocalName()
    {
        if (string.IsNullOrEmpty(o.HostName) || IsIPv4(o.HostName)) return;
        if (IsIPv4(o.LocalIp))
        {
            WriteHosts(o.LocalIp);
            Log("hosts: " + o.LocalIp + "   " + o.HostName + "   (backup: hosts.bak-fridge)");
            int code = GatewayAt(LocalUrl.TrimEnd('/'), 5000);
            Log(code != 0 ? "    " + LocalUrl + " answers (HTTP " + code + ")" : "    WARNING: " + LocalUrl + " did not answer yet");
        }
        else Log("hosts: no entry for " + o.HostName + " on this PC (no address given)");
        WriteShortcut(LocalUrl);
        Log("Desktop shortcut: Proteox Control -> " + LocalUrl);
    }

    void Extract()
    {
        Directory.CreateDirectory(o.Dir);
        foreach (string d in K.ProgramDirs)
        {
            string p = Path.Combine(o.Dir, d);
            for (int i = 0; i < 3 && Directory.Exists(p); i++)
            {
                try { Directory.Delete(p, true); }
                catch (Exception e) { if (i == 2) throw new Exception("Cannot replace " + p + ": " + e.Message); Thread.Sleep(2000); }
            }
        }
        string root = Path.GetFullPath(o.Dir) + "\\";
        int n = 0;
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        {
            if (s == null) throw new Exception("This setup has no payload (development build).");
            using (var z = new ZipArchive(s, ZipArchiveMode.Read))
            {
                foreach (ZipArchiveEntry e in z.Entries)
                {
                    string rel = e.FullName.Replace('/', '\\');
                    if (rel.EndsWith("\\") || rel.Length == 0) continue;
                    string target = Path.GetFullPath(Path.Combine(o.Dir, rel));
                    if (!target.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    using (Stream i = e.Open())
                    using (FileStream f = File.Create(target)) i.CopyTo(f);
                    n++;
                }
            }
        }
        Directory.CreateDirectory(Path.Combine(Backend, "data"));
        Directory.CreateDirectory(Path.Combine(Backend, ".private"));
        Log("    " + n + " files");
    }

    public static List<string> CredKeys(string file)
    {
        var keys = new List<string>();
        try
        {
            foreach (string raw in File.ReadAllLines(file))
            {
                string l = raw.Trim().TrimStart('\uFEFF');
                int eq = l.IndexOf('=');
                if (l.StartsWith("#") || eq < 1) continue;
                string k = l.Substring(0, eq).Trim();
                if ((k == "WAMP_USER" || k == "WAMP_USER_SECRET") && l.Substring(eq + 1).Trim().Length > 0 && !keys.Contains(k)) keys.Add(k);
            }
        }
        catch { return null; }
        return keys;
    }

    void WriteCredentials()
    {
        if (o.Creds == "file")
        {
            List<string> keys = CredKeys(o.CredsFile);
            if (keys == null || keys.Count < 2) throw new Exception("The credentials file needs WAMP_USER and WAMP_USER_SECRET: " + o.CredsFile);
            if (!Path.GetFullPath(o.CredsFile).Equals(Path.GetFullPath(CredsPath), StringComparison.OrdinalIgnoreCase))
                File.Copy(o.CredsFile, CredsPath, true);
            Log("DECS credentials copied (WAMP_USER, WAMP_USER_SECRET)");
        }
        else if (o.Creds == "enter")
        {
            File.WriteAllText(CredsPath, "WAMP_USER=" + o.CredsUser.Trim() + "\nWAMP_USER_SECRET=" + o.CredsSecret.Trim() + "\n", new UTF8Encoding(false));
            Log("DECS credentials written (WAMP_USER, WAMP_USER_SECRET)");
        }
        else if (o.Creds == "none") o.Mode = "off";
        else if (o.Mode != "off")
        {
            List<string> keys = CredKeys(CredsPath);
            Log(keys != null && keys.Count == 2 ? "DECS credentials kept" : "WARNING: no DECS credentials in " + CredsPath + "; the gateway will use the SD2 dashboard only.");
        }
    }

    // Login for operating the fridge (control.py, off unless control.enabled in gateway.json). Created once with the
    // user name the manual asks programs to use; the operator adds the password. An existing file is never touched.
    void WriteControlTemplate()
    {
        string f = Path.Combine(Backend, @".private\decs_control.env");
        if (File.Exists(f))
        {
            List<string> keys = CredKeys(f);
            Log(keys != null && keys.Count == 2 ? "Control login kept (.private\\decs_control.env)" : "Control login: .private\\decs_control.env has no password yet");
            return;
        }
        File.WriteAllText(f,
            "# DECS login used only when someone claims control from the dashboard.\n" +
            "# Control is off until \"control\": {\"enabled\": true} is set in config\\gateway.json.\n" +
            "# The Proteox manual asks programs to use API_Controller_1, never Admin_Controller.\n" +
            "# Type its password after WAMP_USER_SECRET= and restart the FridgeGateway service.\n" +
            "WAMP_USER=API_Controller_1\nWAMP_USER_SECRET=\n", new UTF8Encoding(false));
        Log("Control login template written (.private\\decs_control.env, password still empty)");
    }

    void Configure()
    {
        Log("Writing settings (config\\gateway.json)...");
        string host = o.HttpPort > 0 ? "127.0.0.1" : "0.0.0.0";
        var sets = new List<string> {
            "server.host=" + host, "server.port=" + o.Upstream, "server.staticDir=../../web",
            "decsDirect.mode=" + o.Mode, "decsDirect.routerUrl=" + o.RouterUrl,
            "decsDirect.credentialsFile=../.private/decsvisa.env",
            "fridge.dashboardUrl=" + o.DashboardUrl, "fridge.historyApiUrl=" + o.HistoryUrl,
            "logging.database=../data/fridge-gateway.sqlite3"
        };
        var args = new StringBuilder("tools\\configure.py --config \"" + ConfigFile + "\" --init");
        foreach (string s in sets) args.Append(" --set \"" + s + "\"");
        string so, se;
        int rc = Run(Python, args.ToString(), Backend, 60000, out so, out se);
        foreach (string l in (so + se).Split('\n')) if (l.Trim().Length > 0) Log("    " + l.TrimEnd());
        if (rc != 0) throw new Exception("The settings were not accepted (see above).");
    }

    public static string LoginProblem(string user, string password)
    {
        if (!System.Text.RegularExpressions.Regex.IsMatch(user, "^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$")) return "User name: letters, digits and _ . @ - only, without spaces.";
        if (password.Length < 8) return "Password: at least 8 characters.";
        return null;
    }

    // Login for changing this gateway's settings from the dashboard. Only a hash is stored (.private\users.json).
    void SetLogin()
    {
        string users = Path.Combine(Backend, @".private\users.json");
        if (o.Login == "keep")
        {
            Log(File.Exists(users) ? "Settings login kept" : "No settings login set: the dashboard's settings are view-only");
            return;
        }
        string so, se;
        string args = "tools\\configure.py --config \"" + ConfigFile + "\" " + (o.Login == "set" ? "--set-user \"" + o.LoginUser + "\" --password-stdin" : "--remove-user");
        int rc = Run(Python, args, Backend, 60000, out so, out se, o.Login == "set" ? o.LoginPassword : null);
        o.LoginPassword = "";
        foreach (string l in (so + se).Split('\n')) if (l.Trim().Length > 0) Log("    " + l.TrimEnd());
        if (rc != 0) throw new Exception("The settings login was not accepted (see above).");
    }

    void TestOnce()
    {
        Log("Test: one read-only refresh from the fridge (up to 2 min)...");
        string so, se;
        int rc = Run(Python, "-m fridge_gateway --config \"" + ConfigFile + "\" --once", Backend, 120000, out so, out se);
        if (rc != 0)
        {
            Log("    WARNING: the test refresh failed (exit " + rc + "). The service is still installed; check the addresses later.");
            foreach (string l in se.Split('\n').Reverse().Take(6).Reverse()) if (l.Trim().Length > 0) Log("    " + l.TrimEnd());
            return;
        }
        try
        {
            var d = (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(so);
            var src = d["source"] as Dictionary<string, object>;
            if (src != null) Log("    source: " + string.Join(", ", src.Select(kv => kv.Key + "=" + kv.Value)));
            var health = d["health"] as Dictionary<string, object>;
            if (health != null) Log("    health: " + string.Join(", ", health.Select(kv => kv.Key + "=" + kv.Value)));
            var t = d["temperatures_K"] as Dictionary<string, object>;
            if (t != null && t.ContainsKey("DRI-MIX-S")) Log("    mixing chamber: " + t["DRI-MIX-S"] + " K");
        }
        catch { Log("    test refresh finished"); }
    }

    void DecsProbe()
    {
        if (o.Mode == "off") return;
        Log("Test: DECS read-only session, 2 cycles (up to 3 min)...");
        string so, se;
        int rc = Run(Python, "tools\\decs_probe.py --config \"" + ConfigFile + "\" --cycles 2", Backend, 180000, out so, out se);
        foreach (string l in (so + se).Split('\n').Reverse().Take(12).Reverse()) if (l.Trim().Length > 0) Log("    " + l.TrimEnd());
        Log(rc == 0 ? "    DECS test passed" : "    WARNING: DECS test failed (exit " + rc + ")");
    }

    void LockPrivate()
    {
        // .private holds the DECS login: SYSTEM and Administrators only.
        Sys("icacls.exe", "\"" + Path.Combine(Backend, ".private") + "\" /inheritance:r /grant:r *S-1-5-18:(OI)(CI)F *S-1-5-32-544:(OI)(CI)F", false);
    }

    void InstallService()
    {
        string exe = Path.Combine(o.Dir, "FridgeGatewayService.exe");
        string bin = "\"" + exe + "\" \"" + Backend + "\"" + (o.HttpPort > 0 ? " --http " + o.HttpPort : "") + " --upstream " + o.Upstream;
        bool exists;
        using (ServiceController sc = Svc()) exists = sc != null;
        Log((exists ? "Updating" : "Creating") + " the Windows service " + K.Service + "...");
        int rc = Sys("sc.exe", (exists ? "config " : "create ") + K.Service + " binPath= \"" + bin.Replace("\"", "\\\"") +
                     "\" start= delayed-auto DisplayName= \"" + K.DisplayName + "\"", false);
        if (rc != 0) throw new Exception("sc.exe could not " + (exists ? "update" : "create") + " the service (exit " + rc + ").");
        Sys("sc.exe", "description " + K.Service + " \"DECS gateway and dashboard web server for the Proteox fridge (read-only unless control is enabled in gateway.json). Folder: " + o.Dir + "\"", false);
        Sys("sc.exe", "failure " + K.Service + " reset= 86400 actions= restart/10000/restart/10000/restart/60000", false);
    }

    void SetFirewall()
    {
        Sys("netsh.exe", "advfirewall firewall delete rule name=\"" + K.FwRule + "\"", false);
        Sys("netsh.exe", "advfirewall firewall delete rule name=\"" + K.OldFwRule + "\"", false);
        if (!o.Firewall) { Log("Firewall: no rule (only this PC can open the dashboard unless another rule allows it)"); return; }
        int port = o.HttpPort > 0 ? o.HttpPort : o.Upstream;
        string ranges = string.Join(",", o.Ranges.Split(new[] { ',', ' ', ';' }, StringSplitOptions.RemoveEmptyEntries));
        Log("Firewall: allow TCP " + port + " from " + ranges);
        int rc = Sys("netsh.exe", "advfirewall firewall add rule name=\"" + K.FwRule + "\" dir=in action=allow protocol=TCP localport=" + port +
                     " remoteip=" + ranges + " description=\"Proteox fridge dashboard (read-only)\"", false);
        if (rc != 0) Log("    WARNING: the firewall rule was not added");
    }

    static RegistryKey Hklm() { return RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64); }

    void Register()
    {
        string self = Assembly.GetExecutingAssembly().Location;
        string copy = Path.Combine(o.Dir, K.SetupExe);
        if (!self.Equals(copy, StringComparison.OrdinalIgnoreCase)) File.Copy(self, copy, true);
        using (RegistryKey hk = Hklm())
        {
            using (RegistryKey k = hk.CreateSubKey(K.RegKey))
            {
                k.SetValue("InstallDir", o.Dir); k.SetValue("Version", Version);
                k.SetValue("HttpPort", o.HttpPort, RegistryValueKind.DWord); k.SetValue("Upstream", o.Upstream, RegistryValueKind.DWord);
                k.SetValue("HostName", o.HostName); k.SetValue("Firewall", o.Firewall ? 1 : 0, RegistryValueKind.DWord);
                k.SetValue("Ranges", o.Ranges); k.SetValue("LocalIp", o.LocalIp ?? "");
            }
            using (RegistryKey k = hk.CreateSubKey(K.UninstallKey))
            {
                k.SetValue("DisplayName", K.DisplayName); k.SetValue("DisplayVersion", Version); k.SetValue("Publisher", K.Publisher);
                k.SetValue("InstallLocation", o.Dir); k.SetValue("DisplayIcon", copy);
                k.SetValue("UninstallString", "\"" + copy + "\" /uninstall");
                k.SetValue("QuietUninstallString", "\"" + copy + "\" /uninstall /quiet");
                k.SetValue("ModifyPath", "\"" + copy + "\"");
                k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                k.SetValue("EstimatedSize", (int)(DirSize(o.Dir) / 1024), RegistryValueKind.DWord);
            }
        }
    }

    static long DirSize(string d)
    {
        try { return new DirectoryInfo(d).EnumerateFiles("*", SearchOption.AllDirectories).Sum(f => f.Length); } catch { return 0; }
    }

    public static int Probe(string url, int timeoutMs)
    {
        try
        {
            var r = (HttpWebRequest)WebRequest.Create(url);
            r.Proxy = null; r.Timeout = timeoutMs; r.AllowAutoRedirect = false;
            using (var resp = (HttpWebResponse)r.GetResponse()) return (int)resp.StatusCode;
        }
        catch (WebException e)
        {
            var resp = e.Response as HttpWebResponse;
            return resp != null ? (int)resp.StatusCode : 0;
        }
        catch { return 0; }
    }

    /// <summary>HTTP status of baseUrl/healthz when it is the fridge gateway answering (not just any web server), else 0.</summary>
    public static int GatewayAt(string baseUrl, int timeoutMs)
    {
        try
        {
            var r = (HttpWebRequest)WebRequest.Create(baseUrl.TrimEnd('/') + "/healthz");
            r.Proxy = null; r.Timeout = timeoutMs; r.AllowAutoRedirect = false;
            HttpWebResponse resp;
            try { resp = (HttpWebResponse)r.GetResponse(); }
            catch (WebException e) { resp = e.Response as HttpWebResponse; if (resp == null) return 0; }
            using (resp)
            using (var sr = new StreamReader(resp.GetResponseStream()))
                return sr.ReadToEnd().Contains("\"service\"") ? (int)resp.StatusCode : 0;
        }
        catch { return 0; }
    }

    void WaitHealthy()
    {
        string gw = "http://127.0.0.1:" + o.Upstream + "/healthz";
        string front = o.HttpPort > 0 ? "http://127.0.0.1" + (o.HttpPort == 80 ? "" : ":" + o.HttpPort) + "/healthz" : null;
        int code = 0;
        for (int i = 0; i < 40 && code == 0; i++) { Thread.Sleep(1500); code = Probe(gw, 3000); }
        Log(code == 0 ? "WARNING: the gateway did not answer yet; see " + Path.Combine(Backend, @"data\service.log")
                      : "Gateway answers on 127.0.0.1:" + o.Upstream + " (HTTP " + code + (code == 503 ? ", waiting for first data" : "") + ")");
        if (front != null)
        {
            int f = Probe(front, 5000);
            Log(f == 0 ? "WARNING: port " + o.HttpPort + " did not answer; see data\\service.log (web front)"
                       : "Dashboard answers on port " + o.HttpPort + " (HTTP " + f + ")");
        }
    }

    // ---- remove -----------------------------------------------------------------------------------
    public void Uninstall()
    {
        Log("Removing the Proteox fridge gateway from " + o.Dir);
        if (!o.NoSystem)
        {
            StopService();
            bool exists;
            using (ServiceController sc = Svc()) exists = sc != null;
            if (exists) { Log("Deleting the service"); Sys("sc.exe", "delete " + K.Service, false); }
            Sys("netsh.exe", "advfirewall firewall delete rule name=\"" + K.FwRule + "\"", false);
            Sys("netsh.exe", "advfirewall firewall delete rule name=\"" + K.OldFwRule + "\"", false);
            using (RegistryKey hk = Hklm())
            {
                try { hk.DeleteSubKeyTree(K.UninstallKey, false); } catch { }
                try { hk.DeleteSubKeyTree(K.RegKey, false); } catch { }
            }
            try
            {
                string cur = CurrentHostsIp(o.HostName);
                if (cur != null && (cur == o.LocalIp || cur.StartsWith("127."))) { WriteHosts(null); Log("hosts: " + o.HostName + " entry removed"); }
                RemoveShortcut();
            }
            catch (Exception e) { Log("    hosts / shortcut: " + e.Message); }
        }
        Thread.Sleep(1000);
        foreach (string d in K.ProgramDirs) TryDelete(Path.Combine(o.Dir, d), true);
        foreach (string f in K.ProgramFiles) TryDelete(Path.Combine(o.Dir, f), false);
        if (o.Purge)
        {
            Log("Deleting settings, credentials, history database and logs");
            TryDelete(Backend, true);
        }
        else Log("Kept: " + Path.Combine(Backend, "config") + ", .private and data (settings, credentials, history, logs)");
        string self = Assembly.GetExecutingAssembly().Location;
        if (self.StartsWith(o.Dir, StringComparison.OrdinalIgnoreCase))
        {
            // The running setup copy deletes itself (and the folder, if empty) a few seconds after exit.
            Process.Start(new ProcessStartInfo("cmd.exe", "/c ping 127.0.0.1 -n 4 >nul & del /f /q \"" + self + "\" & rmdir \"" +
                Path.Combine(o.Dir, "backend") + "\" 2>nul & rmdir \"" + o.Dir + "\" 2>nul") { CreateNoWindow = true, UseShellExecute = false });
        }
        else
        {
            try { Directory.Delete(Backend); } catch { }
            try { Directory.Delete(o.Dir); } catch { }
        }
        Log("Removed.");
    }

    void TryDelete(string p, bool dir)
    {
        try
        {
            if (dir && Directory.Exists(p)) Directory.Delete(p, true);
            else if (!dir && File.Exists(p)) File.Delete(p);
        }
        catch (Exception e) { Log("    could not delete " + p + ": " + e.Message); }
    }

    // ---- viewer -----------------------------------------------------------------------------------
    public static string HostsPath { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), @"drivers\etc\hosts"); } }

    static bool LineHasHost(string line, string host)
    {
        int h = line.IndexOf('#');
        string body = h >= 0 ? line.Substring(0, h) : line;
        string[] f = body.Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
        for (int i = 1; i < f.Length; i++) if (f[i].Equals(host, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    public static string CurrentHostsIp(string host)
    {
        try
        {
            foreach (string l in File.ReadAllLines(HostsPath))
                if (LineHasHost(l, host)) return l.Trim().Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries)[0];
        }
        catch { }
        return null;
    }

    void WriteHosts(string ip)
    {
        string path = HostsPath;
        string[] lines = File.Exists(path) ? File.ReadAllLines(path) : new string[0];
        if (File.Exists(path)) File.Copy(path, path + ".bak-fridge", true);
        var keep = lines.Where(l => !LineHasHost(l, o.HostName)).ToList();
        if (ip != null) keep.Add(ip + "   " + o.HostName + "   # fridge gateway (read-only)");
        File.WriteAllLines(path, keep.ToArray(), new UTF8Encoding(false));
        Sys("ipconfig.exe", "/flushdns", false);
    }

    string ShortcutPath { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory), "Proteox Control.url"); } }
    // The ProteoX icon for the shortcut lives outside the install folder, so a viewer-only PC has it too.
    static string IconDir { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "Proteox Control"); } }

    void WriteShortcut(string url)
    {
        string ico = null;
        try
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("px.ico"))
                if (s != null)
                {
                    Directory.CreateDirectory(IconDir);
                    ico = Path.Combine(IconDir, "px.ico");
                    using (FileStream f = File.Create(ico)) s.CopyTo(f);
                }
        }
        catch (Exception e) { ico = null; Log("    shortcut icon: " + e.Message); }
        File.WriteAllText(ShortcutPath, "[InternetShortcut]\r\nURL=" + url + "\r\n" +
            (ico != null ? "IconFile=" + ico + "\r\nIconIndex=0\r\n" : ""));
    }

    static void RemoveShortcut()
    {
        string sc = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory), "Proteox Control.url");
        if (File.Exists(sc)) File.Delete(sc);
        try { if (Directory.Exists(IconDir)) Directory.Delete(IconDir, true); } catch { }
    }

    public void ApplyViewer()
    {
        string ip = o.ViewerServer.Trim();
        Log("Viewer setup for " + o.HostName + " -> " + ip);
        int code = GatewayAt("http://" + ip + (o.ViewerPort == 80 ? "" : ":" + o.ViewerPort), 5000);
        Log(code == 0 ? "WARNING: the gateway at " + ip + " did not answer. The entry is added anyway." : "Gateway at " + ip + " answers (HTTP " + code + ")");
        string host = o.ViewerHosts ? o.HostName : ip;
        string url = "http://" + host + (o.ViewerPort == 80 ? "" : ":" + o.ViewerPort) + "/";
        if (o.NoSystem) { Log("Test mode: hosts and shortcut skipped. URL would be " + url); return; }
        if (o.ViewerHosts)
        {
            WriteHosts(ip);
            Log("hosts: " + ip + "   " + o.HostName + "   (backup: hosts.bak-fridge)");
        }
        if (o.ViewerShortcut)
        {
            WriteShortcut(url);
            Log("Desktop shortcut: Proteox Control -> " + url);
        }
        Log("Open " + url);
    }

    public void RemoveViewer()
    {
        if (o.NoSystem) return;
        WriteHosts(null);
        Log("hosts: " + o.HostName + " entry removed");
        if (File.Exists(ShortcutPath)) { RemoveShortcut(); Log("Desktop shortcut removed"); }
    }

    // ---- machine facts ----------------------------------------------------------------------------
    public static List<string> LocalIPv4()
    {
        var ips = new List<string>();
        try
        {
            foreach (NetworkInterface ni in NetworkInterface.GetAllNetworkInterfaces())
            {
                if (ni.OperationalStatus != OperationalStatus.Up || ni.NetworkInterfaceType == NetworkInterfaceType.Loopback) continue;
                foreach (UnicastIPAddressInformation a in ni.GetIPProperties().UnicastAddresses)
                    if (a.Address.AddressFamily == AddressFamily.InterNetwork && !a.Address.ToString().StartsWith("169.254."))
                        ips.Add(a.Address.ToString());
            }
        }
        catch { }
        return ips;
    }

    public static string ExistingDir()
    {
        try
        {
            using (RegistryKey hk = Hklm())
            using (RegistryKey k = hk.OpenSubKey(K.RegKey))
                if (k != null) return k.GetValue("InstallDir") as string;
        }
        catch { }
        return null;
    }

    public static void LoadExisting(Options o)
    {
        try
        {
            using (RegistryKey hk = Hklm())
            using (RegistryKey k = hk.OpenSubKey(K.RegKey))
            {
                if (k == null) return;
                o.Dir = (k.GetValue("InstallDir") as string) ?? o.Dir;
                o.HttpPort = Convert.ToInt32(k.GetValue("HttpPort", o.HttpPort));
                o.Upstream = Convert.ToInt32(k.GetValue("Upstream", o.Upstream));
                o.HostName = (k.GetValue("HostName") as string) ?? o.HostName;
                o.Firewall = Convert.ToInt32(k.GetValue("Firewall", 1)) != 0;
                o.Ranges = (k.GetValue("Ranges") as string) ?? o.Ranges;
                o.LocalIp = (k.GetValue("LocalIp") as string) ?? o.LocalIp;
            }
        }
        catch { }
    }

    /// <summary>Prefill fridge settings from an existing gateway.json.</summary>
    public static void LoadConfig(Options o)
    {
        string f = Path.Combine(o.Dir, @"backend\config\gateway.json");
        if (!File.Exists(f)) return;
        try
        {
            var d = (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(File.ReadAllText(f));
            Func<string, string, string> get = (sec, key) =>
            {
                object s; if (!d.TryGetValue(sec, out s)) return null;
                var sd = s as Dictionary<string, object>; object v;
                return sd != null && sd.TryGetValue(key, out v) && v != null ? v.ToString() : null;
            };
            o.Mode = get("decsDirect", "mode") ?? o.Mode;
            o.RouterUrl = get("decsDirect", "routerUrl") ?? o.RouterUrl;
            o.DashboardUrl = get("fridge", "dashboardUrl") ?? o.DashboardUrl;
            o.HistoryUrl = get("fridge", "historyApiUrl") ?? o.HistoryUrl;
            int p; if (int.TryParse(get("server", "port"), out p)) o.Upstream = p;
        }
        catch { }
    }
}

// ================================================================================================
// Wizard
// ================================================================================================
class Page : Panel
{
    public string Title, Sub;
    public int Y;
    public Page(string title, string sub) { Title = title; Sub = sub; Dock = DockStyle.Fill; Visible = false; AutoScroll = true; }
}

class Wizard : Form
{
    readonly Options o;
    readonly bool installed;
    readonly Label hTitle = new Label(), hSub = new Label();
    readonly Panel body = new Panel();
    readonly Button back = new Button(), next = new Button(), cancel = new Button();
    readonly List<Page> pages = new List<Page>();
    Page cur;
    readonly Font f9 = new Font("Segoe UI", 9f), f9b = new Font("Segoe UI", 9f, FontStyle.Bold), f12b = new Font("Segoe UI", 12f, FontStyle.Bold);
    static readonly Color Muted = Color.FromArgb(90, 98, 106), Accent = Color.FromArgb(0, 80, 239);

    // controls read back into Options
    RadioButton rServer, rViewer, rRemove;
    TextBox tLoginUser, tLoginPass, tLoginPass2;
    RadioButton rlKeep, rlSet, rlNone;
    TextBox tDir, tRouter, tDash, tHist, tCredFile, tUser, tSecret, tHost, tLocalIp, tRanges, tViewerIp, tLog, tDone;
    ComboBox cMode;
    RadioButton rcKeep, rcFile, rcEnter, rcNone;
    Label lCredInfo, lViewerTest, lModeInfo, lReady, lWorkTitle;
    CheckBox cbHttp, cbFirewall, cbDecsTest, cbHosts, cbShortcut, cbPurge;
    NumericUpDown nHttp, nUp;
    ProgressBar bar;
    Button bOpen, bCopy;
    Page pLogin, pRole, pDir, pFridge, pCreds, pWeb, pReady, pViewer, pRemove, pWork, pDone;
    bool working, failed;
    string doneUrl = "";

    public Wizard(Options options)
    {
        o = options;
        installed = Engine.ExistingDir() != null;
        if (installed) { Engine.LoadExisting(o); }
        Engine.LoadConfig(o);
        if (!installed && Engine.LocalIPv4().Contains(HostOf(o.DashboardUrl))) o.Mode = "failover";   // on SD2 itself

        Text = "Proteox fridge gateway setup " + Engine.Version;
        Font = f9;
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = true;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(700, 540);
        BackColor = Color.White;
        try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch { }

        var header = new Panel { Dock = DockStyle.Top, Height = 74, BackColor = Color.FromArgb(5, 7, 10) };
        hTitle.SetBounds(24, 14, 640, 26); hTitle.Font = f12b; hTitle.ForeColor = Color.White;
        hSub.SetBounds(24, 42, 640, 22); hSub.ForeColor = Color.FromArgb(190, 200, 210);
        var lime = new Panel { Dock = DockStyle.Bottom, Height = 3, BackColor = Color.FromArgb(160, 230, 0) };
        header.Controls.AddRange(new Control[] { hTitle, hSub, lime });

        var foot = new Panel { Dock = DockStyle.Bottom, Height = 56, BackColor = Color.FromArgb(243, 245, 247) };
        back.Text = "< Back"; next.Text = "Next >"; cancel.Text = "Cancel";
        back.SetBounds(400, 14, 90, 28); next.SetBounds(496, 14, 90, 28); cancel.SetBounds(596, 14, 90, 28);
        foreach (Button b in new[] { back, next, cancel }) { b.FlatStyle = FlatStyle.System; foot.Controls.Add(b); }
        var ver = new Label { Text = "Read-only: never changes the fridge.", ForeColor = Muted, AutoSize = true, Location = new Point(16, 20) };
        foot.Controls.Add(ver);
        back.Click += delegate { Go(-1); };
        next.Click += delegate { Go(+1); };
        cancel.Click += delegate { Close(); };
        AcceptButton = next;

        body.Dock = DockStyle.Fill; body.Padding = new Padding(28, 18, 28, 8);
        Controls.Add(body); Controls.Add(foot); Controls.Add(header);

        BuildPages();
        ShowPage(pRole);
        FormClosing += (s, e) => { if (working) e.Cancel = true; };
    }

    static string HostOf(string url) { try { return new Uri(url).Host; } catch { return ""; } }

    // ---- page building helpers --------------------------------------------------------------------
    Page NewPage(string title, string sub) { var p = new Page(title, sub); pages.Add(p); body.Controls.Add(p); return p; }
    int W(Page p) { return 640 - 4; }

    Label Para(Page p, string text, bool muted = false, int indent = 0, bool bold = false)
    {
        var l = new Label { Text = text, AutoSize = true, MaximumSize = new Size(W(p) - indent, 0), Font = bold ? f9b : f9, ForeColor = muted ? Muted : Color.Black };
        l.Location = new Point(indent, p.Y);
        p.Controls.Add(l);
        p.Y += l.GetPreferredSize(new Size(W(p) - indent, 0)).Height + (muted ? 8 : 6);
        return l;
    }

    RadioButton Radio(Page p, string text, string desc, int indent = 0)
    {
        var r = new RadioButton { Text = text, AutoSize = true, Font = f9b, Location = new Point(indent, p.Y) };
        p.Controls.Add(r); p.Y += 24;
        if (desc != null) Para(p, desc, true, indent + 18);
        return r;
    }

    CheckBox Check(Page p, string text, string desc, bool on, int indent = 0)
    {
        var c = new CheckBox { Text = text, AutoSize = true, Checked = on, Location = new Point(indent, p.Y) };
        p.Controls.Add(c); p.Y += 24;
        if (desc != null) Para(p, desc, true, indent + 18);
        return c;
    }

    TextBox Field(Page p, string label, string value, int width = 380, int labelW = 170)
    {
        var l = new Label { Text = label, AutoSize = false, Width = labelW, Height = 20, Location = new Point(0, p.Y + 4) };
        var t = new TextBox { Text = value, Width = width, Location = new Point(labelW, p.Y) };
        p.Controls.Add(l); p.Controls.Add(t); p.Y += 30;
        return t;
    }

    void Gap(Page p, int h) { p.Y += h; }

    // ---- pages ------------------------------------------------------------------------------------
    void BuildPages()
    {
        // Role
        pRole = NewPage("Welcome", "Install the read-only Proteox fridge gateway, or point this PC at one.");
        if (installed) Para(pRole, "Installed in " + o.Dir + ". Updating keeps its settings, credentials, history and logs.", false, 0, true);
        Gap(pRole, 4);
        rServer = Radio(pRole, installed ? "Update this gateway PC" : "Gateway PC: run the gateway on this PC",
            "Installs the gateway with its own Python, the dashboards and a Windows service that starts at boot. " +
            "Choose this on the PC that can reach the fridge (or SD2 itself). Nothing else needs to be installed.");
        rViewer = Radio(pRole, "Viewing PC: open the dashboard from a gateway PC",
            "Adds " + o.HostName + " to this PC's hosts file and a desktop shortcut. Nothing runs on this PC; " +
            "a browser is all a viewer needs. You can also skip this and type the gateway's IP address in a browser.");
        rRemove = Radio(pRole, "Remove", "Uninstalls the gateway service from this PC, or removes the viewer hosts entry.");
        rServer.Checked = o.Role == "server"; rViewer.Checked = o.Role == "viewer"; rRemove.Checked = o.Role == "remove";

        // Folder
        pDir = NewPage("Install folder", "The gateway, dashboards and Python go here. Settings and history stay in it too.");
        tDir = Field(pDir, "Folder", o.Dir, 360, 60);
        var browse = new Button { Text = "Browse...", Location = new Point(430, pDir.Y - 31), Width = 90, Height = 25, FlatStyle = FlatStyle.System };
        browse.Click += delegate { using (var d = new FolderBrowserDialog { SelectedPath = tDir.Text }) if (d.ShowDialog(this) == DialogResult.OK) tDir.Text = Path.Combine(d.SelectedPath, "FridgeGateway"); };
        pDir.Controls.Add(browse);
        Para(pDir, "Use a local folder without spaces. It will hold:", true);
        Para(pDir, "runtime\\python   its own Python 3.13 (no conda needed)\r\n" +
                   "backend\\         the gateway, config\\gateway.json, .private\\ (DECS login),\r\n" +
                   "                 data\\ (history database, service.log)\r\n" +
                   "web\\             the dashboard (served by the gateway; no web server needed)", true, 12).Font = new Font("Consolas", 8.5f);

        // Fridge
        pFridge = NewPage("Fridge connection", "Where the gateway reads from. Every request is a read; nothing is ever set.");
        var ml = new Label { Text = "DECS mode", Width = 170, Location = new Point(0, pFridge.Y + 4) };
        cMode = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Width = 200, Location = new Point(170, pFridge.Y) };
        cMode.Items.AddRange(new object[] { "primary", "failover", "always", "off" });
        cMode.SelectedItem = o.Mode;
        pFridge.Controls.Add(ml); pFridge.Controls.Add(cMode); pFridge.Y += 30;
        lModeInfo = Para(pFridge, "", true, 170);
        pFridge.Y += 22;
        cMode.SelectedIndexChanged += delegate { ModeInfo(); };
        ModeInfo();
        tRouter = Field(pFridge, "DECS router", o.RouterUrl);
        tDash = Field(pFridge, "SD2 dashboard", o.DashboardUrl);
        tHist = Field(pFridge, "SD2 history API", o.HistoryUrl);
        Para(pFridge, "The defaults are the lab's addresses: DECS router 192.168.1.254 on the fridge network, and the existing " +
                      "Proteox Dashboard on SD2 (130.209.177.88). They can be changed later in the dashboard's Settings.", true);

        // Credentials
        pCreds = NewPage("DECS login", "The read-only DECS session uses the same login as the existing Proteox Dashboard.");
        string credPath = Path.Combine(o.Dir, @"backend\.private\decsvisa.env");
        bool haveCreds = File.Exists(credPath);
        string suggested = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), @"Proteox Dashboard\.private\decsvisa.env");
        rcKeep = Radio(pCreds, "Keep the installed login", haveCreds ? "From " + credPath : "None installed yet.");
        rcKeep.Enabled = haveCreds;
        rcFile = Radio(pCreds, "Copy a decsvisa.env file", null);
        tCredFile = new TextBox { Text = File.Exists(suggested) ? suggested : "", Width = 470, Location = new Point(18, pCreds.Y) };
        var cb = new Button { Text = "Browse...", Location = new Point(496, pCreds.Y - 1), Width = 90, Height = 25, FlatStyle = FlatStyle.System };
        cb.Click += delegate
        {
            using (var d = new OpenFileDialog { Filter = "decsvisa.env|*.env|All files|*.*", FileName = tCredFile.Text })
                if (d.ShowDialog(this) == DialogResult.OK) { tCredFile.Text = d.FileName; rcFile.Checked = true; }
        };
        pCreds.Controls.Add(tCredFile); pCreds.Controls.Add(cb); pCreds.Y += 30;
        Para(pCreds, "On SD2 it is in Documents\\Proteox Dashboard\\.private\\. Copy it with a USB stick or a network share; never email it.", true, 18);
        lCredInfo = Para(pCreds, "", false, 18);
        lCredInfo.ForeColor = Color.FromArgb(40, 120, 20); pCreds.Y += 8;
        rcEnter = Radio(pCreds, "Type the login", null);
        tUser = Field(pCreds, "     WAMP_USER", "", 240);
        tSecret = Field(pCreds, "     WAMP_USER_SECRET", "", 240);
        tSecret.UseSystemPasswordChar = true;
        rcNone = Radio(pCreds, "No login (DECS mode off)", "The gateway then reads only from the SD2 dashboard.");
        tUser.TextChanged += delegate { rcEnter.Checked = true; };
        tSecret.TextChanged += delegate { rcEnter.Checked = true; };
        tCredFile.TextChanged += delegate { rcFile.Checked = true; CredInfo(); };
        if (haveCreds) rcKeep.Checked = true; else rcFile.Checked = true;
        CredInfo();

        // Settings login
        pLogin = NewPage("Settings login", "Who may change the gateway's settings from the dashboard.");
        bool haveLogin = File.Exists(Path.Combine(o.Dir, @"backend\.private\users.json"));
        Para(pLogin, "Data sources, logging, panels and limits can be changed in the dashboard's Settings after logging in, so this setup is not needed for that. " +
                     "The login never gives control of the fridge.");
        Gap(pLogin, 4);
        rlKeep = Radio(pLogin, "Keep the current login", haveLogin ? null : "None set yet.");
        rlKeep.Enabled = haveLogin;
        rlSet = Radio(pLogin, haveLogin ? "Set a new login" : "Set a login", null);
        tLoginUser = Field(pLogin, "     User name", "", 240);
        tLoginPass = Field(pLogin, "     Password", "", 240);
        tLoginPass2 = Field(pLogin, "     Password again", "", 240);
        tLoginPass.UseSystemPasswordChar = true; tLoginPass2.UseSystemPasswordChar = true;
        Para(pLogin, "At least 8 characters. Use one that is not used anywhere else: the dashboard is http, so it crosses the lab network unencrypted. " +
                     "To change or reset it, run this setup again.", true, 18);
        rlNone = Radio(pLogin, "No login", "Settings stay view-only for everyone.");
        foreach (TextBox t in new[] { tLoginUser, tLoginPass, tLoginPass2 }) t.TextChanged += delegate { rlSet.Checked = true; };
        if (haveLogin) rlKeep.Checked = true; else rlSet.Checked = true;

        // Web
        pWeb = NewPage("Web access", "How other PCs reach the dashboard.");
        cbHttp = Check(pWeb, "Serve the dashboard on port", null, o.HttpPort > 0);
        nHttp = new NumericUpDown { Minimum = 1, Maximum = 65535, Value = o.HttpPort > 0 ? o.HttpPort : 80, Width = 70, Location = new Point(200, pWeb.Y - 26) };
        pWeb.Controls.Add(nHttp);
        Para(pWeb, "Recommended. The address then needs no port number (http://" + o.HostName + "/). The service answers through " +
                   "Windows' own web listener (http.sys), which shares port 80 with BranchCache and IIS, so no nginx or Apache is needed. " +
                   "The gateway itself then listens on this PC only.", true, 18);
        var ul = new Label { Text = "Gateway port (internal)", AutoSize = true, Location = new Point(0, pWeb.Y + 4) };
        nUp = new NumericUpDown { Minimum = 1024, Maximum = 65535, Value = o.Upstream, Width = 70, Location = new Point(200, pWeb.Y) };
        pWeb.Controls.Add(ul); pWeb.Controls.Add(nUp); pWeb.Y += 30;
        Para(pWeb, "8097 unless something else uses it. Without the port-80 option this is the port in the address (http://" + o.HostName + ":8097/).", true, 18);
        tHost = Field(pWeb, "Dashboard name", o.HostName, 300, 200);
        tLocalIp = Field(pWeb, "Name points to (this PC)", o.LocalIp, 120, 200);
        Para(pWeb, "hosts entry on this PC only. A spare loopback address, so localhost and 127.0.0.1 stay free for other work. " +
                   "Empty = no entry. Viewing PCs point the name at this PC's network address instead.", true, 18);
        cbFirewall = Check(pWeb, "Open the Windows firewall for these networks", null, o.Firewall);
        tRanges = new TextBox { Text = o.Ranges, Width = 420, Location = new Point(18, pWeb.Y) };
        pWeb.Controls.Add(tRanges); pWeb.Y += 30;
        Para(pWeb, "Campus 130.209.0.0/16 and the VPN ranges. Without a rule only this PC can open the dashboard.", true, 18);
        cbHttp.CheckedChanged += delegate { nHttp.Enabled = cbHttp.Checked; };
        cbFirewall.CheckedChanged += delegate { tRanges.Enabled = cbFirewall.Checked; };
        nHttp.Enabled = cbHttp.Checked; tRanges.Enabled = cbFirewall.Checked;

        // Ready
        pReady = NewPage("Ready to install", "Check the summary, then Install.");
        lReady = new Label { AutoSize = false, Location = new Point(0, 0), Size = new Size(636, 168), Font = new Font("Consolas", 9f) };
        pReady.Controls.Add(lReady); pReady.Y = 178;
        cbDecsTest = Check(pReady, "Also run the DECS read test (about 30 s)", "Opens a bounded read-only DECS session for two cycles and shows the result. " +
                                     "Needs the fridge network. The normal one-refresh test always runs.", false);

        // Viewer
        pViewer = NewPage("Viewing PC", "Point this PC at the gateway PC.");
        tViewerIp = Field(pViewer, "Gateway PC address", o.ViewerServer, 200, 150);
        var test = new Button { Text = "Test", Location = new Point(360, pViewer.Y - 31), Width = 80, Height = 25, FlatStyle = FlatStyle.System };
        pViewer.Controls.Add(test);
        lViewerTest = Para(pViewer, "Type the gateway PC's IP address (for SD2: 130.209.177.88), then Test.", true);
        test.Click += delegate { ViewerTest(); };
        string curIp = Engine.CurrentHostsIp(o.HostName);
        cbHosts = Check(pViewer, "Map " + o.HostName + " to it in this PC's hosts file", curIp != null ? "Currently " + curIp + "; it will be replaced." : "Re-run this setup if the gateway PC's address changes.", true);
        cbShortcut = Check(pViewer, "Add a \"Proteox Control\" shortcut to the desktop (all users)", null, true);
        if (curIp != null && tViewerIp.Text.Length == 0) tViewerIp.Text = curIp;

        // Remove
        pRemove = NewPage("Remove", installed ? "Uninstall the gateway service from this PC." : "Remove the viewer settings from this PC.");
        if (installed)
        {
            Para(pRemove, "Stops and deletes the FridgeGateway service, its firewall rule and the program files in " + o.Dir + ".");
            cbPurge = Check(pRemove, "Also delete settings, the DECS login, the history database and logs", "Leave this off to keep them for a reinstall.", o.Purge);
        }
        else Para(pRemove, "Removes the " + o.HostName + " line from this PC's hosts file and the desktop shortcut.");

        // Work
        pWork = NewPage("Working", "");
        lWorkTitle = Para(pWork, "", false, 0, true);
        bar = new ProgressBar { Style = ProgressBarStyle.Marquee, Width = 636, Height = 8, Location = new Point(0, pWork.Y) };
        pWork.Controls.Add(bar); pWork.Y += 16;
        tLog = new TextBox { Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, Font = new Font("Consolas", 8.5f),
                             BackColor = Color.FromArgb(248, 249, 250), Location = new Point(0, pWork.Y), Size = new Size(636, 330) };
        pWork.Controls.Add(tLog);

        // Done
        pDone = NewPage("Done", "");
        tDone = new TextBox { Multiline = true, ReadOnly = true, BorderStyle = BorderStyle.None, BackColor = Color.White, Font = f9,
                              Location = new Point(0, 0), Size = new Size(636, 300), ScrollBars = ScrollBars.Vertical };
        pDone.Controls.Add(tDone);
        bOpen = new Button { Text = "Open the dashboard", Location = new Point(0, 310), Width = 160, Height = 28, FlatStyle = FlatStyle.System };
        bCopy = new Button { Text = "Copy the log", Location = new Point(170, 310), Width = 120, Height = 28, FlatStyle = FlatStyle.System };
        bOpen.Click += delegate { if (doneUrl.Length > 0) try { Process.Start(doneUrl); } catch { } };
        bCopy.Click += delegate { try { Clipboard.SetText(tLog.Text); } catch { } };
        pDone.Controls.Add(bOpen); pDone.Controls.Add(bCopy);
    }

    void ModeInfo()
    {
        string m = (string)cMode.SelectedItem;
        lModeInfo.Text =
            m == "primary" ? "Reads DECS directly every 5 s and uses the SD2 dashboard only while DECS is unreachable. For a second PC on the fridge network." :
            m == "failover" ? "Uses the SD2 dashboard and opens its own DECS session only when that is down. Choose this on SD2 itself." :
            m == "always" ? "Uses the SD2 dashboard and keeps its own DECS session to fill gaps." :
                            "Never opens a DECS session; reads only the SD2 dashboard.";
    }

    void CredInfo()
    {
        if (lCredInfo == null) return;
        string f = tCredFile.Text.Trim();
        if (f.Length == 0) { lCredInfo.Text = ""; return; }
        List<string> keys = Engine.CredKeys(f);
        lCredInfo.Text = keys == null ? "Cannot read " + f :
                         keys.Count == 2 ? "File OK: WAMP_USER and WAMP_USER_SECRET found." :
                         "This file is missing " + string.Join(" and ", new[] { "WAMP_USER", "WAMP_USER_SECRET" }.Where(k => !keys.Contains(k))) + ".";
        lCredInfo.ForeColor = keys != null && keys.Count == 2 ? Color.FromArgb(40, 120, 20) : Color.FromArgb(200, 30, 20);
    }

    void ViewerTest()
    {
        string ip = tViewerIp.Text.Trim();
        if (ip.Length == 0) return;
        Cursor = Cursors.WaitCursor;
        int code = Engine.GatewayAt("http://" + ip, 4000);
        if (code != 0) { o.ViewerPort = 80; lViewerTest.Text = "Found the gateway at http://" + ip + "/ (HTTP " + code + ")."; }
        else
        {
            code = Engine.GatewayAt("http://" + ip + ":8097", 4000);
            if (code != 0) { o.ViewerPort = 8097; lViewerTest.Text = "Found the gateway at http://" + ip + ":8097/ (HTTP " + code + "). It is not on port 80."; }
            else lViewerTest.Text = "No answer from " + ip + " on port 80 or 8097. Check the address, that the service runs, and the gateway PC's firewall.";
        }
        lViewerTest.ForeColor = code != 0 ? Color.FromArgb(40, 120, 20) : Color.FromArgb(200, 30, 20);
        Cursor = Cursors.Default;
    }

    // ---- navigation -------------------------------------------------------------------------------
    List<Page> Flow()
    {
        if (rViewer.Checked) return new List<Page> { pRole, pViewer, pWork, pDone };
        if (rRemove.Checked) return new List<Page> { pRole, pRemove, pWork, pDone };
        return new List<Page> { pRole, pDir, pFridge, pCreds, pLogin, pWeb, pReady, pWork, pDone };
    }

    void ShowPage(Page p)
    {
        if (cur != null) cur.Visible = false;
        cur = p; p.Visible = true;
        hTitle.Text = p.Title; hSub.Text = p.Sub;
        List<Page> flow = Flow();
        int i = flow.IndexOf(p);
        back.Enabled = i > 0 && p != pWork && p != pDone;
        next.Text = p == pReady ? "Install" : p == pViewer ? "Apply" : p == pRemove ? "Remove" : p == pDone ? "Close" : "Next >";
        next.Enabled = p != pWork;
        cancel.Enabled = p != pWork && p != pDone;
        if (p == pReady) lReady.Text = Summary();
    }

    public void ShowIndex(int i) { ShowPage(pages[i]); }
    public int PageCount { get { return pages.Count; } }

    void Go(int dir)
    {
        if (cur == pDone) { Close(); return; }
        if (dir > 0 && !ValidatePage(cur)) return;
        List<Page> flow = Flow();
        int i = flow.IndexOf(cur) + dir;
        if (i < 0 || i >= flow.Count) return;
        ShowPage(flow[i]);
        if (cur == pWork) Start();
    }

    bool Fail(string msg) { MessageBox.Show(this, msg, "Proteox fridge gateway setup", MessageBoxButtons.OK, MessageBoxIcon.Warning); return false; }

    bool ValidatePage(Page p)
    {
        if (p == pDir)
        {
            string d = tDir.Text.Trim();
            if (d.Length < 4 || !Path.IsPathRooted(d)) return Fail("Choose a full folder path, for example C:\\FridgeGateway.");
            if (d.Contains(" ")) return Fail("Choose a folder without spaces.");
            o.Dir = d;
        }
        if (p == pFridge)
        {
            if (!tRouter.Text.StartsWith("ws://") && !tRouter.Text.StartsWith("wss://")) return Fail("The DECS router address looks like ws://192.168.1.254:8080/ws.");
            Uri u;
            if (!Uri.TryCreate(tDash.Text.Trim(), UriKind.Absolute, out u) || !Uri.TryCreate(tHist.Text.Trim(), UriKind.Absolute, out u))
                return Fail("The SD2 addresses look like http://130.209.177.88:8088.");
        }
        if (p == pCreds)
        {
            if (rcFile.Checked)
            {
                List<string> k = Engine.CredKeys(tCredFile.Text.Trim());
                if (k == null || k.Count < 2) return Fail("Choose a decsvisa.env file with WAMP_USER and WAMP_USER_SECRET.");
            }
            if (rcEnter.Checked && (tUser.Text.Trim().Length == 0 || tSecret.Text.Trim().Length == 0)) return Fail("Type both WAMP_USER and WAMP_USER_SECRET.");
        }
        if (p == pLogin && rlSet.Checked)
        {
            string bad = Engine.LoginProblem(tLoginUser.Text.Trim(), tLoginPass.Text);
            if (bad != null) return Fail(bad);
            if (tLoginPass.Text != tLoginPass2.Text) return Fail("The two passwords differ.");
        }
        if (p == pWeb)
        {
            if (cbHttp.Checked && (int)nHttp.Value == (int)nUp.Value) return Fail("The web port and the gateway port must differ.");
            if (cbFirewall.Checked && tRanges.Text.Trim().Length == 0) return Fail("List at least one network, for example 130.209.0.0/16.");
            if (tHost.Text.Trim().Length == 0 || tHost.Text.Contains(" ")) return Fail("Type a dashboard name, for example " + K.DefaultHost + ".");
        }
        if (p == pViewer && tViewerIp.Text.Trim().Length == 0) return Fail("Type the gateway PC's address.");
        Collect();
        return true;
    }

    void Collect()
    {
        o.Role = rViewer.Checked ? "viewer" : rRemove.Checked ? "remove" : "server";
        o.Dir = tDir.Text.Trim();
        o.Mode = (string)cMode.SelectedItem;
        o.RouterUrl = tRouter.Text.Trim(); o.DashboardUrl = tDash.Text.Trim().TrimEnd('/'); o.HistoryUrl = tHist.Text.Trim().TrimEnd('/');
        o.Creds = rcKeep.Checked ? "keep" : rcFile.Checked ? "file" : rcEnter.Checked ? "enter" : "none";
        o.CredsFile = tCredFile.Text.Trim(); o.CredsUser = tUser.Text; o.CredsSecret = tSecret.Text;
        o.HttpPort = cbHttp.Checked ? (int)nHttp.Value : 0; o.Upstream = (int)nUp.Value;
        o.HostName = tHost.Text.Trim(); o.LocalIp = tLocalIp.Text.Trim(); o.Firewall = cbFirewall.Checked; o.Ranges = tRanges.Text.Trim();
        o.Login = rlKeep.Checked ? "keep" : rlSet.Checked ? "set" : "none"; o.LoginUser = tLoginUser.Text.Trim(); o.LoginPassword = tLoginPass.Text;
        o.DecsTest = cbDecsTest.Checked;
        o.ViewerServer = tViewerIp.Text.Trim(); o.ViewerHosts = cbHosts.Checked; o.ViewerShortcut = cbShortcut.Checked;
        o.Purge = cbPurge != null && cbPurge.Checked;
    }

    static bool IsIPv4Text(string s) { return Engine.IsIPv4(s); }

    string Summary()
    {
        Collect();
        string web = o.HttpPort > 0 ? "port " + o.HttpPort + " (http://" + o.HostName + (o.HttpPort == 80 ? "" : ":" + o.HttpPort) + "/), gateway on 127.0.0.1:" + o.Upstream
                                    : "port " + o.Upstream + " (http://" + o.HostName + ":" + o.Upstream + "/)";
        return "Folder:          " + o.Dir + (installed ? "   (update; settings, login and history kept)" : "") + "\r\n" +
               "DECS mode:       " + (o.Creds == "none" ? "off" : o.Mode) + "\r\n" +
               "DECS router:     " + o.RouterUrl + "\r\n" +
               "SD2 dashboard:   " + o.DashboardUrl + "  /  " + o.HistoryUrl + "\r\n" +
               "DECS login:      " + (o.Creds == "keep" ? "keep the installed one" : o.Creds == "file" ? "copy " + o.CredsFile : o.Creds == "enter" ? "typed in" : "none") + "\r\n" +
               "Settings login:  " + (o.Login == "keep" ? "keep the current one" : o.Login == "set" ? o.LoginUser : "none (settings view-only)") + "\r\n" +
               "Web:             " + web + "\r\n" +
               "This PC:         " + (IsIPv4Text(o.LocalIp) ? "hosts " + o.LocalIp + " " + o.HostName + ", desktop shortcut" : "no hosts entry, desktop shortcut") + "\r\n" +
               "Firewall:        " + (o.Firewall ? "allow from " + o.Ranges : "no rule") + "\r\n" +
               "Service:         FridgeGateway, starts at boot, restarts on failure";
    }

    // ---- run --------------------------------------------------------------------------------------
    void Log(string line)
    {
        if (tLog.InvokeRequired) { tLog.BeginInvoke(new Action<string>(Log), line); return; }
        tLog.AppendText(line + "\r\n");
    }

    void Start()
    {
        working = true;
        lWorkTitle.Text = o.Role == "viewer" ? "Setting up this viewing PC..." : o.Role == "remove" ? "Removing..." : "Installing...";
        hTitle.Text = lWorkTitle.Text.TrimEnd('.');
        var eng = new Engine(o) { Log = Log };
        var t = new Thread(() =>
        {
            string error = null;
            try
            {
                if (o.Role == "viewer") eng.ApplyViewer();
                else if (o.Role == "remove") { if (installed) eng.Uninstall(); else eng.RemoveViewer(); }
                else eng.InstallServer();
            }
            catch (Exception e) { error = e.Message; }
            BeginInvoke(new Action(() => Finished(error)));
        }) { IsBackground = true };
        t.Start();
    }

    void Finished(string error)
    {
        working = false; failed = error != null;
        if (failed) Log("\r\nFAILED: " + error);
        bar.Style = ProgressBarStyle.Continuous; bar.Value = 100;
        var sb = new StringBuilder();
        if (failed)
        {
            pDone.Title = "Setup did not finish"; pDone.Sub = "Nothing on the fridge was changed.";
            sb.AppendLine(error).AppendLine().AppendLine("The log is below; use Copy the log to share it.");
        }
        else if (o.Role == "viewer")
        {
            pDone.Title = "This PC is ready"; pDone.Sub = "Open the dashboard from the desktop shortcut or a browser.";
            doneUrl = "http://" + (o.ViewerHosts ? o.HostName : o.ViewerServer) + (o.ViewerPort == 80 ? "" : ":" + o.ViewerPort) + "/";
            sb.AppendLine("Dashboard:  " + doneUrl).AppendLine()
              .AppendLine("If the gateway PC's address changes, run this setup again and choose Viewing PC.");
        }
        else if (o.Role == "remove")
        {
            pDone.Title = "Removed"; pDone.Sub = "";
            sb.AppendLine(installed ? "The gateway service and program files were removed." : "The hosts entry and shortcut were removed.");
        }
        else
        {
            pDone.Title = "The gateway is installed"; pDone.Sub = "It runs as the Windows service FridgeGateway and starts at boot.";
            string port = o.HttpPort > 0 ? (o.HttpPort == 80 ? "" : ":" + o.HttpPort) : ":" + o.Upstream;
            doneUrl = o.NoSystem ? "http://127.0.0.1" + port + "/" : "http://" + o.HostName + port + "/";
            sb.AppendLine("On this PC:        " + doneUrl + "   (or http://127.0.0.1" + port + "/)");
            foreach (string ip in Engine.LocalIPv4()) sb.AppendLine("From other PCs:    http://" + ip + port + "/");
            sb.AppendLine("By name:           http://" + o.HostName + port + "/   (after the viewing PC's hosts entry)").AppendLine()
              .AppendLine("Viewing PCs need nothing installed. To use the name, run this same setup on each one and choose")
              .AppendLine("Viewing PC, or add this line to C:\\Windows\\System32\\drivers\\etc\\hosts as administrator:")
              .AppendLine("    <this PC's IP>   " + o.HostName).AppendLine()
              .AppendLine("Service:  services.msc > Proteox fridge gateway (read-only), or sc query FridgeGateway")
              .AppendLine("Log:      " + Path.Combine(o.Dir, @"backend\data\service.log"))
              .AppendLine("Settings: log in on the dashboard (top right), then the gear");
        }
        tDone.Text = sb.ToString();
        bOpen.Visible = !failed && doneUrl.Length > 0;
        ShowPage(pDone);
    }

    // ---- testing: render every page ---------------------------------------------------------------
    public void Screenshots(string dir)
    {
        Directory.CreateDirectory(dir);
        StartPosition = FormStartPosition.Manual; Location = new Point(-3000, -3000);
        Show(); Application.DoEvents();
        var names = new[] { "role", "dir", "fridge", "creds", "login", "web", "ready", "viewer", "remove", "work", "done" };
        for (int i = 0; i < pages.Count; i++)
        {
            if (pages[i] == pWork) { tLog.Text = "Proteox fridge gateway " + Engine.Version + " -> C:\\FridgeGateway\r\nCopying the gateway, dashboards and Python...\r\n    2412 files\r\n"; lWorkTitle.Text = "Installing..."; }
            if (pages[i] == pDone) { tDone.Text = "On this PC:        http://proteox.quantcore.co.uk/   (or http://127.0.0.1/)\r\nFrom other PCs:    http://130.209.177.88/"; pDone.Title = "The gateway is installed"; }
            ShowPage(pages[i]); Application.DoEvents();
            using (var bmp = new Bitmap(Width, Height))
            {
                DrawToBitmap(bmp, new Rectangle(0, 0, Width, Height));
                bmp.Save(Path.Combine(dir, (i + 1).ToString("00") + "-" + names[i] + ".png"), System.Drawing.Imaging.ImageFormat.Png);
            }
        }
        Close();
    }
}

// ================================================================================================
static class Program
{
    static string Arg(string[] args, string name)
    {
        foreach (string a in args)
            if (a.StartsWith("/" + name + "=", StringComparison.OrdinalIgnoreCase) || a.StartsWith("-" + name + "=", StringComparison.OrdinalIgnoreCase))
                return a.Substring(name.Length + 2);
        return null;
    }

    static bool Flag(string[] args, string name)
    {
        return args.Any(a => a.Equals("/" + name, StringComparison.OrdinalIgnoreCase) || a.Equals("-" + name, StringComparison.OrdinalIgnoreCase));
    }

    [STAThread]
    static int Main(string[] args)
    {
        var o = new Options();
        o.NoSystem = Flag(args, "nosystem");
        if (Arg(args, "dir") != null) o.Dir = Arg(args, "dir");
        else { string ex = Engine.ExistingDir(); if (ex != null) o.Dir = ex; }
        if (Flag(args, "uninstall")) o.Role = "remove";
        if (Arg(args, "role") != null) o.Role = Arg(args, "role").ToLowerInvariant();

        string shots = Arg(args, "screenshots");
        if (!Flag(args, "quiet"))
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            var w = new Wizard(o);
            if (shots != null) { w.Screenshots(shots); return 0; }
            if (!o.NoSystem && !Engine.IsAdmin())
            {
                MessageBox.Show("Run this setup as administrator (right-click > Run as administrator).", "Proteox fridge gateway setup");
                return 1;
            }
            Application.Run(w);
            return 0;
        }

        // ---- quiet ----
        string logFile = Path.Combine(Path.GetTempPath(), "FridgeGateway-Setup.log");
        var log = new StreamWriter(logFile, false, new UTF8Encoding(false)) { AutoFlush = true };
        Action<string> L = s => { log.WriteLine(s); Console.WriteLine(s); };
        try
        {
            Engine.LoadExisting(o);
            if (Arg(args, "dir") != null) o.Dir = Arg(args, "dir");
            Engine.LoadConfig(o);
            if (Arg(args, "mode") != null) o.Mode = Arg(args, "mode");
            if (Arg(args, "router") != null) o.RouterUrl = Arg(args, "router");
            if (Arg(args, "dashboard") != null) o.DashboardUrl = Arg(args, "dashboard");
            if (Arg(args, "history") != null) o.HistoryUrl = Arg(args, "history");
            o.Creds = Arg(args, "creds") != null ? "file" : "keep";
            o.CredsFile = Arg(args, "creds") ?? "";
            int n;
            if (int.TryParse(Arg(args, "http"), out n)) o.HttpPort = n;
            if (int.TryParse(Arg(args, "upstream"), out n)) o.Upstream = n;
            if (Arg(args, "firewall") != null) o.Firewall = Arg(args, "firewall") != "0";
            if (Arg(args, "ranges") != null) o.Ranges = Arg(args, "ranges");
            if (Arg(args, "host") != null) o.HostName = Arg(args, "host");
            if (Arg(args, "setuser") != null)
            {
                string pf = Arg(args, "passwordfile");
                if (pf == null || !File.Exists(pf)) throw new Exception("/setuser needs /passwordfile=<file with the password on its first line>");
                o.Login = "set"; o.LoginUser = Arg(args, "setuser").Trim(); o.LoginPassword = (File.ReadAllLines(pf, Encoding.UTF8).FirstOrDefault() ?? "").Trim();
                string bad = Engine.LoginProblem(o.LoginUser, o.LoginPassword);
                if (bad != null) throw new Exception(bad);
            }
            if (Arg(args, "localip") != null) o.LocalIp = Arg(args, "localip");
            if (Arg(args, "server") != null) { o.ViewerServer = Arg(args, "server"); if (Arg(args, "role") == null) o.Role = "viewer"; }
            if (Arg(args, "shortcut") != null) o.ViewerShortcut = Arg(args, "shortcut") != "0";
            o.Purge = Flag(args, "purge");
            if (!o.NoSystem && !Engine.IsAdmin()) throw new Exception("run as administrator");
            var eng = new Engine(o) { Log = L };
            if (o.Role == "viewer")
            {
                int code = Engine.GatewayAt("http://" + o.ViewerServer, 4000);
                if (code == 0 && Engine.GatewayAt("http://" + o.ViewerServer + ":8097", 4000) != 0) o.ViewerPort = 8097;
                eng.ApplyViewer();
            }
            else if (o.Role == "remove")
            {
                if (Engine.ExistingDir() != null || Directory.Exists(Path.Combine(o.Dir, "backend"))) eng.Uninstall();
                else eng.RemoveViewer();
            }
            else eng.InstallServer();
            L("OK");
            return 0;
        }
        catch (Exception e) { L("FAILED: " + e.Message); return 1; }
        finally { log.Close(); }
    }
}
