"""切句、時間戳正規化、轉繁體（TK-12，Spec 8）。

輸入 TK-11 的 RawTranscript，輸出 SegmentResult（sentences + full_text）。
規則：
- 以引擎 segment 為基礎（segment 邊界必切）；segment 內以 word 時間戳細切。
- 遇句末標點（。！？，含半形 ?!）切；word 間停頓 > 400ms 切；單句 > 12 秒強制切。
- 時間戳整數毫秒，0 ≤ start_ms < end_ms ≤ duration_ms；相鄰句重疊時以前句 end 截斷。
- 文字以 OpenCC s2twp 轉繁體（台灣用詞）；full_text 為各句以換行串接。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from worker.transcribe.engine import RawSegment, RawTranscript, RawWord

SENTENCE_END = set("。！？!?")
PAUSE_MS = 400
MAX_SENTENCE_MS = 12_000


@dataclass(frozen=True)
class Sentence:
    sequence: int
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class SegmentResult:
    full_text: str
    sentences: list[Sentence]


@lru_cache(maxsize=1)
def _converter():
    import opencc

    return opencc.OpenCC("s2twp")


def to_traditional(text: str) -> str:
    return _converter().convert(text)


def _ms(sec: float) -> int:
    return int(round(sec * 1000))


def _units(seg: RawSegment) -> list[tuple[int, int, str]]:
    """segment 拆成 (start_ms, end_ms, text) 單元；無 word 時整段為一單元。"""
    if seg.words:
        return [(_ms(w.start), _ms(w.end), w.text) for w in seg.words if w.text.strip()]
    return [(_ms(seg.start), _ms(seg.end), seg.text)] if seg.text.strip() else []


def _split(units: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    cur: list[tuple[int, int, str]] = []

    def flush():
        if cur:
            out.append((cur[0][0], cur[-1][1], "".join(u[2] for u in cur).strip()))
            cur.clear()

    for u in units:
        if cur:
            pause = u[0] - cur[-1][1]
            too_long = u[1] - cur[0][0] > MAX_SENTENCE_MS
            if pause > PAUSE_MS or too_long:
                flush()
        cur.append(u)
        if u[2].strip() and u[2].strip()[-1] in SENTENCE_END:
            flush()
    flush()
    return out


def _force_chunks(start: int, end: int, text: str) -> list[tuple[int, int, str]]:
    """單一單元本身 > 12 秒（無 word 細節時）：依字數比例等分時間。"""
    if end - start <= MAX_SENTENCE_MS or len(text) < 2:
        return [(start, end, text)]
    n = min(len(text), -(-(end - start) // MAX_SENTENCE_MS))
    step_t, step_c = (end - start) / n, len(text) / n
    return [(start + round(i * step_t), start + round((i + 1) * step_t),
             text[round(i * step_c):round((i + 1) * step_c)]) for i in range(n)]


def segment(raw: RawTranscript, duration_ms: int) -> SegmentResult:
    if duration_ms <= 0 or raw.is_empty:
        return SegmentResult("", [])
    pieces: list[tuple[int, int, str]] = []
    for seg in raw.segments:
        for s, e, t in _split(_units(seg)):
            pieces.extend(_force_chunks(s, e, t))

    pieces.sort(key=lambda p: p[0])
    norm: list[list] = []
    for s, e, t in pieces:
        t = to_traditional(t.strip())
        s, e = max(0, s), min(e, duration_ms)
        if e <= s:  # 零長度：盡量給 1ms
            e = min(s + 1, duration_ms)
        if not t or e <= s:
            continue
        if norm and s < norm[-1][1]:  # 重疊：截斷前句 end
            norm[-1][1] = s
            if norm[-1][1] <= norm[-1][0]:  # 前句被截成零長度則併入本句
                prev = norm.pop()
                s, t = prev[0], prev[2] + t
        norm.append([s, e, t])

    sentences = [Sentence(i, s, e, t) for i, (s, e, t) in enumerate(norm)]
    return SegmentResult("\n".join(x.text for x in sentences), sentences)


__all__ = ["RawWord", "Sentence", "SegmentResult", "segment", "to_traditional"]
