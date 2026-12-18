"""Name normalisation: the step that decides most of a screener's accuracy.

Every list name and every query goes through the same pipeline:
  1. upper-case, strip accents, drop punctuation
  2. fold common transliteration variants of given names to one spelling
  3. apply a few character-level transliteration rules
  4. for companies only, remove legal-form words (LTD, LLC, GMBH ...)
"""
import re
import unicodedata

from rapidfuzz.distance import DamerauLevenshtein

# Legal forms written as several words. Longest first so "OPEN JOINT STOCK
# COMPANY" is removed before "JOINT STOCK COMPANY".
LEGAL_PHRASES = sorted([
    "LIMITED LIABILITY COMPANY", "LIMITED LIABILITY PARTNERSHIP",
    "OPEN JOINT STOCK COMPANY", "CLOSED JOINT STOCK COMPANY",
    "PUBLIC JOINT STOCK COMPANY", "PRIVATE JOINT STOCK COMPANY",
    "JOINT STOCK COMPANY", "PRIVATE LIMITED", "FREE ZONE COMPANY",
    "FREE ZONE ESTABLISHMENT", "SOCIEDAD ANONIMA", "SOCIETE ANONYME",
    "AKTSIONERNOE OBSHCHESTVO", "OBSHCHESTVO S OGRANICHENNOI OTVETSTVENNOSTYU",
    "SENDIRIAN BERHAD", "LIMITED COMPANY", "SOLE CO", "LIMITED LIABILITY CO",
    "LIMITED LIABILITY",
], key=len, reverse=True)

LEGAL_TOKENS = {
    "LTD", "LIMITED", "LLC", "LLP", "LP", "INC", "INCORPORATED", "CORP",
    "CORPORATION", "CO", "COMPANY", "GMBH", "AG", "KG", "SA", "SAS", "SARL",
    "SRL", "SL", "SPA", "BV", "NV", "PLC", "PTE", "PVT", "PTY", "OOO", "OAO",
    "ZAO", "PAO", "AO", "JSC", "PJSC", "OJSC", "CJSC", "FZE", "FZCO", "FZC",
    "DMCC", "EOOD", "OOD", "SDN", "BHD", "TOO", "LDA", "SAC", "DOO", "STI",
    "EST", "ESTABLISHMENT",
}

# Common given names with many romanisations, folded to one spelling.
_VARIANT_GROUPS = {
    "MUHAMMAD": ["MOHAMMED", "MOHAMED", "MOHAMMAD", "MUHAMMED", "MUHAMAD",
                 "MOHAMAD", "MOHD", "MUHAMED", "MOHAMMADI"],
    "AHMAD": ["AHMED", "AHMET"],
    "HUSAYN": ["HUSSEIN", "HUSSAIN", "HOSSEIN", "HUSEIN", "HOSEIN", "HUSSAYN"],
    "HASAN": ["HASSAN"],
    "ABD": ["ABDUL", "ABDEL", "ABDOUL"],
    "AL": ["EL", "UL"],
    "USAMA": ["OSAMA", "OUSSAMA"],
    "UMAR": ["OMAR", "OMER"],
    "YUSUF": ["YOUSEF", "YUSEF", "YOUSSEF", "YOUSUF", "YOUSIF", "YUSSUF"],
    "IBRAHIM": ["EBRAHIM", "IBRAHEEM"],
    "KHALID": ["KHALED"],
    "SAID": ["SAEED", "SAEID", "SAYED"],
    "ALEKSANDR": ["ALEXANDER", "ALEXANDR", "ALEKSANDER", "OLEKSANDR", "ALIAKSANDR"],
    "ALEKSEY": ["ALEXEI", "ALEKSEI", "ALEXEY", "OLEKSII", "ALEXSEY"],
    "SERGEY": ["SERGEI", "SERHII", "SERGUEI", "SIARHEI"],
    "DMITRY": ["DMITRI", "DMITRIY", "DIMITRI", "DMYTRO", "DZMITRY"],
    "ANDREY": ["ANDREI", "ANDRIY", "ANDRII"],
    "YURI": ["YURIY", "IURII", "YURY", "YURII"],
    "VLADIMIR": ["VOLODYMYR", "ULADZIMIR"],
    "YEVGENY": ["EVGENY", "EVGENII", "YEVGENIY", "EVGENIY", "EUGENE"],
}
VARIANTS = {v: canon for canon, vs in _VARIANT_GROUPS.items() for v in vs}

_PUNCT = re.compile(r"[^A-Z0-9 ]+")
_SPACES = re.compile(r"\s+")
_DOUBLE = re.compile(r"([A-Z])\1+")


def basic_clean(name: str) -> str:
    """Upper-case, strip accents, turn punctuation into spaces."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).upper()
    text = text.replace("&", " AND ").replace("'", "").replace("`", "")
    text = _PUNCT.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def _fold_token(tok: str) -> str:
    tok = VARIANTS.get(tok, tok)
    if tok.isdigit() or len(tok) < 3:
        return tok
    tok = tok.replace("Y", "I").replace("OU", "U").replace("PH", "F")
    return _DOUBLE.sub(r"\1", tok)           # ABDULLAH -> ABDULAH, II -> I


# Long legal-form words are still recognised with one typo ("CMOPANY",
# "LIMITPD"); otherwise a single slip in the suffix hides the whole match.
FUZZY_LEGAL_WORDS = ["LIMITED", "LIABILITY", "COMPANY", "CORPORATION", "INCORPORATED",
                     "PARTNERSHIP", "JOINT", "STOCK"]


def _repair_legal_word(tok: str) -> str:
    if len(tok) < 5:
        return tok
    for word in FUZZY_LEGAL_WORDS:
        if abs(len(tok) - len(word)) <= 1 and DamerauLevenshtein.distance(tok, word, score_cutoff=1) <= 1:
            return word
    return tok


def strip_legal(text: str) -> str:
    """Remove legal-form words, but never leave an empty name."""
    out = " " + " ".join(_repair_legal_word(t) for t in text.split()) + " "
    for phrase in LEGAL_PHRASES:
        out = out.replace(f" {phrase} ", " ")
    toks = [t for t in out.split() if t not in LEGAL_TOKENS]
    return " ".join(toks) if toks else text


def normalize(name: str, is_entity: bool) -> str:
    """Full pipeline. `is_entity` switches legal-suffix removal on."""
    text = basic_clean(name)
    if is_entity:
        text = strip_legal(text)
    return " ".join(_fold_token(t) for t in text.split())
