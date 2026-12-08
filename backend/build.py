"""Cross-platform build script for Lambda deployment zips (Linux x86_64, Python 3.12)."""
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
BUILD_DIR = os.path.join(ROOT, "build")


def zip_dir(src: str, dest: str) -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(src):
            for name in sorted(files):
                full = os.path.join(root, name)
                arc = os.path.relpath(full, src).replace(os.sep, "/")
                zf.write(full, arc)


def main() -> None:
    if os.path.exists(BUILD_DIR):
        shutil.rmtree(BUILD_DIR)
    proc_dir = os.path.join(BUILD_DIR, "processor")
    api_dir = os.path.join(BUILD_DIR, "api")
    os.makedirs(proc_dir, exist_ok=True)
    os.makedirs(api_dir, exist_ok=True)

    subprocess.check_call(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-r",
            os.path.join(ROOT, "processor", "requirements.txt"),
            "--platform",
            "manylinux2014_x86_64",
            "--implementation",
            "cp",
            "--python-version",
            "3.12",
            "--only-binary=:all:",
            "--target",
            proc_dir,
            "--default-timeout=120",
            "--retries",
            "5",
            "--quiet",
        ]
    )

    shutil.copy2(os.path.join(ROOT, "processor", "handler.py"), os.path.join(proc_dir, "handler.py"))
    shutil.copy2(os.path.join(ROOT, "api", "handler.py"), os.path.join(api_dir, "handler.py"))

    zip_dir(proc_dir, os.path.join(BUILD_DIR, "processor.zip"))
    zip_dir(api_dir, os.path.join(BUILD_DIR, "api.zip"))
    print("Built: backend/build/processor.zip backend/build/api.zip")


if __name__ == "__main__":
    main()
