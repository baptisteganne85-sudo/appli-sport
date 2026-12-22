#!/usr/bin/env python3
"""
Programme les notifications (appli ntfy) des evenements qui interessent
l'utilisateur, d'apres preferences.json.

Le robot passe environ une fois par heure. A chaque passage, chaque alerte dont
l'heure d'envoi tombe dans les 70 prochaines minutes est confiee a ntfy avec un
delai : ntfy la delivre a l'heure exacte, meme si le robot ne repasse pas.

Heure d'envoi :
- match / course avec horaire : X minutes avant (preferences > notifications > minutes_avant)
- resume du matin (resume_matin, actif par defaut) : a 8h, UNE notification avec le
  programme du jour, les epreuves sans horaire et les matchs de la nuit suivante
  (sans resume : une alerte a 8h par epreuve sans horaire)
- heures calmes (heures_calmes, actif par defaut) : aucune alerte entre 23h et 7h ;
  ces matchs figurent dans le resume du matin de la veille
- debut d'un tournoi de tennis : N jours avant (jours_avant_tournoi) a 8h, avec les joueurs a suivre

envoyes.json garde la trace des alertes deja confiees (jamais deux fois la meme).
Le canal ntfy est lu dans la variable d'environnement NTFY_TOPIC (secret GitHub).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from filtres import a_suivre_tournoi, garder, garder_notif, nageurs_visibles, vue

DOSSIER = Path(__file__).resolve().parent
TZ = ZoneInfo("Europe/Paris")
HORIZON = timedelta(minutes=70)   # un peu plus d'une heure : marge si le robot passe en retard
CALME_DEBUT, CALME_FIN = 23, 7      # heures calmes (heure de Paris)
# moment des alertes par sport (preferences > alerte_mode) : chaque | resume | session (natation)
MODE_DEFAUT = {"ski_alpin": "resume", "ski_fond": "resume", "saut": "resume", "natation": "session",
               "combine_nordique": "resume", "snowboard": "resume", "freestyle": "resume",
               "flechettes": "resume"}   # Mondiaux PDC : une session par apres-midi/soir, sinon trop d'alertes
HEURE_RESUME = 8
ICONES = {"f1": "🏎️", "biathlon": "🎯", "ldc": "⚽", "ligue1": "⚽", "ligue2": "⚽", "ligue3": "⚽",
          "top14": "🏉", "rugby": "🏉", "nba": "🏀", "wnba": "🏀", "mls": "⚽", "eredivisie": "⚽", "liga_portugal": "⚽", "saudi": "⚽", "libertadores": "⚽", "six_nations": "🏉", "six_nations_fem": "🏉", "golf_dp": "⛳", "cyclocross": "🚴", "dakar": "🏜️", "bobsleigh": "🛷", "wsbk": "🏍️", "tennis": "🎾", "cyclisme": "🚴", "handball": "🤾",
          "basket": "🏀", "volley": "🏐", "pingpong": "🏓", "badminton": "🏸", "natation": "🏊",
          "athletisme": "🏃", "europa": "⚽", "conference": "⚽", "coupe_france": "⚽", "foot_edf": "⚽",
          "euroligue": "🏀", "hand_ldc": "🤾", "motogp": "🏍️", "wrc": "🚗", "endurance": "🏁",
          "ski_alpin": "⛷️", "ski_fond": "⛷️", "saut": "🎿", "patinage": "⛸️", "voile": "⛵", "golf": "⛳", "lol": "🎮", "cs2": "🎮", "valorant": "🎮", "rocketleague": "🎮", "flechettes": "🎯",
          "premier_league": "⚽", "liga": "⚽", "serie_a": "⚽", "bundesliga": "⚽", "foot_fem": "⚽", "ldc_fem": "⚽",
          "champions_cup": "🏉", "nfl": "🏈", "nhl": "🏒", "ufc": "🥊", "judo": "🥋", "formule_e": "🏎️", "indycar": "🏎️",
          "nascar": "🏁", "combine_nordique": "🎿", "snowboard": "🏂", "freestyle": "⛷️", "snooker": "🎱", "course_route": "🏃",
          "betclic_elite": "🏀", "starligue": "🤾", "prod2": "🏉", "magnus": "🏒", "rugby7": "🏉", "petanque": "🎳", "surf": "🏄", "padel": "🎾", "boxe": "🥊", "gym": "🤸", "escrime": "🤺", "shorttrack": "⛸️", "dota2": "🎮", "r6": "🎮", "overwatch": "🎮", "trackmania": "🎮", "eafc": "🎮", "fighting": "🎮", "fortnite": "🎮"}


class EnvoiImpossible(Exception):
    pass


def envoyer(topic: str, titre: str, message: str, a_quand: datetime | None = None):
    """Confie le message a ntfy. ntfy limite le nombre d'envois par adresse (erreur 429,
    frequente depuis les serveurs partages de GitHub) : on reessaie 3 fois, puis on
    abandonne SANS planter, l'alerte sera retentee au passage suivant du robot."""
    corps = {"topic": topic, "title": titre, "message": message}
    if a_quand is not None:
        corps["delay"] = str(int(a_quand.timestamp()))   # ntfy delivre a cette heure-la
    donnees = json.dumps(corps).encode("utf-8")
    for essai, attente in enumerate((0, 10, 30, 60)):
        if attente:
            time.sleep(attente)
        try:
            req = urllib.request.Request("https://ntfy.sh/", data=donnees,
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=20).read()
            return
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504):
                raise EnvoiImpossible(f"ntfy a refuse ({e.code})") from e
            print(f"ntfy occupe ({e.code}), nouvel essai...")
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"ntfy injoignable ({e}), nouvel essai...")
    raise EnvoiImpossible("ntfy indisponible apres 4 essais")


