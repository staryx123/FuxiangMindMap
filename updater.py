"""Stage complete GitHub releases away from both the install and the user's documents."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid
import zipfile


RELEASE_FILES = (
    "app.pyw", "app.js", "index.html", "styles.css", "glass.js", "data_store.py",
    "image_transfer.py", "updater.py", "VERSION", "update_config.json", "requirements.txt",
)
MAX_ARCHIVE = 16 * 1024 * 1024
MAX_EXPANDED = 48 * 1024 * 1024
VERSION_PATTERN = r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}"


def release_source(name):
    """The original v1.1 launcher requires exactly these 11 archive names."""
    return "app.py" if name == "app.pyw" else name


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(VERSION_PATTERN, value):
        raise ValueError("无效的发行版本号")
    return tuple(map(int, value.split(".")))


def _repository(directory):
    config = json.loads((directory / "update_config.json").read_text(encoding="utf-8"))
    repo = config.get("repository") if isinstance(config, dict) else None
    if not repo:
        return None
    if not isinstance(repo, str) or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_][A-Za-z0-9_.-]*", repo):
        raise ValueError("无效的更新仓库")
    return repo


def update_cache_dir():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FuxiangMindMapUpdates"


def _cache_for(cache, repo):
    return cache / hashlib.sha256(repo.encode()).hexdigest()[:24]


def _read_version(path):
    return _version((path / "VERSION").read_text(encoding="utf-8").strip())


def _hashes(path):
    return {name: hashlib.sha256((path / name).read_bytes()).hexdigest() for name in RELEASE_FILES}


def select_runtime(install_dir, cache_dir):
    """Use the newest intact version. A broken or interrupted download never replaces the base."""
    try:
        repo = _repository(install_dir)
        if not repo:
            return install_dir
        base_version = _read_version(install_dir)
        versions = []
        for path in _cache_for(cache_dir, repo).iterdir():
            match = re.fullmatch(rf"v({VERSION_PATTERN})-[a-f0-9]{{32}}", path.name)
            if match and _version(match[1]) > base_version and path.is_dir() and not path.is_symlink():
                versions.append((_version(match[1]), path))
    except (OSError, ValueError):
        return install_dir
    for version, path in sorted(versions, reverse=True):
        try:
            if _read_version(path) != version or _repository(path) != repo:
                continue
            manifest = json.loads((path / "files.json").read_text(encoding="utf-8"))
            if manifest == _hashes(path):
                return path
        except (OSError, ValueError):
            continue
    return install_dir


class _GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc not in {
            "github.com", "api.github.com", "release-assets.githubusercontent.com",
            "objects.githubusercontent.com", "github-releases.githubusercontent.com",
        }:
            raise ValueError("更新下载跳转到未知地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url, limit):
    request = Request(url, headers={"User-Agent": "FuxiangMindMap-Updater"})
    with build_opener(_GitHubRedirect()).open(request, timeout=12) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("更新下载超出大小限制")
        return data


def _stage(data, cache, repo, version):
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache, prefix=".pending-") as temporary:
        staged = Path(temporary) / "program"
        staged.mkdir()
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                if len(entries) != len(RELEASE_FILES) or set(archive.namelist()) != set(RELEASE_FILES):
                    raise ValueError("更新文件清单不匹配")
                if sum(item.file_size for item in entries) > MAX_EXPANDED:
                    raise ValueError("更新解压大小异常")
                for item in entries:
                    if item.file_size == 0 or (item.external_attr >> 28) not in (0, 8):
                        raise ValueError("更新包文件类型错误")
                    (staged / item.filename).write_bytes(archive.read(item))
        except (zipfile.BadZipFile, RuntimeError) as exc:
            raise ValueError("更新包损坏") from exc
        if _repository(staged) != repo or _read_version(staged) != _version(version):
            raise ValueError("更新来源或版本不匹配")
        for name in RELEASE_FILES:
            if name.endswith((".py", ".pyw")):
                compile((staged / name).read_bytes(), name, "exec")
        (staged / "files.json").write_text(json.dumps(_hashes(staged)), encoding="utf-8")
        staged.rename(cache / f"v{version}-{uuid.uuid4().hex}")


def _latest_release(repo, fetch):
    try:
        raw = fetch(f"https://api.github.com/repos/{repo}/releases/latest", 1024 * 1024)
    except HTTPError as exc:
        if exc.code not in (403, 429):
            raise
        exc.close()
        # GitHub's public asset downloads don't share the anonymous API quota.
        url = f"https://github.com/{repo}/releases/latest/download/FuxiangMindMap-update.json"
        release = json.loads(fetch(url, 64 * 1024))
        if not isinstance(release, dict) or release.get("repository") != repo:
            raise ValueError("更新清单的仓库不匹配")
        if release.get("draft") is not False or release.get("prerelease") is not False:
            raise ValueError("更新清单不是正式版本")
        return release
    return json.loads(raw)


def check_for_update(install_dir, cache_dir, *, fetch=_fetch):
    repo = _repository(install_dir)
    if not repo:
        return None
    current = _read_version(select_runtime(install_dir, cache_dir))
    release = _latest_release(repo, fetch)
    if release.get("draft") or release.get("prerelease"):
        return None
    tag = release.get("tag_name", "")
    if not isinstance(tag, str) or not tag.startswith("v") or _version(tag[1:]) <= current:
        return None
    version = tag[1:]
    name = f"FuxiangMindMap-{version}.zip"
    url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
    assets = [asset for asset in release.get("assets", []) if asset.get("name") == name]
    if len(assets) != 1:
        raise ValueError("未找到唯一的程序更新包")
    asset = assets[0]
    size = asset.get("size")
    digest = asset.get("digest")
    if (asset.get("state") != "uploaded" or asset.get("browser_download_url") != url
            or type(size) is not int or not 0 < size <= MAX_ARCHIVE
            or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        raise ValueError("更新包地址、大小或校验信息异常")
    data = fetch(url, size)
    if len(data) != size or digest != "sha256:" + hashlib.sha256(data).hexdigest():
        raise ValueError("更新包校验失败")
    _stage(data, _cache_for(cache_dir, repo), repo, version)
    return version
