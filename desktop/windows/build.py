"""用官方 .NET SDK 交叉构建 Windows 客户端并检查发布包。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib
from xml.etree import ElementTree
from zipfile import ZIP_STORED, ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / ".agent-tmp" / "devflow-windows"
OUTPUT = HERE / "dist"
PROJECT = HERE / "DevFlow.csproj"
VERSION = ElementTree.parse(PROJECT).findtext("PropertyGroup/Version")
MACHINES = {"x64": 0x8664, "arm64": 0xAA64}


def dotnet(*args: str | Path) -> None:
    subprocess.run(["dotnet", *args], cwd=HERE, check=True)


def check_pe(data: bytes, arch: str, window: bool = False) -> None:
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    if data[:2] != b"MZ" or data[offset:offset + 4] != b"PE\x00\x00":
        raise ValueError("不是 Windows PE 文件")
    machine = struct.unpack_from("<H", data, offset + 4)[0]
    subsystem = struct.unpack_from("<H", data, offset + 24 + 68)[0]
    if machine != MACHINES[arch] or (window and subsystem != 2):
        raise ValueError(f"架构或窗口子系统不符 {machine:x} / {subsystem}")


def bundle_files(data: bytes) -> dict[str, tuple[int, int, int]]:
    """读取 .NET 单文件清单，不能只按文件名字符串判断依赖已打包。"""
    marker = bytes.fromhex("8b1202b96a612038727b930214d7a03213f5b9e6efae3318ee3b2dce24b36aae")
    header = struct.unpack_from("<Q", data, data.index(marker) - 8)[0]
    major, minor, count = struct.unpack_from("<III", data, header)
    if (major, minor) != (6, 0) or not 1 <= count <= 10000:
        raise ValueError(f"未识别的 .NET 单文件清单 {major}.{minor}")
    cursor = header + 12

    def name() -> str:
        nonlocal cursor
        length = 0
        for shift in range(0, 32, 7):
            byte = data[cursor]
            cursor += 1
            length |= (byte & 127) << shift
            if byte < 128:
                break
        if not 0 < length <= 4096:
            raise ValueError("清单条目名称长度异常")
        cursor += length
        return data[cursor-length:cursor].decode("utf8").replace("\\", "/")

    name()  # Bundle ID
    cursor += 40  # deps.json、runtimeconfig.json 的偏移量/长度，以及打包标志
    files = {}
    for _ in range(count):
        start, size, packed, _kind = struct.unpack_from("<QQQB", data, cursor)
        cursor += 25
        filename = name()
        if filename in files or not 0 < start < header or start + (packed or size) > header:
            raise ValueError("清单内容范围异常 " + filename)
        files[filename] = start, size, packed
    return files


def code_section(data: bytes) -> bytes:
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    count = struct.unpack_from("<H", data, pe + 6)[0]
    sections = pe + 24 + struct.unpack_from("<H", data, pe + 20)[0]
    for i in range(count):
        offset = sections + i * 40
        if data[offset:offset+8].rstrip(b"\0") == b".text":
            size, start = struct.unpack_from("<II", data, offset + 16)
            if size > 0 and start + size <= len(data):
                return data[start:start + size]
    raise ValueError("无法读取宿主可执行段")


def runtime_folder(package: str) -> Path:
    assets = json.loads((HERE / "obj" / "project.assets.json").read_text(encoding="utf-8-sig"))
    versions = {dep["version"].strip("[] ").split(",")[0] for fw in assets["project"]["frameworks"].values()
                for dep in fw.get("downloadDependencies", []) if dep["name"].lower() == package}
    versions.update(k.split("/")[1] for k in assets["libraries"] if k.split("/")[0].lower() == package)
    if len(versions) != 1:
        raise ValueError("无法确定运行库版本 " + package)
    path = Path(package) / versions.pop()
    return next(Path(f) / path for f in assets["packageFolders"] if (Path(f) / path).is_dir())


def check_program(data: bytes, arch: str, stage: Path) -> None:
    check_pe(data, arch, window=True)
    files = bundle_files(data)
    # .NET 10 的单文件宿主静态链接运行时，宿主可执行段应与对应架构的 SDK 完全一致。
    if "coreclr.dll" not in files:
        host = runtime_folder("microsoft.netcore.app.host.win-" + arch)
        native = (host / "runtimes" / ("win-" + arch) / "native" / "singlefilehost.exe").read_bytes()
        check_pe(native, arch)
        if code_section(native) != code_section(data):
            raise ValueError("内置运行时与 SDK 不一致")
    required = ["DevFlow.dll", "System.Windows.Forms.dll", "Microsoft.Web.WebView2.Core.dll",
                "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll"]
    if "coreclr.dll" in files:
        required.append("coreclr.dll")
    for filename in required:
        if filename == "WebView2Loader.dll" and filename not in files:
            check_pe((stage / filename).read_bytes(), arch)
            continue
        start, size, packed = files[filename]
        blob = data[start:start + (packed or size)]
        if packed:
            blob = zlib.decompress(blob, -15)
        if len(blob) != size or blob[:2] != b"MZ":
            raise ValueError("组件损坏 " + filename)
        if filename in {"coreclr.dll", "WebView2Loader.dll"}:
            check_pe(blob, arch)


def notices(arch: str) -> dict[str, bytes]:
    result = {"LICENSE.txt": (ROOT / "LICENSE").read_bytes()}
    assets = json.loads((HERE / "obj" / "project.assets.json").read_text(encoding="utf-8-sig"))
    folders = [Path(folder) for folder in assets["packageFolders"]]
    webview = next(key.lower() for key in assets["libraries"] if key.lower().startswith("microsoft.web.webview2/"))
    requests = [("webview2", webview), ("dotnet", "microsoft.netcore.app.runtime.win-" + arch),
                ("desktop", "microsoft.windowsdesktop.app.runtime.win-" + arch)]
    for name, package in requests:
        # Runtime packs may be in project.frameworks.downloadDependencies instead of libraries.
        folder = (runtime_folder(package) if "/" not in package else
                  next(f / package for f in folders if (f / package).is_dir()))
        for file in folder.iterdir():
            if file.name.upper() in {"LICENSE", "LICENSE.TXT", "NOTICE.TXT", "THIRD-PARTY-NOTICES.TXT"}:
                result[f"licenses/{name}/{file.name}"] = file.read_bytes()
        if not any(k.startswith(f"licenses/{name}/") and "LICENSE" in k.upper().split("/")[-1] for k in result):
            raise ValueError("缺少许可文件 " + name)
    return result


def package(stage: Path, arch: str) -> Path:
    files = {f.relative_to(stage).as_posix(): f for f in stage.rglob("*") if f.is_file()}
    program = files["DevFlow.exe"].read_bytes()
    check_program(program, arch, stage)
    name = f"DevFlow-Windows-{arch}-{VERSION}"
    target = OUTPUT / (name + ".zip")
    archive = stage.parent / target.name
    docs = notices(arch)
    docs["START.txt"] = (HERE / "START.txt").read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8-sig")
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=9) as bundle:
        for filename, path in sorted(files.items()):
            if path.suffix.lower() == ".xml" and path.name.startswith("Microsoft.Web.WebView2."):
                continue  # SDK 的开发者 API 文档
            if path.suffix.lower() not in (".exe", ".dll", ".json", ".dat"):
                raise ValueError("尚未审核的发布文件 " + filename)
            bundle.write(path, f"{name}/{filename}", compress_type=ZIP_STORED if filename == "DevFlow.exe" else ZIP_DEFLATED)
        for filename, data in docs.items():
            bundle.writestr(f"{name}/{filename}", data)
    with ZipFile(archive) as bundle:
        if bundle.testzip() is not None or bundle.read(name + "/DevFlow.exe") != program:
            raise ValueError("ZIP 完整性检查失败")
    return archive


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="已准备好的本地 NuGet 源")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    OUTPUT.mkdir(exist_ok=True)
    options = ["--source", str(args.source.resolve())] if args.source else []
    checks = HERE / "tests" / "DevFlow.Checks.csproj"
    dotnet("restore", checks, *options)
    dotnet("run", "--project", checks, "-c", "Release", "--no-restore")
    locked = ["--locked-mode"] if (HERE / "packages.lock.json").is_file() else []
    dotnet("restore", PROJECT, *locked, *options)
    checksums = []
    with tempfile.TemporaryDirectory(dir=WORK) as folder:
        for arch in MACHINES:
            stage = Path(folder) / arch
            dotnet("publish", PROJECT, "--no-restore", "--self-contained", "true", "-c", "Release",
                   "-r", "win-" + arch, "-o", stage)
            target = package(stage, arch)
            checksums.append(f"{hashlib.sha256(target.read_bytes()).hexdigest()}  {target.name}\n")
        manifest = Path(folder) / "SHA256SUMS.txt"
        manifest.write_bytes("".join(checksums).encode("ascii"))
        for archive in Path(folder).glob("*.zip"):
            os.replace(archive, OUTPUT / archive.name)
        os.replace(manifest, OUTPUT / manifest.name)
        print("".join(checksums), end="")


if __name__ == "__main__":
    main()
