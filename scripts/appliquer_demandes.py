"""Applique les demandes de mise à jour envoyées par les agences (formulaire Tally -> base Notion
« Demandes de mise à jour »). Chaque demande traitée reçoit le statut « Appliquée » ou « Erreur »
avec un message lisible. Les changements de communes modifient agences/<slug>/agence.json
(le robot GitHub enregistre ensuite le fichier dans le dépôt).

Une demande en erreur ne modifie rien. Le nombre d'erreurs est transmis au workflow, qui échoue
volontairement en fin de course pour que GitHub prévienne le service communication par e-mail.
"""
import datetime, difflib, json, os, re, sys, time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import donnees
from donnees import CONFIG, RACINE, cle, fichiers, format_tel, interroger, proprietes, requete

ABREVIATIONS = {'st': 'saint', 'ste': 'sainte', 's': 'saint'}


def maj_page(page_id, props):
    requete('PATCH', f'/pages/{page_id}', json={'properties': props})


def statut(page_id, ok, message):
    maj_page(page_id, {'Statut': {'select': {'name': 'Appliquée' if ok else 'Erreur'}},
                       'Message du robot': {'rich_text': [{'text': {'content': message[:1900]}}]}})


def televerser_photo(url, nom):
    """Télécharge, recadre et dépose la photo dans Notion ; renvoie l'identifiant du fichier."""
    tmp = RACINE / 'build' / 'photo.jpg'
    tmp.parent.mkdir(exist_ok=True)
    try:
        donnees.recadrer(donnees.telecharger(url), tmp)
    except Exception as ex:
        raise ValueError(f'photo illisible ({ex.__class__.__name__}). Envoyer un fichier JPG ou PNG.')
    fu = requete('POST', '/file_uploads', json={'filename': nom, 'content_type': 'image/jpeg'})
    r = requests.post(fu['upload_url'], headers=donnees.entetes(), files={'file': (nom, tmp.read_bytes(), 'image/jpeg')}, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f'envoi de la photo refusé par Notion ({r.status_code})')
    return fu['id']


def trouver_personne(gens, prenom, role=None):
    """Retrouve une personne par son prénom, sans tenir compte des accents, des majuscules,
    d'un nom de famille ajouté ou d'une petite faute de frappe. Refuse toute ambiguïté."""
    candidats = [g for g in gens if role is None or donnees.texte(g['properties'].get('Rôle', {})) == role]
    noms = {g['id']: cle(donnees.texte(g['properties']['Prénom'])) for g in candidats}
    k = cle(prenom)
    connus = ', '.join(sorted(donnees.texte(g['properties']['Prénom']) for g in candidats))
    if not k:
        raise ValueError(f'prénom de la personne concernée manquant. Prénoms connus : {connus}.')
    premier = lambda t: t.split()[0] if t else ''
    for regle in (lambda n: n == k,                                   # exact
                  lambda n: n == premier(k),                          # « Cloé Martin » -> Cloé
                  lambda n: bool(n) and premier(n) == premier(k)):    # prénom composé abrégé
        trouves = [g for g in candidats if regle(noms[g['id']])]
        if len(trouves) == 1:
            return trouves[0]
        if len(trouves) > 1:
            raise ValueError(f'« {prenom} » correspond à plusieurs personnes. Préciser le prénom complet. Prénoms connus : {connus}.')
    for essai in (k, premier(k)):                                     # petite faute : « Laeticia » -> Laetitia
        proches = difflib.get_close_matches(essai, list(set(noms.values())), n=2, cutoff=0.8)
        if len(proches) == 1:
            return next(g for g in candidats if noms[g['id']] == proches[0])
    if role and any(cle(donnees.texte(g['properties']['Prénom'])) in (k, premier(k)) for g in gens):
        raise ValueError(f"« {prenom} » n'est pas responsable de secteur sur la carte. Responsables de secteur : {connus}.")
    raise ValueError(f'« {prenom} » introuvable. Prénoms connus : {connus}.')


def de(prenom):
    """« de Cloé », « d'Agathe », « d'Hélène » : élision devant une voyelle ou un h."""
    return ("d'" if cle(prenom[:1]) in tuple('aeiouh') and prenom else 'de ') + prenom


def note_saisie(saisi, trouve):
    """Signale dans le message du robot qu'un prénom mal orthographié a été reconnu."""
    return '' if cle(saisi) == cle(trouve) else f' (prénom saisi : « {saisi.strip()} »)'


def cle_commune(nom):
    n = cle(re.sub(r'\(\s*\d+\s*\)|\b\d{5}\b', ' ', nom))
    return ' '.join(ABREVIATIONS.get(m, m) for m in n.split())


