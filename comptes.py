#!/usr/bin/env python3
"""
Comptes « pseudo + code secret » (famille et amis).

La page ne peut pas ecrire dans le depot : elle depose des messages sur une boite
aux lettres ntfy (INBOX), que ce script lit a chaque passage du robot.

Messages acceptes (JSON) :
  inscription : {type, id, pseudo, verif, canal, lier?, horodatage, sports, notifs}
  maj         : {type, id, jeton, horodatage, sports?, notifs?}
  suppression : {type, id, jeton}

Securite (volontairement simple) :
  jeton  = sha256("appli-sport|<id>|<code>")   -> connu seulement de la personne
  verif  = sha256(jeton)                      -> stocke dans comptes/<id>.json (public)
  Une mise a jour n'est appliquee que si sha256(jeton) == verif.
  Le canal ntfy de chaque compte est public (dans comptes/<id>.json) ; seul le
  canal principal (secret GitHub NTFY_TOPIC) reste cache : un compte peut le
  reprendre a l'inscription en prouvant qu'il le connait (lier = sha256(canal)).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from maj_preferences import nettoyer

DOSSIER = Path(__file__).resolve().parent
D_COMPTES = DOSSIER / "comptes"
F_ETAT = DOSSIER / "comptes_etat.json"
INBOX = "appli-sport-comptes-k7q2m9x4wd"      # meme valeur dans index.html
RE_ID = re.compile(r"^[a-z0-9]{3,20}$")
RE_HEX = re.compile(r"^[0-9a-f]{64}$")
RE_CANAL = re.compile(r"^appli-sport-[a-z0-9]{12,32}$")


def sha(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def lire_url(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "appli-sport"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8")


def messages_inbox(etat: dict) -> list[dict]:
    since = etat.get("dernier_id") or "24h"
    try:
        lignes = lire_url(f"https://ntfy.sh/{INBOX}/json?poll=1&since={since}").splitlines()
    except Exception as e:
        print("Boite aux lettres illisible :", e)
        return []
    sortie = []
    for l in lignes:
        try:
            m = json.loads(l)
        except json.JSONDecodeError:
            continue
        if m.get("event") != "message" or m.get("id") == etat.get("dernier_id"):
            continue
        if m.get("time", 0) < etat.get("dernier_temps", 0):
            continue
        texte = m.get("message") or ""
        pj = m.get("attachment") or {}
        if pj.get("url") and int(pj.get("size") or 0) < 200_000:   # message trop long : ntfy l'a mis en piece jointe
            try:
                texte = lire_url(pj["url"])
            except Exception:
                continue
        try:
            corps = json.loads(texte)
        except json.JSONDecodeError:
            continue
        if isinstance(corps, dict):
            sortie.append((m, corps))
    sortie.sort(key=lambda x: x[0].get("time", 0))
    return sortie


def fichier(id_: str) -> Path:
    return D_COMPTES / f"{id_}.json"


def lire(id_: str) -> dict | None:
    f = fichier(id_)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def ecrire(c: dict):
    D_COMPTES.mkdir(exist_ok=True)
    fichier(c["id"]).write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")


def appliquer(corps: dict, defaut: dict, topic_principal: str) -> str:
    t, id_ = corps.get("type"), str(corps.get("id") or "")
    if not RE_ID.match(id_):
        return "identifiant invalide"
    actuel = lire(id_)
    if t == "inscription":
        if actuel:
            return f"{id_} : pseudo deja pris"
        verif, canal = str(corps.get("verif") or ""), str(corps.get("canal") or "")
        if not RE_HEX.match(verif):
            return "verif invalide"
        if topic_principal and corps.get("lier") == sha(topic_principal):
            canal = "principal"
        elif not RE_CANAL.match(canal):
            return "canal invalide"
        c = {"id": id_, "pseudo": str(corps.get("pseudo") or id_)[:24], "verif": verif, "canal": canal,
             "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "horodatage": int(corps.get("horodatage") or 0),
             "sports": nettoyer(corps.get("sports") or {}, defaut),
             "notifs": nettoyer(corps.get("notifs") or {}, defaut)}
        ecrire(c)
        return f"{id_} : compte cree" + (" (canal principal)" if canal == "principal" else "")
    if not actuel:
        return f"{id_} : compte inconnu"
    if sha(str(corps.get("jeton") or "")) != actuel.get("verif"):
        return f"{id_} : code incorrect, ignore"
    if t == "suppression":
        fichier(id_).unlink()
        return f"{id_} : compte supprime"
    if t == "maj":
        h = int(corps.get("horodatage") or 0)
        if h and h <= int(actuel.get("horodatage") or 0):
            return f"{id_} : reglages plus anciens que ceux enregistres, ignores"
        for k in ("sports", "notifs"):
            if isinstance(corps.get(k), dict):
                actuel[k] = nettoyer(corps[k], actuel.get(k) or defaut)
        actuel["horodatage"] = h or actuel.get("horodatage", 0)
        actuel["maj_le"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        ecrire(actuel)
        return f"{id_} : reglages mis a jour"
    return "type inconnu"


def main():
    etat = json.loads(F_ETAT.read_text(encoding="utf-8")) if F_ETAT.exists() else {}
    defaut = json.loads((DOSSIER / "preferences.json").read_text(encoding="utf-8"))
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    msgs = messages_inbox(etat)
    if not msgs:
        print("Comptes : rien de neuf")
        return
    for m, corps in msgs:
        try:
            print("Comptes :", appliquer(corps, defaut, topic))
        except Exception as e:
            print("Comptes : message ignore", type(e).__name__, e)
        etat = {"dernier_id": m.get("id"), "dernier_temps": m.get("time", 0)}
    F_ETAT.write_text(json.dumps(etat), encoding="utf-8")


if __name__ == "__main__":
    main()
