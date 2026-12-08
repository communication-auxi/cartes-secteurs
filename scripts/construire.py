"""Construit, pour chaque agence de agences/<slug>/agence.json :
- la page web  public/<slug>/index.html (+ data.json, photos)
- le PDF       public/<slug>/<fichier_pdf>
Le PDF est rendu avec Chromium (Playwright). Aucune donnée n'est saisie ici :
tout vient du fichier agence.json et du fond de carte geo/<departement>.json.
"""
import asyncio, datetime, hashlib, hmac, html, io, json, math, os, re, shutil, sys, unicodedata
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import segno

sys.path.insert(0, str(Path(__file__).resolve().parent))
import donnees

RACINE = Path(__file__).resolve().parent.parent
PUBLIC = RACINE / 'public'
MODELES = RACINE / 'modeles'
CONFIG = json.loads((RACINE / 'site.json').read_text(encoding='utf-8'))
BASE_URL = os.environ.get('BASE_URL', CONFIG['base_url']).rstrip('/')
DATE_MAJ = datetime.datetime.now(ZoneInfo('Europe/Paris')).strftime('%d/%m/%Y')
VERSION = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d%H%M%S')  # évite d'afficher une version gardée en cache

D = "font-family: 'League Spartan', 'Arial Narrow', sans-serif; font-weight: 800"
OMBRE = 'box-shadow: 0 1px 2px rgba(26,26,26,.04), 0 8px 24px rgba(26,26,26,.06)'
HORS = '#f4efe8'


def e(t):
    return html.escape(str(t), quote=True)


def nbsp_dep(t):
    """Espace insécable avant les codes départementaux : « Naves (19) »."""
    import re
    return re.sub(r' \((\d{2,3}|2A|2B)\)', r'&nbsp;(\1)', e(t))


def de(nom):
    """« de Naves », « d'Ussel » : élision devant une voyelle ou un h."""
    return ("d'" if cle_tri(nom[:1]) in tuple('aeiouyh') and nom else 'de ') + nom


def cle_tri(n):
    n = unicodedata.normalize('NFD', n.lower())
    return ''.join(c for c in n if unicodedata.category(c) != 'Mn').replace('-', ' ').replace("'", ' ')


# ---------------------------------------------------------------- données
def charger(slug, dossier_photos):
    ag = json.loads((RACINE / 'agences' / slug / 'agence.json').read_text(encoding='utf-8'))
    geo = json.loads((RACINE / 'geo' / f"{ag['departement']}.json").read_text(encoding='utf-8'))
    gens = donnees.personnes(slug, dossier_photos)
    dep = ag['departement']
    sites = {cle_tri(l['nom']): l for l in ag.get('localisations', [])}
    ag['agence']['sites'] = [{'nom': f"{l['nom']} ({dep})", 'tel': l['tel'], 'mail': l.get('mail', '')}
                             for l in ag.get('localisations', []) if l.get('tel')]
    for p in gens:
        p['tel_direct'], p['mail_direct'] = p.get('tel') or '', p.get('mail') or ''   # avant le repli sur le standard
        s = sites.get(cle_tri(p.get('site') or ''))
        if p.get('site') and not s:
            print(f"  attention : site « {p['site']} » de {p['prenom']} absent des localisations")
        if s and p['role'] == 'rs':
            # sans ligne directe, la responsable de secteur affiche le standard de son agence
            if not p.get('tel') and s.get('tel'):
                p['tel'], p['tel_std'] = s['tel'], f"Agence {de(s['nom'])} ({dep})"
            if not p.get('mail') and s.get('mail'):
                p['mail'] = s['mail']
    ag['personnes'] = {p['id']: p for p in gens}
    ag['contacts'] = [{'personne': p['id'], 'titre': p['titre'], 'afficher_tel': not p['masquer_tel']} for p in gens if p['role'] == 'contact']
    secteurs = {s['id']: s for s in ag['secteurs']}
    for s in ag['secteurs']:
        s['personnes'] = [p['id'] for p in gens if p['role'] == 'rs' and p['secteur'] == s['id']]
        noms = [ag['personnes'][p]['prenom'] for p in s['personnes']] or ['Secteur à pourvoir']
        s['label'] = ' et '.join([', '.join(noms[:-1]), noms[-1]]) if len(noms) > 1 else noms[0]
        s['communes'] = [c for c in geo['communes'] if ag['communes'].get(c['c']) == s['id']]
    orphelins = [p['prenom'] for p in gens if p['role'] == 'rs' and p['secteur'] not in secteurs]
    if orphelins:
        print(f'  attention : secteur inconnu pour {orphelins}')
    inconnus = set(ag['communes'].values()) - set(secteurs)
    if inconnus:
        raise SystemExit(f'{slug} : secteur(s) inconnu(s) dans communes : {inconnus}')
    return ag, geo


