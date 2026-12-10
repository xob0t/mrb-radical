// The build entry point the build stage runs in the 6000.3 editor (tools/upgrade/build.py):
//   Unity.exe -batchmode -nographics -quit -projectPath <work/project> -buildTarget win64
//             -executeMethod MrbBuild.Windows -mrbOut <dir> [-mrbDevelopment]
// It sets the player's build configuration (not repairs: those are rules on the exported data) and builds the
// enabled scenes of the build settings, in their order, as a Windows x64 Mono player.
using System;
using System.Linq;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEngine;

public static class MrbBuild
{
    static string Arg(string name, string fallback = null)
    {
        var args = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(args, name);
        return i >= 0 && i + 1 < args.Length ? args[i + 1] : fallback;
    }

    public static void Windows()
    {
        int code = 1;
        try
        {
            code = Build();
        }
        catch (Exception e)
        {
            Debug.LogError("MRB_BUILD exception " + e);
        }
        EditorApplication.Exit(code);
    }

    static int Build()
    {
        var output = Arg("-mrbOut") ?? throw new ArgumentException("-mrbOut <dir>");
        bool development = Environment.GetCommandLineArgs().Contains("-mrbDevelopment");
        var standalone = NamedBuildTarget.Standalone;
        // The game's code is Mono-only (.NET Framework 3.5 assemblies, BinaryFormatter saves): Mono, .NET Framework.
        PlayerSettings.SetScriptingBackend(standalone, ScriptingImplementation.Mono2x);
        PlayerSettings.SetApiCompatibilityLevel(standalone, ApiCompatibilityLevel.NET_Unity_4_8);
        PlayerSettings.SplashScreen.show = false; // the shipped game had none
        PlayerSettings.usePlayerLog = true;
        EditorUserBuildSettings.SetPlatformSettings("Standalone", "Architecture", "x64");
        var scenes = EditorBuildSettings.scenes.Where(s => s.enabled).Select(s => s.path).ToArray();
        Debug.Log($"MRB_BUILD start scenes={scenes.Length} out={output} development={development} " +
                  $"backend={PlayerSettings.GetScriptingBackend(standalone)} api={PlayerSettings.GetApiCompatibilityLevel(standalone)}");
        var options = new BuildPlayerOptions
        {
            scenes = scenes,
            locationPathName = System.IO.Path.Combine(output, PlayerSettings.productName + ".exe"),
            target = BuildTarget.StandaloneWindows64,
            targetGroup = BuildTargetGroup.Standalone,
            options = development ? BuildOptions.Development : BuildOptions.None,
        };
        var report = BuildPipeline.BuildPlayer(options);
        var s = report.summary;
        int errors = report.steps.SelectMany(st => st.messages).Count(m => m.type == LogType.Error || m.type == LogType.Exception);
        Debug.Log($"MRB_BUILD {s.result} errors={errors} warnings={s.totalWarnings} size={s.totalSize} " +
                  $"seconds={s.totalTime.TotalSeconds:F0} scenes={scenes.Length}");
        return s.result == BuildResult.Succeeded ? 0 : 1;
    }
}
