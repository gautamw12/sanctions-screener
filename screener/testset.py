"""Build a labelled test set of ~500 names from the real SDN list.

250 "match" rows: real SDN names damaged in nine controlled ways.
250 "clean" rows: invented people and companies, well-known real companies,
and deliberately awkward near-misses (same surname, different person).
Every row records how it was made, so recall can be reported per damage type.
"""
import csv
import random
import string
from pathlib import Path

from .load import ListName
from .normalize import basic_clean, normalize, LEGAL_TOKENS

POSITIVE_PLAN = [("typo_1", 40), ("typo_2", 30), ("word_order", 30), ("suffix_variant", 30),
                 ("alias_exact", 25), ("alias_typo", 25), ("transliteration", 35),
                 ("missing_middle", 20), ("spacing_punct", 15)]
NEGATIVE_PLAN = [("clean_person", 90), ("clean_company", 60),
                 ("same_surname_other_person", 60), ("shared_word_other_company", 40)]

# Transliteration swaps used to damage names. Deliberately wider than the
# normaliser's own rules, so the matcher is not marking its own homework.
TRANSLIT_SWAPS = [("MUHAMMAD", "MOHAMED"), ("AHMAD", "AHMED"), ("HUSAYN", "HUSSEIN"),
                  ("ALEKSANDR", "ALEXANDER"), ("SERGEY", "SERGEI"), ("YURI", "IOURI"),
                  ("KH", "H"), ("OU", "U"), ("EI", "EY"), ("PH", "F"), ("Q", "K"),
                  ("DZH", "J"), ("TS", "TZ"), ("KS", "X"), ("W", "V"), ("EE", "I"),
                  ("IA", "YA"), ("IU", "YU"), ("SCH", "SH"), ("OV", "OFF"), ("EV", "EFF"),
                  ("SKIY", "SKY"), ("AYA", "AIA"), ("ZH", "J"), ("CH", "TCH"), ("Y", "I"),
                  ("AL-", "EL-"), ("ABD AL", "ABDUL"), ("U", "OU"), ("C", "K")]
SUFFIX_SWAPS = {"LTD": "LIMITED", "LIMITED": "LTD", "CO": "COMPANY", "COMPANY": "CO",
                "LLC": "LIMITED LIABILITY COMPANY", "OOO": "LLC", "CORP": "CORPORATION",
                "CORPORATION": "CORP", "INC": "INCORPORATED", "JSC": "JOINT STOCK COMPANY",
                "OAO": "OJSC", "ZAO": "CJSC", "PJSC": "PUBLIC JOINT STOCK COMPANY"}

FIRST = ("James Mary Robert Linda Carlos Maria Jose Ana Wei Li Yuki Hiroshi Priya Rahul Anjali "
         "Vikram Chinedu Ngozi Kwame Amara Hans Greta Pierre Camille Luca Giulia Ahmed Fatima "
         "Omar Layla Sergey Olga Dmitri Natalia Mehmet Ayse Daniel Sarah Thomas Emily Kenji "
         "Sofia Mateo Lucia Arjun Deepa Tunde Zainab Erik Ingrid Pavel Irina").split()
LAST = ("Smith Johnson Williams Brown Garcia Martinez Rodriguez Lopez Wang Zhang Chen Tanaka "
        "Suzuki Sharma Patel Gupta Reddy Okafor Adeyemi Mensah Schmidt Mueller Dubois Laurent "
        "Rossi Bianchi Hassan Khan Rahman Kuznetsov Popov Novak Yilmaz Demir Cohen Nielsen "
        "Andersson OBrien Murphy Taylor Wilson Fernandez Silva Santos Nakamura Kim Park Nguyen "
        "Tran Kowalski").split()
OTHER_GIVEN = ("Pyotr Nikolaevich Boris Anatolyevich Tariq Mahmoud Javier Enrique Rashid Karim "
               "Viktor Leonidovich Farid Nasser Ricardo Alberto Timur Ruslanovich Samir Walid "
               "Gennady Fyodorovich Hamid Reza").split()
