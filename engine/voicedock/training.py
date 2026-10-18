"""Optional SSH SFT orchestration. No remote action occurs until a job is explicitly submitted."""

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from . import store, studio

QWEN_REVISION = "022e286b98fbec7e1e916cb940cdf532cd9f488e"


def validate_host(payload):
    host = payload.get("host", "")
    user = payload.get("user", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]*", host) or not re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_\-]*", user
    ):
        raise ValueError("无效 SSH 地址")
    return f"{user}@{host}"


def remote_script(remote, epochs=10, batch=4, learning_rate=2e-6):
    if not re.fullmatch(r"/[A-Za-z0-9_./\-]+", remote) or ".." in Path(remote).parts:
        raise ValueError("远程目录必须是绝对路径，且不含空格或上级路径")
    if (
        not 1 <= int(epochs) <= 100
        or not 1 <= int(batch) <= 64
        or not 1e-8 <= float(learning_rate) <= 1e-3
    ):
        raise ValueError("训练参数超出范围")
    return f"""set -euo pipefail
cd {shlex.quote(remote)}
nvidia-smi
python3 -m venv env
env/bin/pip install qwen-tts==0.1.1
env/bin/pip install flash-attn==2.8.3.post1 --no-build-isolation
if [ ! -d Qwen3-TTS ]; then git clone https://github.com/QwenLM/Qwen3-TTS.git; fi
git -C Qwen3-TTS checkout {QWEN_REVISION}
env/bin/python Qwen3-TTS/finetuning/prepare_data.py --device cuda:0 --tokenizer_model_path Qwen/Qwen3-TTS-Tokenizer-12Hz --input_jsonl dataset/train.jsonl --output_jsonl train_with_codes.jsonl
env/bin/python Qwen3-TTS/finetuning/sft_12hz.py --init_model_path Qwen/Qwen3-TTS-12Hz-0.6B-Base --output_model_path output --train_jsonl train_with_codes.jsonl --batch_size {int(batch)} --lr {float(learning_rate)} --num_epochs {int(epochs)} --speaker_name voicedock_speaker
"""


def train(payload, jid):
    target = validate_host(payload)
    remote = payload.get("remote_dir", "/tmp/voicedock") + "/" + jid
    script = remote_script(
        remote,
        payload.get("epochs", 10),
        payload.get("batch_size", 4),
        payload.get("learning_rate", 2e-6),
    )
    dataset = Path(payload["dataset_path"]).resolve(strict=True)
    if (
        not dataset.is_relative_to((store.ROOT / "projects").resolve())
        or not (dataset / "train.jsonl").is_file()
    ):
        raise ValueError("请选择由本机项目导出的数据集")
    job = studio.JOBS[jid]
    folder = store.ROOT / "projects" / payload["project_id"] / "training" / jid
    folder.mkdir(parents=True)
    job.update(message="检查远程 GPU", progress=0.02)
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", target]
    studio.run([*ssh, "nvidia-smi --query-gpu=name,memory.total --format=csv,noheader"])
    studio.run([*ssh, "mkdir -p " + shlex.quote(remote + "/dataset")])
    # Rewrite official JSONL paths to refer to their explicit remote destination.
    upload = folder / "upload"
    upload.mkdir()
    import shutil

    shutil.copytree(dataset / "wav", upload / "wav")
    for split in ["train", "val"]:
        records = [
            json.loads(x) for x in (dataset / f"{split}.jsonl").read_text().splitlines()
        ]
        for r in records:
            for key in ["audio", "ref_audio"]:
                r[key] = remote + "/dataset/" + r[key]
        (upload / f"{split}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        )
    job.update(message="上传数据集到已配置主机", progress=0.08)
    studio.run(
        [
            "rsync",
            "-az",
            "--protect-args",
            "--",
            str(upload) + "/",
            target + ":" + remote + "/dataset/",
        ]
    )
    (folder / "remote-script.sh").write_text(script)
    job.update(message="CUDA 训练进行中", progress=0.15, loss=[])
    process = subprocess.Popen(
        [*ssh, "bash -s"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    process.stdin.write(script)
    process.stdin.close()
    with (folder / "training.log").open("w") as log:
        for line in process.stdout:
            log.write(line)
            log.flush()
            job["log"] = (job["log"] + [line.strip()])[-80:]
            match = re.search(r"loss[\s:=]+([0-9.]+)", line, re.I)
            if match:
                job["loss"].append(dict(step=len(job["loss"]), value=float(match[1])))
            if job.get("cancel"):
                process.terminate()
                raise InterruptedError("已断开训练监控；远程进程状态请在主机上核实")
    if process.wait():
        raise RuntimeError("远程训练失败，请查看训练日志")
    job.update(message="下载检查点", progress=0.8)
    studio.run(
        [
            "rsync",
            "-az",
            "--protect-args",
            "--",
            target + ":" + remote + "/output/",
            str(folder / "checkpoints") + "/",
        ]
    )
    checkpoints = sorted((folder / "checkpoints").glob("checkpoint-epoch-*"))
    if not checkpoints:
        raise RuntimeError("远程任务未输出检查点")
    job.update(message="转换最后一个检查点为 MLX（实验）", progress=0.9)
    output = folder / "model-mlx-8bit"
    conversion = subprocess.run(
        [
            sys.executable,
            "-m",
            "mlx_audio.convert",
            "--hf-path",
            str(checkpoints[-1]),
            "--mlx-path",
            str(output),
            "-q",
            "--q-bits",
            "8",
        ],
        capture_output=True,
        text=True,
    )
    (folder / "conversion.log").write_text(conversion.stdout + conversion.stderr)
    if conversion.returncode:
        raise RuntimeError(
            "检查点已下载，但 MLX 转换未通过；L1 音色保持原样。详见 conversion.log"
        )
    # No automatic registration: the converted checkpoint has not yet passed quality evaluation.
    job.update(
        state="done",
        progress=1,
        message="检查点已转换，等待质量评估；L1 保持默认",
        result=dict(path=str(folder), checkpoint=str(output), registered=False),
    )
