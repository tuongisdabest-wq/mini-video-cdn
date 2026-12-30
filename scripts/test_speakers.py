import unittest
import autosub
import parsub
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

    def test_two_speakers_keep_two_lines_after_translation(self):
        rows = [[0, 2, "- [Nam 1] a\n- [Nữ 2] b"], [3, 4, "[Nam 1] c"]]
        cues, owner = autosub.split_rows(rows)
        self.assertEqual((len(cues), owner), (3, [0, 0, 1]))
        done = [(0, 2, "[Nam 1] x"), (0, 2, "y"), (3, 4, "z")]
        self.assertEqual([r[3] for r in autosub.join_rows(rows, owner, done, set())], ["- x\n- y", "z"])

    def test_latin_words_keep_spaces_in_japanese(self):
        self.assertEqual(s.join(["I'm", "sorry.", "です", "ね"], "ja"), "I'm sorry.ですね")

    def test_same_voice_in_two_parts_is_one_person(self):
        v = lambda x, y, t=30: {"seconds": t, "vector": [x, y], "probs": [0.9, 0.1], "heard": t}
        voices = {"0:0": v(1, 0), "0:1": v(0, 1), "1:0": v(0.05, 1), "1:1": v(1, 0.05), "1:2": v(0.9, 0.3, 1)}
        out = parsub.cluster(voices)
        self.assertEqual(len(set(out.values())), 2)
        self.assertEqual((out["0:0"], out["0:0"]), (out["1:1"], out["1:2"]))
        self.assertEqual(len(set(parsub.cluster(voices, 1).values())), 1)

    def test_turn_times_mapped_back_from_speech_only(self):
        voice, back = parsub.speech_only(parsub.np.zeros(16000 * 100, dtype="float32"), [(10, 12), (50, 53)])
        self.assertAlmostEqual(len(voice) / 16000, 5.6)
        got = back([(0.5, 4.0, 1)])
        self.assertEqual([(round(a, 2), round(b, 2)) for a, b, _ in got], [(10.5, 12.0), (50.0, 51.7)])

    def test_parts_cut_in_silence(self):
        self.assertEqual(parsub.cut_points([(0, 40), (44, 100)], 100, 2), [0.0, 42.0, 100])
        # 20 giây nói ở đầu, còn lại thưa: cắt theo lượng tiếng nói chứ không theo đồng hồ
        self.assertEqual(parsub.cut_points([(0, 10), (11, 21), (500, 510), (900, 910)], 1000, 2), [0.0, 260.5, 1000])

    def test_tiny_speaker_merged_into_similar_voice(self):
        turns = [(0, 5, 0), (5, 10, 1), (10, 11, 2)]
        voice = {(0, 5): [1, 0], (5, 10): [0, 1], (10, 11): [0.1, 0.9]}
        self.assertEqual(s.merge_tiny(turns, lambda x: voice[x[0]])[2], (10, 11, 1))

    def test_clean_spans_exclude_overlap(self):
        self.assertEqual(s.clean_spans([(0, 6, 1), (4, 9, 2)], 1), [(0, 4)])


if __name__ == "__main__":
    unittest.main()
