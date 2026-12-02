import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("discord_notify", Path(__file__).parent / "../tools/llm/discord-notify.py")
notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notify)


class DiscordNotificationTest(unittest.TestCase):
    def invoke(self, stage, data):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_text(json.dumps(data))
            with patch.object(sys, "argv", ["notify", stage, str(path)]), patch.object(notify, "send") as sender:
                self.assertEqual(notify.main(), 0)
                return sender.call_args_list

    def test_no_change_no_notification(self):
        self.assertFalse(self.invoke("inventory", {"build":"a","publishedBuild":"a","rows": [], "reused": [], "pending": [], "deferred": []}))

    def test_inventory_only_counts(self):
        messages = self.invoke("inventory", {"build":"b","publishedBuild":"a","rows": [{"record": {"baseline": None, "en": "PRIVATE"}}, {"record": {"baseline": {}}}], "reused": [], "pending": [1], "deferred": [1]})
        self.assertEqual(len(messages), 1)
        self.assertNotIn("PRIVATE", str(messages))
        self.assertIn("신규 1개 / 원문 변경 1개", str(messages))

    def test_review_counts(self):
        messages = self.invoke("review", {"original": 3, "recovered": 1, "verified": 4, "total": 5})
        self.assertFalse(messages)

    def test_unchanged_build_with_pending_work_is_silent(self):
        self.assertFalse(self.invoke("inventory", {"build":"a","publishedBuild":"a","rows":[{"record":{"baseline":None}}],"reused":[],"pending":[1],"deferred":[]}))

    def test_new_build_without_translation_work_is_notified(self):
        messages=self.invoke("inventory", {"build":"b","publishedBuild":"a","rows":[],"reused":[],"pending":[],"deferred":[]})
        self.assertEqual(len(messages),1)

    def test_partial_recovered_publication(self):
        with patch.object(sys,"argv",["notify","publication","true","true"]),patch.object(notify,"send") as sender:
            self.assertEqual(notify.main(),0)
            self.assertIn("부분",sender.call_args.args[0])
            self.assertIn("복구",sender.call_args.args[1])

    def test_empty_review_no_notification(self):
        self.assertFalse(self.invoke("review", {"original": 0, "recovered": 0, "verified": 0, "total": 0}))

    def test_invalid_url_no_request(self):
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": "https://example.org/secret"}), patch.object(notify.urllib.request, "build_opener") as opener:
            self.assertFalse(notify.send("test", "test"))
            opener.assert_not_called()

    def test_post_no_mentions_and_report_link(self):
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/123/secret", "GITHUB_REPOSITORY": "si0dev/RO-Survivors-Korean", "GITHUB_RUN_ID": "123"}), patch.object(notify.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.status = 200
            self.assertTrue(notify.send("test", "test"))
            request = opener.return_value.open.call_args.args[0]
            data = json.loads(request.data)
            self.assertEqual(data["allowed_mentions"], {"parse": []})
            self.assertIn("/actions/runs/123", data["content"])

    def test_only_intervention_and_explicit_test_mention_admin(self):
        env = {"DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/123/secret",
               "GITHUB_REPOSITORY": "si0dev/RO-Survivors-Korean", "GITHUB_RUN_ID": "123"}
        cases = [
            (["manual-review", "6"], True),
            (["failure", "gpu-fallback-exhausted"], True),
            (["failure", "translation-publication"], True),
            (["publication", "true", "false"], False),
            (["publication", "false", "false"], False),
            (["test"], True),
        ]
        for args, mention in cases:
            with self.subTest(args=args), patch.dict(os.environ, env), patch.object(sys, "argv", ["notify", *args]), patch.object(notify.urllib.request, "build_opener") as opener:
                opener.return_value.open.return_value.__enter__.return_value.status = 200
                self.assertEqual(notify.main(), 0)
                data = json.loads(opener.return_value.open.call_args.args[0].data)
                expected = {"parse": []}
                if mention:
                    expected["users"] = [notify.ADMIN_USER_ID]
                self.assertEqual(data["allowed_mentions"], expected)
                self.assertEqual(data["content"].startswith(f"<@{notify.ADMIN_USER_ID}>\n"), mention)

    def test_network_failure_is_nonfatal(self):
        with patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/123/secret", "GITHUB_REPOSITORY": "si0dev/RO-Survivors-Korean", "GITHUB_RUN_ID": "123"}), patch.object(notify.urllib.request, "build_opener") as opener:
            opener.return_value.open.side_effect = OSError("secret")
            self.assertFalse(notify.send("test", "test"))


if __name__ == "__main__":
    unittest.main()
