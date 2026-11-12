# -*- coding: utf-8 -*-
"""自动更新: 检查 GitHub Releases 新版本、下载、平台自替换脚本。

设计要点:
- 网络请求走系统代理(urllib 默认), 校园网/Clash 环境下都能连 GitHub。
- 自替换采用"父进程退出后脚本替换"模式: macOS bash / Windows bat。
- 下载后校验 SHA256: 优先用 GitHub 资产自带的 digest 字段, 否则下载配套的
  SHA256SUMS/<asset>.sha256 校验和文件; 校验不过直接删除并中止, 绝不替换运行。
- 所有函数无副作用可测: 网络层通过 opener 注入, 脚本只生成不落盘执行。
"""
import datetime
import hashlib
import hmac
import json
import locale
import os
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error
import zipfile

try:
    import certifi
    HAS_CERTIFI = True
except Exception:
    HAS_CERTIFI = False


def _ssl_context():
    """带证书包的 SSL 上下文: PyInstaller 冻结包找不到系统 CA 时用 certifi 兜底
    (根因 2026-09-06: 冻结 App 检查 GitHub 报 CERTIFICATE_VERIFY_FAILED, 更新弹窗从未真正触发)。"""
    ctx = ssl.create_default_context()
    if HAS_CERTIFI:
        try:
            ctx.load_verify_locations(certifi.where())
        except Exception:
            pass
    return ctx

REPO = "new-campus-network/campus-network-connection"
API_LATEST = "https://api.github.com/repos/%s/releases/latest" % REPO
RELEASES_PAGE = "https://github.com/%s/releases/latest" % REPO

_UA = {"User-Agent": "CampusNetManager-Updater"}


def parse_version(text):
    """从 'v3.0.0' / '3.0.0' / 任意含版本号的文本提取 (3, 0, 0); 失败返回 None。"""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(latest, current):
    lv, cv = parse_version(latest), parse_version(current)
    return bool(lv and cv and lv > cv)


def _log(msg):
    """写日志; 桌面端定位到 core.sysutils, 失败静默(独立环境不阻塞)。"""
    try:
        from core import sysutils
        sysutils.log(msg)
    except Exception:
        pass


class UpdateCheckError(RuntimeError):
    """无法读取或解释 GitHub 最新 Release。"""


def check_for_update(current_version, timeout=10, opener=None):
    """查询最新 Release, 并显式区分可更新、已最新和本机版本领先。

    返回的 dict 至少包含 status；可更新时还包含 tag、version、notes、page、assets。
    网络、响应格式或版本号无效时抛出 UpdateCheckError。
    """
    try:
        req = urllib.request.Request(API_LATEST, headers=_UA)
        if opener:
            with opener.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        else:
            with urllib.request.urlopen(req, timeout=timeout,
                                        context=_ssl_context()) as resp:
                data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        _log("更新检查失败: %r (%s)" % (exc, API_LATEST))
        raise UpdateCheckError("无法读取 GitHub 最新版本") from exc
    if not isinstance(data, dict):
        raise UpdateCheckError("GitHub 最新版本响应格式无效")
    tag = data.get("tag_name", "")
    latest_version = parse_version(tag)
    installed_version = parse_version(current_version)
    if latest_version is None:
        raise UpdateCheckError("GitHub 最新 Release 的版本号无效")
    if installed_version is None:
        raise UpdateCheckError("本机应用版本号无效")
    if latest_version == installed_version:
        _log("更新检查: 已是最新 (%s)" % tag)
        return {"status": "current", "tag": tag, "version": latest_version}
    if latest_version < installed_version:
        _log("更新检查: 本机版本高于最新公开版 (%s > %s)" % (current_version, tag))
        return {"status": "ahead", "latest_tag": tag,
                "latest_version": latest_version}
    raw_assets = data.get("assets", [])
    if not isinstance(raw_assets, list) or any(not isinstance(a, dict) for a in raw_assets):
        raise UpdateCheckError("GitHub 最新版本资产列表格式无效")
    assets = [{"name": a.get("name", ""),
               "url": a.get("browser_download_url", ""),
               "size": a.get("size", 0),
               "digest": a.get("digest") or ""}   # GitHub 会带 "sha256:<hex>"
              for a in raw_assets]
    return {"status": "available",
            "tag": tag,
            "version": parse_version(tag),
            "notes": (data.get("body") or "").strip(),
            "page": data.get("html_url") or RELEASES_PAGE,
            "assets": assets}


