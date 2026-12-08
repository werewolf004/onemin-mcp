# Tarifs 1min.ai par modèle de chat

Relevé le 2026-12-06 via l'API (`creditMetadata`). Crédits par token.

> ⚠️ **Facturation réelle = 3 × ces valeurs** (vérifié sur tous les appels, appli web comme API). Exemple réel : Haiku 5.5, 149 tokens en entrée + 4 en sortie → grille 18,6 crédits, facturé 56. 1min ajoute aussi ~140 tokens de consignes cachées à chaque appel.
>
> **Real billing = 3 × these values** (checked on every call, web app and API alike). 1min also adds ~140 hidden prompt tokens to every call.

Exemple : 1 000 tokens générés coûtent `sortie × 1 000 × 3` crédits.

| Modèle (identifiant API) | Nom | Entrée | Sortie | Crédits / 1 000 tokens de sortie | Tokens de sortie pour 4 M crédits | Contexte | Sortie max |
|---|---|---|---|---|---|---|---|
| `qwen3.7-flash` | Qwen 3.7 Flash - Alibaba Cloud | 0.03 | 0.13 | 130 | 30.8 M | 1 000 000 | 65 536 |
| `open-mistral-nemo` | Mistral Open Nemo - MistralAI | 0.15 | 0.15 | 150 | 26.7 M | 128 000 | 4 096 |
| `ministral-14b-latest` | Ministral 14B Latest - MistralAI | 0.2 | 0.2 | 200 | 20.0 M | 256 000 | 4 096 |
| `mistral-small-latest` | Mistral Small - MistralAI | 0.1 | 0.3 | 300 | 13.3 M | 32 000 | 4 096 |
| `gpt-5-nano` | GPT-5 Nano - OpenAI | 0.05 | 0.4 | 400 | 10.0 M | 400 000 | 128 000 |
| `qwen3.8-flash` | Qwen3.8 Flash - Alibaba Cloud | 0.15 | 0.47 | 470 | 8.5 M | 1 000 000 | 131 072 |
| `gpt-6-luna` | GPT-6 Luna - OpenAI | 0.1 | 0.5 | 500 | 8.0 M | 1 050 000 | 128 000 |
| `meta/muse-ember` | Muse Ember | 0.1 | 0.5 | 500 | 8.0 M | 1 048 576 | 943 718 |
| `glm-5.3-flash` | GLM-5.3 Flash - Z.AI | 0.15 | 0.5 | 500 | 8.0 M | 1 000 000 | 128 000 |
| `us.anthropic.claude-haiku-5-5` | Claude 5.5 Haiku - AWS Bedrock US | 0.11 | 0.55 | 550 | 7.3 M | 1 000 000 | 128 000 |
| `gpt-4o-mini` | GPT-4o Mini - OpenAI | 0.15 | 0.6 | 600 | 6.7 M | 128 000 | 16 384 |
| `mistral-small-2603` | Mistral Small 4 - MistralAI | 0.15 | 0.6 | 600 | 6.7 M | 256 000 | 65 536 |
| `deepseek-flash` | DeepSeek V4.1 Flash | 0.3 | 1.2 | 1 200 | 3.3 M | 1 000 000 | 384 000 |
| `qwen-plus` | Qwen Plus - Alibaba Cloud | 0.4 | 1.2 | 1 200 | 3.3 M | 128 000 | 8 192 |
| `gpt-5.4-nano` | GPT-5.4 Nano - OpenAI | 0.2 | 1.25 | 1 250 | 3.2 M | 400 000 | 128 000 |
| `qwen3.6-flash` | Qwen 3.6 Flash - Alibaba Cloud | 0.25 | 1.5 | 1 500 | 2.7 M | 1 000 000 | 65 536 |
| `magistral-small-latest` | Magistral Small 1.2 - MistralAI | 0.5 | 1.5 | 1 500 | 2.7 M | 128 000 | 40 000 |
| `mistral-large-2512` | Mistral Large 3 - MistralAI | 0.5 | 1.5 | 1 500 | 2.7 M | 256 000 | 65 536 |
| `gpt-4.1-mini` | GPT-4.1 mini - OpenAI | 0.4 | 1.6 | 1 600 | 2.5 M | 1 047 576 | 32 768 |
| `qwen3.7-plus` | Qwen 3.7 Plus - Alibaba Cloud | 0.4 | 1.6 | 1 600 | 2.5 M | 1 000 000 | 65 536 |
| `gpt-5-mini` | GPT-5 Mini - OpenAI | 0.25 | 2 | 2 000 | 2.0 M | 400 000 | 16 384 |
| `qwen-flash` | Qwen Flash - Alibaba Cloud | 0.25 | 2 | 2 000 | 2.0 M | 1 000 000 | 32 768 |
| `mistral-medium-latest` | Mistral Medium 3.1 - MistralAI | 0.4 | 2 | 2 000 | 2.0 M | 128 000 | 128 000 |
| `mistral-large-4` | Mistral Large 4 - MistralAI | 0.7 | 2.1 | 2 100 | 1.9 M | 1 000 000 | 256 000 |
| `qwen3.6-plus` | Qwen 3.6 Plus - Alibaba Cloud | 0.5 | 3 | 3 000 | 1.3 M | 1 000 000 | 65 536 |
| `glm-5` | GLM-5 - Z.AI | 1 | 3.2 | 3 200 | 1.2 M | 200 000 | 128 000 |
| `deepseek-v4-pro` | DeepSeek V4 Pro | 1.32 | 3.96 | 3 960 | 1.0 M | 1 000 000 | 128 000 |
| `moonshotai/kimi-k2.6` | Kimi K2.6 -  Moonshot AI | 0.95 | 4 | 4 000 | 1.0 M | 262 144 | 32 768 |
| `moonshotai/kimi-k2.7-code` | Kimi K2.7 Code -  Moonshot AI | 0.95 | 4 | 4 000 | 1.0 M | 262 144 | 32 768 |
| `meta/muse-spark-1.1` | Muse Spark 1.1 - MetaAI | 1.25 | 4.25 | 4 250 | 0.9 M | 1 048 576 | 131 072 |
| `meta/muse-spark-1.2` | Muse Spark 1.2 - MetaAI | 1.25 | 4.25 | 4 250 | 0.9 M | 1 048 576 | 131 072 |
| `meta/muse-spark-1.3` | Muse Spark 1.3 - MetaAI | 1.25 | 4.25 | 4 250 | 0.9 M | 1 048 576 | 131 072 |
| `glm-5.1` | GLM-5.1 - Z.AI | 1.4 | 4.4 | 4 400 | 0.9 M | 200 000 | 128 000 |
| `glm-5.2` | GLM-5.2 - Z.AI | 1.4 | 4.4 | 4 400 | 0.9 M | 1 000 000 | 128 000 |
| `glm-5.3` | GLM-5.3 - Z.AI | 1.4 | 4.4 | 4 400 | 0.9 M | 1 000 000 | 128 000 |
| `gpt-5.4-mini` | GPT-5.4 Mini - OpenAI | 0.75 | 4.5 | 4 500 | 0.9 M | 400 000 | 128 000 |
| `qwen4-max` | Qwen4 Max - Alibaba Cloud | 1.5 | 4.5 | 4 500 | 0.9 M | 1 000 000 | 131 072 |
| `gpt-6.1-terra` | GPT-6.1 Terra - OpenAI | 1 | 5 | 5 000 | 0.8 M | 1 050 000 | 128 000 |
| `magistral-medium-latest` | Magistral Medium 1.2 - MistralAI | 2 | 5 | 5 000 | 0.8 M | 128 000 | 40 000 |
| `gpt-5.6-luna` | GPT-5.6 Luna - OpenAI | 1 | 6 | 6 000 | 0.7 M | 1 050 000 | 128 000 |
| `mistral-large-latest` | Mistral Large 2 - MistralAI | 2 | 6 | 6 000 | 0.7 M | 128 000 | 4 096 |
| `qwen3.8-max` | Qwen3.8 Max - Alibaba Cloud | 2 | 6 | 6 000 | 0.7 M | 1 000 000 | 131 072 |
| `qwen-max` | Qwen Max - Alibaba Cloud | 1.6 | 6.4 | 6 400 | 0.6 M | 32 768 | 8 192 |
| `mistral-medium-3-5` | Mistral Medium 3.5 - MistralAI | 1.5 | 7.5 | 7 500 | 0.5 M | 256 000 | 65 536 |
| `qwen3.7-max` | Qwen 3.7 Max - Alibaba Cloud | 2.5 | 7.5 | 7 500 | 0.5 M | 1 000 000 | 65 536 |
| `gpt-4.1` | GPT-4.1 - OpenAI | 2 | 8 | 8 000 | 0.5 M | 1 047 576 | 32 768 |
| `o3` | o3 - OpenAI | 2 | 8 | 8 000 | 0.5 M | 200 000 | 100 000 |
| `gpt-5` | GPT-5 - OpenAI | 1.25 | 10 | 10 000 | 0.4 M | 400 000 | 16 384 |
| `gpt-5.1` | GPT-5.1 - OpenAI | 1.25 | 10 | 10 000 | 0.4 M | 400 000 | 128 000 |
| `gpt-6-sol` | GPT-6 Sol - OpenAI | 2 | 10 | 10 000 | 0.4 M | 1 050 000 | 128 000 |
| `gpt-6.1-sol` | GPT-6.1 Sol - OpenAI | 2 | 10 | 10 000 | 0.4 M | 1 050 000 | 128 000 |
| `gpt-6.2-sol` | GPT-6.2 Sol - OpenAI | 2 | 10 | 10 000 | 0.4 M | 1 050 000 | 128 000 |
| `moonshotai/kimi-k3.1-pro` | Kimi K3.1 Pro -  Moonshot AI | 2 | 10 | 10 000 | 0.4 M | 1 048 576 | 943 718 |
| `gpt-4o` | GPT-4o - OpenAI | 2.5 | 10 | 10 000 | 0.4 M | 128 000 | 16 384 |
| `us.anthropic.claude-sonnet-5-5` | Claude 5.5 Sonnet - AWS Bedrock US | 2.2 | 11 | 11 000 | 0.4 M | 1 000 000 | 128 000 |
| `gpt-5.2` | GPT-5.2 - OpenAI | 1.75 | 14 | 14 000 | 0.3 M | 400 000 | 128 000 |
| `gpt-5.4` | GPT-5.4 - OpenAI | 2.5 | 15 | 15 000 | 0.3 M | 1 050 000 | 128 000 |
| `gpt-5.6-terra` | GPT-5.6 Terra - OpenAI | 2.5 | 15 | 15 000 | 0.3 M | 1 050 000 | 128 000 |
| `us.anthropic.claude-sonnet-4-6` | Claude 4.6 Sonnet - AWS Bedrock US | 3.3 | 16.5 | 16 500 | 0.2 M | 1 000 000 | 64 000 |
| `meta/muse-wonder` | Muse Wonder - MetaAI | 4 | 20 | 20 000 | 0.2 M | 1 048 576 | 131 072 |
| `us.anthropic.claude-opus-5-5` | Claude 5.5 Opus - AWS Bedrock US | 4.4 | 22 | 22 000 | 0.2 M | 1 000 000 | 128 000 |
| `us.anthropic.claude-opus-4-8` | Claude 4.8 Opus - AWS Bedrock US | 5.5 | 27.5 | 27 500 | 0.1 M | 1 000 000 | 128 000 |
| `gpt-5.5` | GPT-5.5 - OpenAI | 5 | 30 | 30 000 | 0.1 M | 1 050 000 | 128 000 |
| `gpt-5.6-sol` | GPT-5.6 Sol - OpenAI | 5 | 30 | 30 000 | 0.1 M | 1 050 000 | 128 000 |
| `gpt-6.2-astra` | GPT-6.2 Astra - OpenAI | 8 | 40 | 40 000 | 0.1 M | 1 050 000 | 128 000 |
| `us.anthropic.claude-fable-5-2` | Claude 5.2 Fable - AWS Bedrock US | 8.8 | 44 | 44 000 | 0.1 M | 1 000 000 | 128 000 |
| `gpt-6-astra` | GPT-6 Astra - OpenAI | 10 | 50 | 50 000 | 0.1 M | 1 050 000 | 128 000 |

Note : gpt-6-astra (10 / 50) a renvoyé FAILURE lors du relevé.
