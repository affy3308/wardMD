import hashlib
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

MODEL_URL = "https://argos-net.com/v1/translate-en_ru-1_9.argosmodel"
MODEL_SHA256 = "591d743ae103752b88ffc38785c50421320f4eff93c8967e0d3d2e14d4e27811"
MODEL_ROOT = "translate-en_ru-1_9"
REQUIRED_FILES = {
    "sentencepiece.model": f"{MODEL_ROOT}/sentencepiece.model",
    "metadata.json": f"{MODEL_ROOT}/metadata.json",
    "README.md": f"{MODEL_ROOT}/README.md",
    "model/model.bin": f"{MODEL_ROOT}/model/model.bin",
    "model/config.json": f"{MODEL_ROOT}/model/config.json",
    "model/shared_vocabulary.json": f"{MODEL_ROOT}/model/shared_vocabulary.json",
}


def model_ready(directory: Path) -> bool:
    return all(
        (directory / name).is_file() and (directory / name).stat().st_size > 0
        for name in REQUIRED_FILES
    )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def install_model(directory: Path, url: str = MODEL_URL) -> None:
    if model_ready(directory):
        print("WARDMD_TRANSLATION_MODEL_READY")
        return
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="wardmd-translation-", dir=directory.parent) as temporary:
        temporary_path = Path(temporary)
        archive_path = temporary_path / "model.argosmodel"
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 WardMD/1.0"})
        with urllib.request.urlopen(request, timeout=90) as response, archive_path.open("wb") as target:
            shutil.copyfileobj(response, target, length=1024 * 1024)
        if file_sha256(archive_path) != MODEL_SHA256:
            raise RuntimeError("Translation model checksum does not match the pinned English-Russian release")
        extracted = temporary_path / "model"
        extracted.mkdir()
        with zipfile.ZipFile(archive_path) as archive:
            for relative, member in REQUIRED_FILES.items():
                destination = extracted / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, destination.open("wb") as target:
                    shutil.copyfileobj(source, target)
        if not model_ready(extracted):
            raise RuntimeError("Translation model archive is incomplete")
        if directory.exists():
            shutil.rmtree(directory)
        extracted.replace(directory)
    print(f"WARDMD_TRANSLATION_MODEL_INSTALLED={directory}")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/translation-model")
    install_model(target)