def avatar(p, taille, bordure, style=''):
    if p.get('photo'):
        return (f'<img src="photos/{e(p["photo"])}" alt="{e(p["prenom"])}" style="width: {taille}px; height: {taille}px; border-radius: 50%; '
                f'object-fit: cover; border: {bordure}; box-sizing: border-box; display: block; flex: none; background: #ffffff; {style}">')
    return (f'<div aria-label="{e(p["prenom"])}" style="width: {taille}px; height: {taille}px; border-radius: 50%; border: {bordure}; box-sizing: border-box; '
            f'flex: none; background: #f4efe8; color: #3d6379; display: flex; align-items: center; justify-content: center; {D}; font-size: {round(taille * 0.42)}px; {style}">'
            f'{e(p["prenom"][:1].upper())}</div>')


def lockup(taille_logo=44):
    return (f'<div style="display: flex; align-items: center; gap: 14px; flex: none; white-space: nowrap; margin-top: 8px">'
            f'<p style="margin: 0; text-align: right; font-size: 13px; font-weight: 600; line-height: 1.35; color: #3d6379">'
            f"{e(CONFIG['signature'][0])}<br>{e(CONFIG['signature'][1])}<br>"
            f'<a href="{e(CONFIG["site_web"])}" style="color: #c33c17; font-weight: 700; text-decoration: none">{e(CONFIG["site_web_affiche"])}</a></p>'
            f'<span style="width: 1px; height: 52px; background: #d8d3cc; display: block"></span>'
            f'<img src="brand/logo-quadri.png" alt="Réseau AUXI\'life" style="height: {taille_logo}px; width: auto; display: block"></div>')


def entete(surtitre, titre, sous_titre='', balise='h2', taille=34, largeur=640):
    st = f'<p style="margin: 8px 0 0; font-size: 16px; line-height: 1.4; color: #4a4a4a">{e(sous_titre)}</p>' if sous_titre else ''
    return (f'<div style="position: absolute; left: 48px; right: 48px; top: 32px; display: flex; align-items: flex-start; justify-content: space-between">'
            f'<div style="max-width: {largeur}px"><p style="margin: 0 0 4px; font-size: 14px; font-weight: 700; letter-spacing: 0.02em; color: #c33c17">{nbsp_dep(surtitre)}</p>'
            f'<{balise} style="margin: 0; {D}; font-size: {taille}px; line-height: 1.08; letter-spacing: -0.01em; color: #3d6379">{e(titre)}</{balise}>{st}</div>'
            f'{lockup()}</div>')


def svg_carte(ag, geo, largeur):
    W, H = geo['W'], geo['H']
    coul = {s['id']: s['couleur'] for s in ag['secteurs']}
    paths = ''.join(f'<path d="{c["d"]}" fill="{coul.get(ag["communes"].get(c["c"]), HORS)}" stroke="#ffffff" stroke-width="0.9"/>'
                    for c in geo['communes'])
    h = largeur * (H + 8) / (W + 8)
    return f'<svg viewBox="-4 -4 {W + 8} {H + 8}" width="{largeur}" height="{h:.1f}" style="display: block">{paths}</svg>', h


