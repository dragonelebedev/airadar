"""Latvijas valsts reģistrācijas numura zīmju gramatika.

Normalizē OCR rezultātus, labo tipiskās OCR kļūdas atkarībā no pozīcijas
(burts / cipars) un nosaka numura zīmes tipu.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

# OCR sajaukšanas tabulas: pozīcijā, kur jābūt burtam / ciparam
TO_LETTER = {"0": "O", "1": "I", "2": "Z", "4": "A", "5": "S", "6": "G", "7": "T", "8": "B"}
TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "U": "0", "I": "1", "L": "1", "J": "1", "T": "7",
            "Z": "2", "S": "5", "B": "8", "G": "6", "A": "4"}

TAXI_PREFIXES = ("TX", "TQ")
DIPLOMATIC_PREFIXES = ("CD",)


@dataclass(frozen=True)
class PlateInfo:
    text: str          # normalizēts teksts bez defises, piem. "AB1234"
    display: str       # kā uz zīmes, piem. "AB-1234"
    kind: str          # standard | taxi | trailer | diplomatic | personalized | unknown
    valid: bool
    corrected: bool    # vai tika piemērota OCR korekcija


_STD = re.compile(r"^([A-Z]{2})(\d{1,4})$")
_TRAILER = re.compile(r"^([A-Z])(\d{3,4})$")
_PERSONAL = re.compile(r"^(?=.*[A-Z])[A-Z0-9]{2,8}$")


def clean(raw: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (raw or "").upper().replace("Ā", "A").replace("Ē", "E")
                  .replace("Ī", "I").replace("Ū", "U").replace("Š", "S").replace("Ž", "Z")
                  .replace("Č", "C").replace("Ģ", "G").replace("Ķ", "K").replace("Ļ", "L")
                  .replace("Ņ", "N"))


def _coerce(text: str, letters: int) -> str:
    """Pirmās `letters` pozīcijas → burti, pārējās → cipari."""
    out = []
    for i, ch in enumerate(text):
        if i < letters:
            out.append(TO_LETTER.get(ch, ch))
        else:
            out.append(TO_DIGIT.get(ch, ch))
    return "".join(out)


def parse(raw: str) -> PlateInfo:
    t = clean(raw)
    if not t:
        return PlateInfo("", "", "unknown", False, False)

    # 1) Standarta formāts AB-1234 (ieskaitot taksometrus TX/TQ un diplomātiskos CD)
    if 3 <= len(t) <= 6:
        c = _coerce(t, 2)
        m = _STD.match(c)
        if m:
            kind = "standard"
            if m.group(1) in TAXI_PREFIXES:
                kind = "taxi"
            elif m.group(1) in DIPLOMATIC_PREFIXES:
                kind = "diplomatic"
            return PlateInfo(c, f"{m.group(1)}-{m.group(2)}", kind, True, c != t)

    # 2) Piekabes formāts A-123 / A-1234
    if 4 <= len(t) <= 5:
        c = _coerce(t, 1)
        m = _TRAILER.match(c)
        if m and not t[:2].isalpha():
            return PlateInfo(c, f"{m.group(1)}-{m.group(2)}", "trailer", True, c != t)

    # 3) Individuālā (personalizētā) zīme: 2–8 simboli, ne tikai cipari, max 3 vienādi pēc kārtas
    if _PERSONAL.match(t) and not re.search(r"(.)\1\1\1", t):
        return PlateInfo(t, t, "personalized", True, False)

    return PlateInfo(t, t, "unknown", False, False)


def vote(reads: list[tuple[str, float]]) -> tuple[PlateInfo, float]:
    """Vairāku kadru balsošana pa simboliem.

    reads: [(ocr_teksts, ticamība)]. Atgriež labāko PlateInfo un apvienoto ticamību 0..1.
    """
    parsed = [(parse(r), c) for r, c in reads if r]
    parsed = [(p, c) for p, c in parsed if p.text]
    if not parsed:
        return PlateInfo("", "", "unknown", False, False), 0.0

    # Dodam priekšroku derīgiem numuriem; grupējam pēc garuma
    by_len: dict[int, list[tuple[PlateInfo, float]]] = defaultdict(list)
    for p, c in parsed:
        by_len[len(p.text)].append((p, c * (1.0 if p.valid else 0.4)))
    length = max(by_len, key=lambda k: sum(c for _, c in by_len[k]))
    group = by_len[length]

    chars = []
    agree = []
    total = sum(c for _, c in group) or 1e-9
    for i in range(length):
        score: dict[str, float] = defaultdict(float)
        for p, c in group:
            score[p.text[i]] += c
        best = max(score, key=score.get)
        chars.append(best)
        agree.append(score[best] / total)
    result = parse("".join(chars))
    # Ticamība: vienprātība × vidējā OCR ticamība × apstiprinājums vairākos kadros.
    # Viens nolasījums nekad nesasniedz 0,6 slieksni – vajag vismaz 2 sakritīgus kadrus.
    support = min(1.0, (len(group) - 1) / 3.0)
    ocr_mean = sum(min(c, 1.0) for _, c in group) / len(group)
    conf = (sum(agree) / len(agree)) * ocr_mean * (0.55 + 0.45 * support) * (1.0 if result.valid else 0.5)
    return result, round(conf, 3)
