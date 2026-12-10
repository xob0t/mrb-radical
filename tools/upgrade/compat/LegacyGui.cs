// Stand-ins for the legacy GUI components Unity 2019.3 removed (GUIText, GUITexture and their base GUIElement).
//
// No scene or prefab of the game has one (the export has no class 131 or 132 object), so these are only reached by
// code that looks for one and finds none: Rewired's on-screen logger, Rewired's touch-joystick demo and a Standard
// Assets demo menu. The code pass retargets the type references here (tools/upgrade/code/retarget.json), so that
// code loads and runs, and a GetComponent<GUIText>() answers null as in the game.
using UnityEngine;

namespace MrbCompat
{
    public class GUIElement : MonoBehaviour
    {
        public bool HitTest(Vector3 screenPosition) => false;
        public bool HitTest(Vector3 screenPosition, Camera camera) => false;
        public Rect GetScreenRect() => default;
        public Rect GetScreenRect(Camera camera) => default;
    }

    public class GUIText : GUIElement
    {
        public string text { get; set; }
        public Material material { get; set; }
        public Font font { get; set; }
        public Color color { get; set; } = Color.white;
        public int fontSize { get; set; }
        public Vector2 pixelOffset { get; set; }
    }

    public class GUITexture : GUIElement
    {
        public Color color { get; set; } = new Color(0.5f, 0.5f, 0.5f, 0.5f);
        public Texture texture { get; set; }
        public Rect pixelInset { get; set; }
        public RectOffset border { get; set; } = new RectOffset();
    }
}
