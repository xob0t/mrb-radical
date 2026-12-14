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
        n += RewriteStringHashes(module, perfType, changed, log, errors);
        n += HookWallQueries(module, perfType, changed, log, errors);
        n += HookParticleCheck(module, perfType, changed, log, errors);
        n += HookSpriteManager(module, perfType, changed, log, errors);

        PlatformStubs.CheckStacks(changed, "perf", errors);
        return n;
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
