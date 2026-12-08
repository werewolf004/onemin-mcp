"""Test de connexion à l'API 1min.ai (stdlib uniquement).

La clé est lue dans la variable d'environnement ONEMIN_API_KEY.
Usage :
    python onemin_test.py models            # liste les modèles (endpoint compatible OpenAI)
    python onemin_test.py chat "Bonjour"    # chat natif (gpt-4o-mini par défaut)
    python onemin_test.py chat "Bonjour" --model gpt-5-mini
    python onemin_test.py oai "Bonjour" --model gpt-4.1-mini   # chat via /openai/v1
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "https://api.1min.ai"


def key() -> str:
    k = os.environ.get("ONEMIN_API_KEY")
    if not k:
        sys.exit("ONEMIN_API_KEY n'est pas défini.")
    return k


def request(method: str, path: str, headers: dict, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"User-Agent": "onemin-client/0.1", **headers})
    try:
        with urllib.request.urlopen(req, timeout=150) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code} : {e.read().decode(errors='replace')}")


def native_headers() -> dict:
    return {"API-KEY": key(), "Content-Type": "application/json"}


def oai_headers() -> dict:
    return {"Authorization": f"Bearer {key()}", "Content-Type": "application/json"}


def cmd_models() -> None:
    res = request("GET", "/openai/v1/models", oai_headers())
    ids = sorted(m.get("id", "?") for m in res.get("data", []))
    print(f"{len(ids)} modèles :")
    for i in ids:
        print("  ", i)


def cmd_chat(prompt: str, model: str) -> None:
    body = {
        "type": "UNIFY_CHAT_WITH_AI",
        "model": model,
        "promptObject": {"prompt": prompt},
    }
    res = request("POST", "/api/chat-with-ai", native_headers(), body)
    rec = res.get("aiRecord", {})
    out = rec.get("aiRecordDetail", {}).get("resultObject", [])
    print(f"[{rec.get('model')} / {rec.get('status')}]")
    print("\n".join(out) if isinstance(out, list) else out)


def cmd_oai(prompt: str, model: str) -> None:
    body = {"model": model, "messages": [{"role": "user", "content": prompt}]}
    res = request("POST", "/openai/v1/chat/completions", oai_headers(), body)
    print(res["choices"][0]["message"]["content"])
    print("\nusage :", res.get("usage"))


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    model = "gpt-4o-mini"
    if "--model" in args:
        i = args.index("--model")
        model = args[i + 1]
        del args[i : i + 2]
    cmd = args[0]
    if cmd == "models":
        cmd_models()
    elif cmd == "chat" and len(args) > 1:
        cmd_chat(args[1], model)
    elif cmd == "oai" and len(args) > 1:
        cmd_oai(args[1], model)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
