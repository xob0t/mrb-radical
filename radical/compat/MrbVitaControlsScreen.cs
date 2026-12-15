// The two 1920x1080 move-list Images share one point-sampled 480x270 drawing.
// Keep the game's EventSystem target, submit sound, panel fades and cancel handlers.
using UnityEngine;
using UnityEngine.UI;

namespace MrbRadical
{
    internal sealed class MrbVitaControlsScreen
    {
        const int Width = 480, Height = 270;
        static Sprite sheet;
        static string language;

        public static void Show(Image panel, Font molot)
        {
            string key = Toolbox.language.current.key;
            string[] words = Labels(key);
            if (sheet == null || key != language)
            {
                Texture2D texture;
                if (sheet == null)
                {
                    texture = new Texture2D(Width, Height, TextureFormat.RGBA32, false);
                    texture.filterMode = FilterMode.Point;
                    texture.wrapMode = TextureWrapMode.Clamp;
                    sheet = Sprite.Create(texture, new Rect(0, 0, Width, Height),
                        new Vector2(.5f, .5f), 100f, 0, SpriteMeshType.FullRect);
                }
                else texture = sheet.texture;
                var page = new MrbVitaControlsScreen();
                page.Draw(words, key);
                texture.SetPixels32(page.pixels);
                texture.Apply(false);
                language = key;
            }
            panel.sprite = sheet;
            Transform root = panel.transform.Find("VitaHeadings");
            if (root == null)
            {
                root = new GameObject("VitaHeadings", typeof(RectTransform)).transform;
                root.SetParent(panel.transform, false);
            }
            root.gameObject.SetActive(true);
            Heading(root, molot, "Title", "PS VITA - " + Toolbox.language.GetData("OPTIONS_CONTROLS").Replace('Ô', 'O'), 240, 13, 84);
            Heading(root, molot, "Dash", words[Dash].Replace('Ż', 'Z'), 10, 162, 55);
            Heading(root, molot, "Specials", words[Specials], 194, 162, 55);
            Heading(root, molot, "Combos", words[Combos], 341, 162, 55);
            Heading(root, molot, "Weapons", words[Weapons], 10, 245, 46);
        }

        public static void Hide(Image panel)
        {
            panel.enabled = false;
            Transform root = panel.transform.Find("VitaHeadings");
            if (root != null) root.gameObject.SetActive(false);
        }

        static void Heading(Transform parent, Font font, string name, string title, int x, int y, int size)
        {
            Transform child = parent.Find(name);
            if (child == null)
            {
                child = new GameObject(name, typeof(RectTransform), typeof(CanvasRenderer), typeof(Text)).transform;
                child.SetParent(parent, false);
                RectTransform rt = child.GetComponent<RectTransform>();
                rt.pivot = new Vector2(name == "Title" ? .5f : 0f, .5f);
                rt.anchoredPosition = new Vector2((x - 240) * 4, (135 - y) * 4);
                Text label = child.GetComponent<Text>();
                label.font = font;
                label.fontSize = size;
                label.alignment = name == "Title" ? TextAnchor.MiddleCenter : TextAnchor.MiddleLeft;
                label.horizontalOverflow = HorizontalWrapMode.Overflow;
                label.verticalOverflow = VerticalWrapMode.Overflow;
                label.raycastTarget = false;
                label.color = new Color32(183, 14, 13, 255);
            }
            child.GetComponent<Text>().text = title;
        }

        // Labels are grouped like the move list. The left shoulder is the game's
        // Sample action (fill from a convulsing enemy or heal a teammate).
        const int Fill = 0, Heal = 1, Move = 2, Rear = 3, Taunt = 4, Dash = 5, Strong = 6,
            Grab = 7, Jump = 8, Punch = 9, Hold = 10, Loaded = 11, Pause = 12,
            Dose = 13, Health = 14, Berserk = 15, DashMoves = 16, Specials = 20,
            Combos = 27, Weapons = 33, Hit = 34, LoadedHit = 35, Pick = 36, Enemy = 37;

