"""多语言：语言协商、错误文案目录、空间内容语言、检索分词。"""

from __future__ import annotations

import unittest

from server.core import settings as space_settings
from server.core.errors import ApiError
from server.core.i18n import (
    answer_language_rule,
    content_language_rule,
    normalize_locale,
    resolve_locale,
    translate_error,
)
from server.repositories.search_store import keyword_score, tokenize
from server.tests.support import bootstrap, login, make_app, make_config


class LocaleNegotiationTests(unittest.TestCase):
    def test_default_is_zh_cn(self) -> None:
        self.assertEqual(resolve_locale({}, {}), "zh-CN")

    def test_accept_language_order(self) -> None:
        self.assertEqual(resolve_locale({"accept-language": "fr-FR,en;q=0.8"}, {}), "fr-FR")
        self.assertEqual(resolve_locale({"accept-language": "en;q=0.5,es;q=0.9"}, {}), "es-ES")

    def test_chinese_variants(self) -> None:
        self.assertEqual(normalize_locale("zh-Hant"), "zh-TW")
        self.assertEqual(normalize_locale("zh-Hans-CN"), "zh-CN")
        self.assertEqual(resolve_locale({"accept-language": "zh-HK"}, {}), "zh-TW")

    def test_query_overrides_header(self) -> None:
        self.assertEqual(
            resolve_locale({"accept-language": "en-US"}, {"lang": "hi-IN"}), "hi-IN")
        self.assertEqual(resolve_locale({}, {"lang": "xx-YY"}), "zh-CN")


class ErrorCatalogTests(unittest.TestCase):
    def test_known_code_translated(self) -> None:
        self.assertEqual(translate_error("unauthorized", "en-US"), "Authentication required")
        self.assertEqual(translate_error("forbidden", "zh-CN"), "没有权限执行该操作")
        self.assertNotEqual(translate_error("forbidden", "hi-IN"), "没有权限执行该操作")
        self.assertIsNone(translate_error("unknown_code", "en-US"))

    def test_payload_uses_locale_and_falls_back(self) -> None:
        error = ApiError("unauthorized", "需要认证")
        self.assertEqual(error.payload("fr-FR")["message"], translate_error("unauthorized", "fr-FR"))
        self.assertEqual(error.payload()["message"], "需要认证")
        custom = ApiError("custom_code", "自定义")
        self.assertEqual(custom.payload("en-US")["message"], "自定义")
        self.assertEqual(error.payload("en-US")["error"], "unauthorized")


class GenerationRulesTests(unittest.TestCase):
    def test_auto_follows_source(self) -> None:
        self.assertIn("跟随", answer_language_rule("auto"))
        self.assertIn("原文", content_language_rule("auto"))

    def test_explicit_locale(self) -> None:
        self.assertIn("English", answer_language_rule("en-US"))
        self.assertIn("繁體中文", content_language_rule("zh-TW"))
        self.assertEqual(answer_language_rule("bogus"), answer_language_rule("auto"))

    def test_space_language_setting(self) -> None:
        cleaned = space_settings.validate_space_settings({"language": "en-US"})
        self.assertEqual(cleaned["language"], "en-US")
        self.assertEqual(space_settings.validate_space_settings({"language": "auto"})["language"], "auto")
        with self.assertRaises(Exception):
            space_settings.validate_space_settings({"language": "xx-YY"})
        space = {"settings": {"language": "zh-TW"}}
        self.assertEqual(space_settings.space_language(space), "zh-TW")
        self.assertEqual(space_settings.space_language({}), "auto")


class TokenizerTests(unittest.TestCase):
    def test_accent_folding(self) -> None:
        self.assertIn("cafe", tokenize("café")[0])
        self.assertIn("donde", tokenize("Dónde")[0])

    def test_hindi_words(self) -> None:
        tokens, _ = tokenize("स्मृति प्रणाली")
        self.assertIn("स्मृति", tokens)
        self.assertIn("प्रणाली", tokens)

    def test_chinese_bigrams_unchanged(self) -> None:
        tokens, _ = tokenize("中文测试")
        self.assertIn("中文", tokens)
        self.assertIn("测试", tokens)
        self.assertIn("中文测试", tokens)

    def test_keyword_score_matches_accented(self) -> None:
        entry = {"title": "Café", "tags": [], "body": "una nota sobre café", "uri": "user/u1/a.md"}
        tokens, phrase = tokenize("cafe")
        self.assertGreater(keyword_score(entry, tokens, phrase), 0)
        tokens, phrase = tokenize("café")
        self.assertGreater(keyword_score(entry, tokens, phrase), 0)


class ApiLocaleTests(unittest.TestCase):
    def test_me_locale_roundtrip_and_session(self) -> None:
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = make_config(tmp.name)
        bootstrap(config)
        client = make_app(config)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        login(client)
        response = client.patch("/admin/api/me/locale", json={"locale": "en-US"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["locale"], "en-US")
        session = client.get("/admin/api/auth/session").json()
        self.assertEqual(session["user"]["locale"], "en-US")
        bad = client.patch("/admin/api/me/locale", json={"locale": "xx-YY"})
        self.assertEqual(bad.status_code, 400)

    def test_space_language_roundtrip(self) -> None:
        import tempfile

        from server.repositories import registry

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = make_config(tmp.name)
        bootstrap(config)
        client = make_app(config)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        login(client)
        user = registry.list_users(config["data_dir"])[0]
        spaces = registry.list_spaces(config["data_dir"], user_id=user["id"], view="mine")
        space_id = spaces[0]["id"]
        response = client.patch(f"/admin/api/spaces/{space_id}", json={"settings": {"language": "en-US"}})
        self.assertEqual(response.status_code, 200, response.text)
        detail = client.get(f"/admin/api/spaces/{space_id}").json()
        self.assertEqual(detail["space"]["settings"]["language"], "en-US")
        bad = client.patch(f"/admin/api/spaces/{space_id}", json={"settings": {"language": "xx-YY"}})
        self.assertEqual(bad.status_code, 400)

    def test_error_message_follows_accept_language(self) -> None:
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = make_config(tmp.name)
        bootstrap(config)
        client = make_app(config)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        response = client.get("/admin/api/me", headers={"Accept-Language": "en-US"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "unauthorized")
        self.assertEqual(response.json()["message"], "Authentication required")
        response = client.get("/admin/api/me", headers={"Accept-Language": "zh-CN"})
        self.assertEqual(response.json()["message"], "需要登录认证")


if __name__ == "__main__":
    unittest.main()