BLOQUE = False


def essayer(topic, titre, message, a_quand=None) -> bool:
    """True si ntfy a accepte. Apres un echec, on n'insiste plus pendant ce passage :
    les alertes restantes ne sont pas marquees envoyees et repartiront dans 1 h."""
    global BLOQUE
    if BLOQUE:
        return False
    try:
        envoyer(topic, titre, message, a_quand)
        return True
    except EnvoiImpossible as e:
        BLOQUE = True
        print("ATTENTION", e, "- reessai au prochain passage")
        return False


def chaines(e):
    return " / ".join(e["diffuseurs"]) + (" (en clair)" if e.get("en_clair") else "")


def a_heure(jour, heure):
    return datetime(jour.year, jour.month, jour.day, heure, 0, tzinfo=TZ).astimezone(timezone.utc)


def en_heures_calmes(dt):
    h = dt.astimezone(TZ).hour
    return h >= CALME_DEBUT or h < CALME_FIN


def plan(e, maintenant, minutes_avant, jours_tournoi):
    """Renvoie (heure d'envoi, fin de validite) de l'alerte d'un evenement."""
    debut = datetime.fromisoformat(e["debut_utc"])
    if e.get("type") == "tournoi":
        jour = (debut - timedelta(days=jours_tournoi)).astimezone(TZ).date()
        return a_heure(jour, HEURE_RESUME), debut
    if not e.get("heure_connue", True):
        jour = debut.astimezone(TZ).date()
        huit = datetime(jour.year, jour.month, jour.day, 8, 0, tzinfo=TZ).astimezone(timezone.utc)
        fin_jour = datetime(jour.year, jour.month, jour.day, 22, 0, tzinfo=TZ).astimezone(timezone.utc)
        return huit, fin_jour
    return debut - timedelta(minutes=minutes_avant), debut


def texte(e, prefs, listes, quand_envoi):
    """Titre et message de l'alerte, rediges pour le moment ou elle sera lue."""
    debut = datetime.fromisoformat(e["debut_utc"])
    icone = ICONES.get(e["sport"], "")
    if e.get("type") == "tournoi":
        jours = max(1, round((debut - quand_envoi).total_seconds() / 86400))
        suivre = a_suivre_tournoi(prefs, listes)
        titre = f"{icone} {e['competition']} commence dans {jours} jour{'s' if jours > 1 else ''}"
        message = (f"{(e.get('details') or {}).get('niveau', '')} · 📺 {chaines(e)}\n"
                   + (f"À suivre : {', '.join(suivre[:12])}" if suivre else ""))
    elif not e.get("heure_connue", True):
        titre = f"{icone} Aujourd'hui : {e['titre']}"
        message = f"{e['competition']}\n📺 {chaines(e)}"
    else:
        minutes = max(1, round((debut - quand_envoi).total_seconds() / 60))
        titre = f"{icone} {e['titre']}"
        message = (f"{e['competition']} · dans {minutes} min, à {debut.astimezone(TZ):%H:%M}\n"
                   f"📺 {chaines(e)}")
    return titre.strip(), message