        static string[] Labels(string key)
        {
            switch (key)
            {
                case "DEU": return (
                    "FÜLLEN|VERBÜNDETE HEILEN|BEWEGEN|RÜCKSEITE|PROVOZIEREN|LAUFEN|STARKER SCHLAG|GREIFEN / WERFEN|SPRUNG|SCHLAG|HALTEN|AUFGELADENER SCHLAG|PAUSE|DOSIS|ENERGIE|BERSERKER|" +
                    "DASH SCHLAG|DASH STARKER SCHLAG|BODENRAMME|DASH SPRUNG|" +
                    "SPEZIAL|BODENSCHLAG|KOPFPRESSE|KÖRPERSCHLAG|KÖRPERRAMME|BODENRAMME|WERFEN|" +
                    "KOMBOS|BETÄUBEN|BETÄUBEN|HAKEN|AUS DER LUFT FANGEN|TODESSTOSS|" +
                    "WAFFEN|ZUSCHLAGEN|AUFGELADENER SCHLAG|GREIFEN / WERFEN|SICH WINDENDER|GEGNER").Split('|');
                case "ESP": return (
                    "RELLENAR|CURAR ALIADO|MOVER|PANEL TRASERO|PROVOCAR|DESLIZAMIENTO|PUÑETAZO FUERTE|COGER / LANZAR|SALTO|PUÑETAZO|MANTENER|PUÑETAZO CARGADO|PAUSA|DOSIS|CURATIVA|FRENÉTICA|" +
                    "PUÑETAZO CON DESLIZAMIENTO|PUÑETAZO FUERTE CON DESLIZAMIENTO|EMBESTIDA|SALTO CON DESLIZAMIENTO|" +
                    "ESPECIAL|PUÑETAZO EN EL SUELO|APLASTAR CABEZA|PUÑETAZO AL CUERPO|LEVANTAR Y AL SUELO|EMBESTIDA|LANZAR|" +
                    "COMBOS|ATURDIR|EXPELER|GANCHO|COGER EN EL AIRE|FATALIDAD|" +
                    "ARMAS|GOLPE|GOLPE CARGADO|COGER / LANZAR|CON ENEMIGO|CONVULSIONANDO").Split('|');
                case "FRA": return (
                    "REMPLIR|SOIGNER ALLIÉ|BOUGER|PAVÉ ARRIÈRE|PROVOCATION|DASH|COUP PUISSANT|ATTRAPER / JETER|SAUT|COUP|MAINTENU|COUP CHARGÉ|PAUSE|DOSE DE|SANTÉ|BERSERK|" +
                    "DASH COUP|DASH COUP PUISSANT|PLAQUER|DASH SAUT|" +
                    "SPECIAL|FRAPPER AU SOL|BROYER LA TÊTE|COUP AU CORPS|SMASH AU CORPS|PLAQUER|JETER|" +
                    "COMBOS|STUN|ÉJECTION|COUP ASCENDANT|CHOPPE AU VOL|FATALITY|" +
                    "ARMES|COUP|COUP CHARGÉ|ATTRAPER / JETER|SUR ENNEMI EN|CONVULSION").Split('|');
                case "POL": return (
                    "NAPEŁNIENIE|LECZENIE SOJUSZNIKA|RUCH|TYLNY PANEL|SZYDERA|SZARŻA|MOCNE UDERZENIE|CHWYT/RZUT|SKOK|UDERZENIE|PRZYTRZYMAJ|ŁADOWANE UDERZENIE|PAUZA|DZIAŁKA|ZDROWIA|SZAŁU|" +
                    "UDERZENIE Z SZARŻY|MOCNE UDERZENIE Z SZARŻY|WALNIĘCIE O GLEBĘ|SKOK Z SZARŻY|" +
                    "SPECJALNE|UDERZENIE W ZIEMIĘ|DYŃKA|UDERZENIE W KORPUS|TARAN|RZUT NA GLEBĘ|RZUT|" +
                    "KOMBOSY|OGŁUSZENIE|WYKOP|PODBRÓDKOWY|CHWYT W POWIETRZU|FATALITY|" +
                    "BRONIE|UDERZENIE|ŁADOWANE UDERZENIE|CHWYT/RZUT|NA PRZECIWNIKU W|KONWULSJACH").Split('|');
                case "POR": return (
                    "ENCHER|CURAR ALIADO|MOVER|PAINEL TRASEIRO|PROVOCAÇÃO|DASH|SOCO FORTE|AGARRAR / LANÇAR|SALTAR|SOCO|SEGURE|SOCO CARREGADO|PAUSA|DOSE DE|VIDA|BERSERK|" +
                    "SOCO COM ESQUIVA|SOCO FORTE COM ESQUIVA|GOLPE NO CHÃO|SALTO COM ESQUIVA|" +
                    "ESPECIAL|SOCO NO CHÃO|PARTE-CABEÇA|SOCO NO CORPO|ESMAGA-CORPO|GOLPE NO CHÃO|LANÇAR|" +
                    "COMBOS|ATORDOAMENTO|EJEÇÃO|UPPERCUT|PEGADA NO AR|FATALIDADE|" +
                    "ARMAS|GOLPE|GOLPE CARREGADO|AGARRAR / LANÇAR|EM INIMIGO EM|CONVULSÃO").Split('|');
                case "RUS": return (
                    "ЗАПОЛНИТЬ|ЛЕЧИТЬ СОЮЗНИКА|ДВИЖЕНИЕ|ЗАДНЯЯ ПАНЕЛЬ|ИЗДЕВКА|РЫВКИ|СИЛЬНЫЙ УДАР|СХВАТИТЬ / БРОСИТЬ|ПРЫЖОК|УДАР|УДЕРЖИВАТЬ|УДАР С ОТТЯЖКОЙ|ПАУЗА|ДОЗА|ЗДОРОВЬЯ|БЕРСЕРКА|" +
                    "РЫВОК С УДАРОМ|РЫВОК С СИЛЬНЫМ УДАРОМ|РАСПЛЮЩИТЬ|ПРЫЖОК С РЫВКОМ|" +
                    "ОСОБЫЕ|ВБИТЬ В ЗЕМЛЮ|РАЗБИТЬ ГОЛОВУ|УДАР В КОРПУС|БРОСОК В ЗЕМЛЮ|РАСПЛЮЩИТЬ|БРОСИТЬ|" +
                    "КОМБО|ОГЛУШИТЬ|ДОБИВАНИЕ|АППЕРКОТ|ЗАХВАТ В ВОЗДУХЕ|ФАТАЛИТИ|" +
                    "ОРУЖИЕ|УДАР|УДАР С ОТТЯЖКОЙ|СХВАТИТЬ / БРОСИТЬ|НА ВРАГЕ|В КОНВУЛЬСИЯХ").Split('|');
                default: return (
                    "FILL|HEAL PARTNER|MOVE|BACK TOUCH|TAUNT|DASH|STRONG PUNCH|GRAB/THROW|JUMP|PUNCH|HOLD|LOADED PUNCH|PAUSE|DOSE OF|HEALTH|BERSERK|" +
                    "DASH PUNCH|SLIDING TACKLE|TACKLE|DASH JUMP|" +
                    "SPECIALS|PUNCHGROUND|HEAD CRUSH|GRAB PUNCH|GRAB SMASH|TACKLE|THROW|" +
                    "COMBOS|STUN|EJECTION|TAKE-OFF|AIR STRIKE|FATALITY|" +
                    "WEAPONS|HIT|LOADED HIT|PICK/THROW|ON A CONVULSING|ENEMY").Split('|');
            }
        }

