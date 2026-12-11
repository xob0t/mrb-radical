// MrbRoute: player 1's buttons from a route instead of the keyboard, and a pilot that writes such routes
// (C# 5; built by Radical's pipeline into the MrbRadical assembly).
//
// radical/passes/Play.cs sends every Rewired.Player query in the game's code (GetButton, GetButtonDown, GetButtonUp,
// GetAxis, GetAxisRaw, GetNegativeButtonDown, each by action name) through the methods below. Without -mrb-keys or
// -mrb-pilot they forward to Rewired unchanged. With one of them, Rewired player "Player1" answers from the route: the
// keys of Rewired's keyboard map (W S A D: Up Down Left Right, K Punch, L Jump, I Kick, O Grab, Q Sample, E Dash,
// F Life, R Berserk, Return Start), held or not at each frame, as the keyboard would give them. Its axes read 0, as
// the keyboard map has no axis.
//
//   -mrb-keys <file>      replay a route: a Radical input script (RADICAL_INPUT_SCRIPT format: "frame N down K" and
//                         "frame N up K"; tap; end) whose frames are shifted by its "# mrb-anchor <frame>" line to this
//                         run's anchor, the first frame player 1 has control in the level. In Radical the shift is 0,
//                         so the same file given to RADICAL_INPUT_SCRIPT (no -mrb-keys) plays the same keys through
//                         the real keyboard path. Unity's player can't read a Radical input script: this is how a
//                         route runs there (radical/unity_play.py).
//   -mrb-pilot            player 1 is played by the pilot below, through the same route path: it fights the level's
//                         boss with the keyboard's buttons only, and writes what it held, frame by frame, as an input
//                         script: <-mrb-play-out>/route.txt, with its anchor. That file is the route.
//   -mrb-boss-log         every second of a level: player 1's and the boss's position and life (MRB_ROUTE lines).
//
// The route's frames are Radical's input-script frames: Time.frameCount - 1.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;

namespace MrbRadical
{
    public static class MrbRoute
    {
        static bool checkedArgs, replay, pilot, bossLog;
        static readonly string[] KeyNames = { "W", "S", "A", "D", "K", "L", "I", "O", "Q", "E", "F", "R", "Return" };
        static readonly string[] KeyActions = { "Up", "Down", "Left", "Right", "Punch", "Jump", "Kick", "Grab", "Sample", "Dash", "Life", "Berserk", "Start" };
        const int NKeys = 13;
        public const int Up = 0, Down = 1, Left = 2, Right = 3, Punch = 4, Jump = 5, Kick = 6, Grab = 7, Sample = 8, Dash = 9, Life = 10, Berserk = 11, Start = 12;

        // Replay: per key, (script frame, down) in file order.
        static readonly List<int>[] evFrame = new List<int>[NKeys];
        static readonly List<bool>[] evDown = new List<bool>[NKeys];
        static int routeAnchor = -1, routeEnd = int.MaxValue;
        static int anchor = -1;  // this run's anchor (script frame), once known
        static string anchorScene;

        // The frame the keys are known for, and what was held then and the frame before.
        static int curFrame = int.MinValue;
        static bool[] held = new bool[NKeys], prev = new bool[NKeys];

        // Pilot recording.
        static readonly StringBuilder rec = new StringBuilder();
        static bool[] recHeld = new bool[NKeys];
        static string outDir;
        static int lastWrite;
        static MrbPilot pilotImpl;

        static bool On()
        {
            if (checkedArgs) return replay || pilot;
            checkedArgs = true;
            string[] args;
            try { args = Environment.GetCommandLineArgs(); }
            catch (Exception) { args = new string[0]; }
            if (Array.IndexOf(args, "-mrb-play") < 0) return false;
            int i = Array.IndexOf(args, "-mrb-keys");
            if (i >= 0 && i + 1 < args.Length) replay = Load(args[i + 1]);
            pilot = !replay && Array.IndexOf(args, "-mrb-pilot") >= 0;
            bossLog = Array.IndexOf(args, "-mrb-boss-log") >= 0;
            int o = Array.IndexOf(args, "-mrb-play-out");
            outDir = Path.GetFullPath(o >= 0 && o + 1 < args.Length ? args[o + 1] : Path.Combine(Directory.GetCurrentDirectory(), "mrb-play"));
            if (pilot) pilotImpl = new MrbPilot();
            if (replay || pilot)
                Debug.Log("MRB_ROUTE start " + (replay ? "replay anchor=" + routeAnchor : "pilot"));
            return replay || pilot;
        }

        internal static bool BossLog { get { On(); return bossLog; } }

        static bool Load(string path)
        {
            for (int k = 0; k < NKeys; k++) { evFrame[k] = new List<int>(); evDown[k] = new List<bool>(); }
            string[] lines;
            try { lines = File.ReadAllLines(path); }
            catch (Exception e) { Debug.LogError("MRB_ROUTE can't read " + path + ": " + e.Message); return false; }
            foreach (var raw in lines)
            {
                var line = raw.Trim();
                if (line.StartsWith("# mrb-anchor "))
                {
                    int.TryParse(line.Substring(13).Trim(), out routeAnchor);
                    continue;
                }
                int hash = line.IndexOf('#');
                if (hash >= 0) line = line.Substring(0, hash).Trim();
                if (line.Length == 0) continue;
                var w = line.Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
                int f;
                if (w.Length < 3 || w[0] != "frame" || !int.TryParse(w[1], out f)) continue;
                if (w[2] == "end") { routeEnd = Math.Min(routeEnd, f); continue; }
                if (w.Length < 4) continue;
                int key = Array.FindIndex(KeyNames, n => string.Equals(n, w[3], StringComparison.OrdinalIgnoreCase));
                if (key < 0) { Debug.LogWarning("MRB_ROUTE key " + w[3] + " isn't in Rewired's keyboard map; ignored"); continue; }
                if (w[2] == "down" || w[2] == "up") { evFrame[key].Add(f); evDown[key].Add(w[2] == "down"); }
                else if (w[2] == "tap")
                {
                    int n = 2;
                    if (w.Length > 4) int.TryParse(w[4], out n);
                    evFrame[key].Add(f); evDown[key].Add(true);
                    evFrame[key].Add(f + Math.Max(1, n)); evDown[key].Add(false);
                }
            }
            if (routeAnchor < 0) { Debug.LogError("MRB_ROUTE " + path + " has no '# mrb-anchor <frame>' line"); return false; }
            return true;
        }

