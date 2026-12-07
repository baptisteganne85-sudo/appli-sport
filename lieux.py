"""
Lieux des evenements : stade / circuit, ville et pays (en francais).

lieu(site, ville, pays) -> {"site", "ville", "pays", "iso"} (champs vides retires)
  - pays accepte un nom anglais, un code a 3 lettres (CIO/FIS/World Aquatics),
    un code a 2 lettres, un etat americain ou une province canadienne ;
  - a defaut, le pays est deduit de la ville (VILLES).
lieu_depuis_titre(titre) : « Val d'Isère — Géant hommes » -> lieu de Val d'Isère.
"""

from __future__ import annotations

import re
import unicodedata

# (iso2, codes 3 lettres, nom anglais (+ variantes), nom francais)
_PAYS = [
    ("FR", "FRA", "France", "France"), ("DE", "GER DEU", "Germany", "Allemagne"),
    ("IT", "ITA", "Italy", "Italie"), ("ES", "ESP", "Spain", "Espagne"), ("PT", "POR PRT", "Portugal", "Portugal"),
    ("GB", "GBR", "United Kingdom|Great Britain|UK", "Royaume-Uni"), ("GB-ENG", "ENG", "England", "Angleterre"),
    ("GB-SCT", "SCO", "Scotland", "Écosse"), ("GB-WLS", "WAL", "Wales", "Pays de Galles"),
    ("GB-NIR", "NIR", "Northern Ireland", "Irlande du Nord"), ("IE", "IRL", "Ireland|Republic of Ireland", "Irlande"),
    ("BE", "BEL", "Belgium", "Belgique"), ("NL", "NED NLD", "Netherlands|Holland", "Pays-Bas"),
    ("LU", "LUX", "Luxembourg", "Luxembourg"), ("CH", "SUI CHE", "Switzerland", "Suisse"),
    ("AT", "AUT", "Austria", "Autriche"), ("MC", "MON MCO", "Monaco", "Monaco"), ("AD", "AND", "Andorra", "Andorre"),
    ("LI", "LIE", "Liechtenstein", "Liechtenstein"), ("NO", "NOR", "Norway", "Norvège"), ("SE", "SWE", "Sweden", "Suède"),
    ("FI", "FIN", "Finland", "Finlande"), ("DK", "DEN DNK", "Denmark", "Danemark"), ("IS", "ISL", "Iceland", "Islande"),
    ("PL", "POL", "Poland", "Pologne"), ("CZ", "CZE", "Czechia|Czech Republic", "Tchéquie"),
    ("SK", "SVK", "Slovakia", "Slovaquie"), ("SI", "SLO SVN", "Slovenia", "Slovénie"), ("HR", "CRO HRV", "Croatia", "Croatie"),
    ("HU", "HUN", "Hungary", "Hongrie"), ("RS", "SRB", "Serbia", "Serbie"), ("BA", "BIH", "Bosnia and Herzegovina", "Bosnie-Herzégovine"),
    ("ME", "MNE", "Montenegro", "Monténégro"), ("AL", "ALB", "Albania", "Albanie"), ("MK", "MKD", "North Macedonia", "Macédoine du Nord"),
    ("GR", "GRE GRC", "Greece", "Grèce"), ("BG", "BUL BGR", "Bulgaria", "Bulgarie"), ("RO", "ROU", "Romania", "Roumanie"),
    ("UA", "UKR", "Ukraine", "Ukraine"), ("MD", "MDA", "Moldova", "Moldavie"), ("BY", "BLR", "Belarus", "Biélorussie"),
    ("LT", "LTU", "Lithuania", "Lituanie"), ("LV", "LAT LVA", "Latvia", "Lettonie"), ("EE", "EST", "Estonia", "Estonie"),
    ("RU", "RUS", "Russia", "Russie"), ("TR", "TUR", "Turkey|Türkiye|Turkiye", "Turquie"), ("CY", "CYP", "Cyprus", "Chypre"),
    ("MT", "MLT", "Malta", "Malte"), ("IL", "ISR", "Israel", "Israël"), ("GE", "GEO", "Georgia", "Géorgie"),
    ("AM", "ARM", "Armenia", "Arménie"), ("AZ", "AZE", "Azerbaijan", "Azerbaïdjan"), ("KZ", "KAZ", "Kazakhstan", "Kazakhstan"),
    ("US", "USA", "United States|United States of America|USA", "États-Unis"), ("CA", "CAN", "Canada", "Canada"),
    ("MX", "MEX", "Mexico", "Mexique"), ("BR", "BRA", "Brazil", "Brésil"), ("AR", "ARG", "Argentina", "Argentine"),
    ("CL", "CHI CHL", "Chile", "Chili"), ("CO", "COL", "Colombia", "Colombie"), ("UY", "URU URY", "Uruguay", "Uruguay"),
    ("PE", "PER", "Peru", "Pérou"), ("VE", "VEN", "Venezuela", "Venezuela"), ("EC", "ECU", "Ecuador", "Équateur"),
    ("JP", "JPN", "Japan", "Japon"), ("CN", "CHN", "China|People's Republic of China", "Chine"),
    ("KR", "KOR", "South Korea|Korea|Korea Republic|Republic of Korea", "Corée du Sud"), ("TW", "TPE TWN", "Taiwan|Chinese Taipei", "Taïwan"),
    ("HK", "HKG", "Hong Kong", "Hong Kong"), ("SG", "SGP SIN", "Singapore", "Singapour"), ("TH", "THA", "Thailand", "Thaïlande"),
    ("MY", "MAS MYS", "Malaysia", "Malaisie"), ("ID", "INA IDN", "Indonesia", "Indonésie"), ("PH", "PHI PHL", "Philippines", "Philippines"),
    ("VN", "VIE VNM", "Vietnam|Viet Nam", "Viêt Nam"), ("IN", "IND", "India", "Inde"), ("AU", "AUS", "Australia", "Australie"),
    ("NZ", "NZL", "New Zealand", "Nouvelle-Zélande"), ("AE", "UAE ARE", "United Arab Emirates|UAE", "Émirats arabes unis"),
    ("QA", "QAT", "Qatar", "Qatar"), ("SA", "KSA SAU", "Saudi Arabia", "Arabie saoudite"), ("BH", "BRN BHR", "Bahrain", "Bahreïn"),
    ("KW", "KUW KWT", "Kuwait", "Koweït"), ("OM", "OMA OMN", "Oman", "Oman"), ("JO", "JOR", "Jordan", "Jordanie"),
    ("EG", "EGY", "Egypt", "Égypte"), ("MA", "MAR", "Morocco", "Maroc"), ("DZ", "ALG DZA", "Algeria", "Algérie"),
    ("TN", "TUN", "Tunisia", "Tunisie"), ("ZA", "RSA ZAF", "South Africa", "Afrique du Sud"), ("SN", "SEN", "Senegal", "Sénégal"),
    ("CI", "CIV", "Ivory Coast|Côte d'Ivoire|Cote d'Ivoire", "Côte d'Ivoire"), ("CM", "CMR", "Cameroon", "Cameroun"),
    ("NG", "NGR NGA", "Nigeria", "Nigeria"), ("KE", "KEN", "Kenya", "Kenya"), ("ET", "ETH", "Ethiopia", "Éthiopie"),
    ("NA", "NAM", "Namibia", "Namibie"), ("ZW", "ZIM ZWE", "Zimbabwe", "Zimbabwe"), ("FJ", "FIJ FJI", "Fiji", "Fidji"),
    ("WS", "SAM WSM", "Samoa", "Samoa"), ("TO", "TGA TON", "Tonga", "Tonga"), ("PR", "PUR PRI", "Puerto Rico", "Porto Rico"),
    ("CU", "CUB", "Cuba", "Cuba"), ("JM", "JAM", "Jamaica", "Jamaïque"), ("DO", "DOM", "Dominican Republic", "République dominicaine"),
    ("PY", "PAR PRY", "Paraguay", "Paraguay"), ("BO", "BOL", "Bolivia", "Bolivie"), ("CR", "CRC CRI", "Costa Rica", "Costa Rica"),
    ("FO", "FRO", "Faroe Islands", "Îles Féroé"), ("UZ", "UZB", "Uzbekistan", "Ouzbékistan"),
    ("TJ", "TJK", "Tajikistan", "Tadjikistan"), ("MN", "MGL MNG", "Mongolia", "Mongolie"),
]

