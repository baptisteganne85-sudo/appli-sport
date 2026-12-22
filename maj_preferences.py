#!/usr/bin/env python3
"""
Recupere les reglages envoyes par la page (bouton "Terminé" des reglages)
et les enregistre dans preferences.json, pour que les notifications suivent.

La page publie les reglages sur un canal ntfy prive : <NTFY_TOPIC>-reglages.
Ce script lit le dernier message de ce canal, verifie son contenu (seules les
cles connues sont gardees) et met a jour preferences.json s'il a change.
reglages_appliques.txt garde l'heure du dernier message applique, pour ne pas
reappliquer un vieux message apres une modification faite a la main.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent
F_PREFS = DOSSIER / "preferences.json"
F_DERNIER = DOSSIER / "reglages_appliques.txt"


def liste_textes(v, maxi=200, long_max=80):
    if not isinstance(v, list):
        return None
    return [str(x)[:long_max] for x in v if isinstance(x, (str, int, float))][:maxi]


NIV = ("monde", "europe", "circuit", "france")
CHAINES = ("canal", "bein", "dazn", "eurosport", "rmc", "prime", "disney", "apple", "ligue1plus", "skweek")
DELAIS = (5, 10, 15, 30, 45, 60, 120)


def nettoyer(recu: dict, actuel: dict) -> dict:
    """Ne garde que la structure attendue ; ignore tout le reste."""
    p = json.loads(json.dumps(actuel))
    if isinstance(recu.get("sports"), dict):
        for k, v in recu["sports"].items():
            if isinstance(v, bool) and len(k) < 30:
                p.setdefault("sports", {})[k] = v
    if isinstance(recu.get("equipes"), dict):
        for k, v in recu["equipes"].items():
            l = liste_textes(v)
            if l is not None and len(k) < 30:
                p.setdefault("equipes", {})[k] = l
    t = recu.get("tennis")
    if isinstance(t, dict):
        for k in ("top10_atp", "top10_wta", "francais", "annonce_tournois"):
            if isinstance(t.get(k), bool):
                p.setdefault("tennis", {})[k] = t[k]
        l = liste_textes(t.get("joueurs"), 50)
        if l is not None:
            p.setdefault("tennis", {})["joueurs"] = l
    e = recu.get("equipes_de_france")
    if isinstance(e, dict):
        for k in ("hommes", "femmes"):
            if isinstance(e.get(k), bool):
                p.setdefault("equipes_de_france", {})[k] = e[k]
    n = recu.get("niveaux")
    if isinstance(n, dict):
        for sp, cles in (("natation", NIV), ("athletisme", NIV), ("pingpong", NIV), ("flechettes", NIV), ("lol", ("lfl", "lec", "lck", "inter")),
                        ("cs2", ("top", "autres")), ("valorant", ("top", "autres")), ("rocketleague", ("top", "autres")),
                        ("dota2", ("top", "autres")), ("r6", ("top", "autres")), ("overwatch", ("top", "autres")), ("trackmania", ("top", "autres")), ("eafc", ("top", "autres")), ("fighting", ("top", "autres")), ("fortnite", ("top", "autres"))):
            if isinstance(n.get(sp), dict):
                for k in cles:
                    if isinstance(n[sp].get(k), bool):
                        p.setdefault("niveaux", {}).setdefault(sp, {})[k] = n[sp][k]
    l = liste_textes(recu.get("favoris"), 60, 60)
    if l is not None:
        p["favoris"] = [x.strip() for x in l if x.strip()]
    l = liste_textes(recu.get("sports_favoris"), 100, 30)
    if l is not None:
        p["sports_favoris"] = l
    c = recu.get("chaines")
    if isinstance(c, dict):
        p["chaines"] = {"actif": c.get("actif") is True,
                        "abonnements": [x for x in (liste_textes(c.get("abonnements"), 20, 20) or []) if x in CHAINES]}
    fs = recu.get("francais_seul")
    if isinstance(fs, dict):
        p["francais_seul"] = {k: v for k, v in fs.items() if isinstance(v, bool) and isinstance(k, str) and len(k) < 30}
    dl = recu.get("delais")
    if isinstance(dl, dict):
        p["delais"] = {k: v for k, v in dl.items() if isinstance(k, str) and len(k) < 30 and v in DELAIS}
    if isinstance(recu.get("sans_spoil"), bool):
        p["sans_spoil"] = recu["sans_spoil"]
    am = recu.get("alerte_mode")
    if isinstance(am, dict):
        p["alerte_mode"] = {k: v for k, v in am.items()
                            if isinstance(k, str) and len(k) < 30 and v in ("chaque", "resume", "session")}
    if recu.get("natation_detail") in ("tout", "francais", "suivis"):
        p["natation_detail"] = recu["natation_detail"]
    l = liste_textes(recu.get("natation_athletes"), 60)
    if l is not None:
        p["natation_athletes"] = l
    a = recu.get("alertes")
    if isinstance(a, dict):
        for k in ("ajoutees", "retirees"):
            l = liste_textes(a.get(k), 300, 200)
            if l is not None:
                p.setdefault("alertes", {})[k] = l
    n = recu.get("notifications")
    if isinstance(n, dict):
        if n.get("minutes_avant") in (15, 30, 60):
            p.setdefault("notifications", {})["minutes_avant"] = n["minutes_avant"]
        if n.get("jours_avant_tournoi") in (3, 7):
            p.setdefault("notifications", {})["jours_avant_tournoi"] = n["jours_avant_tournoi"]
        for k in ("resume_matin", "heures_calmes", "resultats"):
            if isinstance(n.get(k), bool):
                p.setdefault("notifications", {})[k] = n[k]
    return p


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print("NTFY_TOPIC absent : reglages non synchronises")
        return
    url = f"https://ntfy.sh/{topic}-reglages/json?poll=1&since=12h"
    req = urllib.request.Request(url, headers={"User-Agent": "appli-sport"})
    with urllib.request.urlopen(req, timeout=20) as rep:
        lignes = rep.read().decode("utf-8").splitlines()
    messages = [json.loads(l) for l in lignes if l.strip()]
    messages = [m for m in messages if m.get("event") == "message" and m.get("message")]
    if not messages:
        print("Aucun reglage recu")
        return
    dernier = max(messages, key=lambda m: m.get("time", 0))
    deja = int(F_DERNIER.read_text().strip() or 0) if F_DERNIER.exists() else 0
    if dernier.get("time", 0) <= deja:
        print("Reglages deja appliques")
        return
    try:
        recu = json.loads(dernier["message"])
    except json.JSONDecodeError:
        print("Message de reglages illisible, ignore")
        return
    if not isinstance(recu, dict):
        return
    actuel = json.loads(F_PREFS.read_text(encoding="utf-8"))
    nouveau = nettoyer(recu, actuel)
    F_DERNIER.write_text(str(dernier.get("time", 0)))
    if nouveau != actuel:
        F_PREFS.write_text(json.dumps(nouveau, ensure_ascii=False, indent=2), encoding="utf-8")
        print("preferences.json mis a jour depuis la page")
    else:
        print("Reglages identiques")


if __name__ == "__main__":
    main()
