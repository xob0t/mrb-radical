// PS Vita pad recognition, Vita touch/Select controls, and Rewired input fast-path (C# 5; built into MrbRadical).
//
// Radical's Vita input backend (runtime/input/input_vita.cpp) exposes the built-in pad as joystick 1 named "PS Vita"
// with Unity's standard button/axis indices (0 Cross/A, 1 Circle/B, 2 Square/X, 3 Triangle/Y, 4 L/LB, 5 R/RB,
// 6 Select/Back, 7 Start, 8-11 D-pad; axes 0-1 left stick, 3-4 right stick, 5-6 D-pad) and the front touch panel as
// UnityEngine.Input touches (960x544, origin bottom-left). On WindowsPlayer, Rewired matches Input.GetJoystickNames()
// against its fallback_Windows hardware definitions; "PS Vita" is not in that table, so mapping "PS Vita" to
// "Controller (Xbox One For Windows)" routes physical controls through Rewired's Xbox One Gamepad template.
//
// Vita control adaptation & fast-path (hooked by radical/passes/VitaInput.cs on Rewired_Core):
//   - Gated by MrbVitaInput.Enabled: OFF on PC by default, ON on Vita by default (detected via Radical.Runtime.Target()),
//     overridable with MRB_VITA_FAST_INPUT=0|1 for A/B testing on both PC and physical Vita.
//   - Front touch left half (x < Screen.width * 0.5)  -> Xbox One Left Trigger (axis 8)  -> "Life" (Heal)
//   - Front touch right half (x >= Screen.width * 0.5) -> Xbox One Right Trigger (axis 9) -> "Berserk"
//   - Rear touch pad (deliberate Began inside safe zone, configurable edge deadzone via MRB_VITA_BACK_TOUCH_DEADZONE
//     PlayerPrefs / env) and physical Vita Select (Joystick1Button6) -> Xbox One Right Stick Button (button 9)
//     -> "Select" (Taunt).
//   - Suppresses Vita D-pad button indices 8..11 (D-pad already uses axes 5-6) so D-pad Right (button 9) cannot
//     trigger Right Stick Button (Taunt), and suppresses unbound View (button 6).
//   - Skips Rewired's 123-key keyboard poll, mouse polling/updates, and all remaining unused joystick axes/buttons.
using System;
using System.Globalization;
using System.Runtime.CompilerServices;
using UnityEngine;

namespace Radical
{
    internal static class Input
    {
        [MethodImpl(MethodImplOptions.InternalCall)]
        internal static extern bool BackTouchSupported();

        [MethodImpl(MethodImplOptions.InternalCall)]
        internal static extern int BackTouchCount();

        [MethodImpl(MethodImplOptions.InternalCall)]
        internal static extern bool GetBackTouch(int index, out int fingerId, out float x, out float y, out int phase);
    }
}

namespace MrbRadical
{
    public static class MrbVitaInput
    {
        const string VitaName = "PS Vita";
        const string RewiredXboxName = "Controller (Xbox One For Windows)";

        // Xbox One fallback_Windows (MicrosoftXboxOne.asset) 0-based Unity joystick indices:
        //   axis 8 (sourceElement 9) = Left Trigger ("Life" / Heal)
        //   axis 9 (sourceElement 10) = Right Trigger ("Berserk")
        //   button 9 (sourceButton 10) = Right Stick Button ("Select" / Taunt)
        const int XboxLeftTriggerAxis = 8;
        const int XboxRightTriggerAxis = 9;
        const int XboxViewButton = 6;
        const int XboxRightStickButton = 9;

        public const string BackTouchDeadzonePrefKey = "MRB_VITA_BACK_TOUCH_DEADZONE";
        public const int BackTouchDeadzoneOff = -1;
        public const int DefaultBackTouchDeadzonePercent = 25;
        static readonly int[] s_DeadzonePresets = new int[] { BackTouchDeadzoneOff, 10, 15, 20, 25, 30, 35, 40 };

        static readonly bool s_Enabled = InitEnabled();
        static int s_TouchFrame = -1;
        static bool s_LeftTouch;
        static bool s_RightTouch;

        static bool s_DeadzoneLoaded;
        static int s_DeadzonePercent = DefaultBackTouchDeadzonePercent;
        static bool s_BackTouchUnavailable;
        static int s_BackTouchFrame = -1;
        static uint s_ValidBackFingerMask;
        static bool s_BackTouchActive;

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
            return ReadBoolEnv("MRB_VITA_FAST_INPUT", isVita);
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

        static int NormalizeDeadzonePercent(int value)
        {
            if (value < 0 || value >= 50) return BackTouchDeadzoneOff;
            return value;
        }