        // The state at a route frame (the file's own numbering).
        static bool RouteHeld(int key, int f)
        {
            if (f >= routeEnd) return false;
            var fr = evFrame[key];
            bool down = false;
            for (int i = 0; i < fr.Count && fr[i] <= f; i++) down = evDown[key][i];
            return down;
        }

        static int ScriptFrame() { return Time.frameCount - 1; }

        // The level's anchor: the first frame player 1 has control in a level.
        static void FindAnchor(int f)
        {
            string scene = GameManager.current_scene ?? "";
            if (anchor >= 0 && scene != anchorScene && anchorScene != null)
            {
                // A new scene: the route (one level) is over.
                if (pilot) Finish("scene " + scene);
                anchor = -2;
            }
            if (anchor != -1) return;
            if (!(scene.StartsWith("Level ") || scene.StartsWith("Survival ")) || !GameLoader.ready || GameManager.scene_transition) return;
            var p = Player1();
            if (p == null || !p.controls_activated || p.ground_box == null) return;
            anchor = f;
            anchorScene = scene;
            Debug.Log("MRB_ROUTE anchor " + scene + " frame=" + f + (replay ? " shift=" + (f - routeAnchor) : ""));
            if (pilot)
            {
                rec.Append("# MRB route for ").Append(scene).Append(", written by MrbRoute's pilot (radical/compat/MrbRoute.cs).\n");
                rec.Append("# Keys are Rewired's keyboard map: W S A D move, K punch, I kick, L jump.\n");
                rec.Append("# mrb-anchor ").Append(f).Append('\n');
            }
        }

        internal static Player Player1()
        {
            var ps = GameManager.GetPlayers();
            if (ps == null) return null;
            foreach (var p in ps) if (p != null && p.controller == 1) return p;
            return null;
        }

        // Called at each query: brings the keys to this frame.
        static void Sync()
        {
            int f = ScriptFrame();
            if (f == curFrame) return;
            bool consecutive = f == curFrame + 1;
            var last = held;
            held = prev; prev = last;  // reuse the arrays
            FindAnchor(f);
            if (replay)
            {
                if (anchor >= 0)
                    for (int k = 0; k < NKeys; k++)
                    {
                        held[k] = RouteHeld(k, f - anchor + routeAnchor);
                        prev[k] = consecutive ? prev[k] : RouteHeld(k, f - 1 - anchor + routeAnchor);
                    }
                else
                    for (int k = 0; k < NKeys; k++) held[k] = prev[k] = false;
            }
            else if (pilot)
            {
                if (anchor >= 0 && pilotImpl != null)
                {
                    for (int k = 0; k < NKeys; k++) held[k] = false;
                    pilotImpl.Decide(f - anchor, held);
                }
                else for (int k = 0; k < NKeys; k++) held[k] = false;
                if (!consecutive) for (int k = 0; k < NKeys; k++) prev[k] = recHeld[k];
                Record(f);
            }
            curFrame = f;
        }

        static void Record(int f)
        {
            if (anchor < 0) return;
            for (int k = 0; k < NKeys; k++)
                if (held[k] != recHeld[k])
                {
                    rec.Append("frame ").Append(f).Append(held[k] ? " down " : " up ").Append(KeyNames[k]).Append('\n');
                    recHeld[k] = held[k];
                }
            if (f - lastWrite >= 600) { lastWrite = f; Write(false); }
        }

        static void Finish(string why)
        {
            int f = ScriptFrame();
            for (int k = 0; k < NKeys; k++)
                if (recHeld[k]) { rec.Append("frame ").Append(f).Append(" up ").Append(KeyNames[k]).Append('\n'); recHeld[k] = false; }
            rec.Append("# ").Append(why).Append('\n');
            Write(true);
            pilot = false;  // one level a run
            for (int k = 0; k < NKeys; k++) held[k] = prev[k] = false;
            Debug.Log("MRB_ROUTE pilot done frame=" + f + " (" + why + ")");
        }

        static void Write(bool final)
        {
            try
            {
                Directory.CreateDirectory(outDir);
                File.WriteAllText(Path.Combine(outDir, "route.txt"), rec.ToString() + (final ? "" : "# (still recording)\n"));
            }
            catch (Exception e) { Debug.LogWarning("MRB_ROUTE can't write route.txt: " + e.Message); }
        }

        static bool Mine(Rewired.Player p)
        {
            return p != null && p.name == "Player1" && On() && (replay || pilot);
        }

        static int Key(string action) { return Array.IndexOf(KeyActions, action); }

        // The hooks (radical/passes/Play.cs).
        public static bool GetButton(Rewired.Player p, string action)
        {
            if (!Mine(p)) return p.GetButton(action);
            Sync();
            int k = Key(action);
            return k >= 0 && held[k];
        }

        public static bool GetButtonDown(Rewired.Player p, string action)
        {
            if (!Mine(p)) return p.GetButtonDown(action);
            Sync();
            int k = Key(action);
            return k >= 0 && held[k] && !prev[k];
        }

