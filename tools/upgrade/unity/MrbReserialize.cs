// A diagnostic for U2 (docs/upgrade.md, "What the editor changes on import"): the editor upgrades scenes, prefabs
// and assets in memory and leaves their files as written. This writes the given assets back in 6000.3's form, so the
// upgrade can be read as a diff against the 5.3 export:
//   Unity.exe -batchmode -nographics -quit -projectPath work/project -executeMethod MrbReserialize.Assets
//             -mrbAssets "Assets/Scenes/Menu.unity;Assets/Resources/GlobalObject.prefab"
// (tools/upgrade/editor_changes.py --reserialize runs it on copies and puts the originals back.)
using System;
using System.Linq;
using UnityEditor;
using UnityEngine;

public static class MrbReserialize
{
    public static void Assets()
    {
        var args = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(args, "-mrbAssets");
        var paths = i >= 0 && i + 1 < args.Length ? args[i + 1].Split(';').Where(p => p.Length > 0).ToArray() : new string[0];
        AssetDatabase.ForceReserializeAssets(paths, ForceReserializeAssetsOptions.ReserializeAssetsAndMetadata);
        Debug.Log($"MRB_RESERIALIZE {paths.Length} assets");
        EditorApplication.Exit(0);
    }
}
