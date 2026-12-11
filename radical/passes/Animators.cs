// MRB's animator start-up repair (C# 5, Mono.Cecil 0.10.0-beta6; run by Radical's repair driver).
//
// Character.Start calls anim.Rebind() and anim.Play("Idle"); the animator's parameters (Life, Special, ...) are only set
// from the character's state in Character.LateUpdate (Animate). A character that exists when its level loads gets them
// earlier (Enemy.Update calls Animate while scene_time < 0.01). One activated later in the level doesn't: the
// animator's first update runs with every parameter at its default, Life = 0. Boss1's, Boss2's and Boss7's controllers
// go from Any State to Dead on "Life == 0" alone, so a boss activated mid-level (1-3's Boss1, by a trigger 7.4 s after
// the player passes it) lies in Dead for good: its fight never starts, and the level never ends. Unity 6's player does
// exactly this (the U0 build, radical/unity_play.py), and so does Radical; the 5.3 game's fight starts, so the first
// update of an animator activated mid-frame is one of the 5.3 -> 6 differences.
//
// The repair: Character.Start sets Life on the animator right after its Rebind, from the life it has just set
// (anim.SetInteger("Life", Mathf.CeilToInt(current_life)), the line Animate has), so the first update sees the
// character alive. For characters that were alive anyway it changes nothing: LateUpdate sets the same value a frame
// later.
using System.Collections.Generic;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class Animators
{
    public static int Run(ModuleDefinition module, List<string> log, List<string> errors)
    {
        if (module.Assembly.Name.Name != "MRB.Game") return 0;
        var changed = new HashSet<MethodDefinition>();
        TypeDefinition character = module.GetType("Character");
        MethodDefinition start = character == null ? null : character.Methods.SingleOrDefault(m => m.Name == "Start" && !m.HasParameters);
        MethodDefinition animate = character == null ? null : character.Methods.SingleOrDefault(m => m.Name == "Animate" && !m.HasParameters);
        FieldDefinition anim = character == null ? null : character.Fields.SingleOrDefault(f => f.Name == "anim");
        FieldDefinition life = character == null ? null : character.Fields.SingleOrDefault(f => f.Name == "current_life");
        if (start == null || animate == null || anim == null || life == null || !start.HasBody || !animate.HasBody)
        {
            errors.Add("animators: NO MATCH (Character.Start, Animate, anim, current_life)");
            return 0;
        }
        // The calls Animate makes for the same line: Mathf.CeilToInt(float), Animator.SetInteger(string, int).
        MethodReference ceil = null, setInt = null;
        foreach (Instruction ins in animate.Body.Instructions)
        {
            var mr = ins.Operand as MethodReference;
            if (mr == null) continue;
            if (mr.Name == "CeilToInt" && mr.DeclaringType.FullName == "UnityEngine.Mathf") ceil = mr;
            if (mr.Name == "SetInteger" && mr.DeclaringType.FullName == "UnityEngine.Animator" && mr.Parameters.Count == 2 &&
                mr.Parameters[0].ParameterType.FullName == "System.String") setInt = mr;
        }
        Instruction rebind = start.Body.Instructions.FirstOrDefault(i =>
            (i.OpCode == OpCodes.Callvirt || i.OpCode == OpCodes.Call) && i.Operand is MethodReference &&
            ((MethodReference)i.Operand).Name == "Rebind" && ((MethodReference)i.Operand).DeclaringType.FullName == "UnityEngine.Animator");
        if (ceil == null || setInt == null || rebind == null)
        {
            errors.Add("animators: NO MATCH (Animate's CeilToInt / SetInteger, or Start's Rebind)");
            return 0;
        }
        ILProcessor il = start.Body.GetILProcessor();
        var added = new[]
        {
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, anim),
            il.Create(OpCodes.Ldstr, "Life"),
            il.Create(OpCodes.Ldarg_0),
            il.Create(OpCodes.Ldfld, life),
            il.Create(OpCodes.Call, ceil),
            il.Create(OpCodes.Callvirt, setInt),
        };
        Instruction after = rebind;
        foreach (Instruction ins in added)
        {
            il.InsertAfter(after, ins);
            after = ins;
        }
        changed.Add(start);
        PlatformStubs.CheckStacks(changed, "animators", errors);
        log.Add("animators: Character.Start sets the animator's Life after Rebind");
        return 1;
    }
}
