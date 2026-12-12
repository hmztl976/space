import unittest

from space import is_drive_root, is_immediate_child, normalize_parent_path


class PathUtilTests(unittest.TestCase):
    def test_normalize_drive_root(self) -> None:
        self.assertEqual(normalize_parent_path("D:"), "D:\\")
        self.assertEqual(normalize_parent_path("D:\\"), "D:\\")

    def test_is_drive_root(self) -> None:
        self.assertTrue(is_drive_root("D:\\"))
        self.assertFalse(is_drive_root("D:\\Qt"))

    def test_immediate_child(self) -> None:
        self.assertTrue(is_immediate_child("D:\\Qt", "D:\\Qt\\6.8.3"))
        self.assertFalse(is_immediate_child("D:\\Qt", "D:\\Qt\\6.8.3\\msvc"))
        self.assertFalse(is_immediate_child("D:\\Qt", "D:\\Qt"))


if __name__ == "__main__":
    unittest.main()