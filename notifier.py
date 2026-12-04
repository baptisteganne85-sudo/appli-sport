#!/usr/bin/env python3
"""
Envoie une notification sur le telephone (appli ntfy) peu avant chaque evenement.

- lit evenements.json (produit par semaine_sport.py)
- envoie une alerte pour chaque evenement qui commence dans les X prochaines minutes
- note les alertes deja envoyees dans envoyes.json pour ne jamais envoyer deux fois

Le nom du canal ntfy est lu dans la variable d'environnement NTFY_TOPIC
(secret GitHub : il n'apparait jamais dans le code).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DOSSIER = Path(__file__).resolve().parent
PREVENIR_MINUTES = int(os.environ.get("PREVENIR_MINUTES", "30"))
TZ = ZoneInfo("Europe/Paris")
ICONES = {"f1": "🏎️", "biathlon": "🎯", "ligue_des_champions": "⚽"}


def envoyer(topic: str, titre: str, message: str, tags: str):
    # publication en JSON : accepte les accents et emojis sans souci d'encodage
    corps = {"topic": topic, "title": titre, "message": message, "tags": [tags]}
    req = urllib.request.Request(
        "https://ntfy.sh/",
        data=json.dumps(corps).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=20).read()


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        sys.exit("NTFY_TOPIC manquant : ajoute le secret dans GitHub.")

    fichier = DOSSIER / "evenements.json"
    if not fichier.exists():
        print("Pas encore d'evenements.json")
        return
    evenements = json.loads(fichier.read_text(encoding="utf-8")).get("evenements", [])

    f_envoyes = DOSSIER / "envoyes.json"
    envoyes = json.loads(f_envoyes.read_text(encoding="utf-8")) if f_envoyes.exists() else {}

    maintenant = datetime.now(timezone.utc)
    limite = maintenant + timedelta(minutes=PREVENIR_MINUTES)
    nb = 0
    for e in evenements:
        debut = datetime.fromisoformat(e["debut_utc"])
        if not (maintenant < debut <= limite) or e["id"] in envoyes:
            continue
        minutes = round((debut - maintenant).total_seconds() / 60)
        heure = debut.astimezone(TZ).strftime("%H:%M")
        clair = " (en clair)" if e.get("en_clair") else ""
        titre = f"{ICONES.get(e['sport'], '')} {e['titre']}".strip()
        message = (f"Dans {minutes} min, à {heure}\n"
                   f"📺 {' / '.join(e['diffuseurs'])}{clair}")
        envoyer(topic, titre, message, "tv")
        envoyes[e["id"]] = maintenant.isoformat()
        nb += 1
        print("Notifie :", e["titre"])

    # on oublie les alertes de plus de 3 jours pour garder un fichier leger
    seuil = maintenant - timedelta(days=3)
    envoyes = {k: v for k, v in envoyes.items() if datetime.fromisoformat(v) > seuil}
    f_envoyes.write_text(json.dumps(envoyes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{nb} notification(s) envoyee(s)")


if __name__ == "__main__":
    main()
