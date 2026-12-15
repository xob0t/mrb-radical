// Native PS Vita trophy bridge for Mother Russia Bleeds (C# 5; built into MrbRadical).
//
// Maps every GameAchievements.AchievementType (33 entries) 1:1 to the locked PS Vita trophy IDs
// in trophies.lock (1..33; ID 0 is the Platinum trophy awarded automatically by SceNpTrophy once
// trophies 1..33 are unlocked) and forwards unlocks to Radical's native Radical.Trophy::Unlock icall.
//
// Hooked by radical/passes/Platform.cs on MRB.Game:
//   - Toolbox.SetAchievement(GameAchievements.AchievementType, bool) -> MrbTrophies.Unlock(achievement)
//   - Toolbox.CheckAchievements(Dictionary<GameAchievements.AchievementType, bool>) -> MrbTrophies.Sync(achievements)
//
// Both hooks run before MRB's PlatformManager / Steam guards so unlocks work identically on PS Vita
// and PC test runs (RADICAL_TROPHIES_TEST=1). Passing `-mrb-trophies off` disables managed trophy
// calls (in addition to Radical's native RADICAL_TROPHIES=0 environment variable).
using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;

namespace Radical
{
    public static class Trophy
    {
        [MethodImpl(MethodImplOptions.InternalCall)]
        public static extern bool Unlock(int trophyId);

        [MethodImpl(MethodImplOptions.InternalCall)]
        public static extern bool Available();
    }
}

namespace MrbRadical
{
    public static class MrbTrophies
    {
        static readonly bool s_Disabled = InitDisabled();

        static bool InitDisabled()
        {
            try
            {
                string[] args = Environment.GetCommandLineArgs();
                if (args == null) return false;
                for (int i = 0; i < args.Length; i++)
                {
                    string a = args[i];
                    if (string.Equals(a, "-mrb-trophies", StringComparison.OrdinalIgnoreCase))
                    {
                        if (i + 1 < args.Length && IsOff(args[i + 1])) return true;
                    }
                    else if (a != null && a.StartsWith("-mrb-trophies=", StringComparison.OrdinalIgnoreCase))
                    {
                        if (IsOff(a.Substring("-mrb-trophies=".Length))) return true;
                    }
                }
            }
            catch (Exception)
            {
            }
            return false;
        }

        static bool IsOff(string value)
        {
            return string.Equals(value, "off", StringComparison.OrdinalIgnoreCase)
                || string.Equals(value, "0", StringComparison.OrdinalIgnoreCase)
                || string.Equals(value, "false", StringComparison.OrdinalIgnoreCase);
        }

        // Exact 1:1 mapping with trophies.lock (1..33). Keep these integer IDs immutable once shipped.
        public static bool TryGetTrophyId(GameAchievements.AchievementType achievement, out int trophyId)
        {
            switch (achievement)
            {
                case GameAchievements.AchievementType.TRUE_WARRIOR: trophyId = 1; return true;
                case GameAchievements.AchievementType.JUNKIE: trophyId = 2; return true;
                case GameAchievements.AchievementType.DRUGGIE: trophyId = 3; return true;
                case GameAchievements.AchievementType.CRACKHEAD: trophyId = 4; return true;
                case GameAchievements.AchievementType.SAD_ENDING: trophyId = 5; return true;
                case GameAchievements.AchievementType.I_HAD_A_DREAM: trophyId = 6; return true;
                case GameAchievements.AchievementType.PUNCHER: trophyId = 7; return true;
                case GameAchievements.AchievementType.SLAYER: trophyId = 8; return true;
                case GameAchievements.AchievementType.ERASER: trophyId = 9; return true;
                case GameAchievements.AchievementType.STRIKE: trophyId = 10; return true;
                case GameAchievements.AchievementType.GOD: trophyId = 11; return true;
                case GameAchievements.AchievementType.SNIPER: trophyId = 12; return true;
                case GameAchievements.AchievementType.HAND_JOB: trophyId = 13; return true;
                case GameAchievements.AchievementType.IM_CLEAN: trophyId = 14; return true;
                case GameAchievements.AchievementType.RATTENKONIG: trophyId = 15; return true;
                case GameAchievements.AchievementType.AINT_NO_CHEESE: trophyId = 16; return true;
                case GameAchievements.AchievementType.VEGETARIAN: trophyId = 17; return true;
                case GameAchievements.AchievementType.ANGEL_KEEPER: trophyId = 18; return true;
                case GameAchievements.AchievementType.THE_SNAKE: trophyId = 19; return true;
                case GameAchievements.AchievementType.ITS_SHARP: trophyId = 20; return true;
                case GameAchievements.AchievementType.RADIO_SILENCE: trophyId = 21; return true;
                case GameAchievements.AchievementType.WAR_NEVER_CHANGES: trophyId = 22; return true;
                case GameAchievements.AchievementType.DO_NOT_CROSS_THE_RAILS: trophyId = 23; return true;
                case GameAchievements.AchievementType.GOOD_MASTER: trophyId = 24; return true;
                case GameAchievements.AchievementType.THE_CLAW: trophyId = 25; return true;
                case GameAchievements.AchievementType.KING_OF_THE_ROAD: trophyId = 26; return true;
                case GameAchievements.AchievementType.THE_CLEANER: trophyId = 27; return true;
                case GameAchievements.AchievementType.GLADIATOR: trophyId = 28; return true;
                case GameAchievements.AchievementType.THE_ONE: trophyId = 29; return true;
                case GameAchievements.AchievementType.NOT_TODAY: trophyId = 30; return true;
                case GameAchievements.AchievementType.PEACE: trophyId = 31; return true;
                case GameAchievements.AchievementType.BROFORCE: trophyId = 32; return true;
                case GameAchievements.AchievementType.DONT_PLAY_WITH_KNIVES: trophyId = 33; return true;
                default: trophyId = -1; return false;
            }
        }

        // Hooked at entry to Toolbox.SetAchievement(GameAchievements.AchievementType, bool).
        public static void Unlock(GameAchievements.AchievementType achievement)
        {
            if (s_Disabled) return;
            int trophyId;
            if (!TryGetTrophyId(achievement, out trophyId)) return;
            try
            {
                Radical.Trophy.Unlock(trophyId);
            }
            catch (Exception)
            {
            }
        }

        // Hooked at entry to Toolbox.CheckAchievements(Dictionary<GameAchievements.AchievementType, bool>),
        // called by Toolbox.LoadData so previously unlocked save achievements sync cleanly on boot.
        public static void Sync(Dictionary<GameAchievements.AchievementType, bool> achievements)
        {
            if (s_Disabled || achievements == null) return;
            try
            {
                foreach (KeyValuePair<GameAchievements.AchievementType, bool> kv in achievements)
                {
                    if (kv.Value) Unlock(kv.Key);
                }
            }
            catch (Exception)
            {
            }
        }
    }
}
