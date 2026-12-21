import os
import tempfile
import unittest

from fortochka.export import export


class ExportTest(unittest.TestCase):
    def test_writes_private_files_and_deletes_removed_clients(self):
        with tempfile.TemporaryDirectory() as root:
            directory = os.path.join(root, "clients")
            export(directory, {"alice": "[Interface]\n", "bob": "[Interface]\n"})
            removed = export(directory, {"alice": "[Interface]\nMTU = 1280\n"})

            self.assertEqual(removed, ["bob"])
            self.assertEqual(os.listdir(directory), ["alice"])
            self.assertEqual(sorted(os.listdir(os.path.join(directory, "alice"))), ["fortochka.conf", "fortochka.png"])
            with open(os.path.join(directory, "alice", "fortochka.conf")) as f:
                self.assertEqual(f.read(), "[Interface]\nMTU = 1280\n")
            with open(os.path.join(directory, "alice", "fortochka.png"), "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
            self.assertEqual(os.stat(directory).st_mode & 0o777, 0o700)
            for name in ("fortochka.conf", "fortochka.png"):
                self.assertEqual(os.stat(os.path.join(directory, "alice", name)).st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
