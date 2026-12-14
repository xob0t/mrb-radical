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
        if (module.Assembly.Name.Name != "MRB.Game") return 0;

        var changed = new HashSet<MethodDefinition>();
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var perfType = new TypeReference(Compat, "MrbPerf", module, scope);

        int n = 0;
        n += HookBoot(module, perfType, changed, log, errors);
        n += HookBcg(module, perfType, changed, log, errors);
        n += HookEnemyViewport(module, perfType, changed, log, errors);
        n += RewriteStringHashes(module, perfType, changed, log, errors);
        n += HookWallQueries(module, perfType, changed, log, errors);
        n += HookPixelRounding(module, perfType, changed, log, errors);
        n += HookShadowMaterials(module, perfType, changed, log, errors);
        n += HookQuaternionFast(module, perfType, scope, changed, log, errors);
        n += HookParticleCheck(module, perfType, changed, log, errors);
        n += HookSpriteManager(module, perfType, changed, log, errors);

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

    static int RewriteStringHashes(ModuleDefinition module, TypeReference perfType, HashSet<MethodDefinition> changed,
                                   List<string> log, List<string> errors)
    {
        int animSetCount = 0, animGetCount = 0, stateIsNameCount = 0, layerCount = 0;
        var characterWrites = new Dictionary<string, List<Instruction>>();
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
                            if (t.FullName == "Character" && m.Name == "Animate" && !m.HasParameters &&
                                (mr.Name == "SetBool" || mr.Name == "SetInteger" || damage))
                            {
                                List<Instruction> sites;
                                if (!characterWrites.TryGetValue(s, out sites))
                                    characterWrites.Add(s, sites = new List<Instruction>());
                                sites.Add(ins);
                            }
                            else if (damage && !(t.FullName == "Character" && m.Name == "EjectArmor" && !m.HasParameters))
                                errors.Add("perf character: unexpected writer of " + s + " in " + m.FullName);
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