# 规范资产命名: CampusNetManager-<版本>-win64.exe / CampusNetManager-macOS-arm64-<版本>.zip。
# 注: v5.2.1 曾尝试 Windows 资产名改中文「校园网连接管家-<tag>-win64.exe」, 但 GitHub
# Release 对含非 ASCII 字符的资产名做规范化(剥掉中文前缀, 只剩 "-v5.2.1-win64.exe"),
# 属平台层限制无法绕过, 故资产名回退 ASCII。exe 内部名仍是中文「校园网连接管家」,
# 由 updater 下载后经 final_exe 重命名。这里「校园网连接管家」分支保留以兼容未来
# GitHub 放开限制或其它镜像源。
# 更旧的下划线命名 CampusNetManager_v*_* 是次选 —— 历史上 Release 里多个都传过,
# 按顺序取第一个会取到 Mac 侧误传的重复包。
_CANONICAL_ASSET = re.compile(
    r"^(校园网连接管家|campusnetmanager)-[^-]+-(win64|windows|macos|arm64)",
    re.IGNORECASE)


def asset_candidates(assets, platform=None):
    """返回该平台的全部候选资产, 规范命名优先、其次名字更短的。"""
    platform = platform or ("macos" if sys.platform == "darwin" else "windows")
    out = []
    for a in assets or []:
        name = (a.get("name") or "").lower()
        if platform == "macos" and not (name.endswith(".zip") and "macos" in name):
            continue
        if platform == "windows" and not name.endswith(".exe"):
            continue
        out.append(a)
    out.sort(key=lambda a: (0 if _CANONICAL_ASSET.match(a.get("name") or "") else 1,
                            len(a.get("name") or "")))
    return out


def pick_asset(assets, platform=None):
    """按平台挑安装包: macOS→*macos*.zip, Windows→*.exe。找不到返回 None。

    多个候选时优先规范命名, 并写日志记录被跳过的重复包 —— 避免再次出现
    "Mac 侧误传的重复 exe 抢在规范包前面被选中"的事故。
    """
    cands = asset_candidates(assets, platform)
    if not cands:
        return None
    if len(cands) > 1:
        _log("同平台存在 %d 个安装包, 选用 %s; 其余: %s"
             % (len(cands), cands[0].get("name", "?"),
                ", ".join(a.get("name", "?") for a in cands[1:])))
    return cands[0]


# ---------- SHA256 校验 ----------

_HEX64 = re.compile(r"\b([0-9a-fA-F]{64})\b")
_CHECKSUM_NAMES = ("sha256sums", "sha256sums.txt", "sha256sum", "checksums.txt")


def _retry_on_lock(max_attempts=6, base_delay=0.5):
    """装饰器: 遇 Windows 文件锁 WinError 32/33 时按指数退避自动重试。

    第 1 次立即, 之后 0.5s/1s/2s/4s/8s, 最多 6 次。仅在 Windows 生效。"""
    def deco(fn):
        def wrapper(*args, **kwargs):
            if os.name != "nt":
                return fn(*args, **kwargs)
            delay = 0.0
            last_err = None
            for attempt in range(max_attempts):
                try:
                    return fn(*args, **kwargs)
                except (PermissionError, OSError) as e:
                    err_no = e.errno if e.errno else getattr(e, "winerror", None)
                    if err_no not in (32, 33):
                        raise
                    last_err = e
                    if attempt < max_attempts - 1:
                        time.sleep(delay)
                        delay = base_delay * (2 ** attempt)
            raise last_err  # type: ignore[misc]
        return wrapper
    return deco


@_retry_on_lock()
def move_with_retry(src, dst):
    """shutil.move 的增强版: 遇 Windows 文件锁自动重试。

    写 20MB exe 时, Defender/PopService 偶发短持锁 0.5~2s, shutil.move
    内置不重试, 必抛 WinError 32。该函数最多重试 6 次(cumulative ≤ 16s)。"""
    return shutil.move(src, dst)


