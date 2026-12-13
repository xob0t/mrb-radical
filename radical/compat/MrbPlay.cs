// MrbPlay: plays Mother Russia Bleeds unattended in Radical, to check that every level can be played to its end
// (C# 5; built by Radical's pipeline into the MrbRadical assembly).
//
// It does nothing unless the command line has -mrb-play. radical/passes/Play.cs adds four hooks to the game's code,
// each one static call that returns at once without the flag:
//   - Toolbox.Awake starts with MrbPlay.Boot(), which makes the driver (a DontDestroyOnLoad object);
//   - GameManager.IsStartPressed and IsNextPressed start with `if (MrbPlay.StartPressed()) return true;` (and Next):
//     the presses a player makes on the loading screen's PRESS START, in the dialogs and on the score screens;
//   - Player.FollowPlayer starts with `if (MrbPlay.Lead(this)) return;`: the game's own co-op bot, with no enemy to
//     fight, follows the first human player; alone, it would follow itself and stand still. Lead walks it on instead.
//
//   -mrb-play                     turn it on
//   -mrb-story <scene>            from the menu, start story mode at this scene (or "Survival <n>" in survival mode),
//                                 as the menu's level select does
//   -mrb-char <1-4>               player 1's character (1 Sergei, 2 Ivan, 3 Natasha, 4 Boris; default 1)
//   -mrb-difficulty <1-3>         the difficulty (default 2)
//   -mrb-god                      the game's own Cheats.invincible: hits take no life (falls and scripted deaths still
//                                 kill, and the level restarts at its checkpoint, as in the game)
//   -mrb-bot                      player 1 is the game's co-op bot (PlayerPrefs Bot1, read at the spawn), led on by Lead
//   -mrb-skip                     also press Start every 0.35 s outside the menu while no one plays: skips cinematics
//                                 and camera travellings (the loading screen's PRESS START is pressed either way)
//   -mrb-level-time <s>           a level still running s seconds of game time after its first start (restarts
//                                 included) is ended as the game's debug key N ends it: EndLevel, then its next level
//                                 (once the players have this level's UI: PlayersReadyToEnd)
//   -mrb-until <scene>            quit once this scene is loaded (default: Menu, after the first level)
//   -mrb-play-shots <s>           a screenshot every s seconds of each level, and one as it ends
//   -mrb-no-press                 press nothing (no Start on the loading screens, dialogs and score screens, no Next):
//                                 an input script does it all, as a player would
//   -mrb-input-log                log Rewired player 1's controllers once a second while they change, and each change of
//                                 its actions (Start, Punch, Jump, Horizontal, ...): what a keyboard or pad reaches
//   -mrb-seed <n>                 UnityEngine.Random seeded with n at every scene change (a gate route's determinism)
//   -mrb-play-out <dir>           where play.json and the shots go (default: mrb-play in the working directory)
//   -mrb-boss-assist              an enemy that outlives its assist (a boss whose own code refuses damage outside its
//                                 windows) is offered the same damage again every second of game time until it dies;
//                                 the boss's code still decides which hit counts, so its phases and ending run as in play
//   -mrb-dump-every <s>           every s seconds of a level, log every Enemy (life, AI type and state, Animator state,
//                                 whether GameManager counts it) and the players: what a stall that isn't "stuck" is
//   -mrb-fps <n>                  Time.captureFramerate = n: game time advances 1/n s a frame whatever the real time,
//                                 for Unity's player (radical/unity_play.py); Radical runs take RADICAL_FIXED_DT instead
//
// Log lines: "MRB_PLAY ...". play.json: per level, how it ended (natural: the game ended it; forced: -mrb-level-time;
// open: still running at the end), its game time, restarts, the bot's furthest x, and the exceptions and errors logged.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace MrbRadical
{
    public static class MrbPlay
    {
        static bool checkedArgs, on;
        internal static bool God, Bot, Skip, InputLog, BossAssist, NoPress;
        internal static string Story, Until = "Menu", Out;
        internal static int Character = 1, Difficulty = 2, Seed = -1;
        internal static float LevelTime, ShotEvery, DumpEvery;
        internal static int Fps;
        internal static MrbPlayRunner Runner;

        static string[] args;

        internal static string Arg(string name, string fallback)
        {
            int i = Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : fallback;
        }

        internal static bool Has(string name) { return Array.IndexOf(args, name) >= 0; }

        static float Float(string name, float fallback)
        {
            float v;
            return float.TryParse(Arg(name, ""), System.Globalization.NumberStyles.Float,
                                  System.Globalization.CultureInfo.InvariantCulture, out v) ? v : fallback;
        }

        static bool On()
        {
            if (checkedArgs) return on;
            checkedArgs = true;
            try { args = Environment.GetCommandLineArgs(); }
            catch (Exception) { args = new string[0]; }
            on = Has("-mrb-play");
            if (!on) return false;
            God = Has("-mrb-god");
            Bot = Has("-mrb-bot");
            Skip = Has("-mrb-skip");
            InputLog = Has("-mrb-input-log");
            BossAssist = Has("-mrb-boss-assist");
            NoPress = Has("-mrb-no-press");
            Story = Arg("-mrb-story", null);
            Until = Arg("-mrb-until", "Menu");
            Character = (int)Float("-mrb-char", 1);
            Difficulty = (int)Float("-mrb-difficulty", 2);
            Seed = (int)Float("-mrb-seed", -1);
            LevelTime = Float("-mrb-level-time", 0);
            ShotEvery = Float("-mrb-play-shots", 0);
            DumpEvery = Float("-mrb-dump-every", 0);
            Fps = (int)Float("-mrb-fps", 0);
            Out = Path.GetFullPath(Arg("-mrb-play-out", Path.Combine(Directory.GetCurrentDirectory(), "mrb-play")));
            return true;
        }

        // Hook: the start of Toolbox.Awake.
        public static void Boot()
        {
            if (!On() || Runner != null) return;
            if (Fps > 0) Time.captureFramerate = Fps;
            var go = new GameObject("MrbPlay");
            UnityEngine.Object.DontDestroyOnLoad(go);
            Runner = go.AddComponent<MrbPlayRunner>();
        }

        // Hook: the start of GameManager.IsStartPressed. True for one frame of each pulse, so every caller in that
        // frame sees the press, as with Rewired's GetButtonDown.
        public static bool StartPressed()
        {
            if (!on || Runner == null) return false;
            return Runner.StartPressed();
        }

        // Hook: the start of GameManager.IsNextPressed (Jump or Punch: a dialog's next line, the score screens).
        public static bool NextPressed()
        {
            if (!on || Runner == null) return false;
            return Runner.NextPressed();
        }

        // Hook: the start of Player.FollowPlayer. True when the driver moved the bot itself.
        public static bool Lead(Player p)
        {
            if (!on || !Bot || Runner == null || p == null) return false;
            return Runner.Lead(p);
        }
    }

    sealed class LevelRun
    {
        public string Scene;
        public int Index, StartFrame = -1, EndFrame = -1, Restarts, Exceptions, Errors, Shots, Assists;
        public float Time, MaxX = float.NegativeInfinity;
        public string End = "open";
        public List<string> Messages = new List<string>();
    }

    public sealed class MrbPlayRunner : MonoBehaviour
    {
        readonly List<LevelRun> runs = new List<LevelRun>();
        LevelRun cur;
        string lastScene = "";
        GameManager lastManager;
        bool launched, forced, quitting;
        int menuFrames, frame;
        float nextShot;

        // Lead state: the furthest x reached, and when.
        float bestX = float.NegativeInfinity, bestAt;
        int tries;  // how many times in a row the bot got stuck at one place
        bool roam;
        float nudgeUntil, laneDir = 1f;

        void Awake()
        {
            Directory.CreateDirectory(MrbPlay.Out);
            Application.logMessageReceived += OnLog;
            Application.runInBackground = true;
            // The game's spawn reads Bot<n> at every level start; the menu deletes it, the launch sets it again.
            if (MrbPlay.Bot) PlayerPrefs.SetInt("Bot1", 1);
            else PlayerPrefs.DeleteKey("Bot1");
            if (MrbPlay.InputLog)
                foreach (var n in new[] { "UnityEngine.GameObject, UnityEngine", "UnityEngine.GameObject, UnityEngine.CoreModule",
                                          "UnityEngine.GameObject", "UnityEngine.Object, UnityEngine" })
                {
                    Type t = null;
                    try { t = Type.GetType(n, false); } catch (Exception e) { Debug.Log("MRB_PLAY input Type.GetType(" + n + ") threw " + e.GetType().Name); }
                    Debug.Log("MRB_PLAY input Type.GetType(" + n + ") = " + (t == null ? "null" : t.AssemblyQualifiedName));
                }
            Debug.Log("MRB_PLAY start story=" + MrbPlay.Story + " god=" + MrbPlay.God + " bot=" + MrbPlay.Bot + " skip=" +
                      MrbPlay.Skip + " level_time=" + MrbPlay.LevelTime + " until=" + MrbPlay.Until);  // no paths: a gate compares these lines
        }

        void OnLog(string message, string stack, LogType type)
        {
            if (cur == null) return;
            if (type == LogType.Exception) cur.Exceptions++;
            else if (type == LogType.Error || type == LogType.Assert) cur.Errors++;
            else return;
            var first = (stack ?? "").Split('\n')[0];
            var text = type + ": " + message + (first.Length > 0 ? " @ " + first : "");
            if (cur.Messages.Count < 12 && !cur.Messages.Contains(text)) cur.Messages.Add(text);
        }

        static bool IsLevel(string scene)
        {
            return scene.StartsWith("Level ") || scene.StartsWith("Survival ") || scene == "Tutorial";
        }

        bool InMenu() { return GameManager.current_scene == "Menu" || SceneManager.GetActiveScene().name == "Menu"; }

        // While someone plays (a player has control), Start would open the pause menu in a real game; the hook only
        // answers for GameManager.IsStartPressed, which the pause menu doesn't open from, but skips stay out of play.
        bool Playing()
        {
            var p = FirstPlayer();
            return p != null && p.controls_activated && !GameManager.scene_transition && GameLoader.ready;
        }

        internal bool StartPressed()
        {
            if (MrbPlay.NoPress || InMenu() || quitting) return false;
            if (frame % 21 != 0) return false;
            // The loading screen's PRESS START, and the score and credits screens, always; cinematics with -mrb-skip.
            if (!GameLoader.ready) return true;
            return MrbPlay.Skip && !Playing();
        }

        internal bool NextPressed()
        {
            if (MrbPlay.NoPress || InMenu() || quitting) return false;
            return frame % 18 == 9;
        }

        static Player FirstPlayer()
        {
            var ps = GameManager.GetPlayers();
            if (ps == null) return null;
            foreach (var p in ps) if (p != null) return p;
            return null;
        }

        static readonly string[] Actions = { "Start", "Punch", "Jump", "Kick", "Grab", "Sample", "Dash", "Select", "Life", "Berserk", "Up", "Down", "Left", "Right" };
        string lastButtons = "", lastControllers = "", lastSelected = "";

        void LogInput()
        {
            var players = GameManager.rewired_players;
            if (players == null || players.Length < 2 || players[1] == null) return;
            var rp = players[1];
            if (frame % 60 == 0)
            {
                var sb = new StringBuilder();
                foreach (var c in rp.controllers.Controllers) sb.Append(c.type).Append(':').Append(c.name).Append(' ');
                var ctl = sb.ToString();
                if (ctl != lastControllers)
                {
                    lastControllers = ctl;
                    Debug.Log("MRB_PLAY input controllers p1: " + ctl + "joysticks=" + Rewired.ReInput.controllers.joystickCount + " frame=" + frame);
                }
            }
            var es = UnityEngine.EventSystems.EventSystem.current;
            var sel = es == null ? "(no EventSystem)" : es.currentSelectedGameObject == null ? "(none)" : es.currentSelectedGameObject.name;
            if (sel != lastSelected)
            {
                lastSelected = sel;
                Debug.Log("MRB_PLAY input selected " + sel + " frame=" + frame + " scene=" + GameManager.current_scene);
            }
            var b = new StringBuilder();
            foreach (var a in Actions) if (rp.GetButton(a)) b.Append(a).Append(' ');
            float h = rp.GetAxis("Horizontal"), v = rp.GetAxis("Vertical");
            if (h != 0f || v != 0f) b.Append("axis=").Append(h.ToString("F2")).Append(',').Append(v.ToString("F2"));
            var buttons = b.ToString();
            if (buttons != lastButtons)
            {
                lastButtons = buttons;
                Debug.Log("MRB_PLAY input p1 [" + buttons + "] frame=" + frame + " scene=" + GameManager.current_scene);
            }
        }

        GameObject watch;
        Destructible watchDoor;
        int watchUntil;

        // After an assist: what became of the door and the first object it destroys, every 30 frames.
        void Watch()
        {
            if (frame > watchUntil || frame % 30 != 0 || watchDoor as object == null) return;
            bool refNull = ReferenceEquals(watch, null);
            Debug.Log(string.Format(Inv, "MRB_PLAY watch frame={0} door==null={1} door.life={2} back_ref_null={3} back==null={4} back.active={5}",
                frame, watchDoor == null, watchDoor == null ? -1f : watchDoor.GetLife(), refNull, watch == null,
                refNull || watch == null ? "-" : watch.activeSelf.ToString()));
        }

        // The first 10 s of a level: the camera's start-up (CameraFollowing.Init, retried by its WaitAndInit coroutine
        // until a player is available), every 30 frames, with -mrb-input-log.
        void CameraStartup()
        {
            if (cur == null || cur.Time > 10f || frame % 30 != 0) return;
            var cf = GameManager.camera_following;
            if (cf == null) { Debug.Log("MRB_PLAY camstart no camera_following t=" + cur.Time.ToString("F2", Inv)); return; }
            Debug.Log(string.Format(Inv, "MRB_PLAY camstart t={0:F2} frame={1} activated={2} init_coroutine={3} grounds={4} locked={5} nb_players={6} available={7} scene_time={8:F2} timeScale={9:F2}",
                cur.Time, frame, Field(cf, "activated"), Field(cf, "init_coroutine") == null ? "null" : "set",
                ((System.Collections.ICollection)Field(cf, "player_grounds")).Count, Field(cf, "camera_locked"),
                GameManager.GetNbPlayers(), GameManager.GetAvailablePlayers().Length, GameManager.scene_time, Time.timeScale));
        }

        bool saveLogged;

        // Once the game has loaded its save (Toolbox.Start reads it): where it is, and what it holds that a player
        // sees, so a run started from another run's save shows that it carried over.
        void LogSave()
        {
            if (saveLogged || frame < 30 || Toolbox.Instance == null) return;
            saveLogged = true;
            string path = MrbSaves.SavePath("Savegame.nekro");
            var unlocked = new StringBuilder();
            for (int i = 0; i <= 8; i++) if (Toolbox.IsUnlockedLevel(i)) unlocked.Append(i).Append(' ');
            // No absolute path in the line (a gate compares these lines between two run folders).
            bool sandboxed = path.Replace('\\', '/').StartsWith(Application.persistentDataPath.Replace('\\', '/'));
            Debug.Log(string.Format(Inv, "MRB_PLAY save in_persistent_data_path={0} exists={1} size={2} unlocked_levels=[{3}] music_volume={4:F2} sound_volume={5:F2}",
                sandboxed, File.Exists(path), File.Exists(path) ? new FileInfo(path).Length : 0, unlocked.ToString().Trim(),
                Toolbox.music_volume, Toolbox.sound_volume));
        }

        void Update()
        {
            frame++;
            MrbRoute.Tick();
            Watch();
            LogSave();
            if (MrbPlay.InputLog) CameraStartup();
            if (MrbPlay.InputLog) LogInput();
            // Level 0-1 (the riot) ends when Sergei is knocked out, so god mode would keep it from ending.
            if (MrbPlay.God) Cheats.invincible = GameManager.current_scene != "Level 0-1";
            string scene = GameManager.current_scene ?? "";
            string active = SceneManager.GetActiveScene().name;
            if (!launched)
            {
                if (active == "Menu") menuFrames++;
                // The menu runs a moment first, as a player's would, so what it starts in the background is there.
                if (MrbPlay.Story != null && menuFrames >= 120) Launch(MrbPlay.Story);
                else if (MrbPlay.Story == null && IsLevel(scene)) launched = true;
            }
            Track(scene);
            if (cur != null && cur.EndFrame < 0)
            {
                cur.Time += Time.deltaTime;
                var p = FirstPlayer();
                // The player object carries over from the last level; it is placed at this level's spawn once it starts.
                if (p != null && p.ground_box != null && p.controls_activated && cur.Time > 2f)
                    cur.MaxX = Mathf.Max(cur.MaxX, p.ground_box.transform.position.x);
                if (MrbPlay.BossAssist) BossAssistStep();
                if (MrbPlay.DumpEvery > 0f && cur.Time >= nextDump) { nextDump = cur.Time + MrbPlay.DumpEvery; DumpState(); }
                if (MrbPlay.DumpEvery > 0f) WatchScoreUi(p);
                if (MrbPlay.ShotEvery > 0 && cur.Time >= nextShot)
                {
                    Shot("t" + ((int)cur.Time).ToString("D4"));
                    nextShot += MrbPlay.ShotEvery;
                }
                var gm = GameManager.current_game_manager;
                if (MrbPlay.LevelTime > 0 && cur.Time >= MrbPlay.LevelTime && !forced && gm != null && !GameManager.scene_transition &&
                    !string.IsNullOrEmpty(gm.next_level) && GameLoader.ready && PlayersReadyToEnd())
                {
                    forced = true;
                    Debug.Log("MRB_PLAY force_end " + cur.Scene + " t=" + cur.Time.ToString("F1") + " frame=" + frame + " next=" + gm.next_level);
                    Shot("end");
                    PlayerPrefs.SetInt("Init", 1);
                    gm.StartCoroutine(gm.EndLevel(true));
                }
            }
        }

        void Launch(string scene)
        {
            launched = true;
            bool survival = scene.StartsWith("Survival ");
            int index = 0;
            if (survival) int.TryParse(scene.Substring(9), out index);
            else if (scene.StartsWith("Level "))
            {
                int.TryParse(scene.Substring(6, 1), out index);
                if (scene == "Level 0-1") index = 0;
            }
            Debug.Log("MRB_PLAY launch " + scene + " mode=" + (survival ? "survival" : "story") + " index=" + index + " frame=" + frame);
            GameManager.ResetVariables();
            Menu.current_mode = survival ? Menu.Mode.SURVIVAL : Menu.Mode.STORY;
            Menu.current_level_index = index;
            FadeInOut.first_start = survival || index != 1;
            Toolbox.difficulty = MrbPlay.Difficulty;
            PlayerPrefs.SetInt("Player1", MrbPlay.Character);
            if (MrbPlay.Bot) PlayerPrefs.SetInt("Bot1", 1);
            PlayerPrefs.SetInt("Init", 1);
            if (MrbPlay.Seed >= 0) UnityEngine.Random.InitState(MrbPlay.Seed);
            GameManager.LoadLevel(scene);
        }

        void Track(string scene)
        {
            var gm = GameManager.current_game_manager;
            if (scene == lastScene)
            {
                if (cur != null && gm != null && gm != lastManager && lastManager != null)
                {
                    cur.Restarts++;
                    Debug.Log("MRB_PLAY restart " + scene + " #" + cur.Restarts + " t=" + cur.Time.ToString("F1") + " frame=" + frame);
                }
                if (gm != null) lastManager = gm;
                return;
            }
            if (cur != null && cur.EndFrame < 0)
            {
                cur.EndFrame = frame;
                cur.End = forced ? "forced" : "natural";
                Debug.Log("MRB_PLAY end " + cur.Scene + " " + cur.End + " t=" + cur.Time.ToString("F1", Inv) + " restarts=" + cur.Restarts +
                          " max_x=" + cur.MaxX.ToString("F1", Inv) + " assists=" + cur.Assists + " exceptions=" + cur.Exceptions + " errors=" + cur.Errors + " next=" + scene);
            }
            forced = false;
            lastScene = scene;
            if (MrbPlay.Seed >= 0) UnityEngine.Random.InitState(MrbPlay.Seed);
            // Written at every scene change too: a run cut short by radical.exe's --frames gets no OnApplicationQuit.
            if (runs.Count > 0) Write();
            lastManager = gm;
            Debug.Log("MRB_PLAY scene " + scene + " frame=" + frame);
            if (!IsLevel(scene))
            {
                cur = null;
                if (launched && scene == MrbPlay.Until && runs.Count > 0) Quit();
                return;
            }
            if (launched && scene == MrbPlay.Until) { Quit(); return; }
            cur = new LevelRun { Scene = scene, Index = runs.Count, StartFrame = frame };
            runs.Add(cur);
            nextShot = MrbPlay.ShotEvery;
            nextDump = 0f;
            scoreUiLive = -1;
            waitLogged = false;
            bestX = float.NegativeInfinity;
            bestAt = 0f;
            tries = 0;
            nudgeUntil = 0f;
        }

        void Quit()
        {
            if (quitting) return;
            quitting = true;
            MrbRoute.SceneEnd();
            Write();
            Debug.Log("MRB_PLAY done levels=" + runs.Count + " frame=" + frame);
            Application.Quit();
        }

        void OnApplicationQuit()
        {
            if (!quitting) Write();
        }

        void Shot(string tag)
        {
            if (cur == null) return;
            var file = Path.Combine(MrbPlay.Out, string.Format("{0:D2}-{1}-{2}.png", cur.Index, cur.Scene.Replace(' ', '_'), tag));
            ScreenCapture.CaptureScreenshot(file);
            cur.Shots++;
        }

        // The bot, with nobody to fight: on to the right, drifting between the lanes. When it hasn't got further for
        // 4 s, it steps up or down the lane and punches ahead for 2 s, jumping every third try: the way on is often
        // something to break (a door, a window) that the bot's AI doesn't attack. After three tries at one place it
        // roams the middle of the screen (an arena whose fight starts only once the player walks into it).
        internal bool Lead(Player p)
        {
            if (p.controller != 1) return false;
            if (!p.controls_activated || !p.grounded) return true;
            float t = cur != null ? cur.Time : 0f;
            Vector2 pos = p.ground_box.transform.position;
            float x = pos.x;
            if (x > bestX + 0.25f) { bestX = x; bestAt = t; tries = 0; }
            if (t < nudgeUntil)
            {
                if (breaking != null) Break(p, pos, t);
                else if (roam)
                {
                    var cam = Camera.main;
                    float cx = cam != null ? cam.transform.position.x : x;
                    float dx = Mathf.Abs(cx - x) > 1f ? Mathf.Sign(cx - x) : Mathf.Sin(t * 1.3f);
                    p.Move(dx, Mathf.Sin(t * 0.9f), 1f);
                }
                else if (nudgeUntil - t > 2f) p.Move(0f, laneDir, 1f);
                else
                {
                    p.Move(0f, 0f, 1f);
                    if (frame % 20 == 0) p.LaunchPunch(p.dir_x);
                    if (tries % 3 == 2 && frame % 60 == 30) p.LaunchJump();
                }
                return true;
            }
            if (breaking != null) EndBreak();
            if (t - bestAt > 4f)
            {
                tries++;
                bestAt = t;
                if (tries >= 8 && AssistEnemy(p, pos)) { tries = 0; return true; }
                laneDir = -laneDir;
                breaking = BreakTarget(pos);
                roam = breaking == null && tries % 4 == 0;
                nudgeUntil = t + (breaking != null ? 6f : roam ? 8f : 2.8f);
                if (breaking != null)
                {
                    breakLife = breaking.GetLife();
                    breakProbe = true;
                    var objs = new StringBuilder();
                    if (breaking.destroy_objects == null) objs.Append("null array");
                    else foreach (var o in breaking.destroy_objects)
                        objs.Append(o == null ? "null" : o.name + "#" + o.GetInstanceID() + (o.activeInHierarchy ? "" : "(inactive)")).Append(' ');
                    Debug.Log("MRB_PLAY break target destroy_objects: " + objs);
                    foreach (var c in breaking.GetComponentsInChildren<Collider2D>(true))
                        Debug.Log(string.Format(Inv, "MRB_PLAY break target {0} {1} trigger={2} enabled={3} layer={4} tag={5} bounds=({6:F2},{7:F2})-({8:F2},{9:F2}) queriesHitTriggers={10}",
                            Path0(c.transform), c.GetType().Name, c.isTrigger, c.enabled && c.gameObject.activeInHierarchy,
                            LayerMask.LayerToName(c.gameObject.layer), c.tag, c.bounds.min.x, c.bounds.min.y, c.bounds.max.x, c.bounds.max.y,
                            Physics2D.queriesHitTriggers));
                }
                {
                    var ahead = Physics2D.LinecastAll(pos, pos + new Vector2(1.5f, 0f));
                    var sb = new StringBuilder();
                    foreach (var h in ahead)
                        if (h.collider != null && h.collider.transform.root != p.transform.root)
                            sb.Append(Path0(h.collider.transform)).Append('<').Append(LayerMask.LayerToName(h.collider.gameObject.layer))
                              .Append(h.collider.isTrigger ? ",trigger" : "").Append("> ");
                    Debug.Log("MRB_PLAY stuck ahead: " + sb);
                    LogCheckpoints();
                }
                Debug.Log(string.Format(Inv, "MRB_PLAY stuck {0} x={1:F1} y={2:F1} try={3}{4} camera_locked={5} enemies={6} t={7:F1}",
                    cur != null ? cur.Scene : "", x, pos.y, tries,
                    breaking != null ? " break " + Path0(breaking.transform) + " life=" + breakLife.ToString("F1", Inv) : roam ? " roam" : "",
                    CameraFollowing.locked, GameManager.enemies.Count, t));
                return true;
            }
            if (p.dir_x < 0) p.Move(1f, 0f, 1f);
            p.Move(1f, 0.35f * Mathf.Sin(t * 0.7f), 1f);
            return true;
        }

        // A field of the game's code, private ones too and those of a base class, by reflection ("?" when there's none).
        static object Field(object o, string name)
        {
            for (var t = o.GetType(); t != null; t = t.BaseType)
            {
                var f = t.GetField(name, System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic |
                                         System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.DeclaredOnly);
                if (f != null) return f.GetValue(o);
            }
            return "?";
        }

        // What the level's progression waits on: the camera checkpoints and their spawn groups, and the enemies the
        // game counts.
        internal static void LogCheckpoints()
        {
            foreach (var c in UnityEngine.Object.FindObjectsByType<CameraCheckpoint>(FindObjectsSortMode.InstanceID))
            {
                if (c == null || !c.gameObject.activeInHierarchy) continue;
                var w = Field(c, "destoyable_object") as Destructible;
                Debug.Log(string.Format(Inv, "MRB_PLAY checkpoint {0} x={1:F1} activated={2} children={3} wait_to_destroy={4} wait_death={5} last={6}",
                    c.name, c.transform.position.x, Field(c, "activated"), c.transform.childCount,
                    c.wait_to_destroy == null ? "none" : c.wait_to_destroy.name + "#" + c.wait_to_destroy.GetInstanceID() +
                        (w != null ? " life=" + w.GetLife().ToString("F1", Inv) : ""),
                    c.wait_death, c.last_checkpoint));
                foreach (Transform ch in c.transform)
                {
                    var sc = ch.GetComponent<SpawnCheckpoint>();
                    if (sc == null) { Debug.Log("MRB_PLAY   child " + ch.name + " active=" + ch.gameObject.activeSelf); continue; }
                    var spawns = Field(sc, "spawns") as System.Collections.ICollection;
                    Debug.Log(string.Format(Inv, "MRB_PLAY   spawn {0} active={1} triggered={2} activated={3} index={4}/{5} nb_enemies={6} left_for_activation={7} waiting={8}",
                        ch.name, ch.gameObject.activeSelf, Field(sc, "triggered"), Field(sc, "activated"), Field(sc, "index"),
                        spawns == null ? -1 : spawns.Count, Field(sc, "nb_enemies"), sc.nb_enemies_left_for_activation,
                        sc.waiting_spawn == null ? "none" : sc.waiting_spawn.name));
                }
            }
            var cf = GameManager.camera_following;
            if (cf != null)
            {
                var sb = new StringBuilder();
                sb.Append(string.Format(Inv, "pos=({0:F2},{1:F2}) ", cf.transform.position.x, cf.transform.position.y));
                foreach (var f in cf.GetType().GetFields(System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic |
                                                         System.Reflection.BindingFlags.Public))
                {
                    var v = f.GetValue(cf);
                    if (v is System.Collections.ICollection) v = "n=" + ((System.Collections.ICollection)v).Count;
                    if (v is UnityEngine.Object) v = ((UnityEngine.Object)v) == null ? "null" : ((UnityEngine.Object)v).name;
                    sb.Append(f.Name).Append('=').Append(v is float ? ((float)v).ToString("F2", Inv) : v is Vector2 ? ((Vector2)v).ToString("F2") : Convert.ToString(v, Inv)).Append(' ');
                }
                Debug.Log("MRB_PLAY camera " + sb);
                var cams = new StringBuilder();
                foreach (var c in UnityEngine.Object.FindObjectsByType<CameraFollowing>(FindObjectsInactive.Include, FindObjectsSortMode.InstanceID))
                    cams.Append(Path0(c.transform)).Append('#').Append(c.GetInstanceID()).Append(c == cf ? "(GameManager's)" : "")
                        .Append(" enabled=").Append(c.enabled).Append(" active=").Append(c.gameObject.activeInHierarchy)
                        .Append(" scene=").Append(c.gameObject.scene.name).Append(string.Format(Inv, " pos=({0:F1},{1:F1}); ", c.transform.position.x, c.transform.position.y));
                Debug.Log("MRB_PLAY cameras: " + cams + " Camera.main=" + (Camera.main == null ? "null" : Path0(Camera.main.transform)));
                var ps = new StringBuilder();
                var all = GameManager.GetPlayers();
                for (int i = 0; all != null && i < all.Length; i++)
                    ps.Append(i).Append(':').Append(all[i] == null ? "null" : all[i].name + (all[i].IsDead() ? "(dead)" : "")).Append(' ');
                Debug.Log("MRB_PLAY players nb_players=" + GameManager.GetNbPlayers() + " available=" + GameManager.GetAvailablePlayers().Length + " " + ps);
            }
            var es = new StringBuilder();
            foreach (var e in GameManager.enemies)
                if (e != null) es.Append(Path0(e.transform)).Append(string.Format(Inv, "@({0:F1},{1:F1})", e.transform.position.x, e.transform.position.y))
                    .Append('[').Append(AnimState(e.transform.parent != null ? e.transform.parent : e.transform)).Append("] ");
            Debug.Log("MRB_PLAY enemies: " + es);
        }

        // The current state of the first Animator under `root`, named when a clip of its controller has the state's name
        // (MRB names its states after their clips), else its hash: a boss stuck in a state with no way out shows here.
        static string AnimState(Transform root)
        {
            var a = root.GetComponentInChildren<Animator>();
            if (a == null || a.runtimeAnimatorController == null || !a.isActiveAndEnabled) return "-";
            int h = a.GetCurrentAnimatorStateInfo(0).shortNameHash;
            foreach (var c in a.runtimeAnimatorController.animationClips)
                if (c != null && Animator.StringToHash(c.name) == h) return c.name;
            return "#" + h;
        }

        // The bot can't beat some enemies (bosses with a trick, an enemy out of its reach): after eight stuck tries in
        // a row (about 35 s without getting further), the enemy alive nearest to it in view takes the game's own
        // damage for its whole life, logged as an assist, so the rest of the level is still played.
        bool AssistEnemy(Player p, Vector2 pos)
        {
            var cam = Camera.main;
            Enemy best = null;
            float bestD = float.MaxValue;
            foreach (var e in UnityEngine.Object.FindObjectsByType<Enemy>(FindObjectsSortMode.InstanceID))
            {
                if (e == null || !e.isActiveAndEnabled || e.GetLife() <= 0f || e.ground_box == null) continue;
                Vector2 at = e.ground_box.transform.position;
                if (cam != null)
                {
                    Vector3 v = cam.WorldToViewportPoint(at);
                    if (v.x < -0.2f || v.x > 1.2f) continue;
                }
                float d = Mathf.Abs(at.x - pos.x) + Mathf.Abs(at.y - pos.y);
                if (d < bestD) { bestD = d; best = e; }
            }
            if (best == null) return false;
            float life = best.GetLife();
            Debug.Log(string.Format(Inv, "MRB_PLAY assist enemy {0} life={1:F1} at ({2:F1},{3:F1}) after {4} stuck tries",
                Path0(best.transform), life, best.ground_box.transform.position.x, best.ground_box.transform.position.y, tries));
            best.Damage(life);
            if (cur != null) cur.Assists++;
            if (MrbPlay.BossAssist && best.GetLife() > 0f && persistent != best)
            {
                persistent = best;
                persistentNext = cur != null ? cur.Time + 1f : 0f;
                Debug.Log(string.Format(Inv, "MRB_PLAY boss-assist {0} life={1:F1}: damage offered every second", Path0(best.transform), best.GetLife()));
            }
            return true;
        }

        float nextDump;

        // GameManager.EndLevel saves each player's score through Player.player_score: the level's PlayerUI, which
        // Player.StartLevel finds only once the level's start animation (its opening cinematic, the camera travelling)
        // is over. Until then a player carried over from the last level still holds that level's destroyed UI, and
        // EndLevel throws in PlayerScore.ResetScore (Text.set_text on a destroyed Text) and never loads the next level:
        // in Unity's player as in Radical (4-2's opening dialog runs past 15 s), and the game's debug key N has the same
        // race. So a forced end waits for every player's UI, for at most 30 s.
        bool PlayersReadyToEnd()
        {
            if (cur.Time >= MrbPlay.LevelTime + 30f) return true;
            var ps = GameManager.GetPlayers();
            if (ps == null) return true;
            foreach (var p in ps)
                if (p != null && (Field(p, "player_score") as UnityEngine.Object) == null)
                {
                    if (!waitLogged)
                    {
                        waitLogged = true;
                        Debug.Log(string.Format(Inv, "MRB_PLAY force_end waits for the players' UI t={0:F1} frame={1} start_animation={2}",
                                                cur.Time, frame, GameManager.IsStartAnimation()));
                    }
                    return false;
                }
            return true;
        }

        bool waitLogged;
        int scoreUiLive = -1;

        // With -mrb-dump-every: when the first player's score UI (Player.player_score, the level's PlayerUI that
        // Player.StartLevel finds once the start animation is over) is alive or gone, and whether the start animation
        // still holds the player. A player carried over from the last level holds that level's destroyed UI until then.
        void WatchScoreUi(Player p)
        {
            var score = p != null ? Field(p, "player_score") as UnityEngine.Object : null;
            int live = score != null ? 1 : 0;
            if (live == scoreUiLive) return;
            scoreUiLive = live;
            Debug.Log(string.Format(Inv, "MRB_PLAY score_ui {0} t={1:F2} frame={2} start_animation={3} scene_transition={4}",
                live == 1 ? "live" : "gone", cur.Time, frame, GameManager.IsStartAnimation(), GameManager.scene_transition));
        }

        void DumpState()
        {
            var sb = new StringBuilder();
            foreach (var e in UnityEngine.Object.FindObjectsByType<Enemy>(FindObjectsSortMode.InstanceID))
            {
                if (e == null || !e.gameObject.activeInHierarchy) continue;
                Vector3 at = e.ground_box != null ? e.ground_box.transform.position : e.transform.position;
                bool counted = false;
                foreach (var g in GameManager.enemies)
                    if (g != null && g.transform.parent == e.transform.parent) { counted = true; break; }
                sb.Append(Path0(e.transform)).Append(string.Format(Inv, "@({0:F1},{1:F1}) life={2:F1} ai={3}/{4} anim={5} enabled={6} counted={7} visible={8}/{9} vtimer={10} controls={11} target={12}; ",
                    at.x, at.y, e.GetLife(), e.ai_type, e.ai != null ? e.ai.GetState().ToString() : "-", AnimState(e.transform),
                    e.enabled, counted, e.is_visible, e.sprite_renderer != null && e.sprite_renderer.isVisible, Field(e, "visible_timer"),
                    e.controls_activated, Named(Field(e, "target_script"))));
            }
            var cam = Camera.main;
            Debug.Log(string.Format(Inv, "MRB_PLAY dump t={0:F1} camera=({3:F1},{4:F1}) enemies={1}: {2}", cur.Time, GameManager.enemies.Count, sb,
                                    cam != null ? cam.transform.position.x : 0f, cam != null ? cam.transform.position.y : 0f));
            var ps = new StringBuilder();
            foreach (var p in GameManager.GetAvailablePlayers())
                if (p != null)
                    ps.Append(Path0(p.transform)).Append(string.Format(Inv, "@({0:F1},{1:F1}) controls={2} anim={3} special={4} run={5} sample={6} detected={7} targets={8} target={9} seek_weapon={10} vomiting={11}; ",
                        p.ground_box != null ? p.ground_box.transform.position.x : 0f, p.ground_box != null ? p.ground_box.transform.position.y : 0f,
                        p.controls_activated, AnimState(p.transform), p.special, p.run, p.sample, p.enemies_detected,
                        Field(p, "targets") is System.Collections.ICollection ? ((System.Collections.ICollection)Field(p, "targets")).Count.ToString() : "?",
                        Named(Field(p, "target_script")), Named(Field(p, "seek_weapon")), Named(Field(p, "target_vomiting"))));
            Debug.Log("MRB_PLAY dump players: " + ps);
            var first = FirstPlayer();
            if (first != null && first.ground_box != null)
            {
                Vector2 from = first.ground_box.transform.position;
                var sb2 = new StringBuilder();
                foreach (var h in Physics2D.LinecastAll(from, from + new Vector2(4f, 0f)))
                    if (h.collider != null && h.collider.transform.root != first.transform.root)
                        sb2.Append(Path0(h.collider.transform)).Append('<').Append(h.collider.GetType().Name).Append(',')
                           .Append(LayerMask.LayerToName(h.collider.gameObject.layer)).Append(h.collider.isTrigger ? ",trigger" : "")
                           .Append(h.collider.enabled ? "" : ",disabled")
                           .Append(string.Format(Inv, " ({0:F1},{1:F1})-({2:F1},{3:F1})> ", h.collider.bounds.min.x, h.collider.bounds.min.y,
                                                 h.collider.bounds.max.x, h.collider.bounds.max.y));
                Debug.Log("MRB_PLAY dump ahead 4: " + sb2);
            }
        }

        static string Named(object o)
        {
            var c = o as Component;
            if (c != null) return Path0(c.transform);
            return o == null ? "null" : o.ToString();
        }

        // -mrb-boss-assist: the enemy that outlived its assist, offered its life in damage once a second (Damage, the
        // game's own entry point; its override refuses it while the boss is invulnerable).
        Enemy persistent;
        float persistentNext;

        void BossAssistStep()
        {
            if (persistent == null || cur == null) { persistent = null; return; }
            float life = persistent.GetLife();
            if (life <= 0f || !persistent.isActiveAndEnabled)
            {
                Debug.Log(string.Format(Inv, "MRB_PLAY boss-assist {0} done life={1:F1} t={2:F1}", Path0(persistent.transform), life, cur.Time));
                persistent = null;
                return;
            }
            if (cur.Time < persistentNext) return;
            persistentNext = cur.Time + 1f;
            persistent.Damage(life);
            if (persistent != null && persistent.GetLife() != life)
                Debug.Log(string.Format(Inv, "MRB_PLAY boss-assist hit {0} life {1:F1} -> {2:F1} t={3:F1}", Path0(persistent.transform), life, persistent.GetLife(), cur.Time));
        }

        static readonly System.Globalization.CultureInfo Inv = System.Globalization.CultureInfo.InvariantCulture;
        Destructible breaking;
        float breakLife;
        bool breakProbe;
        Vector2 lastBreakPos;
        float lastBreakMove;
        readonly Dictionary<int, int> breakTries = new Dictionary<int, int>();

        static string Path0(Transform t)
        {
            var s = t.name;
            for (var q = t.parent; q != null; q = q.parent) s = q.name + "/" + s;
            return s;
        }

        // The nearest standing Destructible in view: a door, a window or a barricade the way on goes through, which
        // the game's bot never attacks.
        static Destructible BreakTarget(Vector2 from)
        {
            var cam = Camera.main;
            Destructible best = null;
            float bestD = float.MaxValue;
            foreach (var d in UnityEngine.Object.FindObjectsByType<Destructible>(FindObjectsSortMode.InstanceID))
            {
                if (d == null || !d.isActiveAndEnabled || d.GetLife() <= 0f) continue;
                Vector2 at = d.transform.position;
                if (cam != null)
                {
                    Vector3 v = cam.WorldToViewportPoint(at);
                    if (v.x < -0.1f || v.x > 1.1f) continue;
                }
                float dist = Mathf.Abs(at.x - from.x) + 0.5f * Mathf.Abs(at.y - from.y);
                if (dist < bestD) { bestD = dist; best = d; }
            }
            return best;
        }

        // Walk to the target's x (in punching range, on its side), toward its lane, face it and punch. Collider bounds
        // give where it can be hit: the bottom of its collider is its lane.
        void Break(Player p, Vector2 pos, float t)
        {
            if (breaking == null || breaking.GetLife() <= 0f) { nudgeUntil = t; return; }
            var col = breaking.GetComponentInChildren<Collider2D>();
            Vector2 at = col != null ? new Vector2(col.bounds.center.x, col.bounds.min.y + 0.1f) : (Vector2)breaking.transform.position;
            float side = pos.x < at.x ? -1f : 1f;
            float wantX = at.x + side * 0.5f;
            float dx = Mathf.Abs(wantX - pos.x) > 0.15f ? Mathf.Clamp((wantX - pos.x) * 2f, -1f, 1f) : 0f;
            float dy = Mathf.Abs(at.y - pos.y) > 0.1f ? Mathf.Clamp((at.y - pos.y) * 2f, -1f, 1f) : 0f;
            // The bottom of a wall's collider can be below the floor, and a solid target blocks the walk to its middle:
            // once the bot stops getting closer (0.5 s without moving), it punches from where it stands.
            if ((pos - lastBreakPos).sqrMagnitude > 0.0004f) { lastBreakPos = pos; lastBreakMove = t; }
            bool stalled = t - lastBreakMove > 0.5f;
            if (!stalled && (dx != 0f || dy != 0f)) { p.Move(dx, dy, 1f); return; }
            p.Move(0f, 0f, 1f);
            if (stalled) side = pos.x < at.x ? -1f : 1f;
            int face = side < 0 ? 1 : -1;
            if (p.dir_x != face) p.Move(face, 0f, 1f);
            if (frame % 20 == 0)
            {
                if (breakProbe)
                {
                    // What the punch's own linecast (Character.ThrowRaycast's mask) hits from here.
                    breakProbe = false;
                    int mask = (1 << LayerMask.NameToLayer("GroundHitbox")) | (1 << LayerMask.NameToLayer("Destructible")) |
                               (1 << LayerMask.NameToLayer("Collectible")) | (1 << LayerMask.NameToLayer("Interactible"));
                    var hits = Physics2D.LinecastAll(pos, pos + new Vector2(face * 1.5f, 0f), mask);
                    var sb = new StringBuilder();
                    foreach (var h in hits) sb.Append(Path0(h.collider.transform)).Append('[').Append(h.collider.tag).Append("] ");
                    Debug.Log(string.Format(Inv, "MRB_PLAY break linecast from ({0:F2},{1:F2}) dir={2}: {3} hits: {4}", pos.x, pos.y, face, hits.Length, sb));
                }
                p.LaunchPunch(face);
            }
        }

        // A target three tries haven't damaged gets the game's own TakeDamage, logged: the way on, when the bot can't
        // hit it (or a hit doesn't land: a Radical bug to look at).
        void EndBreak()
        {
            var d = breaking;
            breaking = null;
            if (d == null) return;
            float life = d.GetLife();
            int id = d.GetInstanceID();
            Debug.Log(string.Format(Inv, "MRB_PLAY break {0} life {1:F1} -> {2:F1}", Path0(d.transform), breakLife, life));
            if (life < breakLife || life <= 0f) { breakTries.Remove(id); return; }
            int n;
            breakTries.TryGetValue(id, out n);
            breakTries[id] = ++n;
            if (n >= 3)
            {
                Debug.Log("MRB_PLAY assist " + Path0(d.transform) + ": TakeDamage(" + life.ToString("F1", Inv) + ") after 3 tries without damage");
                d.TakeDamage(life, true, false);
                breakTries.Remove(id);
                if (cur != null) cur.Assists++;
                var cols = new StringBuilder();
                foreach (var c in d.GetComponentsInChildren<Collider2D>(true))
                    cols.Append(Path0(c.transform)).Append(c.enabled && c.gameObject.activeInHierarchy ? "(on) " : "(off) ");
                Debug.Log(string.Format(Inv, "MRB_PLAY assist result: life={0:F1} active={1} colliders: {2}", d.GetLife(), d.gameObject.activeInHierarchy, cols));
                watch = d.destroy_objects != null && d.destroy_objects.Length > 0 ? d.destroy_objects[0] : null;
                watchDoor = d;
                watchUntil = frame + 400;
            }
        }

        void Write()
        {
            var sb = new StringBuilder("{\n \"levels\": [\n");
            for (int i = 0; i < runs.Count; i++)
            {
                var r = runs[i];
                sb.Append("  {\"scene\": ").Append(Json(r.Scene)).Append(", \"end\": ").Append(Json(r.End))
                  .Append(", \"time_s\": ").Append(r.Time.ToString("F1", System.Globalization.CultureInfo.InvariantCulture))
                  .Append(", \"start_frame\": ").Append(r.StartFrame).Append(", \"end_frame\": ").Append(r.EndFrame)
                  .Append(", \"restarts\": ").Append(r.Restarts).Append(", \"assists\": ").Append(r.Assists)
                  .Append(", \"max_x\": ").Append(float.IsInfinity(r.MaxX) ? "null" : r.MaxX.ToString("F1", System.Globalization.CultureInfo.InvariantCulture))
                  .Append(", \"exceptions\": ").Append(r.Exceptions).Append(", \"errors\": ").Append(r.Errors)
                  .Append(", \"messages\": [");
                for (int j = 0; j < r.Messages.Count; j++) sb.Append(j > 0 ? ", " : "").Append(Json(r.Messages[j]));
                sb.Append("]}").Append(i + 1 < runs.Count ? ",\n" : "\n");
            }
            sb.Append(" ]\n}\n");
            try { File.WriteAllText(Path.Combine(MrbPlay.Out, "play.json"), sb.ToString()); }
            catch (Exception e) { Debug.LogWarning("MRB_PLAY can't write play.json: " + e.Message); }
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
