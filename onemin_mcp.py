"""Serveur MCP (stdio) pour l'API 1min.ai — Python stdlib uniquement.

Clé API : variable d'environnement ONEMIN_API_KEY.
Outils exposés :
  onemin_list_models    liste les modèles de l'endpoint compatible OpenAI
  onemin_chat           une requête de chat (API native : tous les modèles de l'appli)
  onemin_batch          plusieurs prompts en parallèle (traitements en masse)
  onemin_process_files  applique une consigne à des fichiers locaux, résultats écrits sur disque
  onemin_generate_image génère des images et les enregistre sur disque
  onemin_youtube        résumé / transcription / traduction d'une vidéo YouTube
  onemin_text_to_speech synthèse vocale (OpenAI TTS, ElevenLabs)
  onemin_transcribe     transcription d'un fichier audio local (Whisper)
  onemin_generate_sound effet sonore (ElevenLabs) ou musique (ElevenLabs Music)
  onemin_generate_video vidéo à partir d'un texte ou d'une image (Kling, Veo, Sora, Seedance, Hailuo, Luma…)
  onemin_upload         envoie un fichier local à 1min et renvoie sa clé
  onemin_get_result     état / résultat d'une tâche asynchrone
  onemin_feature        appel brut de n'importe quelle fonction de /api/features
  onemin_compare        même question à plusieurs modèles, réponses côte à côte
  onemin_usage          consommation de crédits (journal local + compteur 1min)
"""
from __future__ import annotations

import http.client
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://api.1min.ai"
SERVER_INFO = {"name": "onemin", "version": "0.9.1"}
DEFAULT_CHAT_MODEL = "us.anthropic.claude-haiku-5-5"
DEFAULT_IMAGE_MODEL = "gpt-image-2"

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.environ.get("ONEMIN_LOG") or os.path.join(HERE, "onemin_usage.jsonl")
BACKUP_DIR = os.environ.get("ONEMIN_BACKUP_DIR") or os.path.join(HERE, "backups")
DOC_EXTS = {".pdf", ".doc"}                              # envoyés en pièce jointe à 1min
OFFICE_EXTS = {".docx", ".docm", ".xlsx", ".xlsm", ".pptx"}  # convertis en texte localement
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}  # envoyés au modèle (vision)
CURRENT_TOOL = "?"

import threading  # noqa: E402

_LOG_LOCK = threading.Lock()
CONFIG_PATH = os.environ.get("ONEMIN_CONFIG") or os.path.join(HERE, "onemin_config.json")
PRICES_PATH = os.path.join(HERE, "onemin_prices.json")
DEFAULT_CONFIG = {
    "max_call_credits": 50_000,      # refus si l'estimation d'un appel d'outil dépasse ce montant
    "max_day_credits": 500_000,      # refus si le journal du jour + l'estimation dépasse ce montant
    "price_multiplier": 3.0,         # facturation réelle constatée = 3 x la grille 1min
    "redact_terms": [],              # mots toujours masqués avec redact=true (noms de machines, de personnes…)
    "chunk_chars": 150_000,          # au-delà, un texte est découpé en parties puis synthétisé
    "max_file_chars": 5_000_000,     # taille maximale d'un fichier lu
}


class ApiError(Exception):
    pass


class ApiTimeout(ApiError):
    """La requête est partie mais aucune réponse n'est revenue : 1min a peut-être traité (et facturé) l'appel."""


def _config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update({k: v for k, v in json.load(f).items() if not k.startswith("_")})
    except (OSError, ValueError):
        pass
    return cfg


_CTX = threading.local()


def _write_log(entry: dict) -> None:
    try:
        with _LOG_LOCK, open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _pending(model: str | None, ftype: str | None, payload) -> str:
    """Note l'appel AVANT l'envoi (statut PENDING) avec un identifiant local et l'empreinte de la requête.
    La ligne de résultat écrite ensuite par _log porte le même identifiant : une tentative n'est jamais perdue,
    même si le serveur s'arrête pendant l'appel."""
    import hashlib
    import uuid as _uuid
    cid = _uuid.uuid4().hex[:12]
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    _write_log({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "tool": CURRENT_TOOL, "model": model, "type": ftype,
                "status": "PENDING", "cid": cid, "req": hashlib.sha256(raw.encode()).hexdigest()[:12]})
    _CTX.cid = cid
    return cid


def _log(rec: dict | None, model: str | None = None, ftype: str | None = None, error: str | None = None,
         status: str | None = None) -> None:
    """Ajoute la ligne de résultat d'un appel au journal (rattachée à sa ligne PENDING par cid)."""
    rec = rec or {}
    md = rec.get("metadata") or {}
    tu = rec.get("teamUser") or {}
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tool": CURRENT_TOOL,
        "model": rec.get("model") or model,
        "type": rec.get("type") or ftype,
        "status": status or rec.get("status") or ("ERROR" if error else None),
        "credit": md.get("credit"),
        "in_tokens": md.get("inputToken"),
        "out_tokens": md.get("outputToken"),
        "used_month": tu.get("usedCredit"),
        "limit_month": tu.get("creditLimit"),
    }
    if error:
        entry["error"] = error[:200]
    cid = getattr(_CTX, "cid", None)
    if cid:
        entry["cid"] = cid
        _CTX.cid = None
    _write_log(entry)


# ---------------------------------------------------------------- HTTP

def _key() -> str:
    k = os.environ.get("ONEMIN_API_KEY")
    if not k and sys.platform == "win32":
        # L'app peut avoir été lancée avant la création de la variable : on la relit dans le registre.
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as h:
                k = winreg.QueryValueEx(h, "ONEMIN_API_KEY")[0]
        except OSError:
            k = None
    if not k:
        raise ApiError("ONEMIN_API_KEY n'est pas défini dans l'environnement du serveur MCP.")
    return k


RETRY_DELAYS = (2, 6, 15)          # secondes entre les tentatives
RETRY_HTTP = {429, 503}            # erreurs renvoyées AVANT traitement : rien n'est facturé, on peut relancer


def _http(method: str, path: str, headers: dict, body: dict | None = None, timeout: int = 180,
          raw: bytes | None = None) -> dict:
    """Requête HTTP avec relance automatique uniquement quand l'appel n'a pas pu être traité (donc pas facturé) :
    HTTP 429 / 503, ou échec de connexion avant l'envoi. Un délai dépassé ou une coupure pendant l'échange lève
    ApiTimeout sans relance (sauf en GET, sans effet de bord), pour ne jamais payer deux fois."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    safe_method = method == "GET"
    for attempt in range(len(RETRY_DELAYS) + 1):
        req = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"User-Agent": "onemin-client/0.1", **headers})
        wait = RETRY_DELAYS[attempt] if attempt < len(RETRY_DELAYS) else None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:2000]
            retryable = e.code in RETRY_HTTP or (safe_method and e.code >= 500)
            if retryable and wait is not None:
                ra = e.headers.get("Retry-After") if e.headers else None
                time.sleep(min(int(ra), 60) if ra and ra.isdigit() else wait)
                continue
            raise ApiError(f"HTTP {e.code} sur {path} : {detail}") from None
        except urllib.error.URLError as e:
            reason = e.reason
            # DNS / connexion refusée : la requête n'est jamais partie.
            before_send = isinstance(reason, (socket.gaierror, ConnectionRefusedError))
            if isinstance(reason, (TimeoutError, socket.timeout)):
                if safe_method and wait is not None:
                    time.sleep(wait)
                    continue
                raise ApiTimeout(f"Pas de réponse de {BASE}{path} après {timeout} s : l'appel a peut-être été "
                                 f"traité et facturé par 1min. Ne pas relancer à l'aveugle.") from None
            if (before_send or safe_method) and wait is not None:
                time.sleep(wait)
                continue
            if before_send:
                raise ApiError(f"Connexion impossible à {BASE} : {reason}") from None
            raise ApiTimeout(f"Connexion coupée pendant l'échange avec {BASE}{path} ({reason}) : l'appel a peut-être "
                             f"été traité et facturé par 1min.") from None
        except (TimeoutError, socket.timeout, ConnectionResetError, http.client.HTTPException) as e:
            if safe_method and wait is not None:
                time.sleep(wait)
                continue
            raise ApiTimeout(f"Réponse perdue pendant l'échange avec {BASE}{path} ({type(e).__name__}) : l'appel a "
                             f"peut-être été traité et facturé par 1min.") from None
    raise ApiError(f"Échec après {len(RETRY_DELAYS) + 1} tentatives sur {path}.")



def _native(path: str, body: dict, timeout: int = 180) -> dict:
    return _http("POST", path, {"API-KEY": _key(), "Content-Type": "application/json"}, body, timeout)


def _oai_get(path: str) -> dict:
    return _http("GET", path, {"Authorization": f"Bearer {_key()}"})


# ---------------------------------------------------------------- outils

def list_models(args: dict) -> str:
    res = _oai_get("/openai/v1/models")
    ids = sorted(m.get("id", "?") for m in res.get("data", []))
    return (
        f"{len(ids)} modèles sur l'endpoint compatible OpenAI :\n" + "\n".join(ids) +
        "\n\nNote : l'API native (onemin_chat) peut accepter d'autres modèles de l'appli 1min."
    )


def _new_conversation(model: str, title: str) -> str:
    res = _native("/api/conversations", {"type": "UNIFY_CHAT_WITH_AI", "title": title[:100] or "Claude", "model": model})
    uuid = (res.get("conversation") or {}).get("uuid")
    if not uuid:
        raise ApiError(f"Création de conversation impossible : {json.dumps(res)[:800]}")
    return uuid


def _chat_once(prompt: str, model: str, web_search: bool, system: str | None,
               conversation_id: str | None = None, history_limit: int = 10,
               attachments: list[str] | None = None, images: list[str] | None = None) -> str:
    return _chat_call(prompt, model, web_search, system, conversation_id, history_limit, attachments, images)[0]


def _chat_call(prompt: str, model: str, web_search: bool, system: str | None,
               conversation_id: str | None = None, history_limit: int = 10,
               attachments: list[str] | None = None, images: list[str] | None = None) -> tuple[str, dict]:
    full = f"{system.strip()}\n\n{prompt}" if system else prompt
    settings: dict = {}
    if web_search:
        settings["webSearchSettings"] = {"webSearch": True, "numOfSite": 3, "maxWord": 1000}
    po: dict = {"prompt": full}
    if conversation_id:
        po["conversationId"] = conversation_id
        settings["historySettings"] = {"isMixed": False, "historyMessageLimit": history_limit}
    if settings:
        po["settings"] = settings
    if attachments or images:
        po["attachments"] = {}
        if attachments:
            po["attachments"]["files"] = attachments
        if images:
            po["attachments"]["images"] = images
    _pending(model, "UNIFY_CHAT_WITH_AI", po)
    try:
        res = _native("/api/chat-with-ai", {"type": "UNIFY_CHAT_WITH_AI", "model": model, "promptObject": po})
    except ApiTimeout as e:
        _log(None, model, "UNIFY_CHAT_WITH_AI", str(e), status="UNKNOWN")
        raise
    except ApiError as e:
        _log(None, model, "UNIFY_CHAT_WITH_AI", str(e))
        raise
    rec = res.get("aiRecord")
    if not rec:
        _log(None, model, "UNIFY_CHAT_WITH_AI", "réponse inattendue")
        raise ApiError(f"Réponse inattendue : {json.dumps(res)[:1500]}")
    _log(rec)
    _learn_price(model, rec)
    out = rec.get("aiRecordDetail", {}).get("resultObject", [])
    text = "\n".join(str(x) for x in out) if isinstance(out, list) else str(out)
    if rec.get("status") not in (None, "SUCCESS"):
        raise ApiError(f"Statut {rec.get('status')} : {text[:1500]}")
    return text, rec


def _max_chars() -> int:
    return int(_config()["max_file_chars"])


def _office_text(path: str) -> str:
    """Texte d'un Word (.docx), Excel (.xlsx) ou PowerPoint (.pptx), extrait localement (stdlib)."""
    import xml.etree.ElementTree as ET
    import zipfile
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    PR = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
    ext = os.path.splitext(path)[1].lower()
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise ApiError(f"Fichier Office illisible ({e}) : {path}") from None

    def xml(name: str):
        info = z.getinfo(name)
        if info.file_size > 300_000_000:
            raise ApiError(f"Partie {name} trop volumineuse : {path}")
        return ET.fromstring(z.read(name))

    def natural(name: str) -> int:
        m = re.search(r"(\d+)\.xml$", name)
        return int(m.group(1)) if m else 0

    try:
        with z:
            if ext in (".docx", ".docm"):
                root = xml("word/document.xml")
                lines = []
                for para in root.iter(W + "p"):
                    parts = []
                    for el in para.iter():
                        if el.tag == W + "t" and el.text:
                            parts.append(el.text)
                        elif el.tag == W + "tab":
                            parts.append("\t")
                        elif el.tag in (W + "br", W + "cr"):
                            parts.append("\n")
                    lines.append("".join(parts))
                return "\n".join(lines).strip()

            if ext in (".xlsx", ".xlsm"):
                shared = []
                if "xl/sharedStrings.xml" in z.namelist():
                    shared = ["".join(t.text or "" for t in si.iter(S + "t")) for si in xml("xl/sharedStrings.xml").iter(S + "si")]
                rels = {r.get("Id"): r.get("Target") for r in xml("xl/_rels/workbook.xml.rels").iter(PR)}
                out = []
                for sh in xml("xl/workbook.xml").iter(S + "sheet"):
                    target = rels.get(sh.get(RID), "")
                    target = target.lstrip("/")
                    target = target if target.startswith("xl/") else "xl/" + target
                    if target not in z.namelist():
                        continue
                    out.append(f"### Feuille : {sh.get('name')}")
                    for row in xml(target).iter(S + "row"):
                        cells: dict[int, str] = {}
                        for c in row.iter(S + "c"):
                            ref = re.match(r"([A-Z]+)", c.get("r") or "")
                            col = 0
                            for ch in (ref.group(1) if ref else ""):
                                col = col * 26 + ord(ch) - 64
                            col = col or (max(cells) + 1 if cells else 1)
                            t, v = c.get("t"), c.find(S + "v")
                            if t == "s" and v is not None and v.text is not None:
                                val = shared[int(v.text)] if int(v.text) < len(shared) else ""
                            elif t == "inlineStr":
                                val = "".join(x.text or "" for x in c.iter(S + "t"))
                            else:
                                val = v.text if v is not None and v.text is not None else ""
                            cells[col] = val.replace("\t", " ").replace("\n", " ")
                        if any(cells.values()):
                            out.append("\t".join(cells.get(i, "") for i in range(1, max(cells) + 1)))
                return "\n".join(out).strip()

            if ext == ".pptx":
                out = []
                slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=natural)
                for n in slides:
                    out.append(f"### Diapositive {natural(n)}")
                    for para in xml(n).iter(A + "p"):
                        line = "".join(t.text or "" for t in para.iter(A + "t")).strip()
                        if line:
                            out.append(line)
                    notes = f"ppt/notesSlides/notesSlide{natural(n)}.xml"
                    if notes in z.namelist():
                        txt = [("".join(t.text or "" for t in para.iter(A + "t"))).strip() for para in xml(notes).iter(A + "p")]
                        txt = [t for t in txt if t and not t.isdigit()]
                        if txt:
                            out.append("Notes : " + " ".join(txt))
                return "\n".join(out).strip()
    except KeyError as e:
        raise ApiError(f"Structure Office inattendue ({e}) : {path}") from None
    except ET.ParseError as e:
        raise ApiError(f"XML Office invalide ({e}) : {path}") from None
    raise ApiError(f"Format non pris en charge : {path}")


