// PS Vita pad recognition for Rewired (C# 5; built into MrbRadical).
//
// Radical's Vita input backend (runtime/input/input_vita.cpp) exposes the built-in pad as joystick 1 named "PS Vita"
// with Unity's standard button/axis indices (0 Cross/A, 1 Circle/B, 2 Square/X, 3 Triangle/Y, 4 L/LB, 5 R/RB,
// 6 Select/Back, 7 Start, axes 0-1 left stick, 3-4 right stick, 5-6 D-pad). On WindowsPlayer, Rewired matches
// Input.GetJoystickNames() against its fallback_Windows hardware definitions; "PS Vita" is not in that table, so
// Rewired would leave the pad unmapped. Mapping "PS Vita" to "Controller (Xbox One For Windows)" routes every
// physical control directly through Rewired's Xbox One Gamepad template (also testable on PC via input scripts).
using UnityEngine;

namespace MrbRadical
{
    public static class MrbVitaInput
    {
        const string VitaName = "PS Vita";
        const string RewiredXboxName = "Controller (Xbox One For Windows)";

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
