"""Pinned local separation assets, installed explicitly before inference."""
import hashlib
import shutil
from pathlib import Path

MODEL = 'model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt'
CONFIG = MODEL.removesuffix('.ckpt') + '.yaml'
REPO = 'Pragmaticl/music-source-separation-training-model'
REVISION = '194fa007221abd441c6cb3022ce3ae7bfb46d6a5'
SHA256 = '21b9d0958e35b8ebfbe2afe69bbd5444e5ffe2f5d80ae0d583b833d2f3c0d139'


def verify(path):
    with Path(path).open('rb') as source:
        if hashlib.file_digest(source, 'sha256').hexdigest() != SHA256:
            raise ValueError('人声分离权重校验失败，请重新下载本地模型')


def install_config(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name('assets') / CONFIG, folder / CONFIG)


def download(folder, progress=None, tqdm_class=None, endpoint="https://huggingface.co"):
    folder = Path(folder)
    target = folder / MODEL
    install_config(folder)
    if not target.exists():
        from huggingface_hub import hf_hub_download
        source = Path(hf_hub_download(REPO, MODEL, revision=REVISION, tqdm_class=tqdm_class, endpoint=endpoint, token=False))
        verify(source)
        temporary = target.with_suffix('.partial')
        shutil.copyfile(source, temporary)
        temporary.replace(target)
    verify(target)
    if progress:
        progress(dict(downloaded_bytes=target.stat().st_size, total_bytes=target.stat().st_size))
    return str(target)


def local_separator(folder, **kwargs):
    from audio_separator.separator import Separator
    folder = Path(folder)
    path = folder / MODEL
    if not path.exists():
        raise ValueError('请先在设置中下载人声分离模型')
    verify(path)
    install_config(folder)

    class VerifiedSeparator(Separator):
        def download_model_files(self, filename):
            if filename != MODEL:
                raise ValueError('请选择已验证的人声分离模型')
            self.model_is_uvr_vip = False
            self.model_friendly_name = 'Mel-Band RoFormer (verified local model)'
            return MODEL, 'MDXC', self.model_friendly_name, str(path), CONFIG

    return VerifiedSeparator(model_file_dir=str(folder), **kwargs)
