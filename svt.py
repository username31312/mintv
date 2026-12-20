"""Bygger en M3U-spellista från en baslista med strömkandidater.

För varje kanal i indatafilen provas kandidaterna uppifrån och ner, och den
första som svarar med en giltig spellista hamnar i utfilen. En kandidat kan
vara en vanlig adress eller "svt:<kanal-id>", som frågar SVT:s API efter
kanalens aktuella adress.

Kör:  python svt.py [indatafil] [utfil]
      (standard: kandidater.txt och svt-exempel.m3u i samma mapp)

Körs automatiskt av .github/workflows/svt.yml.
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = "https://api.svt.se/video/{}"
SVT_FORMATS = ["hls", "hls-cmaf-live", "dash"]  # i turordning
UA = {"User-Agent": "Mozilla/5.0"}
TIMEOUT = 20


def read_candidates(path):
    """Läser indatafilen. Returnerar [(namn, tablå-id, grupp, [kandidater])]."""
    channels = []
    # utf-8-sig tål filer sparade med BOM (t.ex. från Anteckningar).
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            parts = [p.strip() for p in line[1:-1].split("|")]
            name = parts[0]
            tvg_id = parts[1] if len(parts) > 1 else ""
            group = parts[2] if len(parts) > 2 else ""
            channels.append((name, tvg_id, group, []))
        elif channels:
            channels[-1][3].append(line)
        else:
            raise ValueError(f"Adress före första [kanal]: {line}")
    return channels


def read_previous(path):
    """Adresserna i förra utfilen, per kanalnamn, att falla tillbaka på."""
    prev, name = {}, None
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.startswith("#EXTINF"):
                name = line.rsplit(",", 1)[-1].strip()
            elif line and not line.startswith("#") and name:
                prev[name] = line.strip()
                name = None
    return prev


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read(200_000).decode("utf-8", "replace")


def resolve(candidate):
    """Gör om "svt:<id>" till en riktig adress via SVT:s API."""
    if not candidate.startswith("svt:"):
        return candidate
    data = json.loads(get(API.format(candidate[4:])))
    refs = {v.get("format"): v.get("url") for v in data.get("videoReferences", [])}
    for fmt in SVT_FORMATS:
        if refs.get(fmt):
            return refs[fmt]
    raise ValueError("SVT:s API gav ingen adress")


def probe(url):
    """'ok' om adressen ger en giltig spellista, 'geo' om den nekas (403),
    annars ett felmeddelande."""
    try:
        body = get(url).lstrip("\ufeff \r\n\t")
    except urllib.error.HTTPError as e:
        return "geo" if e.code == 403 else f"HTTP {e.code}"
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    if body.startswith("#EXTM3U") or "<MPD" in body[:2000]:
        return "ok"
    return "svarar inte med en spellista"


def pick(name, candidates, previous):
    """Väljer adress för en kanal. Returnerar (adress, förklaring)."""
    blocked = None
    for cand in candidates:
        try:
            url = resolve(cand)
        except Exception as e:
            print(f"  - {cand}: {e}")
            continue
        result = probe(url)
        print(f"  - {cand}: {result}")
        if result == "ok":
            return url, "fungerar"
        if result == "geo" and blocked is None:
            blocked = url
    # SVT spärrar strömmar utanför Sverige, och GitHubs servrar står i USA.
    # Då kan adressen inte provas därifrån, men den första som nekades med 403
    # finns och är troligen rätt.
    if blocked:
        return blocked, "nekad (403, troligen geospärr), används ändå"
    if name in previous:
        return previous[name], "ingen kandidat fungerade, behåller förra adressen"
    return None, "ingen kandidat fungerade, kanalen hoppas över"


def main(argv):
    infile = Path(argv[1]) if len(argv) > 1 else HERE / "kandidater.txt"
    outfile = Path(argv[2]) if len(argv) > 2 else HERE / "svt-exempel.m3u"
    channels = read_candidates(infile)
    previous = read_previous(outfile)

    lines, found = ["#EXTM3U"], 0
    for name, tvg_id, group, candidates in channels:
        print(f"{name}:")
        url, why = pick(name, candidates, previous)
        print(f"  => {why}{': ' + url if url else ''}")
        if not url:
            continue
        found += 1
        attrs = f' tvg-id="{tvg_id}"' if tvg_id else ""
        attrs += f' group-title="{group}"' if group else ""
        lines.append(f"#EXTINF:-1{attrs},{name}")
        lines.append(url)

    if found == 0:
        print("FEL: inga kanaler hittades. Utfilen lämnas orörd.", file=sys.stderr)
        return 1
    new = "\n".join(lines) + "\n"
    if outfile.exists() and outfile.read_text(encoding="utf-8") == new:
        print("Inga ändringar.")
    else:
        outfile.write_text(new, encoding="utf-8")
        print(f"Skrev {outfile.name} ({found} kanaler).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
