#!/usr/bin/env python3
"""
Envoie les notifications (appli ntfy) pour les evenements qui interessent
l'utilisateur, d'apres preferences.json.

- match / course avec horaire : X minutes avant (preferences > notifications > minutes_avant)
- course sans horaire connu (cyclisme) : le jour meme, a partir de 8h
- debut d'un tournoi de tennis : N jours avant (jours_avant_tournoi), avec les joueurs a suivre

envoyes.json garde la trace des alertes deja parties (jamais deux fois la meme).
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
ICONES = {"f1": "🏎️", "biathlon": "🎯", "ldc": "⚽", "ligue1": "⚽", "ligue2": "⚽", "ligue3": "⚽",
          "top14": "🏉", "rugby": "🏉", "nba": "🏀", "tennis": "🎾", "cyclisme": "🚴", "handball": "🤾", "basket": "🏀", "volley": "🏐",
          "pingpong": "🏓", "badminton": "🏸"}


def envoyer(topic: str, titre: str, message: str):
    corps = {"topic": topic, "title": titre, "message": message}
    req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(corps).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=20).read()


def chaines(e):
    return " / ".join(e["diffuseurs"]) + (" (en clair)" if e.get("en_clair") else "")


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
    nb = 0

    for e in donnees.get("evenements", []):
        if e["id"] in envoyes or not garder_notif(e, prefs, listes):
            continue
        debut = datetime.fromisoformat(e["debut_utc"])
        icone = ICONES.get(e["sport"], "")
        titre = message = None

        if e.get("type") == "tournoi":
            if maintenant < debut <= maintenant + timedelta(days=jours_tournoi):
                jours = max(1, round((debut - maintenant).total_seconds() / 86400))
                suivre = a_suivre_tournoi(prefs, listes)
                titre = f"{icone} {e['competition']} commence dans {jours} jour{'s' if jours > 1 else ''}"
                message = (f"{(e.get('details') or {}).get('niveau', '')} · 📺 {chaines(e)}\n"
                           + (f"À suivre : {', '.join(suivre[:12])}" if suivre else ""))
        elif not e.get("heure_connue", True):
            jour = debut.astimezone(TZ).date()
            local = maintenant.astimezone(TZ)
            if local.date() == jour and local.hour >= 8:
                titre = f"{icone} Aujourd'hui : {e['titre']}"
                message = f"{e['competition']}\n📺 {chaines(e)}"
        elif maintenant < debut <= maintenant + timedelta(minutes=minutes_avant):
            minutes = round((debut - maintenant).total_seconds() / 60)
            titre = f"{icone} {e['titre']}"
            message = (f"{e['competition']} · dans {minutes} min, à {debut.astimezone(TZ):%H:%M}\n"
                       f"📺 {chaines(e)}")

        if titre:
            envoyer(topic, titre.strip(), message)
            envoyes[e["id"]] = maintenant.isoformat()
            nb += 1
            print("Notifie :", titre)

    seuil = maintenant - timedelta(days=10)
    envoyes = {k: v for k, v in envoyes.items() if datetime.fromisoformat(v) > seuil}
    f_env.write_text(json.dumps(envoyes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{nb} notification(s) envoyee(s)")


if __name__ == "__main__":
    main()
