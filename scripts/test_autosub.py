import unittest
import autosub


class T(unittest.TestCase):
    cues = [(i * 2.0, i * 2.0 + 1.5, f"line {i}") for i in range(130)]

    def test_audio_url(self):
        m = 'x\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",DEFAULT=YES,URI="audio/ja/index.m3u8"\n'
        self.assertEqual(autosub.audio_url("https://h/videos/a/1/master.m3u8", m), "https://h/videos/a/1/audio/ja/index.m3u8")
        self.assertEqual(autosub.audio_url("https://h/m.m3u8", "#EXTM3U"), "https://h/m.m3u8")

    def test_vietnamese_skips_gemini(self):
        def boom(*a):
            raise AssertionError("không được gọi Gemini")
        self.assertEqual(autosub.choose("vi", self.cues, "k", boom), (self.cues, 0))

    def test_translate_keeps_times(self):
        out, _ = autosub.choose("ja", self.cues, "k", lambda k, ls, ctx: {i: f"câu {i}" for i, _ in ls})
        self.assertEqual(out[129], (258.0, 259.5, "câu 129"))

    def test_one_blocked_part_keeps_original(self):
        def call(k, ls, ctx):
            if any(i == 7 for i, _ in ls):
                raise autosub.Blocked("bị chặn")
            return {i: "ok" for i, _ in ls}
        out, failed = autosub.choose("en", self.cues, "k", call)
        self.assertEqual((out[7][2], out[100][2], failed > 0), ("line 7", "ok", True))

    def test_prompt_has_context_note_and_title(self):
        seen = []
        def call(k, ls, ctx):
            seen.append(ctx)
            return {i: f"câu {i}" for i, _ in ls}
        autosub.choose("ja", self.cues, "k", call)
        text = autosub.build_prompt([(60, "line 60")], seen[1], note="xưng ông tui", title="Đi chơi")
        for part in ("câu 59", "xưng ông tui", "Đi chơi"):
            self.assertIn(part, text)

    def run_engine(self, pick, gem_fail=True, groq_fail=False, groq_key="q"):
        seen = []
        def gem(k, ls, ctx, models, *extra):
            seen.append(models[0])
            if gem_fail is True or models[0] == gem_fail:
                raise autosub.Fail("503")
            return {i: "g" for i, _ in ls}
        def gq(k, ls, *extra):
            seen.append("groq")
            if groq_fail:
                raise autosub.Fail("429")
            return {i: "q" for i, _ in ls}
        old = autosub.gemini, autosub.groq, autosub.time.sleep
        autosub.gemini, autosub.groq, autosub.time.sleep = gem, gq, lambda s: None
        try:
            call, used = autosub.engine(pick, "g", groq_key=groq_key)
            for i in range(2):
                call(None, [(i, "a")])
        finally:
            autosub.gemini, autosub.groq, autosub.time.sleep = old
        return seen, used

    def test_helium_busy_goes_to_next_gemini(self):
        seen, used = self.run_engine("auto", gem_fail=autosub.HELIUM)
        self.assertEqual(seen, [autosub.HELIUM, "gemini-3.5-flash-lite"] * 2)   # đợt sau vẫn thử Helium trước
        self.assertEqual(used, {"gemini-3.5-flash-lite": 2})

    def test_groq_is_last(self):
        seen, used = self.run_engine("auto")
        self.assertEqual(seen[:len(autosub.MODELS) + 1], autosub.MODELS + ["groq"])
        self.assertEqual(used, {autosub.GROQ_MODEL: 2})

    def test_picked_model_stays_first(self):
        seen, _ = self.run_engine("groq", gem_fail=False, groq_fail=True)
        self.assertEqual(seen, ["groq", autosub.HELIUM] * 2)
        self.assertEqual(autosub.order("lite")[0], "gemini-3.5-flash-lite")

    def test_all_models_fail(self):
        with self.assertRaises(autosub.Fail):
            self.run_engine("auto", groq_fail=True)

    def test_unspoken_lines_are_flagged(self):
        cues = [(0, 2, "nói"), (10, 12, "bịa"), (20, 24, "nửa")]
        self.assertEqual(autosub.unspoken(cues, [(0, 1.5), (22, 30)]), {1})
        self.assertEqual(autosub.unspoken(cues, None), set())

    def test_gemini_reports_silent_lines(self):
        reply = {"candidates": [{"content": {"parts": [{"text": '[{"id":0,"vi":"a"},{"id":1,"vi":"b","silent":true}]'}]}}]}
        old = autosub.http
        autosub.http = lambda *a, **k: ({}, autosub.json.dumps(reply).encode())
        try:
            doubt = set()
            got = autosub.gemini("k", [(0, "x"), (1, "y")], models=["m"], audio="AA", when={0: [0, 1], 1: [2, 3]}, doubt=doubt)
        finally:
            autosub.http = old
        self.assertEqual((got, doubt), ({0: "a", 1: "b"}, {1}))

    def test_groq_cues_drop_silence(self):
        segs = [{"start": 0, "end": 1, "text": " hi "}, {"start": 1, "end": 2, "text": "x", "no_speech_prob": 0.9, "avg_logprob": -2}]
        self.assertEqual(autosub.groq_cues(segs), [(0.0, 1.0, "hi")])

    def test_all_fail_attaches_nothing(self):
        def fail(*a):
            raise autosub.Fail("x")
        with self.assertRaises(autosub.Fail):
            autosub.choose("ko", self.cues, "k", fail)


if __name__ == "__main__":
    unittest.main()