# ---------------------------------------------------------------- PDF page 1
def page1(ag, geo, url):
    MX, MY, MW = 262, 142, 598
    carte, MH = svg_carte(ag, geo, MW)
    s = MW / (geo['W'] + 8)
    P = lambda x, y: (MX + (x + 4) * s, MY + (y + 4) * s)
    W, Hc = 204, 104
    secteurs = sorted(ag['secteurs'], key=lambda t: sum(c['x'] for c in t['communes']) / max(1, len(t['communes'])))
    moitie = math.ceil(len(secteurs) / 2)
    cotes = {'g': secteurs[:moitie], 'd': secteurs[moitie:]}
    cartes, traits = '', ''
    for cote, liste in cotes.items():
        liste = sorted(liste, key=lambda t: sum(c['y'] for c in t['communes']) / max(1, len(t['communes'])))
        n = len(liste)
        haut, bas = 170, 690 - Hc
        tops = [round(haut + (bas - haut) * (i / (n - 1) if n > 1 else 0.5)) for i in range(n)] if n > 1 else [round((haut + bas) / 2)]
        if n == 2:
            tops = [214, 536]
        for t, top in zip(liste, tops):
            x = 48 if cote == 'g' else 1123 - 48 - W
            ax, ay = (x + W, top + Hc / 2) if cote == 'g' else (x, top + Hc / 2)
            pts = [P(c['x'], c['y']) for c in t['communes']]
            if len(pts) > 4:   # ignore les communes isolées : le trait vise le cœur du secteur
                cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
                dist = sorted((p[0] - cx) ** 2 + (p[1] - cy) ** 2 for p in pts)
                seuil = dist[int(len(dist) * 0.7)]
                pts = [p for p in pts if (p[0] - cx) ** 2 + (p[1] - cy) ** 2 <= seuil]
            bx, by = min(pts, key=lambda p: (p[0] - ax) ** 2 + (p[1] - ay) ** 2) if pts else (ax, ay)
            col = t['couleur']
            traits += (f'<line x1="{ax:.0f}" y1="{ay:.0f}" x2="{bx:.0f}" y2="{by:.0f}" stroke="#ffffff" stroke-width="7" stroke-linecap="round"/>'
                       f'<line x1="{ax:.0f}" y1="{ay:.0f}" x2="{bx:.0f}" y2="{by:.0f}" stroke="{col}" stroke-width="2.5" stroke-linecap="round"/>'
                       f'<circle cx="{bx:.0f}" cy="{by:.0f}" r="7" fill="#ffffff" stroke="{col}" stroke-width="2.5"/><circle cx="{bx:.0f}" cy="{by:.0f}" r="3" fill="{col}"/>')
            pers = [ag['personnes'][p] for p in t['personnes']]
            if len(pers) <= 1:
                pers = pers or [{'prenom': '?', 'photo': ''}]
                ph = avatar(pers[0], 64, f'4px solid {col}')
                nom, fs = e(t['label']), 21
            else:
                ph = '<div style="display: flex; flex: none">' + ''.join(
                    avatar(p, 50, f'4px solid {col}', 'margin-left: -14px;' if i else '') for i, p in enumerate(pers)) + '</div>'
                noms = [p['prenom'] for p in pers]
                nom, fs = e(', '.join(noms[:-1])) + ' et<br>' + e(noms[-1]), 18
            cartes += (f'<div style="position: absolute; left: {x}px; top: {top}px; width: {W}px; height: {Hc}px; box-sizing: border-box; background: #ffffff; border: 1px solid #e8e4dd; border-radius: 12px; padding: 0 12px; display: flex; align-items: center; gap: 10px; {OMBRE}">'
                       f'{ph}<div><p style="margin: 0; {D}; font-size: {fs}px; line-height: 1.1; color: #3d6379">{nom}</p>'
                       f'<p style="margin: 6px 0 0; display: flex; align-items: center; gap: 6px; font-size: 14px; color: #4a4a4a; white-space: nowrap"><span style="width: 12px; height: 12px; border-radius: 3px; background: {col}; display: inline-block; flex: none"></span>{len(t["communes"])} communes</p></div></div>')
    index = {c['c']: c for c in geo['communes']}
    pins = ''
    for l in ag.get('localisations', []):
        c = index.get(l['insee'])
        if not c:
            continue
        px, py = P(c['x'], c['y'])
        pins += (f'<span style="position: absolute; left: {px:.0f}px; top: {py:.0f}px; transform: translate(-50%, -50%); display: inline-flex; align-items: center; gap: 6px; background: #ffffff; border: 1px solid #d8d3cc; border-radius: 50px; padding: 3px 11px 3px 8px; font-size: 14px; font-weight: 600; line-height: 1.3; color: #1a1a1a; white-space: nowrap; box-shadow: 0 1px 3px rgba(26,26,26,.12)">'
                 f'<span style="width: 8px; height: 8px; border-radius: 50%; background: #2b4859; display: inline-block"></span>{e(l["nom"])}</span>')
    q = segno.make(url, error='m'); buf = io.BytesIO()
    q.save(buf, kind='svg', xmldecl=False, svgns=True, dark='#2b4859', light='#ffffff', border=2, scale=1, omitsize=True)
    qr = buf.getvalue().decode().replace('<svg ', '<svg style="width: 52px; height: 52px; display: block; border-radius: 4px" ', 1)
    bande = (f'<div style="position: absolute; left: 0; right: 0; bottom: 0; height: 72px; background: #f4efe8; display: flex; align-items: center; justify-content: space-between; padding: 0 48px; box-sizing: border-box">'
             f'<div style="display: flex; align-items: center; gap: 28px; font-size: 15px; color: #1a1a1a">'
             f'<span style="display: inline-flex; align-items: center; gap: 8px"><span style="width: 8px; height: 8px; border-radius: 50%; background: #2b4859; display: inline-block"></span>Localisation des agences</span>'
             f'<span style="display: inline-flex; align-items: center; gap: 8px"><span style="width: 16px; height: 16px; border-radius: 4px; background: #ffffff; border: 1px solid #d8d3cc; box-sizing: border-box; display: inline-block"></span>Autres communes : nous consulter au <b style="font-weight: 700">{e(ag["agence"]["tel"])}</b></span></div>'
             f'<a href="{e(url)}" style="display: flex; align-items: center; gap: 12px; text-decoration: none">{qr}'
             f'<span style="display: inline-flex; align-items: center; gap: 8px; background: #c33c17; color: #ffffff; border-radius: 50px; padding: 8px 16px; font-size: 15px; font-weight: 700">Chercher une commune en ligne'
             f'<svg viewBox="0 0 16 16" style="width: 14px; height: 14px" fill="none" stroke="#ffffff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8h10M9 4l4 4-4 4"/></svg></span></a></div>')
    return (entete(ag['surtitre'], ag['titre'], ag['accroche_pdf'], 'h1', 32)
            + f'<div style="position: absolute; left: {MX}px; top: {MY}px">{carte}</div>'
            + f'<svg aria-hidden="true" width="1123" height="794" viewBox="0 0 1123 794" style="position: absolute; left: 0; top: 0; pointer-events: none">{traits}</svg>'
            + pins + cartes + bande)