def _read_text(path: str, max_chars: int | None = None) -> str:
    max_chars = max_chars or _max_chars()
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise ApiError(f"Fichier introuvable : {path}")
    if os.path.splitext(path)[1].lower() in OFFICE_EXTS:
        text = _office_text(path)
        if len(text) > max_chars:
            raise ApiError(f"Fichier trop long ({len(text)} caractères, limite {max_chars}) : {path}")
        return text
    with open(path, "rb") as f:
        raw = f.read()
    if b"\x00" in raw[:4096]:
        raise ApiError(f"Fichier binaire non pris en charge (texte uniquement) : {path}")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if len(text) > max_chars:
        raise ApiError(f"Fichier trop long ({len(text)} caractères, limite {max_chars}) : {path}")
    return text


def _expand_files(specs: list) -> list[str]:
    """Accepte des chemins, des dossiers (fichiers directs) et des motifs glob (** autorisé)."""
    import glob
    out: list[str] = []
    for spec in specs:
        spec = os.path.expanduser(str(spec))
        if os.path.isdir(spec):
            found = [os.path.join(spec, n) for n in sorted(os.listdir(spec)) if os.path.isfile(os.path.join(spec, n))]
        elif any(c in spec for c in "*?["):
            found = sorted(f for f in glob.glob(spec, recursive=True) if os.path.isfile(f))
        else:
            found = [spec]
        for f in found:
            f = os.path.abspath(f)
            if f not in out:
                out.append(f)
    return out


_BACKUP_LOCK = threading.Lock()
LAST_BACKUPS: list[str] = []


def _backup(path: str) -> str | None:
    """Copie un fichier existant dans BACKUP_DIR avant qu'il soit écrasé. Renvoie le chemin de la copie."""
    if not os.path.isfile(path):
        return None
    import shutil
    with _BACKUP_LOCK:
        day_dir = os.path.join(BACKUP_DIR, time.strftime("%Y-%m-%d"))
        os.makedirs(day_dir, exist_ok=True)
        base = time.strftime("%H%M%S") + "_" + os.path.basename(path)
        dest = os.path.join(day_dir, base)
        n = 1
        while os.path.exists(dest):
            n += 1
            dest = os.path.join(day_dir, f"{time.strftime('%H%M%S')}_{n}_{os.path.basename(path)}")
        shutil.copy2(path, dest)
        with open(os.path.join(day_dir, "index.txt"), "a", encoding="utf-8") as f:
            f.write(f"{os.path.basename(dest)}\t<-\t{path}\n")
        LAST_BACKUPS.append(dest)
        return dest


