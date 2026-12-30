import unittest
import speakers as s


class T(unittest.TestCase):
    def test_overlap_never_merged(self):
        for cues in ([[0, 4.48, "a", 1], [4.44, 6, "b", 2]], [[0, 3, "a", 1], [0.1, 9, "b", 2]]):
            out = s.no_overlap(cues)
            self.assertEqual([c[2] for c in out], ["a", "b"])
            self.assertLess(out[0][1], out[1][0])

    def test_japanese_phrase_not_cut(self):
        words = [(i * 0.2, i * 0.2 + 0.2, c) for i, c in enumerate("バッグが買いたくて")]
        items = s.units(words, "ja")
        self.assertEqual([t for _, _, t in items], ["バッグが", "買いたくて"])

    def test_start_only_moves_earlier(self):
        self.assertAlmostEqual(s.retime([[5.0, 6.0, "a", 1]], [4.8, 5.1])[0][0], 4.7)

    def test_tags_stripped(self):
        self.assertEqual(s.TAG.sub("", "- [Nữ 1] a\n- [Không rõ] b"), "a\nb")


if __name__ == "__main__":
    unittest.main()
