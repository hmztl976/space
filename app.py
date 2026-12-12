from __future__ import annotations

import subprocess
import threading
import tkinter as tk
from dataclasses import dataclass
from tkinter import messagebox, ttk

from space import (
    AggregatePolicy,
    DirectoryListingService,
    EverythingError,
    SpaceNode,
    disk_free_bytes,
    format_bytes,
    format_percent,
    is_drive_root,
    list_logical_drives,
    normalize_parent_path,
    partition,
)


@dataclass(slots=True)
class TreeItemState:
    node: SpaceNode
    context_path: str
    parent_total_bytes: int
    children_loaded: bool = False
    sizes_pending: bool = False


class SpaceAnalyzerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Space Analyzer (Everything)")
        self.root.geometry("960x640")

        self._service = DirectoryListingService()
        self._items: dict[str, TreeItemState] = {}
        self._policy = AggregatePolicy()
        self._root_path = ""
        self._loading = False
        self._root_iid = ""
        self._root_total_bytes = 0
        self._load_generation: dict[str, int] = {}

        self._build_ui()
        self._update_status("请先启动 Everything，然后选择根路径并加载。")

    def _build_ui(self) -> None:
        toolbar = ttk.Frame(self.root, padding=4)
        toolbar.pack(fill=tk.X)

        ttk.Label(toolbar, text="根路径:").pack(side=tk.LEFT)
        drives = list_logical_drives() or ["C:\\"]
        default_drive = "C:\\" if "C:\\" in drives else drives[0]
        self.path_var = tk.StringVar(value=default_drive)
        self.path_combo = ttk.Combobox(
            toolbar,
            textvariable=self.path_var,
            values=drives,
            width=10,
            state="readonly",
        )
        self.path_combo.pack(side=tk.LEFT, padx=4)
        ttk.Button(toolbar, text="加载", command=self._on_load).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="刷新", command=self._on_refresh).pack(side=tk.LEFT, padx=2)

        ttk.Label(toolbar, text="文件 Top N").pack(side=tk.LEFT, padx=(12, 0))
        self.top_n_var = tk.IntVar(value=20)
        ttk.Spinbox(
            toolbar, from_=1, to=500, width=5, textvariable=self.top_n_var
        ).pack(side=tk.LEFT)
        ttk.Label(toolbar, text="文件最小%").pack(side=tk.LEFT, padx=(8, 0))
        self.min_pct_var = tk.StringVar(value="0")
        ttk.Entry(toolbar, textvariable=self.min_pct_var, width=5).pack(side=tk.LEFT)
        self.show_all_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            toolbar, text="显示全部", variable=self.show_all_var
        ).pack(side=tk.LEFT, padx=8)

        tree_frame = ttk.Frame(self.root, padding=4)
        tree_frame.pack(fill=tk.BOTH, expand=True)

        self.tree = ttk.Treeview(
            tree_frame,
            columns=("size", "percent"),
            show="tree headings",
            selectmode="browse",
        )
        self.tree.heading("#0", text="名称")
        self.tree.heading("size", text="大小")
        self.tree.heading("percent", text="占根目录")
        self.tree.column("#0", width=420, stretch=True)
        self.tree.column("size", width=120, anchor=tk.E)
        self.tree.column("percent", width=100, anchor=tk.E)

        vsb = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<<TreeviewOpen>>", self._on_tree_open)
        self.tree.bind("<Button-1>", self._on_tree_button1)
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Button-3>", self._on_right_click)

        self.status_var = tk.StringVar()
        ttk.Label(
            self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W
        ).pack(fill=tk.X, side=tk.BOTTOM)

        self._context_menu = tk.Menu(self.root, tearoff=0)
        self._context_menu.add_command(label="在资源管理器中打开", command=self._open_in_explorer)
        self._context_menu.add_command(label="复制路径", command=self._copy_path)

    def _current_policy(self) -> AggregatePolicy:
        try:
            min_pct = float(self.min_pct_var.get()) / 100.0
        except ValueError:
            min_pct = 0.0
        return AggregatePolicy(
            top_n=max(1, int(self.top_n_var.get())),
            min_percent=max(0.0, min_pct),
            show_all=bool(self.show_all_var.get()),
        )

    def _update_status(self, text: str) -> None:
        self.status_var.set(text)

    def _on_load(self) -> None:
        if self._loading:
            return
        try:
            path = normalize_parent_path(self.path_var.get()).rstrip("\\")
        except ValueError as exc:
            messagebox.showerror("路径错误", str(exc))
            return

        self._policy = self._current_policy()
        self._root_path = path
        self._service.clear_caches()
        self._reset_tree()

        root_name = path if len(path) <= 3 else path
        self._root_iid = self._insert_node(
            "",
            SpaceNode(
                name=root_name,
                full_path=path,
                size_bytes=0,
                is_folder=True,
            ),
            context_path=path,
            parent_total_bytes=1,
            with_dummy_child=True,
            percent_dash=True,
        )
        self.tree.item(self._root_iid, open=True)
        self._on_tree_open_for(self._root_iid)

        disk = disk_free_bytes(path)
        if disk:
            _total, free, _avail = disk
            self._update_status(
                f"根路径: {path}  |  磁盘可用(非 Everything): {format_bytes(free)}"
            )
        else:
            self._update_status(f"根路径: {path}")

    def _on_refresh(self) -> None:
        self._policy = self._current_policy()
        self._service.clear_caches()
        if self._root_path:
            self._on_load()

    def _reset_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self._items.clear()
        self._load_generation.clear()
        self._root_iid = ""
        self._root_total_bytes = 0

    def _insert_node(
        self,
        parent_iid: str,
        node: SpaceNode,
        context_path: str,
        parent_total_bytes: int,
        with_dummy_child: bool = False,
        percent_dash: bool = False,
        size_placeholder: str | None = None,
    ) -> str:
        if size_placeholder is not None:
            size_text = size_placeholder
            pct = "—"
        else:
            size_text = format_bytes(node.size_bytes)
            root_total = self._root_total_bytes
            pct = (
                "—"
                if percent_dash
                else format_percent(node.size_bytes, root_total)
            )
        if node.is_synthetic:
            text = f"[Other] {node.name}"
        elif node.is_folder:
            text = f"[文件夹] {node.name}"
        else:
            text = node.name
        iid = self.tree.insert(
            parent_iid,
            tk.END,
            text=text,
            values=(size_text, pct),
        )
        self._items[iid] = TreeItemState(
            node=node,
            context_path=context_path,
            parent_total_bytes=parent_total_bytes,
            children_loaded=False,
        )
        if with_dummy_child and node.is_folder:
            self.tree.insert(iid, tk.END, text="…")
        return iid

    def _on_tree_button1(self, event: tk.Event) -> None:
        row = self.tree.identify_row(event.y)
        if row and row in self._items:
            self.tree.selection_set(row)

    def _on_tree_open(self, _event: tk.Event) -> None:
        sel = self.tree.selection()
        iid = sel[0] if sel else self.tree.focus()
        if iid:
            self._on_tree_open_for(iid)

    def _on_tree_open_for(self, iid: str) -> None:
        state = self._items.get(iid)
        if not state or state.children_loaded or not state.node.is_folder:
            return
        if state.sizes_pending:
            return
        gen = self._load_generation.get(iid, 0) + 1
        self._load_generation[iid] = gen
        self._loading = True
        self._update_status("正在列出子文件夹…")
        threading.Thread(
            target=self._load_children_thread,
            args=(iid, gen),
            daemon=True,
        ).start()

    def _load_stale(self, iid: str, gen: int) -> bool:
        return self._load_generation.get(iid, 0) != gen

    def _load_children_thread(self, iid: str, gen: int) -> None:
        state = self._items.get(iid)
        if not state:
            return
        try:
            self._service.ensure_everything()
            policy = self._current_policy()
            flat_count: int | None = None
            if state.node.is_synthetic:
                children = list(state.node.tail)
                parent_total = state.parent_total_bytes
                if parent_total <= 0:
                    parent_total = sum(c.size_bytes for c in children) or 1
                flat_count = len(children)
                self.root.after(
                    0,
                    lambda ch=children, pt=parent_total, fc=flat_count: self._apply_children(
                        iid, gen, ch, pt, raw_count=fc
                    ),
                )
                return

            folders = self._service.list_child_folders_fast(state.node.full_path)
            if self._load_stale(iid, gen):
                return
            self.root.after(
                0,
                lambda fd=folders: self._apply_folder_skeleton(iid, gen, fd),
            )

            if is_drive_root(state.node.full_path):
                if not any(f.size_bytes > 0 for f in folders):
                    self.root.after(
                        0,
                        lambda: self._update_status(
                            "未检测到 Everything 文件夹大小索引，全盘统计可能较慢。"
                            "建议在 Everything → 索引 → 勾选「索引文件夹大小」后刷新。"
                        ),
                    )
                elif any(f.size_bytes > 0 for f in folders):
                    self.root.after(
                        0,
                        lambda n=len(folders): self._update_status(
                            f"已启用文件夹大小索引，正在汇总 {n} 个顶层项（快速）…"
                        ),
                    )

            raw = self._service.list_children_raw(
                state.node.full_path, known_folders=folders
            )
            if self._load_stale(iid, gen):
                return
            scan = self._service.last_scan
            parent_hint = scan.total_bytes if scan is not None else None
            result = partition(
                raw,
                state.node.full_path,
                policy,
                parent_size_hint=parent_hint,
            )
            children = list(result.display_items)
            parent_total = result.parent_total_bytes
            if scan is not None:
                fc, tb = scan.file_count, scan.total_bytes
                self.root.after(
                    0,
                    lambda: self._update_status(
                        f"已索引文件 {fc} 条，合计 {format_bytes(tb)}，正在应用…"
                    ),
                )
            self.root.after(
                0,
                lambda ch=children, pt=parent_total: self._apply_children(
                    iid, gen, ch, pt, raw_count=None
                ),
            )
        except EverythingError as exc:
            err = str(exc)
            self.root.after(0, lambda: messagebox.showerror("Everything", err))
            self.root.after(0, lambda: self._update_status(err))
            self.root.after(0, lambda: self._clear_pending_load(iid, gen))
        except Exception as exc:  # noqa: BLE001
            err = str(exc)
            self.root.after(0, lambda: messagebox.showerror("错误", err))
            self.root.after(0, lambda: self._update_status(err))
            self.root.after(0, lambda: self._clear_pending_load(iid, gen))
        finally:
            self.root.after(0, lambda: setattr(self, "_loading", False))

    def _clear_pending_load(self, iid: str, gen: int) -> None:
        if self._load_stale(iid, gen):
            return
        state = self._items.get(iid)
        if state:
            state.sizes_pending = False

    def _apply_folder_skeleton(
        self, iid: str, gen: int, folders: list[SpaceNode]
    ) -> None:
        if self._load_stale(iid, gen):
            return
        state = self._items.get(iid)
        if not state:
            return
        for child in self.tree.get_children(iid):
            self._items.pop(child, None)
            self.tree.delete(child)

        ctx = state.node.full_path
        for folder in folders:
            self._insert_node(
                iid,
                folder,
                context_path=ctx,
                parent_total_bytes=1,
                with_dummy_child=True,
                size_placeholder="…",
            )
        state.sizes_pending = True
        self._update_status(
            f"已列出 {len(folders)} 个文件夹，正在统计占用（可能需要一些时间）…"
        )

    def _apply_children(
        self,
        iid: str,
        gen: int,
        children: list[SpaceNode],
        parent_total: int,
        raw_count: int | None = None,
    ) -> None:
        if self._load_stale(iid, gen):
            return
        state = self._items.get(iid)
        if not state:
            return
        for child in self.tree.get_children(iid):
            self._items.pop(child, None)
            self.tree.delete(child)

        if parent_total <= 0:
            parent_total = max((c.size_bytes for c in children), default=1)

        ctx = state.context_path if state.node.is_synthetic else state.node.full_path

        if iid == self._root_iid and parent_total > 0:
            self._root_total_bytes = parent_total

        for child in children:
            self._insert_node(
                iid,
                child,
                context_path=ctx,
                parent_total_bytes=parent_total,
                with_dummy_child=child.is_folder,
            )
        state.children_loaded = True
        state.sizes_pending = False
        state.parent_total_bytes = parent_total

        if iid == self._root_iid and parent_total > 0:
            self.tree.item(
                iid,
                values=(format_bytes(parent_total), "—"),
            )

        folder_n = sum(1 for c in children if c.is_folder and not c.is_synthetic)
        file_n = sum(1 for c in children if not c.is_folder)
        has_other = any(c.is_synthetic for c in children)
        if state.node.is_synthetic and raw_count is None:
            raw_count = len(children)
        msg = (
            f"已加载 {state.node.name}: 显示 {len(children)} 项 "
            f"(文件夹 {folder_n}, 文件 {file_n})"
        )
        if has_other:
            msg += "；小文件已收入 Other 文件"
        if state.node.is_synthetic:
            msg += f"；平铺 {raw_count} 项"
        self._update_status(msg)

    def _selected_state(self) -> TreeItemState | None:
        sel = self.tree.selection()
        if not sel:
            return None
        return self._items.get(sel[0])

    def _on_double_click(self, _event: tk.Event) -> None:
        state = self._selected_state()
        if not state:
            return
        if state.node.is_folder and not state.node.is_synthetic:
            item = self.tree.selection()[0]
            self.tree.item(item, open=True)
            self._on_tree_open_for(item)
        elif not state.node.is_synthetic:
            self._open_in_explorer()

    def _on_right_click(self, event: tk.Event) -> None:
        row = self.tree.identify_row(event.y)
        if row:
            self.tree.selection_set(row)
            self._context_menu.tk_popup(event.x_root, event.y_root)

    def _open_in_explorer(self) -> None:
        state = self._selected_state()
        if not state or state.node.is_synthetic:
            return
        path = state.node.full_path
        if state.node.is_folder:
            subprocess.run(["explorer", path], check=False)
        else:
            subprocess.run(["explorer", "/select,", path], check=False)

    def _copy_path(self) -> None:
        state = self._selected_state()
        if not state or state.node.is_synthetic:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(state.node.full_path)


def main() -> None:
    root = tk.Tk()
    SpaceAnalyzerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()