# ---------------------------------------------------------------- PDF page 2
def bloc_coord(val, repli='', lib='Tél.', a_la_ligne=False):
    """Coordonnée directe ; à défaut, le standard de l'agence (jamais de mention « à compléter » sur un support public).
    Toujours précédée de son libellé : « Tél. : » ou « E-mail : »."""
    v = val or repli
    if not v:
        return ''
    return f'<p style="margin: 0; font-size: 15px; line-height: 1.35; color: #4a4a4a">{lib}&nbsp;:{"<br>" if a_la_ligne else " "}<b style="font-weight: 600; color: #c33c17; white-space: nowrap">{e(v)}</b></p>'


def encadre_standards(ag):
    sites = ag['agence'].get('sites') or []
    if len(sites) < 2:
        tel = sites[0]['tel'] if sites else ag['agence']['tel']
        return (f'<div style="background: #2b4859; color: #ffffff; border-radius: 12px; padding: 16px 24px; flex: none">'
                f'<p style="margin: 0; font-size: 14px; opacity: 0.9">Standard de l\'agence</p>'
                f'<p style="margin: 2px 0 0; {D}; font-size: 32px; line-height: 1.1; letter-spacing: -0.01em"><span style="font-family: Assistant, Arial, sans-serif; font-weight: 400; font-size: 16px; letter-spacing: 0">Tél.&nbsp;: </span>{e(tel)}</p></div>')
    lignes = ''.join(f'<p style="margin: 6px 0 0; display: flex; justify-content: space-between; gap: 18px; font-size: 15px; white-space: nowrap">'
                     f'<span style="opacity: 0.9">{e(s["nom"])}</span><span><span style="opacity: 0.9">Tél.&nbsp;: </span><b style="{D}; font-size: 19px; font-weight: 700">{e(s["tel"])}</b></span></p>' for s in sites)
    return (f'<div style="background: #2b4859; color: #ffffff; border-radius: 12px; padding: 14px 22px 16px; flex: none">'
            f'<p style="margin: 0; font-size: 14px; font-weight: 700; opacity: 0.9">Standards des agences</p>{lignes}</div>')