def ligne(e, avec_heure=True):
    debut = datetime.fromisoformat(e["debut_utc"]).astimezone(TZ)
    h = f"{debut:%H:%M}" if avec_heure and e.get("heure_connue", True) else "Journée"
    return f"{h} {ICONES.get(e['sport'], '•')} {e['titre']} · {' / '.join(e['diffuseurs'])}"


def regrouper_natation(evts):
    """Dans le resume : une ligne par session de natation au lieu d'une par course."""
    autres, sessions = [], {}
    for e in evts:
        d = e.get("details") or {}
        if e["sport"] == "natation" and d.get("detail") and d.get("session"):
            sessions.setdefault((e["competition"], d.get("lieu"), d.get("jour"), d["session"]), []).append(e)
        else:
            autres.append(e)
    for (compet, lieu, jour, session), courses in sessions.items():
        courses.sort(key=lambda e: e["debut_utc"])
        premiere = dict(courses[0])
        premiere["titre"] = f"{lieu or compet} — {session}{f' (jour {jour})' if jour else ''} ({len(courses)} course{'s' if len(courses) > 1 else ''})"
        autres.append(premiere)
    return autres


def resume_du_jour(evts, jour, minutes_avant=30):
    """Titre et message du resume de 8h pour la date `jour` (heure de Paris), ou None."""
    nuit_deb, nuit_fin = a_heure(jour, CALME_DEBUT), a_heure(jour + timedelta(days=1), CALME_FIN)
    journee, sans_heure, nuit = [], [], []
    for e in regrouper_natation(evts):
        if e.get("type") == "tournoi":
            continue
        d = datetime.fromisoformat(e["debut_utc"])
        if not e.get("heure_connue", True):
            if d.astimezone(TZ).date() == jour:
                sans_heure.append(e)
        elif nuit_deb <= d - timedelta(minutes=minutes_avant) < nuit_fin:
            nuit.append(e)           # alerte en heures calmes : annoncee ici, la veille
        elif a_heure(jour, HEURE_RESUME) <= d < nuit_fin:
            journee.append(e)
    if not (journee or sans_heure or nuit):
        return None
    lignes = [ligne(e) for e in sorted(journee, key=lambda e: e["debut_utc"])]
    lignes += [ligne(e, False) for e in sans_heure]
    if nuit:
        lignes.append("🌙 Cette nuit :")
        lignes += [ligne(e) for e in sorted(nuit, key=lambda e: e["debut_utc"])]
    if len(lignes) > 16:
        lignes = lignes[:15] + [f"… et {len(lignes) - 15} autres dans l'appli"]
    n = len(journee) + len(sans_heure) + len(nuit)
    titre = f"☀️ Ton programme du jour ({n})"
    return titre, "\n".join(lignes)


def texte_resultat(r, prefs):
    icone = ICONES.get(r["sport"], "🏆")
    if prefs.get("sans_spoil"):
        return f"{icone} Terminé : {r['titre']}", f"{r['competition']} · le résultat est dans l'onglet Résultats"
    if r.get("score"):
        corps = r["score"] + (f" · vainqueur : {r['gagnant']}" if r.get("gagnant") and r["gagnant"] != "Match nul" else "")
    else:
        corps = "\n".join(r.get("lignes") or []) or f"Vainqueur : {r.get('gagnant', '')}"
    return f"{icone} {r['titre']}", f"{r['competition']}\n{corps}"


def purger(envoyes: dict, maintenant) -> dict:
    seuil = maintenant - timedelta(days=10)
    return {k: v for k, v in envoyes.items() if datetime.fromisoformat(v) > seuil}


