// PS Vita pad recognition and Rewired input fast-path (C# 5; built into MrbRadical).
//
// Radical's Vita input backend (runtime/input/input_vita.cpp) exposes the built-in pad as joystick 1 named "PS Vita"
// with Unity's standard button/axis indices (0 Cross/A, 1 Circle/B, 2 Square/X, 3 Triangle/Y, 4 L/LB, 5 R/RB,
// 6 Select/Back, 7 Start, 8-11 D-pad; axes 0-1 left stick, 3-4 right stick, 5-6 D-pad). On WindowsPlayer, Rewired
// matches Input.GetJoystickNames() against its fallback_Windows hardware definitions; "PS Vita" is not in that table,
// so Rewired would leave the pad unmapped. Mapping "PS Vita" to "Controller (Xbox One For Windows)" routes every
// physical control directly through Rewired's Xbox One Gamepad template (also testable on PC via input scripts).
//
// Fast-path (hooked by radical/passes/VitaInput.cs on Rewired_Core):
//   - Gated by MrbVitaInput.Enabled: OFF on PC by default, ON on Vita by default (detected via Radical.Runtime.Target()),
//     overridable with MRB_VITA_FAST_INPUT=0|1 for A/B testing on both PC and physical Vita.
//   - Skips Rewired's 123-key keyboard poll + keyboard map updates, mouse button/axis/position polling + Mouse.UpdateData,
//     and joystick button/axis indices that Radical's Vita backend never writes.
using System;
using System.Runtime.CompilerServices;
using UnityEngine;

namespace MrbRadical
{
    public static class MrbVitaInput
    {
        const string VitaName = "PS Vita";
        const string RewiredXboxName = "Controller (Xbox One For Windows)";

        static readonly bool s_Enabled = InitEnabled();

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

        public static bool Enabled
        {
            [MethodImpl(MethodImplOptions.AggressiveInlining)]
            get { return s_Enabled; }
        }

        // Radical's Vita pad (runtime/input/input_vita.cpp) only writes axes 0, 1 (left stick),
        // 3, 4 (right stick), and 5, 6 (D-pad). All other indices (2, 7..28) are always 0 on Vita.
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool ShouldSkipAxis(int axisIndex)
        {
            return s_Enabled && ((uint)axisIndex > 6u || axisIndex == 2);
        }

        // Radical's Vita pad (runtime/input/input_vita.cpp) only writes buttons 0..11
        // (Cross, Circle, Square, Triangle, L, R, Select, Start, D-pad Up/Right/Down/Left).
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool ShouldSkipButton(int buttonIndex)
        {
            return s_Enabled && (uint)buttonIndex >= 12u;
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