        static bool TryParseDeadzoneEnv(string raw, out int percent)
        {
            percent = DefaultBackTouchDeadzonePercent;
            if (string.IsNullOrEmpty(raw)) return false;
            string s = raw.Trim();
            if (s.Length == 0) return false;
            if (string.Equals(s, "off", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(s, "disabled", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(s, "none", StringComparison.OrdinalIgnoreCase))
            {
                percent = BackTouchDeadzoneOff;
                return true;
            }
            if (s.EndsWith("%", StringComparison.Ordinal))
                s = s.Substring(0, s.Length - 1).Trim();
            int parsed;
            if (!int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out parsed))
                return false;
            percent = NormalizeDeadzonePercent(parsed);
            return true;
        }

        static void EnsureDeadzoneLoaded()
        {
            if (s_DeadzoneLoaded) return;
            s_DeadzoneLoaded = true;

            try
            {
                string env = Environment.GetEnvironmentVariable(BackTouchDeadzonePrefKey);
                int parsed;
                if (TryParseDeadzoneEnv(env, out parsed))
                {
                    s_DeadzonePercent = parsed;
                    return;
                }
            }
            catch (Exception)
            {
            }

            try
            {
                if (PlayerPrefs.HasKey(BackTouchDeadzonePrefKey))
                {
                    int stored = PlayerPrefs.GetInt(BackTouchDeadzonePrefKey, DefaultBackTouchDeadzonePercent);
                    s_DeadzonePercent = NormalizeDeadzonePercent(stored);
                    return;
                }
            }
            catch (Exception)
            {
            }

            s_DeadzonePercent = DefaultBackTouchDeadzonePercent;
        }

        public static int BackTouchDeadzonePercent
        {
            get
            {
                EnsureDeadzoneLoaded();
                return s_DeadzonePercent;
            }
        }

        public static void SetBackTouchDeadzonePercent(int percent)
        {
            EnsureDeadzoneLoaded();
            s_DeadzonePercent = NormalizeDeadzonePercent(percent);
            s_ValidBackFingerMask = 0u;
            s_BackTouchActive = false;
            try
            {
                PlayerPrefs.SetInt(BackTouchDeadzonePrefKey, s_DeadzonePercent);
                PlayerPrefs.Save();
            }
            catch (Exception)
            {
            }
        }

        public static int StepBackTouchDeadzone(int dir)
        {
            EnsureDeadzoneLoaded();
            int cur = s_DeadzonePercent;
            int idx = -1;
            for (int i = 0; i < s_DeadzonePresets.Length; i++)
            {
                if (s_DeadzonePresets[i] == cur)
                {
                    idx = i;
                    break;
                }
            }
            if (idx < 0)
            {
                // Snap non-preset values (e.g. custom env override) to the nearest preset before stepping.
                int bestIdx = 1;
                int bestDist = int.MaxValue;
                for (int i = 1; i < s_DeadzonePresets.Length; i++)
                {
                    int dist = Math.Abs(s_DeadzonePresets[i] - cur);
                    if (dist < bestDist)
                    {
                        bestDist = dist;
                        bestIdx = i;
                    }
                }
                idx = bestIdx;
            }
            int step = dir < 0 ? -1 : 1;
            int nextIdx = (idx + step + s_DeadzonePresets.Length) % s_DeadzonePresets.Length;
            int next = s_DeadzonePresets[nextIdx];
            SetBackTouchDeadzonePercent(next);
            return next;
        }

        public static bool Enabled
        {
            [MethodImpl(MethodImplOptions.AggressiveInlining)]
            get { return s_Enabled; }
        }

        static void PollBackTouch()
        {
            int frame = Time.frameCount;
            if (frame == s_BackTouchFrame) return;
            if (s_BackTouchFrame >= 0 && frame != s_BackTouchFrame + 1)
                s_ValidBackFingerMask = 0u;
            s_BackTouchFrame = frame;

            EnsureDeadzoneLoaded();
            int deadzonePercent = s_DeadzonePercent;
            if (deadzonePercent < 0 || s_BackTouchUnavailable)
            {
                s_ValidBackFingerMask = 0u;
                s_BackTouchActive = false;
                return;
            }

            try
            {
                if (!Radical.Input.BackTouchSupported())
                {
                    s_ValidBackFingerMask = 0u;
                    s_BackTouchActive = false;
                    return;
                }

                int count = Radical.Input.BackTouchCount();
                if (count <= 0)
                {
                    s_ValidBackFingerMask = 0u;
                    s_BackTouchActive = false;
                    return;
                }

                float minCoord = deadzonePercent * 0.01f;
                float maxCoord = 1f - minCoord;
                uint seenMask = 0u;

                for (int i = 0; i < count; i++)
                {
                    int fingerId;
                    float x;
                    float y;
                    int phase;
                    if (!Radical.Input.GetBackTouch(i, out fingerId, out x, out y, out phase))
                        continue;
                    if ((uint)fingerId >= 32u)
                        continue;
                    uint bit = 1u << fingerId;
                    // TouchPhase: 0=Began, 1=Moved, 2=Stationary, 3=Ended, 4=Canceled.
                    if (phase == 3 || phase == 4)
                    {
                        s_ValidBackFingerMask &= ~bit;
                        continue;
                    }
                    seenMask |= bit;
                    // Grip-slide protection: only a finger whose Began fell inside the active zone activates Taunt.
                    if (phase == 0)
                    {
                        bool inside = x >= minCoord && x <= maxCoord && y >= minCoord && y <= maxCoord;
                        if (inside)
                            s_ValidBackFingerMask |= bit;
                        else
                            s_ValidBackFingerMask &= ~bit;
                    }
                }

                s_ValidBackFingerMask &= seenMask;
                s_BackTouchActive = s_ValidBackFingerMask != 0u;
            }
            catch (Exception)
            {
                s_BackTouchUnavailable = true;
                s_ValidBackFingerMask = 0u;
                s_BackTouchActive = false;
            }
        }

        static void PollTouches()
        {
            int frame = Time.frameCount;
            if (frame == s_TouchFrame) return;
            s_TouchFrame = frame;

            bool left = false;
            bool right = false;
            int count = Input.touchCount;
            if (count > 0)
            {
                int sw = Screen.width;
                float halfW = (sw > 0 ? sw : 960) * 0.5f;
                for (int i = 0; i < count; i++)
                {
                    Touch t = Input.GetTouch(i);
                    TouchPhase phase = t.phase;
                    if (phase == TouchPhase.Ended || phase == TouchPhase.Canceled) continue;
                    float x = t.position.x;
                    if (x < halfW) left = true;
                    else if (x >= halfW) right = true;
                }
            }
            s_LeftTouch = left;
            s_RightTouch = right;
        }

        // Returns true if MrbVitaInput handles (joystickId, axisIndex) directly, writing `value`.
        // Radical's Vita pad writes axes 0, 1 (left stick), 3, 4 (right stick), and 5, 6 (D-pad).
        // Front touch left/right halves drive Xbox One Left/Right Trigger (axes 8 and 9) for joystick 1.
        // All other indices (2, 7, 10..28) return 0f without calling Unity's Input.GetAxis*.
        public static bool TryGetAxis(int joystickId, int axisIndex, out float value)
        {
            if (!s_Enabled)
            {
                value = 0f;
                return false;
            }
            if (axisIndex == XboxLeftTriggerAxis)
            {
                if (joystickId == 1)
                {
                    PollTouches();
                    value = s_LeftTouch ? 1f : 0f;
                }
                else
                {
                    value = 0f;
                }
                return true;
            }
            if (axisIndex == XboxRightTriggerAxis)
            {
                if (joystickId == 1)
                {
                    PollTouches();
                    value = s_RightTouch ? 1f : 0f;
                }
                else
                {
                    value = 0f;
                }
                return true;
            }
            if ((uint)axisIndex > 6u || axisIndex == 2)
            {
                value = 0f;
                return true;
            }
            value = 0f;
            return false;
        }

        // Returns true if MrbVitaInput handles (joystickId, buttonIndex) directly, writing `value`.
        // Physical buttons 0..5 (Cross, Circle, Square, Triangle, L, R) and 7 (Start) fall through to Unity.
        // Xbox One Right Stick Button (button 9 -> "Select" / Taunt) is driven by rear touch (with edge deadzone
        // and grip-slide protection) as well as physical Vita Select (Joystick1Button6); button 6 (unbound View)
        // and buttons 8+ (including Vita D-pad buttons 8..11, which are already read via axes 5-6) return false
        // so D-pad Right (button 9) never fires Taunt.
        public static bool TryGetButton(int joystickId, int buttonIndex, out bool value)
        {
            if (!s_Enabled)
            {
                value = false;
                return false;
            }
            if (buttonIndex == XboxRightStickButton)
            {
                if (joystickId == 1)
                {
                    PollBackTouch();
                    value = s_BackTouchActive || Input.GetKey(KeyCode.Joystick1Button6);
                }
                else
                {
                    value = false;
                }
                return true;
            }
            if (buttonIndex == XboxViewButton || (uint)buttonIndex >= 8u)
            {
                value = false;
                return true;
            }
            value = false;
            return false;
        }

        public static string[] GetJoystickNames()
        {
            string[] names = UnityEngine.Input.GetJoystickNames();
            if (names == null || names.Length == 0) return names;
            for (int i = 0; i < names.Length; i++)
            {
                if (names[i] == VitaName)
                    names[i] = RewiredXboxName;
            }
            return names;
        }
    }
}
