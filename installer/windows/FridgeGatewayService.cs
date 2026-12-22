// Windows service host for the read-only fridge gateway (service name "FridgeGateway").
// Built by installer\windows\build.ps1 with the C# compiler that ships with Windows (.NET Framework 4.x)
// and installed by FridgeGateway-Setup.exe. It does two things:
//
//  1. Runs  <python> -m fridge_gateway --config <backend>\config\gateway.json  in <backend>,
//     writes its output to <backend>\data\service.log (one 10 MB backup), restarts it 10 s after any
//     exit, and stops it when the service stops.
//  2. Optionally answers on port 80 (--http 80) through Windows' own web listener (http.sys) and
//     forwards every request to the gateway on 127.0.0.1:<upstream>. http.sys shares port 80 with other
//     Windows users of it (BranchCache, IIS...), which a separate nginx/Apache could not do.
//
//   FridgeGatewayService.exe <backend folder> [--python <python.exe>] [--http <port>] [--upstream <port>]
//                            [--config <file>] [--console] [--http-prefix http://localhost:8099/]
//
// Python: --python, else <backend>\..\runtime\python\python.exe (bundled by the installer), else the
// path in <backend>\data\python-path.txt, else "python".
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.ServiceProcess;
using System.Threading;

public class FridgeGatewayService : ServiceBase
{
    static string Root, ConfigFile, PythonArg, HttpPrefix;
    static int HttpPort, Upstream = 8097;
    static readonly object LogLock = new object();
    readonly ManualResetEvent stopEvent = new ManualResetEvent(false);
    volatile bool stopping;
    Process child;
    Thread worker;
    HttpListener listener;

    public FridgeGatewayService()
    {
        ServiceName = "FridgeGateway";
        CanStop = true;
        CanShutdown = true;
        AutoLog = true;
    }

    static void Log(string line)
    {
        lock (LogLock)
        {
            try
            {
                string dir = Path.Combine(Root, "data"), file = Path.Combine(dir, "service.log");
                Directory.CreateDirectory(dir);
                var info = new FileInfo(file);
                if (info.Exists && info.Length > 10L * 1024 * 1024)   // keep one 10 MB backup
                {
                    string old = file + ".1";
                    if (File.Exists(old)) File.Delete(old);
                    File.Move(file, old);
                }
                File.AppendAllText(file, "[" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "] " + line + Environment.NewLine);
            }
            catch { /* logging must never stop the service */ }
        }
    }

    static string PythonPath()
    {
        if (!string.IsNullOrEmpty(PythonArg)) return PythonArg;
        string bundled = Path.GetFullPath(Path.Combine(Root, @"..\runtime\python\python.exe"));
        if (File.Exists(bundled)) return bundled;
        string f = Path.Combine(Path.Combine(Root, "data"), "python-path.txt");
        if (File.Exists(f))
        {
            string p = File.ReadAllText(f).Trim().Trim('"');
            if (p.Length > 0) return p;
        }
        return "python";
    }

    protected override void OnStart(string[] args)
    {
        stopping = false;
        stopEvent.Reset();
        worker = new Thread(Loop) { IsBackground = true, Name = "gateway" };
        worker.Start();
        StartFront();
    }

    protected override void OnStop()
    {
        stopping = true;
        stopEvent.Set();
        Log("service stopping");
        StopFront();
        KillChild();
        if (worker != null) worker.Join(15000);
    }

    protected override void OnShutdown() { OnStop(); }

    // ---- gateway process --------------------------------------------------------------------------

    void Loop()
    {
        while (!stopping)
        {
            try { RunOnce(); }
            catch (Exception e) { Log("could not start the gateway: " + e.Message); }
            if (stopping) break;
            Log("gateway exited; restarting in 10 s");
            stopEvent.WaitOne(10000);
        }
    }

    void RunOnce()
    {
        string py = PythonPath();
        var psi = new ProcessStartInfo(py, "-m fridge_gateway --config \"" + ConfigFile + "\"")
        {
            WorkingDirectory = Root,
            UseShellExecute = false,
            // Give the gateway its own empty stdin. Sharing ours would hang Python's start-up in
            // --console mode, because our main thread is blocked reading that same handle.
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true
        };
        psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        child = Process.Start(psi);
        child.StandardInput.Close();
        Log("started gateway pid " + child.Id + " with " + py + " --config " + ConfigFile);
        child.OutputDataReceived += (s, e) => { if (e.Data != null) Log(e.Data); };
        child.ErrorDataReceived += (s, e) => { if (e.Data != null) Log(e.Data); };
        child.BeginOutputReadLine();
        child.BeginErrorReadLine();
        child.WaitForExit();
        Log("gateway exited with code " + child.ExitCode);
    }

    void KillChild()
    {
        try
        {
            if (child != null && !child.HasExited) { child.Kill(); child.WaitForExit(10000); }
        }
        catch { }
    }

    // ---- port 80 front (http.sys) -----------------------------------------------------------------

    void StartFront()
    {
        if (HttpPort <= 0 && string.IsNullOrEmpty(HttpPrefix)) return;
        // Weak wildcard (*): answers every host name and address on this port, except where another program
        // on this PC registers a specific host with http.sys (for example http://localhost:80/ for local
        // development), which then takes precedence. A strong wildcard (+) would take those too.
        string prefix = string.IsNullOrEmpty(HttpPrefix) ? "http://*:" + HttpPort + "/" : HttpPrefix;
        ServicePointManager.DefaultConnectionLimit = 64;     // the default is 2 per host
        ServicePointManager.Expect100Continue = false;
        try
        {
            listener = new HttpListener();
            listener.Prefixes.Add(prefix);
            listener.IgnoreWriteExceptions = true;
            listener.Start();
            listener.BeginGetContext(OnContext, null);
            Log("web front listening on " + prefix + " -> http://127.0.0.1:" + Upstream + "/");
        }
        catch (Exception e)
        {
            Log("web front could not listen on " + prefix + ": " + e.Message + " (the gateway itself keeps running)");
            listener = null;
        }
    }

