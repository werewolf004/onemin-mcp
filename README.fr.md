# onemin-mcp

[![Tests](https://github.com/werewolf004/onemin-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/werewolf004/onemin-mcp/actions/workflows/tests.yml)

**Un serveur MCP qui branche [1min.ai](https://1min.ai) sur Claude (Claude Code et Claude Desktop).**
Claude reste le pilote ; le travail lourd ou répétitif est confié aux 60+ modèles de ton compte 1min.ai (GPT, DeepSeek, Qwen, Mistral, Kimi, Claude via AWS Bedrock…), payé en crédits 1min au lieu de ton abonnement Claude.

🇬🇧 [English version](README.md)

- Un seul fichier Python, **bibliothèque standard uniquement** (aucun `pip install`)
- 16 outils : chat, lots, traitement de fichiers, comparaison de modèles, images, voix, transcription, sons et musique, vidéo, YouTube, suivi de consommation, relevé des prix
- Lit le texte, **Word, Excel, PowerPoint** (convertis localement), les PDF (pièce jointe) et les **images (vision)** ; un contenu trop long est **découpé puis synthétisé** automatiquement
- Garde-fous intégrés : estimation et plafonds avant envoi, relances sans double facturation, masquage des données sensibles, sauvegardes automatiques

> Projet indépendant, sans lien avec 1min.ai.

## Outils

| Outil | Rôle |
|---|---|
| `onemin_chat` | Un prompt vers n'importe quel modèle. Fichiers locaux (texte, Office, PDF, images), sortie dans un fichier, **mémoire de conversation** (`conversation_id`), recherche web |
| `onemin_batch` | Plusieurs prompts indépendants en parallèle |
| `onemin_process_files` | Une consigne appliquée à de nombreux fichiers ; résultats écrits sur disque, seul un bilan revient à Claude. `skip_existing` reprend un lot interrompu |
| `onemin_compare` | La même question à 2 à 5 modèles côte à côte, avec le coût de chacun |
| `onemin_usage` | Consommation depuis le journal local (par modèle, outil, jour) + compteur mensuel 1min |
| `onemin_refresh_prices` | Relève les prix (payant ; nouveaux modèles seulement par défaut, `models: ["all"]` pour toute la grille). Les prix se mettent aussi à jour **gratuitement** à chaque réponse de chat |
| `onemin_generate_image` | gpt-image-2, FLUX 2 Pro… enregistrées sur disque |
| `onemin_text_to_speech` | OpenAI TTS, ElevenLabs |
| `onemin_transcribe` | Transcription Whisper d'un fichier audio ou vidéo local |
| `onemin_generate_sound` | Effets sonores ou musique ElevenLabs |
| `onemin_generate_video` | Seedance, Kling, Veo 3, Sora 2, Hailuo, Luma (⚠️ très cher, voir plus bas) |
| `onemin_youtube` | Résumé, transcription ou traduction d'une vidéo YouTube |
| `onemin_list_models`, `onemin_upload`, `onemin_get_result`, `onemin_feature` | Liste des modèles, envoi de fichiers, résultats asynchrones, accès brut à `/api/features` |

## Garde-fous

- **Budget** : chaque appel chat / lot / fichiers / comparaison est estimé *avant* l'envoi et refusé au-delà d'un plafond par appel (50 000 crédits par défaut) ou par jour (500 000). Claude doit alors te demander ton accord et relancer avec `max_credits`. `estimate_only: true` donne l'estimation sans rien envoyer.
- **Garde-fou des médias** : images, voix, sons, musique, vidéo et YouTube sont estimés d'après tes appels précédents (1min ne publie pas ces prix) et plafonnés comme le chat. **La vidéo et la musique exigent `confirm: true`**, donné seulement après ton accord explicite.
- **Relances sûres** : relance automatique uniquement quand 1min n'a *pas* traité la demande (HTTP 429 / 503, connexion refusée, DNS). Un délai dépassé ou une coupure pendant l'échange n'est **jamais** relancé (l'appel a peut-être été facturé) et il est inscrit au journal avec le statut `UNKNOWN`.
- **Masquage** (`redact: true`) : IP, e-mails, adresses MAC, mots de passe, clés d'API, jetons, JWT, clés privées, noms d'utilisateur (chemins personnels, logs SSH / PAM / sudo, `user=`), noms de machines des logs syslog, domaines internes (`.lan`, `.local`, `.home`…) et tes propres mots (`redact_terms` : noms de machines, de personnes…) sont remplacés avant l'envoi par des étiquettes stables comme `[IP-72d896]`, puis remis en clair localement dans la réponse. Idéal pour des logs ou des configs. Refusé pour les PDF et les images (envoyés tels quels, impossibles à masquer).
- **Contenus longs** : au-delà de 150 000 caractères (`chunk_chars`), le texte est découpé, chaque partie traitée en parallèle, puis une synthèse finale est produite. Fichiers jusqu'à 5 millions de caractères.
- **Sauvegardes** : tout fichier sur le point d'être écrasé est d'abord copié dans `backups/<date>/`.
- **Journal** : chaque appel est noté `PENDING` *avant* l'envoi (identifiant local + empreinte de la requête, jamais le texte), puis clos avec le coût réellement facturé ou `UNKNOWN`. `onemin_usage` signale les tentatives interrompues et **réconcilie** le journal avec le compteur mensuel 1min : il affiche les crédits facturés absents du journal (appli web, réponses perdues).

## Installation

1. Python 3.9 ou plus récent (Windows, macOS, Linux).
2. Mets ta clé API 1min dans la variable d'environnement `ONEMIN_API_KEY` (Windows : *Modifier les variables d'environnement pour votre compte*). Ne la mets jamais dans un fichier du dépôt.
3. Facultatif : copie `onemin_config.example.json` en `onemin_config.json` pour changer les plafonds ou ajouter des `redact_terms` permanents.

**Claude Code** : ajoute dans `~/.claude.json` :

```json
"mcpServers": {
  "onemin": {
    "type": "stdio",
    "command": "python",
    "args": ["C:/chemin/vers/onemin_mcp.py"]
  }
}
```

**Claude Desktop (onglet Chat)** : le même bloc dans `claude_desktop_config.json` (Windows : `%APPDATA%\Claude\`), avec éventuellement `"env": {"ONEMIN_OUTPUT_DIR": "C:/quelque/part"}` pour les fichiers générés.

**Recommandé : valider chaque envoi.** Dans `~/.claude/settings.json` :

```json
"permissions": { "ask": ["mcp__onemin"] }
```

Claude te demandera alors ton accord avant tout envoi à 1min.

Redémarre complètement Claude ensuite. Test rapide sans Claude : `python onemin_test.py models`.

## Ce qu'on a appris en chemin

- **La facturation réelle vaut exactement 3 fois les prix `creditMetadata`** renvoyés par l'API, sur tous les modèles, dans l'appli web comme par l'API (Haiku 5.5 : 149 tokens en entrée + 4 en sortie → 18,6 d'après la grille, 56 facturés). Le serveur applique `price_multiplier: 3.0`.
- ⚠️ **La vidéo est extrêmement chère** : un clip de 5 secondes en 720p avec Seedance 2.0 Fast a coûté **1 829 520 crédits** (presque une recharge mensuelle de 2 M), alors que l'appli affiche 1 360 800 pour exactement les mêmes réglages : l'API a facturé **34 % de plus** (signalé à 1min). Activer ou non l'audio ne change pas le prix dans l'appli.
- 1min ajoute **environ 140 tokens de consignes cachées à chaque appel** : regrouper les petites tâches dans un seul appel.
- Les modèles qui raisonnent (gpt-5*, gpt-6*, o3, magistral) facturent leurs tokens de réflexion invisibles : gpt-5-nano a utilisé ~620 tokens pour une phrase.
- **Les modèles Claude ne marchent que sur l'API native** (`/api/chat-with-ai`) avec des identifiants Bedrock : `us.anthropic.claude-haiku-5-5`, `-sonnet-5-5`, `-opus-5-5`, `-fable-5-2`… Ils ne sont pas sur l'endpoint compatible OpenAI `/openai/v1`.
- Cloudflare bloque le User-Agent par défaut de Python `urllib` (HTTP 403, erreur 1010) : en envoyer un personnalisé.
- PDF / DOCX en pièce jointe : envoi sur `/api/assets`, puis `fileContent.uuid` (et non la clé de l'asset) dans `attachments.files`.
- `gpt-image-2` exige une `size` explicite ; `gpt-image-1` n'est pas pris en charge.
- Un membre d'équipe avec une limite mensuelle de 0 reçoit `MEMBER_CREDIT_LIMIT_REACHED` à chaque appel.

Voir [PRICES.md](PRICES.md) pour la grille des prix par modèle (relevée le 2026-12-06).

## Tests

```
python -m unittest discover -s tests -v
```

Hors ligne uniquement : aucun appel réseau, aucun crédit dépensé. Ils tournent à chaque publication (Linux et Windows, Python 3.9 à 3.13). Historique des versions : [CHANGELOG.md](CHANGELOG.md).

## Licence

[MIT](LICENSE)
