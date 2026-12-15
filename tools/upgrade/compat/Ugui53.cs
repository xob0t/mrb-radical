// What the game's own Unity 5.3 uGUI (UnityEngine.UI.dll) needs from Unity 6000.3 that changed, for U2, which runs
// that assembly retargeted instead of com.unity.ugui 2.0 (docs/converter.md, "Outside the serialized files").
//   - UIVertex.uv0 and uv1 became Vector4 in 2017.1 (5.3: Vector2). The code pass retypes each field access and
//     converts through UvRead/UvWrite (retarget-u2.json, "fields").
//   - CanvasRenderer's vertex stream helpers take Vector4 UV lists since then. The 5.3 signatures below convert.
//   - TextGenerator.verts ended with one more quad until 2019.1 (the end of the text), and 5.3's Text draws
//     verts.Count - 4 vertices. Without the quad it drops each text's last character. Verts() adds it back.
//   - 5.3's Text.OnPopulateMesh pixel-snaps the rect's text-anchor point (Unity 6 snaps verts[0]). On a transform
//     with a zero/near-zero scale axis (e.g. *Ready.anim starting at localScale.x = 0 on the activation frame),
//     RectTransformUtility.PixelAdjustPoint collapses the point onto 0 and bakes a large permanent offset into the
//     mesh. PixelAdjustPoint() returns the point unchanged when any ancestor along the transform chain has a
//     singular scale axis.
// The stream helpers run when a mesh effect (Outline, Shadow) rebuilds a mesh, not every frame.
using System.Collections.Generic;
using UnityEngine;

namespace MrbCompat
{
    public static class Ugui53
    {
        public static Vector2 UvRead(Vector4 v) => new Vector2(v.x, v.y);
        public static Vector4 UvWrite(Vector2 v) => new Vector4(v.x, v.y, 0f, 0f);

        static readonly List<Vector4> uv0 = new List<Vector4>(), uv1 = new List<Vector4>();
        static readonly List<UIVertex> verts = new List<UIVertex>();

        // 5.3's Text reads the list at once and keeps nothing of it, so one list serves every call.
        public static IList<UIVertex> Verts(TextGenerator generator)
        {
            verts.Clear();
            verts.AddRange(generator.verts);
            var end = verts.Count > 0 ? verts[verts.Count - 1] : UIVertex.simpleVert;
            end.color = new Color32(0, 0, 0, 0);
            for (int i = 0; i < 4; i++) verts.Add(end);
            return verts;
        }

        // Guard 5.3 uGUI's PixelAdjustPoint against singular transforms (any zero/near-zero scale axis on the element
        // or an ancestor), where inverting into local space collapses the point to 0 and bakes -refPoint into Text.
        public static Vector2 PixelAdjustPoint(Vector2 point, Transform elementTransform, Canvas canvas)
        {
            if (elementTransform == null || canvas == null) return point;
            for (Transform t = elementTransform; t != null; t = t.parent)
            {
                Vector3 s = t.localScale;
                if (Mathf.Abs(s.x) < 1e-6f || Mathf.Abs(s.y) < 1e-6f || Mathf.Abs(s.z) < 1e-6f)
                    return point;
            }
            return RectTransformUtility.PixelAdjustPoint(point, elementTransform, canvas);
        }

        static List<Vector4> Widen(List<Vector2> src, List<Vector4> dst)
        {
            dst.Clear();
            if (src != null)
                foreach (var v in src) dst.Add(UvWrite(v));
            return dst;
        }

        static void Narrow(List<Vector4> src, List<Vector2> dst)
        {
            if (dst == null) return;
            dst.Clear();
            foreach (var v in src) dst.Add(UvRead(v));
        }

        public static void AddUIVertexStream(List<UIVertex> verts, List<Vector3> positions, List<Color32> colors,
            List<Vector2> uv0S, List<Vector2> uv1S, List<Vector3> normals, List<Vector4> tangents)
        {
            // Appends verts to the streams: the UV lists are read and written.
            CanvasRenderer.AddUIVertexStream(verts, positions, colors, Widen(uv0S, uv0), Widen(uv1S, uv1), normals, tangents);
            Narrow(uv0, uv0S);
            Narrow(uv1, uv1S);
        }

        public static void CreateUIVertexStream(List<UIVertex> verts, List<Vector3> positions, List<Color32> colors,
            List<Vector2> uv0S, List<Vector2> uv1S, List<Vector3> normals, List<Vector4> tangents, List<int> indices)
        {
            CanvasRenderer.CreateUIVertexStream(verts, positions, colors, Widen(uv0S, uv0), Widen(uv1S, uv1), normals, tangents, indices);
        }

        public static void SplitUIVertexStreams(List<UIVertex> verts, List<Vector3> positions, List<Color32> colors,
            List<Vector2> uv0S, List<Vector2> uv1S, List<Vector3> normals, List<Vector4> tangents, List<int> indices)
        {
            uv0.Clear();
            uv1.Clear();
            CanvasRenderer.SplitUIVertexStreams(verts, positions, colors, uv0, uv1, normals, tangents, indices);
            Narrow(uv0, uv0S);
            Narrow(uv1, uv1S);
        }
    }
}
