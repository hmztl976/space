import unittest

from space import AggregatePolicy, SpaceNode, partition


def _file(name: str, size: int) -> SpaceNode:
    return SpaceNode(name=name, full_path=f"C:\\x\\{name}", size_bytes=size, is_folder=False)


def _folder(name: str, size: int) -> SpaceNode:
    return SpaceNode(
        name=name, full_path=f"C:\\{name}", size_bytes=size, is_folder=True
    )


class AggregatorTests(unittest.TestCase):
    def test_empty(self) -> None:
        result = partition([], "C:\\", AggregatePolicy())
        self.assertEqual(result.display_items, ())
        self.assertEqual(result.parent_total_bytes, 0)

    def test_show_all(self) -> None:
        items = [_file("a", 100), _file("b", 50)]
        result = partition(items, "C:\\", AggregatePolicy(show_all=True))
        self.assertEqual(len(result.display_items), 2)
        self.assertEqual(result.parent_total_bytes, 150)

    def test_files_top_n_and_other(self) -> None:
        items = [_file(f"n{i}", 100 - i) for i in range(25)]
        policy = AggregatePolicy(top_n=5, min_percent=0.0)
        result = partition(items, "C:\\parent\\", policy)
        self.assertEqual(len(result.display_items), 6)
        other = [n for n in result.display_items if n.is_synthetic]
        self.assertEqual(len(other), 1)
        self.assertIn("Other 文件", other[0].name)
        self.assertEqual(len(other[0].tail), 20)
        sizes = [n.size_bytes for n in result.display_items]
        self.assertEqual(sizes, sorted(sizes, reverse=True))

    def test_min_percent_moves_small_file_to_other(self) -> None:
        items = [_file("big", 99), _file("small", 1)]
        policy = AggregatePolicy(top_n=20, min_percent=0.05)
        result = partition(items, "C:\\", policy)
        self.assertEqual(len(result.display_items), 2)
        self.assertEqual(result.display_items[0].name, "big")
        self.assertTrue(result.display_items[1].is_synthetic)

    def test_all_folders_always_shown(self) -> None:
        items = [
            _folder("Windows", 50_000_000_000),
            _folder("Users", 30_000_000_000),
            _file("pagefile.sys", 20_000_000_000),
        ] + [_file(f"tiny{i}", 1) for i in range(30)]
        policy = AggregatePolicy(top_n=5, min_percent=0.01)
        result = partition(items, "C:\\", policy)
        names = [n.name for n in result.display_items if not n.is_synthetic]
        self.assertIn("Windows", names)
        self.assertIn("Users", names)
        self.assertIn("pagefile.sys", names)
        self.assertTrue(any(n.is_synthetic for n in result.display_items))

    def test_zero_size_folders_still_listed(self) -> None:
        items = [
            _folder("EmptyDir", 0),
            _file("big.bin", 1000),
        ]
        result = partition(items, "C:\\", AggregatePolicy(top_n=1, min_percent=0.5))
        folder_names = [
            n.name for n in result.display_items if n.is_folder and not n.is_synthetic
        ]
        self.assertEqual(folder_names, ["EmptyDir"])

    def test_parent_size_hint_increases_total(self) -> None:
        items = [_file("a", 100)]
        result = partition(items, "C:\\", AggregatePolicy(show_all=True), parent_size_hint=500)
        self.assertEqual(result.parent_total_bytes, 500)

    def test_display_sorted_by_size_not_folders_first(self) -> None:
        items = [
            _folder("small_dir", 100),
            _file("huge.bin", 5000),
            _folder("big_dir", 3000),
        ]
        result = partition(items, "C:\\", AggregatePolicy(show_all=True))
        names = [n.name for n in result.display_items]
        self.assertEqual(names, ["huge.bin", "big_dir", "small_dir"])


if __name__ == "__main__":
    unittest.main()