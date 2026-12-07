
"""校验并恢复百度伐谋杯归档。使用 Python 3.12 或更高版本。"""
import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile

BUFFER_BYTES = 1024 * 1024

def safe_path(path):
    relative = PurePosixPath(path)
    if not relative.parts or relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"无效路径 {path}")
    if any(":" in part or "\\" in part for part in relative.parts):
        raise ValueError(f"无效路径 {path}")
    return relative

def combine_parts(archive_dir, spec, output):
    for part in spec["parts"]:
        name = safe_path(part["name"])
        if len(name.parts) != 1:
            raise ValueError(f"无效分卷名称 {name}")
        sha256 = hashlib.sha256()
        with (archive_dir / name.name).open("rb") as source:
            if os.fstat(source.fileno()).st_size != part["size"]:
                raise ValueError(f"分卷大小不符 {name}")
            for block in iter(lambda: source.read(BUFFER_BYTES), b""):
                sha256.update(block)
                output.write(block)
        if sha256.hexdigest() != part["sha256"]:
            raise ValueError(f"分卷 SHA-256 不符 {name}")

def extract(archive, spec, destination):
    expected = {item["path"]: item for item in spec["files"]}
    restored = {}
    with lzma.open(archive, "rb") as data, tarfile.open(fileobj=data, mode="r|") as tar:
        for member in tar:
            relative = safe_path(member.name)
            entry = expected.pop(member.name)
            target = destination.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            if member.islnk():
                with restored[member.linkname].open("rb") as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output, BUFFER_BYTES)
            elif member.isfile():
                with tar.extractfile(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output, BUFFER_BYTES)
            else:
                raise ValueError(f"不支持的文件类型 {member.name}")
            with target.open("rb") as source:
                if target.stat().st_size != entry["size"] or hashlib.file_digest(source, "sha256").hexdigest() != entry["sha256"]:
                    raise ValueError(f"恢复时校验失败 {member.name}")
            os.utime(target, (member.mtime, member.mtime))
            restored[member.name] = target
    if expected:
        raise ValueError(f"归档缺失文件 {list(expected)[:5]}")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, nargs="?", help="新建的恢复目录")
    parser.add_argument("--verify", action="store_true", help="仅校验所有分卷的 SHA-256")
    args = parser.parse_args()
    if args.verify == (args.destination is not None):
        parser.error("请选择 --verify 或指定一个新的恢复目录")
    archive_dir = Path(__file__).resolve().parent
    manifest = json.loads((archive_dir / "manifest.json").read_text(encoding="utf-8"))
    if args.verify:
        with open(os.devnull, "wb") as output:
            for spec in manifest["archives"]:
                combine_parts(archive_dir, spec, output)
        print("所有分卷的 SHA-256 校验通过")
        return
    destination = args.destination.resolve()
    if os.name == "nt":
        resolved = str(destination)
        if resolved.startswith("\\\\"):
            destination = Path("\\\\?\\UNC\\" + resolved[2:])
        else:
            destination = Path("\\\\?\\" + resolved)
    destination.mkdir(parents=True, exist_ok=False)
    for spec in manifest["archives"]:
        with tempfile.TemporaryFile(mode="w+b", dir=destination) as archive:
            combine_parts(archive_dir, spec, archive)
            archive.seek(0)
            extract(archive, spec, destination)
        print(f"已恢复 {spec['name']}", flush=True)
    print(f"已校验并恢复 {manifest['source_file_count']} 个文件")

if __name__ == "__main__":
    main()
