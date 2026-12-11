// MRB's save file on Radical, in place of BinaryFormatter (C# 5; built by Radical's pipeline as the MrbRadical assembly).
//
// SaveData (the options, stats, achievements and unlocks) is ISerializable and holds Dictionary<enum, int/bool> and
// List<enum>. Radical's BinaryFormatter (dn2cpp_nrbf) handles neither ISerializable nor Dictionary, and it is frozen,
// so the port takes BinaryFormatter out of the save path (radical/passes/Platform.cs): SaveData.Save and Load still open
// Savegame.nekro in the working directory as the game does, but its Serialize and Deserialize calls come here.
//
// Where: SaveData opens "Savegame.nekro" in the working directory; the platform pass sends that File.Open here
// (Open below), which keeps a relative path under Application.persistentDataPath. So the save is in Radical's sandbox
// (<work>/sandbox/<company>/<product>/) on PC and in the app's data folder on the Vita, never in the folder the player
// was started from, which for the real game holds the player's real save.
//
// The format is this port's own (a magic, a version, then SaveData's fields in order). A file in another format, such
// as the real game's BinaryFormatter save, is refused with a SerializationException, which SaveData.Load already
// catches: the game then starts from defaults, as it does with no save. Radical runs the game in its own sandboxed
// working directory, so the real game's save is never opened.
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Formatters.Binary;

namespace MrbRadical
{
    public static class MrbSaves
    {
        const uint Magic = 0x5242524D;  // "MRBR"
        const int Format = 1;

        // In place of File.Open(path, mode, access, share) in SaveData.Save and Load: a relative path goes under
        // persistentDataPath.
        public static FileStream Open(string path, FileMode mode, FileAccess access, FileShare share)
        {
            return File.Open(SavePath(path), mode, access, share);
        }

        public static string SavePath(string path)
        {
            if (Path.IsPathRooted(path)) return path;
            string dir = UnityEngine.Application.persistentDataPath;
            if (string.IsNullOrEmpty(dir)) return path;
            Directory.CreateDirectory(dir);
            return Path.Combine(dir, path);
        }

        // In place of BinaryFormatter.Serialize(Stream, object) (the formatter is the call's receiver, unused).
        public static void Serialize(BinaryFormatter formatter, Stream stream, object graph)
        {
            var d = graph as SaveData;
            if (d == null) throw new SerializationException("MrbSaves writes SaveData only, not " + (graph == null ? "null" : graph.GetType().FullName));
            var ms = new MemoryStream();
            var w = new BinaryWriter(ms);
            w.Write(Magic);
            w.Write(Format);
            w.Write(d.version ?? "");
            w.Write(d.difficulty);
            w.Write(d.language ?? "");
            w.Write(d.width);
            w.Write(d.height);
            w.Write(d.fullscreen);
            w.Write(d.music_volume);
            w.Write(d.sound_volume);
            w.Write(d.gamma);
            w.Write(d.friendly_fire);
            w.Write(d.show_hints);
            w.Write(d.display_crt);
            w.Write((int)d.shake_force);
            w.Write(d.rumble);
            WriteCount(w, d.stats == null ? 0 : d.stats.Count);
            if (d.stats != null) foreach (var kv in d.stats) { w.Write((int)kv.Key); w.Write(kv.Value); }
            WriteCount(w, d.achievements == null ? 0 : d.achievements.Count);
            if (d.achievements != null) foreach (var kv in d.achievements) { w.Write((int)kv.Key); w.Write(kv.Value); }
            WriteInts(w, d.unlocked_levels);
            WriteInts(w, d.unlocked_versus_levels);
            WriteInts(w, d.unlocked_arena_levels);
            WriteCount(w, d.unlocked_syringues == null ? 0 : d.unlocked_syringues.Count);
            if (d.unlocked_syringues != null) foreach (var s in d.unlocked_syringues) w.Write((int)s);
            WriteCount(w, d.unlocked_syringues_display == null ? 0 : d.unlocked_syringues_display.Count);
            if (d.unlocked_syringues_display != null) foreach (var s in d.unlocked_syringues_display) w.Write((int)s);
            w.Flush();
            // The game opens the file with FileMode.OpenOrCreate, which keeps an older, longer file's tail.
            if (stream.CanSeek) stream.SetLength(0);
            ms.WriteTo(stream);
            stream.Flush();
        }

        // In place of BinaryFormatter.Deserialize(Stream).
        public static object Deserialize(BinaryFormatter formatter, Stream stream)
        {
            try
            {
                var r = new BinaryReader(stream);
                if (r.ReadUInt32() != Magic || r.ReadInt32() != Format) throw new SerializationException("not an MRB-on-Radical save");
                var d = new SaveData();
                d.version = r.ReadString();
                d.difficulty = r.ReadInt32();
                d.language = r.ReadString();
                d.width = r.ReadInt32();
                d.height = r.ReadInt32();
                d.fullscreen = r.ReadBoolean();
                d.music_volume = r.ReadSingle();
                d.sound_volume = r.ReadSingle();
                d.gamma = r.ReadInt32();
                d.friendly_fire = r.ReadBoolean();
                d.show_hints = r.ReadBoolean();
                d.display_crt = r.ReadBoolean();
                d.shake_force = (CameraShake.ShakeForce)r.ReadInt32();
                d.rumble = r.ReadBoolean();
                int n = ReadCount(r);
                d.stats = new Dictionary<GameStats.StatType, int>();
                for (int i = 0; i < n; i++) { var k = (GameStats.StatType)r.ReadInt32(); d.stats[k] = r.ReadInt32(); }
                n = ReadCount(r);
                d.achievements = new Dictionary<GameAchievements.AchievementType, bool>();
                for (int i = 0; i < n; i++) { var k = (GameAchievements.AchievementType)r.ReadInt32(); d.achievements[k] = r.ReadBoolean(); }
                d.unlocked_levels = ReadInts(r);
                d.unlocked_versus_levels = ReadInts(r);
                d.unlocked_arena_levels = ReadInts(r);
                n = ReadCount(r);
                d.unlocked_syringues = new List<Syringue.Type>(n);
                for (int i = 0; i < n; i++) d.unlocked_syringues.Add((Syringue.Type)r.ReadInt32());
                n = ReadCount(r);
                d.unlocked_syringues_display = new List<Syringue.Display>(n);
                for (int i = 0; i < n; i++) d.unlocked_syringues_display.Add((Syringue.Display)r.ReadInt32());
                return d;
            }
            catch (EndOfStreamException)
            {
                throw new SerializationException("MRB-on-Radical save is cut short");
            }
            catch (IOException e)
            {
                throw new SerializationException("MRB-on-Radical save unreadable: " + e.Message);
            }
        }

        static void WriteCount(BinaryWriter w, int n) { w.Write(n); }

        static int ReadCount(BinaryReader r)
        {
            int n = r.ReadInt32();
            if (n < 0 || n > 1 << 16) throw new SerializationException("MRB-on-Radical save has a bad count");
            return n;
        }

        static void WriteInts(BinaryWriter w, List<int> list)
        {
            WriteCount(w, list == null ? 0 : list.Count);
            if (list != null) foreach (int v in list) w.Write(v);
        }

        static List<int> ReadInts(BinaryReader r)
        {
            int n = ReadCount(r);
            var list = new List<int>(n);
            for (int i = 0; i < n; i++) list.Add(r.ReadInt32());
            return list;
        }
    }
}
