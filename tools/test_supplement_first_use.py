"""Run with python -I -m unittest discover -s tools -p test_supplement_first_use.py."""

import unittest

from supplement_first_use import supplement


def row(path_id, kind="tex", **changes):
    return dict(scene="Target", file="a", path_id=path_id, kind=kind, phase="run",
                depth=0, size=120, name="example", **{"class": 28}) | changes


class SupplementTests(unittest.TestCase):
    base = ("# header\nTarget\ttex\ta\t1\tLP\t28\t120\told name\n"
            "Target\tobj\ta\t2\t-\t28\t120\tchild\n"
            "Other\ttex\ta\t1\tLP\t28\t120\tcaf\u00e9\n").encode()
    packed = {("a", i) for i in range(1, 8)}

    def test_promotes_in_place_and_appends_once(self):
        draws = [row(1), row(2), row(2)]
        objects = [row(2, "obj"), row(3, "obj", depth=2), row(3, "obj")]
        result = supplement(self.base, "Target", self.packed, draws, objects)
        expected = self.base.replace(b"\tLP\t", b"\tL\t", 1).replace(
            b"Other\t", b"Target\ttex\ta\t2\tL\t28\t120\texample\n"
                        b"Target\tobj\ta\t3\tS\t28\t120\texample\nOther\t")
        self.assertEqual(result, expected)
        self.assertEqual(supplement(result, "Target", self.packed, draws, objects), expected)

    def test_excludes_late_constructions_and_unrelated_draws(self):
        draws = [row(1), row(2), row(1, "obj"), row(2, "obj", depth=2),
                 row(3, scene="Other"), row(4, phase="load"), row(5, depth=1),
                 row(6, **{"class": 89}), row(7, file="b"), row(8)]
        objects = [row(3, "obj", phase="load"), row(4, "obj", scene="Other")]
        self.assertEqual(supplement(self.base, "Target", self.packed, draws, objects), self.base)

    def test_refuses_stale_metadata(self):
        with self.assertRaises(ValueError):
            supplement(self.base, "Target", self.packed, [row(1, size=444)])

    def test_missing_scene(self):
        with self.assertRaises(ValueError):
            supplement(self.base, "Unknown", self.packed, [row(1)])
