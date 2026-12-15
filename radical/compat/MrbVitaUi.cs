// Vita-only UI tailoring, single-player controller mode, and PlayStation button prompts (C# 5; built into MrbRadical).
//
// Gated at runtime by MrbVitaUi.Enabled:
//   - Default ON on PS Vita (detected via Radical.Runtime.Target() == "vita")
//   - Default OFF on PC (so PC behaviour and regression gates stay 100% identical)
//   - Overridable via MRB_VITA_UI=0|1 for visual verification on PC at 960x544.
//
// Hooked by radical/passes/VitaUi.cs on MRB.Game:
//   1. Single-player Vita mode:
//      - Remapping.GetKeyboardAssignement returns 0 -> removes ghost "PLAYER 2 PRESS [3]" on PlayerSelection
//        and P2-P4 in-game "PRESS START" HUD join prompts (while AI bots via Triangle/AddBot still work cleanly).
//      - GameManager.nb_player_max = 1 -> ShowPlayers activates only slot 1, and removing a bot via RemovePlayer(2..4)
//        hides the slot again instead of leaving a dead Player 2 prompt.
//      - Menu.AddPlayer rejects non-bot joins for player > 1 so invisible P2-P4 cannot join via keyboard/extra pads.
//      - GameManager.CanPlayerJoin returns false so P2-P4 cannot drop in or hijack bots during gameplay.
//      - Menu/GameManager OnControllerConnected & OnControllerPreDisconnect ignore controllerId != 0.
//   2. Hide PC-only menu items, relink explicit Selectable.navigation, and compact row positions:
//      - Menu Main: hide LEADERBOARD (online-only Steam) and QUIT GAME.
//      - Menu Options: hide FULLSCREEN and RESOLUTION; repurpose DISPLAY (stubbed CRT no-op) as BACK TOUCH DEADZONE
//        (OFF, 10%..40%, default 25%, persisted via PlayerPrefs); center remaining 7 rows.
//      - PauseMenu List: hide QUIT TO DESKTOP.
//      - PauseMenu Options: hide FULLSCREEN, RESOLUTION, and RUMBLE (Vita has no rumble motor); repurpose DISPLAY
//        as BACK TOUCH DEADZONE at the bottom row; center remaining 8 rows.
//      - Menu & PauseMenu CONTROLS: open the game's shipped PlayStation move-list graphic (FillMoveList /
//        sony_controls_panel_sprites) directly with a PS Vita touch/Select legend bar at the bottom
//        (Left Touch = Heal, Right Touch = Berserk, Select = Taunt), bypassing PC keyboard remapping.
//      - Toolbox.ResizeScreen(): no-op when Enabled.
//   3. Native PlayStation button prompts & controller layout:
//      - GameManager.GetButtonName normalizes non-keyboard player > 1 lookups to player 1 so hidden/bot slot
//        InputSprites resolve cleanly via P1's Vita pad instead of missing keyboard keys.
//      - Iconbank.CheckCategory forces Category.SONY; Iconbank.GetIcon translates Rewired's Xbox One template
//        element names ("A", "B", "X", "Y", "Left Shoulder", "Right Shoulder", etc.) to Iconbank's Category.SONY
//        keys ("Cross", "Circle", "Square", "Triangle", "L1", "R1", etc.), while routing "Start"/"Menu"/"Options"
//        to Category.XBOX / "Start" (Start.png) instead of PS4's Options pill sprite (Options.png).
//      - Language.GetData remaps "PRESS_OPTIONS" to "PRESS_START" so the loading screen prompt uses the PS Vita
//        START button across all languages instead of PS4's OPTIONS label.
using System;
using System.Runtime.CompilerServices;
using Rewired;
using UnityEngine;
using UnityEngine.UI;

namespace MrbRadical
{
    public static class MrbVitaUi
    {
        static readonly bool s_Enabled = InitEnabled();
        static int s_LastMenuInstanceId;
        static int s_LastPauseInstanceId;
        static int s_LastDeadzoneStepFrame = -1;
        static bool s_AllowBotJoin;