        public static bool GetButtonUp(Rewired.Player p, string action)
        {
            if (!Mine(p)) return p.GetButtonUp(action);
            Sync();
            int k = Key(action);
            return k >= 0 && !held[k] && prev[k];
        }

        public static bool GetNegativeButtonDown(Rewired.Player p, string action)
        {
            if (!Mine(p)) return p.GetNegativeButtonDown(action);
            Sync();
            return false;
        }

        public static float GetAxis(Rewired.Player p, string action)
        {
            if (!Mine(p)) return p.GetAxis(action);
            Sync();
            return 0f;
        }

        public static float GetAxisRaw(Rewired.Player p, string action)
        {
            if (!Mine(p)) return p.GetAxisRaw(action);
            Sync();
            return 0f;
        }

        // From MrbPlayRunner.Update: the pilot's frame even when nothing reads the buttons, and the boss log.
        static int noCtl, sleepNear, bossSeen;

        // The boss's first frames: its animator's state and parameters (a boss that starts in a state it never leaves).
        static void WatchBossStart()
        {
            if (bossSeen >= 6) return;
            Enemy b = null;
            foreach (var e in UnityEngine.Object.FindObjectsByType<Enemy>(FindObjectsSortMode.InstanceID))
                if (e != null && e.isActiveAndEnabled && e.IsBoss()) { b = e; break; }
            if (b == null) return;
            bossSeen++;
            var anim = b.GetComponent<Animator>();
            var sb = new StringBuilder("MRB_ROUTE bossstart frame=" + (Time.frameCount - 1) + " " + b.name + " life=" + b.GetLife());
            if (anim != null)
            {
                foreach (var clip in anim.GetCurrentAnimatorClipInfo(0)) sb.Append(" clip=").Append(clip.clip != null ? clip.clip.name : "null");
                sb.Append(" Life=").Append(anim.GetInteger("Life")).Append(" Special=").Append(anim.GetInteger("Special"))
                  .Append(" t=").Append(anim.GetCurrentAnimatorStateInfo(0).normalizedTime.ToString("F2"));
            }
            Debug.Log(sb.ToString());
        }

        internal static void Tick()
        {
            if (On()) Sync();
            if (BossLog && Time.frameCount % 60 == 0) MrbPilot.LogState("tick");
            if (BossLog) WatchBossStart();
            if (BossLog)
            {
                var p = Player1();
                noCtl = p != null && !p.controls_activated && GameLoader.ready ? noCtl + 1 : 0;
                if (noCtl == 300) { Dump("player", p); DumpNear(p); }
                var b = MrbPilot.Boss();
                bool asleep = b != null && b.ai != null && b.ai.GetState().ToString() == "ZOMBIE" && p != null && p.ground_box != null &&
                              Vector2.Distance(b.ground_box.transform.position, p.ground_box.transform.position) < 4f;
                sleepNear = asleep ? sleepNear + 1 : 0;
                if (sleepNear == 300) { Dump("boss", b); Dump("player", p); }
            }
        }

        // Every field of a character (and its animator's state), once: what holds it.
        internal static void Dump(string tag, Component c)
        {
            if (c == null) return;
            var sb = new StringBuilder("MRB_ROUTE dump " + tag + " " + c.name + " frame=" + (Time.frameCount - 1) + ":");
            var anim = c.GetComponent<Animator>();
            if (anim != null)
            {
                var st = anim.GetCurrentAnimatorStateInfo(0);
                sb.Append(" anim.hash=").Append(st.shortNameHash).Append(" anim.t=").Append(st.normalizedTime.ToString("F2"))
                  .Append(" anim.speed=").Append(anim.speed).Append(" anim.enabled=").Append(anim.enabled);
                foreach (var clip in anim.GetCurrentAnimatorClipInfo(0)) sb.Append(" clip=").Append(clip.clip != null ? clip.clip.name : "null");
                if (anim.IsInTransition(0)) sb.Append(" in_transition");
                foreach (var n in new[] { "Punched", "Grounded", "Velocity vertical", "Special", "Catched", "Bounce", "Ejected", "Life" })
                {
                    try
                    {
                        foreach (var prm in anim.parameters)
                            if (prm.name == n)
                                sb.Append(" ").Append(n.Replace(' ', '_')).Append('=').Append(
                                    prm.type == AnimatorControllerParameterType.Bool ? anim.GetBool(n).ToString() :
                                    prm.type == AnimatorControllerParameterType.Int ? anim.GetInteger(n).ToString() :
                                    prm.type == AnimatorControllerParameterType.Float ? anim.GetFloat(n).ToString("F2") : "?");
                    }
                    catch (Exception) { }
                }
            }
            var root = c.transform.parent != null ? c.transform.parent : c.transform;
            foreach (var col in root.GetComponentsInChildren<Collider2D>(true))
                sb.Append(" col:").Append(col.name).Append('/').Append(col.GetType().Name).Append(col.enabled && col.gameObject.activeInHierarchy ? "(on" : "(off")
                  .Append(col.isTrigger ? ",trig)" : ")");
            foreach (var rb in root.GetComponentsInChildren<Rigidbody2D>(true))
                sb.Append(string.Format(System.Globalization.CultureInfo.InvariantCulture, " rb:{0}({1},sim={2},v=({4:F2},{5:F2}),y={6:F2},g={7:F1})", rb.name,
                    rb.bodyType, rb.simulated, "", rb.linearVelocity.x, rb.linearVelocity.y, rb.position.y, rb.gravityScale));
            for (var t = c.GetType(); t != null && t != typeof(MonoBehaviour); t = t.BaseType)
                foreach (var f in t.GetFields(System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Public |
                                              System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.DeclaredOnly))
                {
                    object v;
                    try { v = f.GetValue(c); } catch (Exception) { continue; }
                    if (v == null) continue;
                    if (v is bool && !(bool)v) continue;
                    if ((v is int && (int)v == 0) || (v is float && (float)v == 0f)) continue;
                    if (!(v is bool || v is int || v is float || v is string || v is Enum || v is Vector2)) continue;
                    sb.Append(' ').Append(f.Name).Append('=').Append(Convert.ToString(v, System.Globalization.CultureInfo.InvariantCulture));
                }
            Debug.Log(sb.ToString());
        }

