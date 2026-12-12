from pathlib import Path

from setuptools import Extension, setup

ROOT = Path(__file__).resolve().parent
SDK = ROOT / "libs" / "Everything-SDK"

ext = Extension(
    "space._space_native",
    sources=[
        str(ROOT / "native" / "space_bucket.c"),
        str(ROOT / "native" / "space_scan.c"),
        str(ROOT / "native" / "space_module.c"),
    ],
    include_dirs=[str(SDK / "include")],
    library_dirs=[str(SDK / "lib")],
    libraries=["Everything64"],
)

setup(
    name="space-analyzer",
    version="0.2.0",
    ext_modules=[ext],
)