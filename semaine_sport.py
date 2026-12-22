#!/usr/bin/env python3
"""
Appli sport - le robot qui prepare le programme.

Recupere les evenements des prochains jours pour tous les sports suivis,
leur associe le diffuseur TV en France et ecrit evenements.json.

Le robot recupere LARGE (tous les matchs de Ligue 1, Ligue 2, LdC...) :
le filtrage par clubs / joueurs est fait ensuite par la page (affichage)
et par notifier.py (notifications), a partir de preferences.json.

    python semaine_sport.py                  -> donnees reelles
    python semaine_sport.py --cache DOSSIER  -> lit les reponses dans DOSSIER (tests)

Uniquement la bibliotheque standard de Python (3.9+).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from lieux import lieu, lieu_depuis_titre, lieu_espn

DOSSIER = Path(__file__).resolve().parent
USER_AGENT = "Mozilla/5.0 (appli-sport perso)"
ESPN = "https://site.api.espn.com/apis/site/v2/sports"
CACHE: Path | None = None


# --------------------------------------------------------------------------- #
# Outils
# --------------------------------------------------------------------------- #

def lire_json_url(url: str, entetes: dict | None = None):
    if CACHE is not None:
        nom = re.sub(r"[^A-Za-z0-9]+", "_", url.split("://", 1)[-1])[:150] + ".json"
        chemin = CACHE / nom
        return json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else None
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                                               "Accept-Encoding": "gzip", **(entetes or {})})
    with urllib.request.urlopen(req, timeout=25) as rep:
        brut, codage = rep.read(), (rep.headers.get("Content-Encoding") or "").lower()
    if codage == "gzip" or brut[:2] == b"\x1f\x8b":
        import gzip
        brut = gzip.decompress(brut)
    elif codage == "br":
        import brotli          # certains serveurs (Azure) compressent en brotli quoi qu'on demande
        brut = brotli.decompress(brut)
    return json.loads(brut.decode("utf-8-sig"))


def parse_utc(texte: str | None) -> datetime | None:
    if not texte:
        return None
    try:
        dt = datetime.fromisoformat(texte.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normaliser(nom: str) -> str:
    nom = unicodedata.normalize("NFKD", nom or "")
    nom = "".join(c for c in nom if not unicodedata.combining(c))
    return " ".join(nom.lower().replace("-", " ").replace(".", "").split())


def mois_entre(debut: datetime, fin: datetime) -> list[str]:
    mois, d = [], debut.replace(day=1)
    while d <= fin:
        mois.append(f"{d:%Y%m}")
        d = (d + timedelta(days=32)).replace(day=1)
    return mois


class Programme:
    def __init__(self, config):
        self.config = config
        self.evenements: list[dict] = []
        self.listes: dict[str, list] = {}

    def ajouter(self, sport, competition, titre, debut_utc, chaines, en_clair,
                heure_connue=True, type_="match", equipes=None, joueurs=None,
                details=None, cle=None):
        self.evenements.append({
            "id": f"{sport}:{cle or titre}:{debut_utc.isoformat()}",
            "sport": sport,
            "competition": competition,
            "type": type_,
            "titre": titre,
            "debut_utc": debut_utc.isoformat(),
            "heure_connue": heure_connue,
            "diffuseurs": chaines,
            "en_clair": en_clair,
            "equipes": equipes or [],
            "joueurs": joueurs or [],
            "details": details or {},
        })

    def diffuseur(self, sport):
        d = self.config["diffuseurs"].get(sport, {})
        return d.get("chaines", ["Diffuseur à vérifier"]), d.get("en_clair", False)


# --------------------------------------------------------------------------- #
# Formule 1 - Jolpica
# --------------------------------------------------------------------------- #

SESSIONS_F1 = [("FirstPractice", "Essais libres 1"), ("SecondPractice", "Essais libres 2"),
               ("ThirdPractice", "Essais libres 3"), ("SprintQualifying", "Qualifications sprint"),
               ("SprintShootout", "Qualifications sprint"), ("Sprint", "Sprint"),
               ("Qualifying", "Qualifications")]


SESSIONS_F1_ESPN = {"FP1": "Essais libres 1", "FP2": "Essais libres 2", "FP3": "Essais libres 3",
                    "SS": "Qualifications sprint", "SQ": "Qualifications sprint", "Sprint": "Sprint",
                    "SR": "Sprint", "Qual": "Qualifications", "Race": "Course"}
SPONSORS_F1 = ["Etihad Airways", "Qatar Airways", "Heineken", "Aramco", "Lenovo", "Pirelli", "MSC Cruises",
               "Crypto.com", "AWS", "Louis Vuitton", "Gulf Air", "STC", "Rolex", "Singapore Airlines",
               "Formula 1", "Moët & Chandon", "Tag Heuer", "TAG Heuer", "Qatar Airways", "Grand Prix de"]


def nom_gp(nom: str) -> str:
    """'Etihad Airways Abu Dhabi Grand Prix' -> 'Abu Dhabi Grand Prix'"""
    for sp in SPONSORS_F1:
        nom = nom.replace(sp + " ", "")
    return " ".join(nom.split())


def f1_jolpica(p: Programme, debut, fin):
    chaines, clair = p.diffuseur("f1")
    for annee in sorted({debut.year, fin.year}):
        donnees = lire_json_url(f"https://api.jolpi.ca/ergast/f1/{annee}.json?limit=100") or {}
        for gp in donnees.get("MRData", {}).get("RaceTable", {}).get("Races", []):
            sessions = [(l, gp[k]["date"], gp[k]["time"]) for k, l in SESSIONS_F1
                        if gp.get(k, {}).get("date") and gp.get(k, {}).get("time")]
            if gp.get("date") and gp.get("time"):
                sessions.append(("Course", gp["date"], gp["time"]))
            for libelle, d, h in sessions:
                dt = parse_utc(f"{d}T{h}")
                if dt and debut <= dt < fin:
                    p.ajouter("f1", "Formule 1", f"{gp.get('raceName', 'Grand Prix')} — {libelle}",
                              dt, chaines, clair, details={"circuit": gp.get("Circuit", {}).get("circuitName"),
                                                           "ou": lieu(gp.get("Circuit", {}).get("circuitName") or "",
                                                                      (gp.get("Circuit", {}).get("Location") or {}).get("locality") or "",
                                                                      (gp.get("Circuit", {}).get("Location") or {}).get("country") or "")})


def f1_espn(p: Programme, debut, fin):
    """Secours : ESPN (memes sessions, sans les ecuries)."""
    chaines, clair = p.diffuseur("f1")
    vus = set()
    for m in mois_entre(debut - timedelta(days=4), fin):
        for ev in (lire_json_url(f"{ESPN}/racing/f1/scoreboard?dates={m}") or {}).get("events", []):
            gp = nom_gp(ev.get("name") or "Grand Prix")
            for c in ev.get("competitions", []):
                lib = SESSIONS_F1_ESPN.get((c.get("type") or {}).get("abbreviation", ""))
                dt = parse_utc(c.get("date"))
                if not lib or not dt or not (debut <= dt < fin) or c.get("id") in vus:
                    continue
                vus.add(c.get("id"))
                ci = ev.get("circuit") or {}
                p.ajouter("f1", "Formule 1", f"{gp} — {lib}", dt, chaines, clair,
                          details={"circuit": ci.get("fullName"),
                                   "ou": lieu(ci.get("fullName") or "", (ci.get("address") or {}).get("city") or "",
                                              (ci.get("address") or {}).get("country") or "")})


def f1(p: Programme, debut, fin):
    avant = len(p.evenements)
    try:
        f1_jolpica(p, debut, fin)
    except Exception as e:                       # Jolpica refuse parfois les serveurs de GitHub (403)
        print("F1 : Jolpica indisponible, secours ESPN", e)
    if len(p.evenements) == avant:
        f1_espn(p, debut, fin)


# --------------------------------------------------------------------------- #
# Biathlon - calendrier de la saison (biathlon_calendrier.csv)
# --------------------------------------------------------------------------- #

def biathlon(p: Programme, debut, fin):
    tz = ZoneInfo(p.config.get("fuseau_horaire", "Europe/Paris"))
    chaines, clair = p.diffuseur("biathlon")
    with open(DOSSIER / "biathlon_calendrier.csv", encoding="utf-8", newline="") as f:
        for l in csv.DictReader(f, delimiter=";"):
            dt = datetime.fromisoformat(f"{l['date']}T{l['heure_paris']}").replace(tzinfo=tz).astimezone(timezone.utc)
            if debut <= dt < fin:
                genre = "femmes" if "Femmes" in l["course"] else "hommes" if "Hommes" in l["course"] else "mixte"
                p.ajouter("biathlon", "Coupe du monde de biathlon", f"{l['lieu']} — {l['course']}",
                          dt, chaines, clair, type_="course", details={"genre": genre})


# --------------------------------------------------------------------------- #
# Sports d'equipe - ESPN (Ligue des champions, Ligue 1, Ligue 2, Top 14, NBA)
# --------------------------------------------------------------------------- #

# sport -> (chemin ESPN, nom affiche, decoupage des requetes)
# ESPN refuse les plages de dates : on demande par mois (AAAAMM), ou par jour
# pour la NBA (plus de 100 matchs par mois, la reponse serait tronquee).
LIGUES = {"ldc": ("soccer/uefa.champions", "Ligue des champions", "mois"),
          "ligue1": ("soccer/fra.1", "Ligue 1", "mois"),
          "ligue2": ("soccer/fra.2", "Ligue 2", "mois"),
          "top14": ("rugby/270559", "Top 14", "mois"),
          "nba": ("basketball/nba", "NBA", "jour"),
          "wnba": ("basketball/wnba", "WNBA", "jour"),
          "europa": ("soccer/uefa.europa", "Ligue Europa", "mois"),
          "conference": ("soccer/uefa.europa.conf", "Ligue Conférence", "mois"),
          "coupe_france": ("soccer/fra.coupe_de_france", "Coupe de France", "mois"),
          "premier_league": ("soccer/eng.1", "Premier League", "mois"),
          "liga": ("soccer/esp.1", "Liga", "mois"),
          "serie_a": ("soccer/ita.1", "Serie A", "mois"),
          "bundesliga": ("soccer/ger.1", "Bundesliga", "mois"),
          "foot_fem": ("soccer/fra.w.1", "Arkema Première Ligue", "mois"),
          "ldc_fem": ("soccer/uefa.wchampions", "Ligue des champions féminine", "mois"),
          "champions_cup": ("rugby/271937", "Champions Cup", "mois"),
          "nhl": ("hockey/nhl", "NHL", "mois"),
          "nfl": ("football/nfl", "NFL", "mois"),
          # ajoutes le 9/12/2026 (masques et sans alerte par defaut)
          "mls": ("soccer/usa.1", "MLS", "mois"),
          "eredivisie": ("soccer/ned.1", "Eredivisie", "mois"),
          "liga_portugal": ("soccer/por.1", "Liga Portugal", "mois"),
          "saudi": ("soccer/ksa.1", "Saudi Pro League", "mois"),
          "libertadores": ("soccer/conmebol.libertadores", "Copa Libertadores", "mois")}
# coupes d'Europe : on ne garde que les matchs des clubs francais
SEULEMENT_CLUBS_FRANCAIS = {"europa", "conference"}


def periodes(debut, fin, decoupage):
    if decoupage == "mois":
        return mois_entre(debut, fin)
    jours, d = [], debut - timedelta(days=1)
    while d <= fin:
        jours.append(f"{d:%Y%m%d}")
        d += timedelta(days=1)
    return jours


def clubs_francais() -> set[str]:
    t = lire_json_url(f"{ESPN}/soccer/fra.1/teams") or {}
    noms = set()
    for e in (t.get("sports") or [{}])[0].get("leagues", [{}])[0].get("teams", []):
        noms.add(e["team"]["displayName"])
    return noms


def chaines_a_la_date(p: Programme, sport, dt):
    """Diffuseur qui peut changer en cours de saison (config : "a_partir_du")."""
    chaines, clair = p.diffuseur(sport)
    chg = p.config["diffuseurs"].get(sport, {}).get("a_partir_du")
    if chg and dt.date().isoformat() >= chg["date"]:
        return chg["chaines"], chg.get("en_clair", clair)
    return chaines, clair


def football(p: Programme, debut, fin, sport):
    code, nom, decoupage = LIGUES[sport]
    vus, equipes_vues = set(), set()
    francais = clubs_francais() if sport in SEULEMENT_CLUBS_FRANCAIS else None
    for periode in periodes(debut, fin, decoupage):
        donnees = lire_json_url(f"{ESPN}/{code}/scoreboard?dates={periode}") or {}
        for ev in donnees.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            eq = {c.get("homeAway"): c.get("team", {}).get("displayName", "?") for c in comp.get("competitors", [])}
            if francais is not None:
                if not any(v in francais for v in eq.values()):
                    continue
                equipes_vues.update(v for v in eq.values() if v in francais)
            else:
                equipes_vues.update(v for v in eq.values() if v != "?")
            dt = parse_utc(ev.get("date"))
            if not dt or not (debut <= dt < fin) or ev.get("id") in vus:
                continue
            vus.add(ev.get("id"))
            dom, ext = eq.get("home", "?"), eq.get("away", "?")
            if {dom, ext} <= {"TBD", "?"}:
                continue          # affiche pas encore connue (phases finales) : inutile tant que les equipes manquent
            chaines, clair = chaines_a_la_date(p, sport, dt)
            p.ajouter(sport, nom, f"{dom} – {ext}", dt, chaines, clair,
                      equipes=[dom, ext], cle=ev.get("id"), details={"ou": lieu_espn(comp)})
    # liste complete des clubs pour les filtres de la page
    if francais is not None:
        p.listes[sport] = sorted(equipes_vues, key=normaliser)
        return
    try:
        t = lire_json_url(f"{ESPN}/{code}/teams") or {}
        for e in t.get("sports", [{}])[0].get("leagues", [{}])[0].get("teams", []):
            equipes_vues.add(e["team"]["displayName"])
    except (urllib.error.URLError, KeyError, IndexError, TypeError):
        pass
    p.listes[sport] = sorted(equipes_vues, key=normaliser)


# --------------------------------------------------------------------------- #
# Tennis - ESPN (Grand Chelem + Masters 1000 / WTA 1000)
# --------------------------------------------------------------------------- #

def niveau_tournoi(ev, circuit, cfg):
    nom = ev.get("name", "")
    if ev.get("major"):
        return "Grand Chelem"
    mots = cfg["mots_cles_masters_1000"] if circuit == "atp" else cfg["mots_cles_wta_1000"]
    if any(normaliser(m) in normaliser(nom) for m in mots):
        return "Masters 1000" if circuit == "atp" else "WTA 1000"
    return None


def chaines_tennis(ev, niveau, cfg):
    for nom, ch in cfg["chaines_par_tournoi"].items():
        if normaliser(nom) in normaliser(ev.get("name", "")):
            return ch
    return cfg["chaines_masters_1000"] if niveau == "Masters 1000" else cfg["chaines_wta_1000"]


NOMS_FR_TOURNOIS = {"Australian Open": "Open d'Australie", "French Open": "Roland-Garros",
                    "Roland Garros": "Roland-Garros", "US Open": "US Open", "Wimbledon": "Wimbledon"}


def tennis(p: Programme, debut, fin):
    cfg = p.config["tennis"]
    top = cfg.get("classement_top", 10)
    # classements : top 10 + joueurs francais (top 100)
    for circuit in ("atp", "wta"):
        r = lire_json_url(f"{ESPN}/tennis/{circuit}/rankings") or {}
        rangs = (r.get("rankings") or [{}])[0].get("ranks", [])
        def pays(a):
            return a.get("flagAltText") or (a.get("flag") or {}).get("alt") or a.get("citizenship") or ""
        p.listes[f"tennis_top_{circuit}"] = [x["athlete"]["displayName"] for x in rangs[:top] if x.get("athlete")]
        p.listes[f"tennis_francais_{circuit}"] = [x["athlete"]["displayName"] for x in rangs[:100]
                                                  if x.get("athlete") and pays(x["athlete"]) == "France"]

    fin_annonces = fin + timedelta(days=8)   # on annonce les tournois une semaine a l'avance
    vus_tournois, vus_matchs = set(), set()
    for circuit in ("atp", "wta"):
        for m in mois_entre(debut, fin_annonces):
            donnees = lire_json_url(f"{ESPN}/tennis/{circuit}/scoreboard?dates={m}") or {}
            for ev in donnees.get("events", []):
                niveau = niveau_tournoi(ev, circuit, cfg)
                if not niveau:
                    continue
                chaines = chaines_tennis(ev, niveau, cfg)
                nom = NOMS_FR_TOURNOIS.get(ev.get("name"), ev.get("name"))
                v = ((ev.get("venue") or {}).get("displayName") or "").rsplit(",", 1)
                ou = lieu("", v[0], v[1] if len(v) > 1 else "")
                d_tournoi = parse_utc(ev.get("date"))
                f_tournoi = parse_utc(ev.get("endDate"))
                # 1) annonce du tournoi (une seule fois, meme s'il est ATP et WTA)
                if d_tournoi and debut - timedelta(days=1) <= d_tournoi < fin_annonces and nom not in vus_tournois:
                    vus_tournois.add(nom)
                    jour_fin = (f_tournoi - timedelta(hours=6)) if f_tournoi else None
                    p.ajouter("tennis", nom, f"{nom} — début du tournoi", d_tournoi, chaines, False,
                              heure_connue=False, type_="tournoi", cle=f"tournoi-{nom}",
                              details={"niveau": niveau, "fin": jour_fin.date().isoformat() if jour_fin else None, "ou": ou})
                # 2) matchs de simple deja programmes
                for g in ev.get("groupings", []):
                    slug = (g.get("grouping") or {}).get("slug", "")
                    if "singles" not in slug:
                        continue
                    for match in g.get("competitions", []):
                        dt = parse_utc(match.get("date") or match.get("startDate"))
                        if not dt or not (debut <= dt < fin) or match.get("id") in vus_matchs:
                            continue
                        etat = (match.get("status") or {}).get("type", {}).get("name", "")
                        if etat in ("STATUS_FINAL", "STATUS_RETIRED", "STATUS_WALKOVER"):
                            continue
                        vus_matchs.add(match.get("id"))
                        joueurs = []
                        for c in match.get("competitors", []):
                            a = c.get("athlete") or {}
                            joueurs.append({"nom": a.get("displayName", "?"),
                                            "pays": (a.get("flag") or {}).get("alt", ""),
                                            "circuit": circuit})
                        if len(joueurs) < 2:
                            continue
                        tour = (match.get("round") or {}).get("displayName", "")
                        titre = f"{joueurs[0]['nom']} – {joueurs[1]['nom']}"
                        p.ajouter("tennis", nom, titre, dt, chaines, False, joueurs=joueurs,
                                  cle=match.get("id"), details={"niveau": niveau, "tour": tour, "ou": ou,
                                                                "tableau": "Femmes" if circuit == "wta" else "Hommes"})


# --------------------------------------------------------------------------- #
# Calendrier saisi a la main (Ligue 3, handball, cyclisme, basket, volley...)
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# Equipes de France de football et XV de France au Mondial - ESPN
# --------------------------------------------------------------------------- #

# (chemin ESPN, nom affiche, genre)
LIGUES_BLEUS = [("soccer/uefa.nations", "Ligue des nations", "hommes"),
                ("soccer/fifa.friendly", "Match amical", "hommes"),
                ("soccer/uefa.euroq", "Qualifications Euro 2028", "hommes"),
                ("soccer/fifa.worldq.uefa", "Qualifications Coupe du monde", "hommes"),
                ("soccer/fifa.wwc", "Coupe du monde féminine", "femmes"),
                ("soccer/fifa.friendly.w", "Match amical", "femmes")]


PAYS_FR = {"Morocco": "Maroc", "Spain": "Espagne", "Germany": "Allemagne", "Italy": "Italie", "England": "Angleterre",
           "Brazil": "Brésil", "Belgium": "Belgique", "Netherlands": "Pays-Bas", "Portugal": "Portugal", "Croatia": "Croatie",
           "Switzerland": "Suisse", "Austria": "Autriche", "Denmark": "Danemark", "Sweden": "Suède", "Norway": "Norvège",
           "Poland": "Pologne", "Ukraine": "Ukraine", "Turkey": "Turquie", "Türkiye": "Turquie", "Greece": "Grèce",
           "Scotland": "Écosse", "Wales": "Pays de Galles", "Ireland": "Irlande", "Republic of Ireland": "Irlande",
           "Northern Ireland": "Irlande du Nord", "Czechia": "Tchéquie", "Czech Republic": "Tchéquie", "Hungary": "Hongrie",
           "Serbia": "Serbie", "Romania": "Roumanie", "Slovakia": "Slovaquie", "Slovenia": "Slovénie", "Finland": "Finlande",
           "Iceland": "Islande", "Albania": "Albanie", "Georgia": "Géorgie", "Israel": "Israël", "Cyprus": "Chypre",
           "Luxembourg": "Luxembourg", "Kazakhstan": "Kazakhstan", "United States": "États-Unis", "USA": "États-Unis",
           "Mexico": "Mexique", "Canada": "Canada", "Argentina": "Argentine", "Colombia": "Colombie", "Chile": "Chili",
           "Uruguay": "Uruguay", "Japan": "Japon", "South Korea": "Corée du Sud", "Korea Republic": "Corée du Sud",
           "Australia": "Australie", "New Zealand": "Nouvelle-Zélande", "South Africa": "Afrique du Sud", "Senegal": "Sénégal",
           "Algeria": "Algérie", "Tunisia": "Tunisie", "Egypt": "Égypte", "Nigeria": "Nigeria", "Ivory Coast": "Côte d'Ivoire",
           "Cameroon": "Cameroun", "Venezuela": "Venezuela", "Chile ": "Chili", "Fiji": "Fidji", "Samoa": "Samoa", "Tonga": "Tonga",
           "Hong Kong": "Hong Kong", "Zimbabwe": "Zimbabwe", "Georgia ": "Géorgie", "Namibia": "Namibie", "Uruguay ": "Uruguay"}


def matchs_de_la_france(p: Programme, debut, fin, code, nom, sport, genre, chaines, clair):
    vus = set()
    for periode in mois_entre(debut, fin):
        donnees = lire_json_url(f"{ESPN}/{code}/scoreboard?dates={periode}") or {}
        for ev in donnees.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            eq = {c.get("homeAway"): c.get("team", {}).get("displayName", "?") for c in comp.get("competitors", [])}
            if "France" not in eq.values():
                continue
            dt = parse_utc(ev.get("date"))
            if not dt or not (debut <= dt < fin) or ev.get("id") in vus:
                continue
            vus.add(ev.get("id"))
            dom, ext = (PAYS_FR.get(eq.get("home", "?"), eq.get("home", "?")),
                        PAYS_FR.get(eq.get("away", "?"), eq.get("away", "?")))
            p.ajouter(sport, nom, f"{dom} – {ext}", dt, chaines, clair, equipes=[dom, ext],
                      details={"genre": genre, "ou": lieu_espn(comp)}, cle=ev.get("id"))


def bleus_foot(p: Programme, debut, fin):
    for code, nom, genre in LIGUES_BLEUS:
        chaines, clair = p.diffuseur("foot_edf" if genre == "hommes" else "foot_edf_femmes")
        try:
            matchs_de_la_france(p, debut, fin, code, nom, "foot_edf", genre, chaines, clair)
        except urllib.error.HTTPError:
            pass  # competition absente d'ESPN cette saison


def mondial_rugby(p: Programme, debut, fin):
    chaines, clair = p.diffuseur("rugby_mondial")
    matchs_de_la_france(p, debut, fin, "rugby/164205", "Coupe du monde de rugby 2027", "rugby", "hommes",
                        chaines, clair)


# --------------------------------------------------------------------------- #
# MotoGP - api.motogp.pulselive.com (sessions avec horaires)
# --------------------------------------------------------------------------- #

SESSIONS_MOTOGP = {"Q2": "Qualifications", "SPR": "Sprint", "RAC": "Course"}


def fuseau_iso(texte):
    """'2026-11-29T14:00:00+0100' -> '2026-11-29T14:00:00+01:00'"""
    return re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", (texte or "").strip())


def motogp(p: Programme, debut, fin):
    chaines, clair = p.diffuseur("motogp")
    for annee in sorted({debut.year, fin.year}):
        for ev in lire_json_url(f"https://api.motogp.pulselive.com/motogp/v1/events?seasonYear={annee}") or []:
            nom = (ev.get("name") or "").strip()
            if "GRAND PRIX" not in nom.upper() or re.search(r"\bTESTS?\b", nom.upper()):
                continue
            gp = " ".join(m.capitalize() if m not in ("OF", "DE", "DI") else m.lower() for m in nom.split())
            ci = ev.get("circuit") if isinstance(ev.get("circuit"), dict) else {}
            pays_ev = ev.get("country")
            pays_ev = pays_ev.get("name") or pays_ev.get("iso") if isinstance(pays_ev, dict) else (pays_ev or "")
            ou = lieu(ci.get("name") or "", ci.get("place") or "", pays_ev or ci.get("nation") or "")
            sessions = [b for b in ev.get("broadcasts") or []
                        if (b.get("category") or {}).get("acronym") == "MGP" and b.get("shortname") in SESSIONS_MOTOGP]
            if sessions:
                for b in sessions:
                    dt = parse_utc(fuseau_iso(b.get("date_start")))
                    if dt and debut <= dt < fin:
                        p.ajouter("motogp", "MotoGP", f"{gp} — {SESSIONS_MOTOGP[b['shortname']]}", dt,
                                  chaines, clair, type_="course", details={"ou": ou})
            else:  # horaires pas encore publies : le jour de la course, sans heure
                fin_gp = parse_utc(fuseau_iso(ev.get("date_end")))
                if fin_gp and debut - timedelta(hours=24) <= fin_gp < fin:
                    jour = fin_gp.astimezone(ZoneInfo("Europe/Paris")).replace(hour=0, minute=0, second=0, microsecond=0)
                    p.ajouter("motogp", "MotoGP", f"{gp} — Course", jour.astimezone(timezone.utc), chaines, clair,
                              type_="course", heure_connue=False, details={"note": "horaires à venir", "ou": ou})


# --------------------------------------------------------------------------- #
# Euroligue de basket - flux officiel (clubs francais seulement)
# --------------------------------------------------------------------------- #

def lieu_euroligue(v: dict) -> dict:
    adr = (v.get("address") or "").strip()
    m = re.search(r"\b\d{4,6}\s+([^,\d]+?)\s*(?:,|$)", adr)
    ville = m.group(1).strip() if m else (adr.split(",")[-1].strip() if "," in adr else "")
    if not ville:                       # « Arena 8888 Sofia » : la ville est dans le nom de la salle
        ville = next((w for w in (v.get("name") or "").title().split() if lieu("", w, "").get("pays")), "")
    return lieu(v.get("name") or "", ville.title() if ville.isupper() else ville, "")


def euroligue(p: Programme, debut, fin):
    defaut, clair = p.diffuseur("euroligue")
    francais = set(p.config["diffuseurs"].get("euroligue", {}).get("clubs_francais", []))
    saison = debut.year if debut.month >= 8 else debut.year - 1
    url = ("https://feeds.incrowdsports.com/provider/euroleague-feeds/v2/competitions/E/seasons/"
           f"E{saison}/games?limit=500")
    vus = set()
    for g in (lire_json_url(url) or {}).get("data", []):
        dom, ext = (g.get("home") or {}).get("name", "?"), (g.get("away") or {}).get("name", "?")
        if not ({dom, ext} & francais):
            continue
        vus.update({dom, ext} & francais)
        dt = parse_utc(g.get("date"))
        if not dt or not (debut <= dt < fin):
            continue
        fr = [b["name"].replace("beIN SPORTS", "beIN Sports") for b in g.get("broadcasters") or []
              if b.get("countryCode") == "FR" and b.get("name")]
        p.ajouter("euroligue", "Euroligue", f"{dom} – {ext}", dt, fr or defaut, clair,
                  equipes=[dom, ext], cle=g.get("identifier"),
                  details={"tour": (g.get("round") or {}).get("name", ""), "ou": lieu_euroligue(g.get("venue") or {})})
    p.listes["euroligue"] = sorted(vus or francais, key=normaliser)


# --------------------------------------------------------------------------- #
# League of Legends - Leaguepedia (lol.fandom.com, requetes Cargo, sans cle)
# --------------------------------------------------------------------------- #

LOL_API = "https://lol.fandom.com/api.php"
LIEUX_LOL = {"lec": lieu("Riot Games Arena", "Berlin", "DE"), "lck": lieu("LoL Park", "Séoul", "KR")}
# (cle de filtre, condition sur OverviewPage)
LOL_LIGUES = [("lfl", 'OverviewPage LIKE "LFL/%"'), ("lec", 'OverviewPage LIKE "LEC/%"'),
              ("lck", 'OverviewPage LIKE "LCK/%"'), ("inter", 'OverviewPage LIKE "%First Stand%"'),
              ("inter", 'OverviewPage LIKE "%Mid-Season Invitational%"'),
              ("inter", 'OverviewPage LIKE "%Season World Championship%"')]


def lol_requete(where: str, champs="Team1,Team2,DateTime_UTC,OverviewPage,BestOf,MatchId"):
    import urllib.parse
    q = urllib.parse.urlencode({"action": "cargoquery", "format": "json", "tables": "MatchSchedule",
                                "fields": champs, "where": where, "order_by": "DateTime_UTC", "limit": "500"})
    return [x.get("title", {}) for x in (lire_json_url(f"{LOL_API}?{q}") or {}).get("cargoquery", [])]


def lol_ligue(page: str) -> str:
    for cle, cond in LOL_LIGUES:
        motif = cond.split('"')[1].replace("%", "")
        if motif and motif in page:
            return cle
    return "inter"


def lol_competition(page: str) -> str:
    # "LEC/2027 Season/Winter Season" -> "LEC · Winter Season" ; "2026 Mid-Season Invitational" -> "MSI"
    if "Mid-Season Invitational" in page:
        return "MSI"
    if "World Championship" in page:
        return "Worlds" + (" · " + page.split("/", 1)[1] if "/" in page else "")
    if "First Stand" in page:
        return "First Stand"
    morceaux = page.split("/")
    return morceaux[0] + (" · " + morceaux[-1] if len(morceaux) > 2 else "")


def lol(p: Programme, debut, fin):
    conds = " OR ".join(c for _, c in LOL_LIGUES)
    fmt = "%Y-%m-%d %H:%M:%S"
    where = (f'DateTime_UTC >= "{debut:{fmt}}" AND DateTime_UTC < "{fin:{fmt}}" AND ({conds}) '
             'AND OverviewPage NOT LIKE "%Showmatch%"')
    vus = set()
    for m in lol_requete(where):
        t1, t2 = (m.get("Team1") or "TBD").strip(), (m.get("Team2") or "TBD").strip()
        if {t1, t2} <= {"TBD", ""}:
            continue
        dt = parse_utc((m.get("DateTime UTC") or "").replace(" ", "T") + "Z")
        cle = m.get("MatchId") or f"{t1}-{t2}-{dt}"
        if not dt or not (debut <= dt < fin) or cle in vus:
            continue
        vus.add(cle)
        page = m.get("OverviewPage") or ""
        ligue = lol_ligue(page)
        chaines, clair = p.diffuseur(f"lol_{ligue}")
        bo = m.get("BestOf") or ""
        p.ajouter("lol", lol_competition(page), f"{t1} – {t2}", dt, chaines, clair, equipes=[t1, t2],
                  cle=cle, details={"niveau": ligue, "tour": f"BO{bo}" if bo else "", "ou": LIEUX_LOL.get(ligue, {})})
    # equipes des 8 derniers mois et a venir, pour le filtre de la page
    depuis = debut - timedelta(days=240)
    equipes = set()
    for m in lol_requete(f'DateTime_UTC >= "{depuis:{fmt}}" AND ({conds})', "Team1,Team2"):
        for t in (m.get("Team1"), m.get("Team2")):
            if t and t != "TBD" and "(" not in t:
                equipes.add(t.strip())
    p.listes["lol"] = sorted(equipes, key=normaliser)


# --------------------------------------------------------------------------- #
# Natation - programme course par course (api.worldaquatics.com)
# Horaires exacts des series, demi-finales et finales, nageurs francais engages.
# Volontairement SANS les temps ni les classements (pas de spoil).
# --------------------------------------------------------------------------- #

WA_API = "https://api.worldaquatics.com/fina"
NAGES = [("Individual Medley", "4 nages"), ("Medley Relay", "4 nages"), ("Freestyle Relay", "nage libre"),
         ("Freestyle", "nage libre"), ("Backstroke", "dos"), ("Breaststroke", "brasse"),
         ("Butterfly", "papillon"), ("Medley", "4 nages")]


VILLES_FR = {"Beijing": "Pékin", "Budapest": "Budapest", "Singapore": "Singapour", "Doha": "Doha", "Fukuoka": "Fukuoka",
             "Berlin": "Berlin", "Paris": "Paris", "Shanghai": "Shanghai", "Incheon": "Incheon", "Westmont": "Westmont"}


def wa_epreuve(nom: str) -> str:
    """"Women's 4x100m Medley Relay" -> "Relais 4×100 m 4 nages femmes" ; "Men's 200m Backstroke" -> "200 m dos hommes"."""
    genre = "mixte" if nom.startswith("Mixed") else "femmes" if nom.startswith("Women") else "hommes"
    m = re.search(r"(\d+)x(\d+)m|(\d+)m", nom)
    dist = (f"{m.group(1)}×{m.group(2)} m" if m and m.group(1) else f"{m.group(3)} m") if m else ""
    nage = next((fr for en, fr in NAGES if en in nom), "")
    relais = "Relay" in nom
    return f"{'Relais ' if relais else ''}{dist} {nage} {genre}".strip()


def wa_phase(nom_serie: str, phase: str) -> str:
    if "Swim Off" in phase or "Swim-off" in nom_serie:
        return "Barrage"
    if phase.startswith("Semi"):
        n = re.search(r"(\d+)$", nom_serie)
        return "Demi-finale" + (f" {n.group(1)}" if n else "")
    if phase.startswith("Final"):
        n = re.search(r"Timed Final (\d+)", nom_serie)
        return f"Finale (série {n.group(1)})" if n else "Finale"
    return "Séries"


def wa_competition(nom: str):
    """(nom affiche, niveau) ou None si la competition ne nous interesse pas."""
    if any(x in nom for x in ("Masters", "Junior", "Youth", "Olympic")):
        return None
    if "Championships (25m)" in nom:
        return "Mondiaux petit bassin", "monde"
    if "World Aquatics Championships" in nom or "World Championships" in nom:
        return "Mondiaux", "monde"
    if "World Cup" in nom:
        return "Coupe du monde", "circuit"
    return None


def natation_detail(p: Programme, debut, fin):
    chaines, clair = p.diffuseur("natation")
    fmt = "%Y-%m-%dT%H:%M:%S%%2B00:00"
    url = (f"{WA_API}/competitions?pageSize=50&venueDateFrom={(debut - timedelta(days=1)):{fmt}}"
           f"&venueDateTo={fin:{fmt}}&disciplines=SW&group=FINA&sort=dateFrom,asc")
    francais = set()
    for c in (lire_json_url(url) or {}).get("content", []):
        info = wa_competition(c.get("name") or "")
        if not info:
            continue
        nom_compet, niveau = info
        evts = lire_json_url(f"{WA_API}/competitions/{c['id']}/events") or {}
        # jour de competition (heure locale du lieu) et ville, pour regrouper par session dans la page
        h, _, mi = (evts.get("TimeZone") or "00:00").partition(":")
        decal = timedelta(hours=int(h or 0), minutes=int((mi or "0")[:2] or 0))
        premier = parse_utc((c.get("dateFrom") or evts.get("From") or "").replace("Z", "+00:00"))
        jour1 = (premier + decal).date() if premier else None
        ville = VILLES_FR.get(evts.get("City") or "", evts.get("City") or "")
        for sport in evts.get("Sports", []):
            for disc in sport.get("DisciplineList", []):
                detail = lire_json_url(f"{WA_API}/events/{disc['Id']}") or {}
                epreuve = wa_epreuve(disc.get("DisciplineName") or detail.get("DisciplineName") or "")
                relais = "Relay" in (disc.get("DisciplineName") or "")
                heats = [h for h in detail.get("Heats", []) if not h.get("IsSummary")]

                def fr_de(h):
                    return sorted({("France (relais)" if relais else
                                    f"{(r.get('FirstName') or '').strip()} {(r.get('LastName') or '').strip().title()}".strip())
                                   for r in h.get("Results") or [] if r.get("NAT") == "FRA"})

                def etape(h):
                    ph = wa_phase(h.get("Name") or "", h.get("PhaseName") or "")
                    return {"Séries": 0, "Barrage": -1}.get(ph, 1 if ph.startswith("Demi") else 2)

                def termine(h):
                    return (any(r.get("Time") for r in h.get("Results") or [])
                            or (h.get("ResultStatus") or "").upper() in ("OFFICIAL", "UNOFFICIAL"))

                par_etape = {0: [], 1: [], 2: []}
                for h in heats:
                    if etape(h) >= 0:
                        par_etape[etape(h)].append(h)
                fr_etape = {k: sorted({x for h in v for x in fr_de(h)}) for k, v in par_etape.items()}
                fini_etape = {k: bool(v) and all(termine(h) for h in v) for k, v in par_etape.items()}
                engages = fr_etape[0] or fr_etape[1] or fr_etape[2]   # Francais au depart de l'epreuve (sans spoil)
                series_fr, premiere_serie = [], None
                for h in heats:
                    dt = parse_utc((h.get("UtcDateTime") or "") + ("Z" if h.get("UtcDateTime") and not h["UtcDateTime"].endswith("Z") else ""))
                    if not dt or not (debut <= dt < fin):
                        continue
                    fr = fr_de(h)
                    phase = wa_phase(h.get("Name") or "", h.get("PhaseName") or "")
                    if phase == "Séries":
                        if fr:
                            series_fr += [x for x in fr if x not in series_fr]
                            premiere_serie = min(premiere_serie or dt, dt)
                        continue
                    if phase == "Barrage" and not fr:
                        continue
                    # finalistes pas encore connus : les Francais du tour precedent, « si qualifies »
                    probables = []
                    if not fr:
                        for prec in range(etape(h) - 1, -1, -1):
                            if fr_etape[prec]:
                                if not fini_etape[prec]:
                                    probables = fr_etape[prec]
                                break
                    francais.update(x for x in fr + probables if "relais" not in x)
                    note = ("🇫🇷 " + ", ".join(fr)) if fr else ("🇫🇷 si qualifié : " + ", ".join(probables)) if probables else ""
                    p.ajouter("natation", nom_compet, f"{epreuve} — {phase}", dt, chaines, clair,
                              type_="course", equipes=fr or probables, cle=f"wa-{h.get('UnitCode') or disc['Id']}-{h.get('Name')}",
                              details={"niveau": niveau, "detail": True, "athletes": fr, "probables": probables,
                                       "engages": engages, "session": "Finales",
                                       "jour": ((dt + decal).date() - jour1).days + 1 if jour1 else None, "lieu": ville,
                                       "ou": lieu("", ville, evts.get("CountryCode") or evts.get("CountryName") or ""),
                                       "note": note})
                if premiere_serie:
                    francais.update(x for x in series_fr if "relais" not in x)
                    p.ajouter("natation", nom_compet, f"{epreuve} — Séries", premiere_serie, chaines, clair,
                              type_="course", equipes=series_fr, cle=f"wa-{disc['Id']}-series",
                              details={"niveau": niveau, "detail": True, "athletes": series_fr, "probables": [],
                                       "engages": series_fr, "session": "Séries",
                                       "jour": ((premiere_serie + decal).date() - jour1).days + 1 if jour1 else None,
                                       "lieu": ville, "note": "🇫🇷 " + ", ".join(series_fr),
                                       "ou": lieu("", ville, evts.get("CountryCode") or evts.get("CountryName") or "")})
    p.listes["natation_athletes"] = sorted(francais, key=normaliser)


# --------------------------------------------------------------------------- #
# Ski (FIS) - ski alpin, ski de fond, saut a ski : horaires officiels
# Pages publiques fis-ski.com ; chaque course porte data-iso-date (heure locale + decalage).
# Les lignes saisies a la main pour ces sports sont ignorees les jours couverts par la FIS.
# --------------------------------------------------------------------------- #

FIS = "https://www.fis-ski.com/DB/general"
FIS_SECTEURS = {"AL": ("ski_alpin", "ski alpin"), "CC": ("ski_fond", "ski de fond"), "JP": ("saut", "saut à ski"),
                "NK": ("combine_nordique", "combiné nordique"), "SB": ("snowboard", "snowboard"),
                "FS": ("freestyle", "ski freestyle")}
FIS_DUREE = {"ski_fond": 75, "saut": 110, "combine_nordique": 120, "snowboard": 120, "freestyle": 120}
FIS_MOIS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
FIS_TRAD = [("Individual Compact", "Compact individuel"), ("Individual Gundersen", "Gundersen individuel"),
            ("Team Sprint Large Hill", "Team sprint grand tremplin"), ("Team Large Hill/", "Par équipes grand tremplin/"),
            ("Large Hill/", "grand tremplin/"), ("Normal Hill/", "petit tremplin/"),
            ("Snowboard Cross", "Snowboard cross"), ("Ski Cross", "Ski cross"), ("Dual Moguls", "Bosses en parallèle"),
            ("Moguls", "Bosses"), ("Aerials", "Sauts acrobatiques"), ("Big Air", "Big air"), ("Halfpipe", "Halfpipe"),
            ("Slopestyle", "Slopestyle"), ("Individual Gundersen", "Gundersen individuel"),
            ("Parallel Giant Slalom", "Géant parallèle"), ("Parallel Slalom", "Slalom parallèle"),
            ("Giant Slalom", "Géant"), ("Super G", "Super-G"), ("Downhill", "Descente"), ("Team Combined", "Combiné par équipes"),
            ("Alpine Combined", "Combiné"), ("Parallel", "Parallèle"),
            ("Individual Mass Start", "Mass start individuel"), ("Interval Start", "départ individuel"), ("Mass Start", "mass start"), ("Sprint Final", "sprint"),
            ("Team Sprint", "team sprint"), ("Skiathlon", "skiathlon"), ("Pursuit", "poursuite"), ("Relay", "relais"),
            ("Classic/Free", "classique/libre"), ("Classic", "classique"), ("Free", "libre"),
            ("Individual Large Hill", "Grand tremplin"), ("Individual Normal Hill", "Petit tremplin"),
            ("Team Large Hill", "Grand tremplin par équipes"), ("Mixed Team", "Équipes mixtes"), ("Super Team", "Super team"),
            ("Individual Flying Hill", "Vol à ski"), ("Flying Hill", "Vol à ski"), ("Team", "par équipes")]
FIS_GENRE = {"M": "hommes", "W": "femmes", "X": "mixte", "A": "mixte"}


def sans_balises(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&#39;", "'").replace("&amp;", "&").split())


def fis_dates(texte: str):
    """« 12-13 Dec 2026 », « 29 Dec-06 Jan 2027 » ou « 05 Dec 2026 » -> (debut, fin) en dates."""
    from datetime import date
    m = re.search(r"(\d{2})(?:\s*([A-Z][a-z]{2}))?(?:\s*\d{4})?\s*-\s*(\d{2})\s+([A-Z][a-z]{2})\s+(\d{4})", texte)
    if m:
        an, m2 = int(m.group(5)), FIS_MOIS.get(m.group(4), 1)
        m1 = FIS_MOIS.get(m.group(2), m2) if m.group(2) else m2
        return date(an - (1 if m1 > m2 else 0), m1, int(m.group(1))), date(an, m2, int(m.group(3)))
    m = re.search(r"(\d{2})\s+([A-Z][a-z]{2})\s+(\d{4})", texte)
    if m:
        d = date(int(m.group(3)), FIS_MOIS.get(m.group(2), 1), int(m.group(1)))
        return d, d
    return None


FIS_LIEUX = {"Wisla": "Wisła", "Val d'Isere": "Val d'Isère", "Kitzbuehel": "Kitzbühel", "Are": "Åre", "Meribel": "Méribel",
             "Jasna": "Jasná", "Spindleruv Mlyn": "Špindlerův Mlýn", "Crans Montana": "Crans-Montana", "Zuerich": "Zurich",
             "Garmisch-Partenkirchen": "Garmisch-Partenkirchen", "St. Moritz": "Saint-Moritz", "Les Rousses": "Les Rousses",
             "Falun": "Falun", "Lahti": "Lahti", "Kuusamo": "Ruka", "Toblach": "Toblach", "Engadin": "Engadine",
             "Oslo": "Oslo", "Holmenkollen": "Holmenkollen", "Planica": "Planica", "Courchevel": "Courchevel"}


FUSEAUX_FIS = {"FIN": "Europe/Helsinki", "EST": "Europe/Tallinn", "USA": "America/Denver", "CAN": "America/Edmonton",
               "JPN": "Asia/Tokyo", "CHN": "Asia/Shanghai", "KOR": "Asia/Seoul"}


def fis_heures_texte(t: str, dates, nation: str) -> list[str]:
    """« 10 Dec 15:15 … 1st 15:15 … 2nd 13:50 » -> départs ISO (heure locale du lieu)."""
    m = re.search(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2}):(\d{2})", t)
    if not m or not dates:
        return []
    mois = FIS_MOIS[m.group(2)]
    annee = dates[0].year if mois >= dates[0].month else dates[1].year
    tz = ZoneInfo(FUSEAUX_FIS.get(nation, "Europe/Paris"))
    d = datetime(annee, mois, int(m.group(1)), tzinfo=tz)
    heures = [m.group(3) + ":" + m.group(4)] + re.findall(r"\b(?:1st|2nd|3rd)\s+(\d{1,2}:\d{2})", t)[1:]
    sortie = []
    for h in dict.fromkeys(heures):
        hh, mm = map(int, h.split(":"))
        sortie.append(d.replace(hour=hh, minute=mm).isoformat())
    return sortie


def fis_epreuve(nom: str) -> str:
    """« 1.4km Sprint Final Free » -> « Sprint libre (1,4 km) »."""
    dist = re.match(r"\s*(\d+(?:\.\d+)?)\s*km\s+", nom)
    if dist:
        nom = nom[dist.end():]
    for en, fr in FIS_TRAD:
        nom = nom.replace(en, fr)
    nom = nom.strip()
    nom = nom[:1].upper() + nom[1:]
    if dist:
        nom += f" ({dist.group(1).replace('.', ',')} km)"
    return nom


def fis(p: Programme, debut, fin):
    saison = debut.year + 1 if debut.month >= 7 else debut.year
    couverts = p.__dict__.setdefault("couverts", set())
    combi = {}                       # combiné nordique : (titre, jour) -> événement du saut
    for code, (sport, nom_sport) in FIS_SECTEURS.items():
        chaines, clair = p.diffuseur(sport)
        vus = set()
        for categorie, nom_compet in (("WC", f"Coupe du monde de {nom_sport}"), ("WSC", f"Mondiaux de {nom_sport}")):
            page = lire_json_texte(f"{FIS}/calendar-results.html?sectorcode={code}&seasoncode={saison}&categorycode={categorie}")
            for bloc in page.split('class="table-row')[1:]:
                m = re.search(r"eventid=(\d+)", bloc)
                if not m or m.group(1) in vus:
                    continue
                texte = sans_balises('<div class="' + bloc)
                dates = fis_dates(texte)
                if not dates or dates[1] < (debut - timedelta(days=1)).date() or dates[0] > fin.date():
                    continue
                vus.add(m.group(1))
                nation = (re.search(r'country__name-short">\s*([A-Z]{3})', bloc) or [None, ""])[1]
                lieu_ = re.search(r"\d{4}\s+(?:live\s+[\d\-]+\s*\w{3}(?:\s*\d{4})?(?:-[\d]+\s*\w{3})?\s+\d{4}\s+)?(.+?)\s+(?:WC|WSC)\b", texte)
                ville_fis = lieu_.group(1).strip() if lieu_ else ""
                ville_fis = FIS_LIEUX.get(ville_fis, ville_fis)
                ou = lieu_depuis_titre(f"{ville_fis} — x") or lieu("", ville_fis, nation)
                details = lire_json_texte(f"{FIS}/event-details.html?sectorcode={code}&eventid={m.group(1)}&seasoncode={saison}")
                for course in details.split('class="table-row reset-padding')[1:]:
                    isos = re.findall(r'data-iso-date="([^"]+)"', course)
                    t = sans_balises('<div class="' + course)
                    if not isos:
                        isos = fis_heures_texte(t, dates, nation)   # combiné nordique : heures locales en texte
                    jour_seul = None
                    if not isos:                                    # horaire pas encore publié : le jour seulement
                        jm = re.search(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b", t)
                        if not jm or not dates:
                            continue
                        mo = FIS_MOIS[jm.group(2)]
                        an = dates[0].year if mo >= dates[0].month else dates[1].year
                        jour_seul = datetime(an, mo, int(jm.group(1)), tzinfo=ZoneInfo("Europe/Paris"))
                        isos = [jour_seul.isoformat()]
                    cat = re.search(r"\b(WC|WSC|QUA|SPWQ|TRA|TCS|NC|COC)\s+(M|W|X|A|L)\b", t)
                    if not cat or cat.group(1) not in ("WC", "WSC", "TCS"):
                        continue                 # qualifications, entrainements...
                    dt = parse_utc(isos[0])
                    if not dt or not ((debut - timedelta(hours=24) if jour_seul else debut) <= dt < fin):
                        continue
                    disc = re.search(r'class="clip">\s*([^<]+?)\s*<', course)
                    if disc and re.search(r"Qualification|Training", disc.group(1)):
                        continue
                    epreuve = fis_epreuve(disc.group(1)) if disc else nom_sport
                    genre = FIS_GENRE.get(cat.group(2), "")
                    manches = [parse_utc(x) for x in dict.fromkeys(isos[1:])]
                    note = " · ".join(f"{i}{'re' if i == 1 else 'e'} manche {x.astimezone(ZoneInfo('Europe/Paris')):%H:%M}"
                                      for i, x in enumerate([x for x in manches if x], 1)) if sport == "ski_alpin" and len(manches) > 1 else ""
                    if sport == "combine_nordique" and len(isos) > 1 and isos[0] != isos[1]:
                        note = f"saut {parse_utc(isos[0]).astimezone(ZoneInfo('Europe/Paris')):%H:%M} · ski de fond {parse_utc(isos[1]).astimezone(ZoneInfo('Europe/Paris')):%H:%M}"
                    note = (note + " · " if note else "") + "diffuseur à confirmer"
                    # duree estimee (minutes) pour l'affichage « En cours » : derniere manche + 1 h en alpin
                    derniere = max([x for x in manches if x] or [dt])
                    duree = int((derniere - dt).total_seconds() // 60) + 60 if sport == "ski_alpin" else FIS_DUREE.get(sport, 110)
                    titre = f"{ville_fis} — {epreuve} {genre}".strip(" —")
                    if sport == "combine_nordique" and not jour_seul:
                        cle_c = (titre, dt.astimezone(ZoneInfo("Europe/Paris")).date())
                        prem = combi.get(cle_c)
                        if prem:                 # 2e ligne du même jour = le ski de fond : on complète la 1re
                            d0 = parse_utc(prem["debut_utc"])
                            if dt > d0:
                                hp = lambda x: f"{x.astimezone(ZoneInfo('Europe/Paris')):%H:%M}"
                                prem["details"]["note"] = f"saut {hp(d0)} · ski de fond {hp(dt)} · diffuseur à confirmer"
                                prem["details"]["duree"] = int((dt - d0).total_seconds() // 60) + 45
                            continue
                    p.ajouter(sport, nom_compet, titre, dt, chaines, clair,
                              type_="course", cle=f"fis-{m.group(1)}-{isos[0]}-{genre}", heure_connue=not jour_seul,
                              details={"genre": genre, "note": note if not jour_seul else "horaire à venir · diffuseur à confirmer",
                                       "duree": duree, "ou": ou})
                    if sport == "combine_nordique" and not jour_seul and p.evenements and p.evenements[-1]["titre"] == titre:
                        combi[(titre, dt.astimezone(ZoneInfo("Europe/Paris")).date())] = p.evenements[-1]
                    if jour_seul:
                        continue                 # sans horaire officiel : on garde les lignes saisies a la main
                    couverts.add((sport, dt.astimezone(ZoneInfo("Europe/Paris")).date().isoformat()))


def lire_json_texte(url: str) -> str:
    """Page HTML brute (ou cache de test)."""
    if CACHE is not None:
        nom = re.sub(r"[^A-Za-z0-9]+", "_", url.split("://", 1)[-1])[:150] + ".html"
        chemin = CACHE / nom
        return chemin.read_text(encoding="utf-8") if chemin.exists() else ""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=30) as rep:
        return rep.read().decode("utf-8", "replace")


# --------------------------------------------------------------------------- #
# Championnats de France (Betclic Élite, Starligue, Pro D2, Ligue Magnus) - TheSportsDB
# Clé publique gratuite : une journée entière par appel (eventsround) ; on trouve la journée
# en cours avec eventsday (au plus 10 jours d'avance). Horaires en UTC.
# --------------------------------------------------------------------------- #
TSDB = "https://www.thesportsdb.com/api/v1/json/123"
LIGUES_FR = {"betclic_elite": (4423, "Betclic Élite", 1, 3), "starligue": (4536, "Starligue", 1, 3),
             "prod2": (5172, "Pro D2", 1, 3), "magnus": (4927, "Ligue Magnus", 2, 6)}   # (id, nom, journées passées, à venir)
_TSDB: dict[str, list] = {}
_TSDB_DERNIER = [0.0]


def tsdb(url: str):
    """Clé gratuite : on espace les appels de 6 s ; en cas de « 429 Too Many Requests », on attend 65 s et on réessaie une fois."""
    import time
    for essai in (1, 2):
        if CACHE is None:
            attente = 6 - (time.time() - _TSDB_DERNIER[0])
            if attente > 0:
                time.sleep(attente)
            _TSDB_DERNIER[0] = time.time()
        try:
            return lire_json_url(url) or {}
        except urllib.error.HTTPError as e:
            if e.code != 429 or essai == 2 or CACHE is not None:
                raise
            time.sleep(65)


def journee_connue(sport: str) -> int | None:
    """Journée en cours d'après le programme précédent (evenements.json), pour éviter de la rechercher jour par jour."""
    try:
        anciens = json.loads(Path(__file__).with_name("evenements.json").read_text(encoding="utf-8")).get("evenements", [])
    except (OSError, ValueError):
        return None
    js = [int(m.group(1)) for e in anciens if e.get("sport") == sport
          for m in [re.match(r"(\d+)e journée", (e.get("details") or {}).get("tour") or "")] if m]
    return min(js) if js else None


