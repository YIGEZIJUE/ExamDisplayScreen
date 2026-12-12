"""生成 PyInstaller 使用的 Windows 版本资源（开发期工具）。

    python tools/make_version_info.py build/version_info.txt ExamDisplayScreen_v5.exe
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.version import APP_ID, APP_NAME, __release_date__, __version__  # noqa: E402

TEMPLATE = """# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={filevers},
    prodvers={prodvers},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404B0',
        [StringStruct('CompanyName', '{company}'),
         StringStruct('FileDescription', '{description}'),
         StringStruct('FileVersion', '{version}'),
         StringStruct('InternalName', '{internal}'),
         StringStruct('LegalCopyright', 'Copyright (c) 2026 {company}. MIT License.'),
         StringStruct('OriginalFilename', '{filename}'),
         StringStruct('ProductName', '{product}'),
         StringStruct('ProductVersion', '{version}'),
         StringStruct('Comments', 'Built {date}')])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "build", "version_info.txt")
    filename = sys.argv[2] if len(sys.argv) > 2 else "%s.exe" % APP_ID
    parts = [int(p) for p in (__version__.split(".") + ["0", "0", "0"])[:4]]
    text = TEMPLATE.format(
        filevers=tuple(parts),
        prodvers=tuple(parts),
        company=APP_ID,
        description=APP_NAME,
        version=__version__,
        internal=APP_ID,
        filename=filename,
        product=APP_NAME,
        date=__release_date__,
    )
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print("wrote", out)


if __name__ == "__main__":
    main()