        static void DumpNear(Player p)
        {
            if (p == null || p.ground_box == null) return;
            Vector2 at = p.ground_box.transform.position;
            foreach (var e in UnityEngine.Object.FindObjectsByType<Enemy>(FindObjectsSortMode.InstanceID))
                if (e != null && e.isActiveAndEnabled && e.ground_box != null &&
                    Vector2.Distance(e.ground_box.transform.position, at) < 2.5f) Dump("near", e);
        }

        internal static void SceneEnd()
        {
            if (pilot && anchor >= 0) Finish("level over");
        }
    }

    // The pilot: fights with the buttons a player has. It only decides which keys are held; the game does the rest.
    sealed class MrbPilot
    {
        static readonly System.Globalization.CultureInfo Inv = System.Globalization.CultureInfo.InvariantCulture;
        int attackTimer, presses, idle, downFrames;
        Character target;

        internal static Enemy Boss()
        {
            Enemy best = null;
            foreach (var e in UnityEngine.Object.FindObjectsByType<Enemy>(FindObjectsSortMode.InstanceID))
                if (e != null && e.isActiveAndEnabled && e.IsBoss() && e.GetLife() > 0f && e.ground_box != null) { best = e; break; }
            return best;
        }

        static bool InView(Vector2 at, float margin)
        {
            var cam = Camera.main;
            if (cam == null) return true;
            Vector3 v = cam.WorldToViewportPoint(at);
            return v.x > -margin && v.x < 1f + margin;
        }

        // A fighter worth punching: alive, in view, and fighting (not a pig, a passive bystander or a dormant boss).
        static bool Fighting(Enemy e)
        {
            if (e == null || !e.isActiveAndEnabled || e.GetLife() <= 0f || e.ground_box == null) return false;
            if (e.ai == null) return false;
            var st = e.ai.GetState().ToString();
            return st != "NULL" && st != "PASSIVE" && st != "ZOMBIE";
        }

        static Character Nearest(Vector2 from, bool skipInvincible)
        {
            Character best = null;
            float bestD = float.MaxValue;
            foreach (var e in UnityEngine.Object.FindObjectsByType<Enemy>(FindObjectsSortMode.InstanceID))
            {
                if (!Fighting(e)) continue;
                if (skipInvincible && e.invincible) continue;
                Vector2 at = e.ground_box.transform.position;
                if (!InView(at, -0.01f)) continue;
                float d = Mathf.Abs(at.x - from.x) + 2f * Mathf.Abs(at.y - from.y);
                if (d < bestD) { bestD = d; best = e; }
            }
            return best;
        }

        // Collider bottom-center from Transform + BoxCollider2D only (avoids Collider2D.bounds, which syncs Physics2D
        // transforms mid-Update and can perturb a pilot run relative to a pure keyboard replay).
        static Vector2 ColliderBottom(Component c)
        {
            var box = c.GetComponentInChildren<BoxCollider2D>();
            if (box != null)
            {
                Vector3 lo = box.transform.TransformPoint(new Vector3(box.offset.x, box.offset.y - box.size.y * 0.5f, 0f));
                return new Vector2(lo.x, lo.y + 0.1f);
            }
            return c.transform.position;
        }

        // Something to break: a Destructible in view (a door, a closet, a boss's tank or part), the point to hit it from
        // (the bottom of its collider is its lane).
        static Destructible Breakable(Vector2 from, bool bossOnly, out Vector2 at)
        {
            Destructible best = null;
            float bestD = float.MaxValue;
            at = Vector2.zero;
            foreach (var d in UnityEngine.Object.FindObjectsByType<Destructible>(FindObjectsSortMode.InstanceID))
            {
                if (d == null || !d.isActiveAndEnabled || d.GetLife() <= 0f) continue;
                if (bossOnly != d.GetType().Name.StartsWith("Boss")) continue;
                var leg = d as BossLeg;
                if (leg != null && !leg.grounded) continue;
                Vector2 pos = ColliderBottom(d);
                if (!InView(pos, bossOnly ? 0.5f : 0f) && !(bossOnly && Mathf.Abs(pos.x - from.x) < 25f)) continue;
                float dist = Mathf.Abs(pos.x - from.x) + 0.5f * Mathf.Abs(pos.y - from.y);
                if (dist < bestD) { bestD = dist; best = d; at = pos; }
            }
            return best;
        }

        // A weapon lying free in view, and where to stand to pick it up.
        static bool FreeWeapon(Player p, Vector2 from, out Vector2 at, float minWallDist)
        {
            at = Vector2.zero;
            float bestD = float.MaxValue;
            foreach (var w in UnityEngine.Object.FindObjectsByType<Weapon>(FindObjectsSortMode.InstanceID))
            {
                if (w == null || !w.isActiveAndEnabled || w.ground_box == null || !w.IsFree(p)) continue;
                Vector2 pos = w.ground_box.transform.position;
                if (!InView(pos, 0.4f) && Mathf.Abs(pos.x - from.x) >= 20f) continue;
                if (minWallDist > 0f)
                {
                    float wd;
                    if (NearestAliveWall(pos, out wd) != null && wd < minWallDist) continue;
                }
                float d = Mathf.Abs(pos.x - from.x) + Mathf.Abs(pos.y - from.y);
                if (d < bestD) { bestD = d; at = pos; }
            }
            return bestD < float.MaxValue;
        }