def tsdb_matchs(sport: str) -> list[dict]:
    """Matchs des journées autour de la journée en cours (lus une fois par passage)."""
    if sport in _TSDB:
        return _TSDB[sport]
    lid, _, avant, apres = LIGUES_FR[sport]
    now = datetime.now(timezone.utc)
    an = now.year if now.month >= 7 else now.year - 1
    saison = f"{an}-{an + 1}"
    _TSDB[sport] = []                  # en cas d'erreur, on ne réessaie pas pendant ce passage
    lus = {}
    def journee(r):
        if r not in lus:
            lus[r] = (tsdb(f"{TSDB}/eventsround.php?id={lid}&r={r}&s={saison}") or {}).get("events") or []
        return lus[r]
    rond, cherche = journee_connue(sport), False
    if rond:                           # la journée connue est-elle finie ? on avance (au plus 3 fois)
        for _ in range(3):
            evs = journee(rond)
            fin_j = max((parse_utc((e.get("strTimestamp") or "") + "+00:00") or now for e in evs), default=now)
            if evs and fin_j < now - timedelta(hours=6):
                rond += 1
            else:
                break
    else:
        # prochain match de la ligue (1 appel), sinon recherche jour par jour sur 10 jours
        try:
            nxt = (tsdb(f"{TSDB}/eventsnextleague.php?id={lid}") or {}).get("events") or []
            rs = [int(e["intRound"]) for e in nxt if str(e.get("intRound") or "").isdigit()]
            rond = min(rs) if rs else None
            cherche = False
        except urllib.error.URLError:
            rond, cherche = None, True
    if not rond and not journee_connue(sport) and cherche:
        for j in range(0, 11):
            d = now + timedelta(days=j)
            evs = (tsdb(f"{TSDB}/eventsday.php?d={d:%Y-%m-%d}&l={lid}") or {}).get("events") or []
            rs = [int(e["intRound"]) for e in evs if str(e.get("intRound") or "").isdigit()]
            if rs:
                rond = min(rs)
                break
    if rond is None:
        return []
    matchs, vus = [], set()
    for r in range(max(1, rond - avant), rond + apres + 1):
        for e in journee(r):
            if e.get("idEvent") in vus:
                continue
            vus.add(e.get("idEvent"))
            ts = e.get("strTimestamp") or (f"{e.get('dateEvent')}T{e.get('strTime') or '00:00:00'}" if e.get("dateEvent") else "")
            dt = parse_utc(ts + ("" if ts.endswith("Z") or "+" in ts[10:] else "+00:00")) if ts else None
            if not dt:
                continue
            matchs.append({"id": e.get("idEvent"), "dt": dt, "dom": e.get("strHomeTeam") or "?", "ext": e.get("strAwayTeam") or "?",
                           "sd": e.get("intHomeScore"), "se": e.get("intAwayScore"), "statut": (e.get("strStatus") or "").upper(),
                           "journee": r, "salle": e.get("strVenue") or "", "heure": bool(e.get("strTime")) and e.get("strTime") != "00:00:00"})
    _TSDB[sport] = matchs
    return matchs


