import unittest

from space import ScanResult, SpaceNode, merge_listing_children


class MergeListingTests(unittest.TestCase):
    def test_file_parent_union_when_scan_direct_non_empty(self) -> None:
        parent = r"D:\bin"
        folders = [
            SpaceNode(
                name="Debug",
                full_path=r"D:\bin\Debug",
                size_bytes=0,
                is_folder=True,
            )
        ]
        scan = ScanResult(
            total_bytes=100,
            file_count=1,
            folder_buckets={},
            direct_files=[(r"D:\bin\junk", 1)],
        )
        from_parent = [
            SpaceNode(
                name="big.dll",
                full_path=r"D:\bin\big.dll",
                size_bytes=50_000_000,
                is_folder=False,
            ),
            SpaceNode(
                name="small.dll",
                full_path=r"D:\bin\small.dll",
                size_bytes=100,
                is_folder=False,
            ),
        ]
        items = merge_listing_children(parent, folders, scan, from_parent)
        files = [n for n in items if not n.is_folder]
        self.assertEqual(len(files), 3)
        names = {n.name for n in files}
        self.assertIn("big.dll", names)
        self.assertIn("small.dll", names)
        self.assertIn("junk", names)

    def test_larger_size_wins_for_same_path(self) -> None:
        parent = r"D:\x"
        scan = ScanResult(
            total_bytes=10,
            file_count=1,
            folder_buckets={},
            direct_files=[(r"D:\x\a.dll", 100)],
        )
        from_parent = [
            SpaceNode(
                name="a.dll",
                full_path=r"D:\x\a.dll",
                size_bytes=500,
                is_folder=False,
            )
        ]
        items = merge_listing_children(parent, [], scan, from_parent)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].size_bytes, 500)


if __name__ == "__main__":
    unittest.main()