"""
Filtres de l'appli sport (memes regles que dans la page index.html).
Decide si un evenement interesse l'utilisateur, d'apres preferences.json.
"""

from __future__ import annotations

import copy
import re
import unicodedata

CLUBS = {"ldc", "ligue1", "ligue2", "ligue3", "top14", "nba", "wnba",
         "europa", "conference", "coupe_france", "euroligue", "hand_ldc", "lol",
         "premier_league", "liga", "serie_a", "bundesliga", "foot_fem", "ldc_fem", "champions_cup", "nfl", "nhl",
         "cs2", "valorant", "rocketleague", "mls", "eredivisie", "liga_portugal", "saudi", "libertadores",
         "betclic_elite", "starligue", "prod2", "magnus", "dota2", "r6", "overwatch", "trackmania", "eafc", "fighting", "fortnite"}
# sports ajoutes le 7/12/2026 : affiches par defaut, mais pas d'alerte tant qu'ils ne sont pas actives
SANS_ALERTE = {"mls", "eredivisie", "liga_portugal", "saudi", "libertadores", "six_nations", "six_nations_fem", "golf_dp", "cyclocross", "dakar", "bobsleigh", "wsbk", "wnba", "premier_league", "liga", "serie_a", "bundesliga", "foot_fem", "ldc_fem", "champions_cup", "nfl", "nhl",
               "ufc", "judo", "formule_e", "indycar", "nascar", "combine_nordique", "snowboard", "freestyle", "snooker",
               "course_route", "cs2", "valorant", "rocketleague",
               "betclic_elite", "starligue", "prod2", "magnus", "dota2", "r6", "overwatch", "trackmania", "eafc", "fighting", "fortnite", "rugby7", "petanque", "surf", "padel", "boxe", "gym", "escrime", "shorttrack"}
EQUIPES_DE_FRANCE = {"rugby", "handball", "basket", "volley", "badminton", "foot_edf"}
# sports filtres par niveau : monde, europe, circuit (meetings, Coupe du monde), france
PAR_NIVEAU = {"natation", "athletisme", "pingpong", "flechettes"}
# sports ou l'on sait qui est francais : option « seulement les Français »
FRANCAIS_SEUL = {"pingpong", "ufc"}
# « Mes chaines » : chaines payantes reconnues (cle -> motif) ; le reste (en clair, gratuit, inconnu) reste visible
PAYANTES = {"canal": r"canal", "bein": r"bein", "dazn": r"dazn", "eurosport": r"eurosport|\bmax\b|hbo",
            "rmc": r"rmc", "prime": r"prime|amazon", "disney": r"disney", "apple": r"apple",
            "ligue1plus": r"ligue ?1 ?\+|ligue1plus", "skweek": r"skweek"}
GRATUITES = r"tf1|france ?(2|3|4|5|tv)|francetv|\bm6\b|w9|tmc|tfx|6ter|arte|l.?equipe|twitch|youtube|sport en france"


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(t.lower().replace("-", " ").replace(".", "").split())


def joueur_suivi(j: dict, prefs: dict, listes: dict) -> bool:
    t = prefs.get("tennis", {})
    nom = norm(j.get("nom", ""))
    if t.get("top10_atp") and nom in {norm(x) for x in listes.get("tennis_top_atp", [])}:
        return True
    if t.get("top10_wta") and nom in {norm(x) for x in listes.get("tennis_top_wta", [])}:
        return True
    if t.get("francais") and j.get("pays") == "France":
        return True
    # joueurs ajoutes a la main : nom complet ou nom de famille
    return any(norm(x) and (norm(x) == nom or nom.endswith(" " + norm(x))) for x in t.get("joueurs", []))


def a_suivre_tournoi(prefs: dict, listes: dict) -> list[str]:
    """Joueurs a suivre, affiches dans l'annonce d'un tournoi."""
    t = prefs.get("tennis", {})
    noms: list[str] = []
    if t.get("top10_atp"):
        noms += listes.get("tennis_top_atp", [])
    if t.get("francais"):
        noms += [n for n in listes.get("tennis_francais_atp", []) if n not in noms]
    if t.get("top10_wta"):
        noms += listes.get("tennis_top_wta", [])
    if t.get("francais"):
        noms += [n for n in listes.get("tennis_francais_wta", []) if n not in noms]
    noms += [n for n in t.get("joueurs", []) if n not in noms]
    return noms


def nageurs_visibles(e: dict, prefs: dict) -> list:
    """Francais d'une course detaillee. En mode sans spoil : ceux engages au depart de l'epreuve
    (on ne revele pas qui s'est qualifie) ; sinon les qualifies, ou les probables avant les series."""
    d = e.get("details") or {}
    if prefs.get("sans_spoil"):
        return d.get("engages") or d.get("athletes") or []
    return (d.get("athletes") or []) + (d.get("probables") or [])


