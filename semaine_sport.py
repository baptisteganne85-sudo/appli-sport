#!/usr/bin/env python3
"""
Appli sport - recupere les evenements des 7 prochains jours
(F1, biathlon, Ligue des champions) et leur associe le diffuseur TV en France.

Utilisation :
    python semaine_sport.py              -> donnees en direct depuis les API
    python semaine_sport.py --demo       -> donnees d'exemple (dossier exemples/), sans internet
    python semaine_sport.py --jours 14   -> autre fenetre que 7 jours

Resultat :
    - affichage lisible dans le terminal, jour par jour, en heure de Paris
    - fichier evenements.json (servira plus tard au serveur de notifications)

Uniquement la bibliotheque standard de Python (3.9+). Sous Windows, installer
une fois les fuseaux horaires :  pip install tzdata
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    sys.exit("Python 3.9 ou plus recent est necessaire.")

DOSSIER = Path(__file__).resolve().parent
DOSSIER_EXEMPLES = DOSSIER / "exemples"
USER_AGENT = "Mozilla/5.0 (appli-sport perso)"

JOURS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
           "août", "septembre", "octobre", "novembre", "décembre"]


# --------------------------------------------------------------------------- #
# Outils
# --------------------------------------------------------------------------- #

def lire_json_url(url: str, nom_exemple: str | None, demo: bool):
    """Telecharge un JSON, ou lit le fichier d'exemple en mode demo."""
    if demo:
        if not nom_exemple:
            return None
        chemin = DOSSIER_EXEMPLES / nom_exemple
        if not chemin.exists():
            return None
        return json.loads(chemin.read_text(encoding="utf-8"))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as rep:
        return json.loads(rep.read().decode("utf-8"))


def parse_utc(texte: str) -> datetime | None:
    """Accepte '2026-12-06T13:00:00Z', '2026-12-09T20:00Z', '2026-12-10T13:15:00+00:00'..."""
    if not texte:
        return None
    t = texte.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(t)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def evenement(sport, competition, titre, debut_utc, config, source, details=None):
    diff = config["diffuseurs"].get(sport, {})
    return {
        "id": f"{sport}:{source}:{debut_utc.isoformat()}:{titre}",
        "sport": sport,
        "competition": competition,
        "titre": titre,
        "debut_utc": debut_utc.isoformat(),
        "diffuseurs": diff.get("chaines", ["Diffuseur inconnu"]),
        "en_clair": diff.get("en_clair", False),
        "details": details or {},
        "source": source,
    }


# --------------------------------------------------------------------------- #
# Formule 1 - API Jolpica (remplacante d'Ergast), gratuite, sans cle
# --------------------------------------------------------------------------- #

SESSIONS_F1 = [
    ("FirstPractice", "Essais libres 1"),
    ("SecondPractice", "Essais libres 2"),
    ("ThirdPractice", "Essais libres 3"),
    ("SprintQualifying", "Qualifications sprint"),
    ("SprintShootout", "Qualifications sprint"),
    ("Sprint", "Sprint"),
    ("Qualifying", "Qualifications"),
]


def recuperer_f1(debut, fin, config, demo):
    resultats = []
    annees = sorted({debut.year, fin.year})
    for annee in annees:
        url = f"https://api.jolpi.ca/ergast/f1/{annee}.json?limit=100"
        donnees = lire_json_url(url, f"f1_{annee}.json", demo)
        if not donnees:
            continue
        courses = donnees.get("MRData", {}).get("RaceTable", {}).get("Races", [])
        for gp in courses:
            nom_gp = gp.get("raceName", "Grand Prix")
            circuit = gp.get("Circuit", {}).get("circuitName", "")
            sessions = []
            for cle, libelle in SESSIONS_F1:
                s = gp.get(cle)
                if s and s.get("date") and s.get("time"):
                    sessions.append((libelle, s["date"], s["time"]))
            if gp.get("date") and gp.get("time"):
                sessions.append(("Course", gp["date"], gp["time"]))
            for libelle, d, h in sessions:
                dt = parse_utc(f"{d}T{h}")
                if dt and debut <= dt < fin:
                    resultats.append(evenement(
                        "f1", "Formule 1", f"{nom_gp} — {libelle}", dt, config, "jolpica",
                        {"circuit": circuit, "session": libelle, "manche": gp.get("round")}))
    return resultats


