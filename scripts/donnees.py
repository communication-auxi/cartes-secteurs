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
PROPORTION_VISAGE = 0.46   # largeur du visage / côté de la photo : le même cadrage pour toutes les interlocutrices
HAUTEUR_VISAGE = 0.45      # centre du visage placé à 45 % du haut de la photo
REMONTEE_MAX = 0.10        # manque de marge en bas : le cadre remonte (visage un peu plus bas) plutôt que d'inventer du fond
FOND_MAX = 0.10            # fond prolongé au plus sur 10 % du côté, en haut et sur les côtés, seulement si ce bord est un fond uni
FOND_UNI = 12              # écart type maximal (niveaux de gris) d'un bord pour le considérer comme un fond uni (mur)


def visage(im):
    """Visage principal (x, y, largeur) en pixels, ou None si aucun visage fiable n'est trouvé."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    w, h = im.size
    k = min(1.0, 1000 / max(w, h))
    gris = cv2.createCLAHE(2.0, (8, 8)).apply(np.array(im.convert('L').resize((round(w * k), round(h * k)))))
    mini = int(0.12 * min(gris.shape))
    for modele in ('haarcascade_frontalface_alt2.xml', 'haarcascade_frontalface_default.xml'):
        detecteur = cv2.CascadeClassifier(cv2.data.haarcascades + modele)
        boites, _, poids = detecteur.detectMultiScale3(gris, 1.05, 5, minSize=(mini, mini), outputRejectLevels=True)
        retenus = [(float(p), x, y, l) for (x, y, l, _), p in zip(boites, np.ravel(poids))
                   if y + l / 2 < 0.75 * gris.shape[0] and l < 0.8 * min(gris.shape)]
        if retenus:
            _, x, y, l = max(retenus)
            return x / k, y / k, l / k
    return None


def bords_unis(im):
    """Bords de la photo qui sont un fond uni (mur) et peuvent donc être prolongés sans artefact."""
    import numpy as np
    a = np.asarray(im.convert('L'), dtype=np.float32)
    h, w = a.shape
    k = max(8, int(0.025 * min(w, h)))
    return {'haut': a[:k].std() < FOND_UNI, 'gauche': a[:, :k].std() < FOND_UNI, 'droite': a[:, -k:].std() < FOND_UNI}


def cadre(w, h, x, y, l, unis):
    """Carré (gauche, haut, côté) qui donne au visage la taille voulue, sans inventer de fond ailleurs que sur un mur uni."""
    cx, cy = x + l / 2, y + l / 2
    cote = l / PROPORTION_VISAGE
    while True:
        gauche, haut = cx - cote / 2, cy - HAUTEUR_VISAGE * cote
        manque_bas = haut + cote - h
        if manque_bas > 0:  # jamais de fond inventé en bas : le cadre remonte
            haut -= min(manque_bas, REMONTEE_MAX * cote, max(haut, 0))
        permis = {c: FOND_MAX * cote if unis[c] else 0 for c in unis}
        if (haut + cote <= h + 0.5 and -haut <= permis['haut'] and -gauche <= permis['gauche']
                and gauche + cote - w <= permis['droite']):
            return gauche, haut, cote
        if cote * 0.98 < l * 1.15:
            break
        cote *= 0.98
    # dernier recours (photo très serrée) : le carré reste entièrement dans la photo
    cote = min(cote, w, h)
    return min(max(cx - cote / 2, 0), w - cote), min(max(cy - HAUTEUR_VISAGE * cote, 0), h - cote), cote


def etendre(im, gauche, haut, cote):
    """Découpe le carré demandé ; s'il déborde un peu sur un mur uni, prolonge ce mur."""
    import cv2
    import numpy as np
    w, h = im.size
    d = [max(0, round(-haut)), max(0, round(haut + cote - h)), max(0, round(-gauche)), max(0, round(gauche + cote - w))]
    if any(d):
        a = np.array(im)
        grand = cv2.copyMakeBorder(a, *d, cv2.BORDER_REPLICATE).astype(np.float32)
        flou = cv2.GaussianBlur(grand, (0, 0), max(d) / 2 + 2)
        masque = np.zeros(grand.shape[:2], np.float32)
        masque[d[0]:d[0] + h, d[2]:d[2] + w] = 1
        masque = cv2.GaussianBlur(masque, (0, 0), 4)[..., None]
        im = Image.fromarray(np.clip(masque * grand + (1 - masque) * flou, 0, 255).astype(np.uint8))
        gauche, haut = gauche + d[2], haut + d[0]
    return im.crop((round(gauche), round(haut), round(gauche + cote), round(haut + cote)))


def recadrer(donnees_image, destination):
    """Photo carrée de 600 px. Le visage est détecté puis cadré à la même taille pour tout le monde ;
    sans visage détecté, recadrage carré centré, légèrement remonté. Renvoie la part du visage, ou None."""
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(donnees_image))).convert('RGB')
    w, h = im.size
    v = visage(im)
    if v:
        gauche, haut, cote = cadre(w, h, *v, bords_unis(im))
        im = etendre(im, gauche, haut, cote)
        part = v[2] / cote
    else:
        cote = min(w, h)
        gauche = (w - cote) // 2
        haut = int((h - cote) * 0.12) if h > w else 0
        im = im.crop((gauche, haut, gauche + cote, haut + cote))
        part = None
    im = im.resize((TAILLE_PHOTO, TAILLE_PHOTO), Image.LANCZOS)
    im.save(destination, 'JPEG', quality=86, optimize=True)
    return part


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
                part = recadrer(brut, cible)
                p['photo'] = cible.name
                print(f"  photo de {p['prenom']} : " + (f"visage cadré à {part:.0%}" if part else "visage non détecté, recadrage standard"))
                if part and part > PROPORTION_VISAGE * 1.15:
                    print(f"::warning::Photo de {p['prenom']} trop serrée (visage à {part:.0%}) : en demander une prise de plus loin.")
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
