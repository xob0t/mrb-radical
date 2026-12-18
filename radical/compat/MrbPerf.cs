// MRB Phase 3 runtime performance helpers (C# 5; built into MrbRadical).
//
// Hooked by radical/passes/Perf.cs:
//   - P9-BCG: SyncBcg disables Colorful.BrightnessContrastGamma when neutral (Brightness == 0, Contrast == 0,
//     Gamma == 1) and re-enables it automatically if CameraZoom.UpdateGamma sets a non-neutral value.
//     Default ON on all targets (pixel-identical); override with MRB_PERF_SKIP_BCG=0|1.
//   - P2b: ApplyScenePolicies sets Level 8-1 / Level 8-5 wide point fire lights (range > 20) and Level 4-4's wide train
//     spotlights (range >= 50) to LightRenderMode.ForceVertex on Vita ONLY (leaving PC 100% unchanged).
//     On Vita it also simplifies the 8 shared Anime_PluieVitres_* rain-window tight meshes (2,810-3,090 tris each,
//     used in Levels 7-4, 8-1, 8-2, 8-4, and 8-5) to 2-triangle quads via standard Unity Sprite.OverrideGeometry.
//     Override with MRB_VITA_8_1_VERTEX_LIGHTS=0|1, MRB_VITA_RAIN_QUAD=0|1, MRB_VITA_8_5_VERTEX_LIGHTS=0|1,
//     and MRB_VITA_4_4_VERTEX_SPOTLIGHTS=0|1.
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
//   - Wave 2 lossless CPU cuts (all lossless, default ON, independently toggleable via env):
//     - MRB_PERF_ANIM_WRITES: remaining Character.Animate Animator setters (Jump, Land, Throw, Speed,
//       Velocity vertical, SetLayerWeight), Character.anim.speed cache, Renderer.sortingOrder write-on-change,
//       and AnimatedSprite.Update sprite write-on-change + lazy color read.
//     - MRB_PERF_UI_GUARDS: PlayerGUI.Refresh, Syringue.Update, Toolbox.UpdateGame timer text,
//       PlayerScore.Update score/combo text & Hurry, FadeInOut.Update alpha, Canvas.sortingOrder,
//       and UnityEngine.UI.CanvasScaler screen-unchanged guard.
//     - MRB_PERF_AUDIO_IDLE: AudioSource pitch/volume write/read guards and GameManager.Update idle ambiances loop skip.
//   - Late-game CPU cuts (all lossless, default ON, independently toggleable via env):
//     - MRB_PERF_FDZ_IDLE: disable FallDetectionZone's trigger Collider2D while !can_hurt (re-enabled in HurtHard/Ejection).
//     - MRB_PERF_HINT_IDLE: disable hidden PlayerHint BubbleHint LayoutGroup/Image/icon after its initial layout pass.
//     - MRB_PERF_CORPSE_IDLE: skip stationary Corpse.FixedUpdate wall casts / writes once settled, and guard LateUpdate.
//     - MRB_PERF_WEAPON_IDLE: use cached body_rigidbody2D in Weapon.CheckBottom, guard zero-velocity & unchanged-position
//       writes in Weapon.CheckBottom/UpdateBoxes, and cache Character.FixedUpdate Impact1 child lookup.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Runtime.CompilerServices;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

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

    public struct MrbAnimCache
    {
        public int mask;
        public int flags;
        public int throwVal;
        public float speedVal;
        public float velYVal;
        public float layer0Val;
        public float layer1Val;
        public float animSpeedVal;
    }

    public struct MrbPlayerGuiCache
    {
        public byte valid;
        public byte avatarActive;
        public float life;
        public float maxLife;
        public float initWidth;
    }

    public struct MrbSyringueCache
    {
        public byte valid;
        public int nbSlots;
        public float drugQty;
        public float drugMax;
        public float initHeight;
        public float initMaskY;
        public float initPosY;
    }

    public struct MrbScoreCache
    {
        public int mask;
        public int scoreVal;
        public string scoreStr;
        public int hitsVal;
        public string hitsStr;
    }

    public struct MrbAlphaCache
    {
        public byte valid;
        public float alpha;
    }

    public struct MrbBubbleCache
    {
        public Transform tf;
        public float lastAngle;
        public byte angleSet;
        public byte orderSet;
        public int lastOrder;
    }

    public struct MrbHintCache
    {
        public Image bubbleImg;
        public LayoutGroup bubbleLayout;
        public Image icon;
        public byte cached;
        public byte pendingDisable;
    }

    public struct MrbCorpseCache
    {
        public Transform selfTf;
        public Transform groundTf;
        public float posX;
        public float posY;
        public float posZ;
        public float scaleX;
        public float scaleY;
        public float scaleZ;
        public int lastOrder;
        public byte settled;
        public byte orderSet;
        public byte scaleSet;
    }

    public struct MrbImpactCache
    {
        public Transform impact1;
        public byte checkedFlag;
    }

    public static partial class MrbPerf
    {
        static bool s_EnvInit;
        static bool s_Booted;
        static bool s_IsVita;
        static bool s_SkipNeutralBcg = true;
        static bool s_SkipNeutralRgbSplit = true;
        static bool s_BubbleFast = true;
        static bool s_Level81VertexLights;
        static bool s_VitaRainQuad;
        static bool s_Level85VertexLights;
        static bool s_Level44VertexSpotlights;
        static float s_MaxDeltaTime;
        static bool s_PixelRound = true;
        static bool s_ShadowSharedMat = true;
        static bool s_DeadViewport = true;
        static bool s_QuatFast = true;
        static bool s_AnimWrites = true;
        static bool s_UiGuards = true;
        static bool s_AudioIdle = true;
        static bool s_FdzIdle = true;
        static bool s_HintIdle = true;
        static bool s_CorpseIdle = true;
        static bool s_WeaponIdle = true;
        static readonly bool s_VitaFastBerserk = InitVitaFlag("MRB_VITA_FAST_BERSERK");
        static readonly bool s_VitaFastEndgame = InitVitaFlag("MRB_VITA_FAST_ENDGAME");
        static GlitchEffect s_SuppressedGlitch;
        static bool s_SuppressedGlitchActive;
        static bool s_SuppressedWasPaused;
        static int s_SuppressedGlitchStepFrame = -1;
        static Colorful.RGBSplit s_RgbSplit;
        static bool s_RgbSplitWanted;
        static SunshaftEffect s_EndGameSun;
        static SunshaftEffect.SunShaftsResolution s_SavedSunRes;
        static int s_SavedSunIters;
        static bool s_EndGameSunSaved;
        static Colorful.Wiggle s_EndGameWiggle;
        static Colorful.Wiggle.Algorithm s_SavedWiggleMode;
        static bool s_EndGameWiggleSaved;

        static bool InitVitaFlag(string envName)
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
            return ReadBoolEnv(envName, isVita);
        }

        static bool s_ShadowQuatsInit;
        static Quaternion s_Shadow284;
        static Quaternion s_Shadow288;
        static Quaternion s_Shadow288Flip;

        static int[] s_LayerCache = new int[64];
        static bool s_LayerCacheInit;
        const int kMaxCacheEntries = 4096;
        static readonly Dictionary<int, Renderer> s_RendererCache = new Dictionary<int, Renderer>(128);
        static readonly Dictionary<int, int> s_SortingOrderCache = new Dictionary<int, int>(256);
        static readonly Dictionary<int, int> s_CanvasSortOrderCache = new Dictionary<int, int>(32);
        static readonly Dictionary<int, float> s_AudioPitchCache = new Dictionary<int, float>(64);
        static readonly Dictionary<int, float> s_AudioVolumeCache = new Dictionary<int, float>(64);
        static int s_ExternalSpriteGen = 1;

        static int s_CanvasScalerGen = 1;
        static int s_LastScreenW = -1;
        static int s_LastScreenH = -1;

        static int s_LastTimerMin = int.MinValue;
        static int s_LastTimerSec = int.MinValue;
        static Text s_LastMinText;
        static Text s_LastSecText;
        static readonly string[] s_TwoDigits = BuildTwoDigits();
        static readonly string[] s_HitStrings = BuildHitStrings();

        static string[] BuildTwoDigits()
        {
            var a = new string[60];
            for (int i = 0; i < 60; i++)
                a[i] = (i < 10 ? "0" : string.Empty) + i.ToString(CultureInfo.InvariantCulture);
            return a;
        }

        static string[] BuildHitStrings()
        {
            var a = new string[64];
            for (int i = 0; i < a.Length; i++)
                a[i] = i.ToString(CultureInfo.InvariantCulture) + (i <= 1 ? " HIT" : " HITS");
            return a;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        static bool FloatExactEqual(float a, float b)
        {
            return a == b && (a != 0f || (1f / a == 1f / b));
        }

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
            s_SkipNeutralRgbSplit = ReadBoolEnv("MRB_PERF_SKIP_RGBSPLIT", true);
            s_BubbleFast = ReadBoolEnv("MRB_PERF_BUBBLE_FAST", true);
            s_Level81VertexLights = ReadBoolEnv("MRB_VITA_8_1_VERTEX_LIGHTS", s_IsVita);
            s_VitaRainQuad = ReadBoolEnv("MRB_VITA_RAIN_QUAD", s_IsVita);
            s_Level85VertexLights = ReadBoolEnv("MRB_VITA_8_5_VERTEX_LIGHTS", s_IsVita);
            s_Level44VertexSpotlights = ReadBoolEnv("MRB_VITA_4_4_VERTEX_SPOTLIGHTS", s_IsVita);
            s_MaxDeltaTime = ReadFloatEnv("MRB_MAX_DELTA_TIME", s_IsVita ? 0.06f : 0f);
            s_PixelRound = ReadBoolEnv("MRB_PERF_PIXEL_ROUND", true);
            s_ShadowSharedMat = ReadBoolEnv("MRB_PERF_SHADOW_SHARED_MAT", true);
            s_DeadViewport = ReadBoolEnv("MRB_PERF_DEAD_VIEWPORT", true);
            s_QuatFast = ReadBoolEnv("MRB_PERF_QUAT_FAST", true);
            s_AnimWrites = ReadBoolEnv("MRB_PERF_ANIM_WRITES", true);
            s_UiGuards = ReadBoolEnv("MRB_PERF_UI_GUARDS", true);
            s_AudioIdle = ReadBoolEnv("MRB_PERF_AUDIO_IDLE", true);
            s_FdzIdle = ReadBoolEnv("MRB_PERF_FDZ_IDLE", true);
            s_HintIdle = ReadBoolEnv("MRB_PERF_HINT_IDLE", true);
            s_CorpseIdle = ReadBoolEnv("MRB_PERF_CORPSE_IDLE", true);
            s_WeaponIdle = ReadBoolEnv("MRB_PERF_WEAPON_IDLE", true);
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
            InvalidateCanvasScalers();
        }

        static void OnSceneUnloaded(Scene scene)
        {
            s_RendererCache.Clear();
            s_SortingOrderCache.Clear();
            s_CanvasSortOrderCache.Clear();
            s_AudioPitchCache.Clear();
            s_AudioVolumeCache.Clear();
            ResetTimerTextCache();
            s_SuppressedGlitch = null;
            s_SuppressedGlitchActive = false;
            s_SuppressedWasPaused = false;
            s_SuppressedGlitchStepFrame = -1;
            s_RgbSplit = null;
            s_RgbSplitWanted = false;
            RestoreEndGameEffects(s_EndGameSun, s_EndGameWiggle);
            if (scene == s_WallScene) s_Walls = null;
        }

        static void ApplyScenePolicies(Scene scene)
        {
            PrepareWalls(scene);
            if (s_VitaRainQuad)
                SimplifyRainSprites(scene);

            bool is81 = s_Level81VertexLights && string.Equals(scene.name, "Level 8-1", StringComparison.Ordinal);
            bool is85 = s_Level85VertexLights && string.Equals(scene.name, "Level 8-5", StringComparison.Ordinal);
            bool is44 = s_Level44VertexSpotlights && string.Equals(scene.name, "Level 4-4", StringComparison.Ordinal);
            bool widePoint = is81 || is85;
            if (!widePoint && !is44) return;

            Light[] lights = Resources.FindObjectsOfTypeAll<Light>();
            int changed = 0;
            for (int i = 0; i < lights.Length; i++)
            {
                Light l = lights[i];
                if (l == null) continue;
                GameObject go = l.gameObject;
                if (go == null || go.scene != scene) continue;
                if (widePoint && l.type == LightType.Point && l.range > 20f && l.renderMode != LightRenderMode.ForceVertex)
                {
                    l.renderMode = LightRenderMode.ForceVertex;
                    changed++;
                }
                else if (is44 && l.type == LightType.Spot && l.range >= 50f && l.renderMode != LightRenderMode.ForceVertex)
                {
                    l.renderMode = LightRenderMode.ForceVertex;
                    changed++;
                }
            }
            if (changed > 0)
            {
                if (widePoint)
                    Debug.Log("MRB_PERF " + scene.name + ": set " + changed + " wide point lights (range>20) to ForceVertex");
                else
                    Debug.Log("MRB_PERF Level 4-4: set " + changed + " wide spotlights (range>=50) to ForceVertex");
            }
        }

        // The 8 shared Anime_PluieVitres_* rain-window sprites (used in Levels 7-4, 8-1, 8-2, 8-4, and 8-5)
        // have 2,810-3,090-triangle tight meshes drawn across up to four lit windows at once (~42k-50k
        // tris/frame on SGX543). Overriding them to 2-triangle [0..rect] quads on Vita collapses their
        // geometry and unlocks fused single-pass sprite-grid lighting; four faint right-edge texels
        // (alpha <= 77/255) on the extruded +1 px seam of frames 1-3 and 5-7 fall outside the rect quad
        // (validated on PC backbuffer capture: mean abs diff 0.0014 / 99.95% pixel-identical at 3200x1800).
        static readonly ushort[] s_QuadTriangles = new ushort[] { 0, 1, 2, 0, 2, 3 };

        static void SimplifyRainSprites(Scene scene)
        {
            Sprite[] sprites = Resources.FindObjectsOfTypeAll<Sprite>();
            Vector2[] quad = null;
            int simplified = 0;
            for (int i = 0; i < sprites.Length; i++)
            {
                Sprite sp = sprites[i];
                if (sp == null) continue;
                string name = sp.name;
                if (string.IsNullOrEmpty(name) || !name.StartsWith("Anime_PluieVitres_", StringComparison.Ordinal))
                    continue;
                Rect r = sp.rect;
                if (r.width <= 0f || r.height <= 0f) continue;
                Vector2[] verts = sp.vertices;
                if (verts == null || verts.Length <= 4) continue;
                if (quad == null) quad = new Vector2[4];
                quad[0] = new Vector2(0f, 0f);
                quad[1] = new Vector2(0f, r.height);
                quad[2] = new Vector2(r.width, r.height);
                quad[3] = new Vector2(r.width, 0f);
                sp.OverrideGeometry(quad, s_QuadTriangles);
                simplified++;
            }
            if (simplified > 0)
                Debug.Log("MRB_PERF " + scene.name + ": simplified " + simplified + " Anime_PluieVitres sprites to 2-tri quads");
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
            if (s_RendererCache.Count >= kMaxCacheEntries) s_RendererCache.Clear();
            s_RendererCache[id] = r;
            return r;
        }

        public static Renderer GetCachedRenderer(Component c)
        {
            if (c == null) return null;
            return GetCachedRenderer(c.gameObject);
        }

        // ---- Wave 2: MRB_PERF_ANIM_WRITES ----

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool AnimWritesEnabled()
        {
            return s_AnimWrites;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetAnimCache(ref MrbAnimCache cache)
        {
            cache.mask = 0;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void InvalidateAnimSpeed(ref MrbAnimCache cache)
        {
            cache.mask &= ~128;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetCharBool(Animator anim, int id, bool value, ref MrbAnimCache cache, int bit)
        {
            if (!s_AnimWrites)
            {
                anim.SetBool(id, value);
                return;
            }
            if ((cache.mask & bit) != 0 && ((cache.flags & bit) != 0) == value) return;
            anim.SetBool(id, value);
            cache.flags = value ? (cache.flags | bit) : (cache.flags & ~bit);
            cache.mask |= bit;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetCharThrow(Animator anim, int id, int value, ref MrbAnimCache cache)
        {
            if (!s_AnimWrites)
            {
                anim.SetInteger(id, value);
                return;
            }
            if ((cache.mask & 4) != 0 && cache.throwVal == value) return;
            anim.SetInteger(id, value);
            cache.throwVal = value;
            cache.mask |= 4;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetCharSpeed(Animator anim, int id, float value, ref MrbAnimCache cache)
        {
            if (!s_AnimWrites)
            {
                anim.SetFloat(id, value);
                return;
            }
            if ((cache.mask & 8) != 0 && FloatExactEqual(cache.speedVal, value)) return;
            anim.SetFloat(id, value);
            cache.speedVal = value;
            cache.mask |= 8;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetCharVelY(Animator anim, int id, float value, ref MrbAnimCache cache)
        {
            if (!s_AnimWrites)
            {
                anim.SetFloat(id, value);
                return;
            }
            if ((cache.mask & 16) != 0 && FloatExactEqual(cache.velYVal, value)) return;
            anim.SetFloat(id, value);
            cache.velYVal = value;
            cache.mask |= 16;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetCharLayerWeight(Animator anim, int layerIndex, float weight, ref MrbAnimCache cache)
        {
            if (!s_AnimWrites || (layerIndex != 0 && layerIndex != 1))
            {
                anim.SetLayerWeight(layerIndex, weight);
                return;
            }
            if (layerIndex == 0)
            {
                if ((cache.mask & 32) != 0 && FloatExactEqual(cache.layer0Val, weight)) return;
                anim.SetLayerWeight(0, weight);
                cache.layer0Val = weight;
                cache.mask |= 32;
            }
            else
            {
                if ((cache.mask & 64) != 0 && FloatExactEqual(cache.layer1Val, weight)) return;
                anim.SetLayerWeight(1, weight);
                cache.layer1Val = weight;
                cache.mask |= 64;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static float GetCharAnimSpeed(Animator anim, ref MrbAnimCache cache)
        {
            if (!s_AnimWrites) return anim.speed;
            if ((cache.mask & 128) != 0) return cache.animSpeedVal;
            float s = anim.speed;
            cache.animSpeedVal = s;
            cache.mask |= 128;
            return s;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetCharAnimSpeed(Animator anim, float value, ref MrbAnimCache cache)
        {
            if (!s_AnimWrites)
            {
                anim.speed = value;
                return;
            }
            if ((cache.mask & 128) != 0 && FloatExactEqual(cache.animSpeedVal, value)) return;
            anim.speed = value;
            cache.animSpeedVal = value;
            cache.mask |= 128;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetRendererSortingOrder(Renderer r, int order)
        {
            if (!s_AnimWrites || object.ReferenceEquals(r, null))
            {
                r.sortingOrder = order;
                return;
            }
            int id = r.GetInstanceID();
            int prev;
            if (s_SortingOrderCache.TryGetValue(id, out prev) && prev == order) return;
            r.sortingOrder = order;
            if (s_SortingOrderCache.Count >= kMaxCacheEntries) s_SortingOrderCache.Clear();
            s_SortingOrderCache[id] = order;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetOtherSprite(SpriteRenderer sr, Sprite sprite)
        {
            sr.sprite = sprite;
            int next = s_ExternalSpriteGen + 1;
            s_ExternalSpriteGen = next <= 0 ? 1 : next;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetAnimSprite(SpriteRenderer sr, Sprite sprite, ref Sprite lastSprite, ref int lastState)
        {
            if (!s_AnimWrites || lastState < 0)
            {
                sr.sprite = sprite;
                return;
            }
            if (lastState == 0 && !object.ReferenceEquals(sr, null) && !object.ReferenceEquals(sr.GetComponent<Animator>(), null))
            {
                lastState = -1;
                sr.sprite = sprite;
                return;
            }
            int gen = s_ExternalSpriteGen;
            if (lastState == gen && object.ReferenceEquals(lastSprite, sprite)) return;
            sr.sprite = sprite;
            lastSprite = sprite;
            lastState = gen;
        }

        // ---- Wave 2: MRB_PERF_UI_GUARDS ----

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetPlayerGuiCache(ref MrbPlayerGuiCache cache)
        {
            cache.valid = 0;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool ShouldSkipPlayerGuiRefresh(float life, float maxLife, float initWidth, Animator avatarAnim,
                                                      ref MrbPlayerGuiCache cache)
        {
            if (!s_UiGuards)
            {
                cache.valid = 0;
                return false;
            }
            byte av = (!object.ReferenceEquals(avatarAnim, null) && avatarAnim.isActiveAndEnabled) ? (byte)1 : (byte)0;
            if (cache.valid != 0 && cache.avatarActive == av &&
                FloatExactEqual(cache.life, life) && FloatExactEqual(cache.maxLife, maxLife) &&
                FloatExactEqual(cache.initWidth, initWidth))
                return true;
            cache.life = life;
            cache.maxLife = maxLife;
            cache.initWidth = initWidth;
            cache.avatarActive = av;
            cache.valid = 1;
            return false;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetSyringueCache(ref MrbSyringueCache cache)
        {
            cache.valid = 0;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool ShouldSkipSyringueUpdate(float drugQty, float drugMax, int nbSlots,
                                                    float initHeight, float initMaskY, float initPosY,
                                                    ref MrbSyringueCache cache)
        {
            if (!s_UiGuards)
            {
                cache.valid = 0;
                return false;
            }
            if (cache.valid != 0 && cache.nbSlots == nbSlots &&
                FloatExactEqual(cache.drugQty, drugQty) && FloatExactEqual(cache.drugMax, drugMax) &&
                FloatExactEqual(cache.initHeight, initHeight) && FloatExactEqual(cache.initMaskY, initMaskY) &&
                FloatExactEqual(cache.initPosY, initPosY))
                return true;
            cache.drugQty = drugQty;
            cache.drugMax = drugMax;
            cache.nbSlots = nbSlots;
            cache.initHeight = initHeight;
            cache.initMaskY = initMaskY;
            cache.initPosY = initPosY;
            cache.valid = 1;
            return false;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetTimerTextCache()
        {
            s_LastTimerMin = int.MinValue;
            s_LastTimerSec = int.MinValue;
            s_LastMinText = null;
            s_LastSecText = null;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        static string FormatTwoDigits(int v)
        {
            if ((uint)v < 60u) return s_TwoDigits[v];
            return ((v >= 10) ? string.Empty : "0") + v.ToString(CultureInfo.InvariantCulture);
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void UpdateTimerTexts(Text minText, Text secText, int min, int sec)
        {
            if (!s_UiGuards)
            {
                minText.text = ((min >= 10) ? string.Empty : "0") + min;
                secText.text = ((sec >= 10) ? string.Empty : "0") + sec;
                return;
            }
            if (min != s_LastTimerMin || !object.ReferenceEquals(minText, s_LastMinText))
            {
                minText.text = FormatTwoDigits(min);
                s_LastTimerMin = min;
                s_LastMinText = minText;
            }
            if (sec != s_LastTimerSec || !object.ReferenceEquals(secText, s_LastSecText))
            {
                secText.text = FormatTwoDigits(sec);
                s_LastTimerSec = sec;
                s_LastSecText = secText;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetScoreCache(ref MrbScoreCache cache)
        {
            cache.mask = 0;
            cache.scoreStr = null;
            cache.hitsStr = null;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool IsScoreTextDifferent(Text scoreText, int score, ref MrbScoreCache cache)
        {
            if (!s_UiGuards)
                return scoreText.text != score + string.Empty;
            string cur = scoreText.text;
            if ((cache.mask & 1) != 0 && cache.scoreVal == score && object.ReferenceEquals(cur, cache.scoreStr))
                return false;
            string want = score.ToString(CultureInfo.InvariantCulture);
            if (cur == want)
            {
                cache.scoreVal = score;
                cache.scoreStr = cur;
                cache.mask |= 1;
                return false;
            }
            return true;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetComboHitsText(Text scoreText, Text grayText, int nbHits, ref MrbScoreCache cache)
        {
            if (!s_UiGuards)
            {
                grayText.text = string.Empty;
                scoreText.text = nbHits + " HIT" + ((nbHits <= 1) ? string.Empty : "S");
                return;
            }
            string curGray = grayText.text;
            if (!string.IsNullOrEmpty(curGray))
                grayText.text = string.Empty;
            if ((cache.mask & 2) != 0 && cache.hitsVal == nbHits && object.ReferenceEquals(scoreText.text, cache.hitsStr))
                return;
            string s = ((uint)nbHits < (uint)s_HitStrings.Length)
                ? s_HitStrings[nbHits]
                : (nbHits.ToString(CultureInfo.InvariantCulture) + (nbHits <= 1 ? " HIT" : " HITS"));
            scoreText.text = s;
            cache.hitsVal = nbHits;
            cache.hitsStr = s;
            cache.mask |= 2;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetScoreHurry(Animator anim, int hash, bool hurry, ref MrbScoreCache cache)
        {
            if (!s_UiGuards)
            {
                if (anim.isInitialized) anim.SetBool(hash, hurry);
                return;
            }
            if ((cache.mask & 4) != 0 && (((cache.mask & 8) != 0) == hurry)) return;
            if (!anim.isInitialized)
            {
                cache.mask &= ~4;
                return;
            }
            anim.SetBool(hash, hurry);
            cache.mask = (cache.mask | 4) & ~8;
            if (hurry) cache.mask |= 8;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetAlphaCache(ref MrbAlphaCache cache)
        {
            cache.valid = 0;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetCanvasGroupAlpha(CanvasGroup cg, float alpha, ref MrbAlphaCache cache)
        {
            if (!s_UiGuards)
            {
                cg.alpha = alpha;
                return;
            }
            if (cache.valid != 0 && FloatExactEqual(cache.alpha, alpha)) return;
            cg.alpha = alpha;
            cache.alpha = alpha;
            cache.valid = 1;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetCanvasSortingOrder(Canvas c, int order)
        {
            if (!s_UiGuards || object.ReferenceEquals(c, null))
            {
                c.sortingOrder = order;
                return;
            }
            int id = c.GetInstanceID();
            int prev;
            if (s_CanvasSortOrderCache.TryGetValue(id, out prev) && prev == order) return;
            c.sortingOrder = order;
            if (s_CanvasSortOrderCache.Count >= kMaxCacheEntries) s_CanvasSortOrderCache.Clear();
            s_CanvasSortOrderCache[id] = order;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void InvalidateCanvasScalers()
        {
            s_CanvasScalerGen++;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void CheckScreenSize()
        {
            if (!s_UiGuards) return;
            int w = Screen.width;
            int h = Screen.height;
            if (w != s_LastScreenW || h != s_LastScreenH)
            {
                s_LastScreenW = w;
                s_LastScreenH = h;
                s_CanvasScalerGen++;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool ShouldRunCanvasScaler(ref int lastGen)
        {
            if (!s_UiGuards)
            {
                lastGen = 0;
                return true;
            }
            int gen = s_CanvasScalerGen;
            if (lastGen == gen) return false;
            lastGen = gen;
            return true;
        }

        // ---- Wave 2: MRB_PERF_AUDIO_IDLE ----

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool AudioIdleEnabled()
        {
            return s_AudioIdle;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static float GetAudioPitch(AudioSource src)
        {
            if (!s_AudioIdle || object.ReferenceEquals(src, null)) return src.pitch;
            int id = src.GetInstanceID();
            float p;
            if (s_AudioPitchCache.TryGetValue(id, out p)) return p;
            p = src.pitch;
            if (s_AudioPitchCache.Count >= kMaxCacheEntries) s_AudioPitchCache.Clear();
            s_AudioPitchCache[id] = p;
            return p;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetAudioPitch(AudioSource src, float value)
        {
            if (!s_AudioIdle || object.ReferenceEquals(src, null))
            {
                src.pitch = value;
                return;
            }
            int id = src.GetInstanceID();
            if (value >= -3f && value <= 3f)
            {
                float prev;
                if (s_AudioPitchCache.TryGetValue(id, out prev) && FloatExactEqual(prev, value)) return;
                src.pitch = value;
                if (s_AudioPitchCache.Count >= kMaxCacheEntries) s_AudioPitchCache.Clear();
                s_AudioPitchCache[id] = value;
            }
            else
            {
                s_AudioPitchCache.Remove(id);
                src.pitch = value;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetAudioVolume(AudioSource src, float value)
        {
            if (!s_AudioIdle || object.ReferenceEquals(src, null))
            {
                src.volume = value;
                return;
            }
            int id = src.GetInstanceID();
            if (value >= 0f && value <= 1f)
            {
                float prev;
                if (s_AudioVolumeCache.TryGetValue(id, out prev) && FloatExactEqual(prev, value)) return;
                src.volume = value;
                if (s_AudioVolumeCache.Count >= kMaxCacheEntries) s_AudioVolumeCache.Clear();
                s_AudioVolumeCache[id] = value;
            }
            else
            {
                s_AudioVolumeCache.Remove(id);
                src.volume = value;
            }
        }
        // On Vita (MRB_VITA_FAST_BERSERK, default ON on Vita / OFF on PC), skip enabling GlitchEffect during
        // Berserk when displacementMap is null (true in all 45 MRB scenes), avoiding an extra full-resolution
        // 960x540 render target pass (~2.83 ms GPU) while preserving ColorCorrectionRamp, LensDistortionBlur,
        // and GlitchEffect's exact shared UnityEngine.Random draws + own timer fields.
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool EnableBerserkGlitch(GlitchEffect g)
        {
            if (!s_VitaFastBerserk || (g != null && g.displacementMap != null))
            {
                s_SuppressedGlitchActive = false;
                s_SuppressedWasPaused = false;
                return true;
            }
            if (g != null)
            {
                s_SuppressedGlitch = g;
                s_SuppressedGlitchActive = true;
                s_SuppressedWasPaused = false;
            }
            return false;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ClearBerserkGlitch(GlitchEffect g)
        {
            if (object.ReferenceEquals(g, s_SuppressedGlitch) || s_SuppressedGlitch == null)
            {
                s_SuppressedGlitchActive = false;
                s_SuppressedWasPaused = false;
            }
        }

        // Runs at entry of CameraZoom.Update() so pause/unpause suppression happens at the exact same
        // update-order point as CameraZoom's own `was_glitch_enabled` / `glitch.enabled` logic (before
        // Player.Update can initiate a pause on the same frame).
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SyncBerserkGlitchPause(GlitchEffect g, float endTimer)
        {
            if (!s_SuppressedGlitchActive && !s_SuppressedWasPaused) return;
            if (!object.ReferenceEquals(g, s_SuppressedGlitch) || g == null || g.enabled)
            {
                s_SuppressedGlitchActive = false;
                s_SuppressedWasPaused = false;
                return;
            }
            if (GameManager.IsPaused())
            {
                if (s_SuppressedGlitchActive)
                {
                    s_SuppressedWasPaused = true;
                    s_SuppressedGlitchActive = false;
                }
                return;
            }
            if (s_SuppressedWasPaused)
            {
                s_SuppressedWasPaused = false;
                if ((endTimer > 0f || GameManager.berserk_playing) && g.displacementMap == null)
                    s_SuppressedGlitchActive = true;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static GlitchEffect GetSuppressedBerserkGlitch()
        {
            if (!s_SuppressedGlitchActive) return null;
            GlitchEffect g = s_SuppressedGlitch;
            if (g == null || g.enabled)
            {
                s_SuppressedGlitchActive = false;
                s_SuppressedWasPaused = false;
                return null;
            }
            int fc = Time.frameCount;
            if (s_SuppressedGlitchStepFrame == fc) return null;
            s_SuppressedGlitchStepFrame = fc;
            return g;
        }

        // Suppresses null-displacement GlitchEffect during CameraZoom.ActiveEndGame() on Vita
        // (MRB_VITA_FAST_ENDGAME, default ON on Vita / OFF on PC), saving a full-res 960x540 RT pass (~3.0 ms GPU)
        // while keeping RNG and timers stepped identically via Colorful.Wiggle.OnRenderImage.
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool EnableEndGameGlitch(GlitchEffect g)
        {
            if (!s_VitaFastEndgame || (g != null && g.displacementMap != null))
            {
                s_SuppressedGlitchActive = false;
                s_SuppressedWasPaused = false;
                return true;
            }
            if (g != null)
            {
                s_SuppressedGlitch = g;
                s_SuppressedGlitchActive = true;
                s_SuppressedWasPaused = false;
            }
            return false;
        }

        // On Vita (MRB_VITA_FAST_ENDGAME), drop SunshaftEffect to Low (240x135) with 2 radial blur iterations
        // (4 blur passes with vertex-interpolated UVs) and use Wiggle Simple mode during ActiveEndGame.
        public static void ApplyEndGameEffects(SunshaftEffect sun, Colorful.Wiggle wiggle)
        {
            if (!s_VitaFastEndgame) return;
            if (sun != null)
            {
                if (!s_EndGameSunSaved || !object.ReferenceEquals(s_EndGameSun, sun))
                {
                    s_EndGameSun = sun;
                    s_SavedSunRes = sun.resolution;
                    s_SavedSunIters = sun.radialBlurIterations;
                    s_EndGameSunSaved = true;
                }
                sun.resolution = SunshaftEffect.SunShaftsResolution.Low;
                if (sun.radialBlurIterations > 2) sun.radialBlurIterations = 2;
            }
            if (wiggle != null)
            {
                if (!s_EndGameWiggleSaved || !object.ReferenceEquals(s_EndGameWiggle, wiggle))
                {
                    s_EndGameWiggle = wiggle;
                    s_SavedWiggleMode = wiggle.Mode;
                    s_EndGameWiggleSaved = true;
                }
                wiggle.Mode = Colorful.Wiggle.Algorithm.Simple;
            }
        }

        public static void RestoreEndGameEffects(SunshaftEffect sun, Colorful.Wiggle wiggle)
        {
            if (s_EndGameSunSaved && sun != null && object.ReferenceEquals(s_EndGameSun, sun))
            {
                sun.resolution = s_SavedSunRes;
                sun.radialBlurIterations = s_SavedSunIters;
            }
            s_EndGameSun = null;
            s_EndGameSunSaved = false;

            if (s_EndGameWiggleSaved && wiggle != null && object.ReferenceEquals(s_EndGameWiggle, wiggle))
            {
                wiggle.Mode = s_SavedWiggleMode;
            }
            s_EndGameWiggle = null;
            s_EndGameWiggleSaved = false;
        }

        // Lossless neutral-RGBSplit skip (MRB_PERF_SKIP_RGBSPLIT, default ON on all targets):
        // when RGBSplit.Amount == 0f, OnRenderImage only runs Graphics.Blit(src, dst) (an extra 960x540 RT +
        // 1.50 ms full-screen BlitCopy on Vita). Keep rgb_split disabled while Amount == 0f and track logical
        // active state so CameraZoom.Update still advances Angle identically and re-enables immediately when Amount != 0f.
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SyncRgbSplit(Colorful.RGBSplit rgb, bool wanted)
        {
            InitEnv();
            if (!s_SkipNeutralRgbSplit || rgb == null)
            {
                s_RgbSplit = null;
                s_RgbSplitWanted = false;
                return;
            }
            s_RgbSplit = rgb;
            s_RgbSplitWanted = wanted;
            bool need = wanted && rgb.Amount != 0f;
            if (rgb.enabled != need) rgb.enabled = need;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SyncRgbSplitAmount(Colorful.RGBSplit rgb)
        {
            if (!s_SkipNeutralRgbSplit || rgb == null) return;
            if (!object.ReferenceEquals(rgb, s_RgbSplit))
            {
                if (!rgb.enabled) return;
                s_RgbSplit = rgb;
                s_RgbSplitWanted = true;
            }
            bool need = s_RgbSplitWanted && rgb.Amount != 0f;
            if (rgb.enabled != need) rgb.enabled = need;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool IsRgbSplitActive(Colorful.RGBSplit rgb)
        {
            if (rgb == null) return false;
            if (!s_SkipNeutralRgbSplit) return rgb.enabled;
            if (object.ReferenceEquals(rgb, s_RgbSplit) && s_RgbSplitWanted) return true;
            return rgb.enabled;
        }

        // Lossless BossBubble fast path (MRB_PERF_BUBBLE_FAST, default ON):
        // replaces the per-frame double rotation reset + Translate + 3x get_position dance (9 icalls/bubble/frame
        // and 2 redundant Box2D rotation syncs) with a single world position add and one-time Z rotation.
        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetBubbleCache(ref MrbBubbleCache cache)
        {
            cache.angleSet = 0;
            cache.orderSet = 0;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void UpdateBossBubble(Component self, Transform shadow, Vector3 moveDir, Vector2 moveSpeed,
                                            float moveAngle, float shadowDecal, ref MrbBubbleCache cache)
        {
            if (moveSpeed.x == 0f && moveSpeed.y == 0f) return;
            if (!s_BubbleFast)
            {
                float d = GameManager.delta;
                Transform t = self.transform;
                t.rotation = Quaternion.Euler(Vector3.zero);
                t.Translate(new Vector3(moveDir.x * moveSpeed.x * d, moveDir.y * moveSpeed.y * d, 0f));
                t.rotation = Quaternion.Euler(new Vector3(0f, 0f, moveAngle));
                Vector3 tp = t.position;
                shadow.transform.position = new Vector3(tp.x, tp.y - shadowDecal, 0f);
                return;
            }
            Transform tf = cache.tf;
            if (object.ReferenceEquals(tf, null))
            {
                tf = self.transform;
                cache.tf = tf;
            }
            float delta = GameManager.delta;
            Vector3 pos = tf.position;
            pos.x += moveDir.x * moveSpeed.x * delta;
            pos.y += moveDir.y * moveSpeed.y * delta;
            tf.position = pos;
            if (cache.angleSet == 0 || !FloatExactEqual(cache.lastAngle, moveAngle))
            {
                tf.rotation = Quaternion.Euler(new Vector3(0f, 0f, moveAngle));
                cache.lastAngle = moveAngle;
                cache.angleSet = 1;
            }
            if (!object.ReferenceEquals(shadow, null))
                shadow.position = new Vector3(pos.x, pos.y - shadowDecal, 0f);
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void UpdateBossBubbleSorting(Component self, SpriteRenderer sr, float shadowDecal,
                                                   ref MrbBubbleCache cache)
        {
            if (!s_BubbleFast)
            {
                sr.sortingOrder = (int)((self.transform.position.y - shadowDecal) * -100f);
                return;
            }
            Transform tf = cache.tf;
            if (object.ReferenceEquals(tf, null))
            {
                tf = self.transform;
                cache.tf = tf;
            }
            int order = (int)((tf.position.y - shadowDecal) * -100f);
            if (cache.orderSet != 0 && cache.lastOrder == order) return;
            sr.sortingOrder = order;
            cache.lastOrder = order;
            cache.orderSet = 1;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SyncFdzCollider(Component self, ref Collider2D cachedCol, bool active)
        {
            if (!s_FdzIdle) return;
            Collider2D col = cachedCol;
            if (object.ReferenceEquals(col, null))
            {
                col = self.GetComponent<Collider2D>();
                cachedCol = col;
                if (object.ReferenceEquals(col, null)) return;
            }
            if (col.enabled != active) col.enabled = active;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SyncHintVisible(RectTransform bubble, Image icon, bool visible, ref MrbHintCache cache)
        {
            if (!s_HintIdle || bubble == null) return;
            if (cache.cached == 0)
            {
                cache.bubbleImg = bubble.GetComponent<Image>();
                cache.bubbleLayout = bubble.GetComponent<LayoutGroup>();
                cache.cached = 1;
            }
            cache.icon = icon;
            if (visible)
            {
                cache.pendingDisable = 0;
                if (!object.ReferenceEquals(cache.bubbleLayout, null) && !cache.bubbleLayout.enabled)
                    cache.bubbleLayout.enabled = true;
                if (!object.ReferenceEquals(cache.bubbleImg, null) && !cache.bubbleImg.enabled)
                    cache.bubbleImg.enabled = true;
                if (icon != null && !icon.enabled)
                    icon.enabled = true;
            }
            else
            {
                // Defer disabling LayoutGroup/Image/icon by two FixedUpdate ticks (~1-2 frames) so the
                // natural CanvasUpdateRegistry layout pass (which reads Image as ILayoutElement) completes
                // identically while canvas_group.alpha == 0 before idle frames skip layout and mesh rebuilds.
                cache.pendingDisable = 2;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void TickHintIdle(ref MrbHintCache cache)
        {
            if (cache.pendingDisable == 0) return;
            if (--cache.pendingDisable > 0) return;
            if (!s_HintIdle) return;
            if (!object.ReferenceEquals(cache.bubbleLayout, null) && cache.bubbleLayout.enabled)
                cache.bubbleLayout.enabled = false;
            if (!object.ReferenceEquals(cache.bubbleImg, null) && cache.bubbleImg.enabled)
                cache.bubbleImg.enabled = false;
            if (!object.ReferenceEquals(cache.icon, null) && cache.icon.enabled)
                cache.icon.enabled = false;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ResetCorpseCache(ref MrbCorpseCache cache)
        {
            cache.settled = 0;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static bool ShouldSkipCorpseFixed(bool ejected, float slideSpeed, Rigidbody2D groundBody,
                                                 ref MrbCorpseCache cache)
        {
            if (!s_CorpseIdle || ejected || slideSpeed != 0f || groundBody == null)
            {
                cache.settled = 0;
                return false;
            }
            if (cache.settled == 0) return false;
            Transform gtf = cache.groundTf;
            if (object.ReferenceEquals(gtf, null))
            {
                gtf = groundBody.transform;
                cache.groundTf = gtf;
            }
            Vector3 gp = gtf.position;
            if (FloatExactEqual(gp.x, cache.posX) && FloatExactEqual(gp.y, cache.posY) && FloatExactEqual(gp.z, cache.posZ))
                return true;
            cache.settled = 0;
            return false;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void MarkCorpseFixedDone(bool ejected, float slideSpeed, Rigidbody2D groundBody,
                                               ref MrbCorpseCache cache)
        {
            if (!s_CorpseIdle || ejected || slideSpeed != 0f || groundBody == null)
            {
                cache.settled = 0;
                return;
            }
            Transform gtf = cache.groundTf;
            if (object.ReferenceEquals(gtf, null))
            {
                gtf = groundBody.transform;
                cache.groundTf = gtf;
            }
            Vector3 gp = gtf.position;
            cache.posX = gp.x;
            cache.posY = gp.y;
            cache.posZ = gp.z;
            cache.settled = 1;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void UpdateCorpseLate(Component self, SpriteRenderer sr, Rigidbody2D groundBody,
                                            ref MrbCorpseCache cache)
        {
            if (!s_CorpseIdle)
            {
                sr.sortingOrder = (int)((0f - groundBody.transform.position.y) * 100f);
                groundBody.transform.localScale = self.transform.localScale;
                return;
            }
            Transform gtf = cache.groundTf;
            if (object.ReferenceEquals(gtf, null))
            {
                gtf = groundBody.transform;
                cache.groundTf = gtf;
            }
            Transform stf = cache.selfTf;
            if (object.ReferenceEquals(stf, null))
            {
                stf = self.transform;
                cache.selfTf = stf;
            }
            float gy = (cache.settled != 0) ? cache.posY : gtf.position.y;
            int order = (int)((0f - gy) * 100f);
            if (cache.orderSet == 0 || cache.lastOrder != order)
            {
                sr.sortingOrder = order;
                cache.lastOrder = order;
                cache.orderSet = 1;
            }
            Vector3 s = stf.localScale;
            if (cache.scaleSet == 0 || !FloatExactEqual(cache.scaleX, s.x) ||
                !FloatExactEqual(cache.scaleY, s.y) || !FloatExactEqual(cache.scaleZ, s.z))
            {
                gtf.localScale = s;
                cache.scaleX = s.x;
                cache.scaleY = s.y;
                cache.scaleZ = s.z;
                cache.scaleSet = 1;
            }
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static Rigidbody2D GetWeaponBodyRb(Component self, Rigidbody2D cached)
        {
            if (s_WeaponIdle && !object.ReferenceEquals(cached, null))
                return cached;
            return self.GetComponent<Rigidbody2D>();
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void SetBodyPositionIfChanged(Transform tf, Vector3 pos)
        {
            if (!s_WeaponIdle)
            {
                tf.position = pos;
                return;
            }
            Vector3 cur = tf.position;
            if (FloatExactEqual(cur.x, pos.x) && FloatExactEqual(cur.y, pos.y) && FloatExactEqual(cur.z, pos.z))
                return;
            tf.position = pos;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static void ZeroVelocityIfMoving(Rigidbody2D rb, Vector2 zero)
        {
            if (!s_WeaponIdle)
            {
                rb.linearVelocity = zero;
                return;
            }
            Vector2 v = rb.linearVelocity;
            if (FloatExactEqual(v.x, zero.x) && FloatExactEqual(v.y, zero.y))
                return;
            rb.linearVelocity = zero;
        }

        [MethodImpl(MethodImplOptions.AggressiveInlining)]
        public static Transform GetCachedImpact1(Component self, ref MrbImpactCache cache)
        {
            if (!s_WeaponIdle)
                return self.transform.Find("Impact1");
            if (cache.checkedFlag == 0)
            {
                cache.impact1 = self.transform.Find("Impact1");
                cache.checkedFlag = 1;
            }
            return cache.impact1;
        }

        // Mirrors GlitchEffect.OnRenderImage's timer updates (in-place on GlitchEffect's own fields) and
        // UnityEngine.Random calls during LensDistortionBlur.OnRenderImage (same camera, same render pass)
        // so AI/gameplay RNG and later real GlitchEffect reactivations (e.g. ending cinematic) stay exact.
        public static void StepGlitchTimers(GlitchEffect g, ref float glitchup, ref float glitchdown, ref float flicker,
                                            ref float glitchupTime, ref float glitchdownTime, ref float flickerTime)
        {
            float intensity = g.intensity;
            float delta = GameManager.delta;
            glitchup += delta * intensity;
            glitchdown += delta * intensity;
            flicker += delta * intensity;
            if (flicker > flickerTime)
            {
                UnityEngine.Random.Range(-3f, 3f);
                flicker = 0f;
                flickerTime = UnityEngine.Random.value;
            }
            if (glitchup > glitchupTime)
            {
                if (UnityEngine.Random.value < 0.1f * intensity)
                    UnityEngine.Random.Range(0f, 1f);
                glitchup = 0f;
                glitchupTime = UnityEngine.Random.value / 10f;
            }
            if (glitchdown > glitchdownTime)
            {
                if (UnityEngine.Random.value < 0.1f * intensity)
                    UnityEngine.Random.Range(0f, 1f);
                glitchdown = 0f;
                glitchdownTime = UnityEngine.Random.value / 10f;
            }
            if ((double)UnityEngine.Random.value < 0.05 * (double)intensity)
            {
                float r0 = UnityEngine.Random.value;
                float r1 = UnityEngine.Random.value;
                float r2 = UnityEngine.Random.value;
                float r3 = UnityEngine.Random.value;
                if (r0 + r1 + r2 + r3 < -1f) flicker = 0f;
            }
        }
    }
}
