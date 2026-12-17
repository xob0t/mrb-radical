// Guards uGUI pixel-snapping against singular (zero-scale) transforms (C# 5; built into MrbRadical).
//
// Hooked by radical/passes/Platform.cs on UnityEngine.UI:
//   - UnityEngine.UI.Graphic.PixelAdjustPoint -> MrbUiCompat.PixelAdjustPoint
//   - UnityEngine.UI.Graphic.GetPixelAdjustedRect -> MrbUiCompat.PixelAdjustRect
//
// Unity 5.3's Text.OnPopulateMesh (shipped in U2's UnityEngine.UI.dll) snaps the rect's text-anchor point
// (e.g. (+80, +15) for PlayerSelection's "READY" text) via Graphic.PixelAdjustPoint. When an Animator clip
// activates the element with a zero scale axis on frame 0 (such as *Ready.anim starting at localScale.x = 0),
// RectTransformUtility.PixelAdjustPoint collapses that axis to 0 and permanently bakes a large offset (-80 px)
// into the generated mesh. Returning the point (or rect) unchanged whenever the transform or any ancestor has
// a zero/near-zero scale axis matches the intended non-singular layout while keeping non-singular snapping exact.
//
// PR #49 added the same PixelAdjustPoint guard to U2's upstream converter (tools/upgrade/compat/Ugui53.cs),
// which only takes effect when regenerating work/u2/player. Enforcing the guard here in radical/passes/Platform.cs
// guarantees every PC GameAssembly.dll, Vita eboot.bin/VPK, and web-builder base gets the fix regardless of
// whether MRB_PLAYER was rebuilt after PR #49 (and is a clean no-op on PixelAdjustPoint if Ugui53 already patched it).
using UnityEngine;

namespace MrbRadical
{
    public static class MrbUiCompat
    {
        static bool HasZeroScale(Transform elementTransform)
        {
            for (Transform t = elementTransform; t != null; t = t.parent)
            {
                Vector3 s = t.localScale;
                if (Mathf.Abs(s.x) < 1e-6f || Mathf.Abs(s.y) < 1e-6f || Mathf.Abs(s.z) < 1e-6f)
                    return true;
            }
            return false;
        }

        public static Vector2 PixelAdjustPoint(Vector2 point, Transform elementTransform, Canvas canvas)
        {
            if (elementTransform == null || canvas == null || HasZeroScale(elementTransform))
                return point;
            return RectTransformUtility.PixelAdjustPoint(point, elementTransform, canvas);
        }

        public static Rect PixelAdjustRect(RectTransform rectTransform, Canvas canvas)
        {
            if (rectTransform == null)
                return new Rect();
            if (canvas == null || HasZeroScale(rectTransform))
                return rectTransform.rect;
            return RectTransformUtility.PixelAdjustRect(rectTransform, canvas);
        }
    }
}