def ligues_fr(p: Programme, debut, fin):
    erreurs = []
    for sport, (_, nom, _, _) in LIGUES_FR.items():
        try:
            matchs = tsdb_matchs(sport)
        except Exception as e:
            erreurs.append(f"{nom} : {e}")
            continue
        p.listes[sport] = sorted({x for m in matchs for x in (m["dom"], m["ext"]) if x != "?"}, key=normaliser)
        for m in matchs:
            if m["sd"] not in (None, "") or not (debut <= m["dt"] < fin):
                continue                     # déjà joué
            chaines, clair = p.diffuseur(sport)
            p.ajouter(sport, nom, f"{m['dom']} – {m['ext']}", m["dt"], chaines, clair, heure_connue=m["heure"],
                      equipes=[m["dom"], m["ext"]], cle=f"tsdb-{m['id']}",
                      details={"tour": f"{m['journee']}e journée", **({"ou": {"site": m["salle"]}} if m["salle"] else {})})
    if erreurs:
        raise RuntimeError(" ; ".join(erreurs))


def res_ligues_fr(r, p: Programme, debut, fin):
    for sport, (_, nom, _, _) in LIGUES_FR.items():
        try:
            matchs = tsdb_matchs(sport)
        except Exception:
            continue                         # déjà signalé par ligues_fr
        hist = {}
        for m in sorted(matchs, key=lambda x: x["dt"]):
            if m["sd"] in (None, "") or m["se"] in (None, ""):
                continue
            a, b = int(m["sd"]), int(m["se"])
            for eq, moi, lui in ((m["dom"], a, b), (m["ext"], b, a)):
                hist.setdefault(eq, []).append("V" if moi > lui else "N" if moi == lui else "D")
            if debut <= m["dt"] < fin:
                gagnant = m["dom"] if a > b else m["ext"] if b > a else "Match nul"
                ecart = abs(a - b)
                serre = {"betclic_elite": 5, "starligue": 2, "prod2": 7, "magnus": 1}[sport]
                r.ajouter(sport, nom, f"{m['dom']} – {m['ext']}", m["dt"], f"{a} – {b}", gagnant,
                          equipes=[m["dom"], m["ext"]], cle=f"tsdb-{m['id']}",
                          details={"tour": f"{m['journee']}e journée", **({"suspense": ["Match serré"]} if ecart <= serre else {})})
        if hist:
            r.formes[sport] = {k: "".join(v[-5:]) for k, v in hist.items()}


