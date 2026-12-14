using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace MrbRadical
{
    public static partial class MrbPerf
    {
        // MRB tests vertically for characters or weapons that slipped outside the
        // walkable strip. Only reject segments outside every wall on that layer.
        struct Wall
        {
            public int mask;
            public float left, right, bottom, top;
            public float nx, ny, low, high;
        }

        static Scene s_WallScene;
        static Wall[] s_Walls;
        static int s_TopMask, s_BottomMask;
        static bool s_CheckWalls;
        static int s_WallProbes, s_WallMisses;

        static void PrepareWalls(Scene scene)
        {
            s_Walls = null;
            string mode;
            try { mode = Environment.GetEnvironmentVariable("RADICAL_MRB_WALL_CAST"); }
            catch (Exception) { return; }
            s_CheckWalls = mode == "check";
            if (mode != "1" && !s_CheckWalls) return;
#pragma warning disable 0618
            if (!Physics2D.autoSyncTransforms) return;
#pragma warning restore 0618
            int top = LayerMask.NameToLayer("WallTop"), bottom = LayerMask.NameToLayer("WallBottom");
            if (top < 0 || bottom < 0 || top == bottom) return;
            s_TopMask = 1 << top;
            s_BottomMask = 1 << bottom;
            var walls = new List<Wall>();
            int layers = 0;
            foreach (Collider2D c in Resources.FindObjectsOfTypeAll<Collider2D>())
            {
                if (c == null) return;
                GameObject obj = c.gameObject;
                int layer = obj.layer;
                if (layer != top && layer != bottom) continue;
                if (!obj.scene.IsValid()) continue;
                if (obj.scene != scene) return;
                BoxCollider2D box = c as BoxCollider2D;
                if (box == null || box.edgeRadius != 0f) return;
                if (obj.transform.root.name != "Walls") return;
                // Include inactive boxes so level progression may switch them on.
                // Diagonal is a passive marker containing only a collision factor.
                for (Transform node = obj.transform; node != null; node = node.parent)
                {
                    foreach (Component component in node.GetComponents<Component>())
                    {
                        if (component is Transform || component is BoxCollider2D || component is Diagonal) continue;
                        var body = component as Rigidbody2D;
                        if (body == null || body.bodyType == RigidbodyType2D.Dynamic ||
                            body.linearVelocity.sqrMagnitude != 0f || body.angularVelocity != 0f) return;
                    }
                }
                Vector2 half = box.size * 0.5f, center = box.offset;
                Wall w = new Wall { mask = 1 << layer, left = float.PositiveInfinity, right = float.NegativeInfinity,
                                    bottom = float.PositiveInfinity, top = float.NegativeInfinity };
                Vector2[] corners = new Vector2[4];
                for (int j = 0; j < 4; j++)
                {
                    Vector3 corner = obj.transform.TransformPoint(new Vector3(
                        center.x + ((j & 1) == 0 ? half.x : -half.x),
                        center.y + ((j & 2) == 0 ? half.y : -half.y), 0f));
                    if (!Finite(corner.x) || !Finite(corner.y)) return;
                    corners[j] = corner;
                    w.left = Mathf.Min(w.left, corner.x);
                    w.right = Mathf.Max(w.right, corner.x);
                    w.bottom = Mathf.Min(w.bottom, corner.y);
                    w.top = Mathf.Max(w.top, corner.y);
                }
                if (!(w.left < w.right && w.bottom < w.top)) return;
                const float margin = 0.2f;
                w.left -= margin;
                w.right += margin;
                w.bottom -= margin;
                w.top += margin;
                // A diagonal can cover a large rectangle. Use its long edge normal as
                // an additional separating axis. Project all four corners, including
                // any shear introduced by a scaled parent, and pad in world units.
                Vector2 u = corners[1] - corners[0], v = corners[2] - corners[0];
                Vector2 axis = (u.sqrMagnitude > v.sqrMagnitude ? u : v).normalized;
                w.nx = -axis.y;
                w.ny = axis.x;
                w.low = float.PositiveInfinity;
                w.high = float.NegativeInfinity;
                foreach (Vector2 corner in corners)
                {
                    float proj = corner.x * w.nx + corner.y * w.ny;
                    w.low = Mathf.Min(w.low, proj - margin);
                    w.high = Mathf.Max(w.high, proj + margin);
                }
                if (!Finite(w.low) || !Finite(w.high)) return;
                walls.Add(w);
                layers |= w.mask;
            }
            if (layers != (s_TopMask | s_BottomMask)) return;
            s_WallScene = scene;
            s_Walls = walls.ToArray();
            s_WallProbes = s_WallMisses = 0;
            Debug.Log("MRB_WALL " + scene.name + " boxes=" + walls.Count + " mode=" + mode);
        }

        static bool Finite(float value)
        {
            return !float.IsNaN(value) && !float.IsInfinity(value);
        }

        // Keep the original overload and its trigger and depth defaults on every fallback.
#pragma warning disable 0618
        public static int WallLinecast(Vector2 a, Vector2 b, RaycastHit2D[] results, int mask)
        {
            Wall[] walls = s_Walls;
            if (walls == null || (mask != s_TopMask && mask != s_BottomMask) || a.x != b.x ||
                !Finite(a.x) || !Finite(a.y) || !Finite(b.y))
                return Physics2D.LinecastNonAlloc(a, b, results, mask);
            if (s_CheckWalls) s_WallProbes++;
            for (int i = 0; i < walls.Length; i++)
            {
                if ((mask & walls[i].mask) == 0 || a.x < walls[i].left || a.x > walls[i].right ||
                    (a.y < walls[i].bottom && b.y < walls[i].bottom) ||
                    (a.y > walls[i].top && b.y > walls[i].top)) continue;
                float x = a.x * walls[i].nx;
                float p = x + a.y * walls[i].ny, q = x + b.y * walls[i].ny;
                if ((p < walls[i].low && q < walls[i].low) ||
                    (p > walls[i].high && q > walls[i].high)) continue;
                return Physics2D.LinecastNonAlloc(a, b, results, mask);
            }
            if (!s_CheckWalls)
            {
                // The original query also flushes pending changes into Box2D.
                // Deferring that sync alters contact order in Survival 6.
                // The bottom probe only follows a top miss in the same method.
                // Only local arithmetic and the cached layer lookup intervene.
                if (mask == s_TopMask) Physics2D.SyncTransforms();
                return 0;
            }
            int hits = Physics2D.LinecastNonAlloc(a, b, results, mask);
            if (hits != 0)
            {
                Debug.LogError("MRB_WALL missed a collision");
                s_Walls = null;
            }
            if (++s_WallMisses % 1000 == 0)
                Debug.Log("MRB_WALL would skip " + s_WallMisses + " of " + s_WallProbes);
            return hits;
#pragma warning restore 0618
        }
    }
}
