#!/usr/bin/env python3
"""Script de garde des séances Claude Code (crochet PreToolUse).

Claude Code le lance avant chaque écriture de fichier, chaque commande et,
selon le dépôt, chaque appel à un connecteur. Il applique les règles de
`regles.json`, rangé à côté de lui :

- un fichier protégé ne se modifie pas à la main (refus) ou seulement après
  confirmation (question posée à la personne) ;
- une commande dangereuse est refusée ou soumise à confirmation ;
- aucune clé, aucun jeton, aucune adresse de webhook n'entre dans le dépôt,
  ni par une écriture, ni par un enregistrement (commit), ni par un envoi (push) ;
- dans un dépôt public, aucune donnée personnelle (e-mail, téléphone) en
  dehors de la liste des adresses autorisées ;
- avant un envoi sur GitHub, des contrôles propres au dépôt.

Le script ne bloque jamais par erreur : s'il plante, ou si un contrôle ne
peut pas s'exécuter, il laisse passer. Il ne remplace pas la vigilance
des personnes : il rattrape les oublis.
"""
import fnmatch
import json
import os
import re
import subprocess
import sys

class Constat(Exception):
    """Un problème relevé en mode dépôt (contrôle de tout le dépôt par GitHub Actions)."""


ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.environ.get("CLAUDE_PROJECT_DIR") or os.path.dirname(os.path.dirname(ICI))

CLES = [
    ("un jeton Notion", r"\b(?:ntn_|secret_)[A-Za-z0-9]{30,}"),
    ("un jeton GitHub", r"\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}"),
    ("une clé d'API Google", r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    ("un secret client Google", r"\bGOCSPX-[A-Za-z0-9_\-]{20,}"),
    ("un jeton Google", r"\bya29\.[A-Za-z0-9_\-]{30,}|\b1//0[A-Za-z0-9_\-]{30,}"),
    ("une clé privée", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("une clé d'API", r"\bsk-(?:ant-)?[A-Za-z0-9_\-]{30,}"),
    ("une adresse de webhook Make", r"hook\.[a-z0-9]+\.make\.com/[A-Za-z0-9]{15,}"),
    ("une adresse de webhook Zapier", r"hooks\.zapier\.com/hooks/catch/\d+/\w+"),
    ("un jeton Slack", r"\bxox[abp]-[A-Za-z0-9-]{20,}"),
    ("une valeur de secret", r"[\"'](?:client_secret|refresh_token|access_token|api_key|apikey|password|mot_de_passe|token)[\"']\s*[:=]\s*[\"'][^\"'\s]{20,}[\"']"),
]
MOT_DE_PASSE_WP = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z0-9]{4} ){5}[A-Za-z0-9]{4}(?![A-Za-z0-9])")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
TELEPHONE = re.compile(r"(?<![\d])(?:\+33\s?|0033\s?|0)[1-9](?:[\s.\-]?\d{2}){4}(?![\d])")
IMAGE = re.compile(r"\.(?:jpe?g|png|webp|heic|gif)$", re.I)


MODE_DEPOT = False
CONSTATS = []


def repondre(decision, raison):
    if MODE_DEPOT:
        CONSTATS.append(raison)
        raise Constat()
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": "Vigilance (" + os.path.basename(RACINE) + ") : " + raison,
    }}, ensure_ascii=False))
    sys.exit(0)


def correspond(chemin, motifs):
    return any(fnmatch.fnmatch(chemin, m) for m in motifs)


def git(args, cwd, delai=30):
    r = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, timeout=delai)
    return r.returncode, r.stdout


def cles_trouvees(texte):
    trouvees = [nom for nom, motif in CLES if re.search(motif, texte)]
    for m in MOT_DE_PASSE_WP.finditer(texte):
        v = m.group(0)
        if re.search(r"\d", v) and re.search(r"[A-Z]", v) and re.search(r"[a-z]", v):
            trouvees.append("un mot de passe d'application WordPress")
            break
    return trouvees


def normaliser(valeur):
    """Une adresse e-mail en minuscules ; un numéro réduit à ses chiffres, au format 0X."""
    if "@" in valeur:
        return valeur.lower()
    chiffres = re.sub(r"\D", "", valeur)
    if chiffres.startswith("0033"):
        chiffres = "0" + chiffres[4:]
    elif chiffres.startswith("33"):
        chiffres = "0" + chiffres[2:]
    return chiffres


