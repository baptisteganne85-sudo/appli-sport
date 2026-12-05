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
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DOSSIER = Path(__file__).resolve().parent
USER_AGENT = "Mozilla/5.0 (appli-sport perso)"
ESPN = "https://site.api.espn.com/apis/site/v2/sports"
CACHE: Path | None = None


# --------------------------------------------------------------------------- #
# Outils
# --------------------------------------------------------------------------- #

def lire_json_url(url: str):
    if CACHE is not None:
        nom = re.sub(r"[^A-Za-z0-9]+", "_", url.split("://", 1)[-1])[:150] + ".json"
        chemin = CACHE / nom
        return json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else None
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as rep:
        return json.loads(rep.read().decode("utf-8"))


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


def f1(p: Programme, debut, fin):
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
                              dt, chaines, clair, details={"circuit": gp.get("Circuit", {}).get("circuitName")})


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
          "nba": ("basketball/nba", "NBA", "jour")}


def periodes(debut, fin, decoupage):
    if decoupage == "mois":
        return mois_entre(debut, fin)
    jours, d = [], debut - timedelta(days=1)
    while d <= fin:
        jours.append(f"{d:%Y%m%d}")
        d += timedelta(days=1)
    return jours


def football(p: Programme, debut, fin, sport):
    code, nom, decoupage = LIGUES[sport]
    chaines, clair = p.diffuseur(sport)
    vus, equipes_vues = set(), set()
    for periode in periodes(debut, fin, decoupage):
        donnees = lire_json_url(f"{ESPN}/{code}/scoreboard?dates={periode}") or {}
        for ev in donnees.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            eq = {c.get("homeAway"): c.get("team", {}).get("displayName", "?") for c in comp.get("competitors", [])}
            equipes_vues.update(v for v in eq.values() if v != "?")
            dt = parse_utc(ev.get("date"))
            if not dt or not (debut <= dt < fin) or ev.get("id") in vus:
                continue
            vus.add(ev.get("id"))
            dom, ext = eq.get("home", "?"), eq.get("away", "?")
            p.ajouter(sport, nom, f"{dom} – {ext}", dt, chaines, clair,
                      equipes=[dom, ext], cle=ev.get("id"))
    # liste complete des clubs pour les filtres de la page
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
                d_tournoi = parse_utc(ev.get("date"))
                f_tournoi = parse_utc(ev.get("endDate"))
                # 1) annonce du tournoi (une seule fois, meme s'il est ATP et WTA)
                if d_tournoi and debut - timedelta(days=1) <= d_tournoi < fin_annonces and nom not in vus_tournois:
                    vus_tournois.add(nom)
                    jour_fin = (f_tournoi - timedelta(hours=6)) if f_tournoi else None
                    p.ajouter("tennis", nom, f"{nom} — début du tournoi", d_tournoi, chaines, False,
                              heure_connue=False, type_="tournoi", cle=f"tournoi-{nom}",
                              details={"niveau": niveau, "fin": jour_fin.date().isoformat() if jour_fin else None})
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
                                  cle=match.get("id"), details={"niveau": niveau, "tour": tour,
                                                                "tableau": "Femmes" if circuit == "wta" else "Hommes"})


# --------------------------------------------------------------------------- #
# Calendrier saisi a la main (Ligue 3, handball, cyclisme, basket, volley...)
# --------------------------------------------------------------------------- #

def calendrier_manuel(p: Programme, debut, fin, sports_actifs):
    tz = ZoneInfo(p.config.get("fuseau_horaire", "Europe/Paris"))
    equipes_l3 = set()
    with open(DOSSIER / "calendrier_manuel.csv", encoding="utf-8", newline="") as f:
        for l in csv.DictReader(f, delimiter=";"):
            sport = l["sport"].strip()
            equipes = [e for e in l["equipes"].split("|") if e]
            if sport == "ligue3":
                equipes_l3.update(equipes)
            if sport not in sports_actifs:
                continue
            heure = (l.get("heure_paris") or "").strip()
            local = datetime.fromisoformat(f"{l['date']}T{heure or '00:00'}").replace(tzinfo=tz)
            dt = local.astimezone(timezone.utc)
            if not (debut - timedelta(hours=24) <= dt < fin):
                continue
            if heure and dt < debut:
                continue
            p.ajouter(sport, l["competition"], l["titre"], dt,
                      [c for c in l["chaines"].split("|") if c], l["en_clair"].strip() == "1",
                      heure_connue=bool(heure), type_="course" if sport in ("cyclisme", "natation", "athletisme") else "match",
                      equipes=equipes, details={"genre": l.get("genre", ""), "note": l.get("note", ""),
                               "niveau": (l.get("niveau") or "").strip()})
    p.listes["ligue3"] = sorted(equipes_l3, key=normaliser)


# --------------------------------------------------------------------------- #
# Programme principal
# --------------------------------------------------------------------------- #

SOURCES = [
    ("f1", "Formule 1", f1),
    ("biathlon", "Biathlon", biathlon),
    ("ldc", "Ligue des champions", lambda p, d, f: football(p, d, f, "ldc")),
    ("ligue1", "Ligue 1", lambda p, d, f: football(p, d, f, "ligue1")),
    ("ligue2", "Ligue 2", lambda p, d, f: football(p, d, f, "ligue2")),
    ("top14", "Top 14", lambda p, d, f: football(p, d, f, "top14")),
    ("nba", "NBA", lambda p, d, f: football(p, d, f, "nba")),
    ("tennis", "Tennis", tennis),
]
SPORTS_MANUELS = {"ligue3", "rugby", "handball", "cyclisme", "basket", "volley", "pingpong", "badminton",
                  "natation", "athletisme"}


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
    for cle, nom, fonction in SOURCES:
        try:
            fonction(p, debut, fin)
        except Exception as e:  # une source en panne ne bloque pas les autres
            erreurs.append(f"{nom} : source indisponible ({type(e).__name__}: {e})")
    try:
        calendrier_manuel(p, debut, fin, SPORTS_MANUELS)
    except Exception as e:
        erreurs.append(f"Calendrier manuel : illisible ({e})")

    p.evenements.sort(key=lambda e: e["debut_utc"])
    Path(args.sortie).write_text(json.dumps({
        "genere_le": datetime.now(timezone.utc).isoformat(),
        "debut": debut.isoformat(), "fin": fin.isoformat(),
        "evenements": p.evenements, "listes": p.listes,
        "preferences": prefs, "erreurs": erreurs,
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    par_sport = {}
    for e in p.evenements:
        par_sport[e["sport"]] = par_sport.get(e["sport"], 0) + 1
    print(f"{len(p.evenements)} evenements :", par_sport)
    for err in erreurs:
        print("ATTENTION", err)


if __name__ == "__main__":
    main()
