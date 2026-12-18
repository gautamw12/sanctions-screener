"""Download the public lists. Run:  python -m screener download"""
import urllib.request
from pathlib import Path

SOURCES = {
    "ofac/sdn.csv": "https://www.treasury.gov/ofac/downloads/sdn.csv",
    "ofac/alt.csv": "https://www.treasury.gov/ofac/downloads/alt.csv",
    "un/consolidated.xml": "https://scsanctions.un.org/resources/xml/en/consolidated.xml",
}


def download(data_dir: Path) -> None:
    for rel, url in SOURCES.items():
        target = Path(data_dir) / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "sanctions-screener/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(target, "wb") as fh:
            fh.write(resp.read())
        print(f"saved {target} ({target.stat().st_size:,} bytes)")