ETATS_US = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR "
               "PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
PROVINCES_CA = {"ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL", "PE", "Ontario", "Quebec", "British Columbia", "Alberta",
                "Manitoba"}


_SPECIAUX = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "ß": "ss", "æ": "ae", "đ": "d"})


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").translate(_SPECIAUX)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


PAYS: dict[str, tuple[str, str]] = {}
for iso, codes, anglais, francais in _PAYS:
    for k in [iso, *codes.split(), *anglais.split("|"), francais]:
        PAYS.setdefault(_norm(k), (francais, iso))

# villes anglaises -> francais
VILLES_FR = {"Beijing": "Pékin", "London": "Londres", "Vienna": "Vienne", "Athens": "Athènes", "Seoul": "Séoul",
             "Mexico City": "Mexico", "Montreal": "Montréal", "Sao Paulo": "São Paulo", "Abu Dhabi": "Abou Dhabi",
             "Moscow": "Moscou", "Warsaw": "Varsovie", "Prague": "Prague", "Lisbon": "Lisbonne", "Copenhagen": "Copenhague",
             "Munich": "Munich", "Cologne": "Cologne", "Geneva": "Genève", "Turin": "Turin", "Florence": "Florence",
             "Naples": "Naples", "Venice": "Venise", "Seville": "Séville", "Brussels": "Bruxelles", "Antwerp": "Anvers",
             "Bruges": "Bruges", "Ghent": "Gand", "The Hague": "La Haye", "Belgrade": "Belgrade", "Bucharest": "Bucarest",
             "Saint Petersburg": "Saint-Pétersbourg", "Singapore": "Singapour", "Melbourne": "Melbourne", "Sydney": "Sydney",
             "Shanghai": "Shanghai", "Tokyo": "Tokyo", "Doha": "Doha", "Jeddah": "Djeddah", "Baku": "Bakou",
             "Barcelona": "Barcelone", "Piraeus": "Le Pirée", "Valencia": "Valence", "Kaunas": "Kaunas",
             "Tel Aviv": "Tel-Aviv", "Milan": "Milan", "Dubai": "Dubaï", "Zurich": "Zurich", "Basel": "Bâle",
             "Edinburgh": "Édimbourg", "Dublin": "Dublin", "Cardiff": "Cardiff", "Stockholm": "Stockholm",
             "Gothenburg": "Göteborg", "Wisla": "Wisła", "Zakopane": "Zakopane", "Trondheim": "Trondheim",
             "Lahti": "Lahti", "Ruka": "Ruka", "Davos": "Davos"}