def page2(ag):
    cartes = ''
    for t in ag['secteurs']:
        for cle in t['personnes']:
            p = ag['personnes'][cle]
            autres = [ag['personnes'][k]['prenom'] for k in t['personnes'] if k != cle]
            duo = f'<p style="margin: 4px 0 0; font-size: 14px; color: #4a4a4a">En duo avec {e(" et ".join(autres))}</p>' if autres else ''
            cartes += (f'<div style="background: #ffffff; border: 1px solid #e8e4dd; border-radius: 12px; padding: 24px 16px 20px; display: flex; flex-direction: column; align-items: center; text-align: center; {OMBRE}">'
                       f'{avatar(p, 148, "7px solid " + t["couleur"])}'
                       f'<p style="margin: 16px 0 0; {D}; font-size: 26px; line-height: 1.1; color: #3d6379">{e(p["prenom"])}</p>'
                       f'<p style="margin: 4px 0 0; font-size: 15px; color: #4a4a4a">{e(p["fonction"])}</p>'
                       f'<p style="margin: 12px 0 0; display: flex; align-items: center; gap: 8px; font-size: 15px; color: #4a4a4a"><span style="width: 16px; height: 16px; border-radius: 5px; background: {t["couleur"]}; display: inline-block"></span>{len(t["communes"])} communes</p>'
                       f'{duo}<div style="height: 16px; flex: none"></div>'
                       f'<div style="width: 100%; border-top: 1px solid #e8e4dd; margin-top: auto; padding-top: 14px; display: flex; flex-direction: column; gap: 8px">'
                       + (f'<p style="margin: 0; font-size: 13px; color: #4a4a4a">{e(p["tel_std"])}</p>' if p.get('tel_std') else '')
                       + f'{bloc_coord(p.get("tel"), ag["agence"]["tel"], "Tél.", True)}{bloc_coord(p.get("mail"), ag["agence"].get("mail", ""), "E-mail", True)}</div></div>')
    n = sum(len(t['personnes']) for t in ag['secteurs'])
    contacts = ''
    for i, c in enumerate(ag.get('contacts', [])):
        p = ag['personnes'][c['personne']]
        if i:
            contacts += '<div style="width: 1px; align-self: stretch; margin: 28px 0; background: #d8d3cc; flex: none"></div>'
        contacts += (f'<div style="display: flex; align-items: center; gap: 18px; min-width: 0">'
                     f'{avatar(p, 88, "4px solid #ffffff")}'
                     f'<div><p style="margin: 0; font-size: 14px; font-weight: 700; letter-spacing: 0.02em; color: #c33c17">{e(c["titre"])}</p>'
                     f'<p style="margin: 4px 0 0; {D}; font-size: 24px; line-height: 1.1; color: #3d6379">{e(p["prenom"])}</p>'
                     f'<p style="margin: 2px 0 0; font-size: 15px; color: #4a4a4a">{e(p["fonction"])}</p>'
                     f'<div style="margin-top: 6px; display: flex; gap: 20px">'
                     f'{bloc_coord(p.get("tel") if c.get("afficher_tel", True) else "", "", "Tél.", True)}{bloc_coord(p.get("mail"), "", "E-mail", True)}</div></div></div>')
    bande = (f'<div style="position: absolute; left: 0; right: 0; bottom: 0; height: 152px; background: #f4efe8; display: flex; align-items: center; justify-content: space-between; gap: 28px; padding: 0 48px; box-sizing: border-box">'
             f'{contacts}{encadre_standards(ag)}</div>')
    titre = f"Vos interlocutrices en {ag['nom_departement']}"
    return (entete(ag['surtitre'], titre, ag['accroche_equipe'], 'h2', 38, 740)
            + f'<div style="position: absolute; left: 48px; right: 48px; top: 168px; display: grid; grid-template-columns: repeat({n}, minmax(0, 1fr)); gap: 16px">{cartes}</div>'
            + bande)


# ---------------------------------------------------------------- PDF page 3
def page3(ag, geo, url):
    secteurs = {t['id']: t for t in ag['secteurs']}
    cs = sorted([c for c in geo['communes'] if c['c'] in ag['communes']], key=lambda c: cle_tri(c['n']))
    nb = len(cs); par_col = math.ceil(nb / 4)
    cols = [cs[i:i + par_col] for i in range(0, nb, par_col)]
    def ligne(c, i):
        t = secteurs[ag['communes'][c['c']]]
        bg = '#f4efe8' if i % 2 == 0 else 'transparent'
        return (f'<li style="display: flex; align-items: center; justify-content: space-between; gap: 10px; height: 17px; padding: 0 6px; border-radius: 4px; background: {bg}">'
                f'<span style="font-size: 13px; color: #1a1a1a; white-space: nowrap">{e(c["n"])}</span>'
                f'<span style="display: flex; align-items: center; gap: 5px; font-size: 12px; font-weight: 600; color: #4a4a4a; white-space: nowrap"><span style="width: 9px; height: 9px; border-radius: 3px; background: {t["couleur"]}; display: inline-block; flex: none"></span>{e(t["label"])}</span></li>')
    grille = ('<div style="position: absolute; left: 42px; right: 42px; top: 122px; display: flex; justify-content: space-between">'
              + ''.join('<ul style="list-style: none; margin: 0; padding: 0; line-height: 17px">' + ''.join(ligne(c, i) for i, c in enumerate(col)) + '</ul>' for col in cols)
              + '</div>')
    aide = (f'{nb} communes de A à Z · Autres communes : nous consulter au {e(ag["agence"]["tel"])} · Recherche par code postal sur la '
            f'<a href="{e(url)}" style="color: #c33c17; font-weight: 600">carte en ligne</a>')
    tete = entete(ag['surtitre'], 'Index des communes', '', 'h2', 30).replace(
        '</h2></div>', f'</h2><p style="margin: 6px 0 0; font-size: 14px; color: #4a4a4a">{aide}</p></div>', 1)
    return tete + grille