        static bool InitEnabled()
        {
            bool isVita = false;
            try
            {
                isVita = string.Equals(Radical.Runtime.Target(), "vita", StringComparison.OrdinalIgnoreCase);
            }
            catch (Exception)
            {
                isVita = false;
            }
            return ReadBoolEnv("MRB_VITA_UI", isVita);
        }

        static bool ReadBoolEnv(string name, bool fallback)
        {
            try
            {
                string v = Environment.GetEnvironmentVariable(name);
                if (string.IsNullOrEmpty(v)) return fallback;
                if (v == "1" || string.Equals(v, "true", StringComparison.OrdinalIgnoreCase)) return true;
                if (v == "0" || string.Equals(v, "false", StringComparison.OrdinalIgnoreCase)) return false;
            }
            catch (Exception)
            {
            }
            return fallback;
        }

        public static bool Enabled
        {
            [MethodImpl(MethodImplOptions.AggressiveInlining)]
            get { return s_Enabled; }
        }

        public static void ApplyGameManager()
        {
            if (!s_Enabled) return;
            GameManager.nb_player_max = 1;
        }

        // Armed immediately before Menu.AddBot() invokes Menu.AddPlayer(current_bot) and consumed on entry
        // to Menu.AddPlayer(), so human joins for slots 2..4 (e.g. keyboard/extra pad) are always rejected
        // even after a previous bot was added and removed (Menu.RemovePlayer does not delete Bot PlayerPrefs).
        public static void AllowNextBotJoin()
        {
            s_AllowBotJoin = true;
        }

        public static bool ShouldRejectHumanJoin(int player)
        {
            bool allowBot = s_AllowBotJoin;
            s_AllowBotJoin = false;
            if (!s_Enabled || player <= 1) return false;
            return !allowBot;
        }

        // In single-player Vita mode, ignore hotplug connect/disconnect callbacks for extra controllers (> 0).
        public static bool ShouldIgnoreControllerEvent(ControllerStatusChangedEventArgs args)
        {
            if (!s_Enabled) return false;
            return args != null && args.controllerId != 0;
        }

        // Resolve non-keyboard button prompts for slots 2..4 using Player 1's Vita pad so hidden/bot slot
        // InputSprites don't fall back to unmapped keyboard keys ("Keypad 3" / raw action name "Jump").
        public static void NormalizeButtonPlayer(ref int player, bool onlyKeyboard)
        {
            if (s_Enabled && !onlyKeyboard && player > 1)
                player = 1;
        }

        static void ShiftAnchoredY(GameObject go, float deltaY)
        {
            if (go == null) return;
            RectTransform rt = go.GetComponent<RectTransform>();
            if (rt == null) return;
            Vector2 p = rt.anchoredPosition;
            p.y += deltaY;
            rt.anchoredPosition = p;
        }

        static void SetVerticalNav(GameObject go, GameObject upGo, GameObject downGo)
        {
            if (go == null) return;
            Selectable sel = go.GetComponent<Selectable>();
            if (sel == null) return;
            Navigation nav = sel.navigation;
            nav.mode = Navigation.Mode.Explicit;
            nav.selectOnUp = upGo != null ? upGo.GetComponent<Selectable>() : null;
            nav.selectOnDown = downGo != null ? downGo.GetComponent<Selectable>() : null;
            sel.navigation = nav;
        }

        static void SetNavDown(GameObject go, GameObject downGo)
        {
            if (go == null) return;
            Selectable sel = go.GetComponent<Selectable>();
            if (sel == null) return;
            Navigation nav = sel.navigation;
            nav.mode = Navigation.Mode.Explicit;
            nav.selectOnDown = downGo != null ? downGo.GetComponent<Selectable>() : null;
            sel.navigation = nav;
        }

        static void SetNavUp(GameObject go, GameObject upGo)
        {
            if (go == null) return;
            Selectable sel = go.GetComponent<Selectable>();
            if (sel == null) return;
            Navigation nav = sel.navigation;
            nav.mode = Navigation.Mode.Explicit;
            nav.selectOnUp = upGo != null ? upGo.GetComponent<Selectable>() : null;
            sel.navigation = nav;
        }

        static void HideGo(GameObject go)
        {
            if (go != null) go.SetActive(false);
        }