def appliquer(demande, modifs_communes):
    d = proprietes(demande)
    slug = cle(d.get('Agence', '')).replace(' ', '-')
    type_ = d.get('Type de demande', '')
    if not slug or not (RACINE / 'agences' / slug / 'agence.json').exists():
        if not slug:
            raise ValueError("formulaire ouvert sans le lien de l'agence (…?agence=…) : impossible de savoir quelle carte modifier.")
        raise ValueError(f"agence « {d.get('Agence', '')} » inconnue. Le formulaire doit être ouvert avec le lien de l'agence (…?agence=…).")
    gens = interroger(CONFIG['notion']['interlocutrices'], {'property': 'Agence', 'select': {'equals': slug}})
    aujourdhui = datetime.datetime.now(ZoneInfo('Europe/Paris')).date().isoformat()
    photos = fichiers(demande['properties'].get('Nouvelle photo', {}))
    autorisation = d.get('Autorisation photo signée', False)
    tel = format_tel(d.get('Nouveau téléphone', ''))
    mail = (d.get('Nouvel e-mail', '') or '').strip().lower()

    def bloc_photo(prenom):
        if not photos:
            return {}
        if not autorisation:
            raise ValueError("la photo n'est publiée qu'avec l'autorisation signée de la personne : case non cochée.")
        fid = televerser_photo(photos[0], f'{slug}-{cle(prenom).replace(" ", "-")}.jpg')
        return {'Photo': {'files': [{'type': 'file_upload', 'file_upload': {'id': fid}, 'name': f'{prenom}.jpg'}]},
                'Autorisation photo signée': {'checkbox': True}, "Date de l'autorisation": {'date': {'start': aujourdhui}}}

    if type_ == 'Changer une photo':
        p = trouver_personne(gens, d.get('Personne concernée', ''))
        if not photos:
            raise ValueError('aucune photo jointe.')
        prenom = donnees.texte(p['properties']['Prénom'])
        maj_page(p['id'], bloc_photo(prenom))
        return f'Photo {de(prenom)} remplacée' + note_saisie(d.get('Personne concernée', ''), prenom) + '.'

    if type_ == 'Modifier un téléphone ou un e-mail':
        p = trouver_personne(gens, d.get('Personne concernée', ''))
        prenom = donnees.texte(p['properties']['Prénom'])
        # Le formulaire arrive déjà rempli avec les coordonnées actuelles (page « Gérer ma carte ») :
        # ce qui est envoyé est l'état voulu. Un champ laissé vide fait afficher le standard
        # ou l'e-mail de l'agence, comme l'indique le formulaire.
        maj_page(p['id'], {'Téléphone': {'phone_number': tel or None}, 'E-mail': {'email': mail or None}})
        faits = [f'téléphone {tel}' if tel else "standard de l'agence", f'e-mail {mail}' if mail else "e-mail de l'agence"]
        return f'{prenom} : ' + ' et '.join(faits) + note_saisie(d.get('Personne concernée', ''), prenom) + '.'

    if type_ == 'Remplacer une responsable de secteur':
        p = trouver_personne(gens, d.get('Personne concernée', ''), role='Responsable de secteur')
        ancien = donnees.texte(p['properties']['Prénom'])
        nouveau = re.sub(r'\s+', ' ', d.get('Nouveau prénom', '')).strip()
        if not nouveau:
            raise ValueError('prénom de la nouvelle responsable de secteur manquant.')
        nouveau = nouveau[:1].upper() + nouveau[1:]
        props = {'Prénom': {'title': [{'text': {'content': nouveau}}]},
                 'Téléphone': {'phone_number': tel or None},
                 'E-mail': {'email': mail or None},
                 'Photo': {'files': []}, 'Autorisation photo signée': {'checkbox': False}, "Date de l'autorisation": {'date': None}}
        props.update(bloc_photo(nouveau))   # vérifie la photo avant toute modification
        maj_page(p['id'], props)
        return (f'{nouveau} remplace {ancien} sur le même secteur' + note_saisie(d.get('Personne concernée', ''), ancien) + '.'
                + ('' if photos else ' Sans photo : initiale affichée.'))

    if type_ == 'Réattribuer des communes':
        cible = d.get('Nouvelle responsable', '').strip()
        if not cible:
            raise ValueError('responsable de secteur cible manquante.')
        if cle(cible) in ('hors secteur', 'aucune', 'hors'):
            secteur, nom_cible = '', 'hors secteur'
        else:
            rs = trouver_personne(gens, cible, role='Responsable de secteur')
            nom_cible = donnees.texte(rs['properties']['Prénom'])
            secteur = donnees.texte(rs['properties']['Secteur'])
            if not secteur:
                raise ValueError(f"{nom_cible} n'a pas de secteur dans Notion.")
        ag_path = RACINE / 'agences' / slug / 'agence.json'
        ag = json.loads(ag_path.read_text(encoding='utf-8'))
        if secteur and secteur not in {s['id'] for s in ag['secteurs']}:
            raise ValueError(f'le secteur « {secteur} » de {nom_cible} n\'existe pas sur la carte.')
        geo = json.loads((RACINE / 'geo' / f"{ag['departement']}.json").read_text(encoding='utf-8'))
        index = {}
        for c in geo['communes']:
            index.setdefault(cle_commune(c['n']), []).append(c)
        demandees = [x.strip() for x in re.split(r'[\n;,]+', d.get('Communes', '')) if x.strip()]
        if not demandees:
            raise ValueError('aucune commune indiquée.')
        trouvees, inconnues, approx = [], [], []
        for nom in demandees:
            k = cle_commune(nom)
            liste = index.get(k, [])
            if not liste and k:
                debut = [n for n in index if n.startswith(k + ' ')]            # « Brive » -> Brive-la-Gaillarde
                proches = debut if len(debut) == 1 else difflib.get_close_matches(k, list(index), n=2, cutoff=0.88)
                if len(proches) == 1:
                    liste = index[proches[0]]
                    approx.append(f'{nom} -> {liste[0]["n"]}')
            if len(liste) != 1:
                possibles = sorted({c['n'] for n in index if n.startswith(k + ' ') or n == k for c in index[n]}) if k else []
                inconnues.append(f'{nom} (plusieurs communes possibles : {", ".join(possibles[:6])})' if len(possibles) > 1 else nom)
                continue
            trouvees.append(liste[0])
        if inconnues:
            raise ValueError('commune(s) introuvable(s) dans le département : ' + ', '.join(inconnues) + '. Aucune modification faite.')
        for c in trouvees:
            if secteur:
                ag['communes'][c['c']] = secteur
            else:
                ag['communes'].pop(c['c'], None)
        ag_path.write_text(json.dumps(ag, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        modifs_communes.append(slug)
        liste = ', '.join(c['n'] for c in trouvees)
        msg = (f'{len(trouvees)} commune(s) attribuée(s) à {nom_cible} : {liste}.' if secteur
               else f'{len(trouvees)} commune(s) retirée(s) de la carte (hors secteur) : {liste}.')
        if approx:
            msg += ' Orthographe corrigée : ' + ' ; '.join(approx) + '.'
        return msg

    raise ValueError(f'type de demande « {type_} » non reconnu.')


def signaler(erreurs, message=''):
    """Transmet au workflow le nombre d'erreurs et la phrase d'alerte à afficher."""
    if erreurs and not message:
        message = (f"{erreurs} demande(s) en erreur : voir la colonne « Message du robot » dans la base Notion "
                   "« Demandes de mise à jour ». La carte a quand même été publiée avec les autres changements.")
    sortie = os.environ.get('GITHUB_OUTPUT')
    if sortie:
        with open(sortie, 'a', encoding='utf-8') as f:
            f.write(f'erreurs={erreurs}\nmessage={message}\n')


def demande_arrivee():
    """Robot lancé par Make, donc un formulaire vient d'être envoyé : Tally écrit la demande dans Notion
    au même moment. On attend jusqu'à 4 minutes qu'elle apparaisse (une demande en attente, ou une demande
    créée dans les 10 dernières minutes, déjà traitée par un passage voisin). Sinon, la liaison
    Tally -> Notion est en panne et la demande serait perdue sans que personne ne le sache."""
    base = CONFIG['notion']['demandes']
    depuis = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=10)).isoformat()
    for essai in range(9):
        if interroger(base, {'property': 'Statut', 'select': {'is_empty': True}}) or \
           interroger(base, {'timestamp': 'created_time', 'created_time': {'on_or_after': depuis}}):
            return True
        if essai < 8:
            time.sleep(30)
    return False


def main():
    if not donnees.notion_actif():
        print('NOTION_TOKEN absent : aucune demande lue.')
        signaler(0)
        return
    if os.environ.get('ORIGINE') == 'formulaire' and not demande_arrivee():
        signaler(1, "Un formulaire a été envoyé, mais aucune demande n'est arrivée dans Notion en 4 minutes. "
                    "Vérifier la liaison Tally -> Notion (formulaire, onglet Integrations) et la réponse dans Tally (onglet Submissions).")
        return
    a_traiter = interroger(CONFIG['notion']['demandes'], {'property': 'Statut', 'select': {'is_empty': True}})
    modifs, erreurs = [], 0
    for dem in sorted(a_traiter, key=lambda x: x['created_time']):
        try:
            msg = appliquer(dem, modifs)
            statut(dem['id'], True, msg)
            print('OK  ', msg)
        except Exception as ex:
            erreurs += 1
            statut(dem['id'], False, f'Non appliquée : {ex}')
            print('ERR ', ex)
    print(f'{len(a_traiter)} demande(s) traitée(s), {erreurs} en erreur.')
    signaler(erreurs)


if __name__ == '__main__':
    main()