def donnees_trouvees(texte, regles):
    perso = regles.get("donnees_personnelles")
    if not perso:
        return []
    autorises = {normaliser(a) for a in perso.get("autorises", [])}
    trouvees = []
    generiques = {a[1:] for a in autorises if a.startswith("@")}
    for e in EMAIL.findall(texte):
        local, _, domaine = e.lower().partition("@")
        if e.lower() in autorises or (domaine in generiques and "." not in local):
            continue
        trouvees.append(e)
    for t in TELEPHONE.findall(texte):
        if normaliser(t) not in autorises:
            trouvees.append(t)
    return trouvees


def relatif(chemin, cwd):
    if not chemin:
        return None
    absolu = os.path.abspath(os.path.join(cwd or RACINE, chemin))
    rel = os.path.relpath(absolu, RACINE)
    return None if rel.startswith("..") else rel.replace(os.sep, "/")


def controler_texte(rel, texte, regles, complet):
    """Clés, données personnelles et règles d'écriture, pour un texte destiné au dépôt."""
    cles = cles_trouvees(texte)
    if cles:
        repondre("deny", f"{cles[0]} apparaît dans {rel}. Aucune clé, aucun mot de passe, aucune adresse de webhook "
                         "dans un fichier, un commit ou un message : les ranger dans les secrets de l'environnement "
                         "et dans Proton Pass.")
    if rel.startswith(".claude/vigilance/"):
        return  # les règles elles-mêmes listent les numéros autorisés et les motifs interdits
    perso = regles.get("donnees_personnelles")
    if perso and correspond(rel, perso.get("fichiers", ["*"])) and not correspond(rel, perso.get("exclus", [])):
        trouvees = donnees_trouvees(texte, regles)
        if trouvees:
            repondre("deny", f"donnée personnelle repérée dans {rel} ({trouvees[0]}). {perso.get('raison', '')}".strip())
    for r in regles.get("textes", []):
        if not correspond(rel, r["fichiers"]):
            continue
        for interdit in r.get("interdits", []):
            if re.search(interdit["motif"], texte):
                repondre("deny", f"{rel} : {interdit['raison']}")
        if complet:
            for oblige in r.get("obligatoires", []):
                if not re.search(oblige["motif"], texte):
                    repondre("deny", f"{rel} : {oblige['raison']}")


def ecriture(entree, regles):
    ti = entree.get("tool_input") or {}
    rel = relatif(ti.get("file_path") or ti.get("notebook_path"), entree.get("cwd"))
    if rel is None or rel.startswith(".git/"):
        return
    for r in regles.get("fichiers", []):
        if correspond(rel, r["motifs"]):
            repondre(r["decision"], f"{rel} : {r['raison']}")
    if entree.get("tool_name") == "Write":
        texte, complet = ti.get("content", ""), True
    elif entree.get("tool_name") == "MultiEdit":
        texte, complet = "\n".join(e.get("new_string", "") for e in ti.get("edits", [])), False
    elif entree.get("tool_name") == "NotebookEdit":
        texte, complet = ti.get("new_source", ""), False
    else:
        texte, complet = ti.get("new_string", ""), False
    controler_texte(rel, texte, regles, complet)


def lignes_ajoutees(diff):
    """Découpe un diff en {fichier: texte ajouté}."""
    par_fichier, courant = {}, None
    for ligne in diff.splitlines():
        if ligne.startswith("+++ "):
            courant = ligne[6:] if ligne.startswith("+++ b/") else None
            continue
        if courant and ligne.startswith("+") and not ligne.startswith("+++"):
            par_fichier.setdefault(courant, []).append(ligne[1:])
    return {f: "\n".join(l) for f, l in par_fichier.items()}


def controler_envoi(diff, fichiers_ajoutes, regles):
    for fichier, texte in lignes_ajoutees(diff).items():
        controler_texte(fichier, texte, regles, False)
    interdits = regles.get("fichiers_interdits_envoi")
    if interdits:
        for f in fichiers_ajoutes:
            if correspond(f, interdits["motifs"]) and not correspond(f, interdits.get("sauf", [])):
                repondre("deny", f"{f} : {interdits['raison']}")


