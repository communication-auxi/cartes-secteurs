"""Applique les demandes de mise à jour envoyées par les agences (formulaire Tally -> base Notion
« Demandes de mise à jour »). Chaque demande traitée reçoit le statut « Appliquée » ou « Erreur »
avec un message lisible. Les changements de communes modifient agences/<slug>/agence.json
(le robot GitHub enregistre ensuite le fichier dans le dépôt).
"""
import datetime, io, json, re, sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import donnees
from donnees import CONFIG, RACINE, cle, fichiers, interroger, proprietes, requete


def maj_page(page_id, props):
    requete('PATCH', f'/pages/{page_id}', json={'properties': props})


def statut(page_id, ok, message):
    maj_page(page_id, {'Statut': {'select': {'name': 'Appliquée' if ok else 'Erreur'}},
                       'Message du robot': {'rich_text': [{'text': {'content': message[:1900]}}]}})


def televerser_photo(url, nom):
    """Télécharge, recadre et dépose la photo dans Notion ; renvoie l'identifiant du fichier."""
    tmp = RACINE / 'build' / 'photo.jpg'
    tmp.parent.mkdir(exist_ok=True)
    donnees.recadrer(donnees.telecharger(url), tmp)
    fu = requete('POST', '/file_uploads', json={'filename': nom, 'content_type': 'image/jpeg'})
    r = requests.post(fu['upload_url'], headers=donnees.entetes(), files={'file': (nom, tmp.read_bytes(), 'image/jpeg')}, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f'envoi de la photo refusé ({r.status_code})')
    return fu['id']


def trouver_personne(gens, prenom):
    k = cle(prenom)
    trouves = [g for g in gens if cle(donnees.texte(g['properties']['Prénom'])) == k]
    if len(trouves) != 1:
        noms = ', '.join(donnees.texte(g['properties']['Prénom']) for g in gens)
        raise ValueError(f'« {prenom} » introuvable ou en double. Prénoms connus : {noms}.')
    return trouves[0]


def appliquer(demande, modifs_communes):
    d = proprietes(demande)
    slug, type_ = d.get('Agence', ''), d.get('Type de demande', '')
    if not slug or not (RACINE / 'agences' / slug / 'agence.json').exists():
        raise ValueError(f'agence « {slug} » inconnue.')
    gens = interroger(CONFIG['notion']['interlocutrices'], {'property': 'Agence', 'select': {'equals': slug}})
    aujourdhui = datetime.date.today().isoformat()
    photos = fichiers(demande['properties'].get('Nouvelle photo', {}))
    autorisation = d.get('Autorisation photo signée', False)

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
        maj_page(p['id'], bloc_photo(donnees.texte(p['properties']['Prénom'])))
        return 'Photo remplacée.'

    if type_ == 'Modifier un téléphone ou un e-mail':
        p = trouver_personne(gens, d.get('Personne concernée', ''))
        props = {}
        if d.get('Nouveau téléphone'):
            props['Téléphone'] = {'phone_number': d['Nouveau téléphone']}
        if d.get('Nouvel e-mail'):
            props['E-mail'] = {'email': d['Nouvel e-mail']}
        if not props:
            raise ValueError('ni téléphone ni e-mail renseigné.')
        maj_page(p['id'], props)
        return 'Coordonnées mises à jour.'

    if type_ == 'Remplacer une responsable de secteur':
        p = trouver_personne(gens, d.get('Personne concernée', ''))
        nouveau = d.get('Nouveau prénom', '').strip()
        if not nouveau:
            raise ValueError('prénom de la nouvelle responsable de secteur manquant.')
        props = {'Prénom': {'title': [{'text': {'content': nouveau}}]},
                 'Téléphone': {'phone_number': d.get('Nouveau téléphone') or None},
                 'E-mail': {'email': d.get('Nouvel e-mail') or None},
                 'Photo': {'files': []}, 'Autorisation photo signée': {'checkbox': False}, "Date de l'autorisation": {'date': None}}
        props.update(bloc_photo(nouveau))
        maj_page(p['id'], props)
        return f'{nouveau} remplace {d.get("Personne concernée")} sur le même secteur.'

    if type_ == 'Réattribuer des communes':
        cible = d.get('Nouvelle responsable', '').strip()
        if cle(cible) in ('hors secteur', 'aucune'):
            secteur = ''
        else:
            secteur = donnees.texte(trouver_personne(gens, cible)['properties']['Secteur'])
            if not secteur:
                raise ValueError(f'{cible} n\'a pas de secteur dans Notion.')
        ag_path = RACINE / 'agences' / slug / 'agence.json'
        ag = json.loads(ag_path.read_text(encoding='utf-8'))
        geo = json.loads((RACINE / 'geo' / f"{ag['departement']}.json").read_text(encoding='utf-8'))
        index = {}
        for c in geo['communes']:
            index.setdefault(cle(c['n']), []).append(c)
        demandees = [x for x in re.split(r'[\n;,]+', d.get('Communes', '')) if x.strip()]
        if not demandees:
            raise ValueError('aucune commune indiquée.')
        faites, inconnues = [], []
        for nom in demandees:
            n = cle(re.sub(r'\(\d+\)|\b\d{5}\b', '', nom))
            trouvees = index.get(n, [])
            if len(trouvees) != 1:
                inconnues.append(nom.strip())
                continue
            c = trouvees[0]
            if secteur:
                ag['communes'][c['c']] = secteur
            else:
                ag['communes'].pop(c['c'], None)
            faites.append(c['n'])
        if inconnues:
            raise ValueError('commune(s) introuvable(s) : ' + ', '.join(inconnues) + '. Aucune modification faite.')
        ag_path.write_text(json.dumps(ag, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        modifs_communes.append(slug)
        return f'{len(faites)} commune(s) attribuée(s) à {cible or "hors secteur"} : ' + ', '.join(faites) + '.'

    raise ValueError(f'type de demande « {type_} » non reconnu.')


def main():
    if not donnees.notion_actif():
        print('NOTION_TOKEN absent : aucune demande lue.')
        return
    a_traiter = interroger(CONFIG['notion']['demandes'], {'property': 'Statut', 'select': {'is_empty': True}})
    modifs = []
    for dem in sorted(a_traiter, key=lambda x: x['created_time']):
        try:
            msg = appliquer(dem, modifs)
            statut(dem['id'], True, msg)
            print('OK  ', msg)
        except Exception as ex:
            statut(dem['id'], False, f'Non appliquée : {ex}')
            print('ERR ', ex)
    print(f'{len(a_traiter)} demande(s) traitée(s).')


if __name__ == '__main__':
    main()