        static float WallLife(BossWall w)
        {
            var f = typeof(BossWall).GetField("current_life", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public);
            if (f == null) return 0f;
            try { return (float)f.GetValue(w); } catch (Exception) { return 0f; }
        }

        static BossWall NearestAliveWall(Vector2 from, out float wallDist)
        {
            BossWall best = null;
            wallDist = float.MaxValue;
            foreach (var w in UnityEngine.Object.FindObjectsByType<BossWall>(FindObjectsSortMode.InstanceID))
            {
                if (w == null || !w.isActiveAndEnabled || WallLife(w) <= 0f) continue;
                float d = Mathf.Abs(w.transform.position.x - from.x);
                if (d < wallDist) { wallDist = d; best = w; }
            }
            return best;
        }

        static bool AnyBossWall()
        {
            foreach (var w in UnityEngine.Object.FindObjectsByType<BossWall>(FindObjectsSortMode.InstanceID))
                if (w != null && w.isActiveAndEnabled) return true;
            return false;
        }

        static bool AnyBossLeg()
        {
            foreach (var l in UnityEngine.Object.FindObjectsByType<BossLeg>(FindObjectsSortMode.InstanceID))
                if (l != null && l.isActiveAndEnabled && l.GetLife() > 0f) return true;
            return false;
        }

        static bool CheckpointTarget(Vector2 from, out Vector2 to)
        {
            to = Vector2.zero;
            var f = typeof(CameraCheckpoint).GetField("activated", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public);
            foreach (var c in UnityEngine.Object.FindObjectsByType<CameraCheckpoint>(FindObjectsSortMode.InstanceID))
            {
                if (c == null || !c.gameObject.activeInHierarchy) continue;
                bool act = false;
                if (f != null) try { act = (bool)f.GetValue(c); } catch (Exception) { }
                if (act) continue;
                Vector2 pos = c.transform.position;
                // Only steer back to a checkpoint that is behind us or vertically off our lane (e.g. 8-5 CameraCheckpoint2).
                if (pos.x < from.x + 1.0f && (pos.x < from.x - 0.5f || Mathf.Abs(pos.y - from.y) > 2.0f))
                {
                    to = new Vector2(pos.x, Mathf.Clamp(pos.y, -4.5f, -2.0f));
                    return true;
                }
            }
            return false;
        }

        Vector2 lastPos;
        int stillFrames, noProgress;
        float bestX = float.NegativeInfinity;
        int laneDir = 1, bypassDir = 1;