def document_pdf(ag, geo, url):
    polices = ''.join(f"@font-face{{font-family:'{f}';font-weight:{w};src:url('../../modeles/fonts/{fic}') format('woff2')}}"
                      for f, w, fic in [('Assistant', 400, 'assistant-latin-400-normal.woff2'), ('Assistant', 600, 'assistant-latin-600-normal.woff2'),
                                        ('Assistant', 700, 'assistant-latin-700-normal.woff2'), ('League Spartan', 700, 'league-spartan-latin-700-normal.woff2'),
                                        ('League Spartan', 800, 'league-spartan-latin-800-normal.woff2')])
    pages = [page1(ag, geo, url), page2(ag), page3(ag, geo, url)]
    corps = ''.join(f'<div class="pg">{p}</div>' for p in pages)
    return (f'<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>{e(ag["titre"])}</title><style>{polices}'
            '@page{size:1123px 794px;margin:0}html,body{margin:0;padding:0}'
            ".pg{width:1123px;height:794px;position:relative;overflow:hidden;background:#fff;font-family:Assistant,'Helvetica Neue',Arial,sans-serif;color:#1a1a1a;break-after:page;page-break-after:always}"
            '.pg:last-child{break-after:auto;page-break-after:auto}a{color:#c33c17}</style></head>'
            f'<body>{corps}</body></html>')


# ---------------------------------------------------------------- page « Gérer ma carte »
def cle_gestion(slug):
    """Fin d'adresse secrète de la page « Gérer ma carte » : impossible à deviner sans la clé Notion du robot
    (le dépôt est public). Si cette clé est renouvelée, l'adresse change : les nouveaux liens apparaissent
    dans la page Notion « Liens de gestion des agences »."""
    return hmac.new(os.environ['NOTION_TOKEN'].encode(), f'gestion:{slug}'.encode(), hashlib.sha256).hexdigest()[:16]


def page_gestion(ag, slug, formulaire, url):
    def fiche(p, role):
        return {'n': p['prenom'], 'role': role, 'photo': ('../photos/' + p['photo'] + '?v=' + VERSION) if p['photo'] else '',
                'tel': p['tel_direct'], 'mail': p['mail_direct'], 'masque': bool(p.get('masquer_tel')),
                'tel_std': p['tel'] if not p['tel_direct'] else '', 'mail_std': p['mail'] if not p['mail_direct'] else ''}
    donnees_g = {'agence_id': slug, 'formulaire': f'https://tally.so/r/{formulaire}', 'carte': url,
                 'secteurs': [{'couleur': t['couleur'], 'communes': sum(1 for v in ag['communes'].values() if v == t['id']),
                               'personnes': [fiche(ag['personnes'][p], 'Responsable de secteur') for p in t['personnes']]}
                              for t in ag['secteurs']],
                 'contacts': [fiche(ag['personnes'][c['personne']], ag['personnes'][c['personne']]['fonction']) for c in ag['contacts']]}
    t = (MODELES / 'gestion.html').read_text(encoding='utf-8')
    for k, v in {'AGENCE': nbsp_dep(ag['agence']['nom']), 'CARTE': e(url)}.items():
        t = t.replace('{{' + k + '}}', v)
    if '{{' in t:
        raise SystemExit('Modèle de gestion : balise non remplacée')
    return t, donnees_g


