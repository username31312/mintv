"""Bygger minTV.m3u (spellista) och tabla-extra.xml (tablå) för TiviMate.

Källor (hämtas på nytt varje körning):
  - Pluto TV Sverige: kanaler + riktig tablå från i.mjh.nz
  - iptv-org: övriga lagliga gratiskanaler
  - iptv-epg.org: tablå för SVT, Kunskapskanalen, ATG m.fl.
Kör:  python bygg.py   (skriver filerna i samma mapp)
"""
import gzip, os, re, urllib.request, xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parent
PLUTO_EPG = "https://i.mjh.nz/PlutoTV/se.xml.gz"
SE_EPG = "https://iptv-epg.org/files/epg-se.xml"
# På GitHub sätts adressen till den egna tablån automatiskt från repots namn.
_REPO = os.environ.get("GITHUB_REPOSITORY", "ANVANDARNAMN/mintv")
EXTRA_EPG = f"https://raw.githubusercontent.com/{_REPO}/main/tabla-extra.xml"
IPTV_ORG = "https://iptv-org.github.io/iptv/countries/se.m3u"
UA = {"User-Agent": "Mozilla/5.0"}

REVIEW = "Att granska – misstänkt olicensierade"
ORDER = ["Svenska kanaler", "Nyheter", "Sport", "Film", "Serier & drama", "Humor",
         "Reality", "Dokumentär & livsstil", "Barn", "Musik", "Övrigt", REVIEW]

# Strömmar från de här värdarna är inte kanalernas egna och sannolikt olovligt vidaresända.
# De tas INTE bort, utan märks med ⚠ och läggs i gruppen REVIEW.
SUSPECT_HOSTS = ["cdn.omxx.net", "185.19.191.171"]
SUSPECT_REASON = ("⚠ Strömmen kommer inte från kanalens egen server utan från en okänd "
                  "vidaresändare ({host}). Troligen olicensierad.")

# Extra kanal som inte finns i iptv-org-listan (officiell SVT-ström).
# (namn, grupp, tablå-id, beskrivning för egen tablå eller None om riktig tablå finns, ström)
SVT = "https://svt-live-channel.akamaized.net/{}/master-fmp4.m3u8?defaultSubLang=1&format=hls"
FIXED = [
    ("SVT Barn / SVT24", "Svenska kanaler", "SVTB/SVT24.se", None, SVT.format("l5/se/svtb")),
]
# ALLA kanaler i iptv-org-listan tas med. Den här tabellen ger bara enklare namn,
# svensk grupp och tablå. iptv-org-namn (utan upplösning m.m.) -> (namn, grupp, tablå-id, beskrivning)
KEEP = {
    "SVT1 HD": ("SVT1", "Svenska kanaler", "SVT1.se", None),
    "SVT2 HD": ("SVT2", "Svenska kanaler", "SVT2.se", None),
    "Kunskapskanalen HD": ("Kunskapskanalen", "Svenska kanaler", "Kunskapskanalen.se", None),
    "SVT1": ("SVT1 – alternativ ström", "Svenska kanaler", "SVT1.se", None),
    "SVT2": ("SVT2 – alternativ ström", "Svenska kanaler", "SVT2.se", None),
    "Kanal 5": ("Kanal 5", "Svenska kanaler", "Kanal5.se", None),
    "Kanal 9": ("Kanal 9", "Svenska kanaler", "Kanal9.se", None),
    "V Sport Golf": ("V Sport Golf", "Sport", "VSportGolf.se", None),
    "V Sport Motor": ("V Sport Motor", "Sport", "VSportMotor.se", None),
    "V Sport Vinter": ("V Sport Vinter", "Sport", "VSportVinter.se", None),
    "NRK1": ("NRK1 – Norsk public service", "Övrigt", "minTV.nrk1",
             "Norska public service-kanalen NRK1: nyheter, underhållning och dokumentärer."),
    "NRK2": ("NRK2 – Norsk public service", "Övrigt", "minTV.nrk2",
             "NRK2: dokumentärer, samhälle och kultur. Officiell ström, fungerar bara i Norge."),
    "NRK3": ("NRK3 – Norsk public service", "Övrigt", "minTV.nrk3",
             "NRK3: serier och underhållning för unga vuxna. Officiell ström, fungerar bara i Norge."),
    "NRK Super": ("NRK Super – Norsk barnkanal", "Barn", "minTV.nrksuper",
                  "NRK:s barnkanal. Officiell ström, fungerar bara i Norge."),
    "Aryen TV": ("Aryen TV", "Övrigt", "minTV.aryen", "Utländsk kanal som inte sänder dygnet runt."),
    "Expressen TV": ("Expressen TV – Nyheter", "Nyheter", "minTV.expressen",
                     "Expressens nyhetskanal: nyheter, debatt och direktsändningar från Sverige och världen."),
    "Di TV": ("Di TV – Ekonomi & börs", "Nyheter", "minTV.ditv",
              "Dagens industris kanal: börsen, ekonomi, privatekonomi och näringsliv."),
    "ATG Live": ("ATG Live – Trav & galopp", "Sport", "ATGLive.se", None),
    "Horse & Country TV": ("Horse & Country – Hästar & ridsport", "Sport", "minTV.horse",
                           "Hoppning, dressyr, fälttävlan och livet på landet, dygnet runt."),
    "The Pet Collective Sweden": ("The Pet Collective – Djurklipp", "Dokumentär & livsstil", "minTV.petcollective",
                           "Gulliga och roliga klipp med hundar, katter och andra djur, dygnet runt."),
    "Himlen TV7": ("Himlen TV7 – Kristen kanal", "Övrigt", "minTV.himlen",
                   "Kristen tv-kanal på svenska: gudstjänster, samtal och musik."),
    "BTL TV": ("BTL TV – Kristen kanal (NL)", "Övrigt", "minTV.btl",
               "Kristen kanal från Nederländerna: predikningar och lovsång, mest på engelska."),
    "Miracle Channel": ("Miracle Channel – Kristen kanal (CA)", "Övrigt", "minTV.miracle",
                        "Kanadensisk kristen kanal: predikningar, talkshows och musik på engelska."),
    "Komala TV": ("Komala TV – Kultur", "Övrigt", "minTV.komala", "Kultur- och samhällsprogram."),
}

