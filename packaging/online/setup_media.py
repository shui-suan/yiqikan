"""Choose a local player or prepare the pinned mpv for this Windows build."""
import argparse
import ctypes
import hashlib
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

APP = Path(__file__).absolute().parent / "app"
MPV = "https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20261210/mpv-x86_64-20261210-git-afd386480c.7z"
MPV_SHA = "f91b579ecbbf620c7dcd4de100e5a79589fb5ea224e9d2e95c78c792d5eea63a"
MPV_EXE = "96339a3869bdbaeb4dde87bd38bada73dfdd7ac36a9b8b3139a27d947e5dc1f0"
YTDLP = "https://github.com/yt-dlp/yt-dlp/releases/download/2026.10.21/yt-dlp.exe"
YTDLP_SHA = "33121d192d706e62f684a06f80918e3f3a8ba52ac3a65213b6951c39c7d9f555"
FILES = {"mpv.exe": MPV_EXE, "yt-dlp.exe": YTDLP_SHA}
MAX_DOWNLOAD = 128 * 1024 * 1024
PLAYERS = {"mpv.exe": "mpv", "vlc.exe": "vlc", "mpc-hc.exe": "mpc-hc", "mpc-hc64.exe": "mpc-hc",
           "mpc-be.exe": "mpc-be", "mpc-be64.exe": "mpc-be"}


def check_local(path):
    """Reject network paths before touching the filesystem, including through parent links."""
    if not path.is_absolute() or ".." in path.parts or ":" in str(path)[2:] or not str(path).isprintable():
        raise ValueError("请选择本机绝对路径")
    if os.name == "nt" and (len(path.drive) != 2 or os.path.isreserved(path)
                            or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6)):
        raise ValueError("请使用本机磁盘上的普通路径")
    blocked = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DEVICE | stat.FILE_ATTRIBUTE_OFFLINE
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & blocked:
            raise ValueError("不支持符号链接、重解析点或脱机文件")
    return info


