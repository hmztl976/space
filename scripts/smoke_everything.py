import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from space import EverythingClient, EverythingError, folder_parent_query, normalize_parent_path


def _timed(label: str, fn) -> float:
    t0 = time.perf_counter()
    fn()
    elapsed = time.perf_counter() - t0
    print(f"  {label}: {elapsed:.3f}s", flush=True)
    return elapsed


def main() -> None:
    try:
        client = EverythingClient()
    except EverythingError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)

    client.ping()
    parent = "C:\\"
    parent_norm = normalize_parent_path(parent)

    print("native scan: required (loaded)", flush=True)
    total_scan = 0.0
    total_folder = 0.0
    total_merge = 0.0

    with client._lock:  # noqa: SLF001
        def do_scan() -> None:
            nonlocal total_scan
            scan = client._scan_under_parent_unlocked(parent_norm)  # noqa: SLF001
            client.last_scan = scan

        total_scan = _timed("scan_under_parent", do_scan)
        scan = client.last_scan
        assert scan is not None

        def do_folder_query() -> None:
            client._query_to_nodes_unlocked(  # noqa: SLF001
                folder_parent_query(parent_norm), is_folder=True
            )

        total_folder = _timed("folder_parent_query", do_folder_query)

        def do_merge() -> None:
            folders = client._query_to_nodes_unlocked(  # noqa: SLF001
                folder_parent_query(parent_norm), is_folder=True
            )
            for node in folders:
                _ = scan.folder_buckets.get(
                    os.path.normcase(node.full_path.rstrip("\\")), 0
                )

        total_merge = _timed("merge_buckets", do_merge)

    items = client.list_children_raw(parent_norm)
    win = next((n for n in items if n.name.lower() == "windows"), None)
    users = next((n for n in items if n.name.lower() == "users"), None)
    print("merged children", len(items))
    print("Windows", win.size_bytes if win else None)
    print("Users", users.size_bytes if users else None)
    print("cached C:\\ total", client.folder_size_bytes(parent))
    print(
        f"total (scan+folder+merge) ~ {total_scan + total_folder + total_merge:.3f}s "
        f"(list_children_raw 含完整路径，未单独计时)"
    )


if __name__ == "__main__":
    main()