# ---------------------------------------------------------------- page web
def page_web(ag, geo):
    ordre = [t['id'] for t in ag['secteurs']]
    secteurs = {t['id']: {'label': t['label'], 'couleur': t['couleur'],
                          'people': [{'n': ag['personnes'][p]['prenom'], 'p': ('photos/' + ag['personnes'][p]['photo'] + '?v=' + VERSION) if ag['personnes'][p]['photo'] else '',
                                      'tel': ag['personnes'][p].get('tel', ''), 'mail': ag['personnes'][p].get('mail', ''),
                                      'ts': ag['personnes'][p].get('tel_std', '')} for p in t['personnes']]}
                for t in ag['secteurs']}
    contacts = [{'nom': ag['personnes'][c['personne']]['prenom'], 'role': ag['personnes'][c['personne']]['fonction'],
                 'photo': ('photos/' + ag['personnes'][c['personne']]['photo'] + '?v=' + VERSION) if ag['personnes'][c['personne']]['photo'] else '',
                 'tel': ag['personnes'][c['personne']].get('tel', '') if c.get('afficher_tel', True) else '', 'mail': ag['personnes'][c['personne']].get('mail', '')}
                for c in ag.get('contacts', [])]
    data = {'W': geo['W'], 'H': geo['H'], 'outline': geo.get('outline', ''),
            'communes': [dict(c, r=ag['communes'].get(c['c'], '')) for c in geo['communes']],
            'agence': ag['agence'], 'contacts': contacts, 'secteurs': secteurs, 'ordre': ordre,
            'villes': {v[0]: [v[1], v[2]] for v in ag.get('villes_carte_web', [])},
            'departement': ag['departement'], 'hors_secteur': ag['message_hors_secteur'], 'version': VERSION}
    t = (MODELES / 'page.html').read_text(encoding='utf-8')
    for k, v in {'TITRE': e(ag['titre']), 'SURTITRE': nbsp_dep(ag['surtitre']), 'ACCROCHE_WEB': e(ag['accroche_web']), 'ACCROCHE_WEB_HERO': e(ag['accroche_web']).replace('? ', '?<br class="l"> ', 1),
                 'ACCROCHE_EQUIPE': e(ag['accroche_equipe']), 'EXEMPLE_RECHERCHE': e(ag['exemple_recherche']),
                 'FICHIER_PDF': e(ag['fichier_pdf']), 'DATE_MAJ': DATE_MAJ, 'VERSION': VERSION}.items():
        t = t.replace('{{' + k + '}}', v)
    if '{{' in t:
        raise SystemExit('Modèle web : balise non remplacée')
    return t, data


# ---------------------------------------------------------------- rendu
async def rendre_pdf(html_path, pdf_path, apercus=None):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        opts = {'args': ['--allow-file-access-from-files']}
        if os.environ.get('CHROME_PATH'):
            opts['executable_path'] = os.environ['CHROME_PATH']
        b = await p.chromium.launch(**opts)
        pg = await b.new_page()
        await pg.goto(html_path.as_uri())
        await pg.wait_for_load_state('networkidle')
        await pg.evaluate('document.fonts.ready')
        await pg.pdf(path=str(pdf_path), width='1123px', height='794px', print_background=True)
        if apercus:
            q = await b.new_page(viewport={'width': 1123, 'height': 794 * 3})
            await q.goto(html_path.as_uri())
            await q.evaluate('document.fonts.ready')
            await q.screenshot(path=str(apercus), full_page=True)
        await b.close()