        public static void ApplyMenu(Menu menu)
        {
            if (!s_Enabled || menu == null) return;
            GameManager.nb_player_max = 1;
            Toolbox.fullscreen = true;

            int id = menu.GetInstanceID();
            if (id == s_LastMenuInstanceId) return;
            s_LastMenuInstanceId = id;

            // Main menu: hide online-only Leaderboard (top) and desktop Quit Game (bottom).
            // Keeping Achievements (216), Options (175), and Credits (131) in place leaves the three remaining
            // entries vertically centered and keeps the Options box's left connector bar aligned with Options.
            GameObject achievementsGo = menu.text_achievements != null ? menu.text_achievements.gameObject : null;
            GameObject optionsGo = menu.text_options != null ? menu.text_options.gameObject : null;
            GameObject creditsGo = menu.text_credits != null ? menu.text_credits.gameObject : null;
            if (menu.text_leaderboard != null) HideGo(menu.text_leaderboard.gameObject);
            if (menu.text_quit != null) HideGo(menu.text_quit.gameObject);

            SetNavDown(menu.modes, achievementsGo);
            SetVerticalNav(achievementsGo, menu.modes, optionsGo);
            SetVerticalNav(optionsGo, achievementsGo, creditsGo);
            SetVerticalNav(creditsGo, optionsGo, null);

            // Options menu: hide Fullscreen and Resolution; repurpose Display (stubbed CRT no-op on Vita) as
            // the Rear Touch Deadzone setting (OFF, 10%..40%, default 25%).
            HideGo(menu.fullscreen);
            HideGo(menu.fullscreen_panel);
            HideGo(menu.resolution);
            HideGo(menu.resolution_panel);

            // Original 9 rows span y=288..64 (step 28, midpoint 176). Compacting to 7 rows and shifting by +/-28 px
            // centers the 7 visible rows at y=260..92 (midpoint 176) inside the orange Options box.
            ShiftAnchoredY(menu.controls, -28f);
            ShiftAnchoredY(menu.language, -28f);
            ShiftAnchoredY(menu.language_panel, -28f);
            ShiftAnchoredY(menu.sfx, -28f);
            ShiftAnchoredY(menu.sfx_panel, -28f);
            ShiftAnchoredY(menu.music, -28f);
            ShiftAnchoredY(menu.music_panel, -28f);
            ShiftAnchoredY(menu.gamma, 28f);
            ShiftAnchoredY(menu.gamma_panel, 28f);
            ShiftAnchoredY(menu.hints, 28f);
            ShiftAnchoredY(menu.hints_panel, 28f);
            ShiftAnchoredY(menu.display, 28f);
            ShiftAnchoredY(menu.display_panel, 28f);

            SetNavUp(menu.controls, menu.display);
            SetNavDown(menu.music, menu.gamma);
            SetVerticalNav(menu.gamma, menu.music, menu.hints);
            SetVerticalNav(menu.hints, menu.gamma, menu.display);
            SetVerticalNav(menu.display, menu.hints, menu.controls);

            Button displayBtn = menu.display != null ? menu.display.GetComponent<Button>() : null;
            if (displayBtn != null)
            {
                Menu capturedMenu = menu;
                displayBtn.onClick.AddListener(delegate { StepMenuBackTouchDeadzone(capturedMenu, 1); });
            }
            SyncMenuBackTouchOption(menu);
        }

