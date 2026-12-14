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
//   - Crowd CPU cuts (all lossless, default ON, independently toggleable via env):
//     - MRB_PERF_PIXEL_ROUND: guarded binary64 two-decimal nearest-even rounding for Toolbox.AdaptToPixelPerfect
//       and ShadowMaker.Animate.
//     - MRB_PERF_SHADOW_SHARED_MAT: use sharedMaterial in ShadowMaker.Awake / ChangeReflection (no per-actor clones).
//     - MRB_PERF_DEAD_VIEWPORT: compute Camera.main.WorldToViewportPoint lazily in Enemy.UpdateAI only on branches
//       that actually read it.
//     - MRB_PERF_QUAT_FAST: identity fast paths for Quaternion Euler conversions in ShadowMaker.Animate,
//       Character.LateUpdate, and Quaternion.Euler(Vector3.zero), plus unchanged-write skipping in ShadowMaker.Animate.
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
    public struct MrbShadowCache
    {
        public int mask;
        public Sprite sprite;
        public bool flipX;
        public float posX;
        public float posY;
        public float posZ;
        public Quaternion rot;
        public float scaleX;
        public float scaleY;
        public float scaleZ;
        public Transform transform;
    }

    public static partial class MrbPerf
    {
        static bool s_EnvInit;
        static bool s_Booted;
        static bool s_IsVita;
        static bool s_SkipNeutralBcg = true;
        static bool s_Level85VertexLights;
        static float s_MaxDeltaTime;
        static bool s_PixelRound = true;
        static bool s_ShadowSharedMat = true;
        static bool s_DeadViewport = true;
        static bool s_QuatFast = true;

        static bool s_ShadowQuatsInit;
        static Quaternion s_Shadow284;
        static Quaternion s_Shadow288;
        static Quaternion s_Shadow288Flip;

        static int[] s_LayerCache = new int[64];
        static bool s_LayerCacheInit;
        static readonly Dictionary<int, Renderer> s_RendererCache = new Dictionary<int, Renderer>(128);

        static MrbPerf()
        {
            InitEnv();
        }

        // A binary32 coordinate times 100 fits exactly in binary64. Round the
        // exact product to even before dividing, preserving the sign of zero.
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static double RoundPixel(double value, int digits)
        {
            if (s_PixelRound && digits == 2 && Math.Abs(value) < 65536.0 && (double)(float)value == value)
                return Math.Round(value * 100.0) / 100.0;
            return Math.Round(value, digits);
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static Material GetShadowMaterial(SpriteRenderer renderer)
        {
            return s_ShadowSharedMat ? renderer.sharedMaterial : renderer.material;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetShadowMaterial(SpriteRenderer renderer, Material material)
        {
            if (s_ShadowSharedMat)
                renderer.sharedMaterial = material;
            else
                renderer.material = material;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool DeadViewportEnabled()
        {
            return s_DeadViewport;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void EnsureViewport(ref Vector3 viewport, ref bool hasViewport, GameObject groundBox)
        {
            if (!hasViewport)
            {
                viewport = Camera.main.WorldToViewportPoint(groundBox.transform.position);
                hasViewport = true;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        static void EnsureShadowQuats()
        {
            if (!s_ShadowQuatsInit)
            {
                s_Shadow284 = Quaternion.Euler(284f, 0f, 0f);
                s_Shadow288 = Quaternion.Euler(288f, 0f, 0f);
                s_Shadow288Flip = Quaternion.Euler(288f, 0f, 360f);
                s_ShadowQuatsInit = true;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static Quaternion ShadowLocalRotation284(Quaternion rot)
        {
            if (!s_QuatFast)
                return Quaternion.Euler(284f, rot.eulerAngles.y, rot.eulerAngles.z);
            if (rot.x == 0f && rot.y == 0f && rot.z == 0f && !float.IsNaN(rot.w))
            {
                EnsureShadowQuats();
                return s_Shadow284;
            }
            Vector3 e = rot.eulerAngles;
            return Quaternion.Euler(284f, e.y, e.z);
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static Quaternion ShadowLocalRotation288(Quaternion rot, int dirX, float parentScaleX)
        {
            if (!s_QuatFast)
                return Quaternion.Euler(288f, rot.eulerAngles.y, ((float)dirX != parentScaleX) ? rot.eulerAngles.z : (360f - rot.eulerAngles.z));
            bool flip = (float)dirX == parentScaleX;
            if (rot.x == 0f && rot.y == 0f && rot.z == 0f && !float.IsNaN(rot.w))
            {
                EnsureShadowQuats();
                return flip ? s_Shadow288Flip : s_Shadow288;
            }
            Vector3 e = rot.eulerAngles;
            return Quaternion.Euler(288f, e.y, flip ? (360f - e.z) : e.z);
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static Quaternion ShadowReflectionRotation(Quaternion rot, int dirX)
        {
            if (!s_QuatFast)
            {
                Vector3 euler = rot.eulerAngles;
                return Quaternion.Euler(euler.x, euler.y, (float)dirX * euler.z);
            }
            if (rot.x == 0f && rot.y == 0f && rot.z == 0f && !float.IsNaN(rot.w))
                return Quaternion.identity;
            Vector3 e = rot.eulerAngles;
            return Quaternion.Euler(e.x, e.y, (float)dirX * e.z);
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetShadowCache(ref MrbShadowCache cache)
        {
            cache.mask = 0;
            cache.sprite = null;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetShadowSprite(SpriteRenderer sr, Sprite sprite, ref MrbShadowCache cache)
        {
            if (!s_QuatFast)
            {
                sr.sprite = sprite;
                return;
            }
            if ((cache.mask & 1) != 0 && object.ReferenceEquals(cache.sprite, sprite))
                return;
            sr.sprite = sprite;
            cache.sprite = sprite;
            cache.mask |= 1;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetShadowFlipX(SpriteRenderer sr, bool flipX, ref MrbShadowCache cache)
        {
            if (!s_QuatFast)
            {
                sr.flipX = flipX;
                return;
            }
            if ((cache.mask & 2) != 0 && cache.flipX == flipX)
                return;
            sr.flipX = flipX;
            cache.flipX = flipX;
            cache.mask |= 2;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetShadowLocalPos(Component self, Vector3 pos, ref MrbShadowCache cache)
        {
            if (!s_QuatFast)
            {
                self.transform.localPosition = pos;
                return;
            }
            if ((cache.mask & 4) != 0 && cache.posX == pos.x && cache.posY == pos.y && cache.posZ == pos.z)
                return;
            Transform tf = cache.transform;
            if (object.ReferenceEquals(tf, null))
            {
                tf = self.transform;
                cache.transform = tf;
            }
            tf.localPosition = pos;
            cache.posX = pos.x;
            cache.posY = pos.y;
            cache.posZ = pos.z;
            cache.mask |= 4;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetShadowLocalRot(Component self, Quaternion rot, ref MrbShadowCache cache)
        {
            if (!s_QuatFast)
            {
                self.transform.localRotation = rot;
                return;
            }
            if ((cache.mask & 8) != 0 &&
                cache.rot.x == rot.x && cache.rot.y == rot.y && cache.rot.z == rot.z && cache.rot.w == rot.w)
                return;
            Transform tf = cache.transform;
            if (object.ReferenceEquals(tf, null))
            {
                tf = self.transform;
                cache.transform = tf;
            }
            tf.localRotation = rot;
            cache.rot = rot;
            cache.mask |= 8;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetShadowLocalScale(Component self, Vector3 scale, ref MrbShadowCache cache)
        {
            if (!s_QuatFast)
            {
                self.transform.localScale = scale;
                return;
            }
            if ((cache.mask & 16) != 0 && cache.scaleX == scale.x && cache.scaleY == scale.y && cache.scaleZ == scale.z)
                return;
            Transform tf = cache.transform;
            if (object.ReferenceEquals(tf, null))
            {
                tf = self.transform;
                cache.transform = tf;
            }
            tf.localScale = scale;
            cache.scaleX = scale.x;
            cache.scaleY = scale.y;
            cache.scaleZ = scale.z;
            cache.mask |= 16;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool IsEulerZ180(Quaternion q)
        {
            if (s_QuatFast && q.x == 0f && q.y == 0f && q.z == 0f && !float.IsNaN(q.w))
                return false;
            return q.eulerAngles.z == 180f;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static Quaternion EulerZero()
        {
            return s_QuatFast ? Quaternion.identity : Quaternion.Euler(Vector3.zero);
        }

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
            s_PixelRound = ReadBoolEnv("MRB_PERF_PIXEL_ROUND", true);
            s_ShadowSharedMat = ReadBoolEnv("MRB_PERF_SHADOW_SHARED_MAT", true);
            s_DeadViewport = ReadBoolEnv("MRB_PERF_DEAD_VIEWPORT", true);
            s_QuatFast = ReadBoolEnv("MRB_PERF_QUAT_FAST", true);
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