        internal void Decide(int t, bool[] keys)
        {
            var p = MrbRoute.Player1();
            if (p == null || p.ground_box == null) return;
            if (!p.controls_activated)
            {
                // Down or held: a player rolls away from the ground with Dash (Player.Update takes Dash in LayDown while
                // not being hit) and mashes Punch out of a hold. Stay away from closing BossWalls or Machine.
                downFrames++;
                if (downFrames > 20 && p.grounded && (t & 7) < 2)
                {
                    Vector2 dp = p.ground_box.transform.position;
                    float wd;
                    BossWall nw = NearestAliveWall(dp, out wd);
                    if (nw != null)
                    {
                        // Near a BossWall: never roll into a wall; roll toward center only if enemies are up, else stand up in place.
                        if (GameManager.enemies.Count > 0 && Mathf.Abs(dp.x) > 0.6f)
                        {
                            keys[MrbRoute.Dash] = true;
                            keys[dp.x > 0f ? MrbRoute.Left : MrbRoute.Right] = true;
                        }
                    }
                    else
                    {
                        keys[MrbRoute.Dash] = true;
                        var b0 = Boss();
                        if (b0 != null && b0.IsBoss3()) keys[MrbRoute.Right] = true;
                        else if (b0 != null && b0.IsBoss8()) keys[b0.ground_box.transform.position.x > dp.x ? MrbRoute.Right : MrbRoute.Left] = true;
                        else keys[(t & 16) != 0 ? MrbRoute.Right : MrbRoute.Left] = true;
                    }
                }
                else if (downFrames > 20 && (t & 7) == 4) keys[MrbRoute.Punch] = true;
                return;
            }
            downFrames = 0;
            Vector2 pp = p.ground_box.transform.position;
            stillFrames = (pp - lastPos).sqrMagnitude < 0.0004f ? stillFrames + 1 : 0;
            lastPos = pp;
            if (pp.x > bestX + 0.25f) { bestX = pp.x; noProgress = 0; } else noProgress++;

            Vector2 goal;
            bool solid = false;  // a thing to break: hit it from where the walk stops
            target = Nearest(pp, true);
            // BossWall (8-5 phase 1): stay clear of the closing walls; pick up dropped weapons (severed heads) and
            // throw them at the nearest wall (weapon_damage=1, npc_damage=0).
            float wallDist;
            BossWall wall = NearestAliveWall(pp, out wallDist);
            if (wall != null && wallDist < 1.15f)
            {
                keys[wall.transform.position.x > pp.x ? MrbRoute.Left : MrbRoute.Right] = true;
                attackTimer = 0;
                return;
            }
            if (wall != null)
            {
                if (p.weapon != null)
                {
                    int wdir = wall.transform.position.x > pp.x ? 1 : -1;
                    if (p.dir_x != wdir) keys[wdir > 0 ? MrbRoute.Right : MrbRoute.Left] = true;
                    else if ((t & 3) == 0) keys[MrbRoute.Grab] = true;
                    attackTimer = 0;
                    return;
                }
                Vector2 wat;
                if (FreeWeapon(p, pp, out wat, 1.0f))
                {
                    float wdx = wat.x - pp.x, wdy = wat.y - pp.y;
                    if (Mathf.Abs(wdx) > 0.35f) keys[wdx > 0 ? MrbRoute.Right : MrbRoute.Left] = true;
                    if (Mathf.Abs(wdy) > 0.2f) keys[wdy > 0 ? MrbRoute.Up : MrbRoute.Down] = true;
                    if (Mathf.Abs(wdx) <= 0.45f && Mathf.Abs(wdy) <= 0.25f && (t & 3) == 0) keys[MrbRoute.Grab] = true;
                    attackTimer = 0;
                    return;
                }
            }
            // Boss3 (3-4): Player's own co-op AI uses LaunchFocus() facing left against Boss3 (ejection_focus_force=14,8).
            // Stand on his right and charge Focus punches (hold Punch for ~0.4s) to blast him straight left into the Machine.
            var boss = Boss();
            if (boss != null && boss.IsBoss3() && Fighting(boss) && InView(boss.ground_box.transform.position, 0.25f))
            {
                Vector2 bp = boss.ground_box.transform.position;
                if (boss.invincible)
                {
                    Vector2 ahead = new Vector2(bp.x + 4.2f, -13.5f);
                    if (Mathf.Abs(ahead.x - pp.x) > 0.3f) keys[ahead.x > pp.x ? MrbRoute.Right : MrbRoute.Left] = true;
                    if (Mathf.Abs(ahead.y - pp.y) > 0.15f) keys[ahead.y > pp.y ? MrbRoute.Up : MrbRoute.Down] = true;
                    attackTimer = 0;
                    return;
                }
                target = boss;
            }
            // BossFather (8-4) on his ladder: a short window before he escapes up the helicopter ladder, so shadow him
            // closely in a lower lane (avoiding minions at y=-2.2) and jump-kick him immediately whenever special == 4 or 5.
            if (boss != null && boss.IsBoss8())
            {
                Vector2 bp = boss.ground_box.transform.position;
                if ((boss.special == 4 || boss.special == 5) && !boss.invincible) target = boss;
                else
                {
                    // Shadow BossFather at y=-3.8 (clear of the ground brawl at y=-2.2) so we aren't knocked down when
                    // the ladder drops; fight a minion only if right on top of us.
                    bool closeMinion = target != null && target != boss && Vector2.Distance(target.ground_box.transform.position, pp) < 1.6f;
                    if (!closeMinion)
                    {
                        if (Mathf.Abs(bp.x - pp.x) > 1.2f) keys[bp.x > pp.x ? MrbRoute.Right : MrbRoute.Left] = true;
                        if (Mathf.Abs(-3.8f - pp.y) > 0.25f) keys[pp.y < -3.8f ? MrbRoute.Up : MrbRoute.Down] = true;
                        attackTimer = 0;
                        return;
                    }
                }
            }
            // Nobody else to fight: the boss, even asleep (walking up to it, or a hit, can wake it), unless invincible.
            if (target == null && boss != null && !boss.invincible) target = boss;
            Destructible thing = null;
            if (target != null) goal = target.ground_box.transform.position;
            else if ((thing = Breakable(pp, true, out goal)) != null)
            {
                solid = true;
                // A boss only weapons hurt (6-3's tank): pick one up first, from the ground, with Grab.
                if (thing.damaged_by_weapon_only && p.weapon == null)
                {
                    Vector2 wat;
                    if (FreeWeapon(p, pp, out wat, 0f))
                    {
                        float wdx = wat.x - pp.x, wdy = wat.y - pp.y;
                        if (Mathf.Abs(wdx) > 0.35f) keys[wdx > 0 ? MrbRoute.Right : MrbRoute.Left] = true;
                        if (Mathf.Abs(wdy) > 0.2f) keys[wdy > 0 ? MrbRoute.Up : MrbRoute.Down] = true;
                        if (Mathf.Abs(wdx) <= 0.45f && Mathf.Abs(wdy) <= 0.25f && (t & 7) == 0) keys[MrbRoute.Grab] = true;
                        attackTimer = 0;
                        return;
                    }
                }
            }
            else if (wall != null)
            {
                // Waiting for waiters in 8-5 phase 1: hover near center (x=0).
                if (Mathf.Abs(pp.x) > 0.8f) keys[pp.x > 0f ? MrbRoute.Left : MrbRoute.Right] = true;
                attackTimer = 0;
                return;
            }
            else if (AnyBossWall())
            {
                // Walls dying/retracting in 8-5 phase 1: move to (0, -3) inside CameraCheckpoint2's trigger box (y=-5..+5).
                if (Mathf.Abs(pp.x) > 0.5f) keys[pp.x > 0f ? MrbRoute.Left : MrbRoute.Right] = true;
                if (Mathf.Abs(pp.y - (-3.0f)) > 0.3f) keys[pp.y < -3.0f ? MrbRoute.Up : MrbRoute.Down] = true;
                attackTimer = 0;
                return;
            }
            else if (boss != null && boss.invincible)
            {
                // Waiting out an invulnerable boss (e.g. BossNekro force field): hold ground near center.
                if (Mathf.Abs(pp.x) > 1.5f) keys[pp.x > 0f ? MrbRoute.Left : MrbRoute.Right] = true;
                attackTimer = 0;
                return;
            }
            else if (AnyBossLeg())
            {
                // 8-5 phase 2: legs are raised between smashes; stay near center until one grounds.
                if (Mathf.Abs(pp.x) > 1.5f) keys[pp.x > 0f ? MrbRoute.Left : MrbRoute.Right] = true;
                attackTimer = 0;
                return;
            }
            else if (noProgress > 90 && (thing = Breakable(pp, false, out goal)) != null) solid = true;
            else
            {
                // Nobody to fight and nothing in the way: if an unactivated CameraCheckpoint is behind us or in another
                // lane (e.g. 8-5 CameraCheckpoint2 at (0,0) size 20x10 after BossWalls clear), walk into it; else right.
                Vector2 cp;
                if (CheckpointTarget(pp, out cp))
                {
                    if (Mathf.Abs(cp.x - pp.x) > 0.3f) keys[cp.x > pp.x ? MrbRoute.Right : MrbRoute.Left] = true;
                    if (Mathf.Abs(cp.y - pp.y) > 0.2f) keys[cp.y > pp.y ? MrbRoute.Up : MrbRoute.Down] = true;
                    return;
                }
                keys[MrbRoute.Right] = true;
                if (noProgress > 90) keys[laneDir > 0 ? MrbRoute.Up : MrbRoute.Down] = true;
                if (noProgress > 90 && stillFrames > 20) laneDir = -laneDir;
                if (++idle == 600 && MrbRoute.BossLog)
                {
                    Debug.Log("MRB_ROUTE idle 600 frames: checkpoints and breakables");
                    MrbPlayRunner.LogCheckpoints();
                    foreach (var d in UnityEngine.Object.FindObjectsByType<Destructible>(FindObjectsSortMode.InstanceID))
                        if (d != null && d.isActiveAndEnabled && d.GetLife() > 0f && InView(d.transform.position, 0.2f))
                            Debug.Log(string.Format(Inv, "MRB_ROUTE   breakable {0} ({1}) at ({2:F2},{3:F2}) life={4:F1}", d.name, d.GetType().Name,
                                                    d.transform.position.x, d.transform.position.y, d.GetLife()));
                }
                return;
            }
            idle = 0;
            // The bosses with a trick (their code): Boss3 (3-4) is only hurt by the Machine behind him, so stand on his
            // other side and knock him into it; Boss7 (7-3) wears a helmet in front, so hit him from behind; BossFather
            // (8-4) on his ladder is only hurt by an airborne attack; BossWall (8-5) takes damage from ejected enemies.
            int prefer = 0;
            bool air = false;
            var be = target as Enemy;
            if (be != null && be.IsBoss3()) prefer = 1;
            else if (be != null && (be.IsBoss7() || be.IsCRS())) prefer = -be.dir_x;  // the riot police's shield too
            else if (be != null && be.IsBoss8() && (be.special == 4 || be.special == 5)) air = true;
            kicks = false;
            focus = be != null && be.IsBoss3();  // Focus punch (hold K 0.35 s) blasts Boss3 left into the Machine
            // A boss that takes no damage for 20 s of fighting: what it is doing (once, with -mrb-boss-log).
            if (be != null && be.IsBoss() && MrbRoute.BossLog)
            {
                if (be != watched || be.GetLife() != watchedLife) { watched = be; watchedLife = be.GetLife(); watchedFrames = 0; }
                else if (++watchedFrames == 1200) { MrbRoute.Dump("unhurt boss", be); MrbRoute.Dump("player", p); }
            }
            Fight(p, pp, goal, solid, prefer, air, keys);
        }

