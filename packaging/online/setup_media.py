"""Prepare only the pinned media programs in this portable Windows build."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

APP = Path(__file__).resolve().parent / "app"
MPV = "https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20261210/mpv-x86_64-20261210-git-afd386480c.7z"
MPV_SHA = "f91b579ecbbf620c7dcd4de100e5a79589fb5ea224e9d2e95c78c792d5eea63a"
MPV_EXE = "96339a3869bdbaeb4dde87bd38bada73dfdd7ac36a9b8b3139a27d947e5dc1f0"
YTDLP = "https://github.com/yt-dlp/yt-dlp/releases/download/2026.10.21/yt-dlp.exe"
YTDLP_SHA = "33121d192d706e62f684a06f80918e3f3a8ba52ac3a65213b6951c39c7d9f555"
FILES = {"mpv.exe": MPV_EXE, "yt-dlp.exe": YTDLP_SHA}
MAX_DOWNLOAD = 128 * 1024 * 1024


class GithubOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlparse(newurl)
        if (p.scheme != "https" or p.username is not None or p.port not in (None, 443)
                or not (p.hostname == "github.com" or (p.hostname or "").endswith(".githubusercontent.com"))):
            raise ValueError("下载跳转地址不受信任")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def verify(path, expected):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} 必须是普通文件")
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"{path.name} SHA-256 校验失败\n预期 {expected}\n实际 {actual}")


def download(url, path):
    print("正在从 GitHub 下载 " + url.rsplit("/", 1)[-1], flush=True)
    req = Request(url, headers={"User-Agent": "Yiqikan-Setup"})
    with build_opener(GithubOnly).open(req, timeout=120) as response, path.open("xb") as out:
        while block := response.read(256 * 1024):
            if out.tell() + len(block) > MAX_DOWNLOAD:
                raise ValueError("下载内容超出预期大小")
            out.write(block)


def install(dest):
    # Stage on the same volume. Windows rename fails if another setup won the race.
    with TemporaryDirectory(dir=APP) as temp:
        work = Path(temp)
        target = work / dest.name
        if dest.name == "mpv.exe":
            archive = work / "mpv.7z"
            download(MPV, archive)
            verify(archive, MPV_SHA)
            tar = Path(os.environ["SystemRoot"]) / "System32" / "tar.exe"
            if not tar.is_file():
                raise ValueError("系统缺少 tar.exe，请手动解压指定版本的 mpv.exe")
            subprocess.run([str(tar), "-xf", str(archive), "-C", str(work), "mpv.exe"],
                           check=True, timeout=120)
        else:
            download(YTDLP, target)
        verify(target, FILES[dest.name])
        if os.name == "nt":
            target.rename(dest)
        else:
            os.link(target, dest)
        print(dest.name + " 校验通过，已安装", flush=True)


def main():
    print("一起看 · 便携版组件准备\n仅下载缺少的固定版本，已有文件将校验并保留。", flush=True)
    try:
        if not APP.is_dir() or APP.is_symlink() or APP.is_junction():
            raise ValueError("请完整解压到独立目录，检查 app 文件夹")
        missing = []
        for name, expected in FILES.items():
            dest = APP / name
            if os.path.lexists(dest):
                verify(dest, expected)
                print(name + " 已存在，校验通过", flush=True)
            else:
                missing.append(dest)
        for dest in missing:
            install(dest)
    except Exception as err:
        print("\n准备未完成。", type(err).__name__, str(err).split("?")[0][:400], file=sys.stderr)
        print("请检查网络或按说明把指定版本的 mpv.exe 和 yt-dlp.exe 放进 app 后重试。"
              "已有文件若校验失败，请先手动移出并保留备份。", file=sys.stderr)
        return 1
    print("准备完成。请双击 Yiqikan.exe 启动。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