        public static void ApplyPauseMenu(PauseMenu pm)
        {
            if (!s_Enabled || pm == null) return;
            GameManager.nb_player_max = 1;
            Toolbox.fullscreen = true;

            int id = pm.GetInstanceID();
            if (id == s_LastPauseInstanceId) return;
            s_LastPauseInstanceId = id;

            // Pause list: hide Quit to Desktop.
            if (pm.text_desktop != null) HideGo(pm.text_desktop.gameObject);
            if (pm.text_menu != null) SetNavDown(pm.text_menu.gameObject, null);

            // Pause options: hide Fullscreen, Resolution, and Rumble (no vibration motor on Vita);
            // repurpose Display (stubbed CRT no-op on Vita) as the Rear Touch Deadzone setting at the bottom row.
            HideGo(pm.fullscreen);
            HideGo(pm.fullscreen_panel);
            HideGo(pm.resolution);
            HideGo(pm.resolution_panel);
            HideGo(pm.rumble);
            HideGo(pm.rumble_panel);

            // Original 11 pause option rows span y=580..180 (step 40). Compacting to 8 rows at y=560..280
            // (midpoint 420) keeps balanced spacing between the OPTIONS title and BACK, with Back Touch at bottom.
            ShiftAnchoredY(pm.controls, -20f);
            ShiftAnchoredY(pm.sfx, -20f);
            ShiftAnchoredY(pm.sfx_panel, -20f);
            ShiftAnchoredY(pm.music, -20f);
            ShiftAnchoredY(pm.music_panel, -20f);
            ShiftAnchoredY(pm.gamma, 60f);
            ShiftAnchoredY(pm.gamma_panel, 60f);
            ShiftAnchoredY(pm.hints, 60f);
            ShiftAnchoredY(pm.hints_panel, 60f);
            ShiftAnchoredY(pm.friendly_fire, 60f);
            ShiftAnchoredY(pm.friendly_fire_panel, 60f);
            ShiftAnchoredY(pm.shake, 100f);
            ShiftAnchoredY(pm.shake_panel, 100f);
            ShiftAnchoredY(pm.display, 20f);
            ShiftAnchoredY(pm.display_panel, 20f);

            GameObject backGo = pm.text_back != null ? pm.text_back.gameObject : null;
            SetNavDown(pm.music, pm.gamma);
            SetVerticalNav(pm.gamma, pm.music, pm.hints);
            SetVerticalNav(pm.hints, pm.gamma, pm.friendly_fire);
            SetVerticalNav(pm.friendly_fire, pm.hints, pm.shake);
            SetVerticalNav(pm.shake, pm.friendly_fire, pm.display);
            SetVerticalNav(pm.display, pm.shake, backGo);
            SetVerticalNav(backGo, pm.display, pm.controls);
            SetNavUp(pm.controls, backGo);

            Button displayBtn = pm.display != null ? pm.display.GetComponent<Button>() : null;
            if (displayBtn != null)
            {
                PauseMenu capturedPm = pm;
                displayBtn.onClick.AddListener(delegate { StepPauseBackTouchDeadzone(capturedPm, 1); });
            }
            SyncPauseBackTouchOption(pm);
        }

        static string GetBackTouchOptionLabel()
        {
            string key = (Toolbox.language != null && Toolbox.language.current != null)
                ? Toolbox.language.current.key
                : "ENG";
            switch (key)
            {
                case "FRA": return "ZONE MORTE ARRIERE";
                case "ESP": return "ZONA MUERTA TRASERA";
                case "DEU": return "RUCK-TOUCH TOTZONE";
                case "POL": return "MARTWA STREFA TYL";
                case "POR": return "ZONA MORTA TRASEIRA";
                case "RUS": return "\u0417\u041E\u041D\u0410 \u0417\u0410\u0414\u041D\u0415\u0419 \u041F\u0410\u041D\u0415\u041B\u0418";
                default: return "BACK TOUCH DEADZONE";
            }
        }

        static string FormatBackTouchDeadzoneValue()
        {
            int pct = MrbVitaInput.BackTouchDeadzonePercent;
            if (pct < 0)
            {
                if (Toolbox.language != null)
                {
                    string off = Toolbox.language.GetData("OFF");
                    if (!string.IsNullOrEmpty(off)) return off.ToUpper();
                }
                return "OFF";
            }
            return pct + "%";
        }

        static void ApplyBackTouchRowTexts(Text labelText, GameObject panelGo)
        {
            if (labelText != null)
            {
                labelText.text = GetBackTouchOptionLabel();
            }
            if (panelGo != null)
            {
                Transform sw = panelGo.transform.Find("Switch");
                if (sw != null)
                {
                    Text valText = sw.GetComponent<Text>();
                    if (valText != null)
                        valText.text = FormatBackTouchDeadzoneValue();
                }
            }
        }

