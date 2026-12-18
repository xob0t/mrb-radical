// MRB Phase 3 performance pass for Radical (C# 5, Mono.Cecil 0.10.0-beta6; run by Radical's repair driver).
//
// Runs on MRB.Game after Platform, Animators, and Play:
//   - Boot hook: Toolbox.Awake prepends MrbPerf.Boot() (P2b Vita Level 8-5 wide fire-light policy,
//     P7d Vita Time.maximumDeltaTime = 0.06f cap, sceneUnloaded cache clear).
//   - P9-BCG: CameraZoom.Awake / UpdateGamma and Colorful.BaseEffect.Start call MrbPerf.SyncBcg /
//     SyncBaseEffectStart to disable neutral Colorful.BrightnessContrastGamma (Brightness == 0,
//     Contrast == 0, Gamma == 1) and re-enable automatically when non-neutral.
//   - P7a: Pre-hashes constant-string Animator.SetBool/SetFloat/SetInteger/SetTrigger/ResetTrigger/
//     GetBool/GetFloat/GetInteger calls to their int-hash overloads (compile-time IEEE CRC-32),
//     rewrites constant-string AnimatorStateInfo.IsName to MrbPerf.StateIsHash(ref info, hash),
//     and caches constant-string LayerMask.NameToLayer via MrbPerf.CachedNameToLayer(slot, name).
//   - P7b: ParticleCheck.LateUpdate early-returns via MrbPerf.ShouldSkipParticleCheck when particleCount == 0.
//   - P7c: SpriteManager.Update / CheckSprites route GetComponent<Renderer>() through MrbPerf.GetCachedRenderer.
//   - Crowd CPU cuts (independently toggleable at runtime via MRB_PERF_* env vars):
//     - Pixel rounding: Toolbox.AdaptToPixelPerfect & ShadowMaker.Animate Math.Round(..., 2) -> MrbPerf.RoundPixel.
//     - Shadow materials: ShadowMaker.Awake / ChangeReflection .material -> MrbPerf.GetShadowMaterial / SetShadowMaterial.
//     - Enemy viewport: Enemy.UpdateAI computes Camera.main.WorldToViewportPoint lazily only on branches that read it.
//     - Quaternion & ShadowMaker fast paths: ShadowMaker.Animate Euler + unchanged-write skipping,
//       Character.LateUpdate eulerAngles.z == 180f -> MrbPerf.IsEulerZ180, Quaternion.Euler(Vector3.zero) -> MrbPerf.EulerZero.
//   - Wave 2 lossless CPU cuts (independently toggleable at runtime via MRB_PERF_* env vars):
//     - MRB_PERF_ANIM_WRITES: remaining Character.Animate Animator setters (Jump, Land, Throw, Speed,
//       Velocity vertical, SetLayerWeight), Character.anim.speed cache + CameraZoom invalidation,
//       Renderer.sortingOrder write-on-change, AnimatedSprite.Update sprite guard + lazy color read.
//     - MRB_PERF_UI_GUARDS: PlayerGUI.Refresh, Syringue.Update, Toolbox.UpdateGame timer text,
//       PlayerScore.Update score/combo text & Hurry, FadeInOut.Update alpha, Canvas.sortingOrder,
//       and UnityEngine.UI.CanvasScaler screen-unchanged guard.
//     - MRB_PERF_AUDIO_IDLE: AudioSource pitch/volume guards and GameManager.Update idle ambiances loop skip.
//   - Late-game lossless CPU cuts (independently toggleable at runtime via MRB_PERF_* env vars):
//     - MRB_PERF_FDZ_IDLE: FallDetectionZone Collider2D disabled while !can_hurt.
//     - MRB_PERF_HINT_IDLE: PlayerHint hidden BubbleHint LayoutGroup/Image/icon guard.
//     - MRB_PERF_CORPSE_IDLE: settled Corpse.FixedUpdate skip + guarded LateUpdate sortingOrder/localScale.
//     - MRB_PERF_WEAPON_IDLE: Weapon.CheckBottom/UpdateBoxes guards + Character.FixedUpdate Impact1 cache.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class Perf
{
    const string Compat = "MrbRadical";
    static readonly uint[] Crc32Table = BuildCrc32Table();

    static uint[] BuildCrc32Table()
    {
        var table = new uint[256];
        for (uint i = 0; i < 256; i++)
        {
            uint c = i;
            for (int k = 0; k < 8; k++)
                c = (c >> 1) ^ (0xedb88320u & (uint)(-(int)(c & 1u)));
            table[i] = c;
        }
        return table;
    }

    static int AnimatorStringToHash(string s)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(s);
        uint crc = 0xffffffffu;
        for (int i = 0; i < bytes.Length; i++)
            crc = Crc32Table[(crc ^ bytes[i]) & 0xff] ^ (crc >> 8);
        return unchecked((int)(crc ^ 0xffffffffu));
    }

    public static int Run(ModuleDefinition module, List<string> log, List<string> errors)
    {
        string asmName = module.Assembly.Name.Name;
        if (asmName != "MRB.Game" && asmName != "UnityEngine.UI") return 0;

        var changed = new HashSet<MethodDefinition>();
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var perfType = new TypeReference(Compat, "MrbPerf", module, scope);

        if (asmName == "UnityEngine.UI")
        {
            int u = HookCanvasScaler(module, perfType, changed, log, errors);
            PlatformStubs.CheckStacks(changed, "perf-ui", errors);
            return u;
        }

        int n = 0;
        var characterWrites = new Dictionary<string, List<Instruction>>();
        n += HookBoot(module, perfType, changed, log, errors);
        n += HookBcg(module, perfType, changed, log, errors);
        n += HookEnemyViewport(module, perfType, changed, log, errors);
        n += RewriteStringHashes(module, perfType, characterWrites, changed, log, errors);
        n += HookWallQueries(module, perfType, changed, log, errors);
        n += HookPixelRounding(module, perfType, changed, log, errors);
        n += HookShadowMaterials(module, perfType, changed, log, errors);
        n += HookQuaternionFast(module, perfType, scope, changed, log, errors);
        n += HookParticleCheck(module, perfType, changed, log, errors);
        n += HookSpriteManager(module, perfType, changed, log, errors);
        n += HookAnimWrites(module, perfType, scope, characterWrites, changed, log, errors);
        n += HookUiGuards(module, perfType, scope, changed, log, errors);
        n += HookAudioIdle(module, perfType, changed, log, errors);
        n += HookBerserkGlitch(module, perfType, changed, log, errors);
        n += HookEndGameEffects(module, perfType, changed, log, errors);
        n += HookNeutralRgbSplit(module, perfType, changed, log, errors);
        n += HookBossBubbleFast(module, perfType, scope, changed, log, errors);
        n += HookFdzIdle(module, perfType, changed, log, errors);
        n += HookHintIdle(module, perfType, scope, changed, log, errors);
        n += HookCorpseIdle(module, perfType, scope, changed, log, errors);
        n += HookWeaponAndImpactIdle(module, perfType, scope, changed, log, errors);

        PlatformStubs.CheckStacks(changed, "perf", errors);
        return n;
    }

    static int HookPixelRounding(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                 List<string> log, List<string> errors)
    {
        int count = 0;
        MethodReference wrapper = null;
        foreach (string name in new[] { "Toolbox", "ShadowMaker" })
        {
            string method = name == "Toolbox" ? "AdaptToPixelPerfect" : "Animate";
            int expected = name == "Toolbox" ? 2 : 3;
            var type = module.GetType(name);
            var m = type == null ? null : type.Methods.SingleOrDefault(x => x.Name == method);
            int found = 0;
            if (m != null && m.HasBody)
            {
                foreach (Instruction ins in m.Body.Instructions)
                {
                    var call = ins.Operand as MethodReference;
                    if (ins.OpCode != OpCodes.Call || call == null ||
                        call.FullName != "System.Double System.Math::Round(System.Double,System.Int32)" ||
                        ins.Previous == null || ins.Previous.OpCode != OpCodes.Ldc_I4_2)
                        continue;
                    if (wrapper == null)
                    {
                        wrapper = new MethodReference("RoundPixel", call.ReturnType, perfType) { HasThis = false };
                        foreach (var p in call.Parameters)
                            wrapper.Parameters.Add(new ParameterDefinition(p.ParameterType));
                    }
                    ins.Operand = wrapper;
                    changed.Add(m);
                    found++;
                }
            }
            if (found != expected)
                errors.Add("perf pixel rounding: expected " + expected + " in " + name + "." + method + ", found " + found);
            count += found;
        }
        log.Add("perf pixel rounding: " + count + " coordinate and shadow calls");
        return count;
    }

    static int HookShadowMaterials(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                   List<string> log, List<string> errors)
    {
        TypeDefinition sm = module.GetType("ShadowMaker");
        FieldDefinition srField = sm == null ? null : sm.Fields.SingleOrDefault(f => f.Name == "sprite_renderer");
        MethodDefinition awake = sm == null ? null : sm.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters && m.HasBody);
        MethodDefinition changeRefl = sm == null ? null : sm.Methods.SingleOrDefault(m => m.Name == "ChangeReflection" && m.Parameters.Count == 2 && m.HasBody);
        if (sm == null || srField == null || awake == null || changeRefl == null)
        {
            errors.Add("perf shadow mat: NO MATCH (ShadowMaker.Awake/ChangeReflection/sprite_renderer)");
            return 0;
        }

        int getCount = 0;
        MethodReference getMatRef = null;
        foreach (Instruction ins in awake.Body.Instructions)
        {
            var call = ins.Operand as MethodReference;
            if (ins.OpCode != OpCodes.Callvirt || call == null ||
                call.FullName != "UnityEngine.Material UnityEngine.Renderer::get_material()")
                continue;
            if (ins.Previous == null || ins.Previous.OpCode != OpCodes.Ldfld ||
                !ReferenceEquals(ins.Previous.Operand, srField))
            {
                errors.Add("perf shadow mat: unexpected get_material receiver in ShadowMaker.Awake");
                continue;
            }
            if (getMatRef == null)
            {
                getMatRef = new MethodReference("GetShadowMaterial", call.ReturnType, perfType) { HasThis = false };
                getMatRef.Parameters.Add(new ParameterDefinition(srField.FieldType));
            }
            ins.OpCode = OpCodes.Call;
            ins.Operand = getMatRef;
            changed.Add(awake);
            getCount++;
        }

        int setCount = 0;
        MethodReference setMatRef = null;
        foreach (Instruction ins in changeRefl.Body.Instructions)
        {
            var call = ins.Operand as MethodReference;
            if (ins.OpCode != OpCodes.Callvirt || call == null ||
                call.FullName != "System.Void UnityEngine.Renderer::set_material(UnityEngine.Material)")
                continue;
            if (setMatRef == null)
            {
                setMatRef = new MethodReference("SetShadowMaterial", module.TypeSystem.Void, perfType) { HasThis = false };
                setMatRef.Parameters.Add(new ParameterDefinition(srField.FieldType));
                setMatRef.Parameters.Add(new ParameterDefinition(call.Parameters[0].ParameterType));
            }
            ins.OpCode = OpCodes.Call;
            ins.Operand = setMatRef;
            changed.Add(changeRefl);
            setCount++;
        }

        if (getCount != 1 || setCount != 2)
            errors.Add("perf shadow mat: expected 1 get + 2 set, found " + getCount + " get + " + setCount + " set");
        log.Add("perf shadow mat: rewrote " + getCount + " get_material (Awake) + " + setCount + " set_material (ChangeReflection)");
        return getCount + setCount;
    }

    static bool IsCall(Instruction ins, string fullName)
    {
        if (ins == null || (ins.OpCode != OpCodes.Call && ins.OpCode != OpCodes.Callvirt)) return false;
        var mr = ins.Operand as MethodReference;
        return mr != null && mr.FullName == fullName;
    }

    static bool IsLdfld(Instruction ins, string fullName)
    {
        if (ins == null || (ins.OpCode != OpCodes.Ldfld && ins.OpCode != OpCodes.Ldflda)) return false;
        var fr = ins.Operand as FieldReference;
        return fr != null && fr.FullName == fullName;
    }

    static VariableDefinition GetLocVar(MethodBody body, Instruction ins)
    {
        if (ins == null) return null;
        var v = ins.Operand as VariableDefinition;
        if (v != null) return v;
        Code c = ins.OpCode.Code;
        if (c == Code.Ldloc_0 || c == Code.Stloc_0) return body.Variables[0];
        if (c == Code.Ldloc_1 || c == Code.Stloc_1) return body.Variables[1];
        if (c == Code.Ldloc_2 || c == Code.Stloc_2) return body.Variables[2];
        if (c == Code.Ldloc_3 || c == Code.Stloc_3) return body.Variables[3];
        return null;
    }

    static bool IsFloatConst(Instruction ins, float value)
    {
        return ins != null && ins.OpCode == OpCodes.Ldc_R4 && ins.Operand is float && (float)ins.Operand == value;
    }

    static bool IsIntConst(Instruction ins, int value)
    {
        if (ins == null) return false;
        Code c = ins.OpCode.Code;
        if (c == Code.Ldc_I4) return ins.Operand is int && (int)ins.Operand == value;
        if (c == Code.Ldc_I4_S) return ins.Operand is sbyte && (sbyte)ins.Operand == value;
        if (c == Code.Ldc_I4_M1) return value == -1;
        if (c == Code.Ldc_I4_0) return value == 0;
        if (c == Code.Ldc_I4_1) return value == 1;
        if (c == Code.Ldc_I4_2) return value == 2;
        if (c == Code.Ldc_I4_3) return value == 3;
        if (c == Code.Ldc_I4_4) return value == 4;
        if (c == Code.Ldc_I4_5) return value == 5;
        if (c == Code.Ldc_I4_6) return value == 6;
        if (c == Code.Ldc_I4_7) return value == 7;
        if (c == Code.Ldc_I4_8) return value == 8;
        return false;
    }

    static int HookEnemyViewport(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                 List<string> log, List<string> errors)
    {
        TypeDefinition enemy = module.GetType("Enemy");
        MethodDefinition m = enemy == null ? null : enemy.Methods.SingleOrDefault(x => x.Name == "UpdateAI" && !x.HasParameters && x.HasBody);
        if (m == null)
        {
            errors.Add("perf enemy viewport: NO MATCH (Enemy.UpdateAI)");
            return 0;
        }

        MethodBody body = m.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;

        var vpCalls = new List<int>();
        for (int i = 0; i < ins.Count; i++)
        {
            if (IsCall(ins[i], "UnityEngine.Vector3 UnityEngine.Camera::WorldToViewportPoint(UnityEngine.Vector3)"))
                vpCalls.Add(i);
        }
        if (vpCalls.Count != 1)
        {
            errors.Add("perf enemy viewport: expected 1 WorldToViewportPoint in Enemy.UpdateAI, found " + vpCalls.Count);
            return 0;
        }

        int ci = vpCalls[0];
        if (ci < 5 || ci + 1 >= ins.Count ||
            !IsCall(ins[ci - 5], "UnityEngine.Camera UnityEngine.Camera::get_main()") ||
            ins[ci - 4].OpCode != OpCodes.Ldarg_0 ||
            !IsLdfld(ins[ci - 3], "UnityEngine.GameObject Character::ground_box") ||
            !IsCall(ins[ci - 2], "UnityEngine.Transform UnityEngine.GameObject::get_transform()") ||
            !IsCall(ins[ci - 1], "UnityEngine.Vector3 UnityEngine.Transform::get_position()"))
        {
            errors.Add("perf enemy viewport: unexpected eager WorldToViewportPoint sequence in Enemy.UpdateAI");
            return 0;
        }

        VariableDefinition vpVar = GetLocVar(body, ins[ci + 1]);
        if (vpVar == null || vpVar.VariableType.FullName != "UnityEngine.Vector3")
        {
            errors.Add("perf enemy viewport: expected Vector3 stloc after WorldToViewportPoint");
            return 0;
        }
        var groundBoxField = (FieldReference)ins[ci - 3].Operand;

        // Collect EVERY instruction touching vpVar so we never miss a read.
        var vpUses = new List<int>();
        for (int i = 0; i < ins.Count; i++)
        {
            if (ReferenceEquals(GetLocVar(body, ins[i]), vpVar))
                vpUses.Add(i);
        }
        if (vpUses.Count != 7 || vpUses[0] != ci + 1)
        {
            errors.Add("perf enemy viewport: expected 7 uses of viewport local (1 store + 6 loads), found " + vpUses.Count);
            return 0;
        }

        // Site 1: if (vector2.y > 1f && !is_visible && hard_punched) { ForceDestroy(); return; }
        int s1 = vpUses[1];
        if (s1 != ci + 2 || s1 + 12 >= ins.Count ||
            !IsLdfld(ins[s1 + 1], "System.Single UnityEngine.Vector3::y") ||
            !IsFloatConst(ins[s1 + 2], 1f) ||
            ins[s1 + 3].OpCode != OpCodes.Ble_Un ||
            ins[s1 + 4].OpCode != OpCodes.Ldarg_0 ||
            !IsLdfld(ins[s1 + 5], "System.Boolean Character::is_visible") ||
            ins[s1 + 6].OpCode != OpCodes.Brtrue ||
            ins[s1 + 7].OpCode != OpCodes.Ldarg_0 ||
            !IsLdfld(ins[s1 + 8], "System.Boolean Character::hard_punched") ||
            ins[s1 + 9].OpCode != OpCodes.Brfalse ||
            !IsCall(ins[s1 + 11], "System.Void Character::ForceDestroy()") ||
            !ReferenceEquals(ins[s1 + 3].Operand, ins[s1 + 6].Operand) ||
            !ReferenceEquals(ins[s1 + 3].Operand, ins[s1 + 9].Operand))
        {
            errors.Add("perf enemy viewport: Site 1 mismatch in Enemy.UpdateAI");
            return 0;
        }
        Instruction s1Next = (Instruction)ins[s1 + 3].Operand;
        var isVisibleField = (FieldReference)ins[s1 + 5].Operand;
        var hardPunchedField = (FieldReference)ins[s1 + 8].Operand;

        // Site 2: else if (punched && (vector2.x > screen_limit || vector2.x < 1f - screen_limit) && !IsBoss())
        int s2 = vpUses[2];
        if (s2 < 3 || s2 + 14 >= ins.Count ||
            vpUses[3] != s2 + 5 ||
            ins[s2 - 3].OpCode != OpCodes.Ldarg_0 ||
            !IsLdfld(ins[s2 - 2], "System.Boolean Character::punched") ||
            ins[s2 - 1].OpCode != OpCodes.Brfalse ||
            !IsLdfld(ins[s2 + 1], "System.Single UnityEngine.Vector3::x") ||
            !IsLdfld(ins[s2 + 3], "System.Single Enemy::screen_limit") ||
            ins[s2 + 4].OpCode != OpCodes.Bgt ||
            !ReferenceEquals(ins[s2 + 4].Operand, ins[s2 + 12]) ||
            !IsLdfld(ins[s2 + 6], "System.Single UnityEngine.Vector3::x") ||
            ins[s2 + 11].OpCode != OpCodes.Ble_Un && ins[s2 + 11].OpCode != OpCodes.Bge_Un ||
            ins[s2 + 12].OpCode != OpCodes.Ldarg_0 ||
            !IsCall(ins[s2 + 13], "System.Boolean Character::IsBoss()") ||
            ins[s2 + 14].OpCode != OpCodes.Brtrue ||
            !ReferenceEquals(ins[s2 - 1].Operand, ins[s2 + 14].Operand))
        {
            errors.Add("perf enemy viewport: Site 2 mismatch in Enemy.UpdateAI");
            return 0;
        }
        Instruction s2Else = (Instruction)ins[s2 - 1].Operand;
        var isBossRef = (MethodReference)ins[s2 + 13].Operand;

        // Site 3: if (... && (vector2.x < 0f || vector2.x > 1f) && (anim_info.IsName("Idle") || anim_info.IsName("Walk")) && ai_type != CRAZY_KNIFE)
        int s3 = vpUses[4];
        if (s3 + 22 >= ins.Count ||
            vpUses[5] != s3 + 4 ||
            !IsLdfld(ins[s3 + 1], "System.Single UnityEngine.Vector3::x") ||
            !IsFloatConst(ins[s3 + 2], 0f) ||
            ins[s3 + 3].OpCode != OpCodes.Blt ||
            !ReferenceEquals(ins[s3 + 3].Operand, ins[s3 + 8]) ||
            !IsLdfld(ins[s3 + 5], "System.Single UnityEngine.Vector3::x") ||
            !IsFloatConst(ins[s3 + 6], 1f) ||
            ins[s3 + 7].OpCode != OpCodes.Ble_Un ||
            ins[s3 + 8].OpCode != OpCodes.Ldarg_0 ||
            !IsLdfld(ins[s3 + 9], "UnityEngine.AnimatorStateInfo Character::anim_info") ||
            ins[s3 + 10].OpCode != OpCodes.Ldstr || (string)ins[s3 + 10].Operand != "Idle" ||
            !IsCall(ins[s3 + 11], "System.Boolean UnityEngine.AnimatorStateInfo::IsName(System.String)") ||
            ins[s3 + 12].OpCode != OpCodes.Brtrue ||
            !ReferenceEquals(ins[s3 + 12].Operand, ins[s3 + 18]) ||
            ins[s3 + 13].OpCode != OpCodes.Ldarg_0 ||
            !IsLdfld(ins[s3 + 14], "UnityEngine.AnimatorStateInfo Character::anim_info") ||
            ins[s3 + 15].OpCode != OpCodes.Ldstr || (string)ins[s3 + 15].Operand != "Walk" ||
            !IsCall(ins[s3 + 16], "System.Boolean UnityEngine.AnimatorStateInfo::IsName(System.String)") ||
            ins[s3 + 17].OpCode != OpCodes.Brfalse ||
            ins[s3 + 18].OpCode != OpCodes.Ldarg_0 ||
            !IsLdfld(ins[s3 + 19], "AI/Type Enemy::ai_type") ||
            !IsIntConst(ins[s3 + 20], 55) ||
            ins[s3 + 21].OpCode != OpCodes.Beq ||
            !ReferenceEquals(ins[s3 + 7].Operand, ins[s3 + 17].Operand) ||
            !ReferenceEquals(ins[s3 + 7].Operand, ins[s3 + 21].Operand))
        {
            errors.Add("perf enemy viewport: Site 3 mismatch in Enemy.UpdateAI");
            return 0;
        }
        Instruction s3Else = (Instruction)ins[s3 + 7].Operand;
        int s3ElseIdx = ins.IndexOf(s3Else);
        if (vpUses[6] <= s3 + 21 || vpUses[6] >= s3ElseIdx)
        {
            errors.Add("perf enemy viewport: 6th viewport read not inside Site 3 body");
            return 0;
        }

        // Capture instruction anchors before mutating the list.
        Instruction vpStart = ins[ci - 5];
        Instruction vpStore = ins[ci + 1];
        Instruction s1Anchor = ins[s1];
        Instruction[] s1Remove = new[] { ins[s1 + 4], ins[s1 + 5], ins[s1 + 6], ins[s1 + 7], ins[s1 + 8], ins[s1 + 9] };
        Instruction s2Anchor = ins[s2];
        Instruction s3Anchor = ins[s3];
        Instruction s3Blt = ins[s3 + 3];
        Instruction s3Body = ins[s3 + 22];
        var animInfoField = (FieldReference)ins[s3 + 9].Operand;
        var isNameRef = (MethodReference)ins[s3 + 11].Operand;
        var aiTypeField = (FieldReference)ins[s3 + 19].Operand;
        Instruction[] s3Remove = new Instruction[14];
        for (int k = 0; k < 14; k++) s3Remove[k] = ins[s3 + 8 + k];

        var hasVp = new VariableDefinition(module.TypeSystem.Boolean);
        body.Variables.Add(hasVp);
        body.InitLocals = true;

        var deadVpEnabled = new MethodReference("DeadViewportEnabled", module.TypeSystem.Boolean, perfType) { HasThis = false };
        var ensureVp = new MethodReference("EnsureViewport", module.TypeSystem.Void, perfType) { HasThis = false };
        ensureVp.Parameters.Add(new ParameterDefinition(new ByReferenceType(vpVar.VariableType)));
        ensureVp.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Boolean)));
        ensureVp.Parameters.Add(new ParameterDefinition(groundBoxField.FieldType));

        ILProcessor il = body.GetILProcessor();

        // 1) Site 3: check ai_type != 55 and (IsName("Idle") || IsName("Walk")) before EnsureViewport + V_8.x test.
        Instruction ensure3 = il.Create(OpCodes.Ldloca, vpVar);
        var s3Added = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, aiTypeField),
            il.Create(OpCodes.Ldc_I4_S, (sbyte)55),
            il.Create(OpCodes.Beq, s3Else),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldflda, animInfoField),
            il.Create(OpCodes.Ldstr, "Idle"),
            il.Create(OpCodes.Call, isNameRef),
            il.Create(OpCodes.Brtrue, ensure3),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldflda, animInfoField),
            il.Create(OpCodes.Ldstr, "Walk"),
            il.Create(OpCodes.Call, isNameRef),
            il.Create(OpCodes.Brfalse, s3Else),
            ensure3,
            il.Create(OpCodes.Ldloca, hasVp),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, groundBoxField),
            il.Create(OpCodes.Call, ensureVp),
        };
        foreach (Instruction x in s3Added) il.InsertBefore(s3Anchor, x);
        Retarget(body, s3Anchor, s3Added[0]);
        s3Blt.Operand = s3Body;
        foreach (Instruction x in s3Remove) il.Remove(x);

        // 2) Site 2: check !IsBoss() then EnsureViewport right before V_8.x test (already guarded by punched).
        var s2Added = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Call, isBossRef),
            il.Create(OpCodes.Brtrue, s2Else),
            il.Create(OpCodes.Ldloca, vpVar),
            il.Create(OpCodes.Ldloca, hasVp),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, groundBoxField),
            il.Create(OpCodes.Call, ensureVp),
        };
        foreach (Instruction x in s2Added) il.InsertBefore(s2Anchor, x);
        Retarget(body, s2Anchor, s2Added[0]);

        // 3) Site 1: check !is_visible && hard_punched BEFORE EnsureViewport + V_8.y > 1f test.
        var s1Added = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, isVisibleField),
            il.Create(OpCodes.Brtrue, s1Next),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, hardPunchedField),
            il.Create(OpCodes.Brfalse, s1Next),
            il.Create(OpCodes.Ldloca, vpVar),
            il.Create(OpCodes.Ldloca, hasVp),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, groundBoxField),
            il.Create(OpCodes.Call, ensureVp),
        };
        foreach (Instruction x in s1Added) il.InsertBefore(s1Anchor, x);
        Retarget(body, s1Anchor, s1Added[0]);
        foreach (Instruction x in s1Remove) il.Remove(x);

        // 4) Eager site: skip WorldToViewportPoint when DeadViewportEnabled() is true; when false, run eagerly and set hasVp = true.
        var eagerPrefix = new[]
        {
            il.Create(OpCodes.Ldc_I4_0),
            il.Create(OpCodes.Stloc, hasVp),
            il.Create(OpCodes.Call, deadVpEnabled),
            il.Create(OpCodes.Brtrue, s1Added[0]),
        };
        foreach (Instruction x in eagerPrefix) il.InsertBefore(vpStart, x);
        Retarget(body, vpStart, eagerPrefix[0]);
        il.InsertAfter(vpStore, il.Create(OpCodes.Stloc, hasVp));
        il.InsertAfter(vpStore, il.Create(OpCodes.Ldc_I4_1));

        changed.Add(m);
        log.Add("perf enemy viewport: guarded Enemy.UpdateAI WorldToViewportPoint lazily across all 3 use sites (6 reads)");
        return 1;
    }

    static int HookQuaternionFast(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                                  HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        int total = 0;
        total += HookShadowMakerFast(module, perfType, compatScope, changed, log, errors);
        total += HookCharacterLateUpdateEuler(module, perfType, changed, log, errors);
        total += HookEulerZero(module, perfType, changed, log, errors);
        return total;
    }

    static int HookShadowMakerFast(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                                   HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition sm = module.GetType("ShadowMaker");
        if (sm == null)
        {
            errors.Add("perf quat shadow: NO MATCH (ShadowMaker)");
            return 0;
        }
        FieldDefinition srField = sm.Fields.SingleOrDefault(f => f.Name == "sprite_renderer");
        FieldDefinition reflField = sm.Fields.SingleOrDefault(f => f.Name == "reflection_renderer");
        MethodDefinition animate = sm.Methods.SingleOrDefault(m => m.Name == "Animate" && m.Parameters.Count == 5 && m.HasBody);
        MethodDefinition init = sm.Methods.SingleOrDefault(m => m.Name == "Init" && m.Parameters.Count == 1 && m.HasBody);
        MethodDefinition changeRefl = sm.Methods.SingleOrDefault(m => m.Name == "ChangeReflection" && m.Parameters.Count == 2 && m.HasBody);
        if (srField == null || reflField == null || animate == null || init == null || changeRefl == null)
        {
            errors.Add("perf quat shadow: missing ShadowMaker fields/methods");
            return 0;
        }

        // Add private [NotSerialized] MrbShadowCache mrbShadowCache field to ShadowMaker.
        var cacheType = new TypeReference(Compat, "MrbShadowCache", module, compatScope, true);
        var cacheField = new FieldDefinition("mrbShadowCache", FieldAttributes.Private | FieldAttributes.NotSerialized, cacheType);
        sm.Fields.Add(cacheField);

        var cacheByRef = new ByReferenceType(cacheType);
        var resetCache = new MethodReference("ResetShadowCache", module.TypeSystem.Void, perfType) { HasThis = false };
        resetCache.Parameters.Add(new ParameterDefinition(cacheByRef));

        // Invalidate cache in Init, ChangeReflection, and OnEnable.
        MethodDefinition onEnable = sm.Methods.SingleOrDefault(m => m.Name == "OnEnable" && !m.HasParameters);
        if (onEnable == null)
        {
            onEnable = new MethodDefinition("OnEnable", MethodAttributes.Private | MethodAttributes.HideBySig, module.TypeSystem.Void);
            var eil = onEnable.Body.GetILProcessor();
            eil.Append(eil.Create(OpCodes.Ldarg_0));
            eil.Append(eil.Create(OpCodes.Ldflda, cacheField));
            eil.Append(eil.Create(OpCodes.Call, resetCache));
            eil.Append(eil.Create(OpCodes.Ret));
            sm.Methods.Add(onEnable);
            changed.Add(onEnable);
        }
        else if (onEnable.HasBody)
        {
            PrependShadowReset(onEnable, cacheField, resetCache);
            changed.Add(onEnable);
        }
        PrependShadowReset(init, cacheField, resetCache);
        changed.Add(init);
        PrependShadowReset(changeRefl, cacheField, resetCache);
        changed.Add(changeRefl);

        MethodBody body = animate.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;

        ParameterDefinition spriteParam = animate.Parameters[0];
        ParameterDefinition dirParam = animate.Parameters[2];
        ParameterDefinition rotParam = animate.Parameters[3];
        ParameterDefinition scaleParam = animate.Parameters[4];
        TypeReference quatType = rotParam.ParameterType;
        TypeReference vec3Type = scaleParam.ParameterType;
        TypeReference srType = srField.FieldType;
        TypeReference compType = null;
        FieldReference vec3XField = null;

        // Locate reflection_renderer boundary (only ShadowType writes before this use mrbShadowCache).
        Instruction reflIns = null;
        for (int i = 0; i < ins.Count; i++)
        {
            if (ins[i].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i].Operand, reflField))
            {
                reflIns = ins[i];
                break;
            }
        }
        if (reflIns == null)
        {
            errors.Add("perf quat shadow: NO MATCH (reflection_renderer anchor in ShadowMaker.Animate)");
            return 0;
        }

        // Build helper references.
        var rot284Ref = new MethodReference("ShadowLocalRotation284", quatType, perfType) { HasThis = false };
        rot284Ref.Parameters.Add(new ParameterDefinition(quatType));

        var rot288Ref = new MethodReference("ShadowLocalRotation288", quatType, perfType) { HasThis = false };
        rot288Ref.Parameters.Add(new ParameterDefinition(quatType));
        rot288Ref.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        rot288Ref.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));

        var rotReflRef = new MethodReference("ShadowReflectionRotation", quatType, perfType) { HasThis = false };
        rotReflRef.Parameters.Add(new ParameterDefinition(quatType));
        rotReflRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));

        ILProcessor il = body.GetILProcessor();

        // 1) Replace the 3x Quaternion.Euler(284f, rot.eulerAngles.y, rot.eulerAngles.z) blocks.
        int count284 = 0;
        for (int i = 0; i + 11 < ins.Count; i++)
        {
            if (!IsFloatConst(ins[i], 284f)) continue;
            if (ins[i + 1].OpCode == OpCodes.Ldarga_S && ReferenceEquals(ins[i + 1].Operand, rotParam) &&
                IsCall(ins[i + 2], "UnityEngine.Vector3 UnityEngine.Quaternion::get_eulerAngles()") &&
                GetLocVar(body, ins[i + 3]) != null &&
                ReferenceEquals(GetLocVar(body, ins[i + 4]), GetLocVar(body, ins[i + 3])) &&
                IsLdfld(ins[i + 5], "System.Single UnityEngine.Vector3::y") &&
                ins[i + 6].OpCode == OpCodes.Ldarga_S && ReferenceEquals(ins[i + 6].Operand, rotParam) &&
                IsCall(ins[i + 7], "UnityEngine.Vector3 UnityEngine.Quaternion::get_eulerAngles()") &&
                GetLocVar(body, ins[i + 8]) != null &&
                ReferenceEquals(GetLocVar(body, ins[i + 9]), GetLocVar(body, ins[i + 8])) &&
                IsLdfld(ins[i + 10], "System.Single UnityEngine.Vector3::z") &&
                IsCall(ins[i + 11], "UnityEngine.Quaternion UnityEngine.Quaternion::Euler(System.Single,System.Single,System.Single)"))
            {
                Instruction anchor = ins[i];
                Instruction[] old = new Instruction[12];
                for (int k = 0; k < 12; k++) old[k] = ins[i + k];
                Instruction loadRot = il.Create(OpCodes.Ldarg, rotParam);
                Instruction callRot = il.Create(OpCodes.Call, rot284Ref);
                il.InsertBefore(anchor, loadRot);
                il.InsertBefore(anchor, callRot);
                Retarget(body, anchor, loadRot);
                foreach (Instruction x in old) il.Remove(x);
                count284++;
                i += 1;
            }
        }

        // 2) Replace the 1x Quaternion.Euler(288f, rot.eulerAngles.y, ...) block (WEAPON).
        int count288 = 0;
        for (int i = 0; i + 24 < ins.Count; i++)
        {
            if (!IsFloatConst(ins[i], 288f)) continue;
            if (ins[i + 1].OpCode == OpCodes.Ldarga_S && ReferenceEquals(ins[i + 1].Operand, rotParam) &&
                IsCall(ins[i + 2], "UnityEngine.Vector3 UnityEngine.Quaternion::get_eulerAngles()") &&
                IsLdfld(ins[i + 5], "System.Single UnityEngine.Vector3::y") &&
                ins[i + 6].OpCode == OpCodes.Ldarg_3 &&
                ins[i + 7].OpCode == OpCodes.Conv_R4 &&
                ins[i + 8].OpCode == OpCodes.Ldarga_S && ReferenceEquals(ins[i + 8].Operand, scaleParam) &&
                IsLdfld(ins[i + 9], "System.Single UnityEngine.Vector3::x") &&
                ins[i + 10].OpCode == OpCodes.Bne_Un &&
                IsFloatConst(ins[i + 11], 360f) &&
                IsCall(ins[i + 13], "UnityEngine.Vector3 UnityEngine.Quaternion::get_eulerAngles()") &&
                IsLdfld(ins[i + 16], "System.Single UnityEngine.Vector3::z") &&
                ins[i + 17].OpCode == OpCodes.Sub &&
                ins[i + 18].OpCode == OpCodes.Br &&
                IsCall(ins[i + 20], "UnityEngine.Vector3 UnityEngine.Quaternion::get_eulerAngles()") &&
                IsLdfld(ins[i + 23], "System.Single UnityEngine.Vector3::z") &&
                IsCall(ins[i + 24], "UnityEngine.Quaternion UnityEngine.Quaternion::Euler(System.Single,System.Single,System.Single)"))
            {
                vec3XField = (FieldReference)ins[i + 9].Operand;
                Instruction anchor = ins[i];
                Instruction[] old = new Instruction[25];
                for (int k = 0; k < 25; k++) old[k] = ins[i + k];
                Instruction loadRot = il.Create(OpCodes.Ldarg, rotParam);
                il.InsertBefore(anchor, loadRot);
                il.InsertBefore(anchor, il.Create(OpCodes.Ldarg, dirParam));
                il.InsertBefore(anchor, il.Create(OpCodes.Ldarga, scaleParam));
                il.InsertBefore(anchor, il.Create(OpCodes.Ldfld, vec3XField));
                il.InsertBefore(anchor, il.Create(OpCodes.Call, rot288Ref));
                Retarget(body, anchor, loadRot);
                foreach (Instruction x in old) il.Remove(x);
                count288++;
                break;
            }
        }

        // 3) Replace the 1x reflection_renderer Quaternion.Euler(e.x, e.y, dir_x * e.z) block.
        int countRefl = 0;
        int reflIdx = ins.IndexOf(reflIns);
        for (int i = reflIdx; i + 16 < ins.Count; i++)
        {
            VariableDefinition eVar = GetLocVar(body, ins[i + 2]);
            if (ins[i].OpCode == OpCodes.Ldarga_S && ReferenceEquals(ins[i].Operand, rotParam) &&
                IsCall(ins[i + 1], "UnityEngine.Vector3 UnityEngine.Quaternion::get_eulerAngles()") &&
                eVar != null &&
                ReferenceEquals(GetLocVar(body, ins[i + 6]), eVar) &&
                IsLdfld(ins[i + 7], "System.Single UnityEngine.Vector3::x") &&
                ReferenceEquals(GetLocVar(body, ins[i + 8]), eVar) &&
                IsLdfld(ins[i + 9], "System.Single UnityEngine.Vector3::y") &&
                ins[i + 10].OpCode == OpCodes.Ldarg_3 &&
                ins[i + 11].OpCode == OpCodes.Conv_R4 &&
                ReferenceEquals(GetLocVar(body, ins[i + 12]), eVar) &&
                IsLdfld(ins[i + 13], "System.Single UnityEngine.Vector3::z") &&
                ins[i + 14].OpCode == OpCodes.Mul &&
                IsCall(ins[i + 15], "UnityEngine.Quaternion UnityEngine.Quaternion::Euler(System.Single,System.Single,System.Single)"))
            {
                // Verify eVar has no other uses.
                int eUses = 0;
                for (int k = 0; k < ins.Count; k++)
                    if (ReferenceEquals(GetLocVar(body, ins[k]), eVar)) eUses++;
                if (eUses != 4)
                {
                    errors.Add("perf quat shadow: unexpected reflection euler local uses: " + eUses);
                    break;
                }
                Instruction[] oldHead = new[] { ins[i], ins[i + 1], ins[i + 2] };
                Instruction keepFirst = ins[i + 3];
                Instruction[] oldTail = new Instruction[10];
                for (int k = 0; k < 10; k++) oldTail[k] = ins[i + 6 + k];
                Instruction tailAnchor = oldTail[0];
                Instruction loadRot = il.Create(OpCodes.Ldarg, rotParam);
                il.InsertBefore(tailAnchor, loadRot);
                il.InsertBefore(tailAnchor, il.Create(OpCodes.Ldarg, dirParam));
                il.InsertBefore(tailAnchor, il.Create(OpCodes.Call, rotReflRef));
                Retarget(body, oldHead[0], keepFirst);
                Retarget(body, tailAnchor, loadRot);
                foreach (Instruction x in oldHead) il.Remove(x);
                foreach (Instruction x in oldTail) il.Remove(x);
                countRefl++;
                break;
            }
        }

        // 4) Rewrite unchanged-write-skipping setters before reflection_renderer.
        reflIdx = ins.IndexOf(reflIns);
        int getTfCount = 0;
        for (int i = 0; i < reflIdx; i++)
        {
            if (IsCall(ins[i], "UnityEngine.Transform UnityEngine.Component::get_transform()"))
            {
                if (i == 0 || ins[i - 1].OpCode != OpCodes.Ldarg_0)
                {
                    errors.Add("perf quat shadow: unexpected get_transform receiver in ShadowMaker.Animate");
                    continue;
                }
                compType = ((MethodReference)ins[i].Operand).DeclaringType;
                ins[i].OpCode = OpCodes.Nop;
                ins[i].Operand = null;
                getTfCount++;
            }
        }
        if (compType == null)
        {
            errors.Add("perf quat shadow: failed to resolve UnityEngine.Component type");
            return 0;
        }

        var setSpriteRef = new MethodReference("SetShadowSprite", module.TypeSystem.Void, perfType) { HasThis = false };
        setSpriteRef.Parameters.Add(new ParameterDefinition(srType));
        setSpriteRef.Parameters.Add(new ParameterDefinition(spriteParam.ParameterType));
        setSpriteRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var setFlipXRef = new MethodReference("SetShadowFlipX", module.TypeSystem.Void, perfType) { HasThis = false };
        setFlipXRef.Parameters.Add(new ParameterDefinition(srType));
        setFlipXRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));
        setFlipXRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var setPosRef = new MethodReference("SetShadowLocalPos", module.TypeSystem.Void, perfType) { HasThis = false };
        setPosRef.Parameters.Add(new ParameterDefinition(compType));
        setPosRef.Parameters.Add(new ParameterDefinition(vec3Type));
        setPosRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var setRotRef = new MethodReference("SetShadowLocalRot", module.TypeSystem.Void, perfType) { HasThis = false };
        setRotRef.Parameters.Add(new ParameterDefinition(compType));
        setRotRef.Parameters.Add(new ParameterDefinition(quatType));
        setRotRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var setScaleRef = new MethodReference("SetShadowLocalScale", module.TypeSystem.Void, perfType) { HasThis = false };
        setScaleRef.Parameters.Add(new ParameterDefinition(compType));
        setScaleRef.Parameters.Add(new ParameterDefinition(vec3Type));
        setScaleRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        int cSprite = 0, cFlipX = 0, cPos = 0, cRot = 0, cScale = 0;
        var setterTargets = new List<Tuple<Instruction, MethodReference>>();
        for (int i = 0; i < reflIdx; i++)
        {
            Instruction cur = ins[i];
            if (IsCall(cur, "System.Void UnityEngine.SpriteRenderer::set_sprite(UnityEngine.Sprite)"))
            { setterTargets.Add(Tuple.Create(cur, setSpriteRef)); cSprite++; }
            else if (IsCall(cur, "System.Void UnityEngine.SpriteRenderer::set_flipX(System.Boolean)"))
            { setterTargets.Add(Tuple.Create(cur, setFlipXRef)); cFlipX++; }
            else if (IsCall(cur, "System.Void UnityEngine.Transform::set_localPosition(UnityEngine.Vector3)"))
            { setterTargets.Add(Tuple.Create(cur, setPosRef)); cPos++; }
            else if (IsCall(cur, "System.Void UnityEngine.Transform::set_localRotation(UnityEngine.Quaternion)"))
            { setterTargets.Add(Tuple.Create(cur, setRotRef)); cRot++; }
            else if (IsCall(cur, "System.Void UnityEngine.Transform::set_localScale(UnityEngine.Vector3)"))
            { setterTargets.Add(Tuple.Create(cur, setScaleRef)); cScale++; }
        }
        foreach (var pair in setterTargets)
        {
            Instruction callIns = pair.Item1;
            Instruction loadThis = il.Create(OpCodes.Ldarg_0);
            il.InsertBefore(callIns, loadThis);
            Retarget(body, callIns, loadThis);
            il.InsertBefore(callIns, il.Create(OpCodes.Ldflda, cacheField));
            callIns.OpCode = OpCodes.Call;
            callIns.Operand = pair.Item2;
        }

        if (count284 != 3 || count288 != 1 || countRefl != 1 ||
            getTfCount != 9 || cSprite != 1 || cFlipX != 2 || cPos != 4 || cRot != 4 || cScale != 1)
        {
            errors.Add("perf quat shadow: count mismatch (284=" + count284 + ", 288=" + count288 +
                       ", refl=" + countRefl + ", getTf=" + getTfCount + ", sprite=" + cSprite +
                       ", flipX=" + cFlipX + ", pos=" + cPos + ", rot=" + cRot + ", scale=" + cScale + ")");
        }
        changed.Add(animate);
        log.Add("perf quat shadow: rewrote " + count284 + "x284 + " + count288 + "x288 + " + countRefl +
                "xRefl Euler and " + setterTargets.Count + " cached ShadowMaker.Animate setters (9 get_transform elided)");
        return count284 + count288 + countRefl + setterTargets.Count;
    }

    static void PrependShadowReset(MethodDefinition method, FieldDefinition cacheField, MethodReference resetCache)
    {
        ILProcessor il = method.Body.GetILProcessor();
        Instruction first = method.Body.Instructions[0];
        Instruction ldThis = il.Create(OpCodes.Ldarg_0);
        il.InsertBefore(first, ldThis);
        Retarget(method.Body, first, ldThis);
        il.InsertBefore(first, il.Create(OpCodes.Ldflda, cacheField));
        il.InsertBefore(first, il.Create(OpCodes.Call, resetCache));
    }

    static int HookCharacterLateUpdateEuler(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                            List<string> log, List<string> errors)
    {
        TypeDefinition ch = module.GetType("Character");
        MethodDefinition m = ch == null ? null : ch.Methods.SingleOrDefault(x => x.Name == "LateUpdate" && !x.HasParameters && x.HasBody);
        if (m == null)
        {
            errors.Add("perf quat char: NO MATCH (Character.LateUpdate)");
            return 0;
        }

        MethodBody body = m.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;
        ILProcessor il = body.GetILProcessor();

        int found = 0;
        for (int i = 0; i + 8 < ins.Count; i++)
        {
            if (!IsCall(ins[i], "UnityEngine.Quaternion UnityEngine.Transform::get_rotation()")) continue;
            VariableDefinition qVar = GetLocVar(body, ins[i + 1]);
            VariableDefinition eVar = GetLocVar(body, ins[i + 4]);
            if (qVar == null || eVar == null) continue;
            if (!ReferenceEquals(GetLocVar(body, ins[i + 2]), qVar)) continue;
            if (!IsCall(ins[i + 3], "UnityEngine.Vector3 UnityEngine.Quaternion::get_eulerAngles()")) continue;
            if (!ReferenceEquals(GetLocVar(body, ins[i + 5]), eVar)) continue;
            if (!IsLdfld(ins[i + 6], "System.Single UnityEngine.Vector3::z")) continue;
            if (!IsFloatConst(ins[i + 7], 180f)) continue;
            if (ins[i + 8].OpCode != OpCodes.Bne_Un) continue;

            // Verify qVar and eVar have no other uses.
            int qUses = 0, eUses = 0;
            for (int k = 0; k < ins.Count; k++)
            {
                if (ReferenceEquals(GetLocVar(body, ins[k]), qVar)) qUses++;
                if (ReferenceEquals(GetLocVar(body, ins[k]), eVar)) eUses++;
            }
            if (qUses != 2 || eUses != 2) continue;

            var getRot = (MethodReference)ins[i].Operand;
            var is180 = new MethodReference("IsEulerZ180", module.TypeSystem.Boolean, perfType) { HasThis = false };
            is180.Parameters.Add(new ParameterDefinition(getRot.ReturnType));

            Instruction target = (Instruction)ins[i + 8].Operand;
            Instruction anchor = ins[i + 1];
            Instruction[] old = new Instruction[8];
            for (int k = 0; k < 8; k++) old[k] = ins[i + 1 + k];

            Instruction callIs180 = il.Create(OpCodes.Call, is180);
            il.InsertBefore(anchor, callIs180);
            il.InsertBefore(anchor, il.Create(OpCodes.Brfalse, target));
            Retarget(body, anchor, callIs180);
            foreach (Instruction x in old) il.Remove(x);

            changed.Add(m);
            found++;
        }

        if (found != 1)
            errors.Add("perf quat char: expected 1 eulerAngles.z == 180f in Character.LateUpdate, found " + found);
        log.Add("perf quat char: rewrote " + found + " Character.LateUpdate eulerAngles.z == 180f -> MrbPerf.IsEulerZ180");
        return found;
    }

    static int HookEulerZero(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                             List<string> log, List<string> errors)
    {
        int total = 0;
        int updateBoxes = 0;
        MethodReference eulerZero = null;

        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody || m.Body.Instructions.Count < 2) continue;
                var ins = m.Body.Instructions;

                // Quick scan before building target set.
                bool any = false;
                for (int i = 1; i < ins.Count; i++)
                {
                    if (IsCall(ins[i], "UnityEngine.Quaternion UnityEngine.Quaternion::Euler(UnityEngine.Vector3)") &&
                        IsCall(ins[i - 1], "UnityEngine.Vector3 UnityEngine.Vector3::get_zero()"))
                    {
                        any = true;
                        break;
                    }
                }
                if (!any) continue;

                var targets = new HashSet<Instruction>();
                for (int i = 0; i < ins.Count; i++)
                {
                    var tgt = ins[i].Operand as Instruction;
                    if (tgt != null) targets.Add(tgt);
                    var tgts = ins[i].Operand as Instruction[];
                    if (tgts != null)
                        for (int j = 0; j < tgts.Length; j++) targets.Add(tgts[j]);
                }
                if (m.Body.HasExceptionHandlers)
                {
                    foreach (ExceptionHandler eh in m.Body.ExceptionHandlers)
                    {
                        if (eh.TryStart != null) targets.Add(eh.TryStart);
                        if (eh.TryEnd != null) targets.Add(eh.TryEnd);
                        if (eh.HandlerStart != null) targets.Add(eh.HandlerStart);
                        if (eh.HandlerEnd != null) targets.Add(eh.HandlerEnd);
                        if (eh.FilterStart != null) targets.Add(eh.FilterStart);
                    }
                }

                bool mod = false;
                for (int i = 1; i < ins.Count; i++)
                {
                    if (!IsCall(ins[i], "UnityEngine.Quaternion UnityEngine.Quaternion::Euler(UnityEngine.Vector3)")) continue;
                    if (!IsCall(ins[i - 1], "UnityEngine.Vector3 UnityEngine.Vector3::get_zero()")) continue;
                    if (targets.Contains(ins[i])) continue;

                    if (eulerZero == null)
                    {
                        var mr = (MethodReference)ins[i].Operand;
                        eulerZero = new MethodReference("EulerZero", mr.ReturnType, perfType) { HasThis = false };
                    }
                    ins[i - 1].OpCode = OpCodes.Nop;
                    ins[i - 1].Operand = null;
                    ins[i].OpCode = OpCodes.Call;
                    ins[i].Operand = eulerZero;
                    mod = true;
                    total++;
                    if (t.FullName == "Character" && m.Name == "UpdateBoxes") updateBoxes++;
                }
                if (mod) changed.Add(m);
            }
        }

        if (updateBoxes != 1 || total == 0)
            errors.Add("perf euler zero: expected 1 in Character.UpdateBoxes (got " + updateBoxes + "), total=" + total);
        log.Add("perf euler zero: rewrote " + total + " Quaternion.Euler(Vector3.zero) calls (" + updateBoxes + " in Character.UpdateBoxes)");
        return total;
    }

    // Restrict the hook to the two wall recovery probes in each fixed step.
    // In particular, never filter combat or movement queries against dynamic objects.
    static int HookWallQueries(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                               List<string> log, List<string> errors)
    {
        int count = 0;
        MethodReference wrapper = null;
        foreach (string name in new[] { "Character", "Weapon" })
        {
            TypeDefinition type = module.GetType(name);
            MethodDefinition m = type == null ? null : type.Methods.SingleOrDefault(x => x.Name == "FixedUpdate" && !x.HasParameters);
            int found = 0;
            if (m != null && m.HasBody)
            {
                foreach (Instruction ins in m.Body.Instructions)
                {
                    var call = ins.Operand as MethodReference;
                    if (ins.OpCode != OpCodes.Call || call == null || call.FullName !=
                        "System.Int32 UnityEngine.Physics2D::LinecastNonAlloc(UnityEngine.Vector2,UnityEngine.Vector2,UnityEngine.RaycastHit2D[],System.Int32)")
                        continue;
                    // The bottom probe can reuse the sync from the top probe.
                    // Fail the repair if the expected masks or their order change.
                    var layer = ins.Previous;
                    while (layer != null && layer.OpCode != OpCodes.Ldstr && layer.OpCode != OpCodes.Ldfld)
                        layer = layer.Previous;
                    if (layer == null || layer.OpCode != OpCodes.Ldstr ||
                        (string)layer.Operand != (found == 0 ? "WallTop" : "WallBottom"))
                        errors.Add("perf wall queries: unexpected recovery mask in " + name + ".FixedUpdate");
                    if (wrapper == null)
                    {
                        wrapper = new MethodReference("WallLinecast", call.ReturnType, perfType) { HasThis = false };
                        foreach (var p in call.Parameters)
                            wrapper.Parameters.Add(new ParameterDefinition(p.ParameterType));
                    }
                    ins.Operand = wrapper;
                    changed.Add(m);
                    found++;
                }
            }
            if (found != 2) errors.Add("perf wall queries: expected 2 in " + name + ".FixedUpdate, found " + found);
            count += found;
        }
        log.Add("perf wall queries: " + count + " wall recovery checks");
        return count;
    }

    static int HookBoot(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                        List<string> log, List<string> errors)
    {
        TypeDefinition tb = module.GetType("Toolbox");
        MethodDefinition awake = tb == null ? null : tb.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters);
        if (awake == null || !awake.HasBody)
        {
            errors.Add("perf boot: NO MATCH (Toolbox.Awake)");
            return 0;
        }
        var boot = new MethodReference("Boot", module.TypeSystem.Void, perfType) { HasThis = false };
        ILProcessor il = awake.Body.GetILProcessor();
        Instruction first = awake.Body.Instructions[0];
        Instruction call = il.Create(OpCodes.Call, boot);
        il.InsertBefore(first, call);
        Retarget(awake.Body, first, call);
        changed.Add(awake);
        log.Add("perf boot: Toolbox.Awake starts with MrbPerf.Boot");
        return 1;
    }

    static int HookBcg(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                       List<string> log, List<string> errors)
    {
        TypeDefinition cz = module.GetType("CameraZoom");
        TypeDefinition bcgType = module.GetType("Colorful.BrightnessContrastGamma");
        TypeDefinition baseFx = module.GetType("Colorful.BaseEffect");
        FieldDefinition bcgField = cz == null ? null : cz.Fields.SingleOrDefault(f => f.Name == "bcg");
        MethodDefinition czAwake = cz == null ? null : cz.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters);
        MethodDefinition czGamma = cz == null ? null : cz.Methods.SingleOrDefault(m => m.Name == "UpdateGamma" && !m.HasParameters);
        MethodDefinition baseStart = baseFx == null ? null : baseFx.Methods.SingleOrDefault(m => m.Name == "Start" && !m.HasParameters);
        if (cz == null || bcgType == null || baseFx == null || bcgField == null ||
            czAwake == null || !czAwake.HasBody || czGamma == null || !czGamma.HasBody ||
            baseStart == null || !baseStart.HasBody)
        {
            errors.Add("perf bcg: NO MATCH (CameraZoom.Awake/UpdateGamma/bcg or Colorful.BaseEffect.Start)");
            return 0;
        }

        var syncBcg = new MethodReference("SyncBcg", module.TypeSystem.Void, perfType) { HasThis = false };
        syncBcg.Parameters.Add(new ParameterDefinition(bcgType));
        syncBcg.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));

        InsertBeforeReturns(czAwake, il => new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, bcgField),
            il.Create(OpCodes.Ldc_I4_0),
            il.Create(OpCodes.Call, syncBcg),
        });
        changed.Add(czAwake);

        InsertBeforeReturns(czGamma, il => new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, bcgField),
            il.Create(OpCodes.Ldc_I4_1),
            il.Create(OpCodes.Call, syncBcg),
        });
        changed.Add(czGamma);

        var syncBase = new MethodReference("SyncBaseEffectStart", module.TypeSystem.Void, perfType) { HasThis = false };
        syncBase.Parameters.Add(new ParameterDefinition(baseFx));
        InsertBeforeReturns(baseStart, il => new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Call, syncBase),
        });
        changed.Add(baseStart);

        log.Add("perf bcg: hooked CameraZoom.Awake, CameraZoom.UpdateGamma, Colorful.BaseEffect.Start -> MrbPerf.SyncBcg");
        return 3;
    }

    static void InsertBeforeReturns(MethodDefinition m, Func<ILProcessor, Instruction[]> make)
    {
        ILProcessor il = m.Body.GetILProcessor();
        List<Instruction> rets = m.Body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToList();
        foreach (Instruction ret in rets)
        {
            Instruction[] added = make(il);
            foreach (Instruction ins in added)
                il.InsertBefore(ret, ins);
            Retarget(m.Body, ret, added[0]);
        }
    }

    static readonly HashSet<string> AnimTwoArg = new HashSet<string> { "SetBool", "SetFloat", "SetInteger" };
    static readonly HashSet<string> AnimOneArg = new HashSet<string> { "GetBool", "GetFloat", "GetInteger", "SetTrigger", "ResetTrigger" };

    static readonly string[] DamageFlags = { "StateArmor", "StateDefault", "StateDamaged1", "StateDamaged2", "StateDamaged3" };
    static readonly string[] Wave2CharParams = { "Jump", "Land", "Throw", "Speed", "Velocity vertical" };

    static int RewriteStringHashes(ModuleDefinition module, TypeReference perfType,
                                   Dictionary<string, List<Instruction>> characterWrites, HashSet<MethodDefinition> changed,
                                   List<string> log, List<string> errors)
    {
        int animSetCount = 0, animGetCount = 0, stateIsNameCount = 0, layerCount = 0;
        var layerSlots = new Dictionary<string, int>(StringComparer.Ordinal);
        MethodReference cachedNameToLayer = null;
        MethodReference stateIsHash = null;

        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody || m.Body.Instructions.Count == 0) continue;

                // Quick scan before computing stack depths.
                bool interesting = false;
                foreach (Instruction ins in m.Body.Instructions)
                {
                    if (ins.OpCode != OpCodes.Call && ins.OpCode != OpCodes.Callvirt) continue;
                    var mr = ins.Operand as MethodReference;
                    if (mr == null || mr.Parameters.Count < 1 || mr.Parameters[0].ParameterType.FullName != "System.String") continue;
                    string dt = mr.DeclaringType.FullName;
                    if (dt == "UnityEngine.Animator" || dt == "UnityEngine.AnimatorStateInfo" || dt == "UnityEngine.LayerMask")
                    {
                        interesting = true;
                        break;
                    }
                }
                if (!interesting) continue;

                var body = m.Body;
                var insList = body.Instructions;
                int count = insList.Count;
                var indexOf = new Dictionary<Instruction, int>(count);
                for (int i = 0; i < count; i++) indexOf[insList[i]] = i;

                int[] depth;
                bool[] isTarget;
                bool depthOk = ComputeStackDepths(body, indexOf, out depth, out isTarget);

                // Collect LayerMask rewrites separately so indexOf stays valid during the loop.
                var layerSites = new List<Tuple<Instruction, Instruction, int>>();
                bool mod = false;

                for (int i = 0; i < count; i++)
                {
                    Instruction ins = insList[i];
                    if (ins.OpCode != OpCodes.Call && ins.OpCode != OpCodes.Callvirt) continue;
                    var mr = ins.Operand as MethodReference;
                    if (mr == null || mr.Parameters.Count < 1 || mr.Parameters[0].ParameterType.FullName != "System.String") continue;
                    string dt = mr.DeclaringType.FullName;

                    // 1-arg calls where the string literal is the immediate predecessor.
                    if (i > 0 && !isTarget[i] && insList[i - 1].OpCode == OpCodes.Ldstr && insList[i - 1].Operand is string)
                    {
                        Instruction strIns = insList[i - 1];
                        string s = (string)strIns.Operand;

                        if (dt == "UnityEngine.AnimatorStateInfo" && mr.Name == "IsName" && mr.Parameters.Count == 1)
                        {
                            if (stateIsHash == null)
                            {
                                stateIsHash = new MethodReference("StateIsHash", module.TypeSystem.Boolean, perfType) { HasThis = false };
                                stateIsHash.Parameters.Add(new ParameterDefinition(new ByReferenceType(mr.DeclaringType)));
                                stateIsHash.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
                            }
                            strIns.OpCode = OpCodes.Ldc_I4;
                            strIns.Operand = AnimatorStringToHash(s);
                            ins.OpCode = OpCodes.Call;
                            ins.Operand = stateIsHash;
                            stateIsNameCount++;
                            mod = true;
                            continue;
                        }

                        if (dt == "UnityEngine.Animator" && mr.Parameters.Count == 1 && AnimOneArg.Contains(mr.Name))
                        {
                            var intMr = new MethodReference(mr.Name, mr.ReturnType, mr.DeclaringType) { HasThis = mr.HasThis };
                            intMr.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
                            strIns.OpCode = OpCodes.Ldc_I4;
                            strIns.Operand = AnimatorStringToHash(s);
                            ins.Operand = intMr;
                            animGetCount++;
                            mod = true;
                            continue;
                        }

                        if (dt == "UnityEngine.LayerMask" && mr.Name == "NameToLayer" && mr.Parameters.Count == 1)
                        {
                            int slot;
                            if (!layerSlots.TryGetValue(s, out slot))
                            {
                                slot = layerSlots.Count;
                                layerSlots[s] = slot;
                            }
                            layerSites.Add(Tuple.Create(strIns, ins, slot));
                            continue;
                        }
                    }

                    // 2-arg Animator.SetBool/SetFloat/SetInteger(string, T)
                    if (depthOk && dt == "UnityEngine.Animator" && mr.Parameters.Count == 2 && AnimTwoArg.Contains(mr.Name) && depth[i] >= 3)
                    {
                        int want = depth[i] - 2;
                        int producer = FindUniqueStringArg(body, insList, indexOf, depth, isTarget, i, want);
                        if (producer >= 0)
                        {
                            Instruction strIns = insList[producer];
                            string s = (string)strIns.Operand;
                            var intMr = new MethodReference(mr.Name, mr.ReturnType, mr.DeclaringType) { HasThis = mr.HasThis };
                            intMr.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
                            intMr.Parameters.Add(new ParameterDefinition(mr.Parameters[1].ParameterType));
                            strIns.OpCode = OpCodes.Ldc_I4;
                            strIns.Operand = AnimatorStringToHash(s);
                            ins.Operand = intMr;
                            bool damage = DamageFlags.Contains(s);
                            bool wave2 = Wave2CharParams.Contains(s);
                            if (t.FullName == "Character" && m.Name == "Animate" && !m.HasParameters &&
                                (mr.Name == "SetBool" || mr.Name == "SetInteger" || damage || wave2))
                            {
                                List<Instruction> sites;
                                if (!characterWrites.TryGetValue(s, out sites))
                                    characterWrites.Add(s, sites = new List<Instruction>());
                                sites.Add(ins);
                            }
                            else if (damage && !(t.FullName == "Character" && m.Name == "EjectArmor" && !m.HasParameters))
                                errors.Add("perf character: unexpected writer of " + s + " in " + m.FullName);
                            else if (wave2)
                                errors.Add("perf anim-writes: unexpected writer of " + s + " in " + m.FullName);
                            animSetCount++;
                            mod = true;
                        }
                    }
                }

                if (layerSites.Count > 0)
                {
                    if (cachedNameToLayer == null)
                    {
                        cachedNameToLayer = new MethodReference("CachedNameToLayer", module.TypeSystem.Int32, perfType) { HasThis = false };
                        cachedNameToLayer.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
                        cachedNameToLayer.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
                    }
                    ILProcessor il = body.GetILProcessor();
                    foreach (var site in layerSites)
                    {
                        Instruction strIns = site.Item1;
                        Instruction callIns = site.Item2;
                        Instruction loadSlot = il.Create(OpCodes.Ldc_I4, site.Item3);
                        il.InsertBefore(strIns, loadSlot);
                        Retarget(body, strIns, loadSlot);
                        callIns.OpCode = OpCodes.Call;
                        callIns.Operand = cachedNameToLayer;
                        layerCount++;
                        mod = true;
                    }
                }

                if (mod) changed.Add(m);
            }
        }

        CacheCharacterWrites(module, perfType, characterWrites, changed, log, errors);
        if (animSetCount == 0 || stateIsNameCount == 0 || layerCount == 0)
            errors.Add("perf hashes: unexpected zero count (animSet=" + animSetCount + ", stateIsName=" + stateIsNameCount + ", layer=" + layerCount + ")");
        log.Add("perf hashes: rewrote " + animSetCount + " Animator.Set*(str->int), " + animGetCount +
                " Animator.Get/Trigger(str->int), " + stateIsNameCount + " AnimatorStateInfo.IsName->StateIsHash, " +
                layerCount + " LayerMask.NameToLayer (" + layerSlots.Count + " unique layers)");
        return (animSetCount + animGetCount + stateIsNameCount + layerCount) > 0 ? 1 : 0;
    }

    // Animate writes the five binary damage weights on two mutually exclusive paths.
    // EjectArmor also writes two of them. Keep those rare writes unconditional and
    // invalidate the same mask before them. Leave triggers and other floats alone.
    // MRB gets its Animator on the Character itself. Animate checks a nonzero current
    // state before these writes. No independent Animator disable, controller swap,
    // rebind outside Start or animation curve writes these parameters in this build.
    static void CacheCharacterWrites(ModuleDefinition module, TypeReference perfType,
                                     Dictionary<string, List<Instruction>> writes, HashSet<MethodDefinition> changed,
                                     List<string> log, List<string> errors)
    {
        string[] names = new[] {
            "Grounded", "Combo", "Punch", "Hited", "Struck", "Punched", "Ejected", "Bounce",
            "Focus", "Grab", "Catched", "CatchedBack", "CatchedUp", "Run", "Dash", "Pick",
            "Block", "Special", "Berserk", "Invulnerability", "Charge", "Life", "Slide"
        }.Concat(DamageFlags).ToArray();
        TypeDefinition character = module.GetType("Character");
        Func<string, MethodDefinition> find = name => character == null ? null :
            character.Methods.SingleOrDefault(m => m.Name == name && !m.HasParameters && m.HasBody);
        var animate = find("Animate");
        var start = find("Start");
        var disable = find("OnDisable");
        var eject = find("EjectArmor");
        if (animate == null || start == null || disable == null || eject == null || names.Length > 32)
        {
            errors.Add("perf character: expected Character.Animate, Start, OnDisable, EjectArmor and at most 32 parameters");
            return;
        }
        foreach (string name in names)
        {
            List<Instruction> sites;
            bool damage = DamageFlags.Contains(name);
            if (!writes.TryGetValue(name, out sites) || sites.Count != (damage ? 2 : 1) ||
                (damage && sites.Any(site => ((MethodReference)site.Operand).Name != "SetFloat")))
            {
                errors.Add("perf character: unexpected Animate setters for " + name);
                return;
            }
        }

        // Keep the shadows on each character. A separate validity bit handles the first
        // write (including zero), conditional Slide writes and reactivation of pooled actors.
        Func<string, FieldDefinition> addField = name => {
            var f = new FieldDefinition("mrbAnim" + name, FieldAttributes.Private | FieldAttributes.NotSerialized,
                                        module.TypeSystem.Int32);
            character.Fields.Add(f);
            return f;
        };
        var known = addField("Known");
        var flags = addField("Flags");
        foreach (var method in new[] { start, disable, eject })
        {
            var entry = method.Body.GetILProcessor();
            var first = method.Body.Instructions[0];
            var reset = entry.Create(OpCodes.Ldarg_0);
            entry.InsertBefore(first, reset);
            Retarget(method.Body, first, reset);
            entry.InsertBefore(first, entry.Create(OpCodes.Ldc_I4_0));
            entry.InsertBefore(first, entry.Create(OpCodes.Stfld, known));
            changed.Add(method);
        }

        Repairs.Cleanup.LongBranches(animate.Body);
        var il = animate.Body.GetILProcessor();
        var wrappers = new Dictionary<string, MethodReference>();
        for (int i = 0; i < names.Length; i++)
        {
            var sites = writes[names[i]];
            var setter = (MethodReference)sites[0].Operand;
            var previous = setter.Name == "SetInteger" ? addField(names[i]) : flags;
            MethodReference wrapper;
            if (!wrappers.TryGetValue(setter.Name, out wrapper))
            {
                wrapper = new MethodReference(setter.Name + "IfChanged", module.TypeSystem.Void, perfType) { HasThis = false };
                wrapper.Parameters.Add(new ParameterDefinition(setter.DeclaringType));
                foreach (var arg in setter.Parameters) wrapper.Parameters.Add(new ParameterDefinition(arg.ParameterType));
                wrapper.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Int32)));
                wrapper.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Int32)));
                wrapper.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
                wrappers.Add(setter.Name, wrapper);
            }

            foreach (var call in sites)
            {
                var first = il.Create(OpCodes.Ldarg_0);
                il.InsertBefore(call, first);
                Retarget(animate.Body, call, first);
                il.InsertBefore(call, il.Create(OpCodes.Ldflda, known));
                il.InsertBefore(call, il.Create(OpCodes.Ldarg_0));
                il.InsertBefore(call, il.Create(OpCodes.Ldflda, previous));
                il.InsertBefore(call, il.Create(OpCodes.Ldc_I4, 1 << i));
                call.OpCode = OpCodes.Call;
                call.Operand = wrapper;
            }
        }
        changed.Add(animate);
        log.Add("perf character: " + names.Length + " discrete Animate parameters write on change");
    }

    static int FindUniqueStringArg(MethodBody body, Mono.Collections.Generic.Collection<Instruction> insList,
                                   Dictionary<Instruction, int> indexOf, int[] depth, bool[] isTarget,
                                   int callIdx, int wantDepth)
    {
        // Walk back from callIdx - 1 to find k where depth[k] == wantDepth and every instruction in (k, callIdx) has depth >= wantDepth + 1.
        int k = -1;
        for (int j = callIdx - 1; j >= 0; j--)
        {
            if (depth[j] < wantDepth) return -1;
            if (depth[j] == wantDepth)
            {
                k = j;
                break;
            }
        }
        if (k < 0) return -1;
        Instruction cand = insList[k];
        if (cand.OpCode != OpCodes.Ldstr || !(cand.Operand is string)) return -1;
        if (k + 1 < insList.Count && depth[k + 1] != wantDepth + 1) return -1;

        // Verify no exception handler begins inside (k, callIdx].
        if (body.HasExceptionHandlers)
        {
            foreach (ExceptionHandler eh in body.ExceptionHandlers)
            {
                int hs = eh.HandlerStart != null ? indexOf[eh.HandlerStart] : -1;
                int fs = eh.FilterStart != null ? indexOf[eh.FilterStart] : -1;
                if ((hs > k && hs <= callIdx) || (fs > k && fs <= callIdx)) return -1;
            }
        }

        // Verify no branch from outside [k, callIdx) targets any instruction in (k, callIdx].
        for (int j = 0; j < insList.Count; j++)
        {
            if (j >= k && j < callIdx) continue;
            Instruction ins = insList[j];
            var target = ins.Operand as Instruction;
            if (target != null)
            {
                int ti = indexOf[target];
                if (ti > k && ti <= callIdx) return -1;
            }
            var targets = ins.Operand as Instruction[];
            if (targets != null)
            {
                for (int t = 0; t < targets.Length; t++)
                {
                    int ti = indexOf[targets[t]];
                    if (ti > k && ti <= callIdx) return -1;
                }
            }
        }
        return k;
    }

    static bool ComputeStackDepths(MethodBody body, Dictionary<Instruction, int> indexOf,
                                   out int[] depth, out bool[] isTarget)
    {
        var insList = body.Instructions;
        int n = insList.Count;
        depth = new int[n];
        isTarget = new bool[n];
        for (int i = 0; i < n; i++) depth[i] = int.MinValue;

        var queue = new Queue<int>();
        depth[0] = 0;
        queue.Enqueue(0);

        if (body.HasExceptionHandlers)
        {
            foreach (ExceptionHandler eh in body.ExceptionHandlers)
            {
                if (eh.HandlerStart != null)
                {
                    int idx = indexOf[eh.HandlerStart];
                    isTarget[idx] = true;
                    int d = (eh.HandlerType == ExceptionHandlerType.Catch || eh.HandlerType == ExceptionHandlerType.Filter) ? 1 : 0;
                    if (depth[idx] == int.MinValue) { depth[idx] = d; queue.Enqueue(idx); }
                }
                if (eh.FilterStart != null)
                {
                    int idx = indexOf[eh.FilterStart];
                    isTarget[idx] = true;
                    if (depth[idx] == int.MinValue) { depth[idx] = 1; queue.Enqueue(idx); }
                }
            }
        }

        for (int i = 0; i < n; i++)
        {
            var t = insList[i].Operand as Instruction;
            if (t != null) isTarget[indexOf[t]] = true;
            var ts = insList[i].Operand as Instruction[];
            if (ts != null)
                for (int j = 0; j < ts.Length; j++) isTarget[indexOf[ts[j]]] = true;
        }

        while (queue.Count > 0)
        {
            int i = queue.Dequeue();
            Instruction ins = insList[i];
            int pop, push;
            if (!StackDelta(ins, body.Method, out pop, out push)) return false;
            int after = depth[i] - pop + push;
            if (after < 0) return false;

            FlowControl fc = ins.OpCode.FlowControl;
            if (fc == FlowControl.Branch || fc == FlowControl.Cond_Branch)
            {
                var t = ins.Operand as Instruction;
                if (t != null)
                {
                    int ti = indexOf[t];
                    int nextD = (ins.OpCode == OpCodes.Leave || ins.OpCode == OpCodes.Leave_S) ? 0 : after;
                    if (depth[ti] == int.MinValue) { depth[ti] = nextD; queue.Enqueue(ti); }
                    else if (depth[ti] != nextD) return false;
                }
                var ts = ins.Operand as Instruction[];
                if (ts != null)
                {
                    for (int j = 0; j < ts.Length; j++)
                    {
                        int ti = indexOf[ts[j]];
                        if (depth[ti] == int.MinValue) { depth[ti] = after; queue.Enqueue(ti); }
                        else if (depth[ti] != after) return false;
                    }
                }
            }
            if (fc != FlowControl.Branch && fc != FlowControl.Return && fc != FlowControl.Throw && i + 1 < n)
            {
                if (depth[i + 1] == int.MinValue) { depth[i + 1] = after; queue.Enqueue(i + 1); }
                else if (depth[i + 1] != after) return false;
            }
        }
        return true;
    }

    static bool StackDelta(Instruction ins, MethodDefinition method, out int pop, out int push)
    {
        pop = 0; push = 0;
        Code code = ins.OpCode.Code;
        if (code == Code.Ret)
        {
            pop = method.ReturnType.FullName == "System.Void" ? 0 : 1;
            return true;
        }
        if (code == Code.Call || code == Code.Callvirt)
        {
            var mr = ins.Operand as MethodReference;
            if (mr == null) return false;
            pop = mr.Parameters.Count + (mr.HasThis ? 1 : 0);
            push = mr.ReturnType.FullName == "System.Void" ? 0 : 1;
            return true;
        }
        if (code == Code.Newobj)
        {
            var mr = ins.Operand as MethodReference;
            if (mr == null) return false;
            pop = mr.Parameters.Count;
            push = 1;
            return true;
        }
        if (code == Code.Calli) return false;

        switch (ins.OpCode.StackBehaviourPop)
        {
            case StackBehaviour.Pop0: pop = 0; break;
            case StackBehaviour.Pop1:
            case StackBehaviour.Popi:
            case StackBehaviour.Popref: pop = 1; break;
            case StackBehaviour.Pop1_pop1:
            case StackBehaviour.Popi_pop1:
            case StackBehaviour.Popi_popi:
            case StackBehaviour.Popi_popi8:
            case StackBehaviour.Popi_popr4:
            case StackBehaviour.Popi_popr8:
            case StackBehaviour.Popref_pop1:
            case StackBehaviour.Popref_popi: pop = 2; break;
            case StackBehaviour.Popi_popi_popi:
            case StackBehaviour.Popref_popi_popi:
            case StackBehaviour.Popref_popi_popi8:
            case StackBehaviour.Popref_popi_popr4:
            case StackBehaviour.Popref_popi_popr8:
            case StackBehaviour.Popref_popi_popref: pop = 3; break;
            case StackBehaviour.PopAll: pop = 0; break;
            default: return false;
        }
        switch (ins.OpCode.StackBehaviourPush)
        {
            case StackBehaviour.Push0: push = 0; break;
            case StackBehaviour.Push1:
            case StackBehaviour.Pushi:
            case StackBehaviour.Pushi8:
            case StackBehaviour.Pushr4:
            case StackBehaviour.Pushr8:
            case StackBehaviour.Pushref: push = 1; break;
            case StackBehaviour.Push1_push1: push = 2; break;
            default: return false;
        }
        return true;
    }

    static int HookParticleCheck(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                 List<string> log, List<string> errors)
    {
        TypeDefinition pc = module.GetType("ParticleCheck");
        MethodDefinition late = pc == null ? null : pc.Methods.SingleOrDefault(m => m.Name == "LateUpdate" && !m.HasParameters);
        FieldDefinition psField = pc == null ? null : pc.Fields.SingleOrDefault(f => f.Name == "particle_system");
        FieldDefinition timerField = pc == null ? null : pc.Fields.SingleOrDefault(f => f.Name == "raycast_timer");
        if (pc == null || late == null || !late.HasBody || psField == null || timerField == null)
        {
            errors.Add("perf particle-check: NO MATCH (ParticleCheck.LateUpdate / particle_system / raycast_timer)");
            return 0;
        }

        // Insert right before the ldarg.0; call ParticleCheck::InitializeIfNeeded() sequence (after IsPlayerWaiting / IsPlayingFatality).
        Instruction initCall = late.Body.Instructions.FirstOrDefault(i =>
            (i.OpCode == OpCodes.Call || i.OpCode == OpCodes.Callvirt) &&
            i.Operand is MethodReference && ((MethodReference)i.Operand).Name == "InitializeIfNeeded");
        if (initCall == null || initCall.Previous == null || initCall.Previous.OpCode != OpCodes.Ldarg_0)
        {
            errors.Add("perf particle-check: NO MATCH (InitializeIfNeeded anchor in ParticleCheck.LateUpdate)");
            return 0;
        }
        Instruction anchor = initCall.Previous;

        var shouldSkip = new MethodReference("ShouldSkipParticleCheck", module.TypeSystem.Boolean, perfType) { HasThis = false };
        shouldSkip.Parameters.Add(new ParameterDefinition(psField.FieldType));
        shouldSkip.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Single)));

        ILProcessor il = late.Body.GetILProcessor();
        var added = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, psField),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldflda, timerField),
            il.Create(OpCodes.Call, shouldSkip),
            il.Create(OpCodes.Brfalse, anchor),
            il.Create(OpCodes.Ret),
        };
        foreach (Instruction ins in added)
            il.InsertBefore(anchor, ins);
        Retarget(late.Body, anchor, added[0], added[5]);
        changed.Add(late);
        log.Add("perf particle-check: ParticleCheck.LateUpdate early-returns via MrbPerf.ShouldSkipParticleCheck when particleCount == 0");
        return 1;
    }

    static int HookSpriteManager(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                 List<string> log, List<string> errors)
    {
        TypeDefinition sm = module.GetType("SpriteManager");
        if (sm == null)
        {
            errors.Add("perf sprite-manager: NO MATCH (SpriteManager)");
            return 0;
        }
        int sites = 0;
        foreach (string name in new[] { "Update", "CheckSprites" })
        {
            MethodDefinition m = sm.Methods.FirstOrDefault(x => x.Name == name && x.HasBody);
            if (m == null) { errors.Add("perf sprite-manager: NO MATCH (SpriteManager." + name + ")"); continue; }
            foreach (Instruction ins in m.Body.Instructions)
            {
                if (ins.OpCode != OpCodes.Callvirt && ins.OpCode != OpCodes.Call) continue;
                var gim = ins.Operand as GenericInstanceMethod;
                if (gim == null || gim.Name != "GetComponent" || gim.GenericArguments.Count != 1) continue;
                if (gim.GenericArguments[0].FullName != "UnityEngine.Renderer") continue;
                string dt = gim.DeclaringType.FullName;
                if (dt != "UnityEngine.Component" && dt != "UnityEngine.GameObject") continue;

                var cached = new MethodReference("GetCachedRenderer", gim.GenericArguments[0], perfType) { HasThis = false };
                cached.Parameters.Add(new ParameterDefinition(gim.DeclaringType));
                ins.OpCode = OpCodes.Call;
                ins.Operand = cached;
                changed.Add(m);
                sites++;
            }
        }
        if (sites == 0) errors.Add("perf sprite-manager: NO MATCH (GetComponent<Renderer> in SpriteManager)");
        log.Add("perf sprite-manager: routed " + sites + " GetComponent<Renderer>() calls through MrbPerf.GetCachedRenderer");
        return sites > 0 ? 1 : 0;
    }

    // ---- Wave 2: MRB_PERF_ANIM_WRITES ----

    static bool DerivesFrom(TypeDefinition t, string baseFullName)
    {
        for (TypeDefinition cur = t; cur != null; )
        {
            if (cur.FullName == baseFullName) return true;
            if (cur.BaseType == null || cur.BaseType.Scope != cur.Module) break;
            cur = cur.BaseType.Resolve();
        }
        return false;
    }

    static void PrependVoidRefCall(MethodDefinition method, FieldDefinition field, MethodReference helper,
                                   HashSet<MethodDefinition> changed)
    {
        ILProcessor il = method.Body.GetILProcessor();
        Instruction first = method.Body.Instructions[0];
        Instruction ldThis = il.Create(OpCodes.Ldarg_0);
        il.InsertBefore(first, ldThis);
        Retarget(method.Body, first, ldThis);
        il.InsertBefore(first, il.Create(OpCodes.Ldflda, field));
        il.InsertBefore(first, il.Create(OpCodes.Call, helper));
        changed.Add(method);
    }

    static void EnsureResetLifecycle(TypeDefinition type, string methodName, FieldDefinition field,
                                     MethodReference resetRef, HashSet<MethodDefinition> changed)
    {
        MethodDefinition m = type.Methods.SingleOrDefault(x => x.Name == methodName && !x.HasParameters);
        if (m == null)
        {
            m = new MethodDefinition(methodName, MethodAttributes.Private | MethodAttributes.HideBySig, type.Module.TypeSystem.Void);
            var il = m.Body.GetILProcessor();
            il.Append(il.Create(OpCodes.Ldarg_0));
            il.Append(il.Create(OpCodes.Ldflda, field));
            il.Append(il.Create(OpCodes.Call, resetRef));
            il.Append(il.Create(OpCodes.Ret));
            type.Methods.Add(m);
            changed.Add(m);
        }
        else if (m.HasBody)
        {
            PrependVoidRefCall(m, field, resetRef, changed);
        }
    }

    static int HookAnimWrites(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                              Dictionary<string, List<Instruction>> characterWrites, HashSet<MethodDefinition> changed,
                              List<string> log, List<string> errors)
    {
        int total = 0;
        total += HookCharacterAnimCache(module, perfType, compatScope, characterWrites, changed, log, errors);
        total += HookRendererSortingOrder(module, perfType, changed, log, errors);
        total += HookAnimatedSprite(module, perfType, changed, log, errors);
        return total;
    }

    static int HookCharacterAnimCache(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                                      Dictionary<string, List<Instruction>> characterWrites, HashSet<MethodDefinition> changed,
                                      List<string> log, List<string> errors)
    {
        TypeDefinition character = module.GetType("Character");
        Func<string, MethodDefinition> find = name => character == null ? null :
            character.Methods.SingleOrDefault(m => m.Name == name && !m.HasParameters && m.HasBody);
        MethodDefinition awake = find("Awake");
        MethodDefinition start = find("Start");
        MethodDefinition disable = find("OnDisable");
        MethodDefinition animate = find("Animate");
        FieldDefinition animField = character == null ? null : character.Fields.SingleOrDefault(f => f.Name == "anim");
        if (character == null || awake == null || start == null || disable == null || animate == null || animField == null)
        {
            errors.Add("perf anim-writes: NO MATCH (Character Awake/Start/OnDisable/Animate/anim)");
            return 0;
        }

        // Inject internal [NotSerialized] MrbAnimCache mrbAnimCache on Character (internal so subclasses & CameraZoom can access).
        var cacheType = new TypeReference(Compat, "MrbAnimCache", module, compatScope, true);
        var cacheField = new FieldDefinition("mrbAnimCache", FieldAttributes.Assembly | FieldAttributes.NotSerialized, cacheType);
        character.Fields.Add(cacheField);
        var cacheByRef = new ByReferenceType(cacheType);

        var resetCache = new MethodReference("ResetAnimCache", module.TypeSystem.Void, perfType) { HasThis = false };
        resetCache.Parameters.Add(new ParameterDefinition(cacheByRef));

        // Reset cache on Character Awake/Start/OnDisable and every subclass OnEnable.
        int resetSites = 0;
        foreach (MethodDefinition m in new[] { awake, start, disable })
        {
            PrependVoidRefCall(m, cacheField, resetCache, changed);
            resetSites++;
        }
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            if (t == character || !DerivesFrom(t, "Character")) continue;
            MethodDefinition onEn = t.Methods.SingleOrDefault(x => x.Name == "OnEnable" && !x.HasParameters && x.HasBody);
            if (onEn != null)
            {
                PrependVoidRefCall(onEn, cacheField, resetCache, changed);
                resetSites++;
            }
        }

        // 1) Guard Jump, Land, Throw, Speed, Velocity vertical in Character.Animate.
        Repairs.Cleanup.LongBranches(animate.Body);
        ILProcessor ail = animate.Body.GetILProcessor();
        TypeReference animType = animField.FieldType;

        var setBoolRef = new MethodReference("SetCharBool", module.TypeSystem.Void, perfType) { HasThis = false };
        setBoolRef.Parameters.Add(new ParameterDefinition(animType));
        setBoolRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        setBoolRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));
        setBoolRef.Parameters.Add(new ParameterDefinition(cacheByRef));
        setBoolRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));

        var setThrowRef = new MethodReference("SetCharThrow", module.TypeSystem.Void, perfType) { HasThis = false };
        setThrowRef.Parameters.Add(new ParameterDefinition(animType));
        setThrowRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        setThrowRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        setThrowRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var setSpeedRef = new MethodReference("SetCharSpeed", module.TypeSystem.Void, perfType) { HasThis = false };
        setSpeedRef.Parameters.Add(new ParameterDefinition(animType));
        setSpeedRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        setSpeedRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        setSpeedRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var setVelYRef = new MethodReference("SetCharVelY", module.TypeSystem.Void, perfType) { HasThis = false };
        setVelYRef.Parameters.Add(new ParameterDefinition(animType));
        setVelYRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        setVelYRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        setVelYRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        int paramHits = 0;
        foreach (string pName in Wave2CharParams)
        {
            List<Instruction> sites;
            if (!characterWrites.TryGetValue(pName, out sites) || sites.Count != 1)
            {
                errors.Add("perf anim-writes: expected 1 Animate setter for " + pName + ", found " + (sites == null ? 0 : sites.Count));
                return 0;
            }
            Instruction call = sites[0];
            Instruction ldThis = ail.Create(OpCodes.Ldarg_0);
            ail.InsertBefore(call, ldThis);
            Retarget(animate.Body, call, ldThis);
            ail.InsertBefore(call, ail.Create(OpCodes.Ldflda, cacheField));
            if (pName == "Jump" || pName == "Land")
            {
                ail.InsertBefore(call, ail.Create(OpCodes.Ldc_I4, pName == "Jump" ? 1 : 2));
                call.OpCode = OpCodes.Call;
                call.Operand = setBoolRef;
            }
            else if (pName == "Throw")
            {
                call.OpCode = OpCodes.Call;
                call.Operand = setThrowRef;
            }
            else if (pName == "Speed")
            {
                call.OpCode = OpCodes.Call;
                call.Operand = setSpeedRef;
            }
            else
            {
                call.OpCode = OpCodes.Call;
                call.Operand = setVelYRef;
            }
            paramHits++;
        }

        // 2) Guard SetLayerWeight(int, float) in Character.Animate (4 sites).
        var setLayerRef = new MethodReference("SetCharLayerWeight", module.TypeSystem.Void, perfType) { HasThis = false };
        setLayerRef.Parameters.Add(new ParameterDefinition(animType));
        setLayerRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        setLayerRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        setLayerRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        int layerHits = 0;
        var layerCalls = animate.Body.Instructions.Where(i => IsCall(i, "System.Void UnityEngine.Animator::SetLayerWeight(System.Int32,System.Single)")).ToList();
        foreach (Instruction call in layerCalls)
        {
            Instruction ldThis = ail.Create(OpCodes.Ldarg_0);
            ail.InsertBefore(call, ldThis);
            Retarget(animate.Body, call, ldThis);
            ail.InsertBefore(call, ail.Create(OpCodes.Ldflda, cacheField));
            call.OpCode = OpCodes.Call;
            call.Operand = setLayerRef;
            layerHits++;
        }
        changed.Add(animate);

        // 3) Cache Character.anim.speed across Character hierarchy + invalidate in CameraZoom.Update.
        var getAnimSpeedRef = new MethodReference("GetCharAnimSpeed", module.TypeSystem.Single, perfType) { HasThis = false };
        getAnimSpeedRef.Parameters.Add(new ParameterDefinition(animType));
        getAnimSpeedRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var setAnimSpeedRef = new MethodReference("SetCharAnimSpeed", module.TypeSystem.Void, perfType) { HasThis = false };
        setAnimSpeedRef.Parameters.Add(new ParameterDefinition(animType));
        setAnimSpeedRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        setAnimSpeedRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var invSpeedRef = new MethodReference("InvalidateAnimSpeed", module.TypeSystem.Void, perfType) { HasThis = false };
        invSpeedRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        int speedGetHits = 0, speedSetHits = 0, camZoomHits = 0;
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            bool isChar = DerivesFrom(t, "Character");
            FieldDefinition outerCharField = null;
            if (!isChar && t.IsNested && DerivesFrom(t.DeclaringType, "Character"))
            {
                outerCharField = t.Fields.FirstOrDefault(f =>
                    f.FieldType != null && f.FieldType.Scope == module && DerivesFrom(f.FieldType.Resolve(), "Character"));
            }
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody || m.IsStatic) continue;
                var body = m.Body;
                var speedGets = new List<Instruction>();
                var speedSets = new List<Instruction>();
                foreach (Instruction ins in body.Instructions)
                {
                    if (IsCall(ins, "System.Single UnityEngine.Animator::get_speed()")) speedGets.Add(ins);
                    else if (IsCall(ins, "System.Void UnityEngine.Animator::set_speed(System.Single)")) speedSets.Add(ins);
                }
                if (speedGets.Count == 0 && speedSets.Count == 0) continue;

                if (isChar || outerCharField != null)
                {
                    Repairs.Cleanup.LongBranches(body);
                    ILProcessor il = body.GetILProcessor();
                    foreach (Instruction ins in speedGets)
                    {
                        Instruction ldThis = il.Create(OpCodes.Ldarg_0);
                        il.InsertBefore(ins, ldThis);
                        Retarget(body, ins, ldThis);
                        if (outerCharField != null) il.InsertBefore(ins, il.Create(OpCodes.Ldfld, outerCharField));
                        il.InsertBefore(ins, il.Create(OpCodes.Ldflda, cacheField));
                        ins.OpCode = OpCodes.Call;
                        ins.Operand = getAnimSpeedRef;
                        speedGetHits++;
                    }
                    foreach (Instruction ins in speedSets)
                    {
                        Instruction ldThis = il.Create(OpCodes.Ldarg_0);
                        il.InsertBefore(ins, ldThis);
                        Retarget(body, ins, ldThis);
                        if (outerCharField != null) il.InsertBefore(ins, il.Create(OpCodes.Ldfld, outerCharField));
                        il.InsertBefore(ins, il.Create(OpCodes.Ldflda, cacheField));
                        ins.OpCode = OpCodes.Call;
                        ins.Operand = setAnimSpeedRef;
                        speedSetHits++;
                    }
                    changed.Add(m);
                }
                else if (t.FullName == "CameraZoom" && m.Name == "Update")
                {
                    FieldDefinition czField = t.Fields.SingleOrDefault(f => f.Name == "char_zoomed");
                    if (czField == null || speedSets.Count != 1)
                    {
                        errors.Add("perf anim-writes: unexpected CameraZoom.Update Animator.set_speed");
                        continue;
                    }
                    Repairs.Cleanup.LongBranches(body);
                    ILProcessor il = body.GetILProcessor();
                    Instruction after = speedSets[0];
                    Instruction i1 = il.Create(OpCodes.Ldarg_0);
                    Instruction i2 = il.Create(OpCodes.Ldfld, czField);
                    Instruction i3 = il.Create(OpCodes.Ldflda, cacheField);
                    Instruction i4 = il.Create(OpCodes.Call, invSpeedRef);
                    il.InsertAfter(after, i1);
                    il.InsertAfter(i1, i2);
                    il.InsertAfter(i2, i3);
                    il.InsertAfter(i3, i4);
                    changed.Add(m);
                    camZoomHits++;
                }
                else if (t.FullName != "Level1Intro" && !(t.IsNested && t.DeclaringType.FullName == "Level1Intro"))
                {
                    errors.Add("perf anim-writes: unaudited Animator.speed access in " + m.FullName);
                }
            }
        }

        if (paramHits != 5 || layerHits != 4 || speedGetHits != 6 || speedSetHits != 25 || camZoomHits != 1)
            errors.Add("perf anim-writes: Character count mismatch (params=" + paramHits + ", layer=" + layerHits +
                       ", speedGet=" + speedGetHits + ", speedSet=" + speedSetHits + ", camZoom=" + camZoomHits + ")");
        log.Add("perf anim-writes char: " + paramHits + " Animate params + " + layerHits + " SetLayerWeight + " +
                speedGetHits + " get_speed + " + speedSetHits + " set_speed (+1 CameraZoom inv, " + resetSites + " lifecycle resets)");
        return paramHits + layerHits + speedGetHits + speedSetHits + camZoomHits;
    }

    static int HookRendererSortingOrder(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                        List<string> log, List<string> errors)
    {
        int count = 0;
        MethodReference wrapper = null;
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody) continue;
                bool mod = false;
                foreach (Instruction ins in m.Body.Instructions)
                {
                    if (!IsCall(ins, "System.Void UnityEngine.Renderer::set_sortingOrder(System.Int32)")) continue;
                    if (wrapper == null)
                    {
                        var mr = (MethodReference)ins.Operand;
                        wrapper = new MethodReference("SetRendererSortingOrder", module.TypeSystem.Void, perfType) { HasThis = false };
                        wrapper.Parameters.Add(new ParameterDefinition(mr.DeclaringType));
                        wrapper.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
                    }
                    ins.OpCode = OpCodes.Call;
                    ins.Operand = wrapper;
                    count++;
                    mod = true;
                }
                if (mod) changed.Add(m);
            }
        }
        if (count == 0) errors.Add("perf anim-writes: NO MATCH (Renderer.set_sortingOrder)");
        log.Add("perf anim-writes sortingOrder: guarded " + count + " Renderer.set_sortingOrder sites");
        return count;
    }

    static int HookAnimatedSprite(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                  List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("AnimatedSprite");
        FieldDefinition srField = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "sprite_renderer");
        FieldDefinition fadeField = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "do_fade");
        MethodDefinition awake = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters && m.HasBody);
        MethodDefinition update = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Update" && !m.HasParameters && m.HasBody);
        MethodDefinition reset = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Reset" && m.HasBody);
        if (t == null || srField == null || fadeField == null || awake == null || update == null || reset == null)
        {
            errors.Add("perf anim-writes: NO MATCH (AnimatedSprite fields/methods)");
            return 0;
        }

        MethodBody body = update.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;
        ILProcessor il = body.GetILProcessor();

        // 1) Guard unconditional sprite_renderer.color read when !do_fade.
        int colorIdx = -1;
        for (int i = 0; i + 6 < ins.Count; i++)
        {
            if (ins[i].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 1].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 1].Operand, srField) &&
                IsCall(ins[i + 2], "UnityEngine.Color UnityEngine.SpriteRenderer::get_color()") &&
                GetLocVar(body, ins[i + 3]) != null &&
                ins[i + 4].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 5].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 5].Operand, fadeField) &&
                ins[i + 6].OpCode == OpCodes.Brfalse)
            {
                colorIdx = i;
                break;
            }
        }
        if (colorIdx < 0)
        {
            errors.Add("perf anim-writes: NO MATCH (AnimatedSprite.Update get_color/do_fade anchor)");
            return 0;
        }

        var animEnabledRef = new MethodReference("AnimWritesEnabled", module.TypeSystem.Boolean, perfType) { HasThis = false };
        Instruction colorAnchor = ins[colorIdx];
        Instruction skipTarget = (Instruction)ins[colorIdx + 6].Operand;
        var colorGuard = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, fadeField),
            il.Create(OpCodes.Brtrue, colorAnchor),
            il.Create(OpCodes.Call, animEnabledRef),
            il.Create(OpCodes.Brtrue, skipTarget),
        };
        foreach (Instruction x in colorGuard) il.InsertBefore(colorAnchor, x);
        Retarget(body, colorAnchor, colorGuard[0], colorGuard[2]);

        // 2) Guard sprite_renderer.sprite writes in AnimatedSprite.Update.
        var setSpriteCalls = ins.Where(x => IsCall(x, "System.Void UnityEngine.SpriteRenderer::set_sprite(UnityEngine.Sprite)")).ToList();
        if (setSpriteCalls.Count != 3)
        {
            errors.Add("perf anim-writes: expected 3 SpriteRenderer.set_sprite in AnimatedSprite.Update, found " + setSpriteCalls.Count);
            return 0;
        }
        TypeReference spriteType = ((MethodReference)setSpriteCalls[0].Operand).Parameters[0].ParameterType;
        var lastSpriteField = new FieldDefinition("mrbLastSprite", FieldAttributes.Private | FieldAttributes.NotSerialized, spriteType);
        var hasSpriteField = new FieldDefinition("mrbLastSpriteState", FieldAttributes.Private | FieldAttributes.NotSerialized, module.TypeSystem.Int32);
        t.Fields.Add(lastSpriteField);
        t.Fields.Add(hasSpriteField);

        var setAnimSpriteRef = new MethodReference("SetAnimSprite", module.TypeSystem.Void, perfType) { HasThis = false };
        setAnimSpriteRef.Parameters.Add(new ParameterDefinition(srField.FieldType));
        setAnimSpriteRef.Parameters.Add(new ParameterDefinition(spriteType));
        setAnimSpriteRef.Parameters.Add(new ParameterDefinition(new ByReferenceType(spriteType)));
        setAnimSpriteRef.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Int32)));

        foreach (Instruction call in setSpriteCalls)
        {
            Instruction ldThis = il.Create(OpCodes.Ldarg_0);
            il.InsertBefore(call, ldThis);
            Retarget(body, call, ldThis);
            il.InsertBefore(call, il.Create(OpCodes.Ldflda, lastSpriteField));
            il.InsertBefore(call, il.Create(OpCodes.Ldarg_0));
            il.InsertBefore(call, il.Create(OpCodes.Ldflda, hasSpriteField));
            call.OpCode = OpCodes.Call;
            call.Operand = setAnimSpriteRef;
        }
        changed.Add(update);

        // Route all other SpriteRenderer.set_sprite calls in MRB.Game (excluding AnimatedSprite.Update and
        // ShadowMaker.Animate, whose Shadow objects have no AnimatedSprite) through SetOtherSprite so any
        // external writer (e.g. Weapon.TakeFullDamage on shared renderers) immediately invalidates AnimatedSprite.
        var setOtherSpriteRef = new MethodReference("SetOtherSprite", module.TypeSystem.Void, perfType) { HasThis = false };
        setOtherSpriteRef.Parameters.Add(new ParameterDefinition(srField.FieldType));
        setOtherSpriteRef.Parameters.Add(new ParameterDefinition(spriteType));
        int externalSpriteSites = 0;
        foreach (TypeDefinition td in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in td.Methods)
            {
                if (!m.HasBody || m == update) continue;
                if (td.FullName == "ShadowMaker" && m.Name == "Animate") continue;
                bool mod = false;
                foreach (Instruction ci in m.Body.Instructions)
                {
                    if (IsCall(ci, "System.Void UnityEngine.SpriteRenderer::set_sprite(UnityEngine.Sprite)"))
                    {
                        ci.OpCode = OpCodes.Call;
                        ci.Operand = setOtherSpriteRef;
                        externalSpriteSites++;
                        mod = true;
                    }
                }
                if (mod) changed.Add(m);
            }
        }
        if (externalSpriteSites == 0)
        {
            errors.Add("perf anim-writes AnimatedSprite: expected >=1 external SpriteRenderer.set_sprite invalidator");
            return 0;
        }

        // Reset mrbHasLastSprite = 0 on Awake, Reset, OnEnable, OnDisable.
        Action<MethodDefinition> prependReset = m =>
        {
            var mil = m.Body.GetILProcessor();
            Instruction first = m.Body.Instructions[0];
            Instruction ld = mil.Create(OpCodes.Ldarg_0);
            mil.InsertBefore(first, ld);
            Retarget(m.Body, first, ld);
            mil.InsertBefore(first, mil.Create(OpCodes.Ldc_I4_0));
            mil.InsertBefore(first, mil.Create(OpCodes.Stfld, hasSpriteField));
            changed.Add(m);
        };
        prependReset(awake);
        prependReset(reset);
        foreach (string lc in new[] { "OnEnable", "OnDisable" })
        {
            MethodDefinition m = t.Methods.SingleOrDefault(x => x.Name == lc && !x.HasParameters);
            if (m == null)
            {
                m = new MethodDefinition(lc, MethodAttributes.Private | MethodAttributes.HideBySig, module.TypeSystem.Void);
                var mil = m.Body.GetILProcessor();
                mil.Append(mil.Create(OpCodes.Ldarg_0));
                mil.Append(mil.Create(OpCodes.Ldc_I4_0));
                mil.Append(mil.Create(OpCodes.Stfld, hasSpriteField));
                mil.Append(mil.Create(OpCodes.Ret));
                t.Methods.Add(m);
                changed.Add(m);
            }
            else if (m.HasBody) prependReset(m);
        }

        log.Add("perf anim-writes AnimatedSprite: lazy get_color (!do_fade) + " + setSpriteCalls.Count + " sprite write-on-change guards + " + externalSpriteSites + " external invalidators");
        return 1 + setSpriteCalls.Count + externalSpriteSites;
    }

    // ---- Wave 2: MRB_PERF_UI_GUARDS ----

    static int HookUiGuards(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                            HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        int total = 0;
        total += HookPlayerGui(module, perfType, compatScope, changed, log, errors);
        total += HookSyringue(module, perfType, compatScope, changed, log, errors);
        total += HookToolboxTimer(module, perfType, changed, log, errors);
        total += HookPlayerScore(module, perfType, compatScope, changed, log, errors);
        total += HookFadeInOut(module, perfType, compatScope, changed, log, errors);
        total += HookCanvasSortingOrder(module, perfType, changed, log, errors);
        total += HookCanvasScalerInvalidators(module, perfType, changed, log, errors);
        return total;
    }

    static int HookPlayerGui(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                             HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("PlayerGUI");
        MethodDefinition awake = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters && m.HasBody);
        MethodDefinition start = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Start" && !m.HasParameters && m.HasBody);
        MethodDefinition disable = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "OnDisable" && !m.HasParameters && m.HasBody);
        MethodDefinition init = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Init" && m.HasBody);
        MethodDefinition setPoison = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "SetPoison" && m.HasBody);
        MethodDefinition refresh = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Refresh" && m.Parameters.Count == 2 && m.HasBody);
        FieldDefinition initWidth = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "init_life_width");
        FieldDefinition avatarAnim = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "avatar_animator");
        FieldDefinition lifeGauge = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "life_gauge");
        if (t == null || awake == null || start == null || disable == null || init == null || setPoison == null ||
            refresh == null || initWidth == null || avatarAnim == null || lifeGauge == null)
        {
            errors.Add("perf ui PlayerGUI: NO MATCH");
            return 0;
        }

        var cacheType = new TypeReference(Compat, "MrbPlayerGuiCache", module, compatScope, true);
        var cacheField = new FieldDefinition("mrbGuiCache", FieldAttributes.Private | FieldAttributes.NotSerialized, cacheType);
        t.Fields.Add(cacheField);
        var cacheByRef = new ByReferenceType(cacheType);

        var resetRef = new MethodReference("ResetPlayerGuiCache", module.TypeSystem.Void, perfType) { HasThis = false };
        resetRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        foreach (MethodDefinition m in new[] { awake, start, disable, init, setPoison })
            PrependVoidRefCall(m, cacheField, resetRef, changed);
        EnsureResetLifecycle(t, "OnEnable", cacheField, resetRef, changed);

        MethodBody body = refresh.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;
        int activeIdx = -1;
        for (int i = 0; i + 4 < ins.Count; i++)
        {
            if (IsCall(ins[i], "System.Boolean UnityEngine.Behaviour::get_isActiveAndEnabled()") &&
                ins[i + 1].OpCode == OpCodes.Brtrue &&
                ins[i + 2].OpCode == OpCodes.Ret &&
                ins[i + 3].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 4].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 4].Operand, lifeGauge))
            {
                activeIdx = i;
                break;
            }
        }
        if (activeIdx < 0)
        {
            errors.Add("perf ui PlayerGUI: NO MATCH (Refresh anchor)");
            return 0;
        }

        var shouldSkip = new MethodReference("ShouldSkipPlayerGuiRefresh", module.TypeSystem.Boolean, perfType) { HasThis = false };
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        shouldSkip.Parameters.Add(new ParameterDefinition(avatarAnim.FieldType));
        shouldSkip.Parameters.Add(new ParameterDefinition(cacheByRef));

        ILProcessor il = body.GetILProcessor();
        Instruction earlyRet = ins[activeIdx + 2];
        Instruction bodyStart = ins[activeIdx + 3];

        // Invalidate cache before early ret (when life_gauge/animator null or inactive).
        var invIns = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldflda, cacheField),
            il.Create(OpCodes.Call, resetRef),
        };
        foreach (Instruction x in invIns) il.InsertBefore(earlyRet, x);
        Retarget(body, earlyRet, invIns[0]);

        // Skip body when inputs unchanged.
        var guardIns = new[]
        {
            il.Create(OpCodes.Ldarg_1),
            il.Create(OpCodes.Ldarg_2),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, initWidth),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, avatarAnim),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldflda, cacheField),
            il.Create(OpCodes.Call, shouldSkip),
            il.Create(OpCodes.Brfalse, bodyStart),
            il.Create(OpCodes.Ret),
        };
        foreach (Instruction x in guardIns) il.InsertBefore(bodyStart, x);
        Retarget(body, bodyStart, guardIns[0], guardIns[9]);

        changed.Add(refresh);
        log.Add("perf ui PlayerGUI: guarded PlayerGUI.Refresh on unchanged life/max_life/init_width/avatar state");
        return 1;
    }

    static int HookSyringue(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                            HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Syringue");
        MethodDefinition awake = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters && m.HasBody);
        MethodDefinition init = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "InitSyringue" && m.HasBody);
        MethodDefinition update = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Update" && !m.HasParameters && m.HasBody);
        FieldDefinition playerField = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "player");
        FieldDefinition drugQty = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "drug_quantity");
        FieldDefinition drugMax = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "drug_max_quantity");
        FieldDefinition nbSlots = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "nb_slots");
        FieldDefinition initH = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "init_height");
        FieldDefinition initMaskY = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "init_mask_pos_y");
        FieldDefinition initPosY = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "init_pos_y");
        FieldDefinition gaugeField = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "syringue_gauge");
        if (t == null || awake == null || init == null || update == null || playerField == null || drugQty == null ||
            drugMax == null || nbSlots == null || initH == null || initMaskY == null || initPosY == null || gaugeField == null)
        {
            errors.Add("perf ui Syringue: NO MATCH");
            return 0;
        }

        var cacheType = new TypeReference(Compat, "MrbSyringueCache", module, compatScope, true);
        var cacheField = new FieldDefinition("mrbSyrCache", FieldAttributes.Private | FieldAttributes.NotSerialized, cacheType);
        t.Fields.Add(cacheField);
        var cacheByRef = new ByReferenceType(cacheType);

        var resetRef = new MethodReference("ResetSyringueCache", module.TypeSystem.Void, perfType) { HasThis = false };
        resetRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        PrependVoidRefCall(awake, cacheField, resetRef, changed);
        PrependVoidRefCall(init, cacheField, resetRef, changed);
        EnsureResetLifecycle(t, "OnEnable", cacheField, resetRef, changed);
        EnsureResetLifecycle(t, "OnDisable", cacheField, resetRef, changed);

        MethodBody body = update.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;
        if (ins.Count < 6 ||
            ins[0].OpCode != OpCodes.Ldarg_0 ||
            ins[1].OpCode != OpCodes.Ldfld || !ReferenceEquals(ins[1].Operand, playerField) ||
            ins[2].OpCode != OpCodes.Brtrue ||
            ins[3].OpCode != OpCodes.Ret ||
            ins[4].OpCode != OpCodes.Ldarg_0 ||
            ins[5].OpCode != OpCodes.Ldfld || !ReferenceEquals(ins[5].Operand, gaugeField))
        {
            errors.Add("perf ui Syringue: NO MATCH (Update anchor)");
            return 0;
        }

        var shouldSkip = new MethodReference("ShouldSkipSyringueUpdate", module.TypeSystem.Boolean, perfType) { HasThis = false };
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        shouldSkip.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        shouldSkip.Parameters.Add(new ParameterDefinition(cacheByRef));

        ILProcessor il = body.GetILProcessor();
        Instruction bodyStart = ins[4];
        var guard = new[]
        {
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, drugQty),
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, drugMax),
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, nbSlots),
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, initH),
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, initMaskY),
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, initPosY),
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldflda, cacheField),
            il.Create(OpCodes.Call, shouldSkip),
            il.Create(OpCodes.Brfalse, bodyStart),
            il.Create(OpCodes.Ret),
        };
        foreach (Instruction x in guard) il.InsertBefore(bodyStart, x);
        Retarget(body, bodyStart, guard[0], guard[15]);
        changed.Add(update);
        log.Add("perf ui Syringue: guarded Syringue.Update on unchanged drug_quantity/layout");
        return 1;
    }

    static int HookToolboxTimer(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                List<string> log, List<string> errors)
    {
        TypeDefinition tb = module.GetType("Toolbox");
        MethodDefinition updateGame = tb == null ? null : tb.Methods.SingleOrDefault(m => m.Name == "UpdateGame" && m.Parameters.Count == 1 && m.HasBody);
        MethodDefinition launch = tb == null ? null : tb.Methods.SingleOrDefault(m => m.Name == "Launch" && m.HasBody);
        FieldDefinition minField = tb == null ? null : tb.Fields.SingleOrDefault(f => f.Name == "timer_minute_text");
        FieldDefinition secField = tb == null ? null : tb.Fields.SingleOrDefault(f => f.Name == "timer_seconde_text");
        if (tb == null || updateGame == null || launch == null || minField == null || secField == null)
        {
            errors.Add("perf ui timer: NO MATCH (Toolbox.UpdateGame/Launch/timer fields)");
            return 0;
        }

        MethodBody body = updateGame.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;

        int startIdx = -1, endIdx = -1;
        for (int i = 0; i < ins.Count; i++)
        {
            if (ins[i].OpCode == OpCodes.Ldarg_0 && i + 1 < ins.Count &&
                ins[i + 1].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 1].Operand, minField))
            {
                // Verify we find set_text for min then ldfld secField then set_text for sec.
                int minSet = -1, secStart = -1, secSet = -1;
                for (int j = i + 2; j < Math.Min(ins.Count, i + 20); j++)
                {
                    if (IsCall(ins[j], "System.Void UnityEngine.UI.Text::set_text(System.String)")) { minSet = j; break; }
                }
                if (minSet > 0 && minSet + 2 < ins.Count &&
                    ins[minSet + 1].OpCode == OpCodes.Ldarg_0 &&
                    ins[minSet + 2].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[minSet + 2].Operand, secField))
                {
                    secStart = minSet + 1;
                    for (int j = secStart + 2; j < Math.Min(ins.Count, secStart + 20); j++)
                    {
                        if (IsCall(ins[j], "System.Void UnityEngine.UI.Text::set_text(System.String)")) { secSet = j; break; }
                    }
                }
                if (secSet > 0)
                {
                    startIdx = i;
                    endIdx = secSet;
                    break;
                }
            }
        }
        if (startIdx < 0 || startIdx < 2)
        {
            errors.Add("perf ui timer: NO MATCH (timer_minute_text/timer_seconde_text writes in Toolbox.UpdateGame)");
            return 0;
        }
        VariableDefinition secVar = GetLocVar(body, ins[startIdx - 1]);
        VariableDefinition minVar = GetLocVar(body, ins[startIdx + 2]);
        if (minVar == null || secVar == null || minVar.VariableType.FullName != "System.Int32" || secVar.VariableType.FullName != "System.Int32")
        {
            errors.Add("perf ui timer: unexpected min/sec locals in Toolbox.UpdateGame");
            return 0;
        }

        var updateTimerRef = new MethodReference("UpdateTimerTexts", module.TypeSystem.Void, perfType) { HasThis = false };
        updateTimerRef.Parameters.Add(new ParameterDefinition(minField.FieldType));
        updateTimerRef.Parameters.Add(new ParameterDefinition(secField.FieldType));
        updateTimerRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        updateTimerRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));

        ILProcessor il = body.GetILProcessor();
        Instruction anchor = ins[startIdx];
        var old = new List<Instruction>();
        for (int k = startIdx; k <= endIdx; k++) old.Add(ins[k]);
        var added = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, minField),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, secField),
            il.Create(OpCodes.Ldloc, minVar),
            il.Create(OpCodes.Ldloc, secVar),
            il.Create(OpCodes.Call, updateTimerRef),
        };
        foreach (Instruction x in added) il.InsertBefore(anchor, x);
        Retarget(body, anchor, added[0]);
        foreach (Instruction x in old) il.Remove(x);
        changed.Add(updateGame);

        // Reset cache on Toolbox.Launch.
        var resetTimerRef = new MethodReference("ResetTimerTextCache", module.TypeSystem.Void, perfType) { HasThis = false };
        ILProcessor lil = launch.Body.GetILProcessor();
        Instruction lFirst = launch.Body.Instructions[0];
        Instruction lCall = lil.Create(OpCodes.Call, resetTimerRef);
        lil.InsertBefore(lFirst, lCall);
        Retarget(launch.Body, lFirst, lCall);
        changed.Add(launch);

        log.Add("perf ui timer: guarded Toolbox.UpdateGame timer_minute_text & timer_seconde_text (zero-alloc)");
        return 1;
    }

    static int HookPlayerScore(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                               HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("PlayerScore");
        MethodDefinition awake = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters && m.HasBody);
        MethodDefinition update = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Update" && !m.HasParameters && m.HasBody);
        MethodDefinition resetScore = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "ResetScore" && !m.HasParameters && m.HasBody);
        FieldDefinition scoreText = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "score_text");
        FieldDefinition grayText = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "score_gray_text");
        FieldDefinition nbHits = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "nb_hits");
        FieldDefinition animField = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "anim");
        FieldDefinition comboHurry = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "combo_hurry");
        MethodDefinition getScore = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "GetScore" && !m.HasParameters);
        if (t == null || awake == null || update == null || resetScore == null || scoreText == null ||
            grayText == null || nbHits == null || animField == null || comboHurry == null || getScore == null)
        {
            errors.Add("perf ui PlayerScore: NO MATCH");
            return 0;
        }

        var cacheType = new TypeReference(Compat, "MrbScoreCache", module, compatScope, true);
        var cacheField = new FieldDefinition("mrbScoreCache", FieldAttributes.Private | FieldAttributes.NotSerialized, cacheType);
        t.Fields.Add(cacheField);
        var cacheByRef = new ByReferenceType(cacheType);

        var resetRef = new MethodReference("ResetScoreCache", module.TypeSystem.Void, perfType) { HasThis = false };
        resetRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        PrependVoidRefCall(awake, cacheField, resetRef, changed);
        PrependVoidRefCall(resetScore, cacheField, resetRef, changed);
        EnsureResetLifecycle(t, "OnEnable", cacheField, resetRef, changed);
        EnsureResetLifecycle(t, "OnDisable", cacheField, resetRef, changed);

        MethodBody body = update.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;
        ILProcessor il = body.GetILProcessor();

        // 1) Find both combo active text blocks: score_gray_text.text = ""; score_text.text = nb_hits + " HIT" + ...;
        var comboRanges = new List<Tuple<int, int>>();
        for (int i = 0; i + 18 < ins.Count; i++)
        {
            if (ins[i].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 1].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 1].Operand, grayText) &&
                ins[i + 2].OpCode == OpCodes.Ldsfld &&
                IsCall(ins[i + 3], "System.Void UnityEngine.UI.Text::set_text(System.String)") &&
                ins[i + 4].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 5].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 5].Operand, scoreText) &&
                ins[i + 6].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 7].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 7].Operand, nbHits))
            {
                for (int j = i + 8; j < Math.Min(ins.Count, i + 25); j++)
                {
                    if (IsCall(ins[j], "System.Void UnityEngine.UI.Text::set_text(System.String)"))
                    {
                        comboRanges.Add(Tuple.Create(i, j));
                        i = j;
                        break;
                    }
                }
            }
        }

        // 2) Find idle score compare: score_text.text != GetScore() + string.Empty
        int cmpStart = -1, cmpEnd = -1;
        for (int i = 0; i + 9 < ins.Count; i++)
        {
            if (ins[i].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 1].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 1].Operand, scoreText) &&
                IsCall(ins[i + 2], "System.String UnityEngine.UI.Text::get_text()") &&
                ins[i + 3].OpCode == OpCodes.Ldarg_0 &&
                IsCall(ins[i + 4], "System.Int32 PlayerScore::GetScore()") &&
                ins[i + 5].OpCode == OpCodes.Box &&
                ins[i + 6].OpCode == OpCodes.Ldsfld &&
                IsCall(ins[i + 7], "System.String System.String::Concat(System.Object,System.Object)") &&
                IsCall(ins[i + 8], "System.Boolean System.String::op_Inequality(System.String,System.String)"))
            {
                cmpStart = i;
                cmpEnd = i + 8;
                break;
            }
        }

        // 3) Find Hurry block: if (anim.isInitialized) anim.SetBool(hash, combo_hurry);
        int hurryStart = -1, hurryEnd = -1;
        int hurryHash = 0;
        for (int i = 0; i + 8 < ins.Count; i++)
        {
            if (ins[i].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 1].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 1].Operand, animField) &&
                IsCall(ins[i + 2], "System.Boolean UnityEngine.Animator::get_isInitialized()") &&
                ins[i + 3].OpCode == OpCodes.Brfalse &&
                ins[i + 4].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 5].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 5].Operand, animField) &&
                ins[i + 6].OpCode == OpCodes.Ldc_I4 && ins[i + 6].Operand is int &&
                ins[i + 7].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 8].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 8].Operand, comboHurry) &&
                i + 9 < ins.Count &&
                IsCall(ins[i + 9], "System.Void UnityEngine.Animator::SetBool(System.Int32,System.Boolean)"))
            {
                hurryStart = i;
                hurryEnd = i + 9;
                hurryHash = (int)ins[i + 6].Operand;
                break;
            }
        }

        if (comboRanges.Count != 2 || cmpStart < 0 || hurryStart < 0)
        {
            errors.Add("perf ui PlayerScore: NO MATCH (combos=" + comboRanges.Count + ", cmp=" + cmpStart + ", hurry=" + hurryStart + ")");
            return 0;
        }

        // Capture old instruction slices before mutating.
        var comboSlices = new List<List<Instruction>>();
        foreach (var r in comboRanges)
        {
            var slice = new List<Instruction>();
            for (int k = r.Item1; k <= r.Item2; k++) slice.Add(ins[k]);
            comboSlices.Add(slice);
        }
        var cmpOld = new List<Instruction>();
        for (int k = cmpStart; k <= cmpEnd; k++) cmpOld.Add(ins[k]);
        var hurryOld = new List<Instruction>();
        for (int k = hurryStart; k <= hurryEnd; k++) hurryOld.Add(ins[k]);

        // Build helper refs.
        var setHitsRef = new MethodReference("SetComboHitsText", module.TypeSystem.Void, perfType) { HasThis = false };
        setHitsRef.Parameters.Add(new ParameterDefinition(scoreText.FieldType));
        setHitsRef.Parameters.Add(new ParameterDefinition(grayText.FieldType));
        setHitsRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        setHitsRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var isDiffRef = new MethodReference("IsScoreTextDifferent", module.TypeSystem.Boolean, perfType) { HasThis = false };
        isDiffRef.Parameters.Add(new ParameterDefinition(scoreText.FieldType));
        isDiffRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        isDiffRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        var setHurryRef = new MethodReference("SetScoreHurry", module.TypeSystem.Void, perfType) { HasThis = false };
        setHurryRef.Parameters.Add(new ParameterDefinition(animField.FieldType));
        setHurryRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        setHurryRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));
        setHurryRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        // Replace Hurry block.
        var hurryAdded = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, animField),
            il.Create(OpCodes.Ldc_I4, hurryHash),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, comboHurry),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldflda, cacheField),
            il.Create(OpCodes.Call, setHurryRef),
        };
        foreach (Instruction x in hurryAdded) il.InsertBefore(hurryOld[0], x);
        Retarget(body, hurryOld[0], hurryAdded[0]);
        foreach (Instruction x in hurryOld) il.Remove(x);

        // Replace idle score compare.
        var cmpAdded = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, scoreText),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Call, getScore),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldflda, cacheField),
            il.Create(OpCodes.Call, isDiffRef),
        };
        foreach (Instruction x in cmpAdded) il.InsertBefore(cmpOld[0], x);
        Retarget(body, cmpOld[0], cmpAdded[0]);
        foreach (Instruction x in cmpOld) il.Remove(x);

        // Replace both combo hits text blocks.
        foreach (var comboOld in comboSlices)
        {
            var comboAdded = new[]
            {
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, scoreText),
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, grayText),
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, nbHits),
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldflda, cacheField),
                il.Create(OpCodes.Call, setHitsRef),
            };
            foreach (Instruction x in comboAdded) il.InsertBefore(comboOld[0], x);
            Retarget(body, comboOld[0], comboAdded[0]);
            foreach (Instruction x in comboOld) il.Remove(x);
        }

        changed.Add(update);
        log.Add("perf ui PlayerScore: guarded idle score compare, 2x combo hits text, and Hurry SetBool (4 sites)");
        return 4;
    }

    static int HookFadeInOut(ModuleDefinition module, TypeReference perfType, AssemblyNameReference compatScope,
                             HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("FadeInOut");
        MethodDefinition awake = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters && m.HasBody);
        MethodDefinition start = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Start" && !m.HasParameters && m.HasBody);
        MethodDefinition update = t == null ? null : t.Methods.SingleOrDefault(m => m.Name == "Update" && !m.HasParameters && m.HasBody);
        FieldDefinition fadeCg = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "fade_canvas_group");
        FieldDefinition curAlpha = t == null ? null : t.Fields.SingleOrDefault(f => f.Name == "current_alpha");
        if (t == null || awake == null || start == null || update == null || fadeCg == null || curAlpha == null)
        {
            errors.Add("perf ui FadeInOut: NO MATCH");
            return 0;
        }

        MethodBody body = update.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;
        int idx = -1;
        for (int i = 0; i + 4 < ins.Count; i++)
        {
            if (ins[i].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 1].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 1].Operand, fadeCg) &&
                ins[i + 2].OpCode == OpCodes.Ldarg_0 &&
                ins[i + 3].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i + 3].Operand, curAlpha) &&
                IsCall(ins[i + 4], "System.Void UnityEngine.CanvasGroup::set_alpha(System.Single)"))
            {
                idx = i + 4;
                break;
            }
        }
        if (idx < 0)
        {
            errors.Add("perf ui FadeInOut: NO MATCH (fade_canvas_group.alpha anchor)");
            return 0;
        }

        var cacheType = new TypeReference(Compat, "MrbAlphaCache", module, compatScope, true);
        var cacheField = new FieldDefinition("mrbAlphaCache", FieldAttributes.Private | FieldAttributes.NotSerialized, cacheType);
        t.Fields.Add(cacheField);
        var cacheByRef = new ByReferenceType(cacheType);

        var resetRef = new MethodReference("ResetAlphaCache", module.TypeSystem.Void, perfType) { HasThis = false };
        resetRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        PrependVoidRefCall(awake, cacheField, resetRef, changed);
        PrependVoidRefCall(start, cacheField, resetRef, changed);
        EnsureResetLifecycle(t, "OnEnable", cacheField, resetRef, changed);
        EnsureResetLifecycle(t, "OnDisable", cacheField, resetRef, changed);

        var setAlphaRef = new MethodReference("SetCanvasGroupAlpha", module.TypeSystem.Void, perfType) { HasThis = false };
        setAlphaRef.Parameters.Add(new ParameterDefinition(fadeCg.FieldType));
        setAlphaRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
        setAlphaRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        ILProcessor il = body.GetILProcessor();
        Instruction call = ins[idx];
        Instruction ldThis = il.Create(OpCodes.Ldarg_0);
        il.InsertBefore(call, ldThis);
        Retarget(body, call, ldThis);
        il.InsertBefore(call, il.Create(OpCodes.Ldflda, cacheField));
        call.OpCode = OpCodes.Call;
        call.Operand = setAlphaRef;
        changed.Add(update);

        log.Add("perf ui FadeInOut: guarded FadeInOut.Update fade_canvas_group.alpha write");
        return 1;
    }

    static int HookCanvasSortingOrder(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                      List<string> log, List<string> errors)
    {
        int count = 0;
        MethodReference wrapper = null;
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody) continue;
                bool mod = false;
                foreach (Instruction ins in m.Body.Instructions)
                {
                    if (!IsCall(ins, "System.Void UnityEngine.Canvas::set_sortingOrder(System.Int32)")) continue;
                    if (wrapper == null)
                    {
                        var mr = (MethodReference)ins.Operand;
                        wrapper = new MethodReference("SetCanvasSortingOrder", module.TypeSystem.Void, perfType) { HasThis = false };
                        wrapper.Parameters.Add(new ParameterDefinition(mr.DeclaringType));
                        wrapper.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
                    }
                    ins.OpCode = OpCodes.Call;
                    ins.Operand = wrapper;
                    count++;
                    mod = true;
                }
                if (mod) changed.Add(m);
            }
        }
        if (count == 0) errors.Add("perf ui Canvas.sortingOrder: NO MATCH");
        log.Add("perf ui Canvas.sortingOrder: guarded " + count + " Canvas.set_sortingOrder sites");
        return count;
    }

    static int HookCanvasScalerInvalidators(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                            List<string> log, List<string> errors)
    {
        TypeDefinition tb = module.GetType("Toolbox");
        MethodDefinition tbUpdate = tb == null ? null : tb.Methods.SingleOrDefault(m => m.Name == "Update" && !m.HasParameters && m.HasBody);
        TypeDefinition cz = module.GetType("CameraZoom");
        MethodDefinition czStart = cz == null ? null : cz.Methods.SingleOrDefault(m => m.Name == "Start" && !m.HasParameters && m.HasBody);
        if (tbUpdate == null || czStart == null)
        {
            errors.Add("perf ui CanvasScaler inv: NO MATCH (Toolbox.Update or CameraZoom.Start)");
            return 0;
        }

        var checkScreen = new MethodReference("CheckScreenSize", module.TypeSystem.Void, perfType) { HasThis = false };
        var invScalers = new MethodReference("InvalidateCanvasScalers", module.TypeSystem.Void, perfType) { HasThis = false };

        // CheckScreenSize once per frame at entry of Toolbox.Update.
        ILProcessor til = tbUpdate.Body.GetILProcessor();
        Instruction first = tbUpdate.Body.Instructions[0];
        Instruction callCheck = til.Create(OpCodes.Call, checkScreen);
        til.InsertBefore(first, callCheck);
        Retarget(tbUpdate.Body, first, callCheck);
        changed.Add(tbUpdate);

        // Invalidate after CameraZoom.Start (sets main_camera.rect).
        InsertBeforeReturns(czStart, il => new[] { il.Create(OpCodes.Call, invScalers) });
        changed.Add(czStart);

        // Invalidate after Screen.SetResolution, Canvas.set_renderMode, Canvas.set_worldCamera.
        int extraSites = 0;
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody) continue;
                var hits = new List<Instruction>();
                foreach (Instruction ins in m.Body.Instructions)
                {
                    if (ins.OpCode != OpCodes.Call && ins.OpCode != OpCodes.Callvirt) continue;
                    var mr = ins.Operand as MethodReference;
                    if (mr == null) continue;
                    string dt = mr.DeclaringType.FullName;
                    if ((dt == "UnityEngine.Screen" && mr.Name == "SetResolution") ||
                        (dt == "UnityEngine.Canvas" && (mr.Name == "set_renderMode" || mr.Name == "set_worldCamera")))
                        hits.Add(ins);
                }
                if (hits.Count == 0) continue;
                Repairs.Cleanup.LongBranches(m.Body);
                ILProcessor il = m.Body.GetILProcessor();
                foreach (Instruction h in hits)
                {
                    il.InsertAfter(h, il.Create(OpCodes.Call, invScalers));
                    extraSites++;
                }
                changed.Add(m);
            }
        }
        log.Add("perf ui CanvasScaler inv: Toolbox.Update CheckScreenSize + CameraZoom.Start + " + extraSites + " Screen/Canvas sites");
        return 2 + extraSites;
    }

    static int HookCanvasScaler(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                List<string> log, List<string> errors)
    {
        TypeDefinition cs = module.GetType("UnityEngine.UI.CanvasScaler");
        MethodDefinition preWill = cs == null ? null : cs.Methods.SingleOrDefault(
            m => (m.Name == "Canvas_preWillRenderCanvases" || m.Name == "Update") && !m.HasParameters && m.HasBody);
        MethodDefinition onEnable = cs == null ? null : cs.Methods.SingleOrDefault(m => m.Name == "OnEnable" && !m.HasParameters && m.HasBody);
        MethodDefinition onDisable = cs == null ? null : cs.Methods.SingleOrDefault(m => m.Name == "OnDisable" && !m.HasParameters && m.HasBody);
        if (cs == null || preWill == null || onEnable == null || onDisable == null)
        {
            errors.Add("perf ui CanvasScaler: NO MATCH (CanvasScaler lifecycle methods)");
            return 0;
        }

        var genField = new FieldDefinition("mrbScalerGen", FieldAttributes.Private | FieldAttributes.NotSerialized, module.TypeSystem.Int32);
        cs.Fields.Add(genField);

        var shouldRun = new MethodReference("ShouldRunCanvasScaler", module.TypeSystem.Boolean, perfType) { HasThis = false };
        shouldRun.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Int32)));

        // Guard Canvas_preWillRenderCanvases().
        Repairs.Cleanup.LongBranches(preWill.Body);
        ILProcessor pil = preWill.Body.GetILProcessor();
        Instruction first = preWill.Body.Instructions[0];
        var guard = new[]
        {
            pil.Create(OpCodes.Ldarg_0),
            pil.Create(OpCodes.Ldflda, genField),
            pil.Create(OpCodes.Call, shouldRun),
            pil.Create(OpCodes.Brtrue, first),
            pil.Create(OpCodes.Ret),
        };
        foreach (Instruction x in guard) pil.InsertBefore(first, x);
        Retarget(preWill.Body, first, guard[0], guard[3]);
        changed.Add(preWill);

        // Reset mrbScalerGen = 0 on OnEnable, OnDisable, and all property setters.
        int resetMethods = 0;
        foreach (MethodDefinition m in cs.Methods)
        {
            if (!m.HasBody || m.IsStatic) continue;
            if (m != onEnable && m != onDisable && !m.Name.StartsWith("set_", StringComparison.Ordinal)) continue;
            Repairs.Cleanup.LongBranches(m.Body);
            ILProcessor il = m.Body.GetILProcessor();
            Instruction f = m.Body.Instructions[0];
            Instruction ld = il.Create(OpCodes.Ldarg_0);
            il.InsertBefore(f, ld);
            Retarget(m.Body, f, ld);
            il.InsertBefore(f, il.Create(OpCodes.Ldc_I4_0));
            il.InsertBefore(f, il.Create(OpCodes.Stfld, genField));
            changed.Add(m);
            resetMethods++;
        }

        log.Add("perf ui CanvasScaler: guarded " + preWill.Name + " + " + resetMethods + " reset hooks");
        return 1 + resetMethods;
    }

    // ---- Wave 2: MRB_PERF_AUDIO_IDLE ----

    static int HookAudioIdle(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                             List<string> log, List<string> errors)
    {
        int total = 0;
        total += HookAudioSourceGuards(module, perfType, changed, log, errors);
        total += HookGameManagerAmbiances(module, perfType, changed, log, errors);
        return total;
    }

    static int HookAudioSourceGuards(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                     List<string> log, List<string> errors)
    {
        int getPitch = 0, setPitch = 0, setVol = 0;
        MethodReference getPitchRef = null, setPitchRef = null, setVolRef = null;
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody) continue;
                bool mod = false;
                foreach (Instruction ins in m.Body.Instructions)
                {
                    if (IsCall(ins, "System.Single UnityEngine.AudioSource::get_pitch()"))
                    {
                        if (getPitchRef == null)
                        {
                            var mr = (MethodReference)ins.Operand;
                            getPitchRef = new MethodReference("GetAudioPitch", module.TypeSystem.Single, perfType) { HasThis = false };
                            getPitchRef.Parameters.Add(new ParameterDefinition(mr.DeclaringType));
                        }
                        ins.OpCode = OpCodes.Call;
                        ins.Operand = getPitchRef;
                        getPitch++;
                        mod = true;
                    }
                    else if (IsCall(ins, "System.Void UnityEngine.AudioSource::set_pitch(System.Single)"))
                    {
                        if (setPitchRef == null)
                        {
                            var mr = (MethodReference)ins.Operand;
                            setPitchRef = new MethodReference("SetAudioPitch", module.TypeSystem.Void, perfType) { HasThis = false };
                            setPitchRef.Parameters.Add(new ParameterDefinition(mr.DeclaringType));
                            setPitchRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
                        }
                        ins.OpCode = OpCodes.Call;
                        ins.Operand = setPitchRef;
                        setPitch++;
                        mod = true;
                    }
                    else if (IsCall(ins, "System.Void UnityEngine.AudioSource::set_volume(System.Single)"))
                    {
                        if (setVolRef == null)
                        {
                            var mr = (MethodReference)ins.Operand;
                            setVolRef = new MethodReference("SetAudioVolume", module.TypeSystem.Void, perfType) { HasThis = false };
                            setVolRef.Parameters.Add(new ParameterDefinition(mr.DeclaringType));
                            setVolRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
                        }
                        ins.OpCode = OpCodes.Call;
                        ins.Operand = setVolRef;
                        setVol++;
                        mod = true;
                    }
                }
                if (mod) changed.Add(m);
            }
        }
        if (getPitch == 0 || setPitch == 0 || setVol == 0)
            errors.Add("perf audio AudioSource: unexpected zero count (getPitch=" + getPitch + ", setPitch=" + setPitch + ", setVol=" + setVol + ")");
        log.Add("perf audio AudioSource: guarded " + getPitch + " get_pitch + " + setPitch + " set_pitch + " + setVol + " set_volume sites");
        return getPitch + setPitch + setVol;
    }

    static int HookGameManagerAmbiances(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                        List<string> log, List<string> errors)
    {
        TypeDefinition gm = module.GetType("GameManager");
        MethodDefinition update = gm == null ? null : gm.Methods.SingleOrDefault(m => m.Name == "Update" && !m.HasParameters && m.HasBody);
        FieldDefinition ambiances = gm == null ? null : gm.Fields.SingleOrDefault(f => f.Name == "ambiances");
        FieldDefinition fat = gm == null ? null : gm.Fields.SingleOrDefault(f => f.Name == "fatality_playing");
        FieldDefinition boss = gm == null ? null : gm.Fields.SingleOrDefault(f => f.Name == "boss_death");
        FieldDefinition bers = gm == null ? null : gm.Fields.SingleOrDefault(f => f.Name == "berserk_playing");
        if (gm == null || update == null || ambiances == null || fat == null || boss == null || bers == null)
        {
            errors.Add("perf audio GameManager: NO MATCH");
            return 0;
        }

        MethodBody body = update.Body;
        Repairs.Cleanup.LongBranches(body);
        var ins = body.Instructions;
        int ambIdx = -1;
        for (int i = 1; i < ins.Count; i++)
        {
            if (ins[i - 1].OpCode == OpCodes.Ldarg_0 &&
                ins[i].OpCode == OpCodes.Ldfld && ReferenceEquals(ins[i].Operand, ambiances))
            {
                ambIdx = i - 1;
                break;
            }
        }
        if (ambIdx < 0 || ins[ins.Count - 1].OpCode != OpCodes.Ret)
        {
            errors.Add("perf audio GameManager: NO MATCH (ambiances loop anchor in GameManager.Update)");
            return 0;
        }

        var enabledRef = new MethodReference("AudioIdleEnabled", module.TypeSystem.Boolean, perfType) { HasThis = false };
        ILProcessor il = body.GetILProcessor();
        Instruction anchor = ins[ambIdx];
        Instruction tailRet = ins[ins.Count - 1];
        var guard = new[]
        {
            il.Create(OpCodes.Ldsfld, fat),
            il.Create(OpCodes.Brtrue, anchor),
            il.Create(OpCodes.Ldsfld, boss),
            il.Create(OpCodes.Brtrue, anchor),
            il.Create(OpCodes.Ldsfld, bers),
            il.Create(OpCodes.Brtrue, anchor),
            il.Create(OpCodes.Call, enabledRef),
            il.Create(OpCodes.Brtrue, tailRet),
        };
        foreach (Instruction x in guard) il.InsertBefore(anchor, x);
        // Retarget branches that targeted anchor -> guard[0], EXCEPT our own 3 Brtrue instructions!
        foreach (Instruction cur in body.Instructions)
        {
            if (ReferenceEquals(cur, guard[1]) || ReferenceEquals(cur, guard[3]) || ReferenceEquals(cur, guard[5])) continue;
            if (ReferenceEquals(cur.Operand, anchor)) cur.Operand = guard[0];
            var targets = cur.Operand as Instruction[];
            if (targets != null)
                for (int k = 0; k < targets.Length; k++)
                    if (ReferenceEquals(targets[k], anchor)) targets[k] = guard[0];
        }
        changed.Add(update);
        log.Add("perf audio GameManager: skip idle ambiances loop in GameManager.Update");
        return 1;
    }

    static int HookBerserkGlitch(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                 List<string> log, List<string> errors)
    {
        TypeDefinition cz = module.GetType("CameraZoom");
        MethodDefinition activeM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "ActiveBerserk" && x.HasBody);
        MethodDefinition endM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "EndBerserk" && x.HasBody);
        MethodDefinition updateM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "Update" && x.HasBody);
        FieldDefinition glitchField = cz == null ? null : cz.Fields.SingleOrDefault(f => f.Name == "glitch");
        FieldDefinition endTimerField = cz == null ? null : cz.Fields.SingleOrDefault(f => f.Name == "end_timer");
        TypeDefinition glitchType = module.GetType("GlitchEffect");
        FieldDefinition fGlitchUp = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "glitchup");
        FieldDefinition fGlitchDown = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "glitchdown");
        FieldDefinition fFlicker = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "flicker");
        FieldDefinition fGlitchUpTime = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "glitchupTime");
        FieldDefinition fGlitchDownTime = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "glitchdownTime");
        FieldDefinition fFlickerTime = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "flickerTime");
        TypeDefinition lensType = module.GetType("Colorful.LensDistortionBlur");
        MethodDefinition lensRender = lensType == null ? null : lensType.Methods.SingleOrDefault(x => x.Name == "OnRenderImage" && x.HasBody);
        if (cz == null || activeM == null || endM == null || updateM == null || glitchField == null ||
            endTimerField == null || glitchType == null || fGlitchUp == null || fGlitchDown == null ||
            fFlicker == null || fGlitchUpTime == null || fGlitchDownTime == null || fFlickerTime == null ||
            lensRender == null)
        {
            errors.Add("perf berserk glitch: NO MATCH (CameraZoom / GlitchEffect timer fields / LensDistortionBlur.OnRenderImage)");
            return 0;
        }

        // Expose GlitchEffect's timer fields within MRB.Game so LensDistortionBlur.OnRenderImage can pass them by ref.
        fGlitchUp.IsAssembly = true;
        fGlitchDown.IsAssembly = true;
        fFlicker.IsAssembly = true;
        fGlitchUpTime.IsAssembly = true;
        fGlitchDownTime.IsAssembly = true;
        fFlickerTime.IsAssembly = true;

        // 1. Replace `this.glitch.enabled = true;` in CameraZoom.ActiveBerserk with
        //    `this.glitch.enabled = MrbPerf.EnableBerserkGlitch(this.glitch);`.
        Repairs.Cleanup.LongBranches(activeM.Body);
        var instrs = activeM.Body.Instructions;
        int hits = 0;
        for (int i = 2; i < instrs.Count; i++)
        {
            if (instrs[i - 2].OpCode == OpCodes.Ldfld && instrs[i - 2].Operand == glitchField &&
                instrs[i - 1].OpCode == OpCodes.Ldc_I4_1 &&
                IsCall(instrs[i], "System.Void UnityEngine.Behaviour::set_enabled(System.Boolean)"))
            {
                var helper = new MethodReference("EnableBerserkGlitch", module.TypeSystem.Boolean, perfType) { HasThis = false };
                helper.Parameters.Add(new ParameterDefinition(glitchType));
                ILProcessor il = activeM.Body.GetILProcessor();
                Instruction ldcTrue = instrs[i - 1];
                Instruction dup = il.Create(OpCodes.Dup);
                Instruction call = il.Create(OpCodes.Call, helper);
                il.InsertBefore(ldcTrue, dup);
                il.Replace(ldcTrue, call);
                changed.Add(activeM);
                hits++;
                i++;  // advance past inserted dup
            }
        }
        if (hits != 1)
        {
            errors.Add("perf berserk glitch: expected 1 glitch.enabled=true site in CameraZoom.ActiveBerserk, got " + hits);
            return 0;
        }

        // 2. Clear suppressed glitch state at entry of CameraZoom.EndBerserk().
        {
            Repairs.Cleanup.LongBranches(endM.Body);
            var clearRef = new MethodReference("ClearBerserkGlitch", module.TypeSystem.Void, perfType) { HasThis = false };
            clearRef.Parameters.Add(new ParameterDefinition(glitchType));
            ILProcessor il = endM.Body.GetILProcessor();
            Instruction first = endM.Body.Instructions[0];
            Instruction ld0 = il.Create(OpCodes.Ldarg_0);
            Instruction ldf = il.Create(OpCodes.Ldfld, glitchField);
            Instruction call = il.Create(OpCodes.Call, clearRef);
            il.InsertBefore(first, ld0);
            il.InsertBefore(first, ldf);
            il.InsertBefore(first, call);
            Retarget(endM.Body, first, ld0);
            changed.Add(endM);
        }

        // 3. Synchronize pause/unpause suppression at entry of CameraZoom.Update() (same timing as CameraZoom's own check).
        {
            Repairs.Cleanup.LongBranches(updateM.Body);
            var syncRef = new MethodReference("SyncBerserkGlitchPause", module.TypeSystem.Void, perfType) { HasThis = false };
            syncRef.Parameters.Add(new ParameterDefinition(glitchType));
            syncRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
            ILProcessor il = updateM.Body.GetILProcessor();
            Instruction first = updateM.Body.Instructions[0];
            Instruction ld0a = il.Create(OpCodes.Ldarg_0);
            Instruction ldfg = il.Create(OpCodes.Ldfld, glitchField);
            Instruction ld0b = il.Create(OpCodes.Ldarg_0);
            Instruction ldfe = il.Create(OpCodes.Ldfld, endTimerField);
            Instruction call = il.Create(OpCodes.Call, syncRef);
            il.InsertBefore(first, ld0a);
            il.InsertBefore(first, ldfg);
            il.InsertBefore(first, ld0b);
            il.InsertBefore(first, ldfe);
            il.InsertBefore(first, call);
            Retarget(updateM.Body, first, ld0a);
            changed.Add(updateM);
        }

        // 4. Advance GlitchEffect's own timer fields + UnityEngine.Random draws at entry of LensDistortionBlur.OnRenderImage
        //    (same camera, same render pass) when Berserk glitch is suppressed.
        {
            Repairs.Cleanup.LongBranches(lensRender.Body);
            var getRef = new MethodReference("GetSuppressedBerserkGlitch", glitchType, perfType) { HasThis = false };
            var stepRef = new MethodReference("StepGlitchTimers", module.TypeSystem.Void, perfType) { HasThis = false };
            var floatByRef = new ByReferenceType(module.TypeSystem.Single);
            stepRef.Parameters.Add(new ParameterDefinition(glitchType));
            for (int k = 0; k < 6; k++) stepRef.Parameters.Add(new ParameterDefinition(floatByRef));

            lensRender.Body.InitLocals = true;
            var gLocal = new VariableDefinition(glitchType);
            lensRender.Body.Variables.Add(gLocal);

            ILProcessor il = lensRender.Body.GetILProcessor();
            Instruction first = lensRender.Body.Instructions[0];
            var added = new[]
            {
                il.Create(OpCodes.Call, getRef),
                il.Create(OpCodes.Stloc, gLocal),
                il.Create(OpCodes.Ldloc, gLocal),
                il.Create(OpCodes.Brfalse, first),
                il.Create(OpCodes.Ldloc, gLocal),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fGlitchUp),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fGlitchDown),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fFlicker),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fGlitchUpTime),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fGlitchDownTime),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fFlickerTime),
                il.Create(OpCodes.Call, stepRef),
            };
            foreach (Instruction ins in added) il.InsertBefore(first, ins);
            Retarget(lensRender.Body, first, added[0], added[3]);
            changed.Add(lensRender);
        }

        log.Add("perf berserk glitch: CameraZoom.ActiveBerserk/EndBerserk/Update + LensDistortionBlur.OnRenderImage gate null-displacement GlitchEffect while preserving RNG and in-place timers");
        return 4;
    }

    static int HookEndGameEffects(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                  List<string> log, List<string> errors)
    {
        TypeDefinition cz = module.GetType("CameraZoom");
        MethodDefinition activeEndM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "ActiveEndGame" && x.HasBody);
        MethodDefinition updateM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "Update" && x.HasBody);
        FieldDefinition glitchField = cz == null ? null : cz.Fields.SingleOrDefault(f => f.Name == "glitch");
        FieldDefinition sunField = cz == null ? null : cz.Fields.SingleOrDefault(f => f.Name == "sun_shaft");
        FieldDefinition wiggleField = cz == null ? null : cz.Fields.SingleOrDefault(f => f.Name == "wiggle");
        TypeDefinition glitchType = module.GetType("GlitchEffect");
        TypeDefinition sunType = module.GetType("SunshaftEffect");
        TypeDefinition wiggleType = module.GetType("Colorful.Wiggle");
        MethodDefinition wiggleRender = wiggleType == null ? null : wiggleType.Methods.SingleOrDefault(x => x.Name == "OnRenderImage" && x.HasBody);
        FieldDefinition fGlitchUp = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "glitchup");
        FieldDefinition fGlitchDown = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "glitchdown");
        FieldDefinition fFlicker = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "flicker");
        FieldDefinition fGlitchUpTime = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "glitchupTime");
        FieldDefinition fGlitchDownTime = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "glitchdownTime");
        FieldDefinition fFlickerTime = glitchType == null ? null : glitchType.Fields.SingleOrDefault(f => f.Name == "flickerTime");
        if (cz == null || activeEndM == null || updateM == null || glitchField == null || sunField == null ||
            wiggleField == null || glitchType == null || sunType == null || wiggleType == null || wiggleRender == null ||
            fGlitchUp == null || fGlitchDown == null || fFlicker == null || fGlitchUpTime == null ||
            fGlitchDownTime == null || fFlickerTime == null)
        {
            errors.Add("perf endgame effects: NO MATCH (CameraZoom / SunshaftEffect / Wiggle / GlitchEffect)");
            return 0;
        }

        // 1. In CameraZoom.ActiveEndGame(): gate null-displacement GlitchEffect and apply Vita Sunshaft/Wiggle policy.
        {
            Repairs.Cleanup.LongBranches(activeEndM.Body);
            var instrs = activeEndM.Body.Instructions;
            int glitchHits = 0;
            for (int i = 2; i < instrs.Count; i++)
            {
                if (instrs[i - 2].OpCode == OpCodes.Ldfld && instrs[i - 2].Operand == glitchField &&
                    instrs[i - 1].OpCode == OpCodes.Ldc_I4_1 &&
                    IsCall(instrs[i], "System.Void UnityEngine.Behaviour::set_enabled(System.Boolean)"))
                {
                    var helper = new MethodReference("EnableEndGameGlitch", module.TypeSystem.Boolean, perfType) { HasThis = false };
                    helper.Parameters.Add(new ParameterDefinition(glitchType));
                    ILProcessor il = activeEndM.Body.GetILProcessor();
                    Instruction ldcTrue = instrs[i - 1];
                    il.InsertBefore(ldcTrue, il.Create(OpCodes.Dup));
                    il.Replace(ldcTrue, il.Create(OpCodes.Call, helper));
                    glitchHits++;
                    i++;
                }
            }
            if (glitchHits != 1)
            {
                errors.Add("perf endgame effects: expected 1 glitch.enabled=true in ActiveEndGame, got " + glitchHits);
                return 0;
            }
            var applyRef = new MethodReference("ApplyEndGameEffects", module.TypeSystem.Void, perfType) { HasThis = false };
            applyRef.Parameters.Add(new ParameterDefinition(sunType));
            applyRef.Parameters.Add(new ParameterDefinition(wiggleType));
            ILProcessor il2 = activeEndM.Body.GetILProcessor();
            Instruction lastRet = activeEndM.Body.Instructions[activeEndM.Body.Instructions.Count - 1];
            if (lastRet.OpCode != OpCodes.Ret)
            {
                errors.Add("perf endgame effects: ActiveEndGame does not end with ret");
                return 0;
            }
            var added = new[]
            {
                il2.Create(OpCodes.Ldarg_0),
                il2.Create(OpCodes.Ldfld, sunField),
                il2.Create(OpCodes.Ldarg_0),
                il2.Create(OpCodes.Ldfld, wiggleField),
                il2.Create(OpCodes.Call, applyRef),
            };
            foreach (Instruction ins in added) il2.InsertBefore(lastRet, ins);
            Retarget(activeEndM.Body, lastRet, added[0]);
            changed.Add(activeEndM);
        }

        // 2. In CameraZoom.Update() end_game teardown (right after sun_shaft.enabled=false; glitch.enabled=false;):
        //    clear suppressed glitch and restore Sunshaft/Wiggle settings.
        {
            Repairs.Cleanup.LongBranches(updateM.Body);
            var instrs = updateM.Body.Instructions;
            int teardownHits = 0;
            for (int i = 6; i < instrs.Count; i++)
            {
                if (instrs[i - 6].OpCode == OpCodes.Ldfld && instrs[i - 6].Operand == sunField &&
                    instrs[i - 5].OpCode == OpCodes.Ldc_I4_0 &&
                    IsCall(instrs[i - 4], "System.Void UnityEngine.Behaviour::set_enabled(System.Boolean)") &&
                    instrs[i - 2].OpCode == OpCodes.Ldfld && instrs[i - 2].Operand == glitchField &&
                    instrs[i - 1].OpCode == OpCodes.Ldc_I4_0 &&
                    IsCall(instrs[i], "System.Void UnityEngine.Behaviour::set_enabled(System.Boolean)"))
                {
                    var clearRef = new MethodReference("ClearBerserkGlitch", module.TypeSystem.Void, perfType) { HasThis = false };
                    clearRef.Parameters.Add(new ParameterDefinition(glitchType));
                    var restoreRef = new MethodReference("RestoreEndGameEffects", module.TypeSystem.Void, perfType) { HasThis = false };
                    restoreRef.Parameters.Add(new ParameterDefinition(sunType));
                    restoreRef.Parameters.Add(new ParameterDefinition(wiggleType));
                    ILProcessor il = updateM.Body.GetILProcessor();
                    Instruction anchor = instrs[i];
                    var after = new[]
                    {
                        il.Create(OpCodes.Ldarg_0),
                        il.Create(OpCodes.Ldfld, glitchField),
                        il.Create(OpCodes.Call, clearRef),
                        il.Create(OpCodes.Ldarg_0),
                        il.Create(OpCodes.Ldfld, sunField),
                        il.Create(OpCodes.Ldarg_0),
                        il.Create(OpCodes.Ldfld, wiggleField),
                        il.Create(OpCodes.Call, restoreRef),
                    };
                    Instruction cur = anchor;
                    foreach (Instruction ins in after)
                    {
                        il.InsertAfter(cur, ins);
                        cur = ins;
                    }
                    changed.Add(updateM);
                    teardownHits++;
                    i += after.Length;
                }
            }
            if (teardownHits != 1)
            {
                errors.Add("perf endgame effects: expected 1 end_game teardown in CameraZoom.Update, got " + teardownHits);
                return 0;
            }
        }

        // 3. Step suppressed GlitchEffect timers + RNG at entry of Colorful.Wiggle.OnRenderImage during ActiveEndGame.
        {
            Repairs.Cleanup.LongBranches(wiggleRender.Body);
            var getRef = new MethodReference("GetSuppressedBerserkGlitch", glitchType, perfType) { HasThis = false };
            var stepRef = new MethodReference("StepGlitchTimers", module.TypeSystem.Void, perfType) { HasThis = false };
            var floatByRef = new ByReferenceType(module.TypeSystem.Single);
            stepRef.Parameters.Add(new ParameterDefinition(glitchType));
            for (int k = 0; k < 6; k++) stepRef.Parameters.Add(new ParameterDefinition(floatByRef));

            wiggleRender.Body.InitLocals = true;
            var gLocal = new VariableDefinition(glitchType);
            wiggleRender.Body.Variables.Add(gLocal);

            ILProcessor il = wiggleRender.Body.GetILProcessor();
            Instruction first = wiggleRender.Body.Instructions[0];
            var added = new[]
            {
                il.Create(OpCodes.Call, getRef),
                il.Create(OpCodes.Stloc, gLocal),
                il.Create(OpCodes.Ldloc, gLocal),
                il.Create(OpCodes.Brfalse, first),
                il.Create(OpCodes.Ldloc, gLocal),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fGlitchUp),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fGlitchDown),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fFlicker),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fGlitchUpTime),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fGlitchDownTime),
                il.Create(OpCodes.Ldloc, gLocal), il.Create(OpCodes.Ldflda, fFlickerTime),
                il.Create(OpCodes.Call, stepRef),
            };
            foreach (Instruction ins in added) il.InsertBefore(first, ins);
            Retarget(wiggleRender.Body, first, added[0], added[3]);
            changed.Add(wiggleRender);
        }

        log.Add("perf endgame effects: ActiveEndGame suppresses null-displacement GlitchEffect (stepped in Wiggle.OnRenderImage) + Vita Low/2-iter Sunshafts & Simple Wiggle");
        return 3;
    }

    static int HookNeutralRgbSplit(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                   List<string> log, List<string> errors)
    {
        TypeDefinition cz = module.GetType("CameraZoom");
        FieldDefinition rgbField = cz == null ? null : cz.Fields.SingleOrDefault(f => f.Name == "rgb_split");
        TypeDefinition rgbType = module.GetType("Colorful.RGBSplit");
        FieldDefinition amountField = rgbType == null ? null : rgbType.Fields.SingleOrDefault(f => f.Name == "Amount");
        MethodDefinition actM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "ActivateRGBSplitEffect" && x.HasBody);
        MethodDefinition updRgbM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "UpdateRGBSplitEffect" && x.HasBody);
        MethodDefinition actEndM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "ActiveEndGame" && x.HasBody);
        MethodDefinition endEndM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "EndEndGame" && x.HasBody);
        MethodDefinition updateM = cz == null ? null : cz.Methods.SingleOrDefault(x => x.Name == "Update" && x.HasBody);
        if (cz == null || rgbField == null || rgbType == null || amountField == null ||
            actM == null || updRgbM == null || actEndM == null || endEndM == null || updateM == null)
        {
            errors.Add("perf neutral rgbsplit: NO MATCH (CameraZoom / Colorful.RGBSplit)");
            return 0;
        }

        var syncRef = new MethodReference("SyncRgbSplit", module.TypeSystem.Void, perfType) { HasThis = false };
        syncRef.Parameters.Add(new ParameterDefinition(rgbType));
        syncRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));
        var syncAmtRef = new MethodReference("SyncRgbSplitAmount", module.TypeSystem.Void, perfType) { HasThis = false };
        syncAmtRef.Parameters.Add(new ParameterDefinition(rgbType));
        var isActiveRef = new MethodReference("IsRgbSplitActive", module.TypeSystem.Boolean, perfType) { HasThis = false };
        isActiveRef.Parameters.Add(new ParameterDefinition(rgbType));

        Action<MethodDefinition, bool> appendSync = (m, wanted) =>
        {
            Repairs.Cleanup.LongBranches(m.Body);
            ILProcessor il = m.Body.GetILProcessor();
            Instruction lastRet = m.Body.Instructions[m.Body.Instructions.Count - 1];
            var added = new[]
            {
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, rgbField),
                il.Create(wanted ? OpCodes.Ldc_I4_1 : OpCodes.Ldc_I4_0),
                il.Create(OpCodes.Call, syncRef),
            };
            foreach (Instruction ins in added) il.InsertBefore(lastRet, ins);
            Retarget(m.Body, lastRet, added[0]);
            changed.Add(m);
        };

        appendSync(actM, true);
        appendSync(actEndM, true);
        appendSync(endEndM, false);

        // UpdateRGBSplitEffect: sync enabled state after Amount write.
        {
            Repairs.Cleanup.LongBranches(updRgbM.Body);
            ILProcessor il = updRgbM.Body.GetILProcessor();
            Instruction lastRet = updRgbM.Body.Instructions[updRgbM.Body.Instructions.Count - 1];
            var added = new[]
            {
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, rgbField),
                il.Create(OpCodes.Call, syncAmtRef),
            };
            foreach (Instruction ins in added) il.InsertBefore(lastRet, ins);
            Retarget(updRgbM.Body, lastRet, added[0]);
            changed.Add(updRgbM);
        }

        // CameraZoom.Update: replace rgb_split.enabled check with IsRgbSplitActive, sync after Amount decay and disable.
        {
            Repairs.Cleanup.LongBranches(updateM.Body);
            var instrs = updateM.Body.Instructions;
            int checkHits = 0, amtHits = 0, disHits = 0;
            for (int i = 1; i < instrs.Count; i++)
            {
                if (instrs[i - 1].OpCode == OpCodes.Ldfld && instrs[i - 1].Operand == rgbField &&
                    IsCall(instrs[i], "System.Boolean UnityEngine.Behaviour::get_enabled()"))
                {
                    instrs[i].OpCode = OpCodes.Call;
                    instrs[i].Operand = isActiveRef;
                    checkHits++;
                }
                else if (instrs[i].OpCode == OpCodes.Stfld && instrs[i].Operand == amountField)
                {
                    ILProcessor il = updateM.Body.GetILProcessor();
                    Instruction cur = instrs[i];
                    var after = new[]
                    {
                        il.Create(OpCodes.Ldarg_0),
                        il.Create(OpCodes.Ldfld, rgbField),
                        il.Create(OpCodes.Call, syncAmtRef),
                    };
                    foreach (Instruction ins in after)
                    {
                        il.InsertAfter(cur, ins);
                        cur = ins;
                    }
                    amtHits++;
                    i += after.Length;
                }
                else if (i >= 2 && instrs[i - 2].OpCode == OpCodes.Ldfld && instrs[i - 2].Operand == rgbField &&
                         instrs[i - 1].OpCode == OpCodes.Ldc_I4_0 &&
                         IsCall(instrs[i], "System.Void UnityEngine.Behaviour::set_enabled(System.Boolean)"))
                {
                    ILProcessor il = updateM.Body.GetILProcessor();
                    Instruction cur = instrs[i];
                    var after = new[]
                    {
                        il.Create(OpCodes.Ldarg_0),
                        il.Create(OpCodes.Ldfld, rgbField),
                        il.Create(OpCodes.Ldc_I4_0),
                        il.Create(OpCodes.Call, syncRef),
                    };
                    foreach (Instruction ins in after)
                    {
                        il.InsertAfter(cur, ins);
                        cur = ins;
                    }
                    disHits++;
                    i += after.Length;
                }
            }
            if (checkHits != 1 || amtHits != 1 || disHits != 1)
            {
                errors.Add("perf neutral rgbsplit: CameraZoom.Update expected 1/1/1 hits, got " + checkHits + "/" + amtHits + "/" + disHits);
                return 0;
            }
            changed.Add(updateM);
        }

        log.Add("perf neutral rgbsplit: disable Colorful.RGBSplit when Amount == 0 while keeping Angle and CameraZoom.Update exact");
        return 5;
    }

    static int HookBossBubbleFast(ModuleDefinition module, TypeReference perfType, AssemblyNameReference scope,
                                  HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition bb = module.GetType("BossBubble");
        if (bb == null)
        {
            errors.Add("perf boss bubble: NO MATCH (BossBubble)");
            return 0;
        }
        FieldDefinition fShadow = bb.Fields.SingleOrDefault(f => f.Name == "shadow");
        FieldDefinition fSr = bb.Fields.SingleOrDefault(f => f.Name == "sprite_renderer");
        FieldDefinition fMoveDir = bb.Fields.SingleOrDefault(f => f.Name == "move_dir");
        FieldDefinition fMoveSpeed = bb.Fields.SingleOrDefault(f => f.Name == "move_speed");
        FieldDefinition fMoveAngle = bb.Fields.SingleOrDefault(f => f.Name == "move_angle");
        FieldDefinition fShadowDecal = bb.Fields.SingleOrDefault(f => f.Name == "shadow_decal");
        MethodDefinition mAwake = bb.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters && m.HasBody);
        MethodDefinition mStartMove = bb.Methods.SingleOrDefault(m => m.Name == "StartMovement" && m.Parameters.Count == 3 && m.HasBody);
        MethodDefinition mUpdate = bb.Methods.SingleOrDefault(m => m.Name == "Update" && !m.HasParameters && m.HasBody);
        MethodDefinition mLate = bb.Methods.SingleOrDefault(m => m.Name == "LateUpdate" && !m.HasParameters && m.HasBody);
        if (fShadow == null || fSr == null || fMoveDir == null || fMoveSpeed == null || fMoveAngle == null ||
            fShadowDecal == null || mAwake == null || mStartMove == null || mUpdate == null || mLate == null)
        {
            errors.Add("perf boss bubble: missing expected fields or methods on BossBubble");
            return 0;
        }

        var cacheType = new TypeReference(Compat, "MrbBubbleCache", module, scope) { IsValueType = true };
        var cacheField = new FieldDefinition("__mrb_bubble_cache", FieldAttributes.Private, cacheType);
        bb.Fields.Add(cacheField);
        var cacheByRef = new ByReferenceType(cacheType);

        var resetRef = new MethodReference("ResetBubbleCache", module.TypeSystem.Void, perfType) { HasThis = false };
        resetRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        foreach (MethodDefinition rm in new[] { mAwake, mStartMove })
        {
            Repairs.Cleanup.LongBranches(rm.Body);
            ILProcessor il = rm.Body.GetILProcessor();
            Instruction lastRet = rm.Body.Instructions[rm.Body.Instructions.Count - 1];
            var added = new[]
            {
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldflda, cacheField),
                il.Create(OpCodes.Call, resetRef),
            };
            foreach (Instruction ins in added) il.InsertBefore(lastRet, ins);
            Retarget(rm.Body, lastRet, added[0]);
            changed.Add(rm);
        }

        TypeReference compType = null;
        foreach (Instruction ins in mUpdate.Body.Instructions)
        {
            if (IsCall(ins, "UnityEngine.Transform UnityEngine.Component::get_transform()"))
            {
                compType = ((MethodReference)ins.Operand).DeclaringType;
                break;
            }
        }
        if (compType == null)
        {
            errors.Add("perf boss bubble: failed to resolve UnityEngine.Component type");
            return 0;
        }

        // Replace BossBubble.Update body with single call to MrbPerf.UpdateBossBubble.
        {
            var updRef = new MethodReference("UpdateBossBubble", module.TypeSystem.Void, perfType) { HasThis = false };
            updRef.Parameters.Add(new ParameterDefinition(compType));
            updRef.Parameters.Add(new ParameterDefinition(fShadow.FieldType));
            updRef.Parameters.Add(new ParameterDefinition(fMoveDir.FieldType));
            updRef.Parameters.Add(new ParameterDefinition(fMoveSpeed.FieldType));
            updRef.Parameters.Add(new ParameterDefinition(fMoveAngle.FieldType));
            updRef.Parameters.Add(new ParameterDefinition(fShadowDecal.FieldType));
            updRef.Parameters.Add(new ParameterDefinition(cacheByRef));

            mUpdate.Body.Instructions.Clear();
            mUpdate.Body.Variables.Clear();
            mUpdate.Body.ExceptionHandlers.Clear();
            ILProcessor il = mUpdate.Body.GetILProcessor();
            il.Append(il.Create(OpCodes.Ldarg_0));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fShadow));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fMoveDir));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fMoveSpeed));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fMoveAngle));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fShadowDecal));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldflda, cacheField));
            il.Append(il.Create(OpCodes.Call, updRef));
            il.Append(il.Create(OpCodes.Ret));
            changed.Add(mUpdate);
        }

        // Replace BossBubble.LateUpdate body with single call to MrbPerf.UpdateBossBubbleSorting.
        {
            var sortRef = new MethodReference("UpdateBossBubbleSorting", module.TypeSystem.Void, perfType) { HasThis = false };
            sortRef.Parameters.Add(new ParameterDefinition(compType));
            sortRef.Parameters.Add(new ParameterDefinition(fSr.FieldType));
            sortRef.Parameters.Add(new ParameterDefinition(fShadowDecal.FieldType));
            sortRef.Parameters.Add(new ParameterDefinition(cacheByRef));

            mLate.Body.Instructions.Clear();
            mLate.Body.Variables.Clear();
            mLate.Body.ExceptionHandlers.Clear();
            ILProcessor il = mLate.Body.GetILProcessor();
            il.Append(il.Create(OpCodes.Ldarg_0));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fSr));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fShadowDecal));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldflda, cacheField));
            il.Append(il.Create(OpCodes.Call, sortRef));
            il.Append(il.Create(OpCodes.Ret));
            changed.Add(mLate);
        }

        log.Add("perf boss bubble: BossBubble.Update/LateUpdate fast path with cached Transform, one-time rotation, and sortingOrder guard");
        return 4;
    }

    static int HookFdzIdle(ModuleDefinition module, TypeReference perfType,
                           HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition fdz = module.GetType("FallDetectionZone");
        if (fdz == null)
        {
            errors.Add("perf fdz idle: NO MATCH (FallDetectionZone)");
            return 0;
        }
        FieldDefinition fCanHurt = fdz.Fields.SingleOrDefault(f => f.Name == "can_hurt");
        MethodDefinition mAwake = fdz.Methods.SingleOrDefault(m => m.Name == "Awake" && !m.HasParameters && m.HasBody);
        MethodDefinition mHurtHard = fdz.Methods.SingleOrDefault(m => m.Name == "HurtHard" && m.Parameters.Count == 1 && m.HasBody);
        MethodDefinition mEjection = fdz.Methods.SingleOrDefault(m => m.Name == "Ejection" && m.Parameters.Count == 1 && m.HasBody);
        MethodDefinition mLand = fdz.Methods.SingleOrDefault(m => m.Name == "Land" && !m.HasParameters && m.HasBody);
        MethodDefinition mStay = fdz.Methods.SingleOrDefault(m => m.Name == "OnTriggerStay2D" && m.Parameters.Count == 1);
        if (fCanHurt == null || mAwake == null || mHurtHard == null || mEjection == null || mLand == null || mStay == null)
        {
            errors.Add("perf fdz idle: missing expected fields/methods on FallDetectionZone");
            return 0;
        }

        TypeReference col2dType = mStay.Parameters[0].ParameterType;
        TypeReference compType = null;
        foreach (Instruction ins in mAwake.Body.Instructions)
        {
            if (IsCall(ins, "UnityEngine.Transform UnityEngine.Component::get_transform()"))
            {
                compType = ((MethodReference)ins.Operand).DeclaringType;
                break;
            }
        }
        if (compType == null)
        {
            errors.Add("perf fdz idle: failed to resolve UnityEngine.Component type");
            return 0;
        }

        var colField = new FieldDefinition("__mrb_fdz_col", FieldAttributes.Private, col2dType);
        fdz.Fields.Add(colField);

        var syncRef = new MethodReference("SyncFdzCollider", module.TypeSystem.Void, perfType) { HasThis = false };
        syncRef.Parameters.Add(new ParameterDefinition(compType));
        syncRef.Parameters.Add(new ParameterDefinition(new ByReferenceType(col2dType)));
        syncRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));

        int hooks = 0;
        foreach (MethodDefinition m in new[] { mAwake, mHurtHard, mEjection, mLand })
        {
            Repairs.Cleanup.LongBranches(m.Body);
            ILProcessor il = m.Body.GetILProcessor();
            var rets = m.Body.Instructions.Where(x => x.OpCode == OpCodes.Ret).ToList();
            foreach (Instruction ret in rets)
            {
                var added = new[]
                {
                    il.Create(OpCodes.Ldarg_0),
                    il.Create(OpCodes.Ldarg_0),
                    il.Create(OpCodes.Ldflda, colField),
                    il.Create(OpCodes.Ldarg_0),
                    il.Create(OpCodes.Ldfld, fCanHurt),
                    il.Create(OpCodes.Call, syncRef),
                };
                foreach (Instruction ins in added) il.InsertBefore(ret, ins);
                Retarget(m.Body, ret, added[0]);
                hooks++;
            }
            changed.Add(m);
        }
        log.Add("perf fdz idle: FallDetectionZone collider sync on Awake/HurtHard/Ejection/Land (" + hooks + " exit sites)");
        return hooks;
    }

    static int HookHintIdle(ModuleDefinition module, TypeReference perfType, AssemblyNameReference scope,
                            HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition ph = module.GetType("PlayerHint");
        if (ph == null)
        {
            errors.Add("perf hint idle: NO MATCH (PlayerHint)");
            return 0;
        }
        FieldDefinition fBubble = ph.Fields.SingleOrDefault(f => f.Name == "bubble");
        FieldDefinition fIcon = ph.Fields.SingleOrDefault(f => f.Name == "icon");
        MethodDefinition mSetVis = ph.Methods.SingleOrDefault(m => m.Name == "SetVisible" && m.Parameters.Count == 1 && m.HasBody);
        MethodDefinition mFixed = ph.Methods.SingleOrDefault(m => m.Name == "FixedUpdate" && !m.HasParameters && m.HasBody);
        if (fBubble == null || fIcon == null || mSetVis == null || mFixed == null)
        {
            errors.Add("perf hint idle: missing expected fields/methods on PlayerHint");
            return 0;
        }

        var cacheType = new TypeReference(Compat, "MrbHintCache", module, scope) { IsValueType = true };
        var cacheField = new FieldDefinition("__mrb_hint_cache", FieldAttributes.Private, cacheType);
        ph.Fields.Add(cacheField);
        var cacheByRef = new ByReferenceType(cacheType);

        var syncRef = new MethodReference("SyncHintVisible", module.TypeSystem.Void, perfType) { HasThis = false };
        syncRef.Parameters.Add(new ParameterDefinition(fBubble.FieldType));
        syncRef.Parameters.Add(new ParameterDefinition(fIcon.FieldType));
        syncRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));
        syncRef.Parameters.Add(new ParameterDefinition(cacheByRef));

        Repairs.Cleanup.LongBranches(mSetVis.Body);
        ILProcessor il = mSetVis.Body.GetILProcessor();
        var rets = mSetVis.Body.Instructions.Where(x => x.OpCode == OpCodes.Ret).ToList();
        int hooks = 0;
        foreach (Instruction ret in rets)
        {
            var added = new[]
            {
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, fBubble),
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, fIcon),
                il.Create(OpCodes.Ldarg_1),
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldflda, cacheField),
                il.Create(OpCodes.Call, syncRef),
            };
            foreach (Instruction ins in added) il.InsertBefore(ret, ins);
            Retarget(mSetVis.Body, ret, added[0]);
            hooks++;
        }
        changed.Add(mSetVis);

        var tickRef = new MethodReference("TickHintIdle", module.TypeSystem.Void, perfType) { HasThis = false };
        tickRef.Parameters.Add(new ParameterDefinition(cacheByRef));
        Repairs.Cleanup.LongBranches(mFixed.Body);
        ILProcessor fil = mFixed.Body.GetILProcessor();
        Instruction first = mFixed.Body.Instructions[0];
        var fAdded = new[]
        {
            fil.Create(OpCodes.Ldarg_0),
            fil.Create(OpCodes.Ldflda, cacheField),
            fil.Create(OpCodes.Call, tickRef),
        };
        foreach (Instruction ins in fAdded) fil.InsertBefore(first, ins);
        changed.Add(mFixed);
        hooks++;

        log.Add("perf hint idle: PlayerHint.SetVisible/FixedUpdate guards BubbleHint LayoutGroup/Image/icon (" + hooks + " sites)");
        return hooks;
    }

    static int HookCorpseIdle(ModuleDefinition module, TypeReference perfType, AssemblyNameReference scope,
                              HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition cp = module.GetType("Corpse");
        if (cp == null)
        {
            errors.Add("perf corpse idle: NO MATCH (Corpse)");
            return 0;
        }
        FieldDefinition fEjected = cp.Fields.SingleOrDefault(f => f.Name == "ejected");
        FieldDefinition fSlide = cp.Fields.SingleOrDefault(f => f.Name == "slide_speed");
        FieldDefinition fGround = cp.Fields.SingleOrDefault(f => f.Name == "ground_body");
        FieldDefinition fSr = cp.Fields.SingleOrDefault(f => f.Name == "sprite_renderer");
        MethodDefinition mFixed = cp.Methods.SingleOrDefault(m => m.Name == "FixedUpdate" && !m.HasParameters && m.HasBody);
        MethodDefinition mLate = cp.Methods.SingleOrDefault(m => m.Name == "LateUpdate" && !m.HasParameters && m.HasBody);
        MethodDefinition mEject = cp.Methods.SingleOrDefault(m => m.Name == "Eject" && m.Parameters.Count == 1 && m.HasBody);
        MethodDefinition mLand = cp.Methods.SingleOrDefault(m => m.Name == "Land" && !m.HasParameters && m.HasBody);
        if (fEjected == null || fSlide == null || fGround == null || fSr == null ||
            mFixed == null || mLate == null || mEject == null || mLand == null)
        {
            errors.Add("perf corpse idle: missing expected fields/methods on Corpse");
            return 0;
        }

        TypeReference compType = null;
        foreach (Instruction ins in mLate.Body.Instructions)
        {
            if (IsCall(ins, "UnityEngine.Transform UnityEngine.Component::get_transform()"))
            {
                compType = ((MethodReference)ins.Operand).DeclaringType;
                break;
            }
        }
        if (compType == null)
        {
            errors.Add("perf corpse idle: failed to resolve UnityEngine.Component type");
            return 0;
        }

        var cacheType = new TypeReference(Compat, "MrbCorpseCache", module, scope) { IsValueType = true };
        var cacheField = new FieldDefinition("__mrb_corpse_cache", FieldAttributes.Private, cacheType);
        cp.Fields.Add(cacheField);
        var cacheByRef = new ByReferenceType(cacheType);

        var resetRef = new MethodReference("ResetCorpseCache", module.TypeSystem.Void, perfType) { HasThis = false };
        resetRef.Parameters.Add(new ParameterDefinition(cacheByRef));
        foreach (MethodDefinition rm in new[] { mEject, mLand })
        {
            Repairs.Cleanup.LongBranches(rm.Body);
            ILProcessor il = rm.Body.GetILProcessor();
            var rets = rm.Body.Instructions.Where(x => x.OpCode == OpCodes.Ret).ToList();
            foreach (Instruction ret in rets)
            {
                var added = new[]
                {
                    il.Create(OpCodes.Ldarg_0),
                    il.Create(OpCodes.Ldflda, cacheField),
                    il.Create(OpCodes.Call, resetRef),
                };
                foreach (Instruction ins in added) il.InsertBefore(ret, ins);
                Retarget(rm.Body, ret, added[0]);
            }
            changed.Add(rm);
        }

        // Corpse.FixedUpdate: early-return when settled at rest, mark settled on exit.
        {
            var skipRef = new MethodReference("ShouldSkipCorpseFixed", module.TypeSystem.Boolean, perfType) { HasThis = false };
            skipRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));
            skipRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
            skipRef.Parameters.Add(new ParameterDefinition(fGround.FieldType));
            skipRef.Parameters.Add(new ParameterDefinition(cacheByRef));

            var markRef = new MethodReference("MarkCorpseFixedDone", module.TypeSystem.Void, perfType) { HasThis = false };
            markRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));
            markRef.Parameters.Add(new ParameterDefinition(module.TypeSystem.Single));
            markRef.Parameters.Add(new ParameterDefinition(fGround.FieldType));
            markRef.Parameters.Add(new ParameterDefinition(cacheByRef));

            Repairs.Cleanup.LongBranches(mFixed.Body);
            ILProcessor il = mFixed.Body.GetILProcessor();
            var origRets = mFixed.Body.Instructions.Where(x => x.OpCode == OpCodes.Ret).ToList();
            foreach (Instruction ret in origRets)
            {
                var added = new[]
                {
                    il.Create(OpCodes.Ldarg_0),
                    il.Create(OpCodes.Ldfld, fEjected),
                    il.Create(OpCodes.Ldarg_0),
                    il.Create(OpCodes.Ldfld, fSlide),
                    il.Create(OpCodes.Ldarg_0),
                    il.Create(OpCodes.Ldfld, fGround),
                    il.Create(OpCodes.Ldarg_0),
                    il.Create(OpCodes.Ldflda, cacheField),
                    il.Create(OpCodes.Call, markRef),
                };
                foreach (Instruction ins in added) il.InsertBefore(ret, ins);
                Retarget(mFixed.Body, ret, added[0]);
            }

            Instruction origFirst = mFixed.Body.Instructions[0];
            var entry = new[]
            {
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, fEjected),
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, fSlide),
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, fGround),
                il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldflda, cacheField),
                il.Create(OpCodes.Call, skipRef),
                il.Create(OpCodes.Brfalse, origFirst),
                il.Create(OpCodes.Ret),
            };
            foreach (Instruction ins in entry) il.InsertBefore(origFirst, ins);
            changed.Add(mFixed);
        }

        // Corpse.LateUpdate: replace with guarded sortingOrder + localScale sync.
        {
            var lateRef = new MethodReference("UpdateCorpseLate", module.TypeSystem.Void, perfType) { HasThis = false };
            lateRef.Parameters.Add(new ParameterDefinition(compType));
            lateRef.Parameters.Add(new ParameterDefinition(fSr.FieldType));
            lateRef.Parameters.Add(new ParameterDefinition(fGround.FieldType));
            lateRef.Parameters.Add(new ParameterDefinition(cacheByRef));

            mLate.Body.Instructions.Clear();
            mLate.Body.Variables.Clear();
            mLate.Body.ExceptionHandlers.Clear();
            ILProcessor il = mLate.Body.GetILProcessor();
            il.Append(il.Create(OpCodes.Ldarg_0));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fSr));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldfld, fGround));
            il.Append(il.Create(OpCodes.Ldarg_0)); il.Append(il.Create(OpCodes.Ldflda, cacheField));
            il.Append(il.Create(OpCodes.Call, lateRef));
            il.Append(il.Create(OpCodes.Ret));
            changed.Add(mLate);
        }

        log.Add("perf corpse idle: Corpse.FixedUpdate settled skip + Corpse.LateUpdate guarded sortingOrder/localScale");
        return 4;
    }

    static int HookWeaponAndImpactIdle(ModuleDefinition module, TypeReference perfType, AssemblyNameReference scope,
                                       HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        int total = 0;

        // 1. Weapon.CheckBottom: replace GetComponent<Rigidbody2D>() with body_rigidbody2D, guard zero-velocity writes.
        TypeDefinition wp = module.GetType("Weapon");
        FieldDefinition fBodyRb = wp == null ? null : wp.Fields.SingleOrDefault(f => f.Name == "body_rigidbody2D");
        MethodDefinition mCheckBottom = wp == null ? null : wp.Methods.SingleOrDefault(m => m.Name == "CheckBottom" && !m.HasParameters && m.HasBody);
        MethodDefinition mUpdateBoxes = wp == null ? null : wp.Methods.SingleOrDefault(m => m.Name == "UpdateBoxes" && !m.HasParameters && m.HasBody);
        if (wp == null || fBodyRb == null || mCheckBottom == null || mUpdateBoxes == null)
        {
            errors.Add("perf weapon idle: NO MATCH (Weapon.CheckBottom/UpdateBoxes/body_rigidbody2D)");
            return 0;
        }

        {
            Repairs.Cleanup.LongBranches(mCheckBottom.Body);
            ILProcessor il = mCheckBottom.Body.GetILProcessor();
            int rbGets = 0;
            int velZeros = 0;
            MethodReference getBodyRef = null;
            MethodReference zeroVelRef = null;

            var insList = mCheckBottom.Body.Instructions.ToList();
            foreach (Instruction ins in insList)
            {
                var gim = ins.Operand as GenericInstanceMethod;
                if ((ins.OpCode == OpCodes.Call || ins.OpCode == OpCodes.Callvirt) && gim != null &&
                    gim.ElementMethod.Name == "GetComponent" && gim.GenericArguments.Count == 1 &&
                    gim.GenericArguments[0].FullName == "UnityEngine.Rigidbody2D")
                {
                    if (getBodyRef == null)
                    {
                        getBodyRef = new MethodReference("GetWeaponBodyRb", fBodyRb.FieldType, perfType) { HasThis = false };
                        getBodyRef.Parameters.Add(new ParameterDefinition(gim.DeclaringType));
                        getBodyRef.Parameters.Add(new ParameterDefinition(fBodyRb.FieldType));
                    }
                    // Stack already has receiver (this); push cached body_rigidbody2D and call helper.
                    Instruction ldThis = il.Create(OpCodes.Ldarg_0);
                    Instruction ldCached = il.Create(OpCodes.Ldfld, fBodyRb);
                    il.InsertBefore(ins, ldThis);
                    il.InsertBefore(ins, ldCached);
                    ins.OpCode = OpCodes.Call;
                    ins.Operand = getBodyRef;
                    rbGets++;
                    changed.Add(mCheckBottom);
                    continue;
                }
                if ((IsCall(ins, "System.Void UnityEngine.Rigidbody2D::set_velocity(UnityEngine.Vector2)") ||
                     IsCall(ins, "System.Void UnityEngine.Rigidbody2D::set_linearVelocity(UnityEngine.Vector2)")) &&
                    IsCall(ins.Previous, "UnityEngine.Vector2 UnityEngine.Vector2::get_zero()"))
                {
                    var mr = (MethodReference)ins.Operand;
                    if (zeroVelRef == null)
                    {
                        zeroVelRef = new MethodReference("ZeroVelocityIfMoving", module.TypeSystem.Void, perfType) { HasThis = false };
                        zeroVelRef.Parameters.Add(new ParameterDefinition(mr.DeclaringType));
                        zeroVelRef.Parameters.Add(new ParameterDefinition(mr.Parameters[0].ParameterType));
                    }
                    ins.OpCode = OpCodes.Call;
                    ins.Operand = zeroVelRef;
                    velZeros++;
                    changed.Add(mCheckBottom);
                }
            }
            if (rbGets != 1 || velZeros != 3)
                errors.Add("perf weapon idle: CheckBottom expected 1 GetComponent<Rigidbody2D> + 3 zero-vel writes, found " + rbGets + " + " + velZeros);
            total += rbGets + velZeros;
        }

        // 2. Weapon.UpdateBoxes: guard Transform.set_position writes when unchanged.
        {
            int posGuards = 0;
            MethodReference setPosRef = null;
            foreach (Instruction ins in mUpdateBoxes.Body.Instructions)
            {
                if (!IsCall(ins, "System.Void UnityEngine.Transform::set_position(UnityEngine.Vector3)")) continue;
                var mr = (MethodReference)ins.Operand;
                if (setPosRef == null)
                {
                    setPosRef = new MethodReference("SetBodyPositionIfChanged", module.TypeSystem.Void, perfType) { HasThis = false };
                    setPosRef.Parameters.Add(new ParameterDefinition(mr.DeclaringType));
                    setPosRef.Parameters.Add(new ParameterDefinition(mr.Parameters[0].ParameterType));
                }
                ins.OpCode = OpCodes.Call;
                ins.Operand = setPosRef;
                posGuards++;
                changed.Add(mUpdateBoxes);
            }
            if (posGuards != 3)
                errors.Add("perf weapon idle: UpdateBoxes expected 3 set_position calls, found " + posGuards);
            total += posGuards;
        }

        // 3. Character.FixedUpdate: cache base.transform.FindChild("Impact1").
        TypeDefinition ch = module.GetType("Character");
        MethodDefinition mChFixed = ch == null ? null : ch.Methods.SingleOrDefault(m => m.Name == "FixedUpdate" && !m.HasParameters && m.HasBody);
        if (ch == null || mChFixed == null)
        {
            errors.Add("perf weapon idle: NO MATCH (Character.FixedUpdate)");
            return total;
        }
        {
            var impactCacheType = new TypeReference(Compat, "MrbImpactCache", module, scope) { IsValueType = true };
            var impactField = new FieldDefinition("__mrb_impact_cache", FieldAttributes.Private, impactCacheType);
            ch.Fields.Add(impactField);

            Repairs.Cleanup.LongBranches(mChFixed.Body);
            var ins = mChFixed.Body.Instructions;
            int impactHits = 0;
            MethodReference getImpactRef = null;
            for (int i = 0; i + 3 < ins.Count; i++)
            {
                if (ins[i].OpCode != OpCodes.Ldarg_0) continue;
                if (!IsCall(ins[i + 1], "UnityEngine.Transform UnityEngine.Component::get_transform()")) continue;
                if (ins[i + 2].OpCode != OpCodes.Ldstr || (string)ins[i + 2].Operand != "Impact1") continue;
                if (!IsCall(ins[i + 3], "UnityEngine.Transform UnityEngine.Transform::FindChild(System.String)") &&
                    !IsCall(ins[i + 3], "UnityEngine.Transform UnityEngine.Transform::Find(System.String)")) continue;

                if (getImpactRef == null)
                {
                    var getTfMr = (MethodReference)ins[i + 1].Operand;
                    getImpactRef = new MethodReference("GetCachedImpact1", getTfMr.ReturnType, perfType) { HasThis = false };
                    getImpactRef.Parameters.Add(new ParameterDefinition(getTfMr.DeclaringType));
                    getImpactRef.Parameters.Add(new ParameterDefinition(new ByReferenceType(impactCacheType)));
                }
                ins[i + 1].OpCode = OpCodes.Ldarg_0;
                ins[i + 1].Operand = null;
                ins[i + 2].OpCode = OpCodes.Ldflda;
                ins[i + 2].Operand = impactField;
                ins[i + 3].OpCode = OpCodes.Call;
                ins[i + 3].Operand = getImpactRef;
                impactHits++;
                changed.Add(mChFixed);
            }
            if (impactHits < 1)
                errors.Add("perf weapon idle: expected >=1 FindChild(\"Impact1\") in Character.FixedUpdate, found " + impactHits);
            total += impactHits;
            log.Add("perf weapon idle: Weapon.CheckBottom/UpdateBoxes + Character.FixedUpdate Impact1 cache (" + impactHits + " sites)");
        }

        return total;
    }

    static void Retarget(MethodBody body, Instruction oldTarget, Instruction newTarget, Instruction except = null)
    {
        foreach (Instruction ins in body.Instructions)
        {
            if (ReferenceEquals(ins, except)) continue;
            if (ReferenceEquals(ins.Operand, oldTarget))
                ins.Operand = newTarget;
            var targets = ins.Operand as Instruction[];
            if (targets != null)
            {
                for (int i = 0; i < targets.Length; i++)
                    if (ReferenceEquals(targets[i], oldTarget)) targets[i] = newTarget;
            }
        }
        if (body.HasExceptionHandlers)
        {
            foreach (ExceptionHandler eh in body.ExceptionHandlers)
            {
                if (ReferenceEquals(eh.TryStart, oldTarget)) eh.TryStart = newTarget;
                if (ReferenceEquals(eh.TryEnd, oldTarget)) eh.TryEnd = newTarget;
                if (ReferenceEquals(eh.HandlerStart, oldTarget)) eh.HandlerStart = newTarget;
                if (ReferenceEquals(eh.HandlerEnd, oldTarget)) eh.HandlerEnd = newTarget;
                if (ReferenceEquals(eh.FilterStart, oldTarget)) eh.FilterStart = newTarget;
            }
        }
    }
}
