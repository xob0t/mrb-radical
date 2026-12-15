// Small, point-sampled prompts for both the tutorial's world sprites and native-size UI Images.
using UnityEngine;

namespace MrbRadical
{
    internal static class MrbVitaIcons
    {
        internal enum Prompt { L, R, LeftTouch, RightTouch, BackTouch, Select }

        struct Entry
        {
            public Texture2D texture;
            public Sprite sprite;
        }

        static readonly Entry[] cache = new Entry[(int)Prompt.Select + 1];

        public static Sprite Get(Prompt prompt)
        {
            int index = (int)prompt;
            Entry entry = cache[index];
            // Unity can unload either native object between scenes. Reuse any surviving texture.
            if (entry.texture == null)
            {
                if (entry.sprite != null) Object.Destroy(entry.sprite);
                entry.sprite = null;
                entry.texture = new Drawing(prompt).Upload();
            }
            if (entry.sprite == null)
            {
                Texture2D t = entry.texture;
                entry.sprite = Sprite.Create(t, new Rect(0, 0, t.width, t.height),
                    new Vector2(.5f, .5f), 100f, 0, SpriteMeshType.FullRect);
                cache[index] = entry;
            }
            return entry.sprite;
        }

        sealed class Drawing
        {
            // Match the Sony rects exactly. Each art pixel is 4x4 in the 1920-wide
            // canvas and 2x2 at native Vita resolution. SELECT uses half steps.
            const int Width = 84;
            readonly int height;
            readonly Color32[] pixels;
            readonly bool right;

            public Drawing(Prompt prompt)
            {
                bool shoulder = prompt == Prompt.L || prompt == Prompt.R;
                bool rear = prompt == Prompt.BackTouch || prompt == Prompt.Select;
                height = shoulder ? 56 : rear ? 88 : 92;
                pixels = new Color32[Width * height];
                right = prompt == Prompt.R || prompt == Prompt.RightTouch;
                if (shoulder) Shoulder();
                else if (prompt == Prompt.Select) Select();
                else Touch(rear);
            }

            public Texture2D Upload()
            {
                var texture = new Texture2D(Width, height, TextureFormat.RGBA32, false);
                texture.filterMode = FilterMode.Point;
                texture.wrapMode = TextureWrapMode.Clamp;
                texture.SetPixels32(pixels);
                texture.Apply(false);
                return texture;
            }

            // Top-left origin. Mirror the shell, active half and pointing hand together.
            void Stamp(int x, int y, bool mirror, int scale, params string[] rows)
            {
                for (int j = 0; j < rows.Length; ++j)
                for (int i = 0; i < rows[j].Length; ++i)
                {
                    int rgb;
                    switch (rows[j][i])
                    {
                        case '#': rgb = 0x050405; break;
                        case 'b': rgb = 0x292a2c; break;
                        case 'g': rgb = 0x606164; break;
                        case 's': rgb = 0xa5b6c6; break;
                        case 'w': rgb = 0xffffff; break;
                        case 'a': rgb = right ? 0xff3044 : 0x16ed92; break;
                        case 'h': rgb = right ? 0xff9292 : 0x96ffcd; break;
                        case 'd': rgb = 0x900604; break;
                        case 'r': rgb = 0xff6552; break;
                        default: continue;
                    }
                    var color = new Color32((byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb, 255);
                    int left = mirror ? Width - (x + i + 1) * scale : (x + i) * scale;
                    int bottom = height - (y + j + 1) * scale;
                    for (int v = 0; v < scale; ++v)
                    for (int u = 0; u < scale; ++u)
                        pixels[(bottom + v) * Width + left + u] = color;
                }
            }

            void Shoulder()
            {
                Stamp(0, 0, right, 4,
                    "....################.",
                    "..##sssssssssssssssg#",
                    ".#ggbbbbbbbbbbbbbbbg#",
                    "#gbbbbbbbbbbbbbbbbbg#",
                    "#bbbbbbbbbbbbbbbbbbg#",
                    "#bbbbbbbbbbbbbbbbbbg#",
                    "#bbbbbbbbbbbbbbbbbbg#",
                    "#bbbbbbbbbbbbbbbbbbg#",
                    "#bbbbbbbbbbbbbbbbbbg#",
                    "#gbbbbbbbbbbbbbbbbg##",
                    "##ggbbbbbbbbbbbbbg###",
                    ".###ggggggggggggg###.",
                    "..#################..",
                    "....#############....");
                if (right)
                    Stamp(7, 3, false, 4, "wwwwww.", "ww...ww", "ww...ww", "wwwwww#", "ww#.ww.", "ww#..ww", "##...##");
                else
                    Stamp(8, 3, false, 4, "ww....", "ww....", "ww....", "ww....", "ww....", "wwwwww", "######");
            }

            void Touch(bool rear)
            {
                Stamp(0, 1, false, 4,
                    "...###############...",
                    "..#sssssssssssssss#..",
                    ".#gb#############bg#.",
                    "#gbb#bbbbbbbbbbb#bbg#",
                    "#bsb#bbbbbbbbbbb#bsb#",
                    "#sss#bbbbbbbbbbb#sbs#",
                    "#bsb#bbbbbbbbbbb#bsb#",
                    "#bbb#bbbbbbbbbbb#bbb#",
                    "#bgb#bbbbbbbbbbb#bgb#",
                    "#bbb#############bbb#",
                    ".#ggggggggggggggggg#.",
                    "..#################..");
                if (rear)
                    Stamp(1, 4, false, 4,
                        "bbb#ddddddddddd#bbb",
                        "bgb#rdrdrdrdrdr#bgb",
                        "bbb#ddddddddddd#bbb",
                        "bbb#rdrdrdrdrdr#bbb",
                        "bbb#ddddddddddd#bbb",
                        "bgb#rdrdrdrdrdr#bgb");
                else
                    Stamp(5, 4, right, 4,
                        "hhhhh#", "aaaaa#", "aaaaa#", "aaaaa#", "aaaaa#", "aaaaa#");

                Stamp(rear ? 5 : 2, 7, right, 4,
                    "....##......",
                    "...#ww#.....",
                    "...#ww#.....",
                    "...#ww#.....",
                    "...#ww###...",
                    "...#ww#ww##.",
                    ".###ww#ww#w#",
                    "#ww#wwwwwww#",
                    "#swwwwwwwww#",
                    ".#swwwwwwws#",
                    "..#swwwwwws#",
                    "...#swwwws#.",
                    "....#ssss#..",
                    "....######..");
            }

            void Select()
            {
                Stamp(0, 6, false, 4,
                    "..#################..",
                    ".#sssssssssssssssss#.",
                    "#gbbbbbbbbbbbbbbbbbg#",
                    "#bbbbbbbbbbbbbbbbbbb#",
                    "#bbbbbbbbbbbbbbbbbbb#",
                    "#bbbbbbbbbbbbbbbbbbb#",
                    "#bbbbbbbbbbbbbbbbbbb#",
                    "#gbbbbbbbbbbbbbbbbbg#",
                    ".#ggggggggggggggggg#.",
                    "..#################..",
                    "...###############...");
                Stamp(4, 18, false, 2,
                    ".wwww.wwwww.ww....wwwww..wwww.wwwww",
                    "ww....ww....ww....ww....ww......w..",
                    "ww....ww....ww....ww....ww......w..",
                    ".www..wwww..ww....wwww..ww......w..",
                    "...ww.ww....ww....ww....ww......w..",
                    "...ww.ww....ww....ww....ww......w..",
                    "wwww..wwwww.wwwww.wwwww..wwww...w..");
            }
        }
    }
}
