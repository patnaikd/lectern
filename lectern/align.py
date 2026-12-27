"""Turn engine timing output into times for the written words of a sentence.

Words are reported as character offsets into the sentence, so the browser can
highlight exactly what is on the page. Offsets are in Unicode code points.
"""
import difflib
import re

_STRESS = "\u02c8\u02cc\u02d0"  # primary stress, secondary stress, length mark


def word_spans(sentence):
    """(start, end) of each whitespace-delimited word that has a letter or digit."""
    return [m.span() for m in re.finditer(r"\S+", sentence) if re.search(r"[^\W_]", m.group())]


def _letters(phonemes):
    return [c for c in phonemes if c.isalpha() and c not in _STRESS]


def from_phonemes(sentence, timed, phonemize, duration):
    """For engines that time phonemes: [(phoneme, start_s, end_s)].

    Each word is phonemized alone and matched, in order, against what was spoken.
    Words that cannot be matched get a time interpolated from their neighbours.
    """
    spans = word_spans(sentence)
    spoken, times = [], []
    for phoneme, start, end in timed:
        for c in _letters(phoneme):
            spoken.append(c)
            times.append((start, end))
    expect, owner = [], []
    for i, (a, b) in enumerate(spans):
        letters = _letters(phonemize(sentence[a:b]))
        expect += letters
        owner += [i] * len(letters)
    found = [None] * len(spans)
    hits = [0] * len(spans)
    matcher = difflib.SequenceMatcher(None, expect, spoken, autojunk=False)
    for a, b, n in matcher.get_matching_blocks():
        for k in range(n):
            i = owner[a + k]
            start, end = times[b + k]
            hits[i] += 1
            found[i] = (start, end) if found[i] is None else (min(found[i][0], start), max(found[i][1], end))
    for i in range(len(spans)):
        if hits[i] * 2 < owner.count(i):  # too little evidence, interpolate instead
            found[i] = None
    return fill(spans, found, duration)


def from_tokens(sentence, tokens, duration):
    """For engines that time text tokens: [(token_text, start_s|None, end_s|None)]."""
    spans = word_spans(sentence)
    found = [None] * len(spans)
    pos = 0
    for text, start, end in tokens:
        at = sentence.find(text, pos) if text else -1
        if at < 0:
            continue
        pos = at + len(text)
        if start is None or end is None:
            continue
        for i, (a, b) in enumerate(spans):
            if a < pos and at < b:
                found[i] = (start, end) if found[i] is None else (min(found[i][0], start), max(found[i][1], end))
    return fill(spans, found, duration)


def fill(spans, found, duration):
    """Give every word a time; share gaps in proportion to word length."""
    out = []
    i = 0
    prev_end = 0.0
    while i < len(spans):
        if found[i] is not None:
            start = max(found[i][0], out[-1]["t0"] if out else 0.0)
            end = max(found[i][1], start)
            out.append({"s": spans[i][0], "e": spans[i][1], "t0": start, "t1": end})
            prev_end = end
            i += 1
            continue
        j = i
        while j < len(spans) and found[j] is None:
            j += 1
        gap_end = found[j][0] if j < len(spans) else duration
        gap = max(gap_end - prev_end, 0.0)
        total = sum(b - a for a, b in spans[i:j])
        at = prev_end
        for a, b in spans[i:j]:
            share = gap * (b - a) / total
            out.append({"s": a, "e": b, "t0": at, "t1": at + share})
            at += share
        prev_end = at
        i = j
    return out
