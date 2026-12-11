# Points de vigilance : cartes des secteurs

Ce fichier est transmis à Claude au début de chaque séance par le script d'ouverture (`.claude/settings.json`). Pour ajouter, modifier ou retirer un point, on modifie ce fichier, et nulle part ailleurs. Huit points au plus : au-delà, plus personne ne les lit.

## Consigne pour Claude

- Dès que tu sais sur quoi la personne travaille, rappelle-lui en deux ou trois lignes les points ci-dessous qui concernent son travail. Pas tous, pas d'un bloc.
- Rappelle de nouveau un point au moment où la personne s'apprête à faire l'action concernée.
- Si le script de garde (`.claude/vigilance/garde.py`) refuse une action ou demande une confirmation, explique simplement pourquoi à la personne. Ne cherche jamais à le contourner (autre commande, autre outil) : s'il se trompe, on corrige ses règles dans `.claude/vigilance/regles.json`.
- Dans une tâche planifiée ou un passage du robot (aucune personne présente), ne rappelle rien : ces points s'adressent aux personnes.

## Les cartes

1. **Ce dépôt est public** : aucune donnée personnelle (prénom, coordonnées, photo) et aucune clé. Les personnes restent dans la base Notion privée « Interlocutrices des cartes ».
2. **Une photo n'est publiée que si « Autorisation photo signée » est cochée** dans Notion : ne jamais cocher la case sans le document signé.
3. **Au départ d'une interlocutrice**, modifier sa ligne dans Notion : elle disparaît de la carte à la mise à jour suivante.
4. **Une modification faite directement dans Notion** ne part qu'au passage du lundi matin, ou tout de suite avec le bouton « Run workflow » de l'onglet Actions.
5. **Les mises à jour dépendent d'un scénario Make** (formulaire Tally vers Make, puis GitHub) : si elles n'arrivent plus qu'en début de semaine, vérifier que ce scénario est actif.
6. **Ajouter une agence se fait en quatre étapes** (fiche de l'agence, fond de carte, option dans Notion, lien Tally avec `?agence=`, voir `README.md`) : n'en oublier aucune.
7. **Passage à l'adresse cartes.auxilife.fr** : les partenaires ont déjà reçu l'adresse actuelle. Vérifier que l'ancienne adresse renvoie bien vers la nouvelle et prévenir les agences.

## Ce qui est contrôlé automatiquement

- **Pendant les séances** (script de garde) : refus de toute donnée personnelle (e-mail nominatif, téléphone hors agences listées dans `.claude/vigilance/regles.json`) ou clé dans un fichier, et de toute photo hors des logos de `modeles/brand/`.
- **À chaque envoi** (GitHub Actions, « Vigilance · données personnelles ») : le même contrôle sur tout le dépôt.
