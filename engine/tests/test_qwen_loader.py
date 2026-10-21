import json
import pytest
from tokenizers.pre_tokenizers import ByteLevel
from voicedock.qwen_loader import QwenTokenizer


def tokenizer_files(path):
    vocab = {token: i for i, token in enumerate(sorted(ByteLevel.alphabet()))}
    vocab.update({"<|im_start|>": 256, "<|im_end|>": 257})
    (path / "vocab.json").write_text(json.dumps(vocab))
    (path / "merges.txt").write_text("#version: 0.2\n")
    config = dict(tokenizer_class="Qwen2Tokenizer", add_prefix_space=False, add_bos_token=False,
        added_tokens_decoder={str(vocab[token]): dict(content=token, special=True,
            lstrip=False, rstrip=False, normalized=False, single_word=False)
            for token in ("<|im_start|>", "<|im_end|>")})
    (path / "tokenizer_config.json").write_text(json.dumps(config))
    return vocab, config


def test_special_tokens_are_exact_and_unicode_uses_original_byte_vocabulary(tmp_path):
    vocab, _ = tokenizer_files(tmp_path)
    tokenizer = QwenTokenizer(tmp_path)
    assert tokenizer.encode("<|im_start|>assistant\n")[0] == 256
    assert tokenizer.encode("<|im_end|>") == [257]
    assert tokenizer.encode("é") == tokenizer.encode("e\u0301")
    for text in ("你好，世界！", "It's GPT 6.1", "\n hello\t😀\n", "中 English 文"):
        encoded = tokenizer.encode(text)
        assert all(0 <= value < len(vocab) for value in encoded)
        assert tokenizer.raw.decode(encoded) == text


@pytest.mark.parametrize("change", ["class", "bos", "special-id"])
def test_incompatible_tokenizer_cannot_silently_change_token_ids(tmp_path, change):
    _, config = tokenizer_files(tmp_path)
    if change == "class": config["tokenizer_class"] = "DifferentTokenizer"
    if change == "bos": config["add_bos_token"] = True
    if change == "special-id": config["added_tokens_decoder"]["999"] = config["added_tokens_decoder"].pop("256")
    (tmp_path / "tokenizer_config.json").write_text(json.dumps(config))
    with pytest.raises(ValueError):
        QwenTokenizer(tmp_path)
