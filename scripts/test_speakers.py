import unittest
import speakers as s


class T(unittest.TestCase):
    def test_overlap_trimmed_or_merged(self):
        a = s.no_overlap([[0, 4.48, "a", 1], [4.44, 6, "b", 2]])
        self.assertLess(a[0][1], a[1][0])
        b = s.no_overlap([[0, 3, "a", 1], [1, 4, "b", 2]])
        self.assertEqual((len(b), b[0][2]), (1, "- a\n- b"))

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
