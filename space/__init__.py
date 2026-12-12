"""Disk space analyzer using Everything SDK (single-module package)."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from collections import OrderedDict, defaultdict
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# --- models.py ---

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class SpaceNode:
    name: str
    full_path: str
    size_bytes: int
    is_folder: bool
    is_synthetic: bool = False
    tail: tuple[SpaceNode, ...] = field(default_factory=tuple)

    @staticmethod
    def other_files(parent_path: str, tail: list[SpaceNode]) -> SpaceNode:
        total = sum(n.size_bytes for n in tail)
        return SpaceNode(
            name=f"Other 文件 (共 {len(tail)} 项)",
            full_path=f"{parent_path}\0OTHER",
            size_bytes=total,
            is_folder=True,
            is_synthetic=True,
            tail=tuple(tail),
        )


@dataclass(frozen=True, slots=True)
class AggregatePolicy:
    top_n: int = 20
    min_percent: float = 0.0
    show_all: bool = False


@dataclass(frozen=True, slots=True)
class AggregateResult:
    display_items: tuple[SpaceNode, ...]
    parent_total_bytes: int

# --- format_util.py ---

def format_bytes(size: int) -> str:
    if size < 0:
        return "—"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    unit = 0
    while value >= 1024.0 and unit < len(units) - 1:
        value /= 1024.0
        unit += 1
    if unit == 0:
        return f"{int(value)} {units[unit]}"
    return f"{value:.2f} {units[unit]}"


def format_percent(part: int, whole: int) -> str:
    if whole <= 0 or part < 0:
        return "—"
    return f"{100.0 * part / whole:.2f}%"

# --- folder_size.py ---

import os
from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ScanResult:
    total_bytes: int
    file_count: int
    folder_buckets: dict[str, int]
    direct_files: list[tuple[str, int]]


def _parent_prefix(parent_prefix: str) -> str:
    if not parent_prefix.endswith("\\"):
        parent_prefix += "\\"
    return parent_prefix


def rest_under_parent(parent_prefix: str, full_path: str) -> str | None:
    """Case-insensitive prefix strip; returns remainder or None."""
    prefix = _parent_prefix(parent_prefix)
    if not full_path.lower().startswith(prefix.lower()):
        return None
    return full_path[len(prefix) :]


def child_folder_path(parent_prefix: str, first_segment: str) -> str:
    parent_trim = _parent_prefix(parent_prefix).rstrip("\\")
    return os.path.normpath(parent_trim + "\\" + first_segment)


def bucket_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path.rstrip("\\")))


def scan_indexed_files(parent_prefix: str, indexed_files: list[tuple[str, int]]) -> ScanResult:
    """
    Single pass: total bytes, per immediate-child-folder buckets, direct files.
    Prefix rules align with native/space_scan.c.
    """
    prefix = _parent_prefix(parent_prefix)
    buckets: dict[str, int] = defaultdict(int)
    direct: list[tuple[str, int]] = []
    total = 0
    file_count = 0

    for full_path, size in indexed_files:
        file_count += 1
        if size < 0:
            size = 0
        total += size
        rest = rest_under_parent(prefix, full_path)
        if rest is None:
            continue
        if "\\" not in rest:
            direct.append((full_path, size))
            continue
        segment = rest.split("\\", 1)[0]
        if not segment:
            continue
        child = child_folder_path(prefix, segment)
        buckets[bucket_key(child)] += size

    return ScanResult(
        total_bytes=total,
        file_count=file_count,
        folder_buckets=dict(buckets),
        direct_files=direct,
    )


def bucket_immediate_child_folder_sizes(
    parent_prefix: str,
    indexed_files: list[tuple[str, int]],
) -> dict[str, int]:
    return scan_indexed_files(parent_prefix, indexed_files).folder_buckets


def sum_file_sizes(indexed_files: list[tuple[str, int]]) -> int:
    total = 0
    for _path, size in indexed_files:
        if size > 0:
            total += size
    return total

# --- path_util.py ---

import os


def is_drive_root(directory_path: str) -> bool:
    parent = normalize_parent_path(directory_path).rstrip("\\")
    return len(parent) == 2 and parent[1] == ":"


def normalize_parent_path(path: str) -> str:
    """Normalize directory path for Everything parent: queries (trailing backslash)."""
    path = path.strip().strip('"')
    if not path:
        raise ValueError("路径不能为空")
    path = os.path.normpath(path)
    if len(path) == 2 and path[1] == ":":
        return path + "\\"
    if not path.endswith("\\"):
        path += "\\"
    return path


def is_immediate_child(parent_directory: str, child_path: str) -> bool:
    parent = os.path.normpath(normalize_parent_path(parent_directory).rstrip("\\"))
    child = os.path.normpath(child_path.rstrip("\\"))
    parent_key = os.path.normcase(parent)
    child_key = os.path.normcase(child)
    if child_key == parent_key:
        return False
    prefix = parent_key + os.sep
    if not child_key.startswith(prefix):
        return False
    rest = child_key[len(prefix) :]
    return bool(rest) and "\\" not in rest


def should_exclude_child(parent_directory: str, child_path: str) -> bool:
    """
    Drop reparse/junction traps (e.g. Qt msvc kit folder named 'D' -> D:\\)
  that duplicate the drive tree in the UI.
    """
    if not is_immediate_child(parent_directory, child_path):
        return True
    parent_norm = os.path.normpath(normalize_parent_path(parent_directory).rstrip("\\"))
    child_norm = os.path.normpath(child_path.rstrip("\\"))
    if is_drive_root(parent_norm):
        return False
    try:
        real_parent = os.path.realpath(parent_norm)
        real_child = os.path.realpath(child_norm)
    except OSError:
        return False
    if is_drive_root(real_child):
        return True
    try:
        if os.path.normcase(os.path.commonpath([real_parent, real_child])) != os.path.normcase(
            real_parent
        ):
            return True
        rel = os.path.relpath(real_child, real_parent)
    except ValueError:
        return True
    return rel.startswith("..")


def parent_search_query(directory_path: str) -> str:
    parent = normalize_parent_path(directory_path)
    return f'parent:"{parent}"'


def folder_parent_query(directory_path: str) -> str:
    parent = normalize_parent_path(directory_path)
    return f'folder:parent:"{parent}"'


def file_parent_query(directory_path: str) -> str:
    parent = normalize_parent_path(directory_path)
    return f'file:parent:"{parent}"'


def folder_exact_query(directory_path: str) -> str:
    parent = normalize_parent_path(directory_path).rstrip("\\")
    return f'folder: count:1 exact:"{parent}"'


def files_under_query(directory_path: str) -> str:
    """All indexed files under directory (recursive); used for app-side folder size sums."""
    parent = normalize_parent_path(directory_path)
    return f'file:"{parent}"'

# --- cache.py ---

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone



@dataclass(slots=True)
class CacheEntry:
    items: tuple[SpaceNode, ...]
    fetched_at: datetime


class QueryCache:
    def __init__(self, max_entries: int = 128) -> None:
        self._max_entries = max_entries
        self._data: OrderedDict[str, CacheEntry] = OrderedDict()

    def get(self, parent_path: str) -> tuple[SpaceNode, ...] | None:
        key = parent_path.lower()
        if key not in self._data:
            return None
        self._data.move_to_end(key)
        return self._data[key].items

    def put(self, parent_path: str, items: list[SpaceNode]) -> None:
        key = parent_path.lower()
        self._data[key] = CacheEntry(
            items=tuple(items),
            fetched_at=datetime.now(timezone.utc),
        )
        self._data.move_to_end(key)
        while len(self._data) > self._max_entries:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()

# --- aggregator.py ---

def _partition_files(
    files: list[SpaceNode],
    parent_path: str,
    policy: AggregatePolicy,
    file_total: int,
) -> tuple[list[SpaceNode], list[SpaceNode]]:
    if not files:
        return [], []

    threshold = file_total * policy.min_percent if file_total > 0 else 0
    major: list[SpaceNode] = []
    tail: list[SpaceNode] = []
    for index, node in enumerate(files):
        if index < policy.top_n and node.size_bytes >= threshold:
            major.append(node)
        else:
            tail.append(node)
    return major, tail


def partition(
    sorted_by_size_desc: list[SpaceNode],
    parent_path: str,
    policy: AggregatePolicy,
    parent_size_hint: int | None = None,
) -> AggregateResult:
    if not sorted_by_size_desc:
        hint = parent_size_hint or 0
        return AggregateResult((), hint)

    folders = [n for n in sorted_by_size_desc if n.is_folder]
    files = [n for n in sorted_by_size_desc if not n.is_folder]
    folders.sort(key=lambda n: n.size_bytes, reverse=True)
    files.sort(key=lambda n: n.size_bytes, reverse=True)

    sum_all = sum(n.size_bytes for n in sorted_by_size_desc)
    display_total = sum_all
    if parent_size_hint is not None:
        display_total = max(display_total, parent_size_hint)

    if policy.show_all:
        merged = folders + files
        merged.sort(key=lambda n: n.size_bytes, reverse=True)
        return AggregateResult(tuple(merged), display_total)

    file_sum = sum(n.size_bytes for n in files)
    major_files, tail_files = _partition_files(
        files, parent_path, policy, file_sum
    )

    display: list[SpaceNode] = list(folders)
    display.extend(major_files)
    if tail_files:
        display.append(SpaceNode.other_files(parent_path, tail_files))
    display.sort(key=lambda n: n.size_bytes, reverse=True)

    return AggregateResult(tuple(display), display_total)

# --- disk_free.py ---

import ctypes
from ctypes import wintypes


class _ULARGE_INTEGER(ctypes.Structure):
    _fields_ = [("QuadPart", ctypes.c_ulonglong)]


def disk_free_bytes(root_path: str) -> tuple[int, int, int] | None:
    """Return (total_bytes, free_bytes, available_bytes) for the drive of root_path."""
    if len(root_path) < 2 or root_path[1] != ":":
        return None
    drive = root_path[:2] + "\\"
    free = _ULARGE_INTEGER()
    total = _ULARGE_INTEGER()
    available = _ULARGE_INTEGER()
    ok = ctypes.windll.kernel32.GetDiskFreeSpaceExW(
        wintypes.LPCWSTR(drive),
        ctypes.byref(free),
        ctypes.byref(total),
        ctypes.byref(available),
    )
    if not ok:
        return None
    return total.QuadPart, free.QuadPart, available.QuadPart


def list_logical_drives() -> list[str]:
    """Return available logical drives as ``X:\\`` paths, sorted."""
    buf = ctypes.create_unicode_buffer(512)
    length = ctypes.windll.kernel32.GetLogicalDriveStringsW(len(buf), buf)
    if length == 0 or length > len(buf):
        return []
    drives: list[str] = []
    start = 0
    while start < length - 1:
        end = start
        while end < length and buf[end] != "\0":
            end += 1
        if end > start:
            drives.append(buf[start:end])
        start = end + 1
    drives.sort(key=lambda d: d.upper())
    return drives

# --- everything_client.py ---

_NATIVE_BUILD_HINT = (
    "未找到 C 扩展 space._space_native。请在项目根目录执行："
    ".\\scripts\\build_native.ps1"
)

_native_ext = None

EVERYTHING_ERROR_IPC = 2

EVERYTHING_REQUEST_FILE_NAME = 0x00000001
EVERYTHING_REQUEST_PATH = 0x00000002
EVERYTHING_REQUEST_SIZE = 0x00000010

EVERYTHING_SORT_SIZE_DESCENDING = 6
EVERYTHING_MAX_RESULTS = 0xFFFFFFFF


class EverythingError(RuntimeError):
    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


def _dll_path() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).parent
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "libs" / "Everything64.dll"


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path.rstrip("\\")))


def merge_listing_children(
    parent_trim: str,
    folders: list[SpaceNode],
    scan: ScanResult,
    direct_parent_files: list[SpaceNode],
) -> list[SpaceNode]:
    """Merge folder buckets, C direct_files, and file:parent query (union by path)."""
    merged: dict[str, SpaceNode] = {}

    for node in folders:
        if should_exclude_child(parent_trim, node.full_path):
            continue
        key = _path_key(node.full_path)
        size_bytes = scan.folder_buckets.get(key, 0)
        merged[key] = SpaceNode(
            name=node.name,
            full_path=node.full_path,
            size_bytes=size_bytes,
            is_folder=True,
        )

    def upsert_file(full_path: str, size_bytes: int, name: str | None = None) -> None:
        if should_exclude_child(parent_trim, full_path):
            return
        key = _path_key(full_path)
        existing = merged.get(key)
        if existing is not None and existing.is_folder:
            return
        prev_size = existing.size_bytes if existing is not None else 0
        sz = max(size_bytes, prev_size)
        merged[key] = SpaceNode(
            name=name or os.path.basename(full_path.rstrip("\\")),
            full_path=full_path,
            size_bytes=sz,
            is_folder=False,
        )

    for full_path, size in scan.direct_files:
        upsert_file(full_path, size)

    for node in direct_parent_files:
        upsert_file(node.full_path, node.size_bytes, node.name)

    items = list(merged.values())
    items.sort(key=lambda n: n.size_bytes, reverse=True)
    return items


def _native_dict_to_scan(raw: dict) -> ScanResult:
    buckets = {str(k): int(v) for k, v in raw["folder_buckets"].items()}
    direct = [(str(p), int(s)) for p, s in raw["direct_files"]]
    return ScanResult(
        total_bytes=int(raw["total_bytes"]),
        file_count=int(raw["file_count"]),
        folder_buckets=buckets,
        direct_files=direct,
    )


def _load_native_module():
    global _native_ext
    if _native_ext is not None:
        return _native_ext
    try:
        from space import _space_native as native_mod
    except ImportError as exc:
        raise EverythingError(f"{_NATIVE_BUILD_HINT}\n详情: {exc}") from exc
    _native_ext = native_mod
    return _native_ext


class EverythingClient:
    def __init__(self, dll_path: Path | None = None) -> None:
        path = dll_path or _dll_path()
        if not path.is_file():
            raise EverythingError(
                f"未找到 Everything64.dll，请将 SDK 中的 DLL 放到：{path.parent}"
            )
        os.add_dll_directory(str(path.parent))
        self._dll = ctypes.WinDLL(str(path))
        self._lock = threading.Lock()
        self._tree_total_cache: dict[str, int] = {}
        self.last_scan: ScanResult | None = None

        self._dll.Everything_SetSearchW.argtypes = [wintypes.LPCWSTR]
        self._dll.Everything_SetRequestFlags.argtypes = [wintypes.DWORD]
        self._dll.Everything_SetSort.argtypes = [wintypes.DWORD]
        self._dll.Everything_SetMax.argtypes = [wintypes.DWORD]
        self._dll.Everything_QueryW.argtypes = [wintypes.BOOL]
        self._dll.Everything_QueryW.restype = wintypes.BOOL
        self._dll.Everything_GetLastError.restype = wintypes.DWORD
        self._dll.Everything_GetNumResults.restype = wintypes.DWORD
        self._dll.Everything_GetResultFullPathNameW.argtypes = [
            wintypes.DWORD,
            wintypes.LPWSTR,
            wintypes.DWORD,
        ]
        self._dll.Everything_GetResultSize.argtypes = [
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_longlong),
        ]
        self._dll.Everything_GetResultSize.restype = wintypes.BOOL
        _load_native_module()

    @property
    def has_native_scan(self) -> bool:
        return True

    def _query_list_unlocked(self, search: str) -> None:
        self._dll.Everything_Reset()
        self._dll.Everything_SetSearchW(search)
        flags = (
            EVERYTHING_REQUEST_FILE_NAME
            | EVERYTHING_REQUEST_PATH
            | EVERYTHING_REQUEST_SIZE
        )
        self._dll.Everything_SetRequestFlags(flags)
        self._dll.Everything_SetSort(EVERYTHING_SORT_SIZE_DESCENDING)
        self._dll.Everything_SetMax(EVERYTHING_MAX_RESULTS)
        if not self._dll.Everything_QueryW(True):
            err = int(self._dll.Everything_GetLastError())
            if err == EVERYTHING_ERROR_IPC:
                raise EverythingError(
                    "无法连接 Everything，请先启动 Everything 并确保 IPC 可用。",
                    err,
                )
            raise EverythingError(f"Everything 查询失败，错误码：{err}", err)

    def _result_full_path(self, index: int) -> str:
        buf = ctypes.create_unicode_buffer(32_768)
        self._dll.Everything_GetResultFullPathNameW(index, buf, len(buf))
        return buf.value

    def _scan_under_parent_unlocked(
        self, parent_norm: str, child_paths: list[str] | None = None
    ) -> ScanResult:
        native_mod = _load_native_module()
        if child_paths:
            raw = native_mod.scan_under_parent(parent_norm, child_paths=child_paths)
        else:
            raw = native_mod.scan_under_parent(parent_norm)
        return _native_dict_to_scan(raw)

    @staticmethod
    def _folder_sizes_from_index(folders: list[SpaceNode]) -> bool:
        return any(n.size_bytes > 0 for n in folders)

    @staticmethod
    def _scan_from_indexed_folder_sizes(
        folders: list[SpaceNode], direct_files: list[SpaceNode]
    ) -> ScanResult:
        buckets = {_path_key(f.full_path): f.size_bytes for f in folders}
        direct = [(n.full_path, n.size_bytes) for n in direct_files]
        total = sum(buckets.values()) + sum(s for _, s in direct)
        return ScanResult(
            total_bytes=total,
            file_count=0,
            folder_buckets=buckets,
            direct_files=direct,
        )

    def _query_to_nodes_unlocked(self, search: str, *, is_folder: bool) -> list[SpaceNode]:
        self._query_list_unlocked(search)
        count = int(self._dll.Everything_GetNumResults())
        items: list[SpaceNode] = []
        for i in range(count):
            full_path = self._result_full_path(i)
            size = ctypes.c_longlong()
            if not self._dll.Everything_GetResultSize(i, ctypes.byref(size)):
                size.value = 0
            sz = int(size.value)
            if sz < 0:
                sz = 0
            name = os.path.basename(full_path.rstrip("\\"))
            items.append(
                SpaceNode(
                    name=name,
                    full_path=full_path,
                    size_bytes=sz,
                    is_folder=is_folder,
                )
            )
        self._dll.Everything_Reset()
        return items

    def _filter_child_nodes(
        self, parent_norm: str, nodes: list[SpaceNode]
    ) -> list[SpaceNode]:
        parent_trim = parent_norm.rstrip("\\")
        return [
            n
            for n in nodes
            if not should_exclude_child(parent_trim, n.full_path)
        ]

    def list_child_folders_fast(self, directory_path: str) -> list[SpaceNode]:
        with self._lock:
            parent_norm = normalize_parent_path(directory_path)
            folders = self._query_to_nodes_unlocked(
                folder_parent_query(parent_norm), is_folder=True
            )
            folders = self._filter_child_nodes(parent_norm, folders)
            folders.sort(key=lambda n: n.name.lower())
            return folders

    def list_children_raw(
        self,
        directory_path: str,
        *,
        known_folders: list[SpaceNode] | None = None,
    ) -> list[SpaceNode]:
        with self._lock:
            parent_norm = normalize_parent_path(directory_path)
            if known_folders is not None:
                folders = known_folders
            else:
                folders = self._query_to_nodes_unlocked(
                    folder_parent_query(parent_norm), is_folder=True
                )

            child_paths = [f.full_path for f in folders]
            direct_parent_files: list[SpaceNode] | None = None
            if is_drive_root(parent_norm) and self._folder_sizes_from_index(folders):
                direct_parent_files = self._query_to_nodes_unlocked(
                    file_parent_query(parent_norm), is_folder=False
                )
                scan = self._scan_from_indexed_folder_sizes(
                    folders, direct_parent_files
                )
            else:
                scan = self._scan_under_parent_unlocked(
                    parent_norm, child_paths=child_paths or None
                )
                direct_parent_files = self._query_to_nodes_unlocked(
                    file_parent_query(parent_norm), is_folder=False
                )

            self.last_scan = scan
            cache_key = _path_key(parent_norm.rstrip("\\"))
            self._tree_total_cache[cache_key] = scan.total_bytes

            parent_trim = parent_norm.rstrip("\\")
            assert direct_parent_files is not None
            return merge_listing_children(
                parent_trim, folders, scan, direct_parent_files
            )

    def folder_size_bytes(self, directory_path: str) -> int | None:
        key = _path_key(normalize_parent_path(directory_path).rstrip("\\"))
        if key in self._tree_total_cache:
            return self._tree_total_cache[key]
        with self._lock:
            if key in self._tree_total_cache:
                return self._tree_total_cache[key]
            parent_norm = normalize_parent_path(directory_path)
            scan = self._scan_under_parent_unlocked(parent_norm)
            self.last_scan = scan
            self._tree_total_cache[key] = scan.total_bytes
            return scan.total_bytes

    def clear_size_cache(self) -> None:
        self._tree_total_cache.clear()
        self.last_scan = None

    def ping(self) -> None:
        _load_native_module()
        with self._lock:
            self._dll.Everything_Reset()
            self._dll.Everything_SetSearchW("count:1")
            if not self._dll.Everything_QueryW(True):
                err = int(self._dll.Everything_GetLastError())
                raise EverythingError("Everything 未响应。", err)
            self._dll.Everything_Reset()

# --- listing_service.py ---

class DirectoryListingService:
    def __init__(
        self,
        client: EverythingClient | None = None,
        cache: QueryCache | None = None,
    ) -> None:
        self._client = client or EverythingClient()
        self._cache = cache or QueryCache()

    @property
    def cache(self) -> QueryCache:
        return self._cache

    @property
    def last_scan(self) -> ScanResult | None:
        return self._client.last_scan

    @property
    def has_native_scan(self) -> bool:
        return self._client.has_native_scan

    def list_child_folders_fast(self, directory_path: str) -> list[SpaceNode]:
        parent_norm = normalize_parent_path(directory_path)
        return self._client.list_child_folders_fast(parent_norm)

    def list_children_raw(
        self,
        directory_path: str,
        *,
        use_cache: bool = True,
        known_folders: list[SpaceNode] | None = None,
    ) -> list[SpaceNode]:
        parent_norm = normalize_parent_path(directory_path)
        if use_cache and known_folders is None:
            cached = self._cache.get(parent_norm)
            if cached is not None:
                return list(cached)
        items = self._client.list_children_raw(
            parent_norm, known_folders=known_folders
        )
        if use_cache:
            self._cache.put(parent_norm, items)
        return items

    def folder_size_bytes(self, directory_path: str) -> int | None:
        return self._client.folder_size_bytes(directory_path)

    def ensure_everything(self) -> None:
        self._client.ping()

    def clear_caches(self) -> None:
        self._cache.clear()
        self._client.clear_size_cache()
__all__ = [
    "AggregatePolicy",
    "AggregateResult",
    "CacheEntry",
    "DirectoryListingService",
    "EverythingClient",
    "EverythingError",
    "QueryCache",
    "ScanResult",
    "SpaceNode",
    "bucket_immediate_child_folder_sizes",
    "bucket_key",
    "child_folder_path",
    "disk_free_bytes",
    "file_parent_query",
    "files_under_query",
    "folder_exact_query",
    "folder_parent_query",
    "format_bytes",
    "format_percent",
    "is_drive_root",
    "is_immediate_child",
    "list_logical_drives",
    "merge_listing_children",
    "normalize_parent_path",
    "parent_search_query",
    "partition",
    "rest_under_parent",
    "scan_indexed_files",
    "should_exclude_child",
    "sum_file_sizes",
]
