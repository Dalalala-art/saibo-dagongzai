"""Fetch exact BodyParts3D meshes into the current video project's source/."""
import argparse
import hashlib
import os
import secrets
import stat
import struct
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

DATA = Path(__file__).absolute().with_name("atlas-data")
REPO = "Kevin-Mattheus-Moerman/BodyParts3D"
REV = "2c83c698788cff57f6317bddcf712e7acfbea7d8"
TREE = f"{REPO}/{REV}/assets/BodyParts3D_data/stl"
BASE = f"https://raw.githubusercontent.com/{TREE}/"
INDEX = "BodyParts3D.tsv"
LICENSE = "LICENSE_content"
DIGESTS = {
    INDEX: "8681a9acb598ade1da22059885d5e77a4acdb3a24029dd891a76fc94bc1fedbe",
    LICENSE: "0e26340c8fadac4a0478d23dd12f4cb20b4043c436d0ab95eacb062391a7ec84",
}
CREDIT = f"""BodyParts3D, © The Database Center for Life Science.
Mirror: https://github.com/{REPO}/tree/{REV}/assets/BodyParts3D_data/stl
Files: {BASE}<FMA ID>.stl
Original binary STL files, unmodified. Match each filename to {INDEX} for its
English name, byte count and Git blob ID. This index lists the entire mirror
catalogue, including parts not present in this folder.
Mirror license and credits: {LICENSE} (CC BY-SA 2.1 Japan)
https://creativecommons.org/licenses/by-sa/2.1/jp/deed.en
Original data and current terms: https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html
""".encode()


@contextmanager
def directory(path):
    if os.name == "nt":
        from atlas_kit import win_io
        with win_io.directory(path) as folder:
            yield folder
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield fd
    finally:
        os.close(fd)


def read_file(folder, name, limit):
    try:
        if os.name == "nt":
            from atlas_kit import win_io
            fd = win_io.open_read(folder / name)
        else:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{name} 不是普通文件")
        return f.read(limit + 1)


def catalogue(folder):
    docs = {"BodyParts3D.txt": CREDIT}
    for name, digest in DIGESTS.items():
        data = read_file(folder, name, 128 * 1024)
        if not data or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"内置 {name} 缺失或校验不符")
        docs[name] = data
    parts = {}
    for line in docs[INDEX].decode().splitlines()[1:]:
        sid, label, size, blob = line.split("\t")
        parts[sid] = (label, int(size), blob)
    return parts, docs


def verify(sid, data, record):
    _, size, expected = record
    if (len(data) != size or size <= 84 or
            size != 84 + 50 * struct.unpack_from("<I", data, 80)[0]):
        raise ValueError(f"{sid} STL 长度或三角形数量不符")
    h = hashlib.sha1(b"blob %d\0" % size)
    h.update(data)
    if h.hexdigest() != expected:
        raise ValueError(f"{sid} Git blob 校验失败")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("拒绝镜像重定向")


def download(name, size):
    opener = urllib.request.build_opener(NoRedirect)
    with opener.open(BASE + name, timeout=20) as response:
        if response.status != 200 or response.geturl() != BASE + name:
            raise ValueError(f"{name} 镜像响应异常")
        return response.read(size + 1)


def prepare(src, cache, parts, docs, ids, offline):
    # Check existing files first. A conflict must never trigger a replacement.
    pending = {}
    for name, data in docs.items():
        old = read_file(src, name, len(data))
        if old is None:
            pending[name] = data
        elif old != data:
            raise ValueError(f"source/{name} 已存在且内容不同，保留原件")
    missing = []
    for sid in ids:
        old = read_file(src, sid + ".stl", parts[sid][1])
        if old is None:
            missing.append(sid)
        else:
            verify(sid, old, parts[sid])
            print(sid, "已核对当期文件")

    # Write only verified bytes. Publish by hard-linking unique temporary files
    # within source/ so simultaneous invocations cannot replace existing files.
    staged = {}

    def stage(name, data):
        temp = ".atlas-" + secrets.token_hex(12)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if os.name == "nt":
            fd = os.open(src / temp, flags | os.O_BINARY, 0o600)
        else:
            fd = os.open(temp, flags, 0o600, dir_fd=src)
        staged[name] = temp
        with os.fdopen(fd, "wb") as f:
            f.write(data)

    def fetch(sid):
        name = sid + ".stl"
        size = parts[sid][1]
        data = read_file(cache, name, size)
        origin = "内置"
        if data is None:
            if offline:
                raise ValueError(f"{sid} 未内置，离线模式已停止")
            origin = "固定镜像"
            data = download(name, size)
        verify(sid, data, parts[sid])
        stage(name, data)
        return sid, origin

    try:
        for name, data in pending.items():
            stage(name, data)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for sid, origin in pool.map(fetch, missing):
                print(sid, origin, parts[sid][0], "校验通过")
        for name, temp in staged.items():
            if os.name == "nt":
                # Windows rename is non-replacing, including on volumes without hard links.
                (src / temp).rename(src / name)
            else:
                os.link(temp, name, src_dir_fd=src, dst_dir_fd=src, follow_symlinks=False)
    finally:
        for temp in staged.values():
            if os.name == "nt":
                (src / temp).unlink(missing_ok=True)
            else:
                os.unlink(temp, dir_fd=src)


def main():
    parser = argparse.ArgumentParser(description="按已确认的 FMA 编号准备原始 STL、索引与署名。")
    parser.add_argument("--search", metavar="ENGLISH", help="在本机按英文名称查询，不写入")
    parser.add_argument("--offline", action="store_true", help="仅使用当期或内置文件")
    parser.add_argument("ids", nargs="*", metavar="FMA_ID")
    args = parser.parse_args()
    with directory(DATA) as cache:
        parts, docs = catalogue(cache)
        if args.search is not None:
            words = args.search.lower().split()
            if not words or args.ids:
                parser.error("--search 只接受非空英文检索词，不能同时取用文件")
            for sid, (label, _, _) in parts.items():
                if all(w in label.lower() for w in words):
                    local = DATA / (sid + ".stl")
                    print(sid, label, "内置" if not local.is_symlink() and local.is_file() else "镜像")
            return
        ids = list(dict.fromkeys(args.ids))
        if not ids or not all(sid in parts for sid in ids):
            parser.error("仅接受索引中的完整编号，如 FMA23130")
        Path("source").mkdir(mode=0o700, exist_ok=True)
        with directory("source") as src:
            prepare(src, cache, parts, docs, ids, args.offline)
        print(f"source/ 已就绪，共 {len(ids)} 份网格，请核对部位、侧别及署名。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"网格准备失败，原文件保留。{exc}")
