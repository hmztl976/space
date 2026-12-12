import os
import unittest

from space import (
    bucket_immediate_child_folder_sizes,
    rest_under_parent,
    scan_indexed_files,
)


class FolderSizeTests(unittest.TestCase):
    def test_rest_under_parent(self) -> None:
        self.assertEqual(
            rest_under_parent("C:\\", "C:\\Windows\\System32\\x.dll"),
            "Windows\\System32\\x.dll",
        )
        self.assertEqual(rest_under_parent("C:\\", "C:\\pagefile.sys"), "pagefile.sys")

    def test_bucket_rolls_up_subtree(self) -> None:
        files = [
            ("C:\\Windows\\a.dll", 100),
            ("C:\\Windows\\System32\\b.dll", 200),
            ("C:\\Users\\u\\c.txt", 50),
            ("C:\\root.txt", 10),
        ]
        scan = scan_indexed_files("C:\\", files)
        self.assertEqual(scan.folder_buckets[os.path.normcase("C:\\Windows")], 300)
        self.assertEqual(scan.folder_buckets[os.path.normcase("C:\\Users")], 50)
        self.assertEqual(len(scan.direct_files), 1)

    def test_legacy_bucket_helper(self) -> None:
        files = [("C:\\Windows\\a.dll", 100)]
        buckets = bucket_immediate_child_folder_sizes("C:\\", files)
        self.assertEqual(buckets[os.path.normcase("C:\\Windows")], 100)


if __name__ == "__main__":
    unittest.main()