        const int White = 0xeeeef0, Grey = 0xa5b6c6, Pink = 0xff69df, Cyan = 0x66ffff,
            Red = 0xff422b, Blue = 0x50a4fa, Lime = 0xdffe12, Blood = 0x900604, Black = 0x050405;
        readonly Color32[] pixels = new Color32[Width * Height];

        // Coordinates increase downwards from the top left. Convert only at the texture boundary.
        void Box(int x, int y, int w, int h, int rgb)
        {
            Color32 color = new Color32((byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb, 255);
            for (int j = 0; j < h; j++)
            {
                int row = (Height - y - j - 1) * Width + x;
                for (int i = 0; i < w; i++) pixels[row + i] = color;
            }
        }

        void Dot(int x, int y, int color) { Box(x, y, 1, 1, color); }

        void Round(int x, int y, int w, int h, int r, int color)
        {
            for (int j = 0; j < h; j++)
            {
                int dy = r - Mathf.Min(j, h - 1 - j);
                int inset = dy <= 0 ? 0 : r - (int)Mathf.Sqrt(r * r + r - dy * dy);
                Box(x + inset, y + j, w - 2 * inset, 1, color);
            }
        }

        void Disc(int x, int y, int r, int color)
        {
            Round(x - r, y - r, r * 2 + 1, r * 2 + 1, r, color);
        }

        // Six five-bit scanlines per letter, encoded as 0..9, A..V. PIXELA CYR
        // lacks Polish glyphs. Drawing the small captions on the same grid as
        // their leaders keeps all languages sharp at two display pixels per dot.
        const string Alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZБГДЖЗИЙЛПУФЦЧШЩЪЫЬЭЮЯ/-+()↑↓→";
        static readonly string[] Glyphs = {
            "EHHVHH", "UHUHHU", "FGGGGF", "UHHHHU", "VGUGGV", "VGUGGG",
            "FGGNHF", "HHVHHH", "E4444E", "V222IE", "HIOKIH", "GGGGGV",
            "HRLLHH", "HPLJHH", "EHHHHE", "UHHUGG", "EHHHLF", "UHHUKH",
            "FGGE1U", "V44444", "HHHHHV", "HHHHA4", "HHLLLH", "HA44AH",
            "HA4444", "V1248V",
            "VGUHHU", "VGGGGG", "F999VH", "LLEELL", "U1611U",
            "HJJLPH", "HJJLPH", "F9999H", "VHHHHH", "HHF11U", "4ELLE4",
            "HHHHV1", "HHF111", "LLLLLV", "LLLLV1", "O8E99E", "HHTJJT",
            "GGUHHU", "U1711U", "IJTJJI", "FHHF9H",
            "11248G", "00V000", "044V44", "244442", "844448", "4EL444", "444LE4", "042V24"
        };

        static int Advance(char c)
        {
            return c == ' ' || c == '(' || c == ')' || c == 'I' ? 4 : 6;
        }

        static int Measure(string s)
        {
            int w = 0;
            for (int i = 0; i < s.Length; i++) w += Advance(s[i]);
            return w - 1;
        }

        void Print(int x, int y, string s, int color)
        {
            const string variants = "АВЕКМНОРСТХЁÉÈÊÜÄÖÑÃÇŁŻĘŃÓÍÁ";
            const string latin    = "ABEKMHOPCTXEEEEUAONACLZENOIA";
            for (int i = 0; i < s.Length; i++)
            {
                char c = s[i];
                int variant = variants.IndexOf(c);
                char letter = variant < 0 ? c : latin[variant];
                int index = Alphabet.IndexOf(letter);
                if (index >= 0)
                {
                    string rows = Glyphs[index];
                    int left = x - (Advance(c) == 4 ? 1 : 0);
                    for (int j = 0; j < 6; j++)
                    {
                        int bits = rows[j] < 'A' ? rows[j] - '0' : rows[j] - 'A' + 10;
                        for (int k = 0; k < 5; k++)
                            if ((bits & (16 >> k)) != 0) Dot(left + k, y + j, color);
                    }
                    switch (c)
                    {
                        case 'Á': case 'É': case 'Ń': case 'Ó': case 'Í':
                            Dot(x+3, y-2, color); Dot(x+2, y-1, color); break;
                        case 'È': Dot(x+1, y-2, color); Dot(x+2, y-1, color); break;
                        case 'Ê': case 'Й':
                            Box(x+1, y-2, 3, 1, color); break;
                        case 'Ż': Dot(x+2, y-2, color); break;
                        case 'Ä': case 'Ö': case 'Ü': case 'Ё':
                            Dot(x+1, y-2, color); Dot(x+3, y-2, color); break;
                        case 'Ç': case 'Ę': Box(x+2, y+6, 2, 1, color); Dot(x+2, y+7, color); break;
                        case 'Ł': Dot(x+1, y+2, color); Dot(x+2, y+1, color); break;
                        case 'Ñ': case 'Ã':
                            Box(x+1, y-2, 2, 1, color); Dot(x+3, y-1, color); Dot(x+4, y-2, color); break;
                    }
                }
                x += Advance(c);
            }
        }

        void Center(int x, int y, string s, int color) { Print(x - Measure(s) / 2, y, s, color); }
        void Right(int x, int y, string s, int color) { Print(x - Measure(s), y, s, color); }


        // Thin, stepped leaders with dark keylines where they cross the shell.
        void Leader(int x, int y, int elbow, int endX, int endY, int ink)
        {
            for (int p = 1; p >= 0; p--)
            {
                int c = p == 1 ? Black : ink;
                Box(Mathf.Min(x, elbow)-p, y-p, Mathf.Abs(x-elbow)+1+2*p, 1+2*p, c);
                Box(elbow-p, Mathf.Min(y,endY)-p, 1+2*p, Mathf.Abs(y-endY)+1+2*p, c);
                Box(Mathf.Min(elbow,endX)-p, endY-p, Mathf.Abs(endX-elbow)+1+2*p, 1+2*p, c);
                Box(x-1-p, y-1-p, 3+2*p, 3+2*p, c);
            }
        }

        void Stick(int x, int y)
        {
            Disc(x, y+1, 12, Black);
            Disc(x, y, 11, 0x53545c);
            Disc(x, y, 10, 0x17171b);
            Disc(x, y-1, 9, Black);
            Disc(x, y-2, 9, 0x76767c);
            Disc(x, y-1, 9, 0x38373d);
            Disc(x, y-2, 7, 0x151418);
            Disc(x, y-1, 7, 0x2b2a30);
            for (int i = -4; i <= 4; i += 2)
                for (int j = -4; j <= 4; j += 2)
                    Dot(x+i, y+j-1, j < 0 ? 0x404048 : 0x1d1d23);
        }

        void Face(int x, int y, int ink, bool large)
        {
            int r = large ? 6 : 4;
            Disc(x, y+1, r+1, Black);
            Disc(x, y, r, 0x626369);
            Disc(x, y+1, r, 0x29292e);
            if (large) Disc(x, y, r-1, 0x121216);
            if (ink == Pink)
            {
                Box(x-2, y-2, 5, 5, ink);
                Box(x-1, y-1, 3, 3, 0x29292e);
            }
            else if (ink == Red)
            {
                Box(x-1, y-2, 3, 5, ink);
                Box(x-2, y-1, 5, 3, ink);
                Box(x-1, y-1, 3, 3, 0x29292e);
            }
            else if (ink == Cyan)
            {
                Box(x-3, y+2, 7, 1, ink);
                for (int i = 0; i < 5; i++)
                {
                    Dot(x-i/2, y-3+i, ink);
                    Dot(x+i/2, y-3+i, ink);
                }
            }
            else for (int i = -2; i <= 2; i++)
            {
                Dot(x+i, y+i, ink);
                Dot(x-i, y+i, ink);
            }
        }

        void Pad(int x, int y)
        {
            Disc(x, y, 17, 0x19191c);
            Disc(x, y, 16, 0x35363c);
            for (int n = 0; n < 4; n++)
            {
                int dx = n == 0 ? 1 : n == 1 ? -1 : 0;
                int dy = n == 2 ? 1 : n == 3 ? -1 : 0;
                for (int i = 0; i <= 14; i++)
                {
                    int w = Mathf.Min(5, Mathf.Min(18-i, i+1));
                    for (int j = -w; j <= w; j++)
                    {
                        int px = x + dx*i + dy*j, py = y + dy*i + dx*j;
                        int c = Mathf.Abs(j) == w || i == 14 ? Black :
                            py == y-13 || j == 1-w || i == 13 ? 0x686870 : 0x242429;
                        if (i >= 8 && i <= 10 && Mathf.Abs(j) <= 10-i) c = Grey;
                        Dot(px, py, c);
                    }
                }
            }
        }

        // Pointing hand, cuff and contact rays. Repeated on the rear inset so
        // the three touch targets share the same visual cue.
        void Touch(int x, int y, int ink)
        {
            for (int i = 0; i < 2; i++)
            {
                int p = 1-i, c = i == 0 ? Black : White;
                Box(x-1-p, y-p, 3+2*p, 12+2*p, c);
                Box(x-p, y+6-p, 5+2*p, 10+2*p, c);
                Box(x+5-p, y+7-p, 3+2*p, 9+2*p, c);
                Box(x+8-p, y+9-p, 2+2*p, 5+2*p, c);
                for (int j = 0; j < 6; j++) Box(x-5+j-p, y+9+j-p, 3+2*p, 2+2*p, c);
            }
            Box(x+2, y+6, 1, 4, Grey);
            Box(x+5, y+7, 1, 4, Grey);
            Box(x+8, y+9, 1, 3, Grey);
            Box(x, y+16, 8, 1, Black);
            Box(x, y+17, 8, 2, ink);
            for (int j = 0; j < 3; j++)
            {
                Dot(x, y-3-j, ink);
                Dot(x-3-j, y-1-j, ink);
                Dot(x+3+j, y-1-j, ink);
                Dot(x-4-j, y+2, ink);
                Dot(x+4+j, y+2, ink);
            }
        }

        void Glass(int x, bool left, string[] words, bool suffix)
        {
            int ink = left ? 0x65f0a4 : 0xff523e;
            for (int j = 0; j < 76; j++)
                for (int i = 0; i < 67; i++)
                {
                    int stripe = i + j/2;
                    int c = left ? 0x0b3029 : 0x420c17;
                    if (stripe < 34 || stripe > 37 && stripe < 43) c += 0x0a0909;
                    if ((j & 1) == 0) c -= 0x050404;
                    Dot(x+i, 55+j, c);
                }
            for (int i = 0; i < 2; i++)
                for (int j = 0; j < 2; j++)
                {
                    Box(x+2+i*55, 57+j*71, 8, 1, ink);
                    Box(x+2+i*62, 57+j*64, 1, 8, ink);
                }
            int cx = x+33;
            if (left)
            {
                Box(cx-3, 61, 7, 19, ink);
                Box(cx-9, 67, 19, 7, ink);
                Box(cx-2, 62, 5, 17, White);
                Box(cx-8, 68, 17, 5, White);
            }
            else
            {
                for (int j = 0; j < 10; j++)
                {
                    Box(cx-2-j/2, 61+j, 10-j/3, 1, ink);
                    if (j > 0) Box(cx-1-j/2, 61+j, 7-j/3, 1, White);
                    Box(cx-3-j/3, 71+j, 12-j, 1, ink);
                    Box(cx-2-j/3, 71+j, 10-j, 1, White);
                }
            }
            Center(cx, suffix ? 96 : 86, words[Dose], Grey);
            Center(cx, suffix ? 86 : 96, words[left ? Health : Berserk], Lime);
            Touch(cx-2, 108, ink);
        }

        void Console(string[] words, bool doseSuffix)
        {
            for (int i = 0; i < 2; i++)
            {
                int x = i == 0 ? 121 : 296;
                Round(x, 32, 38, 25, 8, Black);
                Round(x+1, 33, 36, 23, 7, 0xbcbcc1);
                Round(x+2, 34, 34, 22, 6, 0x515058);
                Center(x+18, 35, i == 0 ? "L" : "R", White);
            }
            Round(108, 41, 239, 108, 43, Black);
            Round(109, 42, 237, 104, 42, 0x64656b);
            Round(110, 42, 235, 102, 41, 0xadaeb3);
            Round(110, 44, 235, 100, 41, 0x35373e);
            Round(111, 45, 233, 98, 40, Black);
            Round(112, 46, 231, 95, 39, 0x23242b);
            Round(113, 47, 229, 93, 38, 0x19191f);
            Box(153, 46, 149, 94, 0x101015);
            Box(157, 52, 141, 82, Black);
            Box(157, 53, 141, 80, 0x46484d);
            Box(158, 54, 139, 78, Black);
            Glass(159, true, words, doseSuffix);
            Glass(229, false, words, doseSuffix);
            for (int j = 57; j < 131; j += 5) Box(227, j, 1, 2, Grey);
            for (int j = 0; j < 2; j++)
            {
                int x = j == 0 ? 118 : 331;
                for (int k = 0; k < 4; k++)
                    for (int i = 0; i < 3; i++) Dot(x+3*i, 97+k*3, Black);
            }
            Disc(308, 52, 3, Black);
            Disc(308, 52, 1, 0x314458);
            Dot(307, 51, Grey);
            Pad(133, 74);
            Stick(141, 108);
            Stick(314, 108);
            Face(323, 60, Cyan, true);
            Face(309, 74, Pink, true);
            Face(337, 74, Red, true);
            Face(323, 88, Blue, true);
            Round(129, 125, 14, 7, 3, Blue);
            Round(130, 126, 12, 5, 2, 0x202532);
            Box(135, 127, 2, 3, Blue);
            Box(133, 128, 6, 1, Blue);
            for (int i = 0; i < 2; i++)
            {
                int x = 304+i*15;
                Round(x, 126, 12, 6, 2, Black);
                Round(x+1, 126, 10, 4, 2, 0x77787e);
                Round(x+1, 127, 10, 3, 1, 0x35353e);
            }
            // Four-pixel high case lettering over the two recessed buttons.
            string[] legends = { "## ## #  ## ## ###   ## ### ## ## ###",
                                 "#  #  #  #  #   #    #   #  ## ##  # ",
                                 " # #  #  #  #   #     #  #  ## # # # ",
                                 "## ## ## ## ##  #    ##  #  ## # # # " };
            for (int i = 0; i < legends.Length; i++)
                for (int j = 0; j < legends[i].Length; j++)
                    if (legends[i][j] == '#') Dot(298+j, 121+i, Grey);
            Center(227, 135, "PS VITA", 0x88888e);
        }


        void Callouts(string[] w)
        {
            Leader(128, 38, 113, 97, 34, Grey);
            Right(91, 31, w[Fill], Lime);
            Right(110, 43, w[Enemy], Grey);
            Right(110, 52, w[Enemy+1], Grey);
            Right(111, 63, w[Heal], Lime);
            Leader(327, 38, 343, 356, 34, Grey);
            Print(361, 31, w[Dash], White);

            Leader(116, 74, 99, 87, 83, Grey);
            Leader(128, 107, 99, 87, 83, Grey);
            Right(81, 80, w[Move], White);

            // The rear view has recessed grips and a stippled active centre.
            Center(52, 95, w[Rear], Grey);
            Round(15, 105, 75, 34, 14, 0x787980);
            Round(16, 106, 73, 32, 13, 0x232329);
            Round(19, 111, 12, 22, 6, 0x101014);
            Round(74, 111, 12, 22, 6, 0x101014);
            Box(33, 108, 39, 29, Black);
            Box(34, 109, 37, 27, 0x48171d);
            for (int j = 111; j < 136; j += 3)
                for (int i = 36; i < 71; i += 4) Dot(i+(j%2), j, 0x9d3130);
            Disc(52, 109, 2, Black);
            Dot(52, 109, Grey);
            Touch(50, 116, Red);
            Leader(67, 131, 96, 91, 145, Grey);
            Right(86, 142, w[Taunt], White);

            Leader(330, 57, 347, 356, 55, Cyan);
            Print(361, 52, w[Strong], Cyan);
            Leader(344, 74, 350, 356, 74, Red);
            Print(361, 71, w[Grab], Red);
            Leader(330, 88, 350, 356, 89, Blue);
            Print(361, 86, w[Jump], Blue);
            Leader(309, 82, 309, 338, 96, Pink);
            Leader(338, 96, 350, 356, 104, Pink);
            Print(361, 101, w[Punch], Pink);
            Print(361, 111, "(" + w[Hold] + ")", Grey);
            Print(361, 121, w[Loaded], Pink);
            Leader(325, 128, 346, 356, 135, Grey);
            Print(361, 132, "START", Grey);
            Print(402, 132, w[Pause], White);
            Leader(310, 128, 310, 356, 145, Grey);
            Print(361, 142, "SELECT", Grey);
            Print(402, 142, w[Taunt], White);
        }

        // A bar below Square marks a held press, including the charged attacks.
        void Held(int x, int y)
        {
            Face(x, y, Pink, false);
            Box(x-4, y+5, 9, 1, Pink);
        }

        void Moves(string[] w)
        {
            int[] inks = { Pink, Cyan, Red, Blue };
            for (int i = 0; i < 4; i++)
            {
                // Spanish uses two lines for both punch variations.
                int y = Measure(w[DashMoves]) > 140 ? (i == 0 ? 179 : 186 + 13*i) : 179 + 15*i;
                Round(10, y-5, 15, 11, 3, 0x53555c);
                Round(10, y-4, 15, 10, 3, 0x29292e);
                Print(15, y-3, "R", White);
                Print(28, y-3, "+", White);
                Face(40, y, inks[i], false);
                string move = w[DashMoves+i];
                if (Measure(move) > 140)
                {
                    int split = move.LastIndexOf(' ');
                    Print(49, y-7, move.Substring(0, split), inks[i]);
                    Print(49, y+2, move.Substring(split+1), inks[i]);
                }
                else Print(49, y-3, move, inks[i]);
            }

            for (int i = 0; i < 6; i++)
            {
                int y = 175 + 11*i;
                if (i < 2)
                {
                    // Prone opponent with a downward marker.
                    Disc(202, y+2, 2, 0xb57c67);
                    Box(195, y+1, 6, 3, Grey);
                    Box(192, y+2, 4, 2, 0x525363);
                    Print(196, y-6, "↓", White);
                }
                else Face(198, y, Red, false);
                Print(206, y-3, "+", White);
                if (i == 0 || i == 2) Face(218, y, Pink, false);
                else if (i == 1 || i == 3) Held(218, y);
                else Print(216, y-3, i == 4 ? "↓" : "→/↑", Grey);
                Print(i == 5 ? 237 : 226, y-3, w[Specials+1+i], White);
            }

            for (int i = 0; i < 5; i++)
            {
                int y = 177+13*i;
                int x = i < 3 ? 346 : 338;
                if (i < 3)
                {
                    Face(x, y, Pink, false);
                    Face(x+11, y, Pink, false);
                    Print(x+19, y-3, "+", White);
                    if (i != 0) Print(x+27, y-3, i == 1 ? "→" : "↑", Grey);
                    Face(x+38, y, Cyan, false);
                    x += 46;
                }
                else if (i == 3)
                {
                    Face(x, y, Red, false);
                    Print(x+7, y-3, "+", White);
                    Face(x+19, y, Blue, false);
                    x += 27;
                }
                else
                {
                    Print(x-4, y-3, w[Berserk], Lime);
                    x += Measure(w[Berserk]);
                    Print(x, y-3, "+", White);
                    Face(x+12, y, Red, false);
                    x += 20;
                }
                Print(x, y-3, w[Combos+1+i], White);
            }
            Face(92, 245, Pink, false);
            Print(101, 242, w[Hit], Pink);
            Held(175, 245);
            Print(184, 242, w[LoadedHit], Pink);
            Face(345, 245, Red, false);
            Print(354, 242, w[Pick], Red);
            Held(15, 261);
            Print(25, 258, w[Hold], Grey);
            Right(455, 258, Toolbox.language.GetData("MENU_BACK"), White);
            Face(464, 261, Red, false);
        }

        void Draw(string[] w, string key)
        {
            Box(0, 0, Width, Height, 0x0e0d10);
            Box(0, 153, Width, 101, 0x141115);
            Box(0, 254, Width, 16, 0x09090a);
            Box(0, 24, Width, 1, Blood);
            Box(0, 152, Width, 1, Blood);
            Box(0, 237, Width, 1, 0x412025);
            Box(0, 253, Width, 1, Blood);
            // Flecks along the printed rules. Keep the noise off the type,
            // and avoid advancing the game's random stream on a menu visit.
            int seed = 1986;
            for (int i = 0; i < 640; i++)
            {
                seed = (seed * 25173 + 13849) & 65535;
                int x = seed % 472 + 2;
                int y = i < 300 ? 24 : i < 540 ? 152 : 253;
                int d = seed / 4096;
                if (y == 152 && x > 105 && x < 352) continue;
                Box(x, y+d%3-1, 1+d%5, 1, d < 6 ? 0x300a0d : Blood);
                if (d == 12) Box(x, y-3, 1, 2, Blood);
                if (d == 10) Dot(x+2, y+3, 0x751014);
            }
            // Molot has neither Ż nor Ô. Complete the corresponding base
            // letters in the Polish dash heading and the French title.
            const int heading = 0xb70e0d;
            if (key == "POL") Box(44, 154, 2, 2, heading);
            if (key == "FRA")
            {
                Box(306, 2, 3, 2, heading);
                Box(304, 4, 2, 1, heading);
                Box(309, 4, 2, 1, heading);
            }
            Console(w, key == "DEU");
            Callouts(w);
            Moves(w);
        }
    }
}