def unlink_quietly(path):
    """best-effort unlink: 忽略任何错误。用于清理上轮残留(同目录 _new.exe 等)。"""
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def sha256_of_file(path, chunk_size=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk_size)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def extract_macos_zip(path, destination, runner=None):
    """用 macOS ditto 解压 app archive，保留 framework/app 符号链接。

    先拒绝绝对路径、上级目录和多个顶层项，避免把不可信成员解到目标目录外。
    Release archive 在调用前还必须通过 GitHub SHA256 校验。
    """
    with zipfile.ZipFile(path) as archive:
        names = [item.filename for item in archive.infolist()]
    roots = set()
    for name in names:
        normalized = name.replace("\\", "/")
        parts = normalized.split("/")
        if (not normalized or normalized.startswith("/") or
                any(part in ("", ".", "..") for part in parts[:-1]) or
                ".." in parts or "\x00" in normalized):
            raise ValueError("macOS 更新包包含不安全路径: %r" % name)
        if parts[0] != "__MACOSX":
            roots.add(parts[0])
    if len(roots) != 1 or not next(iter(roots)).endswith(".app"):
        raise ValueError("macOS 更新包必须只包含一个顶层 .app")
    command = ["/usr/bin/ditto", "-x", "-k", path, destination]
    (runner or subprocess.run)(command, check=True)


def digest_to_hex(digest):
    """GitHub asset.digest 形如 'sha256:abcdef…' → 纯 hex; 非法返回 ""。"""
    text = (digest or "").strip().lower()
    if text.startswith("sha256:"):
        text = text.split(":", 1)[1]
    return text if re.fullmatch(r"[0-9a-f]{64}", text) else ""


def parse_checksum_for(text, filename):
    """从 sha256sum 格式文本里取指定文件的哈希。

    支持 "<hex>  <file>" 与 "<hex> *<file>"; 只有单条记录且未写文件名时直接采用。
    """
    lines = [ln for ln in (text or "").splitlines() if _HEX64.search(ln)]
    if not lines:
        return ""
    target = (filename or "").strip().lower()
    for line in lines:
        match = _HEX64.search(line)
        rest = line.replace(match.group(1), "", 1).strip().lstrip("*").strip().lower()
        if target and (rest == target or rest.endswith(target)):
            return match.group(1).lower()
    if len(lines) == 1:
        return _HEX64.search(lines[0]).group(1).lower()
    return ""


def checksum_asset_for(assets, asset_name):
    """找配套校验和资产: <asset>.sha256 优先, 其次 SHA256SUMS(.txt)。"""
    wanted = [(asset_name or "").lower() + s
              for s in (".sha256", ".sha256sum", ".sha256.txt")]
    fallback = None
    for a in assets or []:
        name = (a.get("name") or "").lower()
        if name in wanted:
            return a
        if name in _CHECKSUM_NAMES and fallback is None:
            fallback = a
    return fallback


def resolve_expected_sha256(assets, asset, opener=None, timeout=15):
    """解析目标资产应有的 SHA256。

    优先级: 资产自带 digest(GitHub API) > 独立校验和文件 > ""(无法校验)。
    任何网络/解析失败都返回 "", 由调用方决定是否放行(见 verify_download)。
    """
    hex_value = digest_to_hex((asset or {}).get("digest"))
    if hex_value:
        return hex_value
    checksum = checksum_asset_for(assets, (asset or {}).get("name", ""))
    if not checksum or not checksum.get("url"):
        return ""
    try:
        req = urllib.request.Request(checksum["url"], headers=_UA)
        if opener:
            with opener.open(req, timeout=timeout) as resp:
                text = resp.read().decode("utf-8", errors="replace")
        else:
            with urllib.request.urlopen(req, timeout=timeout,
                                        context=_ssl_context()) as resp:
                text = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        _log("校验和文件下载失败: %r" % exc)
        return ""
    return parse_checksum_for(text, (asset or {}).get("name", ""))


def verify_download(path, expected_sha256):
    """校验已下载文件, 返回 (ok, message)。expected 为空时不拦截(只提示未校验)。"""
    if not expected_sha256:
        return True, "未提供 SHA256, 跳过校验(建议 Release 附带 SHA256SUMS)"
    try:
        actual = sha256_of_file(path)
    except Exception as exc:
        return False, "无法读取下载文件: %s" % exc
    if hmac.compare_digest(actual.lower(), expected_sha256.strip().lower()):
        return True, "SHA256 校验通过"
    return False, "SHA256 校验失败(期望 %s…, 实际 %s…)" % (
        expected_sha256[:12], actual[:12])


