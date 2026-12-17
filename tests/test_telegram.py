import unittest

from app.telegram import split_message


class TelegramTests(unittest.TestCase):
    def test_long_digest_is_split_without_loss(self):
        text = "\n\n".join(f"Абзац {index} " + "текст " * 200 for index in range(12))
        chunks = split_message(text, 1000)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 1000 for chunk in chunks))
        for index in range(12):
            self.assertIn(f"Абзац {index}", "\n".join(chunks))


if __name__ == "__main__":
    unittest.main()