def _write_text(path: str, text: str) -> str:
    path = os.path.abspath(os.path.expanduser(path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _backup(path)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _is_doc(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in DOC_EXTS


def _upload_doc(path: str) -> str:
    """Envoie un PDF / DOCX à 1min et renvoie l'identifiant à mettre dans attachments.files."""
    res = _upload_full(path)
    fid = (res.get("fileContent") or {}).get("uuid")
    if not fid:
        raise ApiError(f"Le document n'a pas été accepté comme pièce jointe : {path}")
    return fid


def _is_image(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IMAGE_EXTS


def _upload_image(path: str) -> str:
    if os.path.getsize(path) > 20_000_000:
        raise ApiError(f"Image trop lourde (20 Mo max) : {path}")
    return _upload(path)["key"]


def _prepare_files(files: list[str]) -> tuple[str, list[str], list[str]]:
    """Texte à ajouter au prompt (fichiers texte et Office), identifiants de pièces jointes (PDF, .doc)
    et clés d'images (vision)."""
    extra, attach, images = "", [], []
    for f in files:
        if _is_doc(f):
            attach.append(_upload_doc(f))
            extra += f"\n\n(Document joint : {os.path.basename(f)})"
        elif _is_image(f):
            images.append(_upload_image(f))
            extra += f"\n\n(Image jointe : {os.path.basename(f)})"
        else:
            extra += f"\n\n===== Fichier : {os.path.basename(f)} =====\n{_read_text(f)}"
    return extra, attach, images


# ---------------------------------------------------------------- découpage des textes longs

def _chunk_size(args: dict) -> int:
    return max(5_000, int(args.get("chunk_chars") or _config()["chunk_chars"]))


def _split(text: str, size: int) -> list[str]:
    """Découpe en morceaux d'au plus size caractères, de préférence sur des fins de ligne."""
    parts, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = text.rfind("\n", start + size // 2, end)
            end = cut + 1 if cut > 0 else end
        parts.append(text[start:end])
        start = end
    return parts


def _calls_for(chars: int, size: int) -> int:
    """Nombre d'appels prévus pour un texte : 1, ou n parties + synthèse(s)."""
    if chars <= size:
        return 1
    n = -(-chars // size)
    return n + 1 + n // 10


def _ask(instruction: str, body: str, model: str, system: str | None, red: "Redactor | None",
         size: int, attach: list[str] | None = None, images: list[str] | None = None,
         web: bool = False, conv: str | None = None, hist: int = 10) -> tuple[str, int, int]:
    """Envoie instruction + body. Si body dépasse size : traite chaque partie, puis fait la synthèse.
    Masque avant l'envoi et démasque la réponse si red est fourni. Renvoie (texte, crédits, appels)."""
    if red:
        instruction, body, system = red.mask(instruction), red.mask(body), red.mask(system)
    credits = calls = 0

    def call(prompt: str, final: bool) -> str:
        nonlocal credits, calls
        text, rec = _chat_call(prompt, model, web and final, system, conv if final else None, hist,
                               attach if final else None, images if final else None)
        credits += (rec.get("metadata") or {}).get("credit") or 0
        calls += 1
        return text

    if len(body) <= size:
        text = call(instruction + body, True)
    else:
        chunks = _split(body, size)
        n = len(chunks)

        def part(i_c: tuple[int, str]) -> str:
            i, c = i_c
            return call(f"{instruction}\n\n(Partie {i}/{n} d'un contenu trop long pour un seul envoi : traite "
                        f"seulement cette partie ; une synthèse de toutes les parties sera faite ensuite.)\n{c}", False)

        with ThreadPoolExecutor(max_workers=4) as ex:
            partials = list(ex.map(part, enumerate(chunks, 1)))
        # synthèse, éventuellement en plusieurs étages si les résultats partiels sont eux-mêmes trop longs
        while True:
            joined = "\n\n".join(f"===== Résultat de la partie {i} =====\n{t}" for i, t in enumerate(partials, 1))
            if len(joined) <= size or len(partials) == 1:
                break
            groups, cur = [], []
            for t in partials:
                if cur and sum(len(x) for x in cur) + len(t) > size:
                    groups.append(cur)
                    cur = []
                cur.append(t)
            groups.append(cur)
            partials = [call(f"Fusionne ces résultats partiels en un seul, sans perdre d'information utile :\n\n"
                             + "\n\n".join(g), False) for g in groups]
        text = call(f"Consigne d'origine : {instruction}\n\nLe contenu était trop long et a été traité en {n} parties. "
                    f"Voici les résultats partiels. Produis la réponse finale unique et cohérente, comme si tu avais "
                    f"traité le contenu entier, sans répétitions et sans mentionner le découpage.\n\n{joined}", True)
    if red:
        text = red.unmask(text)
    return text, credits, calls


# ---------------------------------------------------------------- budget

REASONING_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4", "magistral")
UNKNOWN_PRICE = {"in": 2.0, "out": 10.0}


def _prices() -> dict:
    try:
        with open(PRICES_PATH, encoding="utf-8") as f:
            return json.load(f).get("models", {})
    except (OSError, ValueError):
        return {}


IMAGE_TOKENS = 1600  # estimation prudente du coût d'une image en tokens d'entrée


_PRICE_LOCK = threading.Lock()


def _learn_price(model: str, rec: dict) -> None:
    """Met à jour gratuitement la grille à partir de la réponse (modelDetail.creditMetadata)."""
    md = rec.get("modelDetail") or {}
    cm = md.get("creditMetadata") or {}
    if cm.get("INPUT") is None or cm.get("OUTPUT") is None:
        return
    new = {"in": cm["INPUT"], "out": cm["OUTPUT"]}
    try:
        with _PRICE_LOCK:
            try:
                with open(PRICES_PATH, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {"models": {}}
            models = data.setdefault("models", {})
            old = models.get(model) or {}
            entry = {**old, **new, "name": md.get("name") or old.get("name"),
                     "ctx": cm.get("CONTEXT") or old.get("ctx"), "maxout": cm.get("MAX_OUTPUT_TOKEN") or old.get("maxout"),
                     "checked": time.strftime("%Y-%m-%d")}
            changed = (old.get("in"), old.get("out")) != (new["in"], new["out"])
            if not changed and old.get("checked") == entry["checked"]:
                return
            models[model] = {k: v for k, v in entry.items() if v is not None}
            if changed:
                data.setdefault("changes", []).append({"date": time.strftime("%Y-%m-%d"), "model": model,
                                                       "old": [old.get("in"), old.get("out")] if old else None,
                                                       "new": [new["in"], new["out"]]})
            tmp = PRICES_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, PRICES_PATH)
    except OSError:
        pass


GUIDE_TIERS = [
    ("MASSE / tâches simples (classer, renommer, extraire, traduire court)",
     [("us.anthropic.claude-haiku-5-5", "défaut"), ("qwen3.8-flash", ""), ("qwen3.7-flash", "le moins cher")]),
    ("COURANT (résumés, rédaction, code simple)", [("deepseek-flash", ""), ("gpt-5-mini", ""), ("mistral-large-4", "")]),
    ("SÉRIEUX (analyse, relecture de code, longs textes)",
     [("deepseek-v4-pro", ""), ("moonshotai/kimi-k2.7-code", "code"), ("qwen4-max", ""), ("gpt-6.1-terra", "")]),
    ("HAUT DE GAMME", [("us.anthropic.claude-sonnet-5-5", ""), ("gpt-6.2-sol", ""), ("moonshotai/kimi-k3.1-pro", "")]),
    ("PREMIUM, seulement si l'utilisateur le demande ou si c'est vraiment difficile",
     [("us.anthropic.claude-opus-5-5", ""), ("gpt-5.5", ""), ("us.anthropic.claude-fable-5-2", "")]),
]


def _model_guide() -> str:
    """Guide de choix lu par Claude, construit à partir de la grille de prix (réels = grille x multiplicateur)."""
    prices, mult = _prices(), float(_config()["price_multiplier"])

    def fmt(m: str, note: str) -> str:
        p = prices.get(m)
        cost = f"{p['out'] * mult:.2f}".rstrip("0").rstrip(".").replace(".", ",") if p else "?"
        return f"{m} ({cost}{', ' + note if note else ''})"

    tiers = [f"{label} : " + ", ".join(fmt(m, n) for m, n in models) + "." for label, models in GUIDE_TIERS]
    return ("Choix du modèle (crédits réellement facturés par token de sortie) — " + tiers[0] +
            " Attention : les modèles qui raisonnent (gpt-5*, gpt-6*, o3, magistral) facturent aussi leurs tokens de "
            "réflexion invisibles (gpt-5-nano : ~600 tokens pour une phrase). 1min ajoute ~140 tokens cachés à chaque "
            "appel : regrouper les petites tâches dans un seul appel. " + " ".join(tiers[1:]) +
            " Prendre le moins cher qui suffit ; dire à l'utilisateur quel modèle est utilisé. "
            "Liste complète : onemin_list_models.")


def _file_chars(path: str) -> int:
    """Taille approximative en caractères (une image compte pour IMAGE_TOKENS tokens)."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return 0
    if _is_image(path):
        return int(IMAGE_TOKENS * 3.5)
    if os.path.splitext(path)[1].lower() in OFFICE_EXTS:
        try:
            return len(_office_text(path))
        except ApiError:
            return 0
    return min(size // 2 if _is_doc(path) else size, _max_chars())


def _estimate(model: str, chars_in: int, calls: int = 1, extra_in_tokens: int = 0,
              out_tokens: int | None = None) -> tuple[int, bool]:
    """Estimation prudente du coût en crédits. Renvoie (crédits, prix_connu)."""
    p = _prices().get(model)
    known = p is not None
    p = p or UNKNOWN_PRICE
    if out_tokens is None:
        out_tokens = 3000 if model.startswith(REASONING_PREFIXES) else 1500
    in_tokens = chars_in / 3.5 + extra_in_tokens * calls
    credits = (in_tokens * p["in"] + calls * out_tokens * p["out"]) * float(_config()["price_multiplier"])
    return int(credits), known


def _today_credits() -> int:
    today, total = time.strftime("%Y-%m-%d"), 0
    if os.path.isfile(LOG_PATH):
        with open(LOG_PATH, encoding="utf-8") as f:
            for line in f:
                if line.startswith('{"ts": "' + today):
                    try:
                        total += json.loads(line).get("credit") or 0
                    except ValueError:
                        pass
    return total


def _fmt(n: int) -> str:
    return f"{int(n):,}".replace(",", " ")


def _budget(args: dict, est: int, known: bool, label: str) -> str | None:
    """Vérifie les plafonds. Renvoie un texte si l'appel ne doit pas partir (estimation seule ou refus)."""
    cfg = _config()
    note = "" if known else " (prix du modèle inconnu : estimation au tarif par défaut)"
    if args.get("estimate_only"):
        return (f"Estimation pour {label} : environ {_fmt(est)} crédits{note}. Rien n'a été envoyé. "
                f"Dépensé aujourd'hui via ce serveur : {_fmt(_today_credits())} crédits.")
    override = args.get("max_credits")
    if override is not None:
        if est > int(override):
            raise ApiError(f"Estimation {_fmt(est)} crédits > max_credits={_fmt(int(override))}. Rien n'a été envoyé.")
        return None  # plafond fixé explicitement pour cet appel : il remplace les plafonds par défaut
    if est > int(cfg["max_call_credits"]):
        raise ApiError(
            f"Garde-fou : {label} est estimé à {_fmt(est)} crédits{note}, au-delà du plafond par appel "
            f"({_fmt(int(cfg['max_call_credits']))}). Rien n'a été envoyé. Demander l'accord de l'utilisateur puis relancer "
            f"avec max_credits=<montant accepté>.")
    day = _today_credits()
    if day + est > int(cfg["max_day_credits"]):
        raise ApiError(
            f"Garde-fou : {_fmt(day)} crédits déjà dépensés aujourd'hui + {_fmt(est)} estimés dépasseraient le plafond "
            f"journalier ({_fmt(int(cfg['max_day_credits']))}). Rien n'a été envoyé. Demander l'accord de l'utilisateur "
            f"puis relancer avec max_credits=<montant accepté>.")
    return None


# ---------------------------------------------------------------- garde-fou des médias

CONFIRM_TYPES = {"TEXT_TO_VIDEO", "IMAGE_TO_VIDEO", "MUSIC_GENERATOR"}  # toujours confirmées par l'utilisateur


def _media_estimate(ftype: str, model: str) -> int | None:
    """Coût par appel appris du journal : le plus élevé des 20 derniers appels réussis (prudent)."""
    seen: list[int] = []
    if os.path.isfile(LOG_PATH):
        with open(LOG_PATH, encoding="utf-8") as f:
            for line in f:
                if f'"type": "{ftype}"' not in line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("model") == model and r.get("status") == "SUCCESS" and r.get("credit"):
                    seen.append(int(r["credit"]))
    return max(seen[-20:]) if seen else None


def _media_guard(args: dict, ftype: str, model: str, label: str, units: int = 1) -> str | None:
    """Estimation, plafonds et confirmation pour les fonctions médias (prix non publiés par 1min)."""
    unit = _media_estimate(ftype, model)
    est = unit * max(1, units) if unit is not None else None
    cost = f"environ {_fmt(est)} crédits (d'après les appels précédents)" if est is not None else \
        "coût inconnu (jamais utilisé via ce serveur)"
    if args.get("estimate_only"):
        return f"Estimation pour {label} : {cost}. Rien n'a été envoyé."
    if ftype in CONFIRM_TYPES and not args.get("confirm"):
        raise ApiError(f"Confirmation requise pour {label} : {cost}. Rien n'a été envoyé. Présenter à l'utilisateur "
                       f"le modèle, la durée, la résolution et ce coût, puis relancer avec confirm=true s'il accepte.")
    if est is not None:
        return _budget({k: v for k, v in args.items() if k != "estimate_only"}, est, True, label)
    if ftype in CONFIRM_TYPES and not args.get("accept_unknown_cost"):
        # Leçon du premier test : une vidéo Seedance de 5 s a coûté 1 829 520 crédits. 1min ne permet pas de
        # plafonner un appel ; sans coût connu, on exige donc un montant maximal accepté par l'utilisateur.
        raise ApiError(f"Coût inconnu pour {label} : rien n'a été envoyé. Une vidéo peut coûter plus d'un million de "
                       f"crédits et le serveur ne peut pas la plafonner. Vérifier le prix affiché dans l'appli 1min, le présenter "
                       f"à l'utilisateur, puis relancer avec confirm=true et accept_unknown_cost=true s'il accepte.")
    if args.get("max_credits") is None and _today_credits() >= int(_config()["max_day_credits"]):
        raise ApiError(f"Garde-fou : plafond journalier ({_fmt(_config()['max_day_credits'])} crédits) déjà atteint. "
                       f"Rien n'a été envoyé. Relancer avec max_credits après accord de l'utilisateur.")
    return None


# ---------------------------------------------------------------- masquage des données sensibles

_IP4 = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
REDACT_PATTERNS = [
    ("KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----"), 0),
    ("JWT", re.compile(r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}"), 0),
    ("SECRET", re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"), 0),
    ("SECRET", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|"
                          r"client[_-]?secret|auth)\b\"?\s*[:=]\s*\"?([^\s\"',;]{4,})"), 1),
    ("SECRET", re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{8,})"), 1),
    ("SECRET", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|"
                          r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,})"), 0),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), 0),
    # utilisateurs : chemins personnels, logs SSH / PAM, champs user=…
    ("USER", re.compile(r"(?i)(?:\b[A-Z]:\\Users\\|/home/|/Users/)([^\\/\s\"'<>|:*?]+)"), 1),
    ("USER", re.compile(r"\bfor (?:invalid user |illegal user |user )?([A-Za-z0-9._-]+) from\b"), 1),
    ("USER", re.compile(r"\b(?:session (?:opened|closed) for user|for user|by user) ([A-Za-z0-9._-]+)"), 1),
    ("USER", re.compile(r"(?i)\b(?:user|username|login|ruser|euser|account|owner)\s*[=:]\s*\"?([A-Za-z0-9._@-]+)"), 1),
    # machines : champ hôte des lignes syslog, noms de domaine internes
    ("HOST", re.compile(r"(?m)^(?:[A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d|\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?"
                        r"(?:Z|[+-]\d\d:?\d\d)?) ([A-Za-z0-9._-]+) "), 1),
    ("HOST", re.compile(r"(?i)\b(?:[a-z0-9-]+\.)+(?:local|lan|home|internal|intra|corp|localdomain|home\.arpa|"
                        r"private|priv|box)\b"), 0),
    ("MAC", re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"), 0),
    ("IP", re.compile(r"(?<![\w:])(?:(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}|"
                      r"(?:[0-9A-Fa-f]{1,4}:){1,7}:(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4}){0,6})?)(?![\w:])"), 0),
    ("IP", re.compile(rf"\b{_IP4}(?:\.{_IP4}){{3}}\b"), 0),
    ("TOKEN", re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b"), 0),
]


TAG_RX = re.compile(r"\[(?:KEY|JWT|SECRET|EMAIL|MAC|IP|TOKEN|NOM|USER|HOST)-[0-9a-f]{6}\]")
# Comptes système laissés en clair : utiles pour comprendre une attaque, sans rien révéler de personnel.
KEEP_USERS = {"root", "admin", "administrator", "nobody", "daemon", "www-data", "sshd", "systemd", "postfix", "mail",
              "invalid", "unknown", "guest", "test", "ubuntu", "pi", "user", "public"}


def _redact_salt() -> str:
    path = os.path.join(HERE, ".redact_salt")
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        import secrets
        salt = secrets.token_hex(16)
        with open(path, "w", encoding="utf-8") as f:
            f.write(salt)
        return salt


class Redactor:
    """Remplace IP, e-mails, MAC, secrets, jetons et mots choisis par des étiquettes stables ([IP-3fa2c1]…).
    La même valeur donne toujours la même étiquette (d'un appel à l'autre), donc le modèle peut corréler sans voir
    la vraie valeur. unmask() remet les vraies valeurs dans la réponse, localement."""

    def __init__(self, terms: list[str] | None = None):
        import hashlib
        self._h = hashlib.sha256
        self.salt = _redact_salt()
        self.tags: dict[str, str] = {}
        self.counts: dict[str, int] = {}
        words = sorted({t.strip() for t in (terms or []) if t and t.strip()}, key=len, reverse=True)
        self.terms = re.compile(r"(?i)(?<!\w)(?:" + "|".join(re.escape(w) for w in words) + r")(?!\w)") if words else None
        self._lock = threading.Lock()

    def _tag(self, kind: str, value: str) -> str:
        if TAG_RX.fullmatch(value) or (kind == "USER" and value.lower() in KEEP_USERS):
            return value  # déjà masqué, ou compte système sans intérêt à cacher
        tag = f"[{kind}-{self._h((self.salt + value).encode()).hexdigest()[:6]}]"
        with self._lock:
            self.tags[tag] = value
            self.counts[kind] = self.counts.get(kind, 0) + 1
        return tag

    def mask(self, text: str | None) -> str | None:
        if not text:
            return text
        if self.terms:
            text = self.terms.sub(lambda m: self._tag("NOM", m.group(0).lower()), text)
        for kind, rx, grp in REDACT_PATTERNS:
            def sub(m, kind=kind, grp=grp):
                if grp == 0:
                    return self._tag(kind, m.group(0))
                s, e = m.span(grp)
                return m.group(0)[: s - m.start()] + self._tag(kind, m.group(grp)) + m.group(0)[e - m.start():]
            text = rx.sub(sub, text)
        return text

    def unmask(self, text: str) -> str:
        if not self.tags:
            return text
        return TAG_RX.sub(lambda m: self.tags.get(m.group(0), m.group(0)), text)

    def summary(self) -> str:
        if not self.counts:
            return "Masquage : rien de sensible détecté."
        return "Masquage : " + ", ".join(f"{k} x{n}" for k, n in sorted(self.counts.items())) + " (valeurs remises en clair localement)."


def _redactor(args: dict, files: list[str]) -> Redactor | None:
    if not args.get("redact"):
        return None
    docs = [os.path.basename(f) for f in files if _is_doc(f) or _is_image(f)]
    if docs:
        raise ApiError(f"Masquage impossible sur les PDF, .doc et images envoyés tels quels ({', '.join(docs)}) : "
                       f"rien n'a été envoyé. Les convertir en texte d'abord, ou désactiver redact.")
    return Redactor(list(_config().get("redact_terms") or []) + list(args.get("redact_terms") or []))


def chat(args: dict) -> str:
    files = _expand_files(args.get("files") or [])
    model = args.get("model") or DEFAULT_CHAT_MODEL
    hist = max(1, min(int(args.get("history_limit") or 10), 50))
    conv = args.get("conversation_id")
    size = _chunk_size(args)
    chars = len(args["prompt"]) + len(args.get("system") or "") + sum(_file_chars(f) for f in files)
    extra_tokens = (hist * 400 if conv else 0) + (1500 if args.get("web_search") else 0)
    est, known = _estimate(model, chars, _calls_for(chars, size), extra_tokens)
    stop = _budget(args, est, known, f"cet appel à {model}")
    if stop:
        return stop
    red = _redactor(args, files)
    extra, attach, images = _prepare_files(files)
    if conv == "new":
        title = args.get("conversation_title") or args["prompt"][:60]
        conv = _new_conversation(model, red.mask(title) if red else title)
    text, _credits, calls = _ask(args["prompt"], extra, model, args.get("system"), red, size, attach, images,
                                 bool(args.get("web_search")), conv, hist)
    footer = f"\n\n[conversation_id : {conv}]" if conv else ""
    if calls > 1:
        footer += f"\n[Contenu long : traité en {calls} appels, {_fmt(_credits)} crédits]"
    if red:
        footer += f"\n[{red.summary()}]"
    if args.get("output_file"):
        LAST_BACKUPS.clear()
        dest = _write_text(args["output_file"], text)
        bk = f" Ancienne version sauvegardée : {LAST_BACKUPS[-1]}." if LAST_BACKUPS else ""
        return f"Résultat écrit dans {dest} ({len(text)} caractères, {len(files)} fichier(s) envoyé(s)).{bk}{footer}"
    return text + footer


def process_files(args: dict) -> str:
    files = _expand_files(args["files"])
    if not files:
        raise ApiError("Aucun fichier trouvé.")
    max_files = int(args.get("max_files") or 200)
    if len(files) > max_files:
        raise ApiError(f"{len(files)} fichiers trouvés, au-delà de max_files={max_files}. Augmente max_files si c'est voulu.")
    instruction = args["instruction"]
    model = args.get("model") or DEFAULT_CHAT_MODEL
    system = args.get("system")
    out_dir = args.get("output_dir")
    ext = args.get("output_ext") or ".md"
    if not ext.startswith("."):
        ext = "." + ext
    workers = max(1, min(int(args.get("concurrency") or 4), 8))
    preview = int(args.get("preview_chars") or 0)
    stems = [os.path.splitext(os.path.basename(f))[0].lower() for f in files]
    dup_stems = {x for x in stems if stems.count(x) > 1}

    def target_of(path: str) -> str | None:
        if not out_dir:
            return None
        stem = os.path.splitext(os.path.basename(path))[0]
        if stem.lower() in dup_stems:  # ex. rapport.pdf et rapport.docx -> rapport.pdf.md / rapport.docx.md
            stem = os.path.basename(path)
        return os.path.abspath(os.path.join(os.path.expanduser(out_dir), stem + ext))

    skipped: list[str] = []
    if args.get("skip_existing"):
        if not out_dir:
            raise ApiError("skip_existing demande output_dir.")
        skipped = [f for f in files if os.path.isfile(target_of(f))]
        files = [f for f in files if f not in skipped]
    if not files:
        return json.dumps({"model": model, "files": 0, "skipped_existing": len(skipped),
                           "message": "Tous les résultats existent déjà : rien n'a été envoyé."}, ensure_ascii=False, indent=1)

    size = _chunk_size(args)
    base_chars = len(instruction) + len(system or "")
    sizes = [base_chars + _file_chars(f) for f in files]
    est, known = _estimate(model, sum(sizes), sum(_calls_for(c, size) for c in sizes))
    stop = _budget(args, est, known, f"{len(files)} fichier(s) avec {model}")
    if stop:
        return stop
    red = _redactor(args, files)

    def run(path: str) -> dict:
        try:
            extra, attach, images = _prepare_files([path])
            text, credit, calls = _ask(instruction, extra, model, system, red, size, attach, images)
            item = {"file": path, "ok": True, "chars": len(text), "credit": credit}
            if calls > 1:
                item["calls"] = calls
            if out_dir:
                target = target_of(path)
                if os.path.isfile(target):
                    item["backup"] = _backup(target)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "w", encoding="utf-8") as f:
                    f.write(text)
                item["output"] = target
            if preview or not out_dir:
                item["result"] = text if not out_dir else text[:preview]
            return item
        except Exception as e:
            item = {"file": path, "ok": False, "error": str(e)[:300]}
            if isinstance(e, ApiTimeout):
                item["status"] = "UNKNOWN"
            return item

    with ThreadPoolExecutor(max_workers=workers) as ex:
        items = list(ex.map(run, files))
    ok = sum(1 for i in items if i["ok"])
    total = sum(i.get("credit") or 0 for i in items)
    summary = {"model": model, "files": len(files), "succeeded": ok, "failed": len(files) - ok, "credits": total,
               "estimated_credits": est}
    if skipped:
        summary["skipped_existing"] = len(skipped)
    if red:
        summary["redaction"] = red.summary()
    if any(i.get("status") == "UNKNOWN" for i in items):
        summary["warning"] = ("Réponse perdue pour certains fichiers (statut UNKNOWN) : ils ont peut-être été facturés. "
                              "Relancer avec skip_existing=true ne retraitera que les fichiers sans résultat.")
    if out_dir:
        summary["output_dir"] = os.path.abspath(os.path.expanduser(out_dir))
    summary["items"] = items
    return json.dumps(summary, ensure_ascii=False, indent=1)


def batch(args: dict) -> str:
    prompts = args["prompts"]
    if not isinstance(prompts, list) or not prompts:
        raise ApiError("'prompts' doit être une liste non vide.")
    model = args.get("model") or DEFAULT_CHAT_MODEL
    system = args.get("system")
    workers = max(1, min(int(args.get("concurrency") or 4), 8))
    est, known = _estimate(model, sum(len(p) + len(system or "") for p in prompts), len(prompts))
    stop = _budget(args, est, known, f"{len(prompts)} prompt(s) avec {model}")
    if stop:
        return stop
    red = _redactor(args, [])
    sys_ = red.mask(system) if red else system

    def run(p: str) -> dict:
        try:
            text = _chat_once(red.mask(p) if red else p, model, False, sys_)
            return {"ok": True, "result": red.unmask(text) if red else text}
        except Exception as e:  # une erreur n'arrête pas les autres prompts
            r = {"ok": False, "error": str(e)}
            if isinstance(e, ApiTimeout):
                r["status"] = "UNKNOWN"
            return r

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(run, prompts))
    out = [{"index": i, "prompt": p[:200], **r} for i, (p, r) in enumerate(zip(prompts, results))]
    ok = sum(1 for r in results if r["ok"])
    res = {"model": model, "succeeded": ok, "failed": len(results) - ok, "estimated_credits": est, "items": out}
    if red:
        res["redaction"] = red.summary()
    return json.dumps(res, ensure_ascii=False, indent=1)


def _download(url: str, dest: str) -> None:
    with urllib.request.urlopen(url, timeout=120) as r, open(dest, "wb") as f:
        f.write(r.read())


def generate_image(args: dict) -> str:
    model = args.get("model") or DEFAULT_IMAGE_MODEL
    po: dict = {"prompt": args["prompt"]}
    for k in ("n", "size", "quality", "style", "output_format", "background"):
        if args.get(k) is not None:
            po[k] = args[k]
    if model.startswith("gpt-image"):
        po.setdefault("size", "1024x1024")
        po.setdefault("n", 1)
    if isinstance(args.get("extra"), dict):
        po.update(args["extra"])
    stop = _media_guard(args, "IMAGE_GENERATOR", model, f"{po.get('n') or 1} image(s) avec {model}")
    if stop:
        return stop
    _pending(model, "IMAGE_GENERATOR", po)
    try:
        res = _native("/api/features", {"type": "IMAGE_GENERATOR", "model": model, "promptObject": po}, timeout=300)
    except ApiTimeout as e:
        _log(None, model, "IMAGE_GENERATOR", str(e), status="UNKNOWN")
        raise
    except ApiError as e:
        _log(None, model, "IMAGE_GENERATOR", str(e))
        raise
    rec = res.get("aiRecord")
    if not rec:
        _log(None, model, "IMAGE_GENERATOR", "réponse inattendue")
        raise ApiError(f"Réponse inattendue : {json.dumps(res)[:1500]}")
    _log(rec)

    urls: list[str] = []
    tmp = rec.get("temporaryUrl")
    if isinstance(tmp, str):
        urls.append(tmp)
    elif isinstance(tmp, list):
        urls.extend(u for u in tmp if isinstance(u, str))
    paths = rec.get("aiRecordDetail", {}).get("resultObject", [])
    if not isinstance(paths, list):
        paths = [paths]
    urls.extend(p for p in paths if isinstance(p, str) and p.startswith("http") and p not in urls)

    out_dir = os.path.abspath(os.path.expanduser(args.get("output_dir") or os.path.join(os.environ.get("ONEMIN_OUTPUT_DIR") or os.getcwd(), "1min_images")))
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    saved, failed = [], []
    for i, u in enumerate(urls):
        ext = os.path.splitext(urllib.parse.urlparse(u).path)[1] or "." + (po.get("output_format") or "png")
        dest = os.path.join(out_dir, f"{stamp}_{i + 1}{ext}")
        try:
            _download(u, dest)
            saved.append(dest)
        except Exception as e:
            failed.append(f"{u[:120]}… : {e}")

    lines = [f"Modèle : {model} — statut : {rec.get('status')}"]
    lines += [f"Enregistrée : {p}" for p in saved]
    lines += [f"Échec du téléchargement : {f}" for f in failed]
    if not saved:
        lines.append("Aucune image téléchargée. resultObject brut : " + json.dumps(paths)[:1000])
    return "\n".join(lines)


# ---------------------------------------------------------------- features (audio, vidéo, YouTube…)

POLL_INTERVAL = 5


def _out_dir(args: dict, sub: str) -> str:
    d = os.path.abspath(os.path.expanduser(args.get("output_dir") or os.path.join(os.environ.get("ONEMIN_OUTPUT_DIR") or os.getcwd(), sub)))
    os.makedirs(d, exist_ok=True)
    return d


def _get_result(uuid: str) -> dict:
    res = _http("GET", f"/api/results/{urllib.parse.quote(uuid)}", {"API-KEY": _key()})
    rec = res.get("aiRecord")
    if not rec:
        raise ApiError(f"Aucune tâche trouvée pour {uuid}.")
    return rec


def _feature(body: dict, use_async: bool = False, max_wait: int = 600) -> dict:
    """Appelle /api/features. En mode asynchrone, interroge /api/results jusqu'au résultat ou max_wait."""
    if use_async:
        body = {**body, "async": True}
    _pending(body.get("model"), body.get("type"), body.get("promptObject"))
    try:
        res = _native("/api/features", body, timeout=300)
    except ApiTimeout as e:
        _log(None, body.get("model"), body.get("type"), str(e), status="UNKNOWN")
        raise
    except ApiError as e:
        _log(None, body.get("model"), body.get("type"), str(e))
        raise
    rec = res.get("aiRecord")
    if not rec:
        _log(None, body.get("model"), body.get("type"), "réponse inattendue")
        raise ApiError(f"Réponse inattendue : {json.dumps(res)[:1500]}")
    deadline = time.time() + max_wait
    while rec.get("status") == "PROCESSING" and time.time() < deadline:
        time.sleep(POLL_INTERVAL)
        rec = _get_result(rec["uuid"])
    _log(rec)
    if rec.get("status") == "FAILURE":
        detail = rec.get("aiRecordDetail", {}).get("resultObject")
        raise ApiError(f"Échec de la tâche {rec.get('uuid')} : {json.dumps(detail, ensure_ascii=False)[:1500]}")
    return rec


def _result_list(rec: dict) -> list:
    out = rec.get("aiRecordDetail", {}).get("resultObject", [])
    return out if isinstance(out, list) else [out]


def _result_text(rec: dict) -> str:
    return "\n".join(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in _result_list(rec))


def _save_files(rec: dict, out_dir: str, default_ext: str) -> list[str]:
    urls: list[str] = []
    for k in ("temporaryUrl", "temporaryUrlList"):
        v = rec.get(k)
        for u in (v if isinstance(v, list) else [v]):
            if isinstance(u, str) and u.startswith("http") and u not in urls:
                urls.append(u)
    for p in _result_list(rec):
        if isinstance(p, str) and p.startswith("http") and p not in urls:
            urls.append(p)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    saved = []
    for i, u in enumerate(urls):
        ext = os.path.splitext(urllib.parse.urlparse(u).path)[1] or default_ext
        dest = os.path.join(out_dir, f"{stamp}_{i + 1}{ext}")
        _download(u, dest)
        saved.append(dest)
    return saved


def _file_report(rec: dict, saved: list[str]) -> str:
    lines = [f"Modèle : {rec.get('model')} — statut : {rec.get('status')} — tâche : {rec.get('uuid')}"]
    lines += [f"Enregistré : {p}" for p in saved]
    if not saved:
        lines.append("Aucun fichier téléchargé. Résultat brut : " + _result_text(rec)[:1000])
    return "\n".join(lines)


def _upload(path: str) -> dict:
    return _upload_full(path)["asset"]


def _upload_full(path: str) -> dict:
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise ApiError(f"Fichier introuvable : {path}")
    import mimetypes
    import uuid as _uuid
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    boundary = "----onemin" + _uuid.uuid4().hex
    name = os.path.basename(path).replace('"', "_")
    with open(path, "rb") as f:
        data = f.read()
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"asset\"; filename=\"{name}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    res = _http("POST", "/api/assets",
                {"API-KEY": _key(), "Content-Type": f"multipart/form-data; boundary={boundary}"},
                raw=body, timeout=300)
    asset = res.get("asset") or {}
    if not asset.get("key"):
        raise ApiError(f"Upload sans clé en retour : {json.dumps(res)[:1000]}")
    return res


def upload(args: dict) -> str:
    a = _upload(args["file_path"])
    return f"Clé : {a['key']}\nURL : {a.get('location', '?')}\nType : {a.get('mimetype', '?')} — {a.get('size', '?')} octets"


def get_result(args: dict) -> str:
    rec = _get_result(args["task_id"])
    if rec.get("status") == "PROCESSING":
        return f"Tâche {rec['uuid']} toujours en cours."
    if rec.get("status") == "FAILURE":
        return f"Tâche {rec['uuid']} en échec : {_result_text(rec)[:1500]}"
    if args.get("download", True):
        return _file_report(rec, _save_files(rec, _out_dir(args, "1min_output"), ".bin"))
    return _result_text(rec)


YOUTUBE_TYPES = {"summarize": "YOUTUBE_SUMMARIZER", "transcribe": "YOUTUBE_TRANSCRIBER", "translate": "YOUTUBE_TRANSLATOR"}


def youtube(args: dict) -> str:
    action = args.get("action", "summarize")
    if action not in YOUTUBE_TYPES:
        raise ApiError("action doit valoir summarize, transcribe ou translate.")
    ftype = YOUTUBE_TYPES[action]
    url = args["url"]
    po: dict = {"videoUrl": url}
    if action == "summarize":
        po["language"] = args.get("language") or "French"
    elif action == "translate":
        po["targetLanguage"] = args.get("language") or "French"
    body = {"type": ftype, "model": args.get("model") or "gpt-4o-mini", "conversationId": ftype,
            "videoUrl": url, "promptObject": po}
    stop = _media_guard(args, ftype, body["model"], f"la vidéo YouTube ({action})")
    if stop:
        return stop
    return _result_text(_feature(body))


def text_to_speech(args: dict) -> str:
    model = args.get("model") or "tts-1"
    if model == "elevenlabs-tts":
        po = {"text": args["text"], "voice_id": args.get("voice") or "21m00Tcm4TlvDq8ikWAM",
              "model_id": "eleven_multilingual_v2", "output_format": "mp3_44100_128"}
        if args.get("language"):
            po["language_code"] = args["language"]
    else:
        po = {"text": args["text"], "voice": args.get("voice") or "nova",
              "response_format": args.get("format") or "mp3", "speed": args.get("speed") or 1.0}
    stop = _media_guard(args, "TEXT_TO_SPEECH", model, f"la synthèse vocale avec {model}")
    if stop:
        return stop
    rec = _feature({"type": "TEXT_TO_SPEECH", "model": model, "conversationId": "TEXT_TO_SPEECH", "promptObject": po})
    return _file_report(rec, _save_files(rec, _out_dir(args, "1min_audio"), ".mp3"))


def transcribe(args: dict) -> str:
    stop = _media_guard(args, "SPEECH_TO_TEXT", "whisper-1", "la transcription")
    if stop:
        return stop
    key = _upload(args["file_path"])["key"]
    po: dict = {"audioUrl": key, "response_format": args.get("format") or "text"}
    if args.get("language"):
        po["language"] = args["language"]
    if args.get("prompt"):
        po["prompt"] = args["prompt"]
    rec = _feature({"type": "SPEECH_TO_TEXT", "model": "whisper-1", "promptObject": po})
    return _result_text(rec)


def generate_sound(args: dict) -> str:
    kind = args.get("kind", "sound")
    if kind == "music":
        po = {"mode": "prompt", "prompt": args["prompt"], "output_format": "mp3_44100_128",
              "music_length_ms": int(float(args.get("duration_seconds") or 30) * 1000),
              "force_instrumental": bool(args.get("instrumental", False))}
        body = {"type": "MUSIC_GENERATOR", "model": "elevenlabs-music-v1", "promptObject": po}
    else:
        po = {"text": args["prompt"][:450], "duration_seconds": float(args.get("duration_seconds") or 5),
              "prompt_influence": 0.3, "output_format": "mp3_44100_128", "loop": bool(args.get("loop", False))}
        body = {"type": "TEXT_TO_SOUND", "model": "elevenlabs-text-to-sound", "conversationId": "TEXT_TO_SOUND",
                "promptObject": po}
    stop = _media_guard(args, body["type"], body["model"],
                        f"{'la musique' if kind == 'music' else 'le son'} de {po.get('music_length_ms', 0) // 1000 or po.get('duration_seconds')} s")
    if stop:
        return stop
    rec = _feature(body, use_async=True, max_wait=int(args.get("max_wait_seconds") or 300))
    if rec.get("status") == "PROCESSING":
        return f"Toujours en cours. Récupère le résultat plus tard avec onemin_get_result(task_id='{rec['uuid']}')."
    return _file_report(rec, _save_files(rec, _out_dir(args, "1min_audio"), ".mp3"))


VIDEO_PRESETS = {
    # modèle : (type, promptObject par défaut)
    "kling": ("TEXT_TO_VIDEO", {"version": "2.5", "mode": "pro", "duration": 5, "aspect_ratio": "16:9"}),
    "veo3-video": ("TEXT_TO_VIDEO", {"task_type": "veo3-video-fast", "aspect_ratio": "16:9", "veo3_duration": "8s",
                                     "resolution": "720p", "generate_audio": True}),
    "sora-2": ("TEXT_TO_VIDEO", {"seconds": 4, "size": "1280x720"}),
    "sora-2-pro": ("TEXT_TO_VIDEO", {"seconds": 4, "size": "1280x720"}),
    "bytedance/seedance-2.0-fast": ("TEXT_TO_VIDEO", {"resolution": "720p", "duration": 5, "ratio": "16:9"}),
    "bytedance/seedance-2.0": ("TEXT_TO_VIDEO", {"resolution": "720p", "duration": 5, "ratio": "16:9"}),
    "bytedance/seedance-2.5": ("TEXT_TO_VIDEO", {"resolution": "720p", "duration": 5, "ratio": "16:9"}),
    "hailuo": ("TEXT_TO_VIDEO", {"taskType": "t2v-02", "duration": 6, "resolution": 768}),
    "luma": ("IMAGE_TO_VIDEO", {"modelName": "ray-v2", "duration": "5s", "aspectRatio": "16:9", "resolution": "720p"}),
}


def generate_video(args: dict) -> str:
    model = args.get("model") or "bytedance/seedance-2.0-fast"
    ftype, defaults = VIDEO_PRESETS.get(model, ("TEXT_TO_VIDEO", {}))
    po = {**defaults, "prompt": args["prompt"]}
    if isinstance(args.get("options"), dict):
        po.update(args["options"])
    details = ", ".join(f"{k}={po[k]}" for k in ("duration", "seconds", "veo3_duration", "resolution", "size") if k in po)
    stop = _media_guard(args, ftype, model, f"la vidéo {model} ({details})")
    if stop:
        return stop
    if args.get("image_path"):
        key = _upload(args["image_path"])["key"]
        if model == "luma":
            po["imageUrl"] = key
        elif model.startswith("bytedance/"):
            po["imageUrls"] = [key]
        elif model.startswith("sora"):
            po["reference_image_path"] = key
        else:
            po["imageUrl"] = key
    if isinstance(args.get("options"), dict):
        po.update(args["options"])
    if ftype == "IMAGE_TO_VIDEO" and "imageUrl" not in po:
        raise ApiError(f"{model} demande une image : fournis image_path.")
    body = {"type": ftype, "model": model, "conversationId": ftype, "promptObject": po}
    rec = _feature(body, use_async=True, max_wait=int(args.get("max_wait_seconds") or 600))
    if rec.get("status") == "PROCESSING":
        return (f"Vidéo toujours en cours (tâche {rec['uuid']}). "
                f"Récupère-la plus tard avec onemin_get_result(task_id='{rec['uuid']}').")
    return _file_report(rec, _save_files(rec, _out_dir(args, "1min_video"), ".mp4"))


def raw_feature(args: dict) -> str:
    stop = _media_guard(args, args["type"], args["model"], f"{args['type']} avec {args['model']}")
    if stop:
        return stop
    body = {"type": args["type"], "model": args["model"], "promptObject": args.get("prompt_object") or {}}
    if args.get("conversation_id"):
        body["conversationId"] = args["conversation_id"]
    rec = _feature(body, use_async=bool(args.get("async", False)), max_wait=int(args.get("max_wait_seconds") or 600))
    if rec.get("status") == "PROCESSING":
        return f"En cours : onemin_get_result(task_id='{rec['uuid']}')."
    saved = _save_files(rec, _out_dir(args, "1min_output"), ".bin") if args.get("download", True) else []
    return _file_report(rec, saved)



def compare(args: dict) -> str:
    models = [m for m in (args.get("models") or []) if m]
    if not 2 <= len(models) <= 5:
        raise ApiError("Donne entre 2 et 5 modèles dans 'models'.")
    files = _expand_files(args.get("files") or [])
    chars = len(args["prompt"]) + len(args.get("system") or "") + sum(_file_chars(f) for f in files)
    ests = [_estimate(m, chars) for m in models]
    est = sum(e for e, _ in ests)
    stop = _budget(args, est, all(k for _, k in ests), f"la comparaison de {len(models)} modèles")
    if stop:
        return stop
    if chars > _chunk_size(args):
        raise ApiError(f"Contenu trop long pour une comparaison ({_fmt(chars)} caractères, limite "
                       f"{_fmt(_chunk_size(args))}) : rien n'a été envoyé. Utiliser un extrait, ou onemin_chat.")
    red = _redactor(args, files)
    extra, attach, images = _prepare_files(files)
    prompt = args["prompt"] + extra
    system = args.get("system")
    if red:
        prompt, system = red.mask(prompt), red.mask(system)

    def run(m: str) -> tuple[str, str, int | None]:
        try:
            text, rec = _chat_call(prompt, m, False, system, attachments=attach, images=images)
            if red:
                text = red.unmask(text)
            return m, text, (rec.get("metadata") or {}).get("credit")
        except Exception as e:
            return m, f"ÉCHEC : {e}", None

    with ThreadPoolExecutor(max_workers=len(models)) as ex:
        results = list(ex.map(run, models))
    parts, total = [], 0
    for m, text, credit in results:
        total += credit or 0
        parts.append(f"## {m}  ({credit if credit is not None else '?'} crédits)\n\n{text}")
    report = (f"# Comparaison de {len(models)} modèles — {total} crédits au total (estimé : {est})\n\n"
              + (f"_{red.summary()}_\n\n" if red else "") + "\n\n---\n\n".join(parts))
    if args.get("output_file"):
        dest = _write_text(args["output_file"], report)
        return f"Comparaison écrite dans {dest} ({total} crédits)."
    return report


def refresh_prices(args: dict) -> str:
    """Relève les prix en envoyant un tout petit message à chaque modèle (payant), puis régénère la grille."""
    prices = _prices()
    models = [m for m in (args.get("models") or []) if m]
    if models == ["all"]:
        models = list(prices)
    if not args.get("models") or models == list(prices):
        if args.get("include_new", True):
            try:
                listed = [m.get("id") for m in _oai_get("/openai/v1/models").get("data", [])]
                models += [m for m in listed if m and m not in prices]
            except ApiError:
                pass
    models = list(dict.fromkeys(models))
    est = known_all = 0
    for m in models:
        # ~150 tokens cachés + le prompt ; réponse d'un mot (les modèles qui raisonnent réfléchissent quand même)
        e, k = _estimate(m, 100, 1, 160, 800 if m.startswith(REASONING_PREFIXES) else 20)
        est += e
        known_all += k
    stop = _budget(args, est, known_all == len(models), f"le relevé des prix de {len(models)} modèle(s)")
    if stop:
        return stop
    before = {m: (p.get("in"), p.get("out")) for m, p in prices.items()}

    def probe(m: str) -> tuple[str, str | None, int]:
        try:
            _, rec = _chat_call("Reply with: ok", m, False, None)
            return m, None, (rec.get("metadata") or {}).get("credit") or 0
        except Exception as e:
            return m, str(e)[:160], 0

    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(probe, models))
    after = _prices()
    changed, new, failed, spent = [], [], [], 0
    for m, err, credit in results:
        spent += credit
        if err:
            failed.append(f"{m} : {err}")
            continue
        p = after.get(m) or {}
        cur = (p.get("in"), p.get("out"))
        if m not in before:
            new.append(f"{m} ({cur[0]} / {cur[1]})")
        elif before[m] != cur:
            changed.append(f"{m} : {before[m][0]} / {before[m][1]} -> {cur[0]} / {cur[1]}")
    md_path = _write_prices_md(after)
    lines = [f"Relevé de {len(models)} modèle(s) : {_fmt(spent)} crédits dépensés.",
             f"Prix modifiés : {len(changed)}", *[f"  - {c}" for c in changed],
             f"Nouveaux modèles : {len(new)}", *[f"  - {c}" for c in new],
             f"Échecs : {len(failed)}", *[f"  - {c}" for c in failed],
             f"Grille à jour : {PRICES_PATH} et {md_path}.",
             "Le guide de choix des modèles sera recalculé au prochain redémarrage de Claude."]
    return "\n".join(lines)


def _write_prices_md(prices: dict) -> str:
    mult = float(_config()["price_multiplier"])
    rows = sorted(prices.items(), key=lambda kv: (kv[1].get("out") or 0, kv[0]))
    out = ["# Tarifs 1min.ai par modèle de chat", "",
           f"Grille relevée via l'API (`creditMetadata`), crédits par token. Mise à jour : {time.strftime('%Y-%m-%d')}.",
           "",
           f"> ⚠️ Facturation réelle = {mult:g} × la grille (vérifié appli web et API). 1min ajoute aussi ~140 tokens "
           f"cachés à chaque appel.", "",
           "| Modèle (identifiant API) | Nom | Entrée | Sortie | Crédits réels / 1 000 tokens de sortie | Contexte | Sortie max |",
           "|---|---|---|---|---|---|---|"]
    for m, p in rows:
        real = _fmt((p.get("out") or 0) * mult * 1000)
        out.append(f"| `{m}` | {p.get('name') or ''} | {p.get('in')} | {p.get('out')} | {real} | "
                   f"{_fmt(p['ctx']) if p.get('ctx') else ''} | {_fmt(p['maxout']) if p.get('maxout') else ''} |")
    return _write_text(os.path.join(HERE, "1min_tarifs.md"), "\n".join(out) + "\n")


def _reconcile(rows: list[dict]) -> tuple[int, str | None]:
    """Compare le journal au compteur mensuel 1min (croissant) renvoyé à chaque réponse réussie.
    Entre deux relevés successifs, compteur(b) - compteur(a) - coût(b) = crédits facturés sans être journalisés."""
    month = time.strftime("%Y-%m")
    pts = sorted(((r["used_month"], r.get("credit") or 0, r.get("ts") or "") for r in rows
                  if r.get("used_month") is not None and (r.get("ts") or "").startswith(month)),
                 key=lambda x: x[0])
    if len(pts) < 2:
        return 0, None
    gap = sum(max(0, b[0] - a[0] - b[1]) for a, b in zip(pts, pts[1:]))
    return gap, f"{len(pts)} relevés, du {min(p[2] for p in pts)[:16]} au {max(p[2] for p in pts)[:16]}"


def usage(args: dict) -> str:
    period = args.get("period") or "month"
    now = time.time()
    lt = time.localtime()
    starts = {
        "today": time.strftime("%Y-%m-%d"),
        "7d": time.strftime("%Y-%m-%d", time.localtime(now - 7 * 86400)),
        "30d": time.strftime("%Y-%m-%d", time.localtime(now - 30 * 86400)),
        "month": f"{lt.tm_year:04d}-{lt.tm_mon:02d}-01",
        "all": "0000",
    }
    if period not in starts:
        raise ApiError("period : today, 7d, 30d, month ou all.")
    start = starts[period]
    rows = []
    if os.path.isfile(LOG_PATH):
        with open(LOG_PATH, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rows.append(r)
    last = next((r for r in reversed(rows) if r.get("used_month") is not None), None)
    closed = {r.get("cid") for r in rows if r.get("cid") and r.get("status") != "PENDING"}
    open_attempts = [r for r in rows if r.get("status") == "PENDING" and r.get("cid") not in closed
                     and (r.get("ts") or "") >= start]
    sel = [r for r in rows if (r.get("ts") or "") >= start and r.get("status") != "PENDING"]
    by_model: dict = {}
    by_tool: dict = {}
    by_day: dict = {}
    total = errors = unknown = 0
    for r in sel:
        c = r.get("credit") or 0
        total += c
        if r.get("status") in ("ERROR", "FAILURE"):
            errors += 1
        elif r.get("status") == "UNKNOWN":
            unknown += 1
        for d, k in ((by_model, r.get("model") or "?"), (by_tool, r.get("tool") or "?"),
                     (by_day, (r.get("ts") or "?")[:10])):
            e = d.setdefault(k, [0, 0])
            e[0] += 1
            e[1] += c

    def table(title: str, d: dict, sort_key) -> str:
        lines = [f"### {title}", "| | appels | crédits |", "|---|---|---|"]
        for k, (n, c) in sorted(d.items(), key=sort_key):
            lines.append(f"| {k} | {n} | {c:,} |".replace(",", " "))
        return "\n".join(lines)

    out = [f"## Consommation 1min ({period}, depuis {start if period != 'all' else 'le début'})",
           f"- Appels : {len(sel)} (dont {errors} en erreur)",
           f"- Crédits enregistrés dans le journal : {total:,}".replace(",", " ")]
    if unknown:
        out.append(f"- Réponses perdues (statut UNKNOWN) : {unknown}. Elles ont peut-être été facturées sans apparaître "
                   f"dans le journal : comparer avec le compteur 1min ci-dessous.")
    if open_attempts:
        out.append(f"- Tentatives interrompues (envoyées sans résultat noté, serveur arrêté pendant l'appel) : "
                   f"{len(open_attempts)}. Elles ont peut-être été facturées.")
    gap, span = _reconcile(rows)
    if span:
        out.append(f"- Réconciliation du mois avec le compteur 1min ({span}) : {_fmt(gap)} crédits facturés par 1min "
                   f"sans apparaître dans le journal (appli web, autres scripts ou réponses perdues).")
    if last:
        used, lim = last.get("used_month"), last.get("limit_month")
        pct = f" ({used * 100 / lim:.1f} %)" if lim else ""
        out.append(f"- Compteur 1min du mois (dernier relevé {last.get('ts')}) : {used:,} / {lim:,}{pct}".replace(",", " "))
    out.append("- Note : les appels faits hors de ce serveur (appli web, scripts) ne sont pas dans le journal, "
               "mais sont inclus dans le compteur 1min du mois.")
    if sel:
        out += ["", table("Par modèle", by_model, lambda kv: -kv[1][1]),
                "", table("Par outil", by_tool, lambda kv: -kv[1][1]),
                "", table("Par jour", by_day, lambda kv: kv[0])]
    return "\n".join(out)


MODEL_GUIDE = _model_guide()

TOOLS = {
    "onemin_list_models": (list_models, {
        "description": "Liste les modèles de chat disponibles via l'endpoint compatible OpenAI de 1min.ai.",
        "inputSchema": {"type": "object", "properties": {}},
    }),
    "onemin_chat": (chat, {
        "description": (
            "Envoie un prompt à un modèle de 1min.ai (GPT, DeepSeek, Qwen, Mistral, Claude si l'API native "
            "l'accepte…), payé avec les crédits 1min de l'utilisateur. Utile pour un deuxième avis, de la "
            "rédaction, ou décharger une tâche vers un autre modèle. Sans mémoire entre appels, sauf avec "
            "conversation_id ('new' puis l'id renvoyé) pour un vrai dialogue suivi (ex. relecture de code en plusieurs tours). "
            "Pour un contenu long, passer les fichiers via 'files' et écrire la réponse via 'output_file' plutôt que "
            "de recopier le texte dans le prompt (économise l'abonnement Claude). Accepte aussi des images "
            "(png, jpg, webp, gif : le modèle les voit, choisir un modèle multimodal) et Word / Excel / PowerPoint "
            "(convertis en texte localement). Un contenu trop long est découpé puis synthétisé automatiquement. "
            + MODEL_GUIDE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Le message à envoyer."},
                "model": {"type": "string", "description": f"Identifiant du modèle (défaut {DEFAULT_CHAT_MODEL})."},
                "system": {"type": "string", "description": "Consignes ajoutées avant le prompt."},
                "web_search": {"type": "boolean", "description": "Active la recherche web de 1min."},
                "files": {"type": "array", "items": {"type": "string"},
                          "description": "Fichiers locaux (chemins, dossiers ou motifs glob) lus par le serveur, sans passer "
                                         "par la conversation : texte, Word, Excel et PowerPoint ajoutés au prompt, "
                                         "PDF envoyés en pièce jointe, images envoyées au modèle (vision)."},
                "output_file": {"type": "string",
                                "description": "Si fourni, la réponse est écrite dans ce fichier et seul un court bilan est renvoyé. "
                                               "Si le fichier existe, il est d'abord sauvegardé automatiquement."},
                "conversation_id": {"type": "string",
                                    "description": "'new' pour démarrer une conversation avec mémoire (l'id est renvoyé en fin de "
                                                   "réponse), ou l'id d'une conversation existante pour continuer. Le modèle se "
                                                   "souvient alors des échanges précédents : inutile de renvoyer le contexte. "
                                                   "Garder le même modèle dans une conversation."},
                "conversation_title": {"type": "string", "description": "Titre de la nouvelle conversation (visible dans l'appli 1min)."},
                "history_limit": {"type": "integer", "description": "Nombre de messages précédents relus par le modèle, 1 à 50 (défaut 10)."},
            },
            "required": ["prompt"],
        },
    }),
    "onemin_batch": (batch, {
        "description": (
            "Traite plusieurs prompts indépendants en parallèle avec un même modèle 1min.ai (résumer, classer, "
            "traduire, renommer en masse). Renvoie un JSON avec le résultat ou l'erreur de chaque prompt. "
            "Pour des fichiers, préférer onemin_process_files. " + MODEL_GUIDE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompts": {"type": "array", "items": {"type": "string"}, "description": "Liste des prompts."},
                "model": {"type": "string", "description": f"Identifiant du modèle (défaut {DEFAULT_CHAT_MODEL})."},
                "system": {"type": "string", "description": "Consignes communes ajoutées avant chaque prompt."},
                "concurrency": {"type": "integer", "description": "Requêtes simultanées, 1 à 8 (défaut 4)."},
            },
            "required": ["prompts"],
        },
    }),
    "onemin_process_files": (process_files, {
        "description": (
            "Traitement en masse de fichiers texte locaux par un modèle 1min.ai : le serveur lit chaque fichier, "
            "l'envoie avec l'instruction, et écrit chaque résultat dans output_dir. Seul un bilan revient dans la "
            "conversation, ce qui économise l'abonnement Claude. Fichiers texte (txt, md, code, csv, json, srt…), "
            "Word / Excel / PowerPoint (convertis en texte localement), PDF (pièce jointe) et images (vision, ex. "
            "décrire ou extraire le texte de captures). Un fichier trop long est découpé puis synthétisé. Un résultat qui écraserait un fichier existant est "
            "précédé d'une sauvegarde automatique (dossier backups du serveur). "
            + MODEL_GUIDE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "instruction": {"type": "string", "description": "Consigne appliquée à chaque fichier."},
                "files": {"type": "array", "items": {"type": "string"},
                          "description": "Chemins, dossiers ou motifs glob (ex. C:/docs/**/*.md)."},
                "model": {"type": "string", "description": f"Identifiant du modèle (défaut {DEFAULT_CHAT_MODEL})."},
                "system": {"type": "string", "description": "Consignes communes ajoutées avant chaque prompt."},
                "output_dir": {"type": "string", "description": "Dossier où écrire un fichier résultat par fichier source. "
                                                                "Sans lui, les résultats reviennent dans la conversation."},
                "output_ext": {"type": "string", "description": "Extension des fichiers résultats (défaut .md)."},
                "preview_chars": {"type": "integer", "description": "Avec output_dir : nombre de caractères d'aperçu renvoyés (défaut 0)."},
                "concurrency": {"type": "integer", "description": "Requêtes simultanées, 1 à 8 (défaut 4)."},
                "max_files": {"type": "integer", "description": "Garde-fou sur le nombre de fichiers (défaut 200)."},
            },
            "required": ["instruction", "files"],
        },
    }),
    "onemin_compare": (compare, {
        "description": (
            "Pose la même question à 2 à 5 modèles 1min.ai en parallèle et renvoie leurs réponses côte à côte, avec "
            "le coût de chacune. Idéal pour un deuxième avis (relecture de code, choix technique). Accepte des "
            "fichiers (texte, PDF, DOCX) lus par le serveur. Exemple de trio : moonshotai/kimi-k2.7-code, "
            "deepseek-v4-pro, gpt-6.1-terra."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "La question posée à tous les modèles."},
                "models": {"type": "array", "items": {"type": "string"}, "description": "2 à 5 identifiants de modèles."},
                "files": {"type": "array", "items": {"type": "string"}, "description": "Fichiers joints (chemins, dossiers, glob)."},
                "system": {"type": "string", "description": "Consignes communes."},
                "output_file": {"type": "string", "description": "Écrire la comparaison dans ce fichier au lieu de la renvoyer."},
            },
            "required": ["prompt", "models"],
        },
    }),
    "onemin_refresh_prices": (refresh_prices, {
        "description": (
            "Relève les prix actuels des modèles 1min en envoyant « Reply with: ok » à chacun (PAYANT ; utiliser "
            "d'abord estimate_only). Par défaut : seulement les nouveaux modèles absents de la grille. models=['all'] "
            "relève toute la grille (cher : ~700 000 crédits, surtout à cause des gros modèles qui raisonnent ; "
            "seulement à la demande de l'utilisateur). Met à jour la grille utilisée "
            "par les garde-fous et le guide de choix, et signale les prix modifiés et les nouveaux modèles. "
            "La grille se met aussi à jour gratuitement à chaque appel de chat pour le modèle utilisé."
        ),
        "inputSchema": {"type": "object", "properties": {
            "models": {"type": "array", "items": {"type": "string"},
                       "description": "Modèles à relever, ou ['all'] pour toute la grille (défaut : nouveaux modèles seulement)."},
            "include_new": {"type": "boolean", "description": "Ajouter les modèles absents de la grille (défaut true)."},
            "estimate_only": {"type": "boolean", "description": "Seulement estimer le coût, sans rien envoyer."},
            "max_credits": {"type": "integer", "description": "Plafond accepté pour ce relevé (avec l'accord de l'utilisateur)."},
        }},
    }),
    "onemin_usage": (usage, {
        "description": (
            "Affiche la consommation de crédits 1min : journal local de chaque appel fait par ce serveur "
            "(par modèle, outil, jour) et compteur mensuel 1min (utilisé / limite). N'envoie rien à 1min."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "period": {"type": "string", "enum": ["today", "7d", "30d", "month", "all"], "description": "Défaut month."},
            },
        },
    }),
    "onemin_generate_image": (generate_image, {
        "description": (
            "Génère des images avec 1min.ai et les enregistre sur disque ; renvoie les chemins des fichiers créés. "
            "Modèles testés : gpt-image-2 (défaut ; size WxH, quality low/medium/high, fond transparent possible) et "
            "black-forest-labs/flux-2-pro (passer extra={'aspect_ratio': '16:9'} etc. ; ne pas mettre size). "
            "quality=low pour un brouillon, high pour un rendu final."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Description de l'image."},
                "model": {"type": "string", "description": f"Modèle d'image (défaut {DEFAULT_IMAGE_MODEL})."},
                "n": {"type": "integer", "description": "Nombre d'images, 1 à 10."},
                "size": {"type": "string", "description": "GPT Image : 1024x1024 (défaut), 1024x1536 ou 1536x1024."},
                "quality": {"type": "string", "description": "low, medium ou high."},
                "style": {"type": "string", "description": "vivid ou natural."},
                "output_format": {"type": "string", "description": "png, jpeg ou webp."},
                "background": {"type": "string", "description": "opaque ou transparent."},
                "output_dir": {"type": "string", "description": "Dossier de sortie (défaut ./1min_images)."},
                "extra": {"type": "object", "description": "Paramètres supplémentaires propres à un autre modèle."},
            },
            "required": ["prompt"],
        },
    }),
    "onemin_youtube": (youtube, {
        "description": "Résume, transcrit ou traduit une vidéo YouTube via 1min.ai. Pour discuter d'une vidéo, "
                       "mets plutôt son URL dans le prompt de onemin_chat (3 URL max).",
        "inputSchema": {"type": "object", "properties": {
            "url": {"type": "string", "description": "URL de la vidéo YouTube."},
            "action": {"type": "string", "enum": ["summarize", "transcribe", "translate"], "description": "Défaut summarize."},
            "language": {"type": "string", "description": "Langue du résumé ou cible de la traduction, en anglais (défaut French)."},
            "model": {"type": "string", "description": "Modèle (défaut gpt-4o-mini)."},
        }, "required": ["url"]},
    }),
    "onemin_text_to_speech": (text_to_speech, {
        "description": "Synthèse vocale : transforme un texte en fichier audio enregistré sur disque.",
        "inputSchema": {"type": "object", "properties": {
            "text": {"type": "string", "description": "Texte à lire (4096 caractères max pour OpenAI)."},
            "model": {"type": "string", "description": "tts-1 (défaut), tts-1-hd ou elevenlabs-tts."},
            "voice": {"type": "string", "description": "OpenAI : alloy, echo, fable, onyx, nova (défaut), shimmer. ElevenLabs : voice_id."},
            "format": {"type": "string", "description": "OpenAI : mp3 (défaut), opus, aac, flac, wav."},
            "speed": {"type": "number", "description": "OpenAI : 0.25 à 4 (défaut 1)."},
            "language": {"type": "string", "description": "ElevenLabs : code langue (fr, en…)."},
            "output_dir": {"type": "string", "description": "Dossier de sortie (défaut ./1min_audio)."},
        }, "required": ["text"]},
    }),
    "onemin_transcribe": (transcribe, {
        "description": "Transcrit un fichier audio ou vidéo local (mp3, wav, m4a, flac, mp4, webm, ogg ; ~25 Mo max) avec Whisper.",
        "inputSchema": {"type": "object", "properties": {
            "file_path": {"type": "string", "description": "Chemin du fichier local."},
            "language": {"type": "string", "description": "Code ISO 639-1 (fr, en…), auto si absent."},
            "format": {"type": "string", "description": "text (défaut), srt, vtt, json, verbose_json."},
            "prompt": {"type": "string", "description": "Contexte ou vocabulaire pour guider la transcription."},
        }, "required": ["file_path"]},
    }),
    "onemin_generate_sound": (generate_sound, {
        "description": "Génère un effet sonore (kind=sound, 0,5 à 30 s) ou une musique (kind=music, 3 s à 10 min) avec ElevenLabs.",
        "inputSchema": {"type": "object", "properties": {
            "prompt": {"type": "string", "description": "Description du son ou de la musique."},
            "kind": {"type": "string", "enum": ["sound", "music"], "description": "Défaut sound."},
            "duration_seconds": {"type": "number", "description": "Durée (défaut 5 s pour un son, 30 s pour une musique)."},
            "instrumental": {"type": "boolean", "description": "Musique sans voix."},
            "loop": {"type": "boolean", "description": "Effet sonore bouclable."},
            "output_dir": {"type": "string", "description": "Dossier de sortie (défaut ./1min_audio)."},
            "max_wait_seconds": {"type": "integer", "description": "Attente max avant de rendre la main (défaut 300)."},
        }, "required": ["prompt"]},
    }),
    "onemin_generate_video": (generate_video, {
        "description": (
            "Génère une vidéo. EXTRÊMEMENT coûteux : bytedance/seedance-2.0-fast, 5 s en 720p = 1 829 520 crédits "
            "(test réel du 2026-12-08), soit presque une recharge mensuelle. Toujours présenter modèle, durée, "
            "résolution et coût à l'utilisateur avant. Modèles : "
            "bytedance/seedance-2.0-fast (défaut), bytedance/seedance-2.0, bytedance/seedance-2.5, kling, "
            "veo3-video, sora-2, sora-2-pro, hailuo, luma (image vers vidéo, image_path obligatoire). "
            "Si la génération dépasse max_wait_seconds, renvoie un task_id pour onemin_get_result."
        ),
        "inputSchema": {"type": "object", "properties": {
            "prompt": {"type": "string", "description": "Description de la vidéo."},
            "model": {"type": "string", "description": "Voir la liste ci-dessus."},
            "image_path": {"type": "string", "description": "Image locale de départ (envoyée automatiquement)."},
            "options": {"type": "object", "description": "Champs propres au modèle (duration, aspect_ratio/ratio, resolution, seconds, size…)."},
            "output_dir": {"type": "string", "description": "Dossier de sortie (défaut ./1min_video)."},
            "max_wait_seconds": {"type": "integer", "description": "Attente max (défaut 600)."},
        }, "required": ["prompt"]},
    }),
    "onemin_upload": (upload, {
        "description": "Envoie un fichier local (50 Mo max) sur 1min.ai et renvoie sa clé, à utiliser dans onemin_feature.",
        "inputSchema": {"type": "object", "properties": {
            "file_path": {"type": "string", "description": "Chemin du fichier local."},
        }, "required": ["file_path"]},
    }),
    "onemin_get_result": (get_result, {
        "description": "Récupère l'état ou le résultat d'une tâche 1min asynchrone (vidéo, musique…) et télécharge ses fichiers.",
        "inputSchema": {"type": "object", "properties": {
            "task_id": {"type": "string", "description": "uuid de la tâche."},
            "download": {"type": "boolean", "description": "Télécharger les fichiers (défaut true)."},
            "output_dir": {"type": "string", "description": "Dossier de sortie (défaut ./1min_output)."},
        }, "required": ["task_id"]},
    }),
    "onemin_feature": (raw_feature, {
        "description": (
            "Appel brut de n'importe quelle fonction 1min de /api/features (ex. type IMAGE_GENERATOR avec "
            "black-forest-labs/flux-2-pro, IMAGE_EDITOR, SUMMARIZER, CONTENT_TRANSLATOR…). Pour les experts : "
            "il faut connaître le type, le modèle et les champs du promptObject."
        ),
        "inputSchema": {"type": "object", "properties": {
            "type": {"type": "string"},
            "model": {"type": "string"},
            "prompt_object": {"type": "object"},
            "conversation_id": {"type": "string"},
            "async": {"type": "boolean", "description": "Mode asynchrone avec attente du résultat."},
            "max_wait_seconds": {"type": "integer"},
            "download": {"type": "boolean", "description": "Télécharger les fichiers produits (défaut true)."},
            "output_dir": {"type": "string"},
        }, "required": ["type", "model"]},
    }),
}


