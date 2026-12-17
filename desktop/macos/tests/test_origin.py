import unittest

from origin import normalized_origin, settings


class OriginTests(unittest.TestCase):
    def test_origins(self):
        for value, expected in [
            ("http://192.168.1.105:8000", "http://192.168.1.105:8000"),
            ("HTTP://DEVFLOW.LAN:80/", "http://devflow.lan"),
            ("http://localhost:18739", "http://localhost:18739"),
            ("https://team.example.org:443/", "https://team.example.org"),
            ("https://team.example.org:9443", "https://team.example.org:9443"),
        ]:
            with self.subTest(value=value):
                self.assertEqual(normalized_origin(value), expected)

    def test_invalid_origins(self):
        for value in [
            "file:///tmp/DevFlow", "http://user:password@host", "http://host/tasks",
            "http://host/?key=x", "http://host/#fake", "http://host:0", "http://host:65536",
            "http://127.1", "http://2130706433", "http://0x7f000001", "https://one..two",
            "http://-bad.lan", "http://host//",
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalized_origin(value)

    def test_ats(self):
        http = settings("http://192.168.1.105:8000")["NSAppTransportSecurity"]
        https = settings("https://devflow.example.org")["NSAppTransportSecurity"]
        self.assertTrue(http["NSAllowsArbitraryLoadsInWebContent"])
        self.assertNotIn("NSAllowsArbitraryLoadsInWebContent", https)
        self.assertNotIn("NSAllowsArbitraryLoads", http)


if __name__ == "__main__":
    unittest.main()
