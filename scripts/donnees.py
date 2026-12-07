"""Accès aux données personnelles (prénoms, coordonnées, photos).

Elles ne sont jamais stockées dans ce dépôt public : le robot les lit dans la base
Notion « Interlocutrices des cartes » au moment de la construction.
Pour un essai sur un poste de travail, sans jeton Notion, un fichier local
agences/<slug>/personnes.local.json (ignoré par Git) peut les remplacer.
"""
import io, json, os, re, time, unicodedata
from pathlib import Path

import requests
from PIL import Image, ImageOps

try:  # photos d'iPhone (HEIC) envoyées depuis le formulaire
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

RACINE = Path(__file__).resolve().parent.parent
CONFIG = json.loads((RACINE / 'site.json').read_text(encoding='utf-8'))
NOTION = 'https://api.notion.com/v1'
VERSION = '2022-06-28'
TAILLE_PHOTO = 600


def entetes():
    return {'Authorization': f"Bearer {os.environ['NOTION_TOKEN']}", 'Notion-Version': VERSION}


def notion_actif():
    return bool(os.environ.get('NOTION_TOKEN'))


def requete(methode, chemin, **kw):
    """Appel à l'API Notion. Une saturation (429) ou une panne passagère (5xx, réseau)
    est retentée jusqu'à 5 fois, en attendant de plus en plus longtemps."""
    sup = kw.pop('headers', {})
    for essai in range(5):
        dernier = essai == 4
        try:
            r = requests.request(methode, NOTION + chemin, headers={**entetes(), **sup}, timeout=60, **kw)
        except requests.RequestException as ex:
            if dernier:
                raise RuntimeError(f'Notion injoignable ({ex.__class__.__name__})')
            time.sleep(3 * 2 ** essai)
            continue
        if r.status_code in (429, 500, 502, 503, 504) and not dernier:
            time.sleep(float(r.headers.get('Retry-After') or 3 * 2 ** essai))
            continue
        break
    if r.status_code >= 400:
        raise RuntimeError(f'Notion {methode} {chemin} : {r.status_code} {r.text[:300]}')
    return r.json()


def interroger(base, filtre=None):
    corps, lignes = ({'filter': filtre} if filtre else {}), []
    while True:
        r = requete('POST', f'/databases/{base}/query', json=corps)
        lignes += r['results']
        if not r.get('has_more'):
            return lignes
        corps['start_cursor'] = r['next_cursor']


# ------------------------------------------------------------------ lecture des propriétés
def texte(p):
    t = p.get('type')
    if t in ('title', 'rich_text'):
        return ''.join(x.get('plain_text', '') for x in p[t]).strip()
    if t == 'select':
        return (p['select'] or {}).get('name', '')
    if t in ('phone_number', 'email', 'url'):
        return (p[t] or '').strip()
    if t == 'number':
        return p['number']
    if t == 'checkbox':
        return bool(p['checkbox'])
    if t == 'date':
        return (p['date'] or {}).get('start', '')
    return ''


def fichiers(p):
    out = []
    for f in p.get('files', []):
        url = (f.get('file') or f.get('external') or {}).get('url')
        if url:
            out.append(url)
    return out


def proprietes(page):
    return {k: texte(v) for k, v in page['properties'].items() if v.get('type') != 'files'}


# ------------------------------------------------------------------ photos
def recadrer(donnees_image, destination):
    """Recadrage carré centré, légèrement remonté vers le visage, 600 px."""
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(donnees_image))).convert('RGB')
    w, h = im.size
    cote = min(w, h)
    gauche = (w - cote) // 2
    haut = int((h - cote) * 0.12) if h > w else 0
    im = im.crop((gauche, haut, gauche + cote, haut + cote)).resize((TAILLE_PHOTO, TAILLE_PHOTO), Image.LANCZOS)
    im.save(destination, 'JPEG', quality=86, optimize=True)


def telecharger(url):
    for essai in range(3):
        try:
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if essai == 2:
                raise
            time.sleep(5)