# Pluto-kategorier -> svensk grupp (första träff i ordning vinner vid lika antal)
CAT = {
    "Barn": ["Children", "Animated", "Kids", "Family", "Animation"],
    "Sport": ["Sports"],
    "Film": ["Movie", "Movies", "Action", "Thriller", "Horror", "Western", "Romance", "Adventure"],
    "Humor": ["Comedy", "Late Night Comedies", "Screwball", "Sitcom", "Sketch Comedy"],
    "Reality": ["Reality", "Competition Reality", "Dating", "Game Show"],
    "Dokumentär & livsstil": ["Documentary", "Human Interest", "Home & Lifestyle", "Science", "Nature",
                              "History", "Travel", "Cooking", "Food", "Auto", "Educational"],
    "Musik": ["Music"],
    "Nyheter": ["News"],
    "Serier & drama": ["Drama", "Crime", "Science fiction", "Mystery"],
}
CAT_TO_GROUP = {c: g for g, cs in CAT.items() for c in cs}


def get(url):
    data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read()
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def clean(name):
    return re.sub(r"\s*\((\d+[pi]|Sweden|Netherlands)\)|\s*\[[^\]]*\]", "", name).strip()


def pluto_channels():
    root = ET.fromstring(get(PLUTO_EPG))
    cats = {}
    for p in root.iter("programme"):
        c = cats.setdefault(p.get("channel"), Counter())
        for cat in p.iter("category"):
            if cat.text in CAT_TO_GROUP:
                c[CAT_TO_GROUP[cat.text]] += 1
    out = []
    for ch in root.iter("channel"):
        cid = ch.get("id")
        name = re.sub(r"^Pluto TV\s+", "", ch.findtext("display-name", cid))
        icon = ch.find("icon")
        c = cats.get(cid, Counter())
        group = max(c, key=lambda g: (c[g], -list(CAT).index(g))) if c else "Serier & drama"
        if re.search(r"News|CNN|Bloomberg|Euronews|Nyheter", name):
            group = "Nyheter"
        out.append((name, group, cid, None, f"https://jmp2.uk/plu-{cid}.m3u8",
                    icon.get("src") if icon is not None else ""))
    return out


def iptv_org_channels():
    """Alla kanaler i iptv-org-listan. Returnerar (övriga, pluto_per_id)."""
    lines = get(IPTV_ORG).decode("utf-8").splitlines()
    out, pluto = [], {}
    for i, l in enumerate(lines):
        if not l.startswith("#EXTINF"):
            continue
        name = clean(l.split(",", 1)[1])
        j = i + 1
        while lines[j].startswith("#"):
            j += 1
        url = lines[j]
        logo = (re.search(r'tvg-logo="([^"]*)"', l) or [None, ""])[1]
        tid = (re.search(r'tvg-id="([^"@]*)', l) or [None, ""])[1]
        group = (re.search(r'group-title="([^";]*)', l) or [None, ""])[1]
        pid = re.search(r"jmp2\.uk/plu-([0-9a-f]+)", url)
        if pid:  # Pluto-kanal: slås ihop med Pluto-listan nedan (samma kanal)
            pluto[pid.group(1)] = (re.sub(r"^Pluto TV\s+", "", name), GROUP_FALLBACK.get(group, "Serier & drama"),
                                   pid.group(1), None, url, logo)
            continue
        if name in KEEP:
            name2, group2, tid2, desc = KEEP[name]
        else:  # okänd/ny kanal: behåll som den är
            name2, group2, tid2, desc = name, GROUP_FALLBACK.get(group, "Övrigt"), tid or name, None
        host = next((h for h in SUSPECT_HOSTS if h in url), None)
        if host:
            reason = SUSPECT_REASON.format(host=host)
            name2, group2 = f"⚠ {name2}", REVIEW
            # Har kanalen riktig tablå syns varningen i namn och grupp i stället.
            desc = f"{desc} {reason}" if desc else None
        out.append((name2, group2, tid2, desc, url, logo))
    return out, pluto