COMMON_PROPS = {
    "estimate_only": {"type": "boolean",
                      "description": "N'envoie rien : renvoie seulement le coût estimé (utile avant un gros lot)."},
    "max_credits": {"type": "integer",
                    "description": "Plafond de crédits accepté pour cet appel ; remplace les garde-fous par défaut "
                                   "(par appel et par jour). À ne fixer qu'avec l'accord de l'utilisateur."},
    "redact": {"type": "boolean",
               "description": "Masque avant l'envoi les IP, e-mails, adresses MAC, mots de passe, clés, jetons et les "
                              "mots de redact_terms, puis remet les vraies valeurs dans la réponse, localement. "
                              "À utiliser pour des logs, configs ou tout contenu sensible. Pas compatible avec les PDF / DOCX."},
    "redact_terms": {"type": "array", "items": {"type": "string"},
                     "description": "Mots supplémentaires à masquer (noms de machines, de personnes, de domaines…)."},
}
GUARD_NOTE = (" Garde-fous : le coût est estimé avant l'envoi et l'appel est refusé au-delà des plafonds "
              "(onemin_config.json) ; dans ce cas demander à l'utilisateur et relancer avec max_credits. "
              "redact=true pour masquer les données sensibles.")
for _n in ("onemin_chat", "onemin_batch", "onemin_process_files", "onemin_compare"):
    TOOLS[_n][1]["inputSchema"]["properties"].update(COMMON_PROPS)
    TOOLS[_n][1]["description"] += GUARD_NOTE