        bool kicks, focus;
        Enemy watched;
        float watchedLife;
        int watchedFrames;

        // Walk up to the goal's lane, beside it, face it and attack: a punch every 8 frames, a kick as every fifth
        // press. A solid goal (something to break) is hit from wherever the walk to it stops.
        int jumpTimer;

        void Fight(Player p, Vector2 pp, Vector2 tp, bool solid, int prefer, bool air, bool[] keys)
        {
            float side = prefer != 0 ? prefer : pp.x < tp.x ? -1f : 1f;
            if (jumpTimer > 0)
            {
                // In the air: the attack lands while still rising or falling.
                jumpTimer--;
                if (jumpTimer == 18 || jumpTimer == 10) keys[MrbRoute.Kick] = true;
                return;
            }
            float reachDist = focus ? 1.15f : kicks ? 1.25f : 0.9f;
            float wantX = tp.x + side * reachDist;
            float dx = wantX - pp.x, dy = tp.y - pp.y;
            bool inLane = Mathf.Abs(dy) < (focus ? 0.2f : 0.14f), inReach = Mathf.Abs(pp.x - tp.x) < (focus ? 1.65f : kicks ? 1.85f : 1.3f);
            // With a side to hit from, walking round the target first: on its far side, along another lane.
            if (prefer != 0 && (pp.x - tp.x) * prefer < 0.3f && !solid)
            {
                if (focus && tp.y > -13.5f) bypassDir = -1;
                else if (focus && tp.y < -15.0f) bypassDir = 1;
                else if (stillFrames > 15) bypassDir = -bypassDir;
                float lane = tp.y + bypassDir * 1.2f;
                keys[pp.y < lane ? MrbRoute.Up : MrbRoute.Down] = Mathf.Abs(pp.y - lane) > 0.1f;
                keys[prefer > 0 ? MrbRoute.Right : MrbRoute.Left] = true;
                attackTimer = 0;
                return;
            }
            if ((inLane && inReach) || (solid && stillFrames > 30 && Mathf.Abs(pp.x - tp.x) < 2.5f))
            {
                int face = tp.x > pp.x ? 1 : -1;
                if (air && p.grounded)
                {
                    if (p.dir_x != face) { keys[face > 0 ? MrbRoute.Right : MrbRoute.Left] = true; return; }
                    keys[MrbRoute.Jump] = true;
                    jumpTimer = 24;
                    return;
                }
                if (focus)
                {
                    if (p.dir_x != face) { keys[face > 0 ? MrbRoute.Right : MrbRoute.Left] = true; attackTimer = 0; return; }
                    if (attackTimer <= 0) attackTimer = 30;
                    if (attackTimer > 3) keys[MrbRoute.Punch] = true;
                    attackTimer--;
                    return;
                }
                if (attackTimer <= 0)
                {
                    presses++;
                    attackTimer = 8;
                }
                if (attackTimer >= 7)
                {
                    keys[presses % 5 == 0 || kicks ? MrbRoute.Kick : MrbRoute.Punch] = true;
                    if (p.dir_x != face) keys[face > 0 ? MrbRoute.Right : MrbRoute.Left] = true;
                }
                attackTimer--;
                return;
            }
            // Pre-charge Focus while stepping in on Boss3's right so the blast fires as soon as we enter reach.
            if (focus && pp.x > tp.x + 0.3f && pp.x - tp.x < 3.0f && p.dir_x == -1)
            {
                if (attackTimer <= 0) attackTimer = 30;
                if (attackTimer > 3) keys[MrbRoute.Punch] = true;
                attackTimer--;
            }
            else attackTimer = 0;
            if (Mathf.Abs(dy) > 0.06f) keys[dy > 0 ? MrbRoute.Up : MrbRoute.Down] = true;
            if (Mathf.Abs(dx) > 0.25f) keys[dx > 0 ? MrbRoute.Right : MrbRoute.Left] = true;
        }