def traiter(nom: str, topic: str, prefs: dict, donnees: dict, envoyes: dict, maintenant) -> dict:
    """Programme les alertes d'UNE personne (canal ntfy + reglages). Modifie et renvoie `envoyes`."""
    print(f"--- {nom} ---")
    listes = donnees.get("listes", {})
    n = prefs.get("notifications", {})
    minutes_avant = int(n.get("minutes_avant", 30))
    jours_tournoi = int(n.get("jours_avant_tournoi", 7))
    resume = n.get("resume_matin", True) is not False
    calme = n.get("heures_calmes", True) is not False

    nb_direct = nb_programme = 0

    suivis = [vue(e, prefs) for e in donnees.get("evenements", []) if garder_notif(e, prefs, listes)]
    # delai d'alerte propre a un sport (Alertes > sport > « Prévenir »), sinon le reglage general
    delais = prefs.get("delais") or {}
    delai = lambda sport: int(delais.get(sport) or minutes_avant)
    modes = prefs.get("alerte_mode") or {}
    mode = lambda sport: modes.get(sport) or MODE_DEFAUT.get(sport, "chaque")

    # resume du matin : un seul message a 8h
    if resume:
        jour = maintenant.astimezone(TZ).date()
        for j in (jour, jour + timedelta(days=1)):
            cle = f"resume:{j.isoformat()}"
            envoi = a_heure(j, HEURE_RESUME)
            if cle in envoyes or envoi > maintenant + HORIZON or maintenant >= a_heure(j, 12):
                continue
            contenu = resume_du_jour(suivis, j, minutes_avant)
            if contenu:
                programme = envoi > maintenant + timedelta(seconds=30)
                if not essayer(topic, contenu[0], contenu[1], envoi if programme else None):
                    continue
                print(("Programme a 8h : " if programme else "Envoye : ") + contenu[0])
                nb_programme += programme
                nb_direct += not programme
            envoyes[cle] = maintenant.isoformat()

    # natation, une alerte par session : « Pekin — Finales (jour 6) » avant la premiere course suivie
    sessions = {}
    for e in suivis:
        d = e.get("details") or {}
        if e["sport"] == "natation" and d.get("detail") and d.get("session") and mode("natation") == "session":
            sessions.setdefault((e["competition"], d.get("lieu"), d.get("jour"), d["session"]), []).append(e)
    for (compet, lieu, jour, session), courses in sessions.items():
        courses.sort(key=lambda e: e["debut_utc"])
        cle = "session:" + "|".join(str(x) for x in (compet, lieu, jour, session))
        premiere = datetime.fromisoformat(courses[0]["debut_utc"])
        envoi = premiere - timedelta(minutes=delai("natation"))
        if cle in envoyes or maintenant >= premiere or envoi > maintenant + HORIZON:
            continue
        if calme and en_heures_calmes(envoi):
            envoyes[cle] = maintenant.isoformat()        # nuit : deja annonce dans le resume de la veille
            continue
        lignes = []
        for c in courses:
            noms = nageurs_visibles(c, prefs)
            lignes.append(f"{datetime.fromisoformat(c['debut_utc']).astimezone(TZ):%H:%M} {c['titre']}"
                          + (f" · 🇫🇷 {', '.join(noms)}" if noms else ""))
        titre = f"🏊 {lieu or compet} — {session}{f' (jour {jour})' if jour else ''}"
        message = (f"Début à {premiere.astimezone(TZ):%H:%M} · 📺 {chaines(courses[0])}\n" + "\n".join(lignes[:12]))
        programme = envoi > maintenant + timedelta(seconds=30)
        if not essayer(topic, titre, message, envoi if programme else None):
            continue
        envoyes[cle] = maintenant.isoformat()
        nb_programme += programme
        nb_direct += not programme
        print(("Programme : " if programme else "Envoye : ") + titre)

    for e in suivis:
        if e["id"] in envoyes:
            continue
        if e["sport"] == "natation" and (e.get("details") or {}).get("session") and mode("natation") == "session":
            continue                      # deja dans l'alerte de session
        if resume and mode(e["sport"]) == "resume" and e.get("type") != "tournoi":
            continue                      # ce sport n'est annonce que dans le resume du matin
        if resume and not e.get("heure_connue", True) and e.get("type") != "tournoi":
            continue                      # deja dans le resume du matin
        envoi, fin = plan(e, maintenant, delai(e["sport"]), jours_tournoi)
        if calme and e.get("heure_connue", True) and e.get("type") != "tournoi" and en_heures_calmes(envoi):
            continue                      # heures calmes : annonce dans le resume de la veille
        if maintenant >= fin or envoi > maintenant + HORIZON:
            continue                      # trop tard, ou trop tot (un prochain passage s'en chargera)
        # ntfy demande au moins 10 s de delai : sinon on envoie tout de suite
        programme = envoi > maintenant + timedelta(seconds=30)
        quand = envoi if programme else maintenant
        titre, message = texte(e, prefs, listes, quand)
        if not essayer(topic, titre, message, envoi if programme else None):
            continue
        envoyes[e["id"]] = maintenant.isoformat()
        if programme:
            nb_programme += 1
            print(f"Programme a {envoi.astimezone(TZ):%d/%m %H:%M} :", titre)
        else:
            nb_direct += 1
            print("Envoye :", titre)

    # resultats en fin de match (option « Résultats », desactivee par defaut)
    if n.get("resultats") is True and not (calme and en_heures_calmes(maintenant)):
        for r in donnees.get("resultats", []):
            if r["id"] in envoyes or not garder(r, prefs, listes):
                continue
            if datetime.fromisoformat(r["date_utc"]) < maintenant - timedelta(hours=12):
                envoyes[r["id"]] = maintenant.isoformat()     # trop ancien : on ne rattrape pas
                continue
            titre, message = texte_resultat(r, prefs)
            if not essayer(topic, titre, message):
                break
            envoyes[r["id"]] = maintenant.isoformat()
            nb_direct += 1
            print("Resultat :", titre)

    print(f"{nb_direct} envoyee(s) tout de suite, {nb_programme} programmee(s) chez ntfy")
    return envoyes


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    f = DOSSIER / "evenements.json"
    if not f.exists():
        print("Pas encore d'evenements.json")
        return
    donnees = json.loads(f.read_text(encoding="utf-8"))
    fr = DOSSIER / "resultats.json"
    if "resultats" not in donnees and fr.exists():
        donnees["resultats"] = json.loads(fr.read_text(encoding="utf-8")).get("resultats", [])
    maintenant = datetime.now(timezone.utc)
    comptes = lire_comptes()

    # canal principal (secret NTFY_TOPIC) : reglages de preferences.json,
    # sauf si un compte a repris ce canal (il en devient alors le seul maitre)
    principal = next((c for c in comptes if c.get("canal") == "principal"), None)
    if topic:
        f_env = DOSSIER / "envoyes.json"
        envoyes = json.loads(f_env.read_text(encoding="utf-8")) if f_env.exists() else {}
        if principal:
            prefs = principal.get("notifs") or {}
            nom = f"compte {principal['pseudo']} (canal principal)"
        else:
            prefs = json.loads((DOSSIER / "preferences.json").read_text(encoding="utf-8"))
            nom = "canal principal"
        envoyes = traiter(nom, topic, prefs, donnees, envoyes, maintenant)
        f_env.write_text(json.dumps(purger(envoyes, maintenant), ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        print("NTFY_TOPIC absent : canal principal ignore")

    # les autres comptes (famille, amis) : chacun son canal
    f_ec = DOSSIER / "comptes_envoyes.json"
    tous = json.loads(f_ec.read_text(encoding="utf-8")) if f_ec.exists() else {}
    for c in comptes:
        if c.get("canal") == "principal" or not c.get("canal"):
            continue
        env = traiter(f"compte {c['pseudo']}", c["canal"], c.get("notifs") or {}, donnees,
                      tous.get(c["id"], {}), maintenant)
        tous[c["id"]] = purger(env, maintenant)
    tous = {k: v for k, v in tous.items() if any(c["id"] == k for c in comptes)}
    f_ec.write_text(json.dumps(tous, ensure_ascii=False, indent=1), encoding="utf-8")


def lire_comptes() -> list[dict]:
    d = DOSSIER / "comptes"
    sortie = []
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(c, dict) and c.get("id") and c.get("pseudo"):
                sortie.append(c)
        except (OSError, json.JSONDecodeError):
            print("Compte illisible :", f.name)
    return sortie


if __name__ == "__main__":
    main()