def calendrier_manuel(p: Programme, debut, fin, sports_actifs):
    tz = ZoneInfo(p.config.get("fuseau_horaire", "Europe/Paris"))
    equipes_l3, equipes_hand = set(), set()
    with open(DOSSIER / "calendrier_manuel.csv", encoding="utf-8", newline="") as f:
        for l in csv.DictReader(f, delimiter=";"):
            sport = l["sport"].strip()
            equipes = [e.strip() for e in l["equipes"].split("|") if e.strip()]
            if sport == "ligue3":
                equipes_l3.update(equipes)
            if sport == "hand_ldc":
                equipes_hand.update(e for e in equipes if e in ("Paris Saint-Germain", "Nantes"))
            if sport not in sports_actifs:
                continue
            if (sport, l["date"].strip()) in p.__dict__.get("couverts", set()):
                continue          # jour deja couvert par la source officielle (FIS) avec les vrais horaires
            heure = (l.get("heure_paris") or "").strip()
            local = datetime.fromisoformat(f"{l['date']}T{heure or '00:00'}").replace(tzinfo=tz)
            dt = local.astimezone(timezone.utc)
            if not (debut - timedelta(hours=24) <= dt < fin):
                continue
            duree = int((l.get("duree") or "0").strip() or 0)     # minutes ; vide = un seul match
            if heure and dt + timedelta(minutes=duree) < debut:
                continue
            p.ajouter(sport, l["competition"], l["titre"], dt,
                      [c.strip() for c in l["chaines"].split("|") if c.strip()], l["en_clair"].strip() == "1",
                      heure_connue=bool(heure), type_="match" if sport in SPORTS_A_MATCHS else "course",
                      equipes=equipes, details={"genre": l.get("genre", ""), "note": l.get("note", ""),
                               "niveau": (l.get("niveau") or "").strip(), **({"duree": duree} if duree else {})})
    p.listes["ligue3"] = sorted(equipes_l3, key=normaliser)
    p.listes["hand_ldc"] = sorted(equipes_hand, key=normaliser)


# --------------------------------------------------------------------------- #
# Programme principal
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# RESULTATS des 7 derniers jours (onglet « Résultats » de la page)
# Meme filtrage que le programme : la page ne montre que les equipes / joueurs suivis,
# et cache les scores derriere « Voir le score » en mode sans spoil.
# --------------------------------------------------------------------------- #

class Resultats:
    def __init__(self):
        self.liste: list[dict] = []
        self.vus: set[str] = set()
        self.classements: dict = {}    # {sport: {"nom", "saison", "groupes": [{"nom", "equipes": [...]}]}}
        self.formes: dict = {}         # {sport: {equipe: "VNDVV"}} du plus ancien au plus recent

    def ajouter(self, sport, competition, titre, date_utc, score="", gagnant="", lignes=None,
                equipes=None, joueurs=None, details=None, cle=None):
        rid = f"res:{sport}:{cle or titre}:{date_utc.date().isoformat()}"
        if rid in self.vus:
            return
        self.vus.add(rid)
        self.liste.append({"id": rid, "sport": sport, "competition": competition, "titre": titre,
                           "date_utc": date_utc.isoformat(), "score": score, "gagnant": gagnant,
                           "lignes": lignes or [], "equipes": equipes or [], "joueurs": joueurs or [],
                           "details": details or {}})


def espn_termine(comp) -> bool:
    return bool(((comp.get("status") or {}).get("type") or {}).get("completed"))


def espn_score(comp, traduire=None):
    """(domicile, exterieur, score, gagnant) d'un match ESPN termine."""
    t = traduire or (lambda x: x)
    c = {x.get("homeAway"): x for x in comp.get("competitors", [])}
    dom, ext = c.get("home", {}), c.get("away", {})
    nd, ne = t(dom.get("team", {}).get("displayName", "?")), t(ext.get("team", {}).get("displayName", "?"))
    sd, se = dom.get("score"), ext.get("score")
    sd = sd.get("displayValue") if isinstance(sd, dict) else sd
    se = se.get("displayValue") if isinstance(se, dict) else se
    gagnant = nd if dom.get("winner") else ne if ext.get("winner") else "Match nul"
    tab = ""
    if dom.get("shootoutScore") is not None and ext.get("shootoutScore") is not None:
        tab = f" (t.a.b. {dom.get('shootoutScore')}-{ext.get('shootoutScore')})"
    return nd, ne, f"{sd} – {se}{tab}", gagnant


def espn_extras(code: str, comp: dict, score: str) -> dict:
    """Buteurs, cartons rouges, essais, meilleurs marqueurs et note de suspense d'un match ESPN termine."""
    out = {}
    cotes = {x.get("team", {}).get("id"): (0 if x.get("homeAway") == "home" else 1) for x in comp.get("competitors", [])}
    nom = lambda d: ((d.get("athletesInvolved") or [{}])[0].get("shortName")
                     or (d.get("athletesInvolved") or [{}])[0].get("displayName") or "")
    mins = lambda d: (d.get("clock") or {}).get("displayValue", "")
    if code.startswith("soccer/"):
        buts, rouges = [], []
        for d in comp.get("details") or []:
            if d.get("shootout"):
                continue
            if d.get("scoringPlay"):
                cote = cotes.get((d.get("team") or {}).get("id"), 0)
                buts.append({"c": cote, "n": nom(d), "m": mins(d),
                             "t": "csc" if d.get("ownGoal") else "pen" if d.get("penaltyKick") else ""})
            elif d.get("redCard"):
                rouges.append({"c": cotes.get((d.get("team") or {}).get("id"), 0), "n": nom(d), "m": mins(d)})
        if buts: out["buteurs"] = buts
        if rouges: out["rouges"] = rouges
    elif code.startswith("rugby/"):
        essais = [{"c": cotes.get((d.get("team") or {}).get("id"), 0), "n": nom(d), "m": mins(d)}
                  for d in comp.get("details") or [] if ((d.get("type") or {}).get("text") or "").lower() == "try"]
        if essais: out["essais"] = essais
    elif code.startswith("basketball/"):
        lead = []
        for x in sorted(comp.get("competitors", []), key=lambda x: 0 if x.get("homeAway") == "home" else 1):
            for cat in x.get("leaders") or []:
                if cat.get("name") == "points" and cat.get("leaders"):
                    l = cat["leaders"][0]
                    lead.append({"c": 0 if x.get("homeAway") == "home" else 1,
                                 "n": (l.get("athlete") or {}).get("shortName") or "", "v": f"{l.get('displayValue')} pts"})
        if lead: out["leaders"] = lead
    # note de suspense (affichable en mode sans spoil : elle ne dit pas qui a gagne)
    m = re.match(r"\s*(\d+)\s*–\s*(\d+)", score or "")
    detail = (((comp.get("status") or {}).get("type") or {}).get("detail") or "")
    if m:
        a, b = int(m.group(1)), int(m.group(2)); ecart, total = abs(a - b), a + b
        notes = []
        if code.startswith("soccer/"):
            tard = any(re.match(r"(8[5-9]|9\d|1[01]\d)", x["m"]) for x in out.get("buteurs", []))
            if "t.a.b" in score: notes.append("Tirs au but")
            elif ecart <= 1 and tard: notes.append("Dénouement tardif")
            elif ecart <= 1: notes.append("Match serré")
            if total >= 5: notes.append("Festival de buts")
            if out.get("rouges"): notes.append("Carton rouge")
        elif code.startswith("basketball/"):
            if len((comp.get("competitors") or [{}])[0].get("linescores") or []) > 4: notes.append("Prolongation")
            elif ecart <= 5: notes.append("Match serré")
            elif ecart >= 20: notes.append("Match à sens unique")
        elif code.startswith("rugby/"):
            notes.append("Match serré" if ecart <= 7 else "Match à sens unique" if ecart >= 25 else "")
        elif code.startswith("hockey/") or code.startswith("football/"):
            if "OT" in detail or "SO" in detail: notes.append("Prolongation")
            elif ecart <= 1 if code.startswith("hockey/") else ecart <= 7: notes.append("Match serré")
        notes = [n for n in notes if n]
        if notes: out["suspense"] = notes
    return out