def visible_chaines(e: dict, prefs: dict) -> bool:
    """« Mes chaînes » : faux seulement si l'evenement n'est que sur des chaines payantes non cochees."""
    c = prefs.get("chaines") or {}
    if not c.get("actif") or e.get("en_clair"):
        return True
    abos, connue = set(c.get("abonnements") or []), False
    for d in e.get("diffuseurs") or []:
        n = norm(d)
        if re.search(GRATUITES, n):
            return True
        for cle, motif in PAYANTES.items():
            if re.search(motif, n):
                connue = True
                if cle in abos:
                    return True
    return not connue                  # diffuseur inconnu ou « à confirmer » : on garde


def est_favori(e: dict, prefs: dict) -> bool:
    """Favoris (equipes, joueurs, pilotes…) : cherches dans le titre, les equipes, les joueurs et le detail."""
    if e.get("sport") in (prefs.get("sports_favoris") or []):
        return True               # sport entier en favori (etoile sur le sport)
    favs = [norm(f) for f in prefs.get("favoris") or [] if norm(f)]
    if not favs:
        return False
    d = e.get("details") or {}
    textes = [e.get("titre", "")] + list(e.get("equipes") or []) + [j.get("nom", "") for j in e.get("joueurs") or []]
    textes += [m.get("titre", "") for m in d.get("matchs") or []] + list(d.get("athletes") or []) + list(d.get("engages") or [])
    tas = norm(" | ".join(str(t) for t in textes))
    return any(re.search(r"(?<![a-z0-9])" + re.escape(f) + r"(?![a-z0-9])", tas) for f in favs)


def a_francais(e: dict) -> bool:
    d = e.get("details") or {}
    if d.get("francais") is True or d.get("athletes"):
        return True
    if any(m.get("francais") for m in d.get("matchs") or []):
        return True
    if any(j.get("pays") == "France" for j in e.get("joueurs") or []):
        return True
    return "🇫🇷" in (d.get("note") or "")


def vue(e: dict, prefs: dict) -> dict:
    """Version de l'evenement vue par cette personne : avec « seulement les Français », une journee
    de ping-pong ne garde que les matchs des Français (et commence au premier d'entre eux)."""
    d = e.get("details") or {}
    if not ((prefs.get("francais_seul") or {}).get(e.get("sport")) and d.get("matchs")):
        return e
    fr = [m for m in d["matchs"] if m.get("francais")]
    if not fr or len(fr) == len(d["matchs"]):
        return e
    v = copy.deepcopy(e)
    v["details"]["matchs"] = fr
    v["debut_utc"] = fr[0]["debut_utc"]
    v["details"]["note"] = f"{len(fr)} match{'s' if len(fr) > 1 else ''} de Français"
    return v


def garder(e: dict, prefs: dict, listes: dict) -> bool:
    sport = e.get("sport")
    if not visible_chaines(e, prefs):
        return False              # seulement sur des chaines auxquelles on n'est pas abonne
    if est_favori(e, prefs):
        return True               # un favori passe meme si son sport est decoche
    if not prefs.get("sports", {}).get(sport, True):
        return False
    if (prefs.get("francais_seul") or {}).get(sport) and not a_francais(e):
        return False
    if sport in ("lol", "cs2", "valorant", "rocketleague", "dota2", "r6", "overwatch", "trackmania", "eafc", "fighting", "fortnite") and prefs.get("niveaux", {}).get(sport, {}).get((e.get("details") or {}).get("niveau", ""), True) is False:
        return False              # ligue LoL desactivee (LFL, LEC, LCK, internationaux)
    if sport in CLUBS:
        choix = {norm(x) for x in prefs.get("equipes", {}).get(sport, [])}
        return not choix or any(norm(eq) in choix for eq in e.get("equipes", []))
    if sport == "tennis":
        if e.get("type") == "tournoi":
            return bool(prefs.get("tennis", {}).get("annonce_tournois", True))
        return any(joueur_suivi(j, prefs, listes) for j in e.get("joueurs", []))
    if sport in EQUIPES_DE_FRANCE:
        genre = (e.get("details") or {}).get("genre", "")
        return prefs.get("equipes_de_france", {}).get(genre, True)
    if sport == "natation" and (e.get("details") or {}).get("detail"):
        # courses detaillees : toutes / avec un Francais (defaut) / mes nageurs
        mode = prefs.get("natation_detail", "francais")
        athletes = nageurs_visibles(e, prefs)
        if mode == "francais" and not athletes:
            return False
        if mode == "suivis":
            suivis = {norm(x) for x in prefs.get("natation_athletes", [])}
            if not any(norm(a) in suivis for a in athletes):
                return False
    if sport in PAR_NIVEAU:
        niveau = (e.get("details") or {}).get("niveau", "")
        return prefs.get("niveaux", {}).get(sport, {}).get(niveau, True) is not False
    return True


def garder_notif(e: dict, prefs: dict, listes: dict) -> bool:
    """Pour les notifications : une cloche activee ou coupee a la main dans la
    page (preferences > alertes) l'emporte sur les filtres."""
    a = prefs.get("alertes", {}) or {}
    if e.get("id") in (a.get("retirees") or []):
        return False
    if e.get("id") in (a.get("ajoutees") or []):
        return True
    if est_favori(e, prefs):
        return visible_chaines(e, prefs)
    if e.get("sport") in SANS_ALERTE and e.get("sport") not in (prefs.get("sports") or {}):
        return False
    return garder(e, prefs, listes)
