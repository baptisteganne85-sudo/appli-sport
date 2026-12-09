"""
Filtres de l'appli sport (memes regles que dans la page index.html).
Decide si un evenement interesse l'utilisateur, d'apres preferences.json.
"""

from __future__ import annotations

import unicodedata

CLUBS = {"ldc", "ligue1", "ligue2", "ligue3", "top14", "nba", "wnba",
         "europa", "conference", "coupe_france", "euroligue", "hand_ldc", "lol",
         "premier_league", "liga", "serie_a", "bundesliga", "foot_fem", "ldc_fem", "champions_cup", "nfl", "nhl",
         "cs2", "valorant", "rocketleague"}
# sports ajoutes le 7/12/2026 : affiches par defaut, mais pas d'alerte tant qu'ils ne sont pas actives
SANS_ALERTE = {"wnba", "premier_league", "liga", "serie_a", "bundesliga", "foot_fem", "ldc_fem", "champions_cup", "nfl", "nhl",
               "ufc", "judo", "formule_e", "indycar", "nascar", "combine_nordique", "snowboard", "freestyle", "snooker",
               "course_route", "cs2", "valorant", "rocketleague"}
EQUIPES_DE_FRANCE = {"rugby", "handball", "basket", "volley", "badminton", "foot_edf"}
# sports filtres par niveau : monde, europe, circuit (meetings, Coupe du monde), france
PAR_NIVEAU = {"natation", "athletisme", "pingpong", "flechettes"}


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


def garder(e: dict, prefs: dict, listes: dict) -> bool:
    sport = e.get("sport")
    if not prefs.get("sports", {}).get(sport, True):
        return False
    if sport in ("lol", "cs2", "valorant", "rocketleague") and prefs.get("niveaux", {}).get(sport, {}).get((e.get("details") or {}).get("niveau", ""), True) is False:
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
    if e.get("sport") in SANS_ALERTE and e.get("sport") not in (prefs.get("sports") or {}):
        return False
    return garder(e, prefs, listes)
