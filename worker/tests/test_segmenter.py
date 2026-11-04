from worker.transcribe.engine import RawSegment, RawTranscript, RawWord
from worker.transcribe.segmenter import MAX_SENTENCE_MS, segment, to_traditional


def W(s, e, t):
    return RawWord(s, e, t)


def raw(*segs):
    return RawTranscript("faster-whisper:small", "zh", None, list(segs))


def check_invariants(res, duration_ms):
    prev_end = 0
    for i, x in enumerate(res.sentences):
        assert x.sequence == i
        assert isinstance(x.start_ms, int) and isinstance(x.end_ms, int)
        assert 0 <= x.start_ms < x.end_ms <= duration_ms
        assert x.start_ms >= prev_end
        assert x.text
        prev_end = x.end_ms
    assert res.full_text == "\n".join(x.text for x in res.sentences)


def test_empty():
    assert segment(raw(), 5000).sentences == []
    r = segment(raw(RawSegment(0, 1, "  ")), 5000)
    assert r.full_text == "" and r.sentences == []


def test_split_on_sentence_end_punct():
    seg = RawSegment(0, 3, "收到。请重复！好？", [
        W(0.0, 0.5, "收到。"), W(0.6, 1.2, "请重复！"), W(1.3, 1.8, "好?")])
    r = segment(raw(seg), 5000)
    assert [x.text for x in r.sentences] == ["收到。", "請重複！", "好?"]
    check_invariants(r, 5000)


def test_comma_does_not_split():
    seg = RawSegment(0, 2, "…", [W(0.0, 0.5, "塔台,"), W(0.6, 1.2, "你好")])
    assert [x.text for x in segment(raw(seg), 5000).sentences] == ["塔臺,你好"]


def test_pause_over_400ms_splits_exactly():
    seg = RawSegment(0, 5, "…", [W(0.0, 0.5, "甲"), W(0.9, 1.0, "乙"),  # 400ms：不切
                                W(1.401, 1.6, "丙")])  # 401ms：切
    r = segment(raw(seg), 5000)
    assert [(x.text, x.start_ms, x.end_ms) for x in r.sentences] == [
        ("甲乙", 0, 1000), ("丙", 1401, 1600)]


def test_force_split_over_12s_by_words():
    words = [W(i * 0.4, i * 0.4 + 0.35, "字") for i in range(75)]  # 連續 ~30s，無停頓
    r = segment(raw(RawSegment(0, 30, "…", words)), 31000)
    assert len(r.sentences) >= 3
    assert all(x.end_ms - x.start_ms <= MAX_SENTENCE_MS for x in r.sentences)
    assert "".join(x.text for x in r.sentences) == "字" * 75
    check_invariants(r, 31000)


def test_force_split_over_12s_without_words():
    r = segment(raw(RawSegment(0, 30, "一二三四五六七八九十")), 30000)
    assert all(x.end_ms - x.start_ms <= MAX_SENTENCE_MS for x in r.sentences)
    assert "".join(x.text for x in r.sentences) == "一二三四五六七八九十"
    check_invariants(r, 30000)


def test_segment_boundary_always_splits():
    r = segment(raw(RawSegment(0, 1, "甲", [W(0, 1, "甲")]),
                    RawSegment(1.1, 2, "乙", [W(1.1, 2, "乙")])), 3000)
    assert [x.text for x in r.sentences] == ["甲", "乙"]


def test_ms_rounding_and_clamp_to_duration():
    seg = RawSegment(-0.2, 5.2, "…", [W(-0.2, 0.3337, "早安。"), W(4.0, 5.2, "再见。")])
    r = segment(raw(seg), 5000)
    assert [(x.start_ms, x.end_ms) for x in r.sentences] == [(0, 334), (4000, 5000)]
    check_invariants(r, 5000)


def test_overlap_truncates_previous_end():
    r = segment(raw(RawSegment(0, 2, "甲", [W(0, 2, "甲。")]),
                    RawSegment(1.5, 3, "乙", [W(1.5, 3, "乙。")])), 4000)
    assert [(x.start_ms, x.end_ms) for x in r.sentences] == [(0, 1500), (1500, 3000)]
    check_invariants(r, 4000)


def test_overlap_full_cover_merges():
    r = segment(raw(RawSegment(1, 2, "甲", [W(1, 2, "甲")]),
                    RawSegment(1, 3, "乙", [W(1, 3, "乙")])), 4000)
    check_invariants(r, 4000)
    assert "".join(x.text for x in r.sentences) == "甲乙"


def test_zero_length_and_out_of_range():
    r = segment(raw(RawSegment(1, 1, "甲", [W(1, 1, "甲")]),
                    RawSegment(9, 10, "乙", [W(9, 10, "乙")])), 5000)
    assert [(x.start_ms, x.end_ms, x.text) for x in r.sentences] == [(1000, 1001, "甲")]
    check_invariants(r, 5000)


def test_traditional_s2twp():
    got = to_traditional("这里是紧急频道，请确认目前天气状况。")
    assert got == "這裡是緊急頻道，請確認目前天氣狀況。"
    assert to_traditional("软件 信息 网络") == "軟體 資訊 網路"  # twp 台灣用詞


def test_real_engine_shape_from_tk11():
    segs = [RawSegment(0.0, 2.72, "塔台你好,这里是紧急频道。",
                       [W(0.0, 1.0, "塔台"), W(1.0, 1.4, "你好,"),
                        W(1.5, 2.72, "这里是紧急频道。")]),
            RawSegment(3.32, 5.46, "请确认目前天气状况。",
                       [W(3.32, 5.46, "请确认目前天气状况。")])]
    r = segment(raw(*segs), 8616)
    assert r.full_text == "塔臺你好,這裡是緊急頻道。\n請確認目前天氣狀況。"
    check_invariants(r, 8616)
