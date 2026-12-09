"""上传文件服务端校验（PRD v1.1 S2 / D2）。

 - 扩展名白名单：仅 .xls / .xlsx
 - 内容魔数校验：真实文件头与扩展名一致，防止伪装扩展名
 - 统一错误文案：不泄露服务器路径与堆栈

文件头特征：
    xlsx (OOXML) : ZIP 开头 'PK\\x03\\x04'
    xls  (OLE2)  : '\\xd0\\xcf\\x11\\xe0\\xa1\\xb1\\x1a\\xe1'
"""
import os

ALLOWED_EXT = (".xls", ".xlsx")
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGIC = b"PK\x03\x04"


def check_extension(filename: str) -> str:
    """返回归一化后的扩展名（小写），非法抛 ValueError。"""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in ALLOWED_EXT:
        raise ValueError("仅支持 .xls / .xlsx 格式")
    return ext


def check_content(content: bytes, ext: str) -> None:
    """校验内容魔数与扩展名一致，非法抛 ValueError。"""
    if len(content) < 8:
        raise ValueError("文件内容为空或过短")
    head = content[:8]
    if ext == ".xlsx":
        if not head.startswith(ZIP_MAGIC):
            raise ValueError("文件内容与 .xlsx 格式不符")
    elif ext == ".xls":
        if not head.startswith(OLE2_MAGIC):
            raise ValueError("文件内容与 .xls 格式不符")


def validate(filename: str, content: bytes) -> str:
    """一步校验：扩展名 + 内容魔数，返回扩展名；失败抛 ValueError（文案安全）。"""
    ext = check_extension(filename)
    check_content(content, ext)
    return ext
