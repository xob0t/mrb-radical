// MRB Phase 3 runtime performance helpers (C# 5; built into MrbRadical).
//
// Hooked by radical/passes/Perf.cs:
//   - P9-BCG: SyncBcg disables Colorful.BrightnessContrastGamma when neutral (Brightness == 0, Contrast == 0,
//     Gamma == 1) and re-enables it automatically if CameraZoom.UpdateGamma sets a non-neutral value.
//     Default ON on all targets (pixel-identical); override with MRB_PERF_SKIP_BCG=0|1.
//   - P2b: ApplyLevel85Lights sets Level 8-5's wide point fire lights (range > 20) to LightRenderMode.ForceVertex
//     on Vita ONLY (leaving PC 100% unchanged). Override with MRB_VITA_8_5_VERTEX_LIGHTS=0|1.
//   - P7a: StateIsHash matches AnimatorStateInfo.IsName(string) using a precomputed CRC-32 hash with zero icalls;
//     CachedNameToLayer caches LayerMask.NameToLayer(string) by compile-time slot.
//   - P7b: ShouldSkipParticleCheck early-returns ParticleCheck.LateUpdate when particleCount == 0.
//   - P7c: GetCachedRenderer caches Renderer lookups for SpriteManager.Update / CheckSprites.
//   - P7d: Caps Time.maximumDeltaTime to 0.06f on Vita ONLY (max 3 physics steps/frame at 50 Hz fixedDeltaTime,
//     preventing real-time FixedUpdate catch-up spirals). Override with MRB_MAX_DELTA_TIME=<sec> (0 disables).
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Runtime.CompilerServices;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Radical
{
    public static class Runtime
    {
        [MethodImpl(MethodImplOptions.InternalCall)]
        public static extern string Target();
    }
}

namespace MrbRadical
{
    public static partial class MrbPerf
    {
        static bool s_EnvInit;
        static bool s_Booted;
        static bool s_IsVita;
        static bool s_SkipNeutralBcg = true;
        static bool s_Level85VertexLights;
        static float s_MaxDeltaTime;

        static int[] s_LayerCache = new int[64];
        static bool s_LayerCacheInit;
        static readonly Dictionary<int, Renderer> s_RendererCache = new Dictionary<int, Renderer>(128);

