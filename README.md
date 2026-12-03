# Cartes des secteurs du Réseau AUXI'life

Une carte par agence, pour les partenaires (prescripteurs) : une page web consultable par commune et un PDF à télécharger, toujours à la même adresse et toujours à jour.

- Corrèze (pilote) : `https://communication-auxi.github.io/cartes-secteurs/correze/`

## Comment ça marche

1. **L'agence** remplit le formulaire Tally « Mise à jour de la carte des secteurs » (photo, téléphone ou e-mail, communes, remplacement d'une responsable de secteur).
2. **Tally** dépose la demande dans la base Notion « Demandes de mise à jour » (intégration native, gratuite).
3. **Le robot GitHub** passe toutes les heures : il applique les demandes, reconstruit la page web et le PDF, puis les publie. Chaque demande reçoit dans Notion le statut « Appliquée » ou « Erreur » avec un message.

Aucun abonnement payant : Tally gratuit, Notion existant, GitHub gratuit (dépôt public).

## Données personnelles (RGPD)

Ce dépôt est public : il ne contient **aucune donnée personnelle**. Les prénoms, coordonnées et photos sont dans la base Notion privée « Interlocutrices des cartes » (page *Tableau de bord / Cartes des secteurs des agences*), lue par le robot au moment de la publication.

Une photo n'est publiée que si la case **« Autorisation photo signée »** est cochée. Sinon, un médaillon avec l'initiale s'affiche. Au départ d'une personne, il suffit de modifier sa ligne dans Notion : elle disparaît de la page à la mise à jour suivante.

## Où sont les choses

| Élément | Emplacement |
|---|---|
| Textes, couleurs des secteurs, communes de chaque secteur | `agences/<agence>/agence.json` |
| Fond de carte (contours des communes) | `geo/<département>.json` |
| Personnes, coordonnées, photos | Notion, base « Interlocutrices des cartes » |
| Signature, site web, adresse de publication | `site.json` |
| Modèle de la page web | `modeles/page.html` |
| Mise en page du PDF | `scripts/construire.py` |

## Réglages faits une seule fois

- Secret GitHub `NOTION_TOKEN` (Settings > Secrets and variables > Actions) : jeton d'une intégration Notion interne, partagée avec la page « Cartes des secteurs des agences ».
- GitHub Pages (Settings > Pages) : source « GitHub Actions ».
- Plus tard : adresse définitive `cartes.auxilife.fr` (enregistrement DNS par la DSI, puis `base_url` dans `site.json`).

## Ajouter une agence

1. Créer `agences/<agence>/agence.json` sur le modèle de la Corrèze (textes, secteurs, communes).
2. Ajouter le fond de carte du département dans `geo/` s'il n'existe pas.
3. Ajouter l'agence dans les options « Agence » des deux bases Notion et y saisir ses interlocutrices.
4. Envoyer à l'agence le lien du formulaire Tally avec `?agence=<agence>`.

## En cas de problème

L'onglet **Actions** du dépôt montre chaque passage du robot. Un échec envoie un e-mail aux administrateurs du dépôt. Le bouton **Run workflow** relance une mise à jour immédiatement.

Essai local : `CHROME_PATH=/usr/bin/google-chrome python scripts/construire.py` avec un fichier `agences/<agence>/personnes.local.json` (non versionné) à la place de Notion.
