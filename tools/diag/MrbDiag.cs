// MrbDiag: drives the game through a route of scenes and takes screenshots, for comparing builds of Mother Russia
// Bleeds: the real 5.3 game, the Unity 6000.3 upgrade (U0) and Radical running that upgrade (U1).
//
// The same source compiles against Unity 5.3's UnityEngine (define UNITY_5_3, C# that the 5.3 Mono runtime runs)
// and against 6000.3's modules. It does nothing unless the command line has -mrb-diag.
//
//   -mrb-diag                     turn the harness on
//   -mrb-route "<scene>@<f>,<f>;<scene>@<f>"
//                                 for each step, load the scene (the first step's scene is the one the game boots
//                                 into, so it isn't loaded) and take a screenshot <f> frames after it loaded;
//                                 after the last shot the player quits
//   -mrb-out <dir>                where shots and diag.json go (default: mrb-diag beside the working directory)
//   -mrb-fps <n>                  game time advances 1/n s a frame whatever the real frame time (Time.captureFramerate),
//                                 so the same frame number is the same game time on every machine (default 60)
//   -mrb-res <w>x<h>              windowed at this size (default 1280x720)
//   -mrb-mute                     AudioListener volume 0, every frame
//   -mrb-no-shots                 don't take screenshots (Radical takes its own: RADICAL_RENDER_SHOT)
//
// Log lines: "MRB_DIAG ..." in the player log. diag.json: per step, the scene, the frames shot, the frame the scene
// loaded at, and the exceptions and errors logged while it ran (count and the first distinct messages).
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace MrbDiag
{
    public static class Boot
    {
        static bool started;

#if !UNITY_5_3
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
#endif
        public static void Start()
        {
            if (started) return;
            started = true;
            if (!Args.Has("-mrb-diag")) return;
            var go = new GameObject("MrbDiag");
            UnityEngine.Object.DontDestroyOnLoad(go);
            go.AddComponent<Runner>();
        }
    }

    static class Args
    {
        static string[] args;

        static string[] All()
        {
            if (args == null)
            {
                try { args = Environment.GetCommandLineArgs(); }
                catch (Exception) { args = new string[0]; }
            }
            return args;
        }

        public static bool Has(string name) => Array.IndexOf(All(), name) >= 0;

        public static string Get(string name, string fallback)
        {
            var a = All();
            int i = Array.IndexOf(a, name);
            return i >= 0 && i + 1 < a.Length ? a[i + 1] : fallback;
        }
    }

    sealed class Step
    {
        public string Scene;
        public List<int> Shots = new List<int>();
        public int LoadedAt = -1;
        public int Exceptions, Errors, Warnings;
        public List<string> Messages = new List<string>();
        public List<string> Files = new List<string>();
    }

    public sealed class Runner : MonoBehaviour
    {
        readonly List<Step> steps = new List<Step>();
        int index = -1;
        int frame;
        int sceneFrame = -1;
        bool loading;
        int quitAt = -1;
        string outDir;
        bool mute, shots;
        int width = 1280, height = 720;

        void Awake()
        {
            outDir = Args.Get("-mrb-out", Path.Combine(Directory.GetCurrentDirectory(), "mrb-diag"));
            Directory.CreateDirectory(outDir);
            mute = Args.Has("-mrb-mute");
            shots = !Args.Has("-mrb-no-shots");
            int fps;
            if (!int.TryParse(Args.Get("-mrb-fps", "60"), out fps)) fps = 60;
            Time.captureFramerate = fps;
            var res = Args.Get("-mrb-res", "1280x720").Split('x');
            if (res.Length == 2) { int.TryParse(res[0], out width); int.TryParse(res[1], out height); }
            Application.runInBackground = true;
            foreach (var part in Args.Get("-mrb-route", "").Split(';'))
            {
                if (part.Trim().Length == 0) continue;
                var at = part.Split('@');
                var step = new Step { Scene = at[0].Trim() };
                if (at.Length > 1)
                    foreach (var f in at[1].Split(','))
                    {
                        int n;
                        if (int.TryParse(f.Trim(), out n)) step.Shots.Add(n);
                    }
                step.Shots.Sort();
                steps.Add(step);
            }
            Application.logMessageReceived += OnLog;
            Debug.Log("MRB_DIAG start unity=" + Application.unityVersion + " route=" + Args.Get("-mrb-route", "") + " out=" + outDir);
            Apply();
        }

        void Apply()
        {
            if (mute) AudioListener.volume = 0f;
            if (Screen.width != width || Screen.height != height || Screen.fullScreen) Screen.SetResolution(width, height, false);
        }

        Step Current() => index >= 0 && index < steps.Count ? steps[index] : null;

        void OnLog(string message, string stack, LogType type)
        {
            var step = Current();
            if (step == null) return;
            if (type == LogType.Exception) step.Exceptions++;
            else if (type == LogType.Error || type == LogType.Assert) step.Errors++;
            else if (type == LogType.Warning) step.Warnings++;
            else return;
            if (type == LogType.Warning) return;
            var first = (stack ?? "").Split('\n')[0];
            var text = type + ": " + message + (first.Length > 0 ? " @ " + first : "");
            if (step.Messages.Count < 12 && !step.Messages.Contains(text)) step.Messages.Add(text);
        }

        void Update()
        {
            frame++;
            Apply();
            if (quitAt >= 0)
            {
                if (frame >= quitAt)
                {
                    WriteSummary();
                    Debug.Log("MRB_DIAG quit");
                    Application.Quit();
                    quitAt = int.MaxValue;
                }
                return;
            }
            if (index < 0)
            {
                // The first step is the boot scene.
                index = 0;
                var step = Current();
                if (step == null) { quitAt = frame + 2; return; }
                if (SceneManager.GetActiveScene().name == step.Scene) { step.LoadedAt = frame; sceneFrame = 0; }
                else Load(step);
                return;
            }
            var s = Current();
            if (s == null) return;
            if (loading)
            {
                // Polled rather than SceneManager.sceneLoaded, which 5.3 doesn't have.
                if (SceneManager.GetActiveScene().name != s.Scene) return;
                Debug.Log("MRB_DIAG loaded " + s.Scene + " frame=" + frame);
                s.LoadedAt = frame;
                sceneFrame = 0;
                loading = false;
                return;
            }
            sceneFrame++;
            if (s.Shots.Count > 0 && s.Files.Count < s.Shots.Count && sceneFrame == s.Shots[s.Files.Count])
            {
                var file = Path.Combine(outDir, string.Format("{0:D2}-{1}-f{2:D5}.png", index, s.Scene.Replace(' ', '_'), sceneFrame));
                if (shots) Capture(file);
                s.Files.Add(file);
                Debug.Log("MRB_DIAG shot " + file + " scene=" + s.Scene + " frame=" + sceneFrame + " t=" + Time.time.ToString("F2"));
            }
            if (s.Files.Count >= s.Shots.Count && sceneFrame >= (s.Shots.Count > 0 ? s.Shots[s.Shots.Count - 1] + 2 : 0))
            {
                Debug.Log("MRB_DIAG done " + s.Scene + " exceptions=" + s.Exceptions + " errors=" + s.Errors);
                index++;
                var next = Current();
                if (next == null) quitAt = frame + 10;
                else Load(next);
            }
        }

        void Load(Step step)
        {
            Debug.Log("MRB_DIAG load " + step.Scene + " frame=" + frame);
            loading = true;
            sceneFrame = -1;
            SceneManager.LoadScene(step.Scene);
        }

        static void Capture(string file)
        {
#if UNITY_5_3
            Application.CaptureScreenshot(file);
#else
            ScreenCapture.CaptureScreenshot(file);
#endif
        }

        void WriteSummary()
        {
            var sb = new StringBuilder();
            sb.Append("{\n \"unity\": \"").Append(Application.unityVersion).Append("\",\n \"steps\": [\n");
            for (int i = 0; i < steps.Count; i++)
            {
                var s = steps[i];
                sb.Append("  {\"scene\": ").Append(Json(s.Scene)).Append(", \"loaded_at\": ").Append(s.LoadedAt)
                  .Append(", \"exceptions\": ").Append(s.Exceptions).Append(", \"errors\": ").Append(s.Errors)
                  .Append(", \"warnings\": ").Append(s.Warnings).Append(", \"shots\": [");
                for (int j = 0; j < s.Files.Count; j++) sb.Append(j > 0 ? ", " : "").Append(Json(Path.GetFileName(s.Files[j])));
                sb.Append("], \"messages\": [");
                for (int j = 0; j < s.Messages.Count; j++) sb.Append(j > 0 ? ", " : "").Append(Json(s.Messages[j]));
                sb.Append("]}").Append(i + 1 < steps.Count ? ",\n" : "\n");
            }
            sb.Append(" ]\n}\n");
            File.WriteAllText(Path.Combine(outDir, "diag.json"), sb.ToString());
        }

        static string Json(string s)
        {
            var sb = new StringBuilder("\"");
            foreach (var c in s)
            {
                if (c == '"' || c == '\\') sb.Append('\\').Append(c);
                else if (c < ' ') sb.Append("\\u").Append(((int)c).ToString("x4"));
                else sb.Append(c);
            }
            return sb.Append('"').ToString();
        }
    }
}