CO_A = ("Northfield Blue Harbor Summit Evergreen Redwood Silverline Brightwater Oakridge Crestview "
        "Lakeshore Ironbridge Maple Pinnacle Westbrook Clearwater Stonegate Highland Riverside "
        "Suncrest Kingsway").split()
CO_B = ("Logistics Trading Foods Textiles Software Consulting Pharma Packaging Energy Analytics "
        "Hospitality Robotics Dairy Furniture Insurance Media Plastics Travel Architects "
        "Engineering").split()
CO_SUFFIX = ["Ltd", "LLC", "Inc", "GmbH", "Pvt Ltd", "PLC", "S.A.", "Corp", "Co., Ltd.", "B.V."]
REAL_COMPANIES = ["Siemens AG", "Toyota Motor Corporation", "Unilever PLC", "Nestle S.A.",
                  "Microsoft Corporation", "Walmart Inc", "Tata Consultancy Services Ltd",
                  "Infosys Limited", "Samsung Electronics Co., Ltd.", "Sony Group Corporation",
                  "Volkswagen AG", "HSBC Holdings PLC", "Barclays PLC", "JPMorgan Chase & Co",
                  "Mastercard Incorporated", "Visa Inc", "American Express Company",
                  "PepsiCo Inc", "Procter & Gamble Co", "Johnson & Johnson", "Pfizer Inc",
                  "Novartis AG", "Oracle Corporation", "SAP SE", "Accenture PLC",
                  "Reliance Industries Limited", "Wipro Limited", "Airbus SE",
                  "The Boeing Company", "FedEx Corporation"]
GENERIC = {"GROUP", "TRADING", "INTERNATIONAL", "GENERAL", "COMPANY", "BANK", "SHIPPING", "THE",
           "LIMITED", "LIABILITY", "JOINT", "STOCK", "OPEN", "CLOSED", "PUBLIC", "STATE", "FOUNDATION"}


def _typo(name: str, edits: int, rng: random.Random) -> str:
    chars = list(name)
    for _ in range(edits):
        pos = [i for i, ch in enumerate(chars) if ch.isalpha()]
        i = rng.choice(pos[1:] or pos)          # leave the first letter alone
        op = rng.choice(["sub", "del", "ins", "swap"])
        if op == "sub":
            chars[i] = rng.choice([c for c in string.ascii_uppercase if c != chars[i].upper()])
        elif op == "del":
            del chars[i]
        elif op == "ins":
            chars.insert(i, rng.choice(string.ascii_uppercase))
        elif i + 1 < len(chars) and chars[i + 1].isalpha():
            chars[i], chars[i + 1] = chars[i + 1], chars[i]
        else:
            del chars[i]
    return "".join(chars)


def _natural_order(name: str) -> str:
    """'IVANOV, Vladimir Valeryevich' -> 'Vladimir Valeryevich Ivanov'."""
    last, _, given = name.partition(",")
    return f"{given.strip()} {last.strip().title()}".strip()