def formes_ligue(donnees_par_mois: list[dict]) -> dict:
    """{equipe: "VNDVV"} sur les 5 derniers matchs termines, du plus ancien au plus recent."""
    matchs = []
    for donnees in donnees_par_mois:
        for ev in donnees.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            if espn_termine(comp):
                matchs.append((ev.get("date") or "", comp))
    hist = {}
    for _, comp in sorted(matchs, key=lambda x: x[0]):
        cs = comp.get("competitors") or []
        if len(cs) != 2:
            continue
        nul = not any(x.get("winner") for x in cs)
        for x in cs:
            n = x.get("team", {}).get("displayName")
            if n:
                hist.setdefault(n, []).append("N" if nul else "V" if x.get("winner") else "D")
    return {n: "".join(h[-5:]) for n, h in hist.items()}


def res_ligues(r: Resultats, p: Programme, debut, fin):
    for sport, (code, nom, decoupage) in LIGUES.items():
        francais = clubs_francais() if sport in SEULEMENT_CLUBS_FRANCAIS else None
        lus = []
        pers = periodes(debut, fin, decoupage)
        if decoupage == "mois" and sport in FORMES:      # mois precedent : 5 derniers matchs de chaque equipe
            pers = mois_entre(debut - timedelta(days=35), debut - timedelta(days=35)) + [x for x in pers]
        for periode in dict.fromkeys(pers):
            try:
                donnees = lire_json_url(f"{ESPN}/{code}/scoreboard?dates={periode}") or {}
            except urllib.error.URLError:
                continue
            lus.append(donnees)
            for ev in donnees.get("events", []):
                comp = (ev.get("competitions") or [{}])[0]
                dt = parse_utc(ev.get("date"))
                if not dt or not (debut <= dt < fin) or not espn_termine(comp):
                    continue
                dom, ext, score, gagnant = espn_score(comp)
                if francais is not None and not ({dom, ext} & francais):
                    continue
                r.ajouter(sport, nom, f"{dom} – {ext}", dt, score, gagnant, equipes=[dom, ext], cle=ev.get("id"),
                          details={"ou": lieu_espn(comp), **espn_extras(code, comp, score)})
        if sport in FORMES and lus:
            r.formes[sport] = formes_ligue(lus)


# forme (5 derniers matchs) calculee depuis les scoreboards mensuels
FORMES = {"ligue1", "ligue2", "premier_league", "liga", "serie_a", "bundesliga", "top14", "foot_fem", "champions_cup"}
# classements ESPN (le Top 14 n'y est pas a jour : on ne le prend pas)
CLASSEMENTS = {"ligue1": "soccer/fra.1", "ligue2": "soccer/fra.2", "premier_league": "soccer/eng.1",
               "liga": "soccer/esp.1", "serie_a": "soccer/ita.1", "bundesliga": "soccer/ger.1",
               "foot_fem": "soccer/fra.w.1", "nba": "basketball/nba", "nhl": "hockey/nhl",
               "ldc": "soccer/uefa.champions", "europa": "soccer/uefa.europa", "conference": "soccer/uefa.europa.conf",
               "ldc_fem": "soccer/uefa.wchampions"}


def res_classements(r: Resultats, p: Programme, debut, fin):
    annee = fin.year if fin.month >= 7 else fin.year - 1        # saison 2026-27 -> 2026 ou 2027 selon la ligue
    for sport, code in CLASSEMENTS.items():
        try:
            data = lire_json_url(f"https://site.api.espn.com/apis/v2/sports/{code}/standings") or {}
        except urllib.error.URLError:
            continue
        groupes = []
        for g in data.get("children") or [data]:
            st = g.get("standings") or {}
            saison = str(st.get("seasonDisplayName") or (data.get("season") or {}).get("displayName") or "")
            if str(annee) not in saison and str(annee + 1) not in saison:
                continue                                    # classement d'une ancienne saison
            lignes = []
            for i, e in enumerate(st.get("entries") or []):
                v = {x.get("name"): x.get("displayValue") for x in e.get("stats") or []}
                lignes.append({"equipe": (e.get("team") or {}).get("displayName", "?"),
                               "rang": int(v.get("rank") or v.get("playoffSeed") or i + 1),
                               "j": v.get("gamesPlayed") or "", "pts": v.get("points") if code.startswith(("soccer", "hockey")) else "",
                               "diff": v.get("pointDifferential") or v.get("differential") or "",
                               "bilan": v.get("overall") or "", "pct": v.get("winPercent") or "", "serie": v.get("streak") or ""})
            lignes.sort(key=lambda x: x["rang"])
            if lignes:
                nom_g = {"Eastern Conference": "Conférence Est", "Western Conference": "Conférence Ouest"}.get(g.get("name"), "")
                groupes.append({"nom": nom_g if len(data.get("children") or []) > 1 else "", "equipes": lignes})
        if groupes:
            r.classements[sport] = {"nom": LIGUES.get(sport, ("", sport))[1], "groupes": groupes}


def res_bleus(r: Resultats, p: Programme, debut, fin):
    for code, nom, sport, genre in ([(c, n, "foot_edf", g) for c, n, g in LIGUES_BLEUS]
                                    + [("rugby/164205", "Coupe du monde de rugby 2027", "rugby", "hommes")]):
        for periode in mois_entre(debut, fin):
            try:
                donnees = lire_json_url(f"{ESPN}/{code}/scoreboard?dates={periode}") or {}
            except urllib.error.URLError:
                continue
            for ev in donnees.get("events", []):
                comp = (ev.get("competitions") or [{}])[0]
                dt = parse_utc(ev.get("date"))
                noms = [x.get("team", {}).get("displayName") for x in comp.get("competitors", [])]
                if "France" not in noms or not dt or not (debut <= dt < fin) or not espn_termine(comp):
                    continue
                dom, ext, score, gagnant = espn_score(comp, lambda x: PAYS_FR.get(x, x))
                r.ajouter(sport, nom, f"{dom} – {ext}", dt, score, gagnant, equipes=[dom, ext],
                          details={"genre": genre, "ou": lieu_espn(comp), **espn_extras(code, comp, score)}, cle=ev.get("id"))


def res_tennis(r: Resultats, p: Programme, debut, fin):
    cfg = p.config["tennis"]
    for circuit in ("atp", "wta"):
        for m in mois_entre(debut, fin):
            donnees = lire_json_url(f"{ESPN}/tennis/{circuit}/scoreboard?dates={m}") or {}
            for ev in donnees.get("events", []):
                niveau = niveau_tournoi(ev, circuit, cfg)
                if not niveau:
                    continue
                nom = NOMS_FR_TOURNOIS.get(ev.get("name"), ev.get("name"))
                for g in ev.get("groupings", []):
                    if "singles" not in ((g.get("grouping") or {}).get("slug", "")):
                        continue
                    for match in g.get("competitions", []):
                        dt = parse_utc(match.get("date") or match.get("startDate"))
                        etat = (match.get("status") or {}).get("type", {}).get("name", "")
                        if not dt or not (debut <= dt < fin) or etat not in ("STATUS_FINAL", "STATUS_RETIRED", "STATUS_WALKOVER"):
                            continue
                        joueurs, sets, gagnant = [], [], ""
                        for c in match.get("competitors", []):
                            a = c.get("athlete") or {}
                            joueurs.append({"nom": a.get("displayName", "?"), "pays": (a.get("flag") or {}).get("alt", ""),
                                            "circuit": circuit})
                            sets.append([str(int(float(x.get("value")))) for x in c.get("linescores") or []
                                         if x.get("value") is not None])
                            if c.get("winner"):
                                gagnant = a.get("displayName", "")
                        if len(joueurs) < 2:
                            continue
                        score = " ".join(f"{a}-{b}" for a, b in zip(sets[0], sets[1]))
                        if etat == "STATUS_RETIRED":
                            score += " (abandon)"
                        elif etat == "STATUS_WALKOVER":
                            score = "forfait"
                        r.ajouter("tennis", nom, f"{joueurs[0]['nom']} – {joueurs[1]['nom']}", dt, score, gagnant,
                                  joueurs=joueurs, cle=match.get("id"),
                                  details={"niveau": niveau, "tour": (match.get("round") or {}).get("displayName", ""),
                                           "tableau": "Femmes" if circuit == "wta" else "Hommes"})


def rang_fr(n) -> str:
    n = int(n)
    return "1er" if n == 1 else f"{n}e"


def res_f1_jolpica(r: Resultats, p: Programme, debut, fin):
    for annee in sorted({debut.year, fin.year}):
        donnees = lire_json_url(f"https://api.jolpi.ca/ergast/f1/{annee}/results.json?limit=100&offset=0") or {}
        courses = donnees.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        # l'API pagine par ligne de resultat : on redemande les dernieres manches si besoin
        total = int(donnees.get("MRData", {}).get("total", 0) or 0)
        if total > 100:
            donnees = lire_json_url(f"https://api.jolpi.ca/ergast/f1/{annee}/results.json?limit=100&offset={total - 100}") or {}
            courses = donnees.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        for gp in courses:
            dt = parse_utc(f"{gp.get('date')}T{gp.get('time', '12:00:00Z')}")
            res = gp.get("Results") or []
            if not dt or not (debut <= dt < fin) or len(res) < 3:
                continue
            def pilote(x):
                return f"{x['Driver'].get('givenName', '')} {x['Driver'].get('familyName', '')}".strip()
            lignes = [f"{['🥇', '🥈', '🥉'][i]} {pilote(x)} ({x.get('Constructor', {}).get('name', '')})"
                      for i, x in enumerate(res[:3])]
            fr = [f"🇫🇷 {pilote(x)} : {rang_fr(x['position'])}" for x in res
                  if x["Driver"].get("nationality") == "French" and int(x["position"]) > 3]
            r.ajouter("f1", "Formule 1", f"{gp.get('raceName', 'Grand Prix')} — Course", dt,
                      gagnant=pilote(res[0]), lignes=lignes + fr, cle=f"{annee}-{gp.get('round')}")


def res_f1_espn(r: Resultats, p: Programme, debut, fin):
    for m in mois_entre(debut, fin):
        for ev in (lire_json_url(f"{ESPN}/racing/f1/scoreboard?dates={m}") or {}).get("events", []):
            for c in ev.get("competitions", []):
                if (c.get("type") or {}).get("abbreviation") != "Race":
                    continue
                dt = parse_utc(c.get("date"))
                if not dt or not (debut <= dt < fin) or not ((c.get("status") or {}).get("type") or {}).get("completed"):
                    continue
                cl = sorted([x for x in c.get("competitors", []) if x.get("order")], key=lambda x: int(x["order"]))
                if len(cl) < 3:
                    continue
                nom = lambda x: (x.get("athlete") or {}).get("displayName", "?")
                lignes = [f"{['🥇', '🥈', '🥉'][i]} {nom(x)}" for i, x in enumerate(cl[:3])]
                lignes += [f"🇫🇷 {nom(x)} : {rang_fr(x['order'])}" for x in cl[3:]
                           if ((x.get("athlete") or {}).get("flag") or {}).get("alt") == "France"]
                r.ajouter("f1", "Formule 1", f"{nom_gp(ev.get('name') or 'Grand Prix')} — Course", dt,
                          gagnant=nom(cl[0]), lignes=lignes, cle=f"espn-{c.get('id')}")


def res_f1(r: Resultats, p: Programme, debut, fin):
    avant = len(r.liste)
    try:
        res_f1_jolpica(r, p, debut, fin)
    except Exception as e:
        print("Resultats F1 : Jolpica indisponible, secours ESPN", e)
    if len(r.liste) == avant:
        res_f1_espn(r, p, debut, fin)


def res_euroligue(r: Resultats, p: Programme, debut, fin):
    francais = set(p.config["diffuseurs"].get("euroligue", {}).get("clubs_francais", []))
    saison = debut.year if debut.month >= 8 else debut.year - 1
    url = ("https://feeds.incrowdsports.com/provider/euroleague-feeds/v2/competitions/E/seasons/"
           f"E{saison}/games?limit=500")
    for g in (lire_json_url(url) or {}).get("data", []):
        h, a = g.get("home") or {}, g.get("away") or {}
        dom, ext = h.get("name", "?"), a.get("name", "?")
        dt = parse_utc(g.get("date"))
        if not ({dom, ext} & francais) or not dt or not (debut <= dt < fin):
            continue
        sd, se = h.get("score"), a.get("score")
        if sd in (None, "") or se in (None, "") or str(g.get("status", "")).lower() != "result":
            continue
        if int(sd) == 0 and int(se) == 0:
            continue
        gagnant = dom if int(sd) > int(se) else ext
        r.ajouter("euroligue", "Euroligue", f"{dom} – {ext}", dt, f"{sd} – {se}", gagnant,
                  equipes=[dom, ext], cle=g.get("identifier"))


def res_lol(r: Resultats, p: Programme, debut, fin):
    conds = " OR ".join(c for _, c in LOL_LIGUES)
    fmt = "%Y-%m-%d %H:%M:%S"
    where = (f'DateTime_UTC >= "{debut:{fmt}}" AND DateTime_UTC < "{fin:{fmt}}" AND ({conds}) '
             'AND OverviewPage NOT LIKE "%Showmatch%" AND Winner IS NOT NULL')
    for m in lol_requete(where, "Team1,Team2,Team1Score,Team2Score,Winner,DateTime_UTC,OverviewPage,MatchId"):
        t1, t2 = (m.get("Team1") or "TBD").strip(), (m.get("Team2") or "TBD").strip()
        dt = parse_utc((m.get("DateTime UTC") or "").replace(" ", "T") + "Z")
        if "TBD" in (t1, t2) or not dt or str(m.get("Winner")) not in ("1", "2"):
            continue
        page = m.get("OverviewPage") or ""
        r.ajouter("lol", lol_competition(page), f"{t1} – {t2}", dt,
                  f"{m.get('Team1Score') or 0} – {m.get('Team2Score') or 0}",
                  t1 if str(m.get("Winner")) == "1" else t2, equipes=[t1, t2],
                  cle=m.get("MatchId") or f"{t1}-{t2}", details={"niveau": lol_ligue(page)})


def res_natation(r: Resultats, p: Programme, debut, fin):
    fmt = "%Y-%m-%dT%H:%M:%S%%2B00:00"
    url = (f"{WA_API}/competitions?pageSize=50&venueDateFrom={(debut - timedelta(days=10)):{fmt}}"
           f"&venueDateTo={fin:{fmt}}&disciplines=SW&group=FINA&sort=dateFrom,asc")
    for c in (lire_json_url(url) or {}).get("content", []):
        info = wa_competition(c.get("name") or "")
        if not info:
            continue
        nom_compet, niveau = info
        evts = lire_json_url(f"{WA_API}/competitions/{c['id']}/events") or {}
        ville = VILLES_FR.get(evts.get("City") or "", evts.get("City") or "")
        for sport in evts.get("Sports", []):
            for disc in sport.get("DisciplineList", []):
                detail = lire_json_url(f"{WA_API}/events/{disc['Id']}") or {}
                relais = "Relay" in (disc.get("DisciplineName") or "")
                epreuve = wa_epreuve(disc.get("DisciplineName") or "")
                # finale (ou finales « au temps » en plusieurs series) : Rank = classement general
                finales = [h for h in detail.get("Heats", []) if not h.get("IsSummary")
                           and wa_phase(h.get("Name") or "", h.get("PhaseName") or "").startswith("Finale")]
                if not finales:
                    continue
                dates = [parse_utc((h.get("UtcDateTime") or "") + ("" if (h.get("UtcDateTime") or "").endswith("Z") else "Z"))
                         for h in finales]
                if any(d is None for d in dates):
                    continue
                dt = max(dates)
                tous = [x for h in finales for x in h.get("Results") or []]
                if not (debut <= dt < fin) or not all(any(x.get("Time") for x in h.get("Results") or []) for h in finales):
                    continue

                def nom(x):
                    if relais:
                        return x.get("TeamName") or x.get("NAT") or "?"
                    return f"{(x.get('FirstName') or '').strip()} {(x.get('LastName') or '').strip().title()}".strip()
                meilleurs = {}
                for x in tous:
                    if x.get("Time") and str(x.get("Rank") or "").isdigit():
                        k = nom(x) + (x.get("NAT") or "")
                        if k not in meilleurs or int(x["Rank"]) < int(meilleurs[k]["Rank"]):
                            meilleurs[k] = x
                res = sorted(meilleurs.values(), key=lambda x: int(x["Rank"]))
                if not res or int(res[0]["Rank"]) != 1:
                    continue
                med = {1: "🥇", 2: "🥈", 3: "🥉"}
                lignes = [f"{med[int(x['Rank'])]} {nom(x)}{'' if nom(x) == x.get('NAT') else ' (' + x.get('NAT', '') + ')'} {x['Time']}"
                          for x in res if int(x["Rank"]) <= 3]
                fr = [x for x in res if x.get("NAT") == "FRA"]
                lignes += [f"🇫🇷 {nom(x) if not relais else 'France'} : {rang_fr(x['Rank'])} en {x['Time']}"
                           for x in fr if int(x["Rank"]) > 3]
                athletes = ["France (relais)"] if relais and fr else [nom(x) for x in fr]
                r.ajouter("natation", nom_compet, f"{ville + ' — ' if ville else ''}{epreuve}", dt,
                          gagnant=nom(res[0]), lignes=lignes, equipes=athletes, cle=f"wa-{disc['Id']}",
                          details={"niveau": niveau, "detail": True, "athletes": athletes, "engages": athletes})


