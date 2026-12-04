#!/usr/bin/env python3
"""
Programme les notifications (appli ntfy) des evenements qui interessent
l'utilisateur, d'apres preferences.json.

Le robot passe environ une fois par heure. A chaque passage, chaque alerte dont
l'heure d'envoi tombe dans les 70 prochaines minutes est confiee a ntfy avec un
delai : ntfy la delivre a l'heure exacte, meme si le robot ne repasse pas.

Heure d'envoi :
- match / course avec horaire : X minutes avant (preferences > notifications > minutes_avant)
- course sans horaire connu (cyclisme) : le jour meme a 8h
- debut d'un tournoi de tennis : N jours avant (jours_avant_tournoi), avec les joueurs a suivre

envoyes.json garde la trace des alertes deja confiees (jamais deux fois la meme).
Le canal ntfy est lu dans la variable d'environnement NTFY_TOPIC (secret GitHub).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from filtres import a_suivre_tournoi, garder_notif

DOSSIER = Path(__file__).resolve().parent
TZ = ZoneInfo("Europe/Paris")
HORIZON = timedelta(minutes=70)   # un peu plus d'une heure : marge si le robot passe en retard
ICONES = {"f1": "🏎️", "biathlon": "🎯", "ldc": "⚽", "ligue1": "⚽", "ligue2": "⚽", "ligue3": "⚽",
          "top14": "🏉", "rugby": "🏉", "nba": "🏀", "tennis": "🎾", "cyclisme": "🚴", "handball": "🤾",
          "basket": "🏀", "volley": "🏐", "pingpong": "🏓", "badminton": "🏸"}


def envoyer(topic: str, titre: str, message: str, a_quand: datetime | None = None):
    corps = {"topic": topic, "title": titre, "message": message}
    if a_quand is not None:
        corps["delay"] = str(int(a_quand.timestamp()))   # ntfy delivre a cette heure-la
    req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(corps).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=20).read()


def chaines(e):
    return " / ".join(e["diffuseurs"]) + (" (en clair)" if e.get("en_clair") else "")


def plan(e, maintenant, minutes_avant, jours_tournoi):
    """Renvoie (heure d'envoi, fin de validite) de l'alerte d'un evenement."""
    debut = datetime.fromisoformat(e["debut_utc"])
    if e.get("type") == "tournoi":
        return debut - timedelta(days=jours_tournoi), debut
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


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        sys.exit("NTFY_TOPIC manquant : ajoute le secret dans GitHub.")
    f = DOSSIER / "evenements.json"
    if not f.exists():
        print("Pas encore d'evenements.json")
        return
    donnees = json.loads(f.read_text(encoding="utf-8"))
    prefs = json.loads((DOSSIER / "preferences.json").read_text(encoding="utf-8"))
    listes = donnees.get("listes", {})
    n = prefs.get("notifications", {})
    minutes_avant = int(n.get("minutes_avant", 30))
    jours_tournoi = int(n.get("jours_avant_tournoi", 7))

    f_env = DOSSIER / "envoyes.json"
    envoyes = json.loads(f_env.read_text(encoding="utf-8")) if f_env.exists() else {}
    maintenant = datetime.now(timezone.utc)
    nb_direct = nb_programme = 0

    for e in donnees.get("evenements", []):
        if e["id"] in envoyes or not garder_notif(e, prefs, listes):
            continue
        envoi, fin = plan(e, maintenant, minutes_avant, jours_tournoi)
        if maintenant >= fin or envoi > maintenant + HORIZON:
            continue                      # trop tard, ou trop tot (un prochain passage s'en chargera)
        # ntfy demande au moins 10 s de delai : sinon on envoie tout de suite
        programme = envoi > maintenant + timedelta(seconds=30)
        quand = envoi if programme else maintenant
        titre, message = texte(e, prefs, listes, quand)
        envoyer(topic, titre, message, envoi if programme else None)
        envoyes[e["id"]] = maintenant.isoformat()
        if programme:
            nb_programme += 1
            print(f"Programme a {envoi.astimezone(TZ):%d/%m %H:%M} :", titre)
        else:
            nb_direct += 1
            print("Envoye :", titre)

    seuil = maintenant - timedelta(days=10)
    envoyes = {k: v for k, v in envoyes.items() if datetime.fromisoformat(v) > seuil}
    f_env.write_text(json.dumps(envoyes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{nb_direct} envoyee(s) tout de suite, {nb_programme} programmee(s) chez ntfy")


if __name__ == "__main__":
    main()
