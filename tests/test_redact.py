"""Common developer secrets never reach the local file."""

import unittest

from shade.records import redact


class RedactTest(unittest.TestCase):
    def test_common_secrets_are_hidden(self):
        for secret in (
            "github_pat_" + "11ABCDE" * 8,
            "npm_" + "aB3d" * 9,
            "sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc",
            "whsec_" + "4eC39HqLyjWDarjt",
            "AIza" + "SyA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEabc123\n-----END RSA PRIVATE KEY-----",
        ):
            self.assertNotIn(secret[-12:], redact("use " + secret))
        self.assertNotIn("hunter2", redact("postgres://admin:hunter2@db.corp.io/prod"))
        self.assertNotIn("Tr0ub4dor", redact("the password is Tr0ub4dor&3"))

    def test_ordinary_text_is_kept(self):
        for text in ("open http://localhost:5181/a", "the password field is too small", "sk_test is a prefix"):
            self.assertEqual(redact(text), text)