def fis_classement(html: str):
    """[(rang, nom, nation)] d'une page de resultats FIS."""
    sortie = []
    for bloc in re.findall(r'<a class="table-row"[\s\S]*?</a>', html):
        rang = re.search(r'justify-right pr-1 bold">\s*(\d+)\s*<', bloc)
        nom = re.search(r'athlete-name">\s*([^<]+?)\s*<', bloc)
        nat = re.search(r'country__name-short">\s*([A-Z]{3})', bloc)
        ecart = re.search(r'g-xs-5 justify-right bold">\s*(\+[\d:.,]+)', bloc)
        if not (rang and nom):
            continue
        mots = nom.group(1).replace("&#39;", "'").split()
        famille = [w for w in mots if w.isupper() and len(w) > 1] or mots[:1]
        prenom = " ".join(w for w in mots if w not in famille)
        sortie.append((int(rang.group(1)), f"{prenom} {' '.join(w.title() for w in famille)}".strip(),
                       nat.group(1) if nat else "", ecart.group(1) if ecart else ""))
    return sortie


def res_fis(r: Resultats, p: Programme, debut, fin):
    saison = debut.year + 1 if debut.month >= 7 else debut.year
    for code, (sport, nom_sport) in FIS_SECTEURS.items():
        vus = set()
        for categorie, nom_compet in (("WC", f"Coupe du monde de {nom_sport}"), ("WSC", f"Mondiaux de {nom_sport}")):
            page = lire_json_texte(f"{FIS}/calendar-results.html?sectorcode={code}&seasoncode={saison}&categorycode={categorie}")
            for bloc in page.split('class="table-row')[1:]:
                m = re.search(r"eventid=(\d+)", bloc)
                if not m or m.group(1) in vus:
                    continue
                texte = sans_balises('<div class="' + bloc)
                dates = fis_dates(texte)
                if not dates or dates[1] < debut.date() or dates[0] > fin.date():
                    continue
                vus.add(m.group(1))
                lieu = re.search(r"\d{4}\s+(?:live\s+[\d\-]+\s*\w{3}(?:\s*\d{4})?(?:-[\d]+\s*\w{3})?\s+\d{4}\s+)?(.+?)\s+(?:WC|WSC)\b", texte)
                lieu = FIS_LIEUX.get(lieu.group(1).strip(), lieu.group(1).strip()) if lieu else ""
                details = lire_json_texte(f"{FIS}/event-details.html?sectorcode={code}&eventid={m.group(1)}&seasoncode={saison}")
                for course in details.split('class="table-row reset-padding')[1:]:
                    isos = re.findall(r'data-iso-date="([^"]+)"', course)
                    raceid = re.search(r"raceid=(\d+)", course)
                    t = sans_balises('<div class="' + course)
                    cat = re.search(r"\b(WC|WSC|QUA|SPWQ|TRA|TCS|NC|COC)\s+(M|W|X|A|L)\b", t)
                    disc = re.search(r'class="clip">\s*([^<]+?)\s*<', course)
                    if not isos or not raceid or not cat or cat.group(1) not in ("WC", "WSC", "TCS"):
                        continue
                    if disc and re.search(r"Qualification|Training", disc.group(1)):
                        continue
                    dt = parse_utc(isos[0])
                    if not dt or not (debut <= dt < fin - timedelta(hours=2)):
                        continue
                    classement = fis_classement(lire_json_texte(f"{FIS}/results.html?sectorcode={code}&raceid={raceid.group(1)}"))
                    if len(classement) < 3:
                        continue
                    genre = FIS_GENRE.get(cat.group(2), "")
                    epreuve = fis_epreuve(disc.group(1)) if disc else nom_sport
                    ec = lambda e: f" à {e}" if e else ""
                    lignes = [f"{['🥇', '🥈', '🥉'][i]} {n} ({nat}){ec(e) if i else ''}" for i, (_, n, nat, e) in enumerate(classement[:3])]
                    lignes += [f"🇫🇷 {n} : {rang_fr(rg)}{ec(e)}" for rg, n, nat, e in classement if nat == "FRA" and rg > 3][:6]
                    r.ajouter(sport, nom_compet, f"{lieu} — {epreuve} {genre}".strip(" —"), dt,
                              gagnant=classement[0][1], lignes=lignes, cle=f"fis-{raceid.group(1)}",
                              details={"genre": genre})


def res_top14_classement(r: Resultats, p: Programme, debut, fin):
    """Classement du Top 14 calculé depuis les scores de la saison (celui d'ESPN est périmé).
    4 pts la victoire, 2 le nul ; bonus offensif : 3 essais de plus que l'adversaire ; bonus défensif : défaite de 5 pts ou moins."""
    code = LIGUES["top14"][0]
    an = fin.year if fin.month >= 7 else fin.year - 1
    tab = {}
    for periode in mois_entre(datetime(an, 8, 1, tzinfo=timezone.utc), fin):
        try:
            donnees = lire_json_url(f"{ESPN}/{code}/scoreboard?dates={periode}") or {}
        except urllib.error.URLError:
            continue
        for ev in donnees.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            if not espn_termine(comp) or len(cs) != 2 or re.search(r"barrage|demi|finale|play", str(comp.get("notes") or ""), re.I):
                continue
            essais = {x.get("team", {}).get("id"): 0 for x in cs}
            for d in comp.get("details") or []:
                if "try" in ((d.get("type") or {}).get("text") or "").lower():
                    tid = (d.get("team") or {}).get("id")
                    if tid in essais:
                        essais[tid] += 1
            sc = []
            for x in cs:
                v = x.get("score"); v = v.get("displayValue") if isinstance(v, dict) else v
                sc.append(int(float(v or 0)))
            for i, x in enumerate(cs):
                n = x.get("team", {}).get("displayName", "?")
                t = tab.setdefault(n, {"equipe": n, "j": 0, "v": 0, "nul": 0, "d": 0, "pour": 0, "contre": 0, "bonus": 0, "pts": 0})
                moi, lui = sc[i], sc[1 - i]
                e_moi, e_lui = essais[x.get("team", {}).get("id")], essais[cs[1 - i].get("team", {}).get("id")]
                t["j"] += 1; t["pour"] += moi; t["contre"] += lui
                if moi > lui:
                    t["v"] += 1; t["pts"] += 4
                    if e_moi - e_lui >= 3: t["bonus"] += 1; t["pts"] += 1
                elif moi == lui:
                    t["nul"] += 1; t["pts"] += 2
                else:
                    t["d"] += 1
                    if lui - moi <= 5: t["bonus"] += 1; t["pts"] += 1
    if len(tab) < 10:
        return
    lignes = sorted(tab.values(), key=lambda t: (-t["pts"], -(t["pour"] - t["contre"]), -t["pour"]))
    r.classements["top14"] = {"nom": "Top 14", "calcule": True, "groupes": [{"nom": "", "equipes": [
        {"equipe": t["equipe"], "rang": i, "j": str(t["j"]), "pts": str(t["pts"]), "diff": f"{t['pour'] - t['contre']:+d}",
         "bilan": f"{t['v']}-{t['nul']}-{t['d']}", "pct": "", "serie": ""} for i, t in enumerate(lignes, 1)]}]}


SOURCES_RESULTATS = [("Résultats foot / rugby / NBA", res_ligues), ("Classements", res_classements),
                     ("Classement Top 14", res_top14_classement), ("Résultats des Bleus", res_bleus),
                     ("Résultats tennis", res_tennis), ("Résultats F1", res_f1),
                     ("Résultats Euroligue", res_euroligue), ("Résultats LoL", res_lol),
                     ("Résultats natation", res_natation), ("Résultats ski", res_fis)]
JOURS_RESULTATS = 7


# --------------------------------------------------------------------------- #
# E-sport CS2, Valorant, Rocket League - Liquipedia (API MediaWiki, sans cle)
# Regles Liquipedia : User-Agent identifiable, gzip, 1 requete « parse » / 30 s,
# pas de lecture des pages HTML. Donnees sous licence CC-BY-SA 3.0.
# --------------------------------------------------------------------------- #

LIQUI_UA = "AppliSport/1.0 (https://github.com/baptisteganne85-sudo/appli-sport)"
# cle du sport -> (wiki Liquipedia, nom, mots des grands tournois)
ESPORTS = {
    "cs2": ("counterstrike", "Counter-Strike 2",
            ["major", "iem ", "intel extreme", "blast", "esl pro league", "esports world cup", "pgl"]),
    "valorant": ("valorant", "Valorant", ["vct", "champions", "masters", "esports world cup"]),
    "rocketleague": ("rocketleague", "Rocket League", ["rlcs", "esports world cup"]),
    # ajoutés le 18/12/2026
    "dota2": ("dota2", "Dota 2", ["the international", "riyadh", "dreamleague", "esl one", "pgl", "blast slam", "esports world cup"]),
    "r6": ("rainbowsix", "Rainbow Six Siege", ["six invitational", "major", "blast r6", "esports world cup"]),
    "overwatch": ("overwatch", "Overwatch", ["owcs", "world finals", "esports world cup"]),
    "trackmania": ("trackmania", "Trackmania", ["world cup", "tmwt", "world tour", "esports world cup"]),
    "eafc": ("easportsfc", "EA Sports FC", ["fc pro", "echampions", "world championship", "esports world cup"]),
    "fighting": ("fighters", "Jeux de combat", ["evo", "capcom cup", "tekken world tour", "esports world cup"]),
    "fortnite": ("fortnite", "Fortnite", ["fncs", "global championship", "esports world cup"]),
}
ESPORTS_FACULTATIFS = {"dota2", "r6", "overwatch", "trackmania", "eafc", "fighting", "fortnite"}
_LIQUI: dict[str, str] = {}
_LIQUI_DERNIER = [0.0]