        public static void SyncMenuBackTouchOption(Menu menu)
        {
            if (!s_Enabled || menu == null) return;
            ApplyBackTouchRowTexts(menu.text_display, menu.display_panel);
        }

        public static void SyncPauseBackTouchOption(PauseMenu pm)
        {
            if (!s_Enabled || pm == null) return;
            ApplyBackTouchRowTexts(pm.text_display, pm.display_panel);
        }

        static void StepMenuBackTouchDeadzone(Menu menu, int dir)
        {
            if (!s_Enabled || menu == null) return;
            int frame = Time.frameCount;
            if (frame == s_LastDeadzoneStepFrame) return;
            s_LastDeadzoneStepFrame = frame;
            MrbVitaInput.StepBackTouchDeadzone(dir);
            menu.PlaySound(Soundbank.navigate_sound);
            SyncMenuBackTouchOption(menu);
        }

        static void StepPauseBackTouchDeadzone(PauseMenu pm, int dir)
        {
            if (!s_Enabled || pm == null) return;
            int frame = Time.frameCount;
            if (frame == s_LastDeadzoneStepFrame) return;
            s_LastDeadzoneStepFrame = frame;
            MrbVitaInput.StepBackTouchDeadzone(dir);
            pm.PlaySound(Soundbank.navigate_sound);
            SyncPauseBackTouchOption(pm);
        }

        public static bool TrySwitchMenuOption(Menu menu, GameObject go, int dir)
        {
            if (!s_Enabled || menu == null || go != menu.display) return false;
            StepMenuBackTouchDeadzone(menu, dir);
            return true;
        }

        public static bool TrySwitchPauseOption(PauseMenu pm, GameObject go, int dir)
        {
            if (!s_Enabled || pm == null || go != pm.display) return false;
            StepPauseBackTouchDeadzone(pm, dir);
            return true;
        }

        static void HideKeyboardMappingChildren(GameObject controlsPanel)
        {
            if (controlsPanel == null) return;
            Transform bg = controlsPanel.transform.Find("Background");
            if (bg != null) bg.gameObject.SetActive(false);
            Transform restore = controlsPanel.transform.Find("Restore");
            if (restore != null) restore.gameObject.SetActive(false);
        }

        static void SetVitaControlsBanner(Image controlsPanelImage, Text fontSource, bool visible)
        {
            if (controlsPanelImage == null) return;
            const string BannerName = "VitaControlsBanner";
            Transform existing = controlsPanelImage.transform.Find(BannerName);
            if (!visible)
            {
                if (existing != null) existing.gameObject.SetActive(false);
                return;
            }
            if (existing != null)
            {
                existing.gameObject.SetActive(true);
                return;
            }
            Font font = fontSource != null ? fontSource.font : null;
            if (font == null)
            {
                Canvas canvas = controlsPanelImage.GetComponentInParent<Canvas>();
                if (canvas != null)
                {
                    Text anyText = canvas.GetComponentInChildren<Text>(true);
                    if (anyText != null) font = anyText.font;
                }
            }
            GameObject bar = new GameObject(BannerName, typeof(RectTransform), typeof(CanvasRenderer), typeof(Image));
            bar.transform.SetParent(controlsPanelImage.transform, false);
            RectTransform barRt = bar.GetComponent<RectTransform>();
            barRt.anchorMin = new Vector2(0f, 0f);
            barRt.anchorMax = new Vector2(1f, 0f);
            barRt.pivot = new Vector2(0.5f, 0f);
            barRt.anchoredPosition = new Vector2(0f, 6f);
            barRt.sizeDelta = new Vector2(0f, 44f);
            Image bg = bar.GetComponent<Image>();
            bg.color = new Color(0f, 0f, 0f, 0.85f);
            bg.raycastTarget = false;

            GameObject labelGo = new GameObject("Label", typeof(RectTransform), typeof(CanvasRenderer), typeof(Text));
            labelGo.transform.SetParent(bar.transform, false);
            RectTransform labelRt = labelGo.GetComponent<RectTransform>();
            labelRt.anchorMin = Vector2.zero;
            labelRt.anchorMax = Vector2.one;
            labelRt.offsetMin = new Vector2(12f, 0f);
            labelRt.offsetMax = new Vector2(-12f, 0f);
            Text label = labelGo.GetComponent<Text>();
            if (font != null) label.font = font;
            label.text = "PS VITA:  LEFT TOUCH = HEAL  /  RIGHT TOUCH = BERSERK  /  SELECT = TAUNT";
            label.fontSize = 22;
            label.alignment = TextAnchor.MiddleCenter;
            label.color = new Color(1f, 0.92f, 0.25f, 1f);
            label.horizontalOverflow = HorizontalWrapMode.Overflow;
            label.verticalOverflow = VerticalWrapMode.Overflow;
            label.raycastTarget = false;
        }

