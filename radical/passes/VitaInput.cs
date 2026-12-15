// Vita-only Rewired input fast-path pass (C# 5, Mono.Cecil 0.10.0-beta6; run by Radical's repair driver).
//
// Runs on Rewired_Core after Platform. Every hook is gated at runtime by MrbRadical.MrbVitaInput.Enabled
// (OFF on PC by default, ON on Vita by default, overridable with MRB_VITA_FAST_INPUT=0|1):
//   1. Rewired.Data.ConfigVars::GetPlatformVar_disableKeyboard(): returns true when Enabled so Rewired skips its
//      123-key Input.GetKey loop, Keyboard.UpdateData, keyboard combo tracker, and all 5 players' KeyboardMap updates
//      while still constructing ReInput.controllers.Keyboard and KeyboardMaps (zero NREs in Menu/PauseMenu/Remapping).
//   2. Rewired.UnityUnifiedMouseSource::UpdateMouseInputData(ControllerDataUpdater): early-returns when Enabled,
//      skipping 7 Input.GetButton + 3 Input.GetAxisRaw icalls per frame.
//   3. Rewired.ControllerWithAxes::UpdateData(UpdateLoopType): early-returns when Enabled and this.type == Mouse,
//      skipping per-frame Mouse axis/button state bookkeeping while leaving Joystick UpdateData untouched.
//   4. Rewired mouse-position updater (unique void() instance method calling Input.get_mousePosition): early-returns
//      when Enabled, skipping 1 Input.get_mousePosition icall + delta computation per frame.
//   5. Rewired.Player/ControllerHelper mouse map updater (unique void instance method taking Rewired.Mouse):
//      early-returns when Enabled.
//   6. Rewired UnityInputHelper GetAxis(int, int): routes via MrbVitaInput.TryGetAxis (front touch left/right ->
//      LT/RT for Heal/Berserk; skips unused axes outside {0,1,3,4,5,6}).
//   7. Rewired UnityInputHelper GetAxisRaw(int, int): same TryGetAxis hook.
//   8. Rewired UnityInputHelper GetButton(int, int): routes via MrbVitaInput.TryGetButton (physical Vita Select ->
//      Right Stick Button for Taunt; suppresses unbound View and Vita D-pad button indices 8..11).
using System;
using System.Collections.Generic;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class VitaInput
{
    const string Compat = "MrbRadical";

    public static int Run(ModuleDefinition module, List<string> log, List<string> errors)
    {
        string asmName = module.Assembly.Name.Name;
        if (asmName != "Rewired_Core" && asmName != "MRB.Game") return 0;

        var changed = new HashSet<MethodDefinition>();
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var vitaInput = new TypeReference(Compat, "MrbVitaInput", module, scope);

        var getEnabled = new MethodReference("get_Enabled", module.TypeSystem.Boolean, vitaInput) { HasThis = false };

        if (asmName == "MRB.Game")
        {
            int g = 0;
            g += HookSelectMapping(module, "Menu", getEnabled, changed, log, errors);
            g += HookSelectMapping(module, "PauseMenu", getEnabled, changed, log, errors);
            if (g != 2)
                errors.Add("vita-input: expected 2 MRB.Game SelectMapping guards, applied " + g);
            PlatformStubs.CheckStacks(changed, "vita-input-game", errors);
            return g;
        }

        var tryGetAxis = new MethodReference("TryGetAxis", module.TypeSystem.Boolean, vitaInput) { HasThis = false };
        tryGetAxis.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        tryGetAxis.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        tryGetAxis.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Single)));
        var tryGetButton = new MethodReference("TryGetButton", module.TypeSystem.Boolean, vitaInput) { HasThis = false };
        tryGetButton.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        tryGetButton.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        tryGetButton.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Boolean)));

        int n = 0;
        n += HookDisableKeyboard(module, getEnabled, changed, log, errors);
        n += HookMouseInputData(module, getEnabled, changed, log, errors);
        n += HookMouseUpdateData(module, getEnabled, changed, log, errors);
        n += HookMousePosition(module, getEnabled, changed, log, errors);
        n += HookPlayerMouseMaps(module, getEnabled, changed, log, errors);
        n += HookJoystickAxis(module, "GetAxis", tryGetAxis, changed, log, errors);
        n += HookJoystickAxis(module, "GetAxisRaw", tryGetAxis, changed, log, errors);
        n += HookJoystickButton(module, tryGetButton, changed, log, errors);

        if (n != 8)
            errors.Add("vita-input: expected 8 hooks, applied " + n);

        PlatformStubs.CheckStacks(changed, "vita-input", errors);
        return n;
    }

    // Keyboard remapping waits on ReInput.controllers.Keyboard.PollForFirstKeyDown() without a controller
    // cancel path; when keyboard polling is disabled on Vita, ignore SelectMapping so players can't get trapped.
    static int HookSelectMapping(ModuleDefinition module, string typeName, MethodReference getEnabled,
                                 HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType(typeName);
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "SelectMapping" && x.Parameters.Count == 1 &&
            x.Parameters[0].ParameterType.FullName == "System.String" && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-input: NO MATCH (" + typeName + "::SelectMapping(System.String))");
            return 0;
        }
        PrependEarlyReturnVoid(m, getEnabled);
        changed.Add(m);
        log.Add("vita-input: " + m.FullName + " early-returns when MrbVitaInput.Enabled (prevents keyboard-remap trap)");
        return 1;
    }

    static int HookDisableKeyboard(ModuleDefinition module, MethodReference getEnabled,
                                   HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition cfg = module.GetType("Rewired.Data.ConfigVars");
        MethodDefinition m = cfg == null ? null : cfg.Methods.SingleOrDefault(x =>
            x.Name == "GetPlatformVar_disableKeyboard" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Boolean")
        {
            errors.Add("vita-input: NO MATCH (Rewired.Data.ConfigVars::GetPlatformVar_disableKeyboard)");
            return 0;
        }
        PrependReturnConstBool(m, getEnabled, true);
        changed.Add(m);
        log.Add("vita-input: " + m.FullName + " returns true when MrbVitaInput.Enabled");
        return 1;
    }

    static int HookMouseInputData(ModuleDefinition module, MethodReference getEnabled,
                                  HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Rewired.UnityUnifiedMouseSource");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "UpdateMouseInputData" && x.Parameters.Count == 1 && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-input: NO MATCH (Rewired.UnityUnifiedMouseSource::UpdateMouseInputData)");
            return 0;
        }
        PrependEarlyReturnVoid(m, getEnabled);
        changed.Add(m);
        log.Add("vita-input: " + m.FullName + " early-returns when MrbVitaInput.Enabled");
        return 1;
    }

    static int HookMouseUpdateData(ModuleDefinition module, MethodReference getEnabled,
                                   HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition cwa = module.GetType("Rewired.ControllerWithAxes");
        TypeDefinition ctrl = module.GetType("Rewired.Controller");
        TypeDefinition ctrlType = module.GetType("Rewired.ControllerType");
        MethodDefinition m = cwa == null ? null : cwa.Methods.SingleOrDefault(x =>
            x.Name == "UpdateData" && x.Parameters.Count == 1 && x.HasBody);
        MethodDefinition getType = ctrl == null ? null : ctrl.Methods.SingleOrDefault(x =>
            x.Name == "get_type" && !x.HasParameters);
        FieldDefinition mouseField = ctrlType == null ? null : ctrlType.Fields.SingleOrDefault(f =>
            f.Name == "Mouse" && f.HasConstant);
        if (m == null || m.ReturnType.FullName != "System.Void" || getType == null || mouseField == null)
        {
            errors.Add("vita-input: NO MATCH (Rewired.ControllerWithAxes::UpdateData / Controller::get_type / ControllerType.Mouse)");
            return 0;
        }
        int mouseValue = Convert.ToInt32(mouseField.Constant);
        Repairs.Cleanup.LongBranches(m.Body);
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        var added = new[]
        {
            il.Create(OpCodes.Call, getEnabled),
            il.Create(OpCodes.Brfalse, first),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Call, getType),
            il.Create(OpCodes.Ldc_I4, mouseValue),
            il.Create(OpCodes.Bne_Un, first),
            il.Create(OpCodes.Ret),
        };
        foreach (Instruction ins in added)
            il.InsertBefore(first, ins);
        changed.Add(m);
        log.Add("vita-input: " + m.FullName + " early-returns for Mouse (" + mouseValue + ") when MrbVitaInput.Enabled");
        return 1;
    }

    static int HookMousePosition(ModuleDefinition module, MethodReference getEnabled,
                                 HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        var matches = new List<MethodDefinition>();
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody || m.IsStatic || m.HasParameters || m.ReturnType.FullName != "System.Void") continue;
                if (CallsInputMethod(m, "get_mousePosition", 0))
                    matches.Add(m);
            }
        }
        if (matches.Count != 1)
        {
            errors.Add("vita-input: expected 1 Input.get_mousePosition updater in Rewired_Core, found " + matches.Count);
            return 0;
        }
        MethodDefinition target = matches[0];
        PrependEarlyReturnVoid(target, getEnabled);
        changed.Add(target);
        log.Add("vita-input: " + target.FullName + " early-returns when MrbVitaInput.Enabled (skips Input.mousePosition)");
        return 1;
    }

    static int HookPlayerMouseMaps(ModuleDefinition module, MethodReference getEnabled,
                                   HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition player = module.GetType("Rewired.Player");
        TypeDefinition helper = player == null ? null : player.NestedTypes.SingleOrDefault(nt => nt.Name == "ControllerHelper");
        if (helper == null)
        {
            errors.Add("vita-input: NO MATCH (Rewired.Player/ControllerHelper)");
            return 0;
        }
        List<MethodDefinition> matches = helper.Methods.Where(m =>
            m.HasBody && !m.IsStatic && m.ReturnType.FullName == "System.Void" &&
            m.Parameters.Count == 2 && m.Parameters[0].ParameterType.FullName == "Rewired.Mouse").ToList();
        if (matches.Count != 1)
        {
            errors.Add("vita-input: expected 1 ControllerHelper Mouse update method, found " + matches.Count);
            return 0;
        }
        MethodDefinition target = matches[0];
        PrependEarlyReturnVoid(target, getEnabled);
        changed.Add(target);
        log.Add("vita-input: " + target.FullName + " early-returns when MrbVitaInput.Enabled (skips per-player Mouse maps)");
        return 1;
    }

    static int HookJoystickAxis(ModuleDefinition module, string unityMethod, MethodReference tryGetAxis,
                                HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        var matches = new List<MethodDefinition>();
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody || m.IsStatic || m.ReturnType.FullName != "System.Single") continue;
                if (m.Parameters.Count != 2 ||
                    m.Parameters[0].ParameterType.FullName != "System.Int32" ||
                    m.Parameters[1].ParameterType.FullName != "System.Int32")
                    continue;
                if (CallsInputMethod(m, unityMethod, 1))
                    matches.Add(m);
            }
        }
        if (matches.Count != 1)
        {
            errors.Add("vita-input: expected 1 joystick " + unityMethod + " helper in Rewired_Core, found " + matches.Count);
            return 0;
        }
        MethodDefinition target = matches[0];
        Repairs.Cleanup.LongBranches(target.Body);
        target.Body.InitLocals = true;
        var valLocal = new VariableDefinition(module.TypeSystem.Single);
        target.Body.Variables.Add(valLocal);
        ILProcessor il = target.Body.GetILProcessor();
        Instruction first = target.Body.Instructions[0];
        // Instance method: arg0 = this, arg1 = joystickId (1-based), arg2 = axisIndex (0-based).
        var added = new[]
        {
            il.Create(OpCodes.Ldarg_1),
            il.Create(OpCodes.Ldarg_2),
            il.Create(OpCodes.Ldloca, valLocal),
            il.Create(OpCodes.Call, tryGetAxis),
            il.Create(OpCodes.Brfalse, first),
            il.Create(OpCodes.Ldloc, valLocal),
            il.Create(OpCodes.Ret),
        };
        foreach (Instruction ins in added)
            il.InsertBefore(first, ins);
        changed.Add(target);
        log.Add("vita-input: " + target.FullName + " (" + unityMethod + ") routes Vita axes/touch via MrbVitaInput.TryGetAxis");
        return 1;
    }

    static int HookJoystickButton(ModuleDefinition module, MethodReference tryGetButton,
                                  HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        var matches = new List<MethodDefinition>();
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody || m.IsStatic || m.ReturnType.FullName != "System.Boolean") continue;
                if (m.Parameters.Count != 2 ||
                    m.Parameters[0].ParameterType.FullName != "System.Int32" ||
                    m.Parameters[1].ParameterType.FullName != "System.Int32")
                    continue;
                if (CallsInputMethod(m, "GetKey", 1) && CallsInputMethod(m, "GetButton", 1))
                    matches.Add(m);
            }
        }
        if (matches.Count != 1)
        {
            errors.Add("vita-input: expected 1 joystick GetButton helper in Rewired_Core, found " + matches.Count);
            return 0;
        }
        MethodDefinition target = matches[0];
        Repairs.Cleanup.LongBranches(target.Body);
        target.Body.InitLocals = true;
        var valLocal = new VariableDefinition(module.TypeSystem.Boolean);
        target.Body.Variables.Add(valLocal);
        ILProcessor il = target.Body.GetILProcessor();
        Instruction first = target.Body.Instructions[0];
        // Instance method: arg0 = this, arg1 = joystickId (1-based), arg2 = buttonIndex (0-based).
        var added = new[]
        {
            il.Create(OpCodes.Ldarg_1),
            il.Create(OpCodes.Ldarg_2),
            il.Create(OpCodes.Ldloca, valLocal),
            il.Create(OpCodes.Call, tryGetButton),
            il.Create(OpCodes.Brfalse, first),
            il.Create(OpCodes.Ldloc, valLocal),
            il.Create(OpCodes.Ret),
        };
        foreach (Instruction ins in added)
            il.InsertBefore(first, ins);
        changed.Add(target);
        log.Add("vita-input: " + target.FullName + " routes Vita buttons (Select->Taunt, filters D-pad buttons) via MrbVitaInput.TryGetButton");
        return 1;
    }

    static bool CallsInputMethod(MethodDefinition m, string name, int paramCount)
    {
        foreach (Instruction ins in m.Body.Instructions)
        {
            if (ins.OpCode != OpCodes.Call && ins.OpCode != OpCodes.Callvirt) continue;
            var mr = ins.Operand as MethodReference;
            if (mr != null && mr.DeclaringType.FullName == "UnityEngine.Input" &&
                mr.Name == name && mr.Parameters.Count == paramCount)
                return true;
        }
        return false;
    }

    static void PrependEarlyReturnVoid(MethodDefinition m, MethodReference cond)
    {
        Repairs.Cleanup.LongBranches(m.Body);
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        var added = new[]
        {
            il.Create(OpCodes.Call, cond),
            il.Create(OpCodes.Brfalse, first),
            il.Create(OpCodes.Ret),
        };
        foreach (Instruction ins in added)
            il.InsertBefore(first, ins);
    }

    static void PrependReturnConstBool(MethodDefinition m, MethodReference cond, bool value)
    {
        Repairs.Cleanup.LongBranches(m.Body);
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        var added = new[]
        {
            il.Create(OpCodes.Call, cond),
            il.Create(OpCodes.Brfalse, first),
            il.Create(value ? OpCodes.Ldc_I4_1 : OpCodes.Ldc_I4_0),
            il.Create(OpCodes.Ret),
        };
        foreach (Instruction ins in added)
            il.InsertBefore(first, ins);
    }
}
