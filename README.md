# onemin-mcp

[![Tests](https://github.com/werewolf004/onemin-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/werewolf004/onemin-mcp/actions/workflows/tests.yml)

**An MCP server that plugs [1min.ai](https://1min.ai) into Claude (Claude Code and Claude Desktop).**
Claude stays the pilot; heavy or repetitive work is delegated to the 60+ models of your 1min.ai account (GPT, DeepSeek, Qwen, Mistral, Kimi, Claude via AWS Bedrock…), paid with 1min credits instead of your Claude subscription.

🇫🇷 [Version française](README.fr.md)

- Single Python file, **standard library only** (no `pip install`)
- 16 tools: chat, batch, file processing, multi-model compare, images, speech, transcription, sound/music, video, YouTube, usage tracking, price refresh
- Reads text, **Word, Excel, PowerPoint** (converted locally), PDF (attachment) and **images (vision)**; long content is **split and synthesized** automatically
- Built-in safeguards: cost estimate and caps before sending, safe retries, sensitive-data masking, automatic backups

> Not affiliated with 1min.ai. Tool descriptions (read by Claude) are written in French; Claude handles them fine in any language.

## Tools

| Tool | What it does |
|---|---|
| `onemin_chat` | One prompt to any model. Optional local files (text, Office, PDF, images), output to file, **multi-turn memory** (`conversation_id`), web search |
| `onemin_batch` | Many independent prompts in parallel |
| `onemin_process_files` | Applies an instruction to many local files; results written to disk, only a summary goes back to Claude. `skip_existing` resumes an interrupted run |
| `onemin_compare` | Same question to 2–5 models side by side, with the cost of each |
| `onemin_usage` | Credit usage from the local log (per model / tool / day) + 1min monthly counter |
| `onemin_refresh_prices` | Re-reads model prices (paid; new models only by default, `models: ["all"]` for the whole grid). Prices are also updated **for free** from every chat response |
| `onemin_generate_image` | gpt-image-2, FLUX 2 Pro… saved to disk |
| `onemin_text_to_speech` | OpenAI TTS, ElevenLabs |
| `onemin_transcribe` | Whisper transcription of a local audio/video file |
| `onemin_generate_sound` | ElevenLabs sound effects or music |
| `onemin_generate_video` | Seedance, Kling, Veo 3, Sora 2, Hailuo, Luma (⚠️ very expensive, see below) |
| `onemin_youtube` | Summarize / transcribe / translate a YouTube video |
| `onemin_list_models`, `onemin_upload`, `onemin_get_result`, `onemin_feature` | Model list, asset upload, async results, raw access to any `/api/features` type |

## Safeguards

- **Cost guard**: every chat/batch/files/compare call is estimated *before* sending and refused above a per-call cap (default 50,000 credits) or a daily cap (default 500,000). Claude must then ask you and retry with `max_credits`. `estimate_only: true` returns the estimate without sending anything.
- **Media guard**: images, speech, sound, music, video and YouTube calls are estimated from your past calls (1min doesn't publish these prices) and capped like chat. **Video and music require `confirm: true`**, given only after your explicit OK.
- **Safe retries**: automatic retry only when 1min did *not* process the request (HTTP 429 / 503, connection refused, DNS). A timeout or a connection cut mid-exchange is **never** retried (it may already have been billed) and is logged with status `UNKNOWN`.
- **Masking** (`redact: true`): IPs, e-mails, MAC addresses, passwords, API keys, tokens, JWTs, private keys, user names (home paths, SSH/PAM/sudo logs, `user=`), syslog host names, internal domains (`.lan`, `.local`, `.home`…) and your own words (`redact_terms`: host names, people…) are replaced by stable salted tags such as `[IP-72d896]` before sending, then restored locally in the answer. Ideal for logs and configs. Refused for PDF and images (sent as-is, they can't be masked).
- **Long content**: above 150,000 characters (`chunk_chars`), text is split, each part processed in parallel, then a final synthesis is produced. Files up to 5 M characters.
- **Backups**: any file about to be overwritten is first copied to `backups/<date>/`.
- **Usage log**: every call is written as `PENDING` *before* sending (local id + request hash, never the text), then closed with the real billed cost or `UNKNOWN`. `onemin_usage` reports interrupted attempts and **reconciles** the log with the 1min monthly counter, showing credits billed but missing from the log (web app use, lost responses).

## Installation

1. Python 3.9+ (Windows, macOS, Linux).
2. Put your 1min API key in the `ONEMIN_API_KEY` environment variable (Windows: *Edit environment variables for your account*). Never paste it in a file of this repo.
3. Optional: copy `onemin_config.example.json` to `onemin_config.json` to change the caps or add permanent `redact_terms`.

**Claude Code** — add to `~/.claude.json`:

```json
"mcpServers": {
  "onemin": {
    "type": "stdio",
    "command": "python",
    "args": ["/path/to/onemin_mcp.py"]
  }
}
```

**Claude Desktop (Chat tab)** — same block in `claude_desktop_config.json` (Windows: `%APPDATA%\Claude\`), optionally with `"env": {"ONEMIN_OUTPUT_DIR": "C:/somewhere"}` for generated files.

**Recommended: approve every call.** In `~/.claude/settings.json`:

```json
"permissions": { "ask": ["mcp__onemin"] }
```

Claude will then ask for your approval before anything is sent to 1min.

Fully restart Claude afterwards. Quick check without Claude: `python onemin_test.py models`.

## Things we learned the hard way

- **Real billing is exactly 3× the `creditMetadata` prices** returned by the API, on every model, web app and API alike (Haiku 5.5: 149 in + 4 out tokens → 18.6 by the grid, 56 billed). The server applies `price_multiplier: 3.0`.
- ⚠️ **Video is extremely expensive**: a 5-second 720p clip with Seedance 2.0 Fast cost **1,829,520 credits** (almost a 2 M monthly refill), while the web app shows 1,360,800 for the exact same settings: the API billed **34% more** (reported to 1min). Audio on/off doesn't change the app price.
- 1min adds **~140 hidden prompt tokens to every call**: group many tiny tasks into one call.
- Reasoning models (gpt-5*, gpt-6*, o3, magistral) bill invisible reasoning tokens: gpt-5-nano used ~620 output tokens for one sentence.
- **Claude models only work on the native API** (`/api/chat-with-ai`) with Bedrock-style IDs: `us.anthropic.claude-haiku-5-5`, `-sonnet-5-5`, `-opus-5-5`, `-fable-5-2`… They are not on the OpenAI-compatible `/openai/v1` endpoint.
- Cloudflare blocks the default Python `urllib` User-Agent (HTTP 403, error 1010): send a custom one.
- PDF/DOCX as chat attachments: upload to `/api/assets`, then pass `fileContent.uuid` (not the asset key) in `attachments.files`.
- `gpt-image-2` needs an explicit `size`; `gpt-image-1` is not supported.
- A team member with a monthly credit limit of 0 gets `MEMBER_CREDIT_LIMIT_REACHED` on every call.

See [PRICES.md](PRICES.md) for the per-model price table (recorded 2026-12-06).

## Tests

```
python -m unittest discover -s tests -v
```

Offline only: no network call, no credit spent. They run on every push (Linux and Windows, Python 3.9 to 3.13). See [CHANGELOG.md](CHANGELOG.md) for the version history.

## License

[MIT](LICENSE)
