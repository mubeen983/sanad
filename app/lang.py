"""Lightweight language detection for English, Urdu (Nastaliq script) and Roman Urdu."""
from __future__ import annotations

import re

_ARABIC_SCRIPT = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
_LATIN = re.compile(r"[A-Za-z]")

# Common Roman Urdu words that are rare in English text.
ROMAN_URDU_WORDS = {
    "hai", "hain", "hy", "kya", "kia", "kyun", "kyon", "kiun", "ka", "ki", "ke", "mein", "mai", "mujhe", "mjhe",
    "nahi", "nahin", "nai", "aur", "ko", "se", "kaise", "kese", "kaisay", "kab", "kahan", "kahaan", "batao",
    "bataen", "bataein", "btao", "kar", "karo", "karna", "karein", "wala", "wali", "walay", "yeh", "ye", "woh",
    "wo", "hum", "aap", "ap", "tum", "liye", "liay", "kuch", "sab", "bhi", "tha", "thi", "thay", "hoga", "hogi",
    "chahiye", "chahye", "raha", "rahi", "rahe", "samjhao", "samjha", "matlab", "kitna", "kitne", "kitni",
    "konsa", "konsi", "kaun", "kon", "iska", "uska", "iski", "uski", "inka", "unka", "is", "us", "agar", "lekin",
    "magar", "phir", "pehle", "baad", "abhi", "zyada", "kam", "acha", "accha", "theek", "ghar", "kaam", "waqt",
    "saal", "din", "bara", "bari", "chota", "choti", "naam", "jawab", "sawal", "sawaal", "dastavez", "bataiye",
    "btaen", "hota", "hoti", "hotay", "jata", "jati", "diya", "gaya", "gayi", "sakta", "sakti", "sakte", "denge",
    "karne", "karte", "karta", "karti", "milta", "milti", "milega", "lagta", "pata", "kyunke", "kyunki", "isme",
    "usme", "ismein", "jab", "sirf", "bohat", "bahut", "zaroor", "zaroori", "ghante", "rupay", "mahine", "hafte",
    "baje", "qeemat", "tarah", "wajah", "mutabiq", "baray", "kitnay", "kaunsa", "kaunsi", "chahta",
    "chahti", "samjhaen", "samjhayen", "likho", "likhen", "dikhao", "batana", "batayen", "kehta", "kehti", "hoon",
    "kiya", "kiye", "kiyaa", "kya", "hua", "hui", "hue", "tak", "raha", "rahay", "gaye", "lekar", "darmiyan",
}
# Words that also occur often in English; they only count alongside unambiguous ones.
_AMBIGUOUS = {"is", "us", "main", "to", "ye", "wo", "din", "kam", "bhi", "ki", "ke", "ka", "se", "ko", "ne"}


def detect_language(text: str) -> str:
    """Return one of: 'Urdu', 'Roman Urdu', 'English', 'Other'."""
    if not text or not text.strip():
        return "English"
    arabic = len(_ARABIC_SCRIPT.findall(text))
    latin = len(_LATIN.findall(text))
    letters = arabic + latin
    if letters == 0:
        # Neither script: Chinese, Hindi, numbers only, etc.
        return "Other" if re.search(r"[^\W\d_]", text) else "English"
    if arabic / letters >= 0.3:
        return "Urdu"
    others = len(re.findall(r"[^\W\d_A-Za-z؀-ۿ]", text))
    if others > latin:
        return "Other"
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return "English"
    strong = [w for w in words if w in ROMAN_URDU_WORDS and w not in _AMBIGUOUS]
    weak = [w for w in words if w in _AMBIGUOUS]
    score = len(strong) + 0.5 * len(weak) * (1 if strong else 0)
    if len(strong) >= 2 or (strong and score / len(words) >= 0.25) or (len(words) <= 3 and strong):
        return "Roman Urdu"
    return "English"


def roman_urdu_hits(text: str) -> int:
    """Number of Roman Urdu marker words in the text (ambiguous words count only if a strong one is present)."""
    words = re.findall(r"[a-z]+", (text or "").lower())
    strong = sum(1 for w in words if w in ROMAN_URDU_WORDS and w not in _AMBIGUOUS)
    return strong + (sum(1 for w in words if w in _AMBIGUOUS) if strong else 0)


def answer_language_instruction(language: str) -> str:
    if language == "Urdu":
        return "Write the answer in Urdu, using Urdu (Nastaliq/Arabic) script."
    if language == "Roman Urdu":
        return (
            "Write the answer in Roman Urdu (Urdu written in Latin/English letters, like "
            "'Is document ke mutabiq...'). Do NOT use Urdu script and do NOT answer in plain English."
        )
    if language == "English":
        return "Write the answer in English."
    return f"Write the answer in {language}, the same language the user used."
