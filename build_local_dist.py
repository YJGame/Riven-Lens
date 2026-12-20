# -*- coding: utf-8 -*-
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "裂罅透镜"
DIST_DATA = ROOT / "dist" / APP_NAME / "data"


def _resolve_pyinstaller() -> Path:
    candidates = [
        ROOT / ".venv_build" / "Scripts" / "pyinstaller.exe",
        Path(tempfile.gettempdir()) / "riven_lens_test_venv" / "Scripts" / "pyinstaller.exe",
        ROOT / ".venv" / "Scripts" / "pyinstaller.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    which_pyi = shutil.which("pyinstaller")
    if which_pyi:
        return Path(which_pyi)

    # Auto-bootstrap .venv_build if no PyInstaller environment exists
    venv_dir = ROOT / ".venv_build"
    venv_py = venv_dir / "Scripts" / "python.exe"
    venv_pyi = venv_dir / "Scripts" / "pyinstaller.exe"
    print(f"[0/4] 未检测到打包环境，正在自动创建纯净构建环境 {venv_dir} ...")
    subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
    subprocess.run([str(venv_py), "-m", "pip", "install", "--upgrade", "pip", "-q"], check=True)
    subprocess.run([str(venv_py), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt"), "pyinstaller", "-q"], check=True)
    if not venv_pyi.is_file():
        raise FileNotFoundError(f"PyInstaller installation failed: {venv_pyi} not found")
    return venv_pyi


def main():
    print(f"[1/4] 检查并关闭运行中的 {APP_NAME}.exe ...")
    subprocess.run(
        ["taskkill", "/F", "/IM", f"{APP_NAME}.exe"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    backup_dir = None
    if DIST_DATA.exists():
        files = [p for p in DIST_DATA.rglob("*") if p.is_file()]
        if files:
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_dir = Path(tempfile.gettempdir()) / f"riven_lens_data_backup_{ts}"
            shutil.copytree(DIST_DATA, backup_dir)
            print(f"[2/4] 已备份 {len(files)} 个个人配置与缓存文件 -> {backup_dir}")
        else:
            print("[2/4] 提示：dist/data 目录为空，无需备份。")
    else:
        print(f"[2/4] 提示：未找到旧目录 {DIST_DATA}，跳过备份。")

    pyinstaller = _resolve_pyinstaller()
    print(f"[3/4] 使用 {pyinstaller} 执行 PyInstaller 打包...")
    res = subprocess.run([str(pyinstaller), "RivenOverlay.spec", "--noconfirm"], cwd=ROOT)
    if res.returncode != 0:
        print(f"\n打包失败（退出码 {res.returncode}）！数据备份仍安全保留在：{backup_dir}")
        sys.exit(res.returncode)

    if backup_dir and backup_dir.exists():
        DIST_DATA.mkdir(parents=True, exist_ok=True)
        shutil.copytree(backup_dir, DIST_DATA, dirs_exist_ok=True)
        restored = [p for p in DIST_DATA.rglob("*") if p.is_file()]
        print(f"[4/4] 已恢复 {len(restored)} 个文件到 {DIST_DATA}")
        shutil.rmtree(backup_dir, ignore_errors=True)

    print(f"\n打包完成！产物路径：dist\\{APP_NAME}\\{APP_NAME}.exe")


if __name__ == "__main__":
    main()