MEDIA_PROPS = {
    "estimate_only": {"type": "boolean", "description": "N'envoie rien : renvoie le coût estimé d'après les appels précédents."},
    "max_credits": {"type": "integer", "description": "Plafond accepté pour cet appel (avec l'accord de l'utilisateur)."},
}
UNKNOWN_COST_PROP = {"type": "boolean",
                     "description": "Vidéo / musique dont le coût n'a jamais été observé : true seulement si "
                                    "l'utilisateur accepte explicitement un coût inconnu (peut dépasser 1 million)."}
CONFIRM_PROP = {"type": "boolean",
                "description": "Obligatoire pour la vidéo et la musique : true seulement après accord explicite de "
                               "l'utilisateur sur le modèle, la durée, la résolution et le coût."}
for _n in ("onemin_generate_image", "onemin_youtube", "onemin_text_to_speech", "onemin_transcribe",
           "onemin_generate_sound", "onemin_generate_video", "onemin_feature"):
    TOOLS[_n][1]["inputSchema"]["properties"].update(MEDIA_PROPS)
for _n in ("onemin_generate_sound", "onemin_generate_video", "onemin_feature"):
    TOOLS[_n][1]["inputSchema"]["properties"]["confirm"] = CONFIRM_PROP
    TOOLS[_n][1]["inputSchema"]["properties"]["accept_unknown_cost"] = UNKNOWN_COST_PROP
