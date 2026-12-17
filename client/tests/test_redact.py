import unittest

from agov.redact import redact


class RedactTests(unittest.TestCase):
    def test_secrets_are_removed(self):
        cases = {
            "export AWS_KEY=AKIAIOSFODNN7EXAMPLE": "AKIAIOSFODNN7EXAMPLE",
            "token ghp_abcdefghijklmnopqrstuvwxyz0123456789": "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
            "curl -H 'Authorization: Bearer abcdef0123456789abcdef'": "abcdef0123456789abcdef",
            "DB_PASSWORD=hunter2hunter2": "hunter2hunter2",
            "api_key: \"s3cr3tvalue99\"": "s3cr3tvalue99",
            "psql postgres://app:p4ssw0rd@db.internal/app": "p4ssw0rd",
            "card 4111 1111 1111 1111 declined": "4111 1111 1111 1111",
            "pan=5555555555554444": "5555555555554444",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----": "MIIabc",
            "sk-abcdefghijklmnopqrstuvwx": "sk-abcdefghijklmnopqrstuvwx",
        }
        for text, secret in cases.items():
            with self.subTest(text=text):
                cleaned = redact(text)
                self.assertNotIn(secret, cleaned)
                self.assertIn("[REDACTED", cleaned)

    def test_ordinary_text_is_left_alone(self):
        for text in [
            "git push origin main",
            "order 1234567890123456 shipped",  # 16 digits, fails the Luhn check
            "python manage.py migrate payments 0042",
            "version 1.2.3 released 2026-12-17",
            "",
        ]:
            with self.subTest(text=text):
                self.assertEqual(redact(text), text)


if __name__ == "__main__":
    unittest.main()