# ville (normalisee) -> pays (cle de PAYS) : pour les titres saisis a la main et les sources sans pays
_VILLES = {
    "FR": "paris villeurbanne lyon marseille monaco nice toulouse bordeaux lille nantes rennes strasbourg montpellier lens "
          "le grand bornand annecy val d isere courchevel meribel chamonix megeve tignes val thorens les menuires "
          "font romeu premanon les rousses chamrousse lievin le mans magny cours le castellet montlhery brest "
          "la rochelle saint etienne reims clermont ferrand grenoble chambery albertville pau toulon",
    "IT": "milan milano rome roma turin torino bologna bologne naples venise venice florence anterselva antholz "
          "cortina d ampezzo val gardena val gardena groden alta badia livigno bormio madonna di campiglio sestriere "
          "kronplatz plan de corones val di fiemme predazzo tesero monza imola misano mugello",
    "AT": "vienne vienna kitzbuhel schladming soelden solden saalbach semmering lienz flachau hochfilzen innsbruck "
          "bischofshofen seefeld st anton zell am see spielberg obertauern",
    "CH": "davos wengen adelboden st moritz crans montana lenzerheide villars engelberg zurich bale geneve lausanne",
    "DE": "berlin munich munchen cologne koln hambourg hamburg francfort frankfurt dortmund oberhof ruhpolding "
          "garmisch partenkirchen oberstdorf willingen titisee neustadt klingenthal sachsenring nurburgring hockenheim",
    "NO": "oslo holmenkollen trondheim lillehammer beitostolen kvitfjell hafjell vikersund",
    "SE": "are ostersund falun stockholm goteborg",
    "FI": "ruka kuusamo lahti levi kontiolahti helsinki",
    "PL": "zakopane wisla varsovie warsaw szczyrk",
    "SI": "planica kranjska gora pokljuka maribor",
    "CZ": "nove mesto prague praha harrachov liberec",
    "SK": "jasna osrblie",
    "US": "beaver creek copper mountain killington palisades tahoe aspen park city lake placid soldier hollow salt lake city "
          "las vegas miami austin daytona indianapolis sebring",
    "CA": "lake louise mont tremblant canmore whistler montreal quebec",
    "ES": "barcelone barcelona madrid valence valencia vitoria malaga baqueira beret jerez aragon motorland seville",
    "GB": "londres london ally pally alexandra palace manchester liverpool birmingham glasgow silverstone wolverhampton "
          "blackpool minehead milton keynes leicester",
    "NL": "amsterdam rotterdam zandvoort assen eindhoven",
    "BE": "bruxelles brussels anvers spa francorchamps",
    "GR": "athenes athens le piree piraeus",
    "TR": "istanbul",
    "RS": "belgrade",
    "LT": "kaunas vilnius",
    "IL": "tel aviv",
    "AE": "abou dhabi abu dhabi dubai",
    "QA": "doha lusail",
    "SA": "djeddah jeddah riyad riyadh",
    "BH": "sakhir bahrein",
    "CN": "pekin beijing shanghai chongqing chengdu zhangjiakou yanqing wuhan",
    "JP": "tokyo suzuka sapporo motegi",
    "KR": "seoul pyeongchang",
    "AU": "melbourne sydney phillip island",
    "BR": "sao paulo interlagos rio de janeiro",
    "MX": "mexico",
    "MC": "monaco",
    "AZ": "bakou baku",
    "SG": "singapour singapore",
    "HU": "budapest hungaroring",
    "PT": "portimao lisbonne lisbon estoril porto",
    "AD": "soldeu grandvalira",
    "KZ": "astana almaty",
    "IE": "adare manor dublin",
    "MA": "rabat",
    "KE": "nairobi",
}
_PLUS = {"FR": "dunkerque sarrebourg le havre lievin metz rouen le puy la roche sur yon amiens bastia fleury roubaix",
         "AT": "gosau", "US": "sun valley eugene austin", "NO": "drammen", "CH": "engadine lausanne",
         "IT": "toblach dobbiaco imola rome san remo", "SE": "ulricehamn", "FI": "tampere", "JP": "fuji",
         "CN": "xiamen guangxi", "PL": "silesie chorzow", "MC": "monte carlo", "ES": "canaries san sebastian",
         "BG": "sofia", "GR": "acropole", "BE": "liege flandres flandre gand wevelgem brugge wallonne omloop e3", "NL": "amstel"}