def liqui_html(wiki: str) -> str:
    """Page Liquipedia:Matches du wiki (prochains matchs + derniers resultats), lue une fois par passage."""
    if wiki in _LIQUI:
        return _LIQUI[wiki]
    url = (f"https://liquipedia.net/{wiki}/api.php?action=parse&page=Liquipedia:Matches"
           "&format=json&prop=text&formatversion=2")
    if CACHE is not None:
        data = lire_json_url(url) or {}
    else:
        import gzip
        import time
        attente = 31 - (time.time() - _LIQUI_DERNIER[0])
        if attente > 0:
            time.sleep(attente)
        req = urllib.request.Request(url, headers={"User-Agent": LIQUI_UA, "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(req, timeout=40) as rep:
                brut = rep.read()
                if rep.headers.get("Content-Encoding") == "gzip":
                    brut = gzip.decompress(brut)
        finally:
            _LIQUI_DERNIER[0] = time.time()
        data = json.loads(brut.decode("utf-8"))
    _LIQUI[wiki] = (data.get("parse") or {}).get("text") or ""
    if not _LIQUI[wiki]:
        raise RuntimeError(f"Liquipedia {wiki} : page vide")
    return _LIQUI[wiki]


def liqui_matchs(wiki: str) -> tuple[list[dict], list[dict]]:
    """(a venir, termines) : listes de matchs lus dans les cartes du « match ticker »."""
    import html as _html
    texte = liqui_html(wiki)
    i = texte.find('data-match-ticker-type="recent"')
    parts = (texte, "") if i < 0 else (texte[:i], texte[i:])
    sortie = []
    for part in parts:
        matchs = []
        for carte in part.split('class="match-ticker-card" ')[1:]:
            ts = re.search(r'data-match-timestamp="(\d+)"', carte)
            if not ts:
                continue
            m = {"dt": datetime.fromtimestamp(int(ts.group(1)), timezone.utc)}
            ent = re.search(r'</span></span><div>([^<]*)</div></div>', carte)
            m["tour"] = _html.unescape(ent.group(1)).strip() if ent else ""
            adv = re.split(r'match-ticker-card(?:__|&#95;&#95;)opponent(?=[ "])', carte)[1:3]
            m["equipes"], m["scores"], m["gagnant"] = [], [], ""
            for a in adv:
                nom = re.search(r'<div class="team-name">([^<]*)</div>', a)
                nom = _html.unescape(nom.group(1)).strip() if nom else "TBD"
                sc = re.search(r'opponent-score">([^<]*)</div>', a)
                m["equipes"].append(nom)
                m["scores"].append(sc.group(1).strip() if sc else "")
                if a.startswith(" winner"):
                    m["gagnant"] = nom
            tn = re.search(r'match-ticker-card-tournament-name"><a [^>]*>([^<]+)</a>', carte)
            m["tournoi"] = _html.unescape(tn.group(1)).strip() if tn else ""
            st = re.search(r'Special:Stream/(\w+)/([^"#]+)"', carte)
            m["stream"] = (st.group(1), _html.unescape(st.group(2)).replace("_", " ")) if st else None
            mid = re.search(r'Match:ID_([A-Za-z0-9_]+)', carte)
            m["cle"] = mid.group(1) if mid else "-".join(m["equipes"]) + f"-{ts.group(1)}"
            if len(m["equipes"]) == 2:
                matchs.append(m)
        sortie.append(matchs)
    return sortie[0], sortie[1]


def esport_niveau(sport: str, tournoi: str) -> str:
    t = " " + normaliser(tournoi) + " "
    return "top" if any(k in t for k in ESPORTS[sport][2]) else "autres"


def esport_chaines(p: Programme, sport: str, m: dict):
    chaines, clair = p.diffuseur(sport)
    if m.get("stream"):
        site, chaine = m["stream"]
        chaines = [f"{site.capitalize()} ({chaine})"]
    return chaines, clair


def esports(p: Programme, debut, fin):
    erreurs = []
    for sport, (wiki, nom, _) in ESPORTS.items():
        try:
            a_venir, termines = liqui_matchs(wiki)
        except Exception as e:      # un wiki en panne ne bloque pas les autres
            if sport in ESPORTS_FACULTATIFS:
                print(f"(e-sport {nom} : pas de programme lisible : {e})")
            else:
                erreurs.append(f"{nom} : {e}")
            continue
        equipes = set()
        for m in a_venir + termines:
            equipes.update(x for x in m["equipes"] if x != "TBD")
        p.listes[sport] = sorted(equipes, key=normaliser)
        for m in a_venir:
            if not (debut - timedelta(hours=3) <= m["dt"] < fin) or m["equipes"] == ["TBD", "TBD"]:
                continue
            chaines, clair = esport_chaines(p, sport, m)
            t1, t2 = m["equipes"]
            p.ajouter(sport, m["tournoi"] or nom, f"{t1} – {t2}", m["dt"], chaines, clair, equipes=[t1, t2],
                      cle=m["cle"], details={"niveau": esport_niveau(sport, m["tournoi"]), "tour": m["tour"],
                                             "source": "Liquipedia (CC-BY-SA)"})
    if erreurs:
        raise RuntimeError(" ; ".join(erreurs))


def res_esports(r: Resultats, p: Programme, debut, fin):
    for sport, (wiki, nom, _) in ESPORTS.items():
        try:
            _, termines = liqui_matchs(wiki)
        except Exception:
            continue                # deja signale par esports()
        for m in termines:
            if not m["gagnant"] or not (debut <= m["dt"] < fin):
                continue
            t1, t2 = m["equipes"]
            r.ajouter(sport, m["tournoi"] or nom, f"{t1} – {t2}", m["dt"],
                      (f"{m['scores'][0] or 0} – {m['scores'][1] or 0}" if all(re.fullmatch(r"\d*", str(x or "")) for x in m["scores"])
                       else "Forfait"), m["gagnant"], equipes=[t1, t2],
                      cle=m["cle"], details={"niveau": esport_niveau(sport, m["tournoi"]), "tour": m["tour"]})


SOURCES_RESULTATS.append(("Résultats e-sport", res_esports))
SOURCES_RESULTATS.append(("Résultats championnats de France", res_ligues_fr))


# --------------------------------------------------------------------------- #
# Ping-pong - programme officiel WTT (api du site worldtabletennis.com, sans cle)
# Des que WTT publie l'ordre des matchs, chaque match apparait avec son horaire ;
# avant, les lignes saisies a la main (« début », « finales ») restent affichees.
# --------------------------------------------------------------------------- #

WTT_CAL = "https://wtt-web-frontdoor-cthahjeqhbh6aqe3.a01.azurefd.net/websitestaticapifiles/general/{}_eventcalendar.json"
# fichier public mis en cache par le site (le meme que la page « Matches › Scheduled »)
WTT_PROG = "https://wtt-web-frontdoor-cthahjeqhbh6aqe3.a01.azurefd.net/websitecacheddata/{}/schedule/schedule.json"
# type d'evenement WTT -> niveau du filtre de la page
WTT_TYPES = {"WTT Finals": "circuit", "WTT Champions": "circuit", "WTT Grand Smash": "circuit",
             "Singles World Cup": "circuit", "WTTC": "monde", "World Mixed Team Championships": "monde"}
WTT_FUSEAUX = {"hong kong": "Asia/Hong_Kong", "china": "Asia/Shanghai", "macao": "Asia/Macau", "macau": "Asia/Macau",
               "qatar": "Asia/Qatar", "singapore": "Asia/Singapore", "japan": "Asia/Tokyo", "korea": "Asia/Seoul",
               "chinese taipei": "Asia/Taipei", "india": "Asia/Kolkata", "saudi arabia": "Asia/Riyadh",
               "united arab emirates": "Asia/Dubai", "oman": "Asia/Muscat", "kazakhstan": "Asia/Almaty",
               "thailand": "Asia/Bangkok", "malaysia": "Asia/Kuala_Lumpur", "indonesia": "Asia/Jakarta",
               "england": "Europe/London", "great britain": "Europe/London", "france": "Europe/Paris",
               "germany": "Europe/Berlin", "sweden": "Europe/Stockholm", "slovenia": "Europe/Ljubljana",
               "italy": "Europe/Rome", "spain": "Europe/Madrid", "croatia": "Europe/Zagreb",
               "czech republic": "Europe/Prague", "czechia": "Europe/Prague", "poland": "Europe/Warsaw",
               "hungary": "Europe/Budapest", "austria": "Europe/Vienna", "portugal": "Europe/Lisbon",
               "netherlands": "Europe/Amsterdam", "belgium": "Europe/Brussels", "switzerland": "Europe/Zurich",
               "turkey": "Europe/Istanbul", "turkiye": "Europe/Istanbul", "tunisia": "Africa/Tunis",
               "egypt": "Africa/Cairo", "brazil": "America/Sao_Paulo", "mexico": "America/Mexico_City",
               "united states": "America/New_York", "usa": "America/New_York", "australia": "Australia/Sydney"}
WTT_EPREUVES = {"Men's Singles": "Simple messieurs", "Women's Singles": "Simple dames", "Mixed Doubles": "Double mixte",
                "Men's Doubles": "Double messieurs", "Women's Doubles": "Double dames",
                "Men's Teams": "Équipes messieurs", "Women's Teams": "Équipes dames", "Mixed Teams": "Équipes mixtes"}
WTT_TOURS = {"FNL": "Finale", "SFNL": "Demi-finale", "QFNL": "Quart de finale", "8FNL": "8e de finale",
             "16FNL": "16e de finale", "32FNL": "32e de finale", "64FNL": "64e de finale"}
WTT_GRANDS_TOURS = {"FNL", "SFNL", "QFNL", "8FNL"}
WTT_NOM_D_ABORD = {"CHN", "TPE", "HKG", "KOR", "PRK", "MAC"}    # « Wang Chuqin », mais « Felix Lebrun »


def wtt_joueur(a: dict) -> tuple[str, str]:
    d = a.get("Description") or {}
    nom, prenom, pays = (d.get("FamilyName") or "").strip(), (d.get("GivenName") or "").strip(), d.get("Organization") or ""
    nom = nom.title() if nom.isupper() else nom
    return (f"{nom} {prenom}" if pays in WTT_NOM_D_ABORD else f"{prenom} {nom}").strip(), pays


def wtt_camp(start: dict) -> tuple[str, list[str], str]:
    """(libelle court, joueurs, note) d'un camp : « Lebrun » / « Robles/Xiao »."""
    c = start.get("Competitor") or {}
    ath = [wtt_joueur(a) for a in ((c.get("Composition") or {}).get("Athlete") or [])]
    if not ath:
        return "", [], ""
    noms = [n for n, _ in ath]
    court = noms[0] if len(noms) == 1 else "/".join(n.split()[-1] if pays not in WTT_NOM_D_ABORD else n.split()[0]
                                                    for n, pays in ath)
    pays = "/".join(dict.fromkeys(p for _, p in ath if p))
    tds = c.get("Seed")
    note = f"{' / '.join(noms)} ({pays}{f', tête de série {tds}' if tds else ''})"
    return court, noms, note


def wtt_evenements(debut, fin) -> list[dict]:
    vus, sortie = set(), []
    for annee in sorted({debut.year, fin.year}):
        try:
            data = lire_json_url(WTT_CAL.format(annee)) or []
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue            # calendrier de l'annee suivante pas encore publie
            raise RuntimeError(f"calendrier WTT {annee} refusé (HTTP {e.code})") from e
        for r in (data[0].get("rows", []) if data else []):
            niveau = WTT_TYPES.get(r.get("EventType") or "")
            d0, d1 = parse_utc(r.get("StartDateTime")), parse_utc(r.get("EndDateTime"))
            if not niveau or not d0 or not d1 or r.get("EventId") in vus:
                continue
            if d1 + timedelta(days=2) < debut or d0 - timedelta(days=1) > fin:
                continue
            vus.add(r.get("EventId"))
            sortie.append({**r, "niveau": niveau, "d0": d0, "d1": d1})
    return sortie


def wtt_nom_court(nom: str) -> str:
    # « WTT Finals Hong Kong 2026 Presented by Hang Seng Bank » -> « WTT Finals Hong Kong 2026 »
    return re.split(r"\s+(?:Presented|powered|Powered|by)\b", nom)[0].strip()


def wtt_fuseau(ev: dict):
    for txt in (ev.get("Country"), ev.get("City"), ev.get("EventName")):
        t = normaliser(txt or "")
        for cle, tz in WTT_FUSEAUX.items():
            if cle in t:
                return ZoneInfo(tz)
    return None


def pingpong(p: Programme, debut, fin):
    chaines, clair = p.diffuseur("pingpong")
    couverts = p.__dict__.setdefault("couverts", set())
    evs, vides = wtt_evenements(debut, fin), []
    print(f"WTT : tournois dans la fenêtre {[e.get('EventId') for e in evs]}")
    for ev in evs:
        tz = wtt_fuseau(ev)
        if tz is None:
            continue
        try:
            # « ?q=… » comme le fait le site, pour avoir la version de l'heure (et pas une copie ancienne)
            blocs = lire_json_url(WTT_PROG.format(ev["EventId"]) + f"?q={datetime.now(timezone.utc):%Y-%m-%dT%H}") or []
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue            # ordre des matchs pas encore publie : on garde la saisie manuelle
            raise RuntimeError(f"programme du tournoi {ev['EventId']} refusé (HTTP {e.code})") from e
        except ValueError as e:
            raise RuntimeError(f"programme du tournoi {ev['EventId']} illisible (réponse vide ?)") from e
        unites = [u for b in blocs for u in ((b.get("Competition") or {}).get("Unit") or [])]
        if not unites:
            vides.append(str(ev["EventId"]))
            continue                # ordre des matchs pas encore publie : on garde la saisie manuelle
        nom = wtt_nom_court(ev.get("EventName") or "WTT")
        pays_ev = (ev.get("Country") or "").split(",")[0].strip()      # « Hong Kong, China » -> « Hong Kong »
        for mot in (ev.get("City"), pays_ev):                          # « WTT Finals Hong Kong 2026 » -> « WTT Finals »
            if mot:
                nom = nom.replace(mot, "")
        nom = " ".join(re.sub(r"\b20\d\d\b", "", nom).split()) or "WTT"
        jours, par_jour, vus_codes = set(), {}, set()
        for u in unites:
            if u.get("HideStartDate") or not u.get("StartDate"):
                continue
            local = datetime.fromisoformat(u["StartDate"]).replace(tzinfo=tz)
            dt = local.astimezone(timezone.utc)
            jours.add(dt.astimezone(ZoneInfo("Europe/Paris")).date().isoformat())
            # toute la journee reste dans la ligne du jour (matchs deja joues compris) : l'heure de
            # la ligne ne bouge plus au fil de la journee, et rien ne disparait du detail
            if not (debut - timedelta(hours=24) <= dt < fin) or (u.get("ScheduleStatus") or "") in ("Cancelled",):
                continue
            if u.get("Code") in vus_codes:
                continue            # le fichier repete certains matchs pendant le tournoi
            vus_codes.add(u.get("Code"))
            camps = [wtt_camp(s) for s in ((u.get("StartList") or {}).get("Start") or [])][:2]
            francais = any("FRA" in c[2] for c in camps)
            if u.get("Round") not in WTT_GRANDS_TOURS and not francais:
                continue            # gros tableaux : premiers tours seulement avec un(e) Français(e)
            epreuve = WTT_EPREUVES.get(u.get("SubEvent") or "", u.get("SubEvent") or "")
            tour = WTT_TOURS.get(u.get("Round") or "") or next(
                (x.get("Value") for x in u.get("ItemDescription") or [] if x.get("Language") == "ENG"), "")
            if len(camps) == 2 and camps[0][0] and camps[1][0]:
                titre = f"{camps[0][0]} – {camps[1][0]}"
            else:
                titre = f"{epreuve} · {tour} (joueurs à venir)"
            vd = u.get("VenueDescription") or {}
            jour = dt.astimezone(ZoneInfo("Europe/Paris")).date().isoformat()
            par_jour.setdefault(jour, []).append({
                "debut_utc": dt.isoformat(), "titre": titre, "epreuve": epreuve, "tour": tour,
                "table": (vd.get("LocationName") or "").strip(), "joueurs": [c[2] for c in camps if c[2]],
                "francais": francais, "salle": vd.get("VenueName") or ""})
        # une seule ligne par jour (« Hong Kong — WTT Finals », a l'heure du 1er match) ;
        # la liste des matchs avec leurs horaires n'apparait qu'en ouvrant le detail
        for jour, matchs in sorted(par_jour.items()):
            matchs.sort(key=lambda m: m["debut_utc"])
            fr = list(dict.fromkeys(j.split(" (")[0] for m in matchs if m["francais"]
                                    for j in m["joueurs"] if "FRA" in j))
            ville = ev.get("City") or pays_ev
            p.ajouter("pingpong", nom, f"{ville} — {nom}" if ville else nom,
                      datetime.fromisoformat(matchs[0]["debut_utc"]), chaines, clair, type_="course",
                      equipes=fr, cle=f"wtt{ev['EventId']}-{jour}",
                      details={"niveau": ev["niveau"], "matchs": matchs,
                               "note": f"{len(matchs)} match{'s' if len(matchs) > 1 else ''} ("
                                       + ", ".join(e.lower() for e in dict.fromkeys(m["epreuve"] for m in matchs)) + ")"
                                       + (f" · 🇫🇷 {', '.join(fr)}" if fr else ""),
                               "ou": lieu(matchs[0]["salle"], ev.get("City") or "", pays_ev)})
        couverts.update(("pingpong", j) for j in jours)


# --------------------------------------------------------------------------- #
# Resultats biathlon : podiums de la Coupe du monde, lus sur Wikipedia (API MediaWiki).
# L'API officielle de l'IBU demande desormais une authentification (401).
# --------------------------------------------------------------------------- #

WIKI_UA = {"User-Agent": "AppliSport/1.0 (https://github.com/baptisteganne85-sudo/appli-sport)"}
BIATHLON_DISC = {"IND": "Individuel", "SIND": "Individuel court", "SPR": "Sprint", "PUR": "Poursuite", "MSS": "Mass start"}
PAYS_EN_FR = {"France": "France", "Norway": "Norvège", "Sweden": "Suède", "Germany": "Allemagne", "Italy": "Italie",
              "Austria": "Autriche", "Switzerland": "Suisse", "Finland": "Finlande", "United States": "États-Unis",
              "Czech Republic": "Tchéquie", "Czechia": "Tchéquie", "Ukraine": "Ukraine", "Belgium": "Belgique",
              "Slovenia": "Slovénie", "Poland": "Pologne", "Canada": "Canada", "Estonia": "Estonie", "Bulgaria": "Bulgarie"}
MOIS_EN = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}


def wiki_cellule(c: str) -> str:
    c = c.strip()
    if c.startswith("|"):
        c = c[1:]
    m = re.match(r"^([^\[\]{}|]*=[^\[\]{}|]*)\|(.*)$", c, re.S)    # attributs (style=…, rowspan=…) avant le contenu
    return (m.group(2) if m else c).strip()


def wiki_athlete(c: str) -> tuple[str, str]:
    nat = re.search(r"\{\{flag(?:icon|athlete|team)?\|([A-Z]{3})", c)
    lien = re.search(r"\[\[(?:[^\]|]*\|)?([^\]]+)\]\]", c)
    nom = lien.group(1) if lien else re.sub(r"\{\{[^}]*\}\}|<[^>]+>", "", c).strip()
    return nom.strip(), nat.group(1) if nat else ""


def res_biathlon(r: Resultats, p: Programme, debut, fin):
    a = debut.year if debut.month >= 7 else debut.year - 1
    titre = f"{a}–{str(a + 1)[2:]}_Biathlon_World_Cup"
    data = lire_json_url("https://en.wikipedia.org/w/api.php?action=parse&prop=wikitext&format=json&formatversion=2&page="
                         + urllib.parse.quote(titre), WIKI_UA) or {}
    texte = (data.get("parse") or {}).get("wikitext") or ""
    if not texte:
        raise RuntimeError("page Wikipedia introuvable")
    # heures de depart : calendrier de la saison (biathlon_calendrier.csv), qui couvre aussi les jours passes
    prog = []
    with open(DOSSIER / "biathlon_calendrier.csv", encoding="utf-8", newline="") as f:
        for l in csv.DictReader(f, delimiter=";"):
            dtc = datetime.fromisoformat(f"{l['date']}T{l['heure_paris']}").replace(tzinfo=ZoneInfo("Europe/Paris")).astimezone(timezone.utc)
            prog.append({"debut_utc": dtc.isoformat(), "titre": f"{l['lieu']} — {l['course']}"})
    sections = re.split(r"\n==\s*(Men|Women|Mixed relay)\s*==", texte)
    for genre_en, contenu in zip(sections[1::2], sections[2::2]):
        genre = {"Men": "hommes", "Women": "femmes"}.get(genre_en, "mixte")
        contenu = re.split(r"\n===\s*Overall leaders|\n===\s*Standings", contenu)[0]   # calendrier + relais
        tables = [t.split("\n|}", 1)[0] for t in contenu.split("{|")[1:]]
        lieu = ""
        for ligne in [l for t in tables for l in t.split("\n|-")[1:]]:
            cellules = [wiki_cellule(c) for c in re.split(r"\n(?=\|)", "\n" + ligne.strip()) if c.strip().startswith("|")]
            cellules = [c for c in cellules]
            if len(cellules) < 6:
                continue
            if len(cellules) >= 8 or (len(cellules) == 7 and "[[" in cellules[2] and "flagicon" in cellules[2] and "km" not in cellules[2]):
                lieu = re.sub(r"<small>.*?</small>", "", wiki_athlete(cellules[2])[0]).strip()
                reste = cellules[3:]
            else:
                reste = cellules[2:]
            m = re.search(r"(\d{1,2}) (\w+) (\d{4})", cellules[1])
            if not m or m.group(2) not in MOIS_EN or len(reste) < 4:
                continue
            jour = datetime(int(m.group(3)), MOIS_EN[m.group(2)], int(m.group(1)), 12, tzinfo=ZoneInfo("Europe/Paris"))
            podium = [wiki_athlete(c) for c in reste[1:4]]
            if not (debut <= jour.astimezone(timezone.utc) < fin) or not all(n for n, _ in podium):
                continue
            disc = reste[0]
            km = re.search(r"([\d.,]+(?:\s*x\s*[\d.,]+)?)\s*km", disc)
            code = re.search(r"\b(SIND|IND|SPR|PUR|MSS)\b", disc)
            nom_disc = BIATHLON_DISC.get(code.group(1), "") if code else ("Relais mixte simple" if "Single" in disc else "Relais mixte" if genre == "mixte" else "Relais")
            epreuve = f"{nom_disc} {km.group(1).replace('.', ',').replace(' ', '')} km".strip() if km else nom_disc
            # heure reelle si la course est dans le programme (meme jour, meme lieu)
            dt = jour.astimezone(timezone.utc)
            for e in prog:
                t = normaliser(e["titre"])
                if e["debut_utc"][:10] == dt.isoformat()[:10] and normaliser(lieu) in t \
                        and ((genre == "mixte" and "mixte" in t) or (genre != "mixte" and genre[:5] in t)) \
                        and normaliser(nom_disc).split()[0] in t:
                    dt = parse_utc(e["debut_utc"]); break
            podium = [(PAYS_EN_FR.get(n, n), nat) for n, nat in podium]
            lignes = [f"{['🥇', '🥈', '🥉'][i]} {n}" + (f" ({nat})" if nat else "") for i, (n, nat) in enumerate(podium)]
            r.ajouter("biathlon", "Coupe du monde de biathlon", f"{lieu} — {epreuve}" + ("" if genre == "mixte" else f" {genre}"), dt,
                      gagnant=podium[0][0], lignes=lignes, cle=f"wiki-{lieu}-{epreuve}-{genre}",
                      details={"genre": genre, "source": "Wikipedia"})


SOURCES_RESULTATS.append(("Résultats biathlon", res_biathlon))


def ufc(p: Programme, debut, fin):
    chaines, clair = p.diffuseur("ufc")
    for m in mois_entre(debut, fin):
        for ev in (lire_json_url(f"{ESPN}/mma/ufc/scoreboard?dates={m}") or {}).get("events", []):
            dt = parse_utc(ev.get("date"))
            if not dt or not (debut - timedelta(hours=6) <= dt < fin):
                continue
            combats = ev.get("competitions") or []
            fr, principal = [], None
            for c in combats:
                noms = [(x.get("athlete") or {}) for x in c.get("competitors", [])]
                fr += [a.get("displayName") for a in noms if (a.get("flag") or {}).get("alt") == "France"]
                principal = c
            note = []
            if principal and parse_utc(principal.get("date")):
                note.append(f"combat principal vers {parse_utc(principal['date']).astimezone(ZoneInfo('Europe/Paris')):%H:%M}")
            if fr:
                note.append("🇫🇷 " + ", ".join(dict.fromkeys(fr)))
            p.ajouter("ufc", "UFC", ev.get("name") or "UFC", dt, chaines, clair, type_="course", cle=ev.get("id"),
                      details={"note": " · ".join(note), "duree": 300, "francais": bool(fr),
                               "ou": lieu_espn(combats[0]) if combats else {}})


COURSES_US = {"indycar": ("racing/irl", "IndyCar"), "nascar": ("racing/nascar-premier", "NASCAR")}


def courses_us(p: Programme, debut, fin):
    for sport, (code, nom) in COURSES_US.items():
        chaines, clair = p.diffuseur(sport)
        for m in mois_entre(debut, fin):
            for ev in (lire_json_url(f"{ESPN}/{code}/scoreboard?dates={m}") or {}).get("events", []):
                ci = ev.get("circuit") or {}
                for c in ev.get("competitions") or []:
                    lib = {"Race": "Course", "Qual": "Qualifications"}.get((c.get("type") or {}).get("abbreviation", ""))
                    dt = parse_utc(c.get("date"))
                    if lib and dt and debut <= dt < fin:
                        p.ajouter(sport, nom, f"{nom_gp(ev.get('name') or nom)} — {lib}", dt, chaines, clair,
                                  type_="course", cle=c.get("id"),
                                  details={"ou": lieu(ci.get("fullName") or "", (ci.get("address") or {}).get("city") or "",
                                                      (ci.get("address") or {}).get("country") or "United States")})


def golf_dp(p: Programme, debut, fin):
    """DP World Tour (circuit europeen) : une ligne par tour, sans horaire (les departs s'etalent sur la journee)."""
    chaines, clair = p.diffuseur("golf_dp")
    data = lire_json_url(f"{ESPN}/golf/eur/scoreboard") or {}
    cal = ((data.get("leagues") or [{}])[0]).get("calendar") or []
    tours = ["1er tour", "2e tour", "3e tour", "dernier tour"]
    for t in cal:
        d0, d1 = parse_utc(t.get("startDate")), parse_utc(t.get("endDate"))
        if not d0 or not d1 or d1 < debut - timedelta(days=1) or d0 > fin:
            continue
        j0 = d0.astimezone(ZoneInfo("Europe/Paris")).date()
        nb = max(1, min(4, (d1.astimezone(ZoneInfo("Europe/Paris")).date() - j0).days + 1))
        for i in range(nb):
            jour = j0 + timedelta(days=i)
            dt = datetime(jour.year, jour.month, jour.day, tzinfo=ZoneInfo("Europe/Paris")).astimezone(timezone.utc)
            if not (debut - timedelta(days=1) <= dt < fin):
                continue
            nom = (t.get("label") or "DP World Tour").strip()
            p.ajouter("golf_dp", "DP World Tour", f"{nom} — {tours[i] if nb == 4 else f'jour {i + 1}'}", dt, chaines, clair,
                      heure_connue=False, type_="course", cle=f"{t.get('id')}-{i}",
                      details={"note": "départs étalés sur la journée"})


def six_nations_espn(p: Programme, debut, fin):
    """Tournoi des 6 Nations (ESPN), sans les matchs de la France (deja dans « XV de France »).
    En renfort des lignes saisies a la main : un match deja present (meme jour, memes equipes) n'est pas double."""
    chaines, clair = p.diffuseur("six_nations")
    deja = {(e["debut_utc"][:10], tuple(sorted(norm_txt(x) for x in e.get("equipes", []))))
            for e in p.evenements if e["sport"] == "six_nations"}
    for m in mois_entre(debut, fin):
        for ev in (lire_json_url(f"{ESPN}/rugby/180659/scoreboard?dates={m}") or {}).get("events", []):
            dt = parse_utc(ev.get("date"))
            comp = (ev.get("competitions") or [{}])[0]
            noms = [((c.get("team") or {}).get("displayName") or "") for c in comp.get("competitors", [])]
            if not dt or not (debut <= dt < fin) or len(noms) != 2 or "France" in noms:
                continue
            fr = [PAYS_FR.get(n, n) for n in noms]
            if (dt.isoformat()[:10], tuple(sorted(norm_txt(x) for x in fr))) in deja:
                continue
            p.ajouter("six_nations", "Tournoi des Six Nations", f"{fr[0]} – {fr[1]}", dt, chaines, clair,
                      equipes=fr, cle=ev.get("id"), details={"genre": "hommes"})


PAYS_FR = {"Ireland": "Irlande", "England": "Angleterre", "Scotland": "Écosse", "Wales": "Pays de Galles", "Italy": "Italie"}


def norm_txt(t: str) -> str:
    return normaliser(t or "")


# Effectifs : joueur -> club, pour que l'assistant reponde a « Quand joue Mbappé ? ».
# Rafraichis une fois par jour seulement (environ 130 appels ESPN).
EFFECTIFS = {"ligue1": "soccer/fra.1", "premier_league": "soccer/eng.1", "liga": "soccer/esp.1",
             "serie_a": "soccer/ita.1", "bundesliga": "soccer/ger.1", "nba": "basketball/nba"}


def maj_effectifs(fichier: Path):
    if CACHE is None and fichier.exists():
        try:
            ancien = json.loads(fichier.read_text(encoding="utf-8"))
            if datetime.now(timezone.utc) - datetime.fromisoformat(ancien["genere_le"]) < timedelta(hours=20):
                return
        except Exception:
            pass
    joueurs = {}
    for sport, chemin in EFFECTIFS.items():
        data = lire_json_url(f"{ESPN}/{chemin}/teams") or {}
        equipes = [t.get("team") or {} for t in (((data.get("sports") or [{}])[0].get("leagues") or [{}])[0].get("teams") or [])]
        for t in equipes:
            if not t.get("id"):
                continue
            try:
                r = lire_json_url(f"{ESPN}/{chemin}/teams/{t['id']}/roster") or {}
            except Exception:
                continue
            for a in r.get("athletes") or []:
                nom = (a.get("displayName") or "").strip()
                if nom and t.get("displayName"):
                    joueurs[nom] = [t["displayName"], sport, a.get("citizenship") or ""]
    if len(joueurs) < 200:
        raise RuntimeError(f"seulement {len(joueurs)} joueurs lus")
    fichier.write_text(json.dumps({"genere_le": datetime.now(timezone.utc).isoformat(), "joueurs": joueurs},
                                  ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


SOURCES = [
    ("ligues_fr", "Championnats de France (basket, hand, Pro D2, hockey)", ligues_fr),
    ("f1", "Formule 1", f1),
    ("biathlon", "Biathlon", biathlon),
    ("ldc", "Ligue des champions", lambda p, d, f: football(p, d, f, "ldc")),
    ("ligue1", "Ligue 1", lambda p, d, f: football(p, d, f, "ligue1")),
    ("ligue2", "Ligue 2", lambda p, d, f: football(p, d, f, "ligue2")),
    ("top14", "Top 14", lambda p, d, f: football(p, d, f, "top14")),
    ("nba", "NBA", lambda p, d, f: football(p, d, f, "nba")),
    ("wnba", "WNBA", lambda p, d, f: football(p, d, f, "wnba")),
    ("tennis", "Tennis", tennis),
    ("europa", "Ligue Europa", lambda p, d, f: football(p, d, f, "europa")),
    ("conference", "Ligue Conférence", lambda p, d, f: football(p, d, f, "conference")),
    ("coupe_france", "Coupe de France", lambda p, d, f: football(p, d, f, "coupe_france")),
    ("foot_edf", "Bleus du foot", bleus_foot),
    ("rugby", "Mondial de rugby", mondial_rugby),
    ("motogp", "MotoGP", motogp),
    ("euroligue", "Euroligue", euroligue),
    ("lol", "League of Legends", lol),
    ("natation", "Natation (programme détaillé)", natation_detail),
    ("ski", "Ski (FIS)", fis),
    ("premier_league", "Premier League", lambda p, d, f: football(p, d, f, "premier_league")),
    ("liga", "Liga", lambda p, d, f: football(p, d, f, "liga")),
    ("serie_a", "Serie A", lambda p, d, f: football(p, d, f, "serie_a")),
    ("bundesliga", "Bundesliga", lambda p, d, f: football(p, d, f, "bundesliga")),
    ("foot_fem", "Arkema Première Ligue", lambda p, d, f: football(p, d, f, "foot_fem")),
    ("ldc_fem", "Ligue des champions féminine", lambda p, d, f: football(p, d, f, "ldc_fem")),
    ("champions_cup", "Champions Cup", lambda p, d, f: football(p, d, f, "champions_cup")),
    ("nhl", "NHL", lambda p, d, f: football(p, d, f, "nhl")),
    ("nfl", "NFL", lambda p, d, f: football(p, d, f, "nfl")),
    ("ufc", "UFC", ufc),
    ("mls", "MLS", lambda p, d, f: football(p, d, f, "mls")),
    ("eredivisie", "Eredivisie", lambda p, d, f: football(p, d, f, "eredivisie")),
    ("liga_portugal", "Liga Portugal", lambda p, d, f: football(p, d, f, "liga_portugal")),
    ("saudi", "Saudi Pro League", lambda p, d, f: football(p, d, f, "saudi")),
    ("libertadores", "Copa Libertadores", lambda p, d, f: football(p, d, f, "libertadores")),
    ("golf_dp", "Golf DP World Tour", golf_dp),
    ("pingpong", "Ping-pong (programme WTT)", pingpong),
    ("esport", "E-sport (CS2, Valorant, Rocket League)", esports),
    ("courses_us", "IndyCar / NASCAR", courses_us),
]
SPORTS_MANUELS = {"rugby7", "petanque", "surf", "padel", "boxe", "gym", "escrime", "shorttrack",
                  "ligue3", "rugby", "handball", "cyclisme", "basket", "volley", "pingpong", "badminton",
                  "natation", "athletisme", "hand_ldc", "ski_alpin", "ski_fond", "saut", "patinage",
                  "wrc", "endurance", "voile", "golf", "flechettes", "formule_e", "snooker", "judo",
                  "course_route", "six_nations", "six_nations_fem", "cyclocross", "dakar", "bobsleigh", "wsbk"}
SPORTS_A_MATCHS = {"six_nations", "six_nations_fem", "ligue3", "rugby", "handball", "basket", "volley", "pingpong", "badminton", "hand_ldc"}


def main():
    global CACHE
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", help="dossier de reponses enregistrees (tests)")
    ap.add_argument("--depuis", help="date de depart AAAA-MM-JJ (tests)")
    ap.add_argument("--jours", type=int)
    ap.add_argument("--sortie", default=str(DOSSIER / "evenements.json"))
    args = ap.parse_args()
    CACHE = Path(args.cache) if args.cache else None

    config = json.loads((DOSSIER / "config.json").read_text(encoding="utf-8"))
    prefs = json.loads((DOSSIER / "preferences.json").read_text(encoding="utf-8"))
    tz = ZoneInfo(config.get("fuseau_horaire", "Europe/Paris"))
    debut = (datetime.fromisoformat(args.depuis).replace(tzinfo=tz).astimezone(timezone.utc)
             if args.depuis else datetime.now(timezone.utc))
    fin = debut + timedelta(days=args.jours or config.get("jours_a_venir", 21))

    p, erreurs = Programme(config), []
    # on garde aussi les evenements commences depuis moins de 3 h (affiches « En cours »)
    debut_sources = debut - timedelta(hours=3)
    for cle, nom, fonction in SOURCES:
        try:
            fonction(p, debut_sources, fin)
        except Exception as e:  # une source en panne ne bloque pas les autres
            erreurs.append(f"{nom} : source indisponible ({type(e).__name__}: {e})")
    try:
        calendrier_manuel(p, debut_sources, fin, SPORTS_MANUELS)
    except Exception as e:
        erreurs.append(f"Calendrier manuel : illisible ({e})")
    try:
        six_nations_espn(p, debut_sources, fin)
    except Exception as e:
        erreurs.append(f"Tournoi des Six Nations : source indisponible ({type(e).__name__}: {e})")

    p.evenements.sort(key=lambda e: e["debut_utc"])
    for e in p.evenements:                     # lieu deduit du titre (« Val d'Isère — … ») quand la source n'en donne pas
        # adversaire pas encore connu : « TBD », « TBD Home » -> « À déterminer »
        e["titre"] = re.sub(r"\bTBD(?: (?:Home|Away))?\b", "À déterminer", e["titre"])
        e["equipes"] = [x for x in e.get("equipes") or [] if not re.fullmatch(r"TBD(?: (?:Home|Away))?", x)]
        d = e.setdefault("details", {})
        if not d.get("ou"):
            ou = lieu_depuis_titre(e["titre"], e["sport"])
            if ou:
                d["ou"] = ou
            else:
                d.pop("ou", None)

    # resultats des 7 derniers jours
    r = Resultats()
    fin_res = datetime.now(timezone.utc) if not args.depuis else debut
    debut_res = fin_res - timedelta(days=JOURS_RESULTATS)
    for nom, fonction in SOURCES_RESULTATS:
        try:
            fonction(r, p, debut_res, fin_res)
        except Exception as e:
            erreurs.append(f"{nom} : source indisponible ({type(e).__name__}: {e})")
    r.liste.sort(key=lambda x: x["date_utc"], reverse=True)
    for x in r.liste:
        d = x.setdefault("details", {})
        if not d.get("ou") and lieu_depuis_titre(x["titre"], x["sport"]):
            d["ou"] = lieu_depuis_titre(x["titre"], x["sport"])
    try:
        maj_effectifs(Path(args.sortie).with_name("effectifs.json"))
    except Exception as e:
        erreurs.append(f"Effectifs (joueurs → clubs) : source indisponible ({type(e).__name__}: {e})")
    genere = datetime.now(timezone.utc).isoformat()
    # programme et resultats dans deux fichiers : la page ne telecharge les resultats qu'a la demande
    # (separateurs compacts : fichiers plus legers sur mobile)
    Path(args.sortie).write_text(json.dumps({
        "genere_le": genere, "debut": debut.isoformat(), "fin": fin.isoformat(),
        "evenements": p.evenements, "listes": p.listes, "nb_resultats": len(r.liste),
        "preferences": prefs, "erreurs": erreurs,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    Path(args.sortie).with_name("resultats.json").write_text(json.dumps({
        "genere_le": genere, "resultats": r.liste, "classements": r.classements, "formes": r.formes}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    par_sport = {}
    for e in p.evenements:
        par_sport[e["sport"]] = par_sport.get(e["sport"], 0) + 1
    print(f"{len(p.evenements)} evenements :", par_sport)
    print(f"{len(r.liste)} resultats sur {JOURS_RESULTATS} jours")
    for err in erreurs:
        print("ATTENTION", err)


if __name__ == "__main__":
    main()