# ------------------------------------------------------------------ personnes d'une agence
def personnes(slug, dossier_photos):
    """Liste des personnes de l'agence, triée par rôle puis par ordre.
    Chaque photo n'est copiée que si l'autorisation est cochée."""
    dossier_photos.mkdir(parents=True, exist_ok=True)
    liste = []
    if notion_actif():
        for page in interroger(CONFIG['notion']['interlocutrices'], {'property': 'Agence', 'select': {'equals': slug}}):
            p = proprietes(page)
            urls = fichiers(page['properties'].get('Photo', {}))
            liste.append({'id': page['id'].replace('-', ''), 'prenom': p.get('Prénom', ''),
                          'role': 'contact' if p.get('Rôle') == 'Contact' else 'rs',
                          'secteur': p.get('Secteur', ''), 'fonction': p.get('Fonction', '') or 'Responsable de secteur',
                          'titre': p.get('Titre du contact', ''), 'ordre': p.get('Ordre') or 99,
                          'tel': format_tel(p.get('Téléphone', '')), 'mail': (p.get('E-mail', '') or '').lower(),
                          'masquer_tel': p.get('Masquer le téléphone', False),
                          'site': p.get('Site', ''),
                          'autorisation': p.get('Autorisation photo signée', False), 'source_photo': urls[0] if urls else None})
    else:
        local = RACINE / 'agences' / slug / 'personnes.local.json'
        if not local.exists():
            raise SystemExit(f'{slug} : ni NOTION_TOKEN ni {local.name}')
        for i, p in enumerate(json.loads(local.read_text(encoding='utf-8'))):
            p.setdefault('id', f'p{i + 1}')
            src = p.get('photo')
            p['source_photo'] = str((local.parent / src).resolve()) if src else None
            liste.append(p)
    ids = [p['id'] for p in liste]
    if len(set(ids)) != len(ids):
        raise SystemExit(f'{slug} : identifiants de personnes en double, publication arrêtée')
    for p in liste:
        p['photo'] = ''
        if p['autorisation'] and p['source_photo']:
            cible = dossier_photos / f"{p['id']}.jpg"
            try:
                brut = Path(p['source_photo']).read_bytes() if not p['source_photo'].startswith('http') else telecharger(p['source_photo'])
                recadrer(brut, cible)
                p['photo'] = cible.name
            except Exception as ex:  # une photo illisible ne bloque pas la publication
                print(f"  photo ignorée pour {p['prenom']} : {ex}")
    liste.sort(key=lambda p: (p['role'] != 'rs', p['ordre'], p['prenom']))
    return liste


def cle(texte_libre):
    t = unicodedata.normalize('NFD', str(texte_libre).lower())
    t = ''.join(c for c in t if unicodedata.category(c) != 'Mn')
    return re.sub(r'[^a-z0-9]+', ' ', t).strip()


def format_tel(t):
    """Numéro français lisible : « +33 6 12 34 56 78 » ou « 0612345678 » -> « 06 12 34 56 78 ».
    Un numéro étranger ou incomplet est rendu tel quel."""
    t = str(t or '').strip()
    chiffres = re.sub(r'\D', '', t)
    if chiffres.startswith('0033'):
        chiffres = chiffres[2:]
    if chiffres.startswith('330') and len(chiffres) == 12:     # « +33 06 12… » : indicatif ET zéro saisis
        chiffres = chiffres[2:]
    if chiffres.startswith('33') and len(chiffres) == 11:
        chiffres = '0' + chiffres[2:]
    if len(chiffres) == 9 and chiffres[0] in '123456789':      # « 6 12 34 56 78 » sans le zéro
        chiffres = '0' + chiffres
    if len(chiffres) == 10 and chiffres.startswith('0'):
        return ' '.join(chiffres[i:i + 2] for i in range(0, 10, 2))
    return t


# ------------------------------------------------------------------ page Notion des liens de gestion
def blocs(page):
    res, suite = [], ''
    while True:
        r = requete('GET', f'/blocks/{page}/children?page_size=100' + (f'&start_cursor={suite}' if suite else ''))
        res += r['results']
        if not r.get('has_more'):
            return res
        suite = r['next_cursor']


def texte_bloc(b):
    return ''.join(x.get('plain_text', '') for x in b.get(b['type'], {}).get('rich_text', []))


def formulaire_tally():
    """Identifiant du formulaire Tally des agences. Il n'est jamais écrit dans ce dépôt public :
    le robot le lit dans la page Notion « Liens de gestion des agences »."""
    for b in blocs(CONFIG['notion']['liens_gestion']):
        m = re.search(r'tally\.so/r/([A-Za-z0-9]+)', json.dumps(b.get(b['type'], {}), ensure_ascii=False))
        if m:
            return m.group(1)
    return ''


def publier_liens(liens):
    """Tient à jour, dans la page Notion « Liens de gestion des agences », la liste à puces
    des pages « Gérer ma carte » (une par agence). Le reste de la page n'est jamais touché."""
    page = CONFIG['notion']['liens_gestion']
    existants = [b for b in blocs(page) if b['type'] == 'bulleted_list_item']
    voulus = [f'{nom} : {url}' for nom, url in liens]
    if [texte_bloc(b) for b in existants] == voulus:
        return False
    for b in existants:
        requete('DELETE', f"/blocks/{b['id']}")
    requete('PATCH', f'/blocks/{page}/children', json={'children': [
        {'object': 'block', 'type': 'bulleted_list_item', 'bulleted_list_item': {'rich_text': [
            {'type': 'text', 'text': {'content': f'{nom} : '}},
            {'type': 'text', 'text': {'content': url, 'link': {'url': url}}}]}} for nom, url in liens]})
    return True