_PLUS3 = {"UZ": "tachkent", "GE": "tbilissi", "TJ": "douchanbe", "GB": "edimbourg telford brands hatch sheffield york",
          "CN": "sanya"}
for iso, liste in _PLUS3.items():
    _PLUS[iso] = _PLUS.get(iso, "") + " " + liste
_PLUS2 = {"US": "boston new york", "DE": "karlsruhe", "CZ": "ostrava", "PL": "torun", "ES": "catalogne pays basque",
          "IT": "lombardie strade bianche tirreno", "CH": "romandie", "AU": "down under cadel evans",
          "FR": "bretagne auvergne", "DK": "copenhagen copenhague"}
for iso, liste in _PLUS2.items():
    _PLUS[iso] = _PLUS.get(iso, "") + " " + liste
for iso, liste in _PLUS.items():
    _VILLES[iso] = _VILLES.get(iso, "") + " " + liste
VILLES: dict[str, str] = {}
_COMPOSES = ["le grand bornand", "val d isere", "val thorens", "les menuires", "font romeu", "les rousses", "le mans",
             "magny cours", "le castellet", "la rochelle", "saint etienne", "clermont ferrand", "cortina d ampezzo",
             "val gardena", "alta badia", "madonna di campiglio", "plan de corones", "val di fiemme", "zell am see",
             "st anton", "crans montana", "st moritz", "garmisch partenkirchen", "titisee neustadt", "nove mesto",
             "kranjska gora", "beaver creek", "copper mountain", "park city", "lake placid", "soldier hollow",
             "salt lake city", "las vegas", "lake louise", "mont tremblant", "baqueira beret", "ally pally",
             "alexandra palace", "milton keynes", "spa francorchamps", "le piree", "tel aviv", "abou dhabi", "abu dhabi",
             "phillip island", "sao paulo", "rio de janeiro", "milano cortina", "le havre", "le puy",
             "la roche sur yon", "sun valley", "san remo", "monte carlo", "san sebastian", "adare manor",
             "new york", "pays basque", "strade bianche", "down under", "cadel evans", "brands hatch"]