def local_player(path):
    engine = PLAYERS.get(path.name.lower())
    if not engine or path == APP / "mpv.exe" or len(str(path)) > 259:
        raise ValueError("请选择独立安装的 mpv、VLC、MPC-HC 或 MPC-BE 主程序")
    info = check_local(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("播放器必须是普通文件，不能是硬链接")
    # GetBinaryType reads the executable header without launching the program.
    kind = ctypes.c_ulong()
    if os.name == "nt" and (not ctypes.windll.kernel32.GetBinaryTypeW(str(path), ctypes.byref(kind))
                            or kind.value not in (0, 6)):
        raise ValueError("请选择 Windows 32/64 位可执行文件")
    return {"engine": engine, "path": str(path)}


def discover():
    folders = []
    for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if base := os.getenv(name):
            root = Path(base) / ("Programs" if name == "LOCALAPPDATA" else "")
            folders.extend(root / d for d in ("mpv", "VideoLAN/VLC", "MPC-HC", "MPC-HC x64", "MPC-BE",
                                                "MPC-BE x64", "K-Lite Codec Pack/MPC-HC64", "K-Lite Codec Pack/MPC-HC"))
    folders.extend(Path(p.strip('"')) for p in os.get_exec_path()[:128])
    for folder in dict.fromkeys(folders):
        for name in PLAYERS:
            try:
                yield local_player(folder / name)
            except (ValueError, OSError):
                continue


def probe_mpv(path):
    # Run only after the user explicitly approved this executable. The desktop
    # host separately checks the real IPC connection before playback.
    try:
        def output(flag):
            return subprocess.run(
                [path, "--no-config", "--load-scripts=no", flag],
                cwd=APP, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=8, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout

        # Match the host's PlayerChoice.Compatible before skipping the bundled player.
        version = re.match(rb"mpv v?(\d{1,3})\.(\d{1,3})(?:[.\s-]|$)", output("--version"))
        if not version or tuple(map(int, version.groups())) < (0, 38):
            raise ValueError("需要 mpv 0.38 或更高版本，请升级或改选内置 mpv")
        options_text = output("--list-options")
    except (OSError, subprocess.SubprocessError) as err:
        raise ValueError("mpv 检测失败，请检查版本或改选内置 mpv") from err
    options = {line.split()[0] for line in options_text.splitlines() if line.strip()}
    required = {b"--input-ipc-server", b"--wid", b"--config-dir", b"--script-opts-append",
                b"--load-scripts", b"--idle", b"--force-window", b"--ytdl-raw-options-append"}
    if not required <= options:
        raise ValueError("mpv 缺少桌面播放选项，请升级或改选内置 mpv")


def read_choice(file):
    try:
        info = check_local(file)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 8192:
        raise ValueError("请检查 data/player.json")
    obj = json.loads(file.read_text(encoding="utf-8-sig"))
    if (not isinstance(obj, dict) or set(obj) != {"engine", "path"} or not isinstance(obj["path"], str)
            or not obj["path"].isprintable() or len(obj["path"]) > 259 or obj["engine"] not in PLAYERS.values()):
        raise ValueError("无法识别 data/player.json，请备份后移出再重试")
    return obj


def save_choice(file, previous, choice):
    if read_choice(file) != previous:
        raise ValueError("播放器设置已变动，请退出客户端后重试")
    if choice is not None and local_player(Path(choice["path"])) != choice:
        raise ValueError("播放器路径已变动，请重新选择")
    if previous == choice:
        return
    if choice is None:  # Only an explicit switch to bundled mpv clears a saved choice.
        file.unlink()
        return
    file.parent.mkdir(exist_ok=True)
    check_local(file.parent)
    stream = NamedTemporaryFile(dir=file.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(stream.name)
    try:
        with stream:
            json.dump(choice, stream, ensure_ascii=False)
        if previous is None:
            temp.rename(file)  # Windows refuses to overwrite concurrent changes.
        else:
            temp.replace(file)
    finally:
        temp.unlink(missing_ok=True)


class Cancelled(Exception):
    """The user declined the selected executable or quit setup."""


def choose_player(previous):
    print("\nmpv 支持内嵌播放和在线片源。VLC、MPC-HC 和 MPC-BE 仅播放本机文件，同看时各方需有匹配的文件。")
    print("0  内置 mpv（缺少时下载固定版本）")
    candidates = list(discover())
    for number, item in enumerate(candidates, 1):
        print(number, item["path"])
    print("P  粘贴其他播放器的完整路径\nQ  退出准备")
    default = previous["path"] if previous else "内置 mpv"
    answer = input(f"请输入编号或字母，回车保留【{default}】> ").strip().lower()
    if answer == "0" or (not answer and not previous):
        return None
    if not answer:
        path = previous["path"]
    elif answer == "p":
        path = input("主程序的完整路径 > ").strip().strip('"')
    elif answer.isdecimal() and 1 <= int(answer) <= len(candidates):
        path = candidates[int(answer) - 1]["path"]
    elif answer == "q":
        raise Cancelled
    else:
        raise ValueError("无效的选项，请重新运行 Setup.cmd")
    choice = local_player(Path(path))
    print("所选的本机程序将用于播放。选择 mpv 会立即运行兼容性检测。\n", choice["path"])
    if input("确认信任此程序并继续？[y/N] ").strip().lower() != "y":
        raise Cancelled
    return choice


class GithubOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlparse(newurl)
        if (p.scheme != "https" or p.username is not None or p.port not in (None, 443)
                or not (p.hostname == "github.com" or (p.hostname or "").endswith(".githubusercontent.com"))):
            raise ValueError("下载跳转地址不受信任")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def verify(path, expected):
    if not stat.S_ISREG(check_local(path).st_mode):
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


def main(argv=()):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--no-pause", action="store_true", help="不暂停，默认沿用已保存的播放器")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--choose", action="store_true", help="列出本机播放器并选择")
    group.add_argument("--bundled", action="store_true", help="改用内置 mpv")
    group.add_argument("--trust-player", type=Path, help="信任并选用此本机播放器，mpv 将立即运行检测")
    args = parser.parse_args(argv)
    print("一起看 · 便携版组件准备\n仅下载缺少的固定版本，已有文件将校验并保留。", flush=True)
    try:
        if not stat.S_ISDIR(check_local(APP).st_mode):
            raise ValueError("请完整解压到独立目录，检查 app 文件夹")
        file = APP.parent / "data" / "player.json"
        previous = read_choice(file)
        if args.choose:
            choice = choose_player(previous)
        elif args.trust_player:
            choice = local_player(args.trust_player)
        elif args.bundled or not previous:
            choice = None
        else:
            choice = local_player(Path(previous["path"]))
            if choice != previous:
                raise ValueError("播放器设置与路径不匹配，请重新选择")
        missing = []
        for name, expected in FILES.items():
            dest = APP / name
            if os.path.lexists(dest):
                verify(dest, expected)
                print(name + " 已存在，校验通过", flush=True)
            elif name != "mpv.exe" or choice is None:
                missing.append(dest)
        if choice:
            if choice["engine"] == "mpv" and (args.choose or args.trust_player):
                # Confirmation and hashing can take time. Recheck before running.
                local_player(Path(choice["path"]))
                probe_mpv(choice["path"])
            print("使用本机播放器，跳过下载 mpv。")
        for dest in missing:
            install(dest)
        save_choice(file, previous, choice)
    except (Cancelled, KeyboardInterrupt, EOFError):
        print("已取消准备。", file=sys.stderr)
        return 1
    except Exception as err:
        print("\n准备未完成。", type(err).__name__, str(err).split("?")[0][:400], file=sys.stderr)
        print("请检查选择的播放器和网络，或参考先读我.txt 离线准备。"
              "已有文件若校验失败，请先手动移出并保留备份。", file=sys.stderr)
        return 1
    print("准备完成。请双击 Yiqikan.exe 启动。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
