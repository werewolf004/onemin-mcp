"""Tests hors ligne de onemin_mcp : aucun appel réseau, aucun crédit dépensé.

Lancer :  python -m unittest discover -s tests -v
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="onemin_test_")
os.environ["ONEMIN_LOG"] = os.path.join(TMP, "usage.jsonl")
os.environ["ONEMIN_CONFIG"] = os.path.join(TMP, "config.json")
os.environ["ONEMIN_BACKUP_DIR"] = os.path.join(TMP, "backups")
os.environ["ONEMIN_API_KEY"] = "test-key-not-real"
sys.path.insert(0, ROOT)

import onemin_mcp as m  # noqa: E402

m.HERE = TMP
m.PRICES_PATH = os.path.join(TMP, "prices.json")
m.RETRY_DELAYS = (0, 0, 0)
X = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def rd(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def wr(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def reset_files():
    shutil.copy(os.path.join(ROOT, "onemin_prices.json"), m.PRICES_PATH)
    for f in (m.LOG_PATH, m.CONFIG_PATH):
        if os.path.exists(f):
            os.remove(f)


def fake_chat(credit=10):
    calls = []

    def call(prompt, model, web, system, conv=None, hist=10, attach=None, images=None):
        calls.append({"prompt": prompt, "model": model, "conv": conv, "images": images, "attach": attach})
        return f"R{len(calls)}", {"metadata": {"credit": credit}}
    return call, calls


class Base(unittest.TestCase):
    def setUp(self):
        reset_files()


# ------------------------------------------------------------------ masquage
class TestRedaction(Base):
    def test_roundtrip_and_kinds(self):
        r = m.Redactor(["nas-maison"])
        log = ("Dec 08 03:12 nas-maison sshd[1]: Failed password for root from 192.168.1.42 port 5\n"
               "hw 3c:7c:3f:aa:01:02 ip fe80::1c2a:3fff:fe11:2 at 12:30:45 std::vector version 1.2.3\n"
               "admin@exemple.fr password=Sup3rS3cret! Authorization: Bearer abcdEFGH12345678xyz\n"
               "https://bob:hunter22@git.local/repo sk-ABCDEFGHIJKLMNOPQRSTUV")
        out = r.mask(log)
        for secret in ("192.168.1.42", "Sup3rS3cret!", "admin@exemple.fr", "hunter22", "3c:7c:3f:aa:01:02",
                       "fe80::1c2a", "sk-ABCDEF", "nas-maison", "abcdEFGH12345678xyz"):
            self.assertNotIn(secret, out)
        for kept in ("12:30:45", "std::vector", "1.2.3", "for root from"):
            self.assertIn(kept, out)
        self.assertEqual(r.unmask(out).lower(), log.lower())

    def test_stable_tags(self):
        self.assertEqual(m.Redactor().mask("10.0.0.5"), m.Redactor().mask("10.0.0.5"))

    def test_users_and_hosts(self):
        r = m.Redactor()
        log = ("Dec 08 03:12:01 srv01 sshd[811]: Failed password for invalid user bob from 185.220.101.7 port 5\n"
               "2026-12-08T04:00:00+01:00 pve.home.lan backup to nas.local failed, see C:\\Users\\jdoe\\logs and /home/seb/x\n"
               "Dec 08 05:00:00 srv01 sudo: session opened for user alice by seb\n"
               "config user=jdupont owner: marie and github.com")
        out = r.mask(log)
        for secret in ("srv01", "bob", "pve.home.lan", "nas.local", "jdoe", "/home/seb", "alice", "jdupont", "marie"):
            self.assertNotIn(secret, out, secret)
        self.assertIn("github.com", out)          # domaine public laissé en clair
        self.assertIn("[USER-", out)
        self.assertIn("[HOST-", out)
        self.assertEqual(r.unmask(out), log)

    def test_system_accounts_kept(self):
        out = m.Redactor().mask("Failed password for root from 1.2.3.4 port 22")
        self.assertIn("for root from", out)

    def test_refuses_pdf_and_images(self):
        for name in ("a.pdf", "b.png"):
            with self.assertRaises(m.ApiError):
                m._redactor({"redact": True}, [name])


# ------------------------------------------------------------------ HTTP / relances
class FakeResp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self):
        return b'{"ok": true}'


class TestRetries(Base):
    def http_error(self, code):
        e = urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(b"err"))
        self.addCleanup(e.close)
        return e

    def test_retry_on_429_then_success(self):
        seq = [self.http_error(429), self.http_error(503), FakeResp()]

        def urlopen(req, timeout):
            r = seq.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(m.urllib.request, "urlopen", urlopen):
            self.assertEqual(m._http("POST", "/x", {}, {}), {"ok": True})
        self.assertEqual(seq, [])

    def test_no_retry_on_post_timeout(self):
        n = []

        def urlopen(req, timeout):
            n.append(1)
            raise TimeoutError()
        with mock.patch.object(m.urllib.request, "urlopen", urlopen):
            with self.assertRaises(m.ApiTimeout):
                m._http("POST", "/x", {}, {})
        self.assertEqual(len(n), 1)

    def test_no_retry_on_400(self):
        n = []

        def urlopen(req, timeout):
            n.append(1)
            raise self.http_error(400)
        with mock.patch.object(m.urllib.request, "urlopen", urlopen):
            with self.assertRaises(m.ApiError):
                m._http("POST", "/x", {}, {})
        self.assertEqual(len(n), 1)

    def test_timeout_logged_unknown(self):
        with mock.patch.object(m, "_native", side_effect=m.ApiTimeout("perdu")):
            with self.assertRaises(m.ApiTimeout):
                m._chat_call("hi", "deepseek-flash", False, None)
        self.assertIn('"status": "UNKNOWN"', rd(m.LOG_PATH))


# ------------------------------------------------------------------ journal avant l'appel + réconciliation
def log_lines():
    return [json.loads(x) for x in rd(m.LOG_PATH).splitlines() if x.strip()]


class TestJournal(Base):
    def test_pending_then_success_share_cid(self):
        rec = {"status": "SUCCESS", "model": "deepseek-flash", "metadata": {"credit": 42},
               "aiRecordDetail": {"resultObject": ["ok"]}}
        with mock.patch.object(m, "_native", return_value={"aiRecord": rec}):
            m._chat_call("bonjour", "deepseek-flash", False, None)
        pending, result = log_lines()
        self.assertEqual(pending["status"], "PENDING")
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(pending["cid"], result["cid"])
        self.assertTrue(pending["req"])
        self.assertNotIn("bonjour", rd(m.LOG_PATH))          # seule une empreinte du prompt est notée

    def test_timeout_closes_attempt_as_unknown(self):
        with mock.patch.object(m, "_native", side_effect=m.ApiTimeout("perdu")):
            with self.assertRaises(m.ApiTimeout):
                m._chat_call("hi", "deepseek-flash", False, None)
        pending, result = log_lines()
        self.assertEqual((pending["status"], result["status"]), ("PENDING", "UNKNOWN"))
        self.assertEqual(pending["cid"], result["cid"])

    def test_interrupted_attempt_reported(self):
        m._pending("deepseek-flash", "UNIFY_CHAT_WITH_AI", {"prompt": "x"})   # le serveur « meurt » ici
        m._CTX.cid = None
        self.assertIn("Tentatives interrompues", m.usage({"period": "today"}))

    def test_pending_not_counted_as_call(self):
        m._pending("deepseek-flash", "UNIFY_CHAT_WITH_AI", {"prompt": "x"})
        m._CTX.cid = None
        self.assertIn("Appels : 0", m.usage({"period": "today"}))

    def test_reconcile_finds_unlogged_credits(self):
        ts = m.time.strftime("%Y-%m-%dT10:00:0")
        rows = [{"ts": ts + "1", "used_month": 1000, "credit": 50},
                {"ts": ts + "2", "used_month": 1100, "credit": 100},   # rien d'invisible
                {"ts": ts + "3", "used_month": 1500, "credit": 150}]   # 250 facturés hors journal
        gap, span = m._reconcile(rows)
        self.assertEqual(gap, 250)
        self.assertIn("3 relevés", span)

    def test_reconcile_needs_two_points(self):
        self.assertEqual(m._reconcile([{"ts": m.time.strftime("%Y-%m-%d"), "used_month": 5, "credit": 1}]), (0, None))


# ------------------------------------------------------------------ budget
class TestBudget(Base):
    def test_estimate_only_sends_nothing(self):
        with mock.patch.object(m, "_chat_call") as cc:
            out = m.chat({"prompt": "bonjour", "estimate_only": True})
        cc.assert_not_called()
        self.assertIn("Rien n'a été envoyé", out)

    def test_per_call_cap(self):
        with mock.patch.object(m, "_chat_call") as cc:
            with self.assertRaises(m.ApiError) as e:
                m.chat({"prompt": "x" * 350_000, "model": "us.anthropic.claude-opus-5-5"})
        cc.assert_not_called()
        self.assertIn("Garde-fou", str(e.exception))

    def test_max_credits_override(self):
        call, calls = fake_chat()
        with mock.patch.object(m, "_chat_call", call):
            m.chat({"prompt": "x" * 100_000, "model": "us.anthropic.claude-opus-5-5", "max_credits": 10_000_000})
        self.assertTrue(calls)

    def test_daily_cap(self):
        with open(m.LOG_PATH, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ts": m.time.strftime("%Y-%m-%dT10:00:00"), "credit": 499_990}) + "\n")
        with self.assertRaises(m.ApiError) as e:
            m.chat({"prompt": "bonjour"})
        self.assertIn("journalier", str(e.exception))

    def test_multiplier_applied(self):
        est, known = m._estimate("us.anthropic.claude-haiku-5-5", 3500, out_tokens=0)
        self.assertTrue(known)
        self.assertEqual(est, int(1000 * 0.11 * 3))


# ------------------------------------------------------------------ médias
class TestMediaGuard(Base):
    def test_video_requires_confirm(self):
        with mock.patch.object(m, "_feature") as feat:
            with self.assertRaises(m.ApiError) as e:
                m.generate_video({"prompt": "un chat"})
        feat.assert_not_called()
        self.assertIn("confirm=true", str(e.exception))

    def test_unknown_video_cost_needs_explicit_acceptance(self):
        with mock.patch.object(m, "_feature") as feat:
            with self.assertRaises(m.ApiError) as e:
                m.generate_video({"prompt": "un chat", "confirm": True})
        feat.assert_not_called()
        self.assertIn("accept_unknown_cost", str(e.exception))

    def test_music_requires_confirm(self):
        with mock.patch.object(m, "_feature") as feat:
            with self.assertRaises(m.ApiError):
                m.generate_sound({"prompt": "piano", "kind": "music"})
        feat.assert_not_called()

    def test_learned_cost_and_cap(self):
        with open(m.LOG_PATH, "w", encoding="utf-8") as f:
            for c in (40_000, 60_000):
                f.write(json.dumps({"ts": "2026-01-01T00:00:00", "type": "TEXT_TO_VIDEO", "model": "kling",
                                    "status": "SUCCESS", "credit": c}) + "\n")
        self.assertIn("60 000", m.generate_video({"prompt": "x", "model": "kling", "estimate_only": True}))
        with mock.patch.object(m, "_feature") as feat:
            with self.assertRaises(m.ApiError) as e:
                m.generate_video({"prompt": "x", "model": "kling", "confirm": True})
        feat.assert_not_called()
        self.assertIn("plafond", str(e.exception))

    def test_sound_effect_needs_no_confirm(self):
        rec = {"status": "SUCCESS", "uuid": "u", "model": "m", "aiRecordDetail": {"resultObject": []}}
        with mock.patch.object(m, "_feature", return_value=rec) as feat:
            m.generate_sound({"prompt": "porte qui grince", "output_dir": TMP})
        feat.assert_called_once()


# ------------------------------------------------------------------ fichiers Office
class TestOffice(Base):
    def test_docx_xlsx_pptx(self):
        d = os.path.join(TMP, "office")
        os.makedirs(d, exist_ok=True)
        with zipfile.ZipFile(os.path.join(d, "t.docx"), "w") as z:
            z.writestr("word/document.xml", X + '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                       '<w:body><w:p><w:r><w:t>Bonjour</w:t></w:r><w:r><w:tab/><w:t>monde</w:t></w:r></w:p></w:body></w:document>')
        S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        with zipfile.ZipFile(os.path.join(d, "t.xlsx"), "w") as z:
            z.writestr("xl/workbook.xml", X + f'<workbook {S} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                       '<sheets><sheet name="Ventes" sheetId="1" r:id="rId1"/></sheets></workbook>')
            z.writestr("xl/_rels/workbook.xml.rels", X + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>')
            z.writestr("xl/sharedStrings.xml", X + f'<sst {S}><si><t>Pomme</t></si></sst>')
            z.writestr("xl/worksheets/sheet1.xml", X + f'<worksheet {S}><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c>'
                       '<c r="C1"><v>1.5</v></c></row></sheetData></worksheet>')
        A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        with zipfile.ZipFile(os.path.join(d, "t.pptx"), "w") as z:
            for i, t in ((1, "Titre"), (10, "Annexe"), (2, "Suite")):
                z.writestr(f"ppt/slides/slide{i}.xml", X + f'<s {A}><a:p><a:r><a:t>{t}</a:t></a:r></a:p></s>')
        self.assertEqual(m._read_text(os.path.join(d, "t.docx")), "Bonjour\tmonde")
        self.assertEqual(m._read_text(os.path.join(d, "t.xlsx")), "### Feuille : Ventes\nPomme\t\t1.5")
        ppt = m._read_text(os.path.join(d, "t.pptx"))
        self.assertLess(ppt.index("Suite"), ppt.index("Annexe"))  # tri naturel : 2 avant 10


# ------------------------------------------------------------------ découpage
class TestChunking(Base):
    def test_split_and_synthesis(self):
        call, calls = fake_chat()
        body = "\n".join(f"ligne {i} " + "x" * 50 for i in range(2000))
        with mock.patch.object(m, "_chat_call", call):
            text, credits, n = m._ask("Résume", body, "deepseek-flash", None, None, 30_000, None, ["img"], False, "c1")
        self.assertEqual(n, len(calls))
        self.assertEqual(n, m._calls_for(len(body), 30_000))
        self.assertEqual(text, f"R{n}")
        self.assertEqual([c["conv"] for c in calls].count("c1"), 1)      # mémoire : synthèse seulement
        self.assertEqual(sum(1 for c in calls if c["images"]), 1)        # images : synthèse seulement
        self.assertTrue(all(len(c["prompt"]) < 31_000 for c in calls[:-1]))

    def test_short_content_single_call(self):
        call, calls = fake_chat()
        with mock.patch.object(m, "_chat_call", call):
            m._ask("Résume", "court", "deepseek-flash", None, None, 30_000)
        self.assertEqual(len(calls), 1)


# ------------------------------------------------------------------ reprise des lots
class TestResume(Base):
    def test_skip_existing(self):
        d = os.path.join(TMP, "resume")
        os.makedirs(os.path.join(d, "out"), exist_ok=True)
        for n in ("a", "b"):
            wr(os.path.join(d, n + ".txt"), "contenu " + n)
        wr(os.path.join(d, "out", "a.md"), "déjà fait")
        call, calls = fake_chat()
        with mock.patch.object(m, "_chat_call", call):
            res = json.loads(m.process_files({"instruction": "résume", "files": [os.path.join(d, "*.txt")],
                                              "output_dir": os.path.join(d, "out"), "skip_existing": True}))
        self.assertEqual(res["skipped_existing"], 1)
        self.assertEqual(len(calls), 1)
        self.assertIn("contenu b", calls[0]["prompt"])


# ------------------------------------------------------------------ prix
class TestPrices(Base):
    def test_learn_price_records_change(self):
        m._learn_price("deepseek-flash", {"modelDetail": {"creditMetadata": {"INPUT": 0.3, "OUTPUT": 9.9}}})
        data = json.loads(rd(m.PRICES_PATH))
        self.assertEqual(data["models"]["deepseek-flash"]["out"], 9.9)
        self.assertEqual(data["changes"][-1]["model"], "deepseek-flash")

    def test_guide_uses_real_prices(self):
        g = m._model_guide()
        self.assertIn("us.anthropic.claude-haiku-5-5 (1,65", g)
        self.assertNotIn("(?", g)


# ------------------------------------------------------------------ protocole MCP
class TestProtocol(Base):
    def test_tools_list(self):
        out = io.BytesIO()
        with mock.patch.object(m.sys, "stdout", mock.Mock(buffer=out)):
            m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = json.loads(out.getvalue())["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertIn("onemin_refresh_prices", names)
        for t in tools:
            self.assertEqual(t["inputSchema"]["type"], "object")


if __name__ == "__main__":
    unittest.main()