        internal static void LogState(string why)
        {
            var p = MrbRoute.Player1();
            var sb = new StringBuilder("MRB_ROUTE ");
            sb.Append(why).Append(" frame=").Append(Time.frameCount - 1).Append(" scene=").Append(GameManager.current_scene);
            if (p != null && p.ground_box != null)
                sb.Append(string.Format(Inv, " p=({0:F2},{1:F2}) dir={2} life={3:F1} ctl={4} grounded={5} wpn={6} flags={7}{8}{9}{10}{11}{12}{13}{14}", p.ground_box.transform.position.x,
                                        p.ground_box.transform.position.y, p.dir_x, p.GetLife(), p.controls_activated, p.grounded, p.weapon != null ? "1" : "0",
                                        p.catched ? "c" : "", p.punched ? "p" : "", p.grab ? "g" : "", p.land ? "l" : "", p.sampled ? "s" : "",
                                        p.sample ? "S" : "", p.struck ? "t" : "", p.started ? "" : "!started"));
            var b = Boss();
            if (b != null)
                sb.Append(string.Format(Inv, " boss={0} at=({1:F2},{2:F2}) dir={3} life={4:F1} inv={5}/{6} grounded={7} special={8}", b.transform.parent != null ? b.transform.parent.name : b.name,
                                        b.ground_box.transform.position.x, b.ground_box.transform.position.y, b.dir_x, b.GetLife(), b.invincible,
                                        b.invulnerability, b.grounded, b.special));
            var be = b as Enemy;
            if (be != null && be.ai != null) sb.Append(" ai=").Append(be.ai.GetState()).Append('/').Append(be.ai.GetAction());
            foreach (var d in UnityEngine.Object.FindObjectsByType<Destructible>(FindObjectsSortMode.InstanceID))
                if (d != null && d.isActiveAndEnabled && d.GetType().Name.StartsWith("Boss"))
                    sb.Append(string.Format(Inv, " {0}={1} at=({2:F2},{3:F2}) life={4:F1}", d.GetType().Name, d.name, d.transform.position.x,
                                            d.transform.position.y, d.GetLife()));
            foreach (var w in UnityEngine.Object.FindObjectsByType<BossWall>(FindObjectsSortMode.InstanceID))
                if (w != null && w.isActiveAndEnabled)
                    sb.Append(string.Format(Inv, " wall={0} x={1:F2} life={2:F1}", w.name, w.transform.position.x, WallLife(w)));
            if (p != null)
            {
                int fw = 0;
                foreach (var wp in UnityEngine.Object.FindObjectsByType<Weapon>(FindObjectsSortMode.InstanceID))
                    if (wp != null && wp.isActiveAndEnabled && wp.ground_box != null && wp.IsFree(p)) fw++;
                if (fw > 0) sb.Append(" freeWpn=").Append(fw);
            }
            foreach (var m in UnityEngine.Object.FindObjectsByType<Machine>(FindObjectsSortMode.InstanceID))
                sb.Append(string.Format(Inv, " machine=({0:F2}) waiting={1}", m.transform.position.x, m.waiting));
            sb.Append(" enemies=").Append(GameManager.enemies.Count).Append(" boss_death=").Append(GameManager.boss_death)
              .Append(" cam_locked=").Append(CameraFollowing.locked);
            var cam = Camera.main;
            if (cam != null) sb.Append(string.Format(Inv, " cam=({0:F2},{1:F2})", cam.transform.position.x, cam.transform.position.y));
            foreach (var e in UnityEngine.Object.FindObjectsByType<Enemy>(FindObjectsSortMode.InstanceID))
                if (e != null && e.isActiveAndEnabled && e != b && e.ground_box != null && e.GetLife() > 0f)
                    sb.Append(string.Format(Inv, " [{0} {1:F1},{2:F1} {3:F0} {4}]", e.transform.parent != null ? e.transform.parent.name : e.name,
                                            e.ground_box.transform.position.x, e.ground_box.transform.position.y, e.GetLife(), e.ai != null ? e.ai.GetState().ToString() : ""));
            Debug.Log(sb.ToString());
        }
    }
}
