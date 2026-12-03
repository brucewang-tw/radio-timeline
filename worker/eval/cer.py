"""字元錯誤率。比對前先去掉標點與空白，再以 OpenCC s2twp 轉成台灣繁體。

CER ＝ Levenshtein 字距離 ÷ 標準答案字數。
整體 CER ＝ 全部距離加總 ÷ 全部標準答案字數。
標準答案沒有字、模型卻有輸出時，該段 CER 無定義（None）。
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from worker.transcribe.segmenter import to_traditional


@dataclass(frozen=True)
class CerScore:
    normalized_reference: str
    normalized_hypothesis: str
    distance: int
    ref_chars: int
    cer: float | None


def normalize(text: str) -> str:
    kept = []
    for ch in text:
        if ch.isspace():
            continue
        category = unicodedata.category(ch)
        if category.startswith(("P", "Z")):
            continue
        kept.append(ch)
    return to_traditional("".join(kept))


def levenshtein(left: str, right: str) -> int:
    """字元編輯距離。空字串的距離就是另一邊的長度。"""
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    prev = list(range(len(right) + 1))
    for i, ca in enumerate(left, 1):
        cur = [i]
        for j, cb in enumerate(right, 1):
            insert = cur[j - 1] + 1
            delete = prev[j] + 1
            replace = prev[j - 1] + (ca != cb)
            cur.append(min(insert, delete, replace))
        prev = cur
    return prev[-1]


def cer_ratio(distance: int, ref_chars: int) -> float | None:
    if ref_chars == 0:
        return 0.0 if distance == 0 else None
    return distance / ref_chars


def score_pair(reference: str, hypothesis: str) -> CerScore:
    norm_ref = normalize(reference)
    norm_hyp = normalize(hypothesis)
    distance = levenshtein(norm_ref, norm_hyp)
    return CerScore(norm_ref, norm_hyp, distance, len(norm_ref), cer_ratio(distance, len(norm_ref)))
