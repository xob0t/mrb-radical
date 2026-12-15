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
//   2. Hide PC-only menu items, relink explicit Selectable.navigation, and compact row positions:
//      - Menu Main: hide LEADERBOARD (online-only Steam) and QUIT GAME; compact ACHIEVEMENTS/OPTIONS/CREDITS.
//      - Menu Options: hide FULLSCREEN, RESOLUTION, DISPLAY (stubbed CRT no-op); compact GAMMA and HINTS.
//      - PauseMenu List: hide QUIT TO DESKTOP.
//      - PauseMenu Options: hide FULLSCREEN, RESOLUTION, DISPLAY, RUMBLE (Vita has no rumble motor);
//        compact GAMMA, HINTS, FRIENDLY FIRE, SHAKE.
//      - Menu & PauseMenu CONTROLS: open controller diagram (FillMoveList) directly and return cleanly to
//        CONTROLS on Cancel/Left, bypassing PC keyboard remapping.
//      - Toolbox.ResizeScreen(): no-op when Enabled.
//   3. Native PlayStation button prompts & controller layout:
//      - Iconbank.CheckCategory forces Category.SONY; Iconbank.GetIcon translates Rewired's Xbox One template
//        element names ("A", "B", "X", "Y", "Left Shoulder", "Right Shoulder", "Start", etc.) to Iconbank's
//        Category.SONY keys ("Cross", "Circle", "Square", "Triangle", "L1", "R1", "Options", etc.).
using System;
using System.Runtime.CompilerServices;
using UnityEngine;
using UnityEngine.UI;

namespace MrbRadical
{
    public static class MrbVitaUi
    {
        static readonly bool s_Enabled = InitEnabled();
        static int s_LastMenuInstanceId;
        static int s_LastPauseInstanceId;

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

            // Options menu: hide Fullscreen, Resolution, and Display (CRT shader is a passthrough no-op on Vita).
            HideGo(menu.fullscreen);
            HideGo(menu.fullscreen_panel);
            HideGo(menu.resolution);
            HideGo(menu.resolution_panel);
            HideGo(menu.display);
            HideGo(menu.display_panel);

            // Original 9 rows span y=288..64 (step 28, midpoint 176). Compacting to 6 rows and shifting by -42 px
            // centers the 6 visible rows at y=246..106 (midpoint 176) inside the orange Options box.
            ShiftAnchoredY(menu.controls, -42f);
            ShiftAnchoredY(menu.language, -42f);
            ShiftAnchoredY(menu.language_panel, -42f);
            ShiftAnchoredY(menu.sfx, -42f);
            ShiftAnchoredY(menu.sfx_panel, -42f);
            ShiftAnchoredY(menu.music, -42f);
            ShiftAnchoredY(menu.music_panel, -42f);
            ShiftAnchoredY(menu.gamma, 14f);
            ShiftAnchoredY(menu.gamma_panel, 14f);
            ShiftAnchoredY(menu.hints, 14f);
            ShiftAnchoredY(menu.hints_panel, 14f);

            SetNavUp(menu.controls, menu.hints);
            SetNavDown(menu.music, menu.gamma);
            SetVerticalNav(menu.gamma, menu.music, menu.hints);
            SetVerticalNav(menu.hints, menu.gamma, menu.controls);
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

            // Pause options: hide Fullscreen, Resolution, Display (CRT), and Rumble (no vibration motor on Vita).
            HideGo(pm.fullscreen);
            HideGo(pm.fullscreen_panel);
            HideGo(pm.resolution);
            HideGo(pm.resolution_panel);
            HideGo(pm.display);
            HideGo(pm.display_panel);
            HideGo(pm.rumble);
            HideGo(pm.rumble_panel);

            // Original 11 pause option rows span y=580..180 (step 40). Compacting to 7 rows and centering them
            // at y=540..300 keeps balanced spacing between the OPTIONS title and BACK.
            ShiftAnchoredY(pm.controls, -40f);
            ShiftAnchoredY(pm.sfx, -40f);
            ShiftAnchoredY(pm.sfx_panel, -40f);
            ShiftAnchoredY(pm.music, -40f);
            ShiftAnchoredY(pm.music_panel, -40f);
            ShiftAnchoredY(pm.gamma, 40f);
            ShiftAnchoredY(pm.gamma_panel, 40f);
            ShiftAnchoredY(pm.hints, 40f);
            ShiftAnchoredY(pm.hints_panel, 40f);
            ShiftAnchoredY(pm.friendly_fire, 40f);
            ShiftAnchoredY(pm.friendly_fire_panel, 40f);
            ShiftAnchoredY(pm.shake, 80f);
            ShiftAnchoredY(pm.shake_panel, 80f);

            GameObject backGo = pm.text_back != null ? pm.text_back.gameObject : null;
            SetNavDown(pm.music, pm.gamma);
            SetVerticalNav(pm.gamma, pm.music, pm.hints);
            SetVerticalNav(pm.hints, pm.gamma, pm.friendly_fire);
            SetVerticalNav(pm.friendly_fire, pm.hints, pm.shake);
            SetVerticalNav(pm.shake, pm.friendly_fire, backGo);
            SetVerticalNav(backGo, pm.shake, pm.controls);
            SetNavUp(pm.controls, backGo);
        }

        static void HideKeyboardMappingChildren(GameObject controlsPanel)
        {
            if (controlsPanel == null) return;
            Transform bg = controlsPanel.transform.Find("Background");
            if (bg != null) bg.gameObject.SetActive(false);
            Transform restore = controlsPanel.transform.Find("Restore");
            if (restore != null) restore.gameObject.SetActive(false);
        }

        public static void OpenMenuControls(Menu menu)
        {
            if (menu == null) return;
            HideKeyboardMappingChildren(menu.controls_panel);
            if (Toolbox.icon_bank != null) Toolbox.icon_bank.input_category = Iconbank.Category.SONY;
            menu.FillMoveList();
        }

        public static void CloseMenuControls(Menu menu)
        {
            if (menu == null) return;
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
        }

        public static void ClosePauseControls(PauseMenu pm)
        {
            if (pm == null) return;
            if (pm.controls_panel_image != null) pm.controls_panel_image.enabled = false;
            if (pm.controls_panel != null)
            {
                CanvasGroup cg = pm.controls_panel.GetComponent<CanvasGroup>();
                if (cg != null) cg.alpha = 0f;
            }
            if (pm.event_system != null && pm.controls != null)
                pm.event_system.SetSelectedGameObject(pm.controls);
        }

        public static void FixIconCategory(Iconbank bank)
        {
            if (!s_Enabled || bank == null) return;
            bank.input_category = Iconbank.Category.SONY;
        }

        public static void TranslateIconArgs(ref string key, ref Iconbank.Category category)
        {
            if (!s_Enabled || category != Iconbank.Category.NONE) return;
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
                case "Start": key = "Options"; break;
            }
        }
    }
}
