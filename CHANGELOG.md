# Changelog

Toutes les évolutions notables du projet. / All notable changes to this project.

## [0.8.0] — 2026-12-08

### Ajouté / Added
- **Garde-fou des médias** : images, voix, transcription, sons, musique, vidéo, YouTube et appels bruts ont maintenant une estimation (`estimate_only`) et respectent les plafonds. 1min ne publie pas ces prix : le coût est appris du journal (le plus élevé des 20 derniers appels). **La vidéo et la musique exigent `confirm: true`**, à ne passer qu'après accord explicite de l'utilisateur.
  *Media guard: cost estimate learned from the usage log, caps enforced, video and music require `confirm: true`.*
- **Masquage étendu** : noms d'utilisateur (chemins `C:\Users\…`, `/home/…`, logs SSH / PAM / sudo, champs `user=`), champ hôte des lignes syslog, noms de domaine internes (`.lan`, `.local`, `.home`, `.internal`…). Les comptes système (`root`, `admin`, `nobody`…) restent en clair pour garder les logs lisibles.
  *Extended masking: user names, syslog host field, internal domain names; system accounts kept readable.*
- **Tests hors ligne** (`tests/`, 25 tests, aucun appel réseau) et **GitHub Actions** sur Linux et Windows, Python 3.9 / 3.12 / 3.13.
  *Offline test suite and CI.*
- Ce `CHANGELOG` et des versions publiées sur GitHub.

## [0.7.0] — 2026-12-08

### Ajouté / Added
- **Images (vision)** : png, jpg, webp, gif envoyés au modèle via `attachments.images`.
- **Word, Excel, PowerPoint** convertis en texte localement (bibliothèque standard) : compatibles avec le masquage et le découpage.
- **Découpage des contenus longs** : au-delà de `chunk_chars` (150 000 caractères), traitement par parties en parallèle puis synthèse finale. Fichiers jusqu'à 5 millions de caractères.
- **Prix à jour** : la grille se met à jour gratuitement à chaque réponse de chat ; nouvel outil `onemin_refresh_prices` (nouveaux modèles par défaut). Le guide de choix affiche les prix réellement facturés.

## [0.6.0] — 2026-12-08

Première version publiée. / First public release.
- 15 outils : chat (avec mémoire, fichiers, recherche web), lots, traitement de fichiers, comparaison de modèles, images, voix, transcription, sons et musique, vidéo, YouTube, suivi de consommation.
- Garde-fou budget (estimation avant envoi, plafonds par appel et par jour), relances sans double facturation, statut `UNKNOWN` pour les réponses perdues, masquage des données sensibles, reprise des lots (`skip_existing`), sauvegardes automatiques.

[0.8.0]: https://github.com/werewolf004/onemin-mcp/releases/tag/v0.8.0
[0.7.0]: https://github.com/werewolf004/onemin-mcp/releases/tag/v0.7.0
[0.6.0]: https://github.com/werewolf004/onemin-mcp/releases/tag/v0.6.0
