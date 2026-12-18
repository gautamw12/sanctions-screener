"""Loaders for public sanctions lists. Each returns a list of ListName rows:
one row per (entity, name), so an entity with five aliases yields six rows."""
import csv
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ListName:
    source: str        # OFAC-SDN / UN
    uid: str           # list's own entity id, prefixed with the source
    name: str          # this name as published
    primary: str       # the entity's primary name
    kind: str          # primary / aka / fka / nka
    etype: str         # individual / entity / vessel / aircraft
    program: str


def _clean(v: str) -> str:
    v = (v or "").strip()
    return "" if v == "-0-" else v


def load_ofac(folder: Path, include_vessels: bool = False) -> list[ListName]:
    """Read sdn.csv (one row per entity) and alt.csv (aliases)."""
    out, meta = [], {}
    with open(folder / "sdn.csv", encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.reader(fh):
            if len(row) < 4:
                continue                      # trailing end-of-file marker
            num, name, etype, program = (_clean(c) for c in row[:4])
            program = program.replace("] [", "; ")   # OFAC joins several programmes this way
            etype = etype or "entity"         # OFAC leaves the type blank for organisations
            if etype in ("vessel", "aircraft") and not include_vessels:
                continue
            uid = f"OFAC-{num}"
            meta[num] = (name, etype, program)
            out.append(ListName("OFAC-SDN", uid, name, name, "primary", etype, program))
    with open(folder / "alt.csv", encoding="utf-8", errors="replace", newline="") as fh:
        for row in csv.reader(fh):
            if len(row) < 4 or row[0].strip() not in meta:
                continue
            primary, etype, program = meta[row[0].strip()]
            out.append(ListName("OFAC-SDN", f"OFAC-{row[0].strip()}", _clean(row[3]),
                                primary, _clean(row[2]) or "aka", etype, program))
    return [n for n in out if n.name]


def load_un(xml_path: Path) -> list[ListName]:
    """Read the UN Security Council consolidated list (XML)."""
    out = []
    root = ET.parse(xml_path).getroot()
    for tag, etype in (("INDIVIDUAL", "individual"), ("ENTITY", "entity")):
        for node in root.iter(tag):
            parts = [node.findtext(f"{p}_NAME") for p in ("FIRST", "SECOND", "THIRD", "FOURTH")]
            primary = " ".join(p.strip() for p in parts if p and p.strip())
            if not primary:
                continue
            uid = f"UN-{node.findtext('DATAID', '').strip()}"
            program = (node.findtext("UN_LIST_TYPE") or "").strip()
            out.append(ListName("UN", uid, primary, primary, "primary", etype, program))
            for alias in node.iter(f"{tag}_ALIAS"):
                name = (alias.findtext("ALIAS_NAME") or "").strip()
                if name:
                    out.append(ListName("UN", uid, name, primary, "aka", etype, program))
    return out


def load_lists(data_dir: Path, with_un: bool = False, include_vessels: bool = False) -> list[ListName]:
    names = load_ofac(Path(data_dir) / "ofac", include_vessels)
    un_file = Path(data_dir) / "un" / "consolidated.xml"
    if with_un and un_file.exists():
        names += load_un(un_file)
    return names