# --------------------------------------------------------------------------- #
# Biathlon - centre de donnees officiel IBU (biathlonresults.com), non documente
# --------------------------------------------------------------------------- #

IBU_API = "https://www.biathlonresults.com/modules/sportapi/api"


def saison_ibu(dt: datetime) -> str:
    """Saison 2026-2027 -> '2627'. Une saison commence en novembre."""
    a = dt.year if dt.month >= 7 else dt.year - 1
    return f"{a % 100:02d}{(a + 1) % 100:02d}"


def recuperer_biathlon(debut, fin, config, demo):
    resultats = []
    saisons = sorted({saison_ibu(debut), saison_ibu(fin)})
    for saison in saisons:
        # Level=1 : Coupe du monde (championnats du monde inclus)
        etapes = lire_json_url(f"{IBU_API}/Events?SeasonId={saison}&Level=1",
                               f"biathlon_etapes_{saison}.json", demo) or []
        for etape in etapes:
            d_etape = parse_utc(etape.get("StartDate", ""))
            f_etape = parse_utc(etape.get("EndDate", ""))
            if not d_etape or not f_etape:
                continue
            # on ne garde que les etapes qui chevauchent la fenetre
            if f_etape + timedelta(days=1) < debut or d_etape > fin:
                continue
            event_id = etape.get("EventId")
            lieu = etape.get("ShortDescription") or etape.get("Organizer") or ""
            courses = lire_json_url(f"{IBU_API}/Competitions?EventId={event_id}",
                                    f"biathlon_courses_{event_id}.json", demo) or []
            for c in courses:
                dt = parse_utc(c.get("StartTime", ""))
                if not dt or not (debut <= dt < fin):
                    continue
                libelle = traduire_course_biathlon(c.get("ShortDescription")
                                                   or c.get("Description") or "Course")
                resultats.append(evenement(
                    "biathlon", "Coupe du monde de biathlon", f"{lieu} — {libelle}",
                    dt, config, "ibu", {"lieu": lieu, "course_id": c.get("RaceId")}))
    return resultats


def traduire_course_biathlon(texte: str) -> str:
    rempl = [
        ("Single Mixed Relay", "Relais simple mixte"), ("Mixed Relay", "Relais mixte"),
        ("Short Individual", "Individuel court"), ("Individual", "Individuel"),
        ("Mass Start", "Mass start"), ("Pursuit", "Poursuite"), ("Sprint", "Sprint"),
        ("Relay", "Relais"), ("Women", "Femmes"), ("Men", "Hommes"),
    ]
    for en, fr in rempl:
        texte = texte.replace(en, fr)
    return texte


# --------------------------------------------------------------------------- #
# Ligue des champions - API non officielle d'ESPN, gratuite, sans cle
# --------------------------------------------------------------------------- #

def normaliser(nom: str) -> str:
    return nom.lower().replace("-", " ").replace(".", "").strip()


def club_suivi(nom: str, config) -> tuple[bool, bool]:
    """Renvoie (suivi, francais)."""
    p = config.get("ligue_des_champions", {})
    n = normaliser(nom)
    francais = any(normaliser(c) == n for c in p.get("clubs_francais", []))
    favori = any(normaliser(c) == n for c in p.get("clubs_favoris", []))
    suivi = favori or (francais and p.get("toujours_les_clubs_francais", True))
    return suivi, francais


def recuperer_ldc(debut, fin, config, demo):
    resultats = []
    plage = f"{debut:%Y%m%d}-{fin:%Y%m%d}"
    url = ("https://site.api.espn.com/apis/site/v2/sports/soccer/uefa.champions/"
           f"scoreboard?dates={plage}&limit=200")
    donnees = lire_json_url(url, "ldc_scoreboard.json", demo) or {}
    for ev in donnees.get("events", []):
        dt = parse_utc(ev.get("date", ""))
        if not dt or not (debut <= dt < fin):
            continue
        comp = (ev.get("competitions") or [{}])[0]
        equipes = {c.get("homeAway"): c.get("team", {}).get("displayName", "?")
                   for c in comp.get("competitors", [])}
        dom, ext = equipes.get("home", "?"), equipes.get("away", "?")
        suivis = [club_suivi(dom, config), club_suivi(ext, config)]
        if not any(s for s, _ in suivis):
            continue
        resultats.append(evenement(
            "ligue_des_champions", "Ligue des champions", f"{dom} – {ext}", dt, config,
            "espn", {"domicile": dom, "exterieur": ext,
                     "club_francais": any(f for _, f in suivis),
                     "espn_id": ev.get("id")}))
    return resultats