        // The pass supplies one bit per parameter, shared by the validity mask and
        // the packed bool and binary float values. Set validity after the setter returns.
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetBoolIfChanged(Animator animator, int id, bool value,
                                            ref int known, ref int flags, int bit)
        {
            if ((known & bit) != 0 && ((flags & bit) != 0) == value) return;
            animator.SetBool(id, value);
            flags = value ? flags | bit : flags & ~bit;
            known |= bit;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetIntegerIfChanged(Animator animator, int id, int value,
                                               ref int known, ref int previous, int bit)
        {
            if ((known & bit) != 0 && previous == value) return;
            animator.SetInteger(id, value);
            previous = value;
            known |= bit;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetFloatIfChanged(Animator animator, int id, float value,
                                             ref int known, ref int flags, int bit)
        {
            // Only the two exact weights emitted by Character.Animate are cacheable.
            if (value != 0f && value != 1f)
            {
                known &= ~bit;
                animator.SetFloat(id, value);
                return;
            }
            bool one = value == 1f;
            if ((known & bit) != 0 && ((flags & bit) != 0) == one) return;
            animator.SetFloat(id, value);
            flags = one ? flags | bit : flags & ~bit;
            known |= bit;
        }

        static void InitEnv()
        {
            if (s_EnvInit) return;
            s_EnvInit = true;
            try
            {
                s_IsVita = string.Equals(Radical.Runtime.Target(), "vita", StringComparison.OrdinalIgnoreCase);
            }
            catch (Exception)
            {
                s_IsVita = false;
            }

            s_SkipNeutralBcg = ReadBoolEnv("MRB_PERF_SKIP_BCG", true);
            s_Level85VertexLights = ReadBoolEnv("MRB_VITA_8_5_VERTEX_LIGHTS", s_IsVita);
            s_MaxDeltaTime = ReadFloatEnv("MRB_MAX_DELTA_TIME", s_IsVita ? 0.06f : 0f);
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

        static float ReadFloatEnv(string name, float fallback)
        {
            try
            {
                string v = Environment.GetEnvironmentVariable(name);
                float f;
                if (!string.IsNullOrEmpty(v) &&
                    float.TryParse(v, NumberStyles.Float, CultureInfo.InvariantCulture, out f))
                    return f;
            }
            catch (Exception)
            {
            }
            return fallback;
        }

        // Called from Toolbox.Awake (hooked by Perf.cs).
        public static void Boot()
        {
            InitEnv();
            if (s_Booted) return;
            s_Booted = true;

            ApplyMaxDeltaTime();
            SceneManager.sceneLoaded += OnSceneLoaded;
            SceneManager.sceneUnloaded += OnSceneUnloaded;

            Scene active = SceneManager.GetActiveScene();
            if (active.IsValid())
                ApplyScenePolicies(active);
        }

        static void ApplyMaxDeltaTime()
        {
            if (s_MaxDeltaTime > 0f)
                Time.maximumDeltaTime = s_MaxDeltaTime;
        }

        static void OnSceneLoaded(Scene scene, LoadSceneMode mode)
        {
            ApplyMaxDeltaTime();
            ApplyScenePolicies(scene);
        }

        static void OnSceneUnloaded(Scene scene)
        {
            s_RendererCache.Clear();
            if (scene == s_WallScene) s_Walls = null;
        }

        static void ApplyScenePolicies(Scene scene)
        {
            PrepareWalls(scene);
            if (!s_Level85VertexLights) return;
            if (!string.Equals(scene.name, "Level 8-5", StringComparison.Ordinal)) return;

            Light[] lights = Resources.FindObjectsOfTypeAll<Light>();
            int changed = 0;
            for (int i = 0; i < lights.Length; i++)
            {
                Light l = lights[i];
                if (l == null) continue;
                GameObject go = l.gameObject;
                if (go == null || go.scene != scene) continue;
                if (l.type == LightType.Point && l.range > 20f && l.renderMode != LightRenderMode.ForceVertex)
                {
                    l.renderMode = LightRenderMode.ForceVertex;
                    changed++;
                }
            }
            if (changed > 0)
                Debug.Log("MRB_PERF Level 8-5: set " + changed + " wide point lights (range>20) to ForceVertex");
        }

        // P9-BCG: disable neutral Colorful.BrightnessContrastGamma so it does not allocate an offscreen RT
        // or run a full-screen Hidden/BlitCopy pass every frame; re-enable automatically when non-neutral.
        public static void SyncBcg(Colorful.BrightnessContrastGamma bcg, bool allowEnable)
        {
            InitEnv();
            if (!s_SkipNeutralBcg || bcg == null) return;
            bool neutral = bcg.Brightness == 0f && bcg.Contrast == 0f && bcg.Gamma == 1f;
            if (neutral)
            {
                if (bcg.enabled) bcg.enabled = false;
            }
            else if (allowEnable)
            {
                if (!bcg.enabled) bcg.enabled = true;
            }
        }

        // P9-BCG fallback for scenes with BrightnessContrastGamma but without CameraZoom (e.g., Menu).
        public static void SyncBaseEffectStart(Colorful.BaseEffect effect)
        {
            var bcg = effect as Colorful.BrightnessContrastGamma;
            if (bcg != null)
                SyncBcg(bcg, false);
        }

        // P7a: matches UnityEngine.AnimatorStateInfo.IsName(string) using a precomputed CRC-32 hash.
        #pragma warning disable 0618
        public static bool StateIsHash(ref AnimatorStateInfo info, int hash)
        {
            return hash == info.fullPathHash || hash == info.shortNameHash || hash == info.nameHash;
        }
        #pragma warning restore 0618

        // P7a: O(1) cached LayerMask.NameToLayer for constant layer names.
        public static int CachedNameToLayer(int slot, string name)
        {
            if (!s_LayerCacheInit)
            {
                for (int i = 0; i < s_LayerCache.Length; i++) s_LayerCache[i] = int.MinValue;
                s_LayerCacheInit = true;
            }
            if (slot >= s_LayerCache.Length)
            {
                int oldLen = s_LayerCache.Length;
                int newLen = oldLen * 2;
                while (newLen <= slot) newLen *= 2;
                var grown = new int[newLen];
                Array.Copy(s_LayerCache, grown, oldLen);
                for (int i = oldLen; i < newLen; i++) grown[i] = int.MinValue;
                s_LayerCache = grown;
            }
            int cached = s_LayerCache[slot];
            if (cached != int.MinValue) return cached;
            int val = LayerMask.NameToLayer(name);
            s_LayerCache[slot] = val;
            return val;
        }

        // P7b: skip ParticleCheck.LateUpdate work when zero particles are alive.
        // Continues counting raycast_timer down to <= 0 so the first frame with live particles runs a fresh WallTop check.
        public static bool ShouldSkipParticleCheck(ParticleSystem ps, ref float raycastTimer)
        {
            if (ps == null || ps.particleCount != 0) return false;
            if (raycastTimer > 0f) raycastTimer -= GameManager.delta;
            return true;
        }

        // P7c: cache Renderer lookups in SpriteManager.Update / CheckSprites.
        public static Renderer GetCachedRenderer(GameObject go)
        {
            if (go == null) return null;
            int id = go.GetInstanceID();
            Renderer r;
            if (s_RendererCache.TryGetValue(id, out r)) return r;
            r = go.GetComponent<Renderer>();
            s_RendererCache[id] = r;
            return r;
        }

        public static Renderer GetCachedRenderer(Component c)
        {
            if (c == null) return null;
            return GetCachedRenderer(c.gameObject);
        }
    }
}