for iso, liste in _VILLES.items():
    reste = " " + liste + " "
    for c in _COMPOSES:
        if f" {c} " in reste:
            VILLES[c] = iso
            reste = reste.replace(f" {c} ", " ")
    for v in reste.split():
        VILLES[v] = iso
VILLES.update({"munchen": "DE", "koln": "DE"})

# lieux connus par leur surnom
SITES = {"ally pally": ("Alexandra Palace", "Londres", "GB"), "alexandra palace": ("Alexandra Palace", "Londres", "GB"),
         "adare manor": ("Adare Manor", "Adare", "IE"),
         "24 heures du mans": ("Circuit des 24 Heures", "Le Mans", "FR")}
# clubs dont le nom n'est pas une ville (matchs saisis a la main : lieu = ville du club qui recoit)
CLUBS = {"paris saint germain": "Paris", "psg": "Paris"}


def pays_de(texte: str) -> tuple[str, str] | None:
    t = (texte or "").strip()
    if not t:
        return None
    return PAYS.get(_norm(t))


def lieu(site: str = "", ville: str = "", pays: str = "") -> dict:
    site, ville = (site or "").strip(), (ville or "").strip()
    ville = VILLES_FR.get(ville, ville)
    site = re.sub(r"\s*\((?:[^()]*)\)\s*$", "", site)          # « Toyota Center (Houston) »
    p = pays_de(pays)
    if not p and ville:
        iso = VILLES.get(_norm(ville))
        p = _pays_iso(iso) if iso else None
    if site and ville and _norm(site) == _norm(ville):
        site = ""
    d = {"site": site.title() if site.isupper() else site, "ville": ville, "pays": p[0] if p else "", "iso": p[1] if p else ""}
    return {k: v for k, v in d.items() if v}


def _pays_iso(iso: str):
    return next((v for v in PAYS.values() if v[1] == iso), None)


def lieu_depuis_titre(titre: str, sport: str = "") -> dict:
    """« Val d'Isère — Géant hommes » -> lieu ; {} si rien de connu."""
    titre = titre or ""
    debut = titre.split(" — ")[0].strip()
    n = _norm(debut)
    if n in SITES:
        s_, v, iso = SITES[n]
        return lieu(s_, v, iso)
    if " – " in debut:                       # match « Domicile – Visiteur » : ville du club qui recoit
        dom = _norm(debut.split(" – ")[0])
        if dom in CLUBS:
            return lieu("", CLUBS[dom], "FR")
        if dom in VILLES:
            return lieu("", debut.split(" – ")[0].strip(), VILLES[dom])
        if sport == "rugby" and dom in PAYS:   # Six Nations : l'equipe qui recoit joue a domicile
            return {"pays": PAYS[dom][0], "iso": PAYS[dom][1]}
        return {}
    if " — " in titre:
        if n in VILLES:
            return lieu("", debut, VILLES[n])
        for k, iso in VILLES.items():
            if n.startswith(k + " "):
                return lieu("", debut, iso)
        apres = titre.split(" — ")[1].strip()        # « Meeting en salle — Belgrade »
        na = _norm(apres)
        for k, iso in VILLES.items():
            if na == k or na.startswith(k + " "):
                ville = re.sub(r"\s*\(.*\)$", "", apres)
                return lieu("", ville, iso)
    # « Meeting de Bruxelles », « Rallye d'Estonie », « Tour de France » : pays seulement
    mots = n.split()
    for taille in (4, 3, 2, 1):
        for i in range(len(mots) - taille + 1):
            g = " ".join(mots[i:i + taille])
            if g in VILLES and len(g) > 3:
                p = _pays_iso(VILLES[g])
                if p:
                    return {"pays": p[0], "iso": p[1]}
            if g in PAYS and len(g) > 3 and g not in ("tour", "grand"):
                return {"pays": PAYS[g][0], "iso": PAYS[g][1]}
    return {}


def lieu_espn(comp: dict) -> dict:
    v = (comp or {}).get("venue") or {}
    a = v.get("address") or {}
    etat = a.get("state") or ""
    pays = a.get("country") or ("United States" if etat in ETATS_US else "Canada" if etat in PROVINCES_CA else etat)
    return lieu(v.get("fullName") or "", a.get("city") or "", pays)