# --------------------------------------------------------------------------- #
# Programme principal
# --------------------------------------------------------------------------- #

SOURCES = {
    "f1": ("Formule 1", recuperer_f1),
    "biathlon": ("Biathlon", recuperer_biathlon),
    "ligue_des_champions": ("Ligue des champions", recuperer_ldc),
}

ICONES = {"f1": "🏎️", "biathlon": "🎯", "ligue_des_champions": "⚽"}


def date_fr(dt: datetime) -> str:
    return f"{JOURS_FR[dt.weekday()].capitalize()} {dt.day} {MOIS_FR[dt.month - 1]}"


def main():
    ap = argparse.ArgumentParser(description="Evenements sportifs de la semaine + diffuseurs")
    ap.add_argument("--demo", action="store_true", help="utiliser les donnees d'exemple")
    ap.add_argument("--jours", type=int, help="nombre de jours a venir (defaut : config)")
    ap.add_argument("--depuis", help="date de depart AAAA-MM-JJ (defaut : maintenant)")
    ap.add_argument("--config", default=str(DOSSIER / "config.json"))
    ap.add_argument("--sortie", default=str(DOSSIER / "evenements.json"))
    args = ap.parse_args()

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    try:
        tz = ZoneInfo(config.get("fuseau_horaire", "Europe/Paris"))
    except Exception:
        sys.exit("Fuseau horaire introuvable. Sous Windows : pip install tzdata")

    if args.depuis:
        debut = datetime.fromisoformat(args.depuis).replace(tzinfo=tz).astimezone(timezone.utc)
    else:
        debut = datetime.now(timezone.utc)
    fin = debut + timedelta(days=args.jours or config.get("jours_a_venir", 7))

    tous, erreurs = [], []
    for sport in config.get("sports_actifs", SOURCES.keys()):
        if sport not in SOURCES:
            continue
        nom, fonction = SOURCES[sport]
        try:
            tous.extend(fonction(debut, fin, config, args.demo))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
            # une source en panne ne doit pas bloquer les autres
            erreurs.append(f"{nom} : source indisponible ({e})")

    tous.sort(key=lambda e: e["debut_utc"])
    for e in tous:
        e["debut_local"] = parse_utc(e["debut_utc"]).astimezone(tz).isoformat()

    # --- affichage ---
    d_loc, f_loc = debut.astimezone(tz), fin.astimezone(tz)
    print(f"\nÉvénements du {date_fr(d_loc).lower()} au {date_fr(f_loc).lower()}"
          f"{'  [DONNÉES D EXEMPLE]' if args.demo else ''}\n")
    jour_courant = None
    for e in tous:
        loc = datetime.fromisoformat(e["debut_local"])
        if loc.date() != jour_courant:
            jour_courant = loc.date()
            print(f"── {date_fr(loc)} " + "─" * 30)
        clair = " (en clair)" if e["en_clair"] else ""
        print(f"  {loc:%H:%M}  {ICONES.get(e['sport'], '•')} {e['titre']}")
        print(f"         📺 {' / '.join(e['diffuseurs'])}{clair}")
    if not tous:
        print("  Aucun événement suivi sur la période.")
    for err in erreurs:
        print(f"\n⚠️  {err}")

    Path(args.sortie).write_text(json.dumps(
        {"genere_le": datetime.now(timezone.utc).isoformat(),
         "debut": debut.isoformat(), "fin": fin.isoformat(),
         "evenements": tous, "erreurs": erreurs},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{len(tous)} événement(s) enregistrés dans {Path(args.sortie).name}\n")


if __name__ == "__main__":
    main()