    void StopFront()
    {
        try { if (listener != null) { listener.Stop(); listener.Close(); } } catch { }
        listener = null;
    }

    void OnContext(IAsyncResult ar)
    {
        HttpListener l = listener;
        if (l == null) return;
        HttpListenerContext ctx;
        try { ctx = l.EndGetContext(ar); }
        catch { return; }                                  // listener stopped
        try { l.BeginGetContext(OnContext, null); } catch { }
        ThreadPool.QueueUserWorkItem(delegate { Forward(ctx); });
    }

    static bool HopByHop(string h)
    {
        switch (h.ToLowerInvariant())
        {
            case "connection": case "keep-alive": case "proxy-connection": case "proxy-authenticate":
            case "proxy-authorization": case "te": case "trailer": case "transfer-encoding": case "upgrade":
                return true;
        }
        return false;
    }

    void Forward(HttpListenerContext ctx)
    {
        HttpListenerRequest rq = ctx.Request;
        HttpListenerResponse rs = ctx.Response;
        try
        {
            var up = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + Upstream + rq.RawUrl);
            up.Method = rq.HttpMethod;
            up.AllowAutoRedirect = false;
            up.Proxy = null;
            up.Timeout = 60000;
            up.ReadWriteTimeout = 60000;
            up.AutomaticDecompression = DecompressionMethods.None;
            foreach (string h in rq.Headers.AllKeys)
            {
                string v = rq.Headers[h];
                if (HopByHop(h)) continue;
                switch (h.ToLowerInvariant())
                {
                    case "host": case "content-length": case "expect": case "date": case "range": break;
                    case "accept": up.Accept = v; break;
                    case "content-type": up.ContentType = v; break;
                    case "user-agent": up.UserAgent = v; break;
                    case "referer": up.Referer = v; break;
                    case "if-modified-since":
                        DateTime d;
                        if (DateTime.TryParse(v, out d)) up.IfModifiedSince = d;
                        break;
                    default:
                        try { up.Headers[h] = v; } catch { }
                        break;
                }
            }
            if (rq.RemoteEndPoint != null) up.Headers["X-Forwarded-For"] = rq.RemoteEndPoint.Address.ToString();
            if (rq.Headers["Host"] != null) up.Headers["X-Forwarded-Host"] = rq.Headers["Host"];
            if (rq.HasEntityBody)
            {
                if (rq.ContentLength64 >= 0) up.ContentLength = rq.ContentLength64;
                using (Stream s = up.GetRequestStream()) rq.InputStream.CopyTo(s);
            }

            HttpWebResponse r;
            try { r = (HttpWebResponse)up.GetResponse(); }
            catch (WebException we)
            {
                r = we.Response as HttpWebResponse;
                if (r == null) throw;
            }
            using (r)
            {
                rs.StatusCode = (int)r.StatusCode;
                rs.StatusDescription = r.StatusDescription;
                foreach (string h in r.Headers.AllKeys)
                {
                    string v = r.Headers[h];
                    if (HopByHop(h)) continue;
                    switch (h.ToLowerInvariant())
                    {
                        case "content-length":
                            long n;
                            if (long.TryParse(v, out n)) rs.ContentLength64 = n;
                            break;
                        case "server": case "date": break;
                        case "content-type": rs.ContentType = v; break;
                        case "location": rs.RedirectLocation = v; break;
                        default:
                            try { rs.Headers[h] = v; } catch { }
                            break;
                    }
                }
                if (rq.HttpMethod != "HEAD")
                    using (Stream s = r.GetResponseStream()) s.CopyTo(rs.OutputStream);
            }
        }
        catch (Exception)
        {
            try
            {
                byte[] body = System.Text.Encoding.UTF8.GetBytes(
                    "The fridge gateway is starting or not running. Try again in a few seconds.\n");
                rs.StatusCode = 502;
                rs.ContentType = "text/plain; charset=utf-8";
                rs.ContentLength64 = body.Length;
                rs.OutputStream.Write(body, 0, body.Length);
            }
            catch { }
        }
        finally
        {
            try { rs.Close(); } catch { }
        }
    }

    // ---- entry point ------------------------------------------------------------------------------

    static string Arg(string[] args, string name)
    {
        int i = Array.IndexOf(args, name);
        return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
    }

    public static void Main(string[] args)
    {
        string exeDir = AppDomain.CurrentDomain.BaseDirectory;
        if (args.Length > 0 && Directory.Exists(args[0])) Root = Path.GetFullPath(args[0]);
        else Root = Path.Combine(exeDir, "backend");                       // installed layout
        ConfigFile = Path.Combine(Path.Combine(Root, "config"), "gateway.json");
        if (Arg(args, "--config") != null) ConfigFile = Path.GetFullPath(Arg(args, "--config"));
        PythonArg = Arg(args, "--python");
        HttpPrefix = Arg(args, "--http-prefix");
        int n;
        if (int.TryParse(Arg(args, "--http"), out n)) HttpPort = n;
        if (int.TryParse(Arg(args, "--upstream"), out n)) Upstream = n;

        if (Array.IndexOf(args, "--console") >= 0)
        {
            var s = new FridgeGatewayService();
            s.OnStart(null);
            Console.WriteLine("FridgeGateway running in the foreground (backend " + Root + "). Log: data\\service.log. Press Enter to stop.");
            Console.ReadLine();
            s.OnStop();
            return;
        }
        ServiceBase.Run(new FridgeGatewayService());
    }
}