def commande(entree, regles):
    cmd = (entree.get("tool_input") or {}).get("command", "")
    cwd = entree.get("cwd") or RACINE
    for r in regles.get("commandes", []):
        if all(re.search(m, cmd) for m in r["motifs"]):
            repondre(r["decision"], r["raison"])
    if re.search(r"\bgit\b[^|;&]*\bcommit\b", cmd):
        tout = re.search(r"\bcommit\b[^|;&]*\s(?:-a|--all|-[a-zA-Z]*a[a-zA-Z]*)\b", cmd)
        _, diff = git(["diff", "--no-color", "-U0"] + (["HEAD"] if tout else ["--cached"]), cwd)
        _, ajoutes = git(["diff", "--name-only", "--diff-filter=A"] + (["HEAD"] if tout else ["--cached"]), cwd)
        controler_envoi(diff, [f for f in ajoutes.splitlines() if f], regles)
    if re.search(r"\bgit\b[^|;&]*\bpush\b", cmd):
        _, diff = git(["log", "-p", "--no-color", "-U0", "--format=", "HEAD", "--not", "--remotes"], cwd)
        _, noms = git(["log", "--name-only", "--format=", "HEAD", "--not", "--remotes"], cwd)
        _, ajoutes = git(["log", "--name-only", "--diff-filter=A", "--format=", "HEAD", "--not", "--remotes"], cwd)
        controler_envoi(diff, [f for f in ajoutes.splitlines() if f], regles)
        changes = sorted({f for f in noms.splitlines() if f})
        avant_envoi(changes, cwd, regles)


def avant_envoi(changes, cwd, regles):
    for c in regles.get("avant_envoi", []):
        si = c.get("si_fichiers")
        if si and not any(correspond(f, si) for f in changes):
            continue
        if "exige_fichiers" in c and any(correspond(f, c["exige_fichiers"]) for f in changes):
            continue
        if "commande" in c:
            try:
                r = subprocess.run(c["commande"], shell=True, cwd=cwd, capture_output=True, text=True,
                                   timeout=c.get("delai", 120))
            except Exception:
                continue
            sortie = (r.stdout + r.stderr).strip()
            attendu_absent = bool(c.get("attendu")) and not re.search(c["attendu"], sortie)
            if "codes_refus" in c:
                refus = r.returncode in c["codes_refus"] or (r.returncode == 0 and attendu_absent)
            else:
                refus = r.returncode != 0 or attendu_absent
            if not refus:
                continue
            fin = "\n".join(sortie.splitlines()[-8:])
            repondre(c["decision"], c["raison"] + (("\n" + fin) if fin else ""))
        else:
            repondre(c["decision"], c["raison"])


def outil(entree, regles):
    nom = entree.get("tool_name", "")
    contenu = json.dumps(entree.get("tool_input") or {}, ensure_ascii=False)
    for r in regles.get("outils", []):
        if re.search(r["outil"], nom) and (not r.get("contient") or any(c in contenu for c in r["contient"])):
            repondre(r["decision"], r["raison"])


def main():
    entree = json.load(sys.stdin)
    with open(os.path.join(ICI, "regles.json"), encoding="utf-8") as f:
        regles = json.load(f)
    nom = entree.get("tool_name", "")
    if nom in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        ecriture(entree, regles)
    elif nom == "Bash":
        commande(entree, regles)
    else:
        outil(entree, regles)


def depot():
    """Contrôle de tous les fichiers suivis du dépôt (utilisé par GitHub Actions). Code 1 si un problème."""
    global MODE_DEPOT
    MODE_DEPOT = True
    with open(os.path.join(ICI, "regles.json"), encoding="utf-8") as f:
        regles = json.load(f)
    _, fichiers = git(["ls-files"], RACINE)
    for rel in [f for f in fichiers.splitlines() if f]:
        if rel.startswith(".claude/vigilance/"):
            continue
        interdits = regles.get("fichiers_interdits_envoi")
        if interdits and correspond(rel, interdits["motifs"]) and not correspond(rel, interdits.get("sauf", [])):
            CONSTATS.append(f"{rel} : {interdits['raison']}")
            continue
        try:
            with open(os.path.join(RACINE, rel), encoding="utf-8") as f:
                texte = f.read()
        except (UnicodeDecodeError, OSError):
            continue
        try:
            controler_texte(rel, texte, regles, True)
        except Constat:
            pass
    for c in CONSTATS:
        print("- " + c)
    print(("Problèmes relevés : " + str(len(CONSTATS))) if CONSTATS else "Aucun problème relevé.")
    return 1 if CONSTATS else 0


if __name__ == "__main__":
    if "--depot" in sys.argv:
        sys.exit(depot())
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)