def construire(slug, formulaire=''):
    travail = RACINE / 'build' / slug
    if travail.exists():
        shutil.rmtree(travail)
    travail.mkdir(parents=True)
    ag, geo = charger(slug, travail / 'photos')
    url = f'{BASE_URL}/{slug}/'
    sortie = PUBLIC / slug
    if sortie.exists():
        shutil.rmtree(sortie)
    shutil.copytree(travail / 'photos', sortie / 'photos')
    page, data = page_web(ag, geo)
    (sortie / 'index.html').write_text(page, encoding='utf-8')
    (sortie / 'data.json').write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    shutil.copytree(MODELES / 'brand', travail / 'brand')
    (travail / 'impression.html').write_text(document_pdf(ag, geo, url), encoding='utf-8')
    apercu = travail / 'apercu.png' if os.environ.get('APERCU') else None
    asyncio.run(rendre_pdf(travail / 'impression.html', sortie / ag['fichier_pdf'], apercu))
    print(f'{slug} : page web et PDF construits ({len(ag["communes"])} communes) -> {url}')
    if formulaire and donnees.notion_actif():
        dossier = sortie / f'gerer-{cle_gestion(slug)}'
        dossier.mkdir()
        page, donnees_g = page_gestion(ag, slug, formulaire, url)
        (dossier / 'index.html').write_text(page, encoding='utf-8')
        (dossier / 'donnees.json').write_text(json.dumps(donnees_g, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        print(f'{slug} : page « Gérer ma carte » construite')


def main():
    agences = sys.argv[1:] or sorted(p.name for p in (RACINE / 'agences').iterdir() if (p / 'agence.json').exists())
    PUBLIC.mkdir(exist_ok=True)
    if (PUBLIC / 'brand').exists():
        shutil.rmtree(PUBLIC / 'brand')
    shutil.copytree(MODELES / 'brand', PUBLIC / 'brand')
    if (PUBLIC / 'fonts').exists():
        shutil.rmtree(PUBLIC / 'fonts')
    shutil.copytree(MODELES / 'fonts', PUBLIC / 'fonts')
    (PUBLIC / '.nojekyll').write_text('')
    (PUBLIC / 'mentions-legales').mkdir(exist_ok=True)
    shutil.copyfile(MODELES / 'mentions.html', PUBLIC / 'mentions-legales' / 'index.html')
    (PUBLIC / 'index.html').write_text(
        '<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
        f'<meta http-equiv="refresh" content="0; url={CONFIG["site_web"]}"><title>Réseau AUXI\'life</title></head><body></body></html>', encoding='utf-8')
    formulaire = ''
    if donnees.notion_actif():
        try:
            formulaire = donnees.formulaire_tally()
        except Exception as ex:
            print(f'::warning::Page Notion « Liens de gestion des agences » illisible ({ex}).')
        if not formulaire:
            print("::warning::Lien du formulaire introuvable dans la page Notion « Liens de gestion des agences » : les pages « Gérer ma carte » ne sont pas construites.")
    en_erreur = []
    for slug in agences:   # une agence en échec ne bloque jamais la publication des autres
        try:
            construire(slug, formulaire)
        except (Exception, SystemExit) as ex:
            en_erreur.append(slug)
            print(f'::error::{slug} : construction impossible ({ex}). La version déjà en ligne est conservée.')
            try:
                restaurer(slug)
            except Exception as ex2:   # jamais publiée : on ne met surtout pas en ligne une page à moitié construite
                shutil.rmtree(PUBLIC / slug, ignore_errors=True)
                print(f'::warning::{slug} : aucune version précédente récupérée ({ex2.__class__.__name__}).')
    if formulaire:
        liens = []
        for slug in agences:
            ag = json.loads((RACINE / 'agences' / slug / 'agence.json').read_text(encoding='utf-8'))
            if (PUBLIC / slug / f'gerer-{cle_gestion(slug)}').exists():
                liens.append((html.unescape(ag['agence']['nom']), f'{BASE_URL}/{slug}/gerer-{cle_gestion(slug)}/'))
        try:
            if donnees.publier_liens(liens):
                print('Liens « Gérer ma carte » mis à jour dans Notion.')
        except Exception as ex:
            print(f'::warning::Liens « Gérer ma carte » non écrits dans Notion ({ex}).')
    sortie = os.environ.get('GITHUB_OUTPUT')
    if sortie:
        with open(sortie, 'a', encoding='utf-8') as f:
            f.write(f"agences_en_erreur={' '.join(en_erreur)}\n")


def restaurer(slug):
    """Remet dans la publication la version actuellement en ligne d'une agence dont la construction a échoué,
    pour que sa carte ne disparaisse pas."""
    ag = json.loads((RACINE / 'agences' / slug / 'agence.json').read_text(encoding='utf-8'))
    base = f"{CONFIG['base_url']}/{slug}/"
    sortie = PUBLIC / slug
    if sortie.exists():
        shutil.rmtree(sortie)
    (sortie / 'photos').mkdir(parents=True)
    for nom in ('index.html', 'data.json', ag['fichier_pdf']):
        r = requests.get(base + nom, timeout=60)
        r.raise_for_status()
        (sortie / nom).write_bytes(r.content)
    for nom in sorted(set(re.findall(r'photos/([\w.-]+\.jpg)', (sortie / 'data.json').read_text(encoding='utf-8')))):
        r = requests.get(base + 'photos/' + nom, timeout=60)
        if r.ok:
            (sortie / 'photos' / nom).write_bytes(r.content)
    if donnees.notion_actif():   # la page « Gérer ma carte » reste elle aussi disponible
        dossier = f'gerer-{cle_gestion(slug)}/'
        pages = {n: requests.get(base + dossier + n, timeout=60) for n in ('index.html', 'donnees.json')}
        if all(r.ok for r in pages.values()):
            (sortie / dossier).mkdir()
            for n, r in pages.items():
                (sortie / dossier / n).write_bytes(r.content)


if __name__ == '__main__':
    main()