def download(url, dest, progress=None, timeout=60, opener=None, chunk_size=65536):
    """下载到 dest, progress(已下载, 总大小) 回调。返回 dest。"""
    req = urllib.request.Request(url, headers=_UA)
    if opener:
        ctx_resp = opener.open(req, timeout=timeout)
    else:
        ctx_resp = urllib.request.urlopen(req, timeout=timeout, context=_ssl_context())
    with ctx_resp as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(dest, "wb") as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    return dest


# ---------- 自替换脚本 ----------

def macos_apply_script(app_path, new_app_path, pid=None, stale_apps=()):
    """生成 bash 脚本: 等待当前进程退出 → 替换 .app → 去隔离属性 → 重新打开。

    stale_apps: 同目录下要清理的旧版本 .app(历史英文名 CampusNetManager.app 等),
    在替换成功后 rm -rf, 保证目录里只留最新一个。"""
    pid = pid or os.getpid()
    cleanup = ""
    for stale in (stale_apps or ()):
        if stale and os.path.normcase(os.path.abspath(stale)) != \
                os.path.normcase(os.path.abspath(app_path)):
            cleanup += 'rm -rf "%s"\n' % stale
    return """#!/bin/bash
# CampusNetManager 自更新脚本 (生成后由 App 启动, 然后 App 退出)
while kill -0 %d 2>/dev/null; do sleep 0.5; done
sleep 1
rm -rf "%s"
mv "%s" "%s"
%sxattr -dr com.apple.quarantine "%s" 2>/dev/null
open "%s"
rm -f "$0"
""" % (pid, app_path, new_app_path, app_path, cleanup, app_path, app_path)


def stale_version_patterns():
    """返回「同目录下旧版本安装包」的文件名匹配模式(用于更新后清理残留)。

    覆盖所有历史命名, 让用户目录里最终只剩当前运行的这一个 exe:
    - 校园网连接管家.exe            (v5.2.1 起中文名, 无版本号)
    - 校园网连接管家-vX.Y.Z-win64.exe
    - CampusNetManager.exe          (v5.2.0 及以前英文名, 无版本号)
    - CampusNetManager-vX.Y.Z-win64.exe / CampusNetManager_vX.Y.Z_win64.exe
    """
    return ("校园网连接管家*.exe", "CampusNetManager*.exe")


def windows_apply_script(exe_path, new_exe_path, pid=None, stale_exe=(),
                         final_exe=None):
    """生成 bat 脚本: 等待进程退出 → 替换 exe → 清理同目录旧版本 → 重启。

    exe_path:      当前正在运行的 exe 完整路径(等待其退出 + 作为兜底覆盖目标)。
    new_exe_path:  已下载的新 exe 完整路径(move 的源)。
    final_exe:     更新后希望保留的最终文件名(规范中文名「校园网连接管家.exe」)。
                   缺省时=exe_path(即覆盖原路径, 保持原文件名)。
                   若 final_exe != exe_path: 新文件落到 final_exe, 原 exe_path
                   与其它旧版本一并删除, 目录里只留这一个规范名 exe。
    stale_exe:     额外要删除的同目录旧版本 exe(历史英文名/带版本号残留)。

    编码: cmd 按系统 ANSI 代码页(中文 Windows=GBK)解码 bat —— write_apply_script
    对 .bat 用本地 ANSI 编码落盘, 中文路径(如 桌面\\校园网连接管家.exe)才能正确解析。
    find/timeout 必须用 System32 绝对路径: PATH 上若有 Git/MSYS 的 GNU find、
    GNU timeout, 裸命令名会被劫持, 导致等待循环与计时全部失效。"""
    pid = pid or os.getpid()
    sys32 = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32"
    final = final_exe or exe_path
    # move 的目标: 若 final 与 exe_path 不同, 直接落到 final; 否则覆盖 exe_path。
    move_target = final
    cleanup = ""
    # 清理名单: 旧 exe_path(若 != final) + 所有 stale, 去重且排除最终文件。
    seen = set()
    for stale in list(stale_exe or ()) + [exe_path]:
        if not stale:
            continue
        if os.path.normcase(os.path.abspath(stale)) == \
                os.path.normcase(os.path.abspath(final)):
            continue
        key = os.path.normcase(os.path.abspath(stale))
        if key in seen:
            continue
        seen.add(key)
        cleanup += 'if exist "%s" del /f /q "%s" >nul\n' % (stale, stale)
    return """@echo off
rem CampusNetManager self-update script
:wait
tasklist /FI "PID eq %d" | "%s\\find.exe" "%d" >nul
if not errorlevel 1 (
    "%s\\timeout.exe" /t 1 /nobreak >nul
    goto wait
)
"%s\\timeout.exe" /t 1 /nobreak >nul
move /y "%s" "%s" >nul
%sstart "" "%s"
del "%%~f0"
""" % (pid, sys32, pid, sys32, sys32, new_exe_path, move_target, cleanup, final)


