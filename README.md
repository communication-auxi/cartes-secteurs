# Cartes des secteurs du Réseau AUXI'life

Une carte par agence, pour les partenaires (prescripteurs) : une page web consultable par commune et un PDF à télécharger, toujours à la même adresse et toujours à jour.

- Corrèze (pilote) : `https://communication-auxi.github.io/cartes-secteurs/correze/`

## Comment ça marche

1. **L'agence** remplit le formulaire Tally « Mise à jour de la carte des secteurs » (photo, téléphone ou e-mail, communes, remplacement d'une responsable de secteur).
2. **Tally** dépose la demande dans la base Notion « Demandes de mise à jour » (intégration native, gratuite).
3. **Le robot GitHub** est lancé par Make dès qu'un formulaire est envoyé (webhook Tally vers Make, puis appel GitHub) : il applique les demandes, reconstruit la page web et le PDF, puis les publie en quelques minutes. Chaque demande reçoit dans Notion le statut « Appliquée » ou « Erreur » avec un message. Un passage de sécurité a lieu chaque lundi matin ; une modification faite directement dans Notion se publie avec le bouton « Run workflow ».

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
| Points de vigilance rappelés par Claude pendant les séances | `VIGILANCE.md`, transmis au début de chaque séance par le script d'ouverture `.claude/settings.json` |

## Réglages faits une seule fois

- Secret GitHub `NOTION_TOKEN` (Settings > Secrets and variables > Actions) : jeton d'une intégration Notion interne, partagée avec la page « Cartes des secteurs des agences ».
- GitHub Pages (Settings > Pages) : source « GitHub Actions ».
- Plus tard : adresse définitive `cartes.auxilife.fr` (enregistrement DNS par la DSI, puis `base_url` dans `site.json`).

## Ajouter une agence

1. Créer `agences/<agence>/agence.json` sur le modèle de la Corrèze (textes, secteurs, communes).
2. Ajouter le fond de carte du département dans `geo/` s'il n'existe pas.
3. Ajouter l'agence dans les options « Agence » de la base Notion « Interlocutrices des cartes » et y saisir ses interlocutrices (la base « Demandes » reçoit l'agence en texte, rien à faire).
4. Envoyer à l'agence le lien du formulaire Tally avec `?agence=<agence>`.

## En cas de problème

L'onglet **Actions** du dépôt montre chaque passage du robot. Le bouton **Run workflow** relance une mise à jour immédiatement.

- **Demande en erreur** : elle ne modifie rien, reçoit le statut « Erreur » et un message clair dans Notion, et le passage du robot finit en échec volontaire : GitHub envoie alors un e-mail au compte du dépôt. Les autres demandes et la publication ne sont pas bloquées.
- **Tolérance** : le robot accepte les prénoms sans accent, avec un nom de famille ou une petite faute (« Laeticia »), les communes abrégées (« St », « Ste », « Brive ») et les numéros au format international. Il refuse toute ambiguïté (« Saint Hilaire ») plutôt que de deviner.
- **Photos** : JPG, PNG et HEIC (iPhone) acceptés ; un fichier illisible est refusé avec un message.
- **Mise en veille GitHub** : GitHub suspend les tâches planifiées d'un dépôt public inactif depuis 60 jours. Le robot réactive sa tâche à chaque passage pour l'éviter.
- **Coordonnées manquantes** : jamais de mention « à compléter » publique ; le standard de l'agence s'affiche à la place.
- **Polices** : servies depuis le site (pas de Google Fonts, aucun transfert d'adresse IP vers Google). Les pages sont exclues des moteurs de recherche (`noindex`).

Essai local : `CHROME_PATH=/usr/bin/google-chrome python scripts/construire.py` avec un fichier `agences/<agence>/personnes.local.json` (non versionné) à la place de Notion.