def _perturb(kind: str, n: ListName, rng: random.Random) -> str | None:
    name, ind = n.name, n.etype == "individual"
    if kind in ("typo_1", "alias_typo"):
        return _typo(name, 1, rng)
    if kind == "typo_2":
        return _typo(name, 2, rng)
    if kind == "alias_exact":
        return name.title()
    if kind == "word_order":
        if ind:
            return _natural_order(name) if "," in name else None
        toks = name.split()
        return " ".join(toks[1:] + toks[:1]) if len(toks) >= 3 else None
    if kind == "suffix_variant":
        if ind:
            return None
        toks = basic_clean(name).split()
        hits = [i for i, t in enumerate(toks) if t in SUFFIX_SWAPS]
        if hits:
            toks[hits[-1]] = SUFFIX_SWAPS[toks[hits[-1]]]
            return " ".join(toks)
        if toks[-1] in LEGAL_TOKENS:
            return " ".join(toks[:-1])                       # suffix dropped
        return f"{name} {rng.choice(['LLC', 'LTD', 'GMBH', 'INC', 'CO LTD'])}"
    if kind == "transliteration":
        up, done = name.upper(), 0
        for a, b in rng.sample(TRANSLIT_SWAPS, len(TRANSLIT_SWAPS)):
            if a in up and done < 2:
                up, done = up.replace(a, b, 1), done + 1
        return up if done else None
    if kind == "missing_middle":
        last, _, given = name.partition(",")
        g = given.split()
        return f"{last}, {g[0]}" if ind and len(g) >= 2 else None
    if kind == "spacing_punct":
        out = name.replace("-", "").replace("'", "").replace(",", "").replace(".", "")
        toks = out.split()
        if len(toks) >= 2:
            i = rng.randrange(len(toks) - 1)
            toks[i:i + 2] = [toks[i] + toks[i + 1]]          # two words run together
        out = "  ".join(toks).lower()
        return out if out != name.lower() else None
    return None


def build(names: list[ListName], seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    ofac = [n for n in names if n.source == "OFAC-SDN" and n.etype in ("individual", "entity")]
    usable = lambda n: len(n.name.split()) >= 2 and len(basic_clean(n.name).replace(" ", "")) >= 8
    primaries = [n for n in ofac if n.kind == "primary" and usable(n)]
    aliases = [n for n in ofac if n.kind == "aka" and usable(n)]
    # anything identical to a listed name after normalisation cannot be called "clean"
    listed = {" ".join(sorted(normalize(n.name, e).split())) for n in ofac for e in (True, False)}
    rows, used = [], set()

    def add(query, qtype, label, uid, source, kind):
        rows.append(dict(test_id=f"T{len(rows) + 1:04d}", query_name=query, query_type=qtype,
                         label=label, expected_uid=uid, source_name=source, perturbation=kind))

    for kind, count in POSITIVE_PLAN:
        pool, made = (aliases if kind.startswith("alias") else primaries), 0
        while made < count:
            n = rng.choice(pool)
            q = _perturb(kind, n, rng)
            if n.uid in used or not q or (kind != "alias_exact" and q.upper() == n.name.upper()):
                continue
            used.add(n.uid)
            add(q, n.etype, "match", n.uid, n.name, kind)
            made += 1

    individuals = [n for n in primaries if n.etype == "individual" and "," in n.name]
    entities = [n for n in primaries if n.etype == "entity"]
    seen = set()
    for kind, count in NEGATIVE_PLAN:
        made = 0
        while made < count:
            if kind == "clean_person":
                q, qtype, src = f"{rng.choice(FIRST)} {rng.choice(LAST)}", "individual", ""
            elif kind == "clean_company":
                if made < len(REAL_COMPANIES):
                    q = REAL_COMPANIES[made]
                else:
                    q = f"{rng.choice(CO_A)} {rng.choice(CO_B)} {rng.choice(CO_SUFFIX)}"
                qtype, src = "entity", ""
            elif kind == "same_surname_other_person":
                n = rng.choice(individuals)
                surname = n.name.split(",")[0].title()
                q = f"{rng.choice(OTHER_GIVEN)} {rng.choice(OTHER_GIVEN)} {surname}"
                qtype, src = "individual", n.name
            else:
                n = rng.choice(entities)
                words = [t for t in basic_clean(n.name).split()
                         if len(t) >= 5 and t not in GENERIC and t not in LEGAL_TOKENS]
                if not words:
                    continue
                q = f"{words[0].title()} {rng.choice(CO_B)} {rng.choice(CO_B)} {rng.choice(CO_SUFFIX)}"
                qtype, src = "entity", n.name
            key = " ".join(sorted(normalize(q, qtype == "entity").split()))
            if key in listed or key in seen:
                continue
            seen.add(key)
            add(q, qtype, "clean", "", src, kind)
            made += 1
    return rows


def save(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))