def find_stale_executables(directory, current_exe):
    """列出目录下应清理的旧版本 exe(不含当前运行的 exe)。

    用 stale_version_patterns 的 glob 匹配, 排除 current_exe 本身 ——
    供 GUI 在生成自替换脚本前枚举, 把旧版本名单写进脚本一次性清掉。
    """
    import glob
    directory = os.path.abspath(directory)
    current = os.path.normcase(os.path.abspath(current_exe))
    stale = []
    for pattern in stale_version_patterns():
        for path in glob.glob(os.path.join(directory, pattern)):
            if os.path.isfile(path) and os.path.normcase(os.path.abspath(path)) != current:
                stale.append(path)
    return sorted(set(stale))


def find_stale_apps(directory, current_app):
    """列出目录下应清理的旧版本 .app(不含当前运行的 .app)。

    覆盖中文名「校园网连接管家.app」与历史英文名「CampusNetManager.app」两种,
    让目录里最终只留最新一个。"""
    import glob
    directory = os.path.abspath(directory)
    current = os.path.normcase(os.path.abspath(current_app))
    stale = []
    for pattern in ("校园网连接管家.app", "CampusNetManager.app"):
        for path in glob.glob(os.path.join(directory, pattern)):
            if os.path.isdir(path) and os.path.normcase(os.path.abspath(path)) != current:
                stale.append(path)
    return sorted(set(stale))


def _bat_encoding():
    """cmd 解析 bat 用的是系统 ANSI 代码页(中文 Windows=cp936)。
    不能用 locale.getpreferredencoding: Python 开 UTF-8 模式时它返回 utf-8,
    与 cmd 的实际解码代码页脱节。用 Win32 GetACP 拿真实值。"""
    try:
        import ctypes
        acp = ctypes.windll.kernel32.GetACP()
        return "cp%d" % acp
    except Exception:
        return "gbk"


def write_apply_script(content, suffix):
    fd, path = tempfile.mkstemp(suffix=suffix, prefix="cnm_update_")
    if suffix.lower() == ".bat" and os.name == "nt":
        # cmd 按系统 ANSI 代码页解码 bat; 用 UTF-8 写会把中文路径
        # (桌面\校园网连接管家.exe)变成乱码, 替换必然失败。
        encoding = _bat_encoding()
    else:
        encoding = "utf-8"
    with os.fdopen(fd, "w", encoding=encoding, errors="replace") as f:
        f.write(content)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


# ---------- 自动检查节流/跳过 (纯函数, 供 GUI 与测试) ----------

def should_auto_check(prefs, now=None, interval_hours=20):
    """距离上次检查超过 interval_hours 才自动检查; 手动检查不受限。"""
    last = (prefs or {}).get("update_last_check", "")
    if not last:
        return True
    try:
        last_dt = datetime.datetime.fromisoformat(last)
    except ValueError:
        return True
    now = now or datetime.datetime.now()
    return (now - last_dt) >= datetime.timedelta(hours=interval_hours)


def should_notify(prefs, latest_tag):
    """用户没跳过这个版本才弹窗。"""
    return (prefs or {}).get("update_skip_version", "") != latest_tag


def mark_checked(prefs, now=None):
    prefs["update_last_check"] = (now or datetime.datetime.now()).isoformat(timespec="seconds")
    return prefs
