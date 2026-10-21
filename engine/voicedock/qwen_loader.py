"""Offline Qwen Base loader without importing an unused PyTorch runtime.

Architecture/weight loading follows pinned mlx-audio (MIT, Prince Canuma and
contributors). Qwen2 tokenizer setup follows transformers' tokenization_qwen2.py
(Copyright 2024 Qwen/Alibaba/HuggingFace, Apache-2.0). Only its encode interface
is needed by Qwen Base. Vocabulary, merges, added tokens, normalization and
pre-tokenization are identical; no replacement vocabulary or approximate BPE.
"""
import json
from pathlib import Path


class QwenTokenizer:
    def __init__(self, path):
        from tokenizers import AddedToken, Regex, Tokenizer, decoders, normalizers, pre_tokenizers
        from tokenizers.models import BPE

        path = Path(path)
        config = json.loads((path / "tokenizer_config.json").read_text())
        if config.get("tokenizer_class") not in ("Qwen2Tokenizer", "Qwen2TokenizerFast") or config.get("add_bos_token"):
            raise ValueError("本地语音模型的分词器配置不受支持")
        self.raw = Tokenizer(BPE.from_file(
            str(path / "vocab.json"), str(path / "merges.txt"),
            dropout=None, unk_token=None, continuing_subword_prefix="",
            end_of_word_suffix="", fuse_unk=False, byte_fallback=False))
        self.raw.decoder = decoders.ByteLevel()
        self.raw.normalizer = normalizers.NFC()
        pattern = r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
        self.raw.pre_tokenizer = pre_tokenizers.Sequence([
            pre_tokenizers.Split(Regex(pattern), behavior="isolated", invert=False),
            pre_tokenizers.ByteLevel(add_prefix_space=config.get("add_prefix_space", False), use_regex=False),
        ])
        for index, value in sorted(config["added_tokens_decoder"].items(), key=lambda pair: int(pair[0])):
            self.raw.add_tokens([AddedToken(**value)])
            if self.raw.token_to_id(value["content"]) != int(index):
                raise ValueError("本地语音模型的特殊词编号不一致")

    def encode(self, text, **kwargs):
        return self.raw.encode(text, add_special_tokens=kwargs.get("add_special_tokens", True)).ids


def load_model(path):
    """Same model, quantization and codec as upstream, with strict load errors."""
    import mlx.core as mx
    from mlx_audio.utils import apply_quantization, load_weights
    from mlx_audio.tts.models.qwen3_tts.qwen3_tts import Model, ModelConfig, Qwen3TTSSpeechTokenizer
    from mlx_audio.tts.models.qwen3_tts.config import (
        Qwen3TTSTokenizerConfig, Qwen3TTSTokenizerEncoderConfig,
        Qwen3TTSTokenizerDecoderConfig, filter_dict_for_dataclass,
    )

    path = Path(path)
    config = json.loads((path / "config.json").read_text())
    config["model_path"] = str(path)
    model = Model(ModelConfig.from_dict(config))
    weights = model.sanitize(load_weights(path))
    apply_quantization(model, config, weights, model.model_quant_predicate)
    model.load_weights(list(weights.items()), strict=True)
    mx.eval(model.parameters())
    model.eval()
    model.tokenizer = QwenTokenizer(path)

    folder = path / "speech_tokenizer"
    config = json.loads((folder / "config.json").read_text())
    nested = {}
    for key, kind in (("encoder_config", Qwen3TTSTokenizerEncoderConfig),
                      ("decoder_config", Qwen3TTSTokenizerDecoderConfig)):
        if key in config:
            nested[key] = kind(**filter_dict_for_dataclass(kind, config[key]))
    codec_config = Qwen3TTSTokenizerConfig(**nested)
    for key, value in config.items():
        if key not in nested and hasattr(codec_config, key):
            setattr(codec_config, key, value)
    codec = Qwen3TTSSpeechTokenizer(codec_config)
    weights = {}
    for file in sorted(folder.glob("*.safetensors")):
        weights.update(mx.load(str(file)))
    if not weights:
        raise ValueError("本地语音模型缺少声码器权重")
    codec.load_weights(list(codec.sanitize(weights).items()), strict=False)
    mx.eval(codec.parameters())
    codec.eval()
    if codec.encoder_model is not None:
        quantizer = codec.encoder_model.quantizer
        for layer in list(quantizer.rvq_first.vq.layers) + list(quantizer.rvq_rest.vq.layers):
            layer.codebook.update_in_place()
    model.load_speech_tokenizer(codec)
    from .qwen_codec import repair_streaming_upsamples, compile_streaming_wave
    repair_streaming_upsamples(model.speech_tokenizer.decoder)
    compile_streaming_wave(model.speech_tokenizer.decoder)
    model.speech_tokenizer.decoder = mx.compile(model.speech_tokenizer.decoder)
    generation = path / "generation_config.json"
    if generation.exists():
        model.load_generate_config(json.loads(generation.read_text()))
    return model
