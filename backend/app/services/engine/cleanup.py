"""File cleanup for confirmed Runner deletions. All filesystem work runs in a worker."""

import errno
import stat
from os import stat_result
from pathlib import Path


def _targets(paths: list[str]) -> list[Path]:
    paths_set = {Path(raw) for raw in paths if raw}
    targets = set(paths_set)
    for path in paths_set:
        if not path.is_dir() and not path.name.endswith(".xltd"):
            targets.add(Path(str(path) + ".xltd"))
    return sorted(targets, key=lambda path: (len(path.parts), str(path)), reverse=True)


def _identity(info: stat_result) -> str:
    # Directory times change when their children are removed. Only rmdir is allowed.
    stamp = "" if stat.S_ISDIR(info.st_mode) else str(info.st_ctime_ns)
    return f"{info.st_dev}:{info.st_ino}:{stamp}"


def capture_paths(paths: list[str]) -> dict[str, str]:
    """A delayed deletion may only affect objects observed before sending the request."""
    snapshot = {}
    for path in _targets(paths):
        try:
            snapshot[str(path)] = _identity(path.lstat())
        except OSError:
            continue
    return snapshot


def _empty_partial(path: Path) -> bool:
    info = path.lstat()
    return path.name.endswith(".xltd") and stat.S_ISREG(info.st_mode) and info.st_size == 0


def cleanup_paths(
    paths: list[str],
    roots: list[Path],
    protected_paths: list[str] | None = None,
    *,
    snapshot: dict[str, str] | None = None,
    candidates: list[str] | None = None,
    approved: set[str] | None = None,
) -> list[str]:
    """Only unlink associated files and explicitly reviewed empty partials. Never recurse."""
    bases = [root.resolve() for root in roots]
    protected = {
        Path(raw + suffix).resolve() for raw in protected_paths or [] for suffix in ("", ".xltd")
    }

    def in_use(target: Path) -> bool:
        return target in protected or any(parent in protected for parent in target.parents)

    errors: list[str] = []
    targets = _targets(paths)
    associated = set(targets)
    for path in targets:
        try:
            target = path.resolve()
            if target in bases or not any(target.is_relative_to(base) for base in bases):
                errors.append(f"未删除不在下载目录内的路径：{path.name}")
                continue
            info = path.lstat()
            if in_use(target):
                errors.append(f"文件仍被其他下载任务使用：{path.name}")
                continue
            directory = stat.S_ISDIR(info.st_mode)
            if directory and candidates is not None:
                # Only inspect direct children. A directory may contain unrelated downloads.
                for child in path.iterdir():
                    if child in associated or not child.name.endswith(".xltd"):
                        continue
                    try:
                        if not _empty_partial(child) or in_use(child.resolve()):
                            continue
                        if approved and str(child) in approved and snapshot is None:
                            child.unlink()
                        else:
                            candidates.append(str(child))
                    except FileNotFoundError:
                        continue
            if snapshot is not None and snapshot.get(str(path)) != _identity(info):
                errors.append(f"无法确认原文件，已保留：{path.name}")
                continue
            if directory:
                path.rmdir()
            else:
                path.unlink(missing_ok=True)
        except FileNotFoundError:
            continue
        except OSError as error:
            reason = {
                errno.ENOTEMPTY: "目录内仍有其他文件，已保留",
                errno.EACCES: "文件清理权限不足",
                errno.EPERM: "文件清理权限不足",
                errno.EROFS: "文件所在目录为只读",
                errno.EBUSY: "文件正在使用中",
            }.get(error.errno or 0, "文件清理失败")
            errors.append(f"{reason}：{path.name}")
    return errors