        public static void OpenMenuControls(Menu menu)
        {
            if (menu == null) return;
            HideKeyboardMappingChildren(menu.controls_panel);
            if (Toolbox.icon_bank != null) Toolbox.icon_bank.input_category = Iconbank.Category.SONY;
            menu.FillMoveList();
            SetVitaControlsBanner(menu.controls_panel_image, menu.text_options, true);
        }

        public static void CloseMenuControls(Menu menu)
        {
            if (menu == null) return;
            SetVitaControlsBanner(menu.controls_panel_image, null, false);
            if (menu.controls_panel_image != null) menu.controls_panel_image.enabled = false;
            if (menu.controls_panel != null)
            {
                CanvasGroup cg = menu.controls_panel.GetComponent<CanvasGroup>();
                if (cg != null) cg.alpha = 0f;
            }
            if (menu.event_system != null && menu.controls != null)
                menu.event_system.SetSelectedGameObject(menu.controls);
        }

        public static void OpenPauseControls(PauseMenu pm)
        {
            if (pm == null) return;
            HideKeyboardMappingChildren(pm.controls_panel);
            if (Toolbox.icon_bank != null) Toolbox.icon_bank.input_category = Iconbank.Category.SONY;
            pm.FillMoveList();
            SetVitaControlsBanner(pm.controls_panel_image, pm.text_back, true);
        }

        public static void ClosePauseControls(PauseMenu pm)
        {
            if (pm == null) return;
            SetVitaControlsBanner(pm.controls_panel_image, null, false);
            if (pm.controls_panel_image != null) pm.controls_panel_image.enabled = false;
            if (pm.controls_panel != null)
            {
                CanvasGroup cg = pm.controls_panel.GetComponent<CanvasGroup>();
                if (cg != null) cg.alpha = 0f;
            }
            if (pm.event_system != null && pm.controls != null)
                pm.event_system.SetSelectedGameObject(pm.controls);
        }

        public static void TranslateLanguageKey(ref string key)
        {
            if (s_Enabled && string.Equals(key, "PRESS_OPTIONS", StringComparison.Ordinal))
                key = "PRESS_START";
        }

        public static void FixIconCategory(Iconbank bank)
        {
            if (!s_Enabled || bank == null) return;
            bank.input_category = Iconbank.Category.SONY;
        }

        public static void TranslateIconArgs(ref string key, ref Iconbank.Category category)
        {
            if (!s_Enabled) return;
            if (category == Iconbank.Category.SONY)
            {
                if (key == "Options" || key == "Start" || key == "Menu")
                {
                    key = "Start";
                    category = Iconbank.Category.XBOX;
                }
                return;
            }
            if (category != Iconbank.Category.NONE) return;
            category = Iconbank.Category.SONY;
            if (key == null) return;
            switch (key)
            {
                case "A": key = "Cross"; break;
                case "B": key = "Circle"; break;
                case "X": key = "Square"; break;
                case "Y": key = "Triangle"; break;
                case "Left Shoulder": key = "L1"; break;
                case "Right Shoulder": key = "R1"; break;
                case "Left Trigger":
                case "Left Trigger +": key = "L2 +"; break;
                case "Right Trigger":
                case "Right Trigger +": key = "R2 +"; break;
                case "Start":
                case "Menu":
                case "Options":
                    key = "Start";
                    category = Iconbank.Category.XBOX;
                    break;
                case "View": key = "Right Stick Button"; break;
            }
        }
    }
}