GROUP_FALLBACK = {"Series": "Serier & drama", "Entertainment": "Reality", "Comedy": "Humor",
                  "Movies": "Film", "Kids": "Barn", "Sports": "Sport", "News": "Nyheter",
                  "Documentary": "Dokumentär & livsstil", "Cooking": "Dokumentär & livsstil",
                  "Auto": "Dokumentär & livsstil", "Animation": "Humor", "Classic": "Humor",
                  "Music": "Musik", "Religious": "Övrigt", "General": "Övrigt"}
SVT_ORDER = ["SVT1", "SVT2", "SVT Barn / SVT24", "Kunskapskanalen", "Kanal 5", "Kanal 9"]


def sort_key(c):
    name = c[0].lstrip("⚠ ")
    if c[1] == "Svenska kanaler":
        base = name.split(" – ")[0]
        return (0, SVT_ORDER.index(base) if base in SVT_ORDER else 99, name)
    return (ORDER.index(c[1]), 0, name.lower())


# Utvalda lagliga gratiskanaler ur iptv-orgs världslista (adressen hämtas på nytt varje natt).
WORLD = "https://iptv-org.github.io/iptv/index.m3u"
WORLD_PICK = {
    "ESPN8: The Ocho": ("ESPN8 The Ocho – Udda sporter", "Sport", "minTV.ocho",
                        "ESPN:s gratiskanal med udda och ovanliga sporter: allt från käpphästhoppning "
                        "och dodgeball till tävlingsätning. Officiell gratisström."),
    "Fox Sports News": ("Fox Sports News – Australiska sportnyheter", "Sport", "minTV.foxsportsnews",
                        "Australiska sportnyheter dygnet runt: AFL, NRL, cricket, fotboll och "
                        "motorsport. Officiell ström via Sky News Australia."),
}


def world_channels():
    lines = get(WORLD).decode("utf-8").splitlines()
    out, found = [], set()
    for i, l in enumerate(lines):
        if not l.startswith("#EXTINF"):
            continue
        name = clean(re.search(r",([^,\"]*)$", l).group(1))
        if name not in WORLD_PICK or name in found:
            continue
        j = i + 1
        while lines[j].startswith("#"):
            j += 1
        found.add(name)
        logo = (re.search(r'tvg-logo="([^"]*)"', l) or [None, ""])[1]
        out.append((*WORLD_PICK[name], lines[j], logo))
    return out


def main():
    others, org_pluto = iptv_org_channels()
    chans = [(*f, "") for f in FIXED] + others + world_channels()
    pl = pluto_channels()
    pl_ids = {p[2] for p in pl}
    # Pluto-kanaler från iptv-org som inte finns i Pluto-tablån läggs till ändå.
    pl += [p for pid, p in org_pluto.items() if pid not in pl_ids]
    have = {c[0].lstrip("⚠ ").split(" – ")[0].lower() for c in chans}
    chans += [p for p in pl if p[2] in org_pluto or p[0].lower() not in have]
    chans.sort(key=sort_key)

    epg_urls = ",".join([PLUTO_EPG, SE_EPG, EXTRA_EPG])
    m3u = [f'#EXTM3U url-tvg="{epg_urls}" x-tvg-url="{epg_urls}"']
    for name, group, tid, _desc, url, logo in chans:
        m3u.append(f'#EXTINF:-1 tvg-id="{tid}" tvg-name="{name}" tvg-logo="{logo}" '
                   f'group-title="{group}",{name}')
        m3u.append(url)
    (OUT / "minTV.m3u").write_text("\n".join(m3u) + "\n", encoding="utf-8")

    # Egen tablå för kanaler som saknar riktig tablå: ett block per dygn i 400 dagar.
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    x = ['<?xml version="1.0" encoding="UTF-8"?>', '<tv generator-info-name="minTV">']
    own = [c for c in chans if c[3]]
    for name, _g, tid, _d, _u, logo in own:
        x.append(f'  <channel id="{escape(tid)}"><display-name>{escape(name)}</display-name>'
                 + (f'<icon src="{escape(logo)}"/>' if logo else "") + "</channel>")
    fmt = "%Y%m%d%H%M%S +0000"
    for name, _g, tid, desc, _u, _l in own:
        title = escape(name.split(" – ")[0])
        for d in range(400):
            s = start + timedelta(days=d)
            x.append(f'  <programme channel="{escape(tid)}" start="{s.strftime(fmt)}" '
                     f'stop="{(s + timedelta(days=1)).strftime(fmt)}"><title lang="sv">{title}</title>'
                     f'<desc lang="sv">{escape(desc)}</desc></programme>')
    x.append("</tv>")
    (OUT / "tabla-extra.xml").write_text("\n".join(x) + "\n", encoding="utf-8")

    print(f"{len(chans)} kanaler:", dict(Counter(c[1] for c in chans)))


if __name__ == "__main__":
    main()
