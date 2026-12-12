# Space Analyzer

借助 [Everything SDK](https://www.voidtools.com/zh-cn/support/everything/sdk/) 按目录懒加载磁盘占用，UI 为 TreeList：每层显示**直接子文件夹**、**Top N 大文件**，其余小文件合并为 **Other 文件**。

根路径在工具栏通过**盘符下拉**选择（`C:\`、`D:\` …）。

## 前提

1. 已安装并**正在运行** [Everything](https://www.voidtools.com/)（需 1.4.1+，并开启索引目标盘符）。
2. **文件夹占用**由本程序在应用侧汇总：对当前目录执行一次 `file:"路径\"` 索引查询，将该路径下所有**已索引文件**的大小按直接子文件夹分桶累加，**无需**在 Everything 里开启“文件夹大小”索引选项。
3. **盘符根目录（如 `C:\`）要在 1 分钟内完成统计**：须在 Everything 中开启 **索引 → 索引文件夹大小**（1.4.1+）。开启后程序用索引中的文件夹大小 + 根目录直接文件查询，无需全盘 `file:"C:\"` 枚举。
4. **C 扩展（必需）**：须先编译原生分桶模块，否则程序无法启动：

```powershell
cd path\to\space
.\scripts\build_native.ps1
```

生成 `space\_space_native*.pyd`。Everything 查询使用**全局锁**，避免多线程并发导致一级目录大小为 0。
5. Python 3.10+（使用标准库 `tkinter`，无额外 pip 依赖）。

## 运行

```powershell
cd path\to\space
python app.py
```

## 便携拷贝（目标机已有同版本 Python）

逻辑集中在单个模块 [`space/__init__.py`](space/__init__.py)。最少拷贝：

- `app.py`
- `space/__init__.py`
- `space/_space_native*.pyd`（须与目标机 Python 版本一致，见 `build_native.ps1`）
- `libs/Everything64.dll`

开发/编译仍需要 `native/`、`setup.py` 与 SDK 头文件/导入库（不必提交示例与多架构二进制），不必随便携包分发。

仓库内仅保留运行与链接所需文件：`libs/Everything64.dll`、`libs/Everything-SDK/include/Everything.h`、`libs/Everything-SDK/lib/Everything64.lib`。若缺失，请从官方 [Everything-SDK.zip](https://www.voidtools.com/Everything-SDK.zip) 解压对应路径到 `libs/`（无需整包 `Everything-SDK` 目录）。

## 性能自检

```powershell
python scripts\smoke_everything.py
```

对 `C:\` 分项输出扫描、子文件夹查询与合并耗时（需 Everything 已运行）。

## 测试

```powershell
python -m unittest discover -s tests -v
```

## 说明

- 加载目录时先快速列出子文件夹，再在后台统计占用；直接子文件来自 `file:parent` 查询并与扫描结果合并，确保大文件会出现在树中。
- 可用工具栏调整「文件 Top N」「文件最小%」或勾选「显示全部」。
- 数据来自 Everything 索引，可能与资源管理器实时大小有延迟。
- 状态栏「磁盘可用」来自 Windows API，与索引无关。