for _n in ("onemin_chat", "onemin_process_files"):
    TOOLS[_n][1]["inputSchema"]["properties"]["chunk_chars"] = {
        "type": "integer",
        "description": "Taille des parties en caractères quand le contenu est trop long (défaut 150 000)."}
TOOLS["onemin_process_files"][1]["inputSchema"]["properties"]["skip_existing"] = {
    "type": "boolean",
    "description": "Avec output_dir : ignore les fichiers dont le résultat existe déjà (reprise d'un lot interrompu "
                   "sans repayer ce qui est fait)."}


# ---------------------------------------------------------------- JSON-RPC / MCP

def _send(msg: dict) -> None:
    sys.stdout.buffer.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def _result(mid, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": mid, "result": result})


def _error(mid, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})


def handle(msg: dict) -> None:
    method = msg.get("method")
    mid = msg.get("id")
    if mid is None:  # notification : pas de réponse
        return
    if method == "initialize":
        _result(mid, {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })
    elif method == "ping":
        _result(mid, {})
    elif method == "tools/list":
        _result(mid, {"tools": [{"name": n, **spec} for n, (_, spec) in TOOLS.items()]})
    elif method == "tools/call":
        params = msg.get("params", {})
        name = params.get("name")
        if name not in TOOLS:
            _error(mid, -32602, f"Outil inconnu : {name}")
            return
        global CURRENT_TOOL
        CURRENT_TOOL = name
        try:
            text = TOOLS[name][0](params.get("arguments") or {})
            _result(mid, {"content": [{"type": "text", "text": text}]})
        except KeyError as e:
            _result(mid, {"content": [{"type": "text", "text": f"Paramètre manquant : {e}"}], "isError": True})
        except Exception as e:
            _result(mid, {"content": [{"type": "text", "text": str(e)}], "isError": True})
    else:
        _error(mid, -32601, f"Méthode non gérée : {method}")


def main() -> None:
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            _error(None, -32700, "JSON invalide")
            continue
        handle(msg)


if __name__ == "__main__":
    main()
