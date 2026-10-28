import importlib.util
from pathlib import Path

path = Path(__file__).resolve().parents[2]/'Tools/asr_bench.py'
spec = importlib.util.spec_from_file_location('asr_bench',path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_language_rates_keep_missing_language_out_of_averages():
    result=module.rates('Hello world','Hello worlds')
    assert result['cer'] is None and result['char_count']==0
    assert result['wer']==0.5 and result['word_errors']==1 and result['word_count']==2


def test_mixed_language_errors_are_weighted_by_their_own_denominators():
    result=module.rates('你好 SwiftUI macOS','您好 SwiftUI macOS')
    assert result['char_count']==2 and result['char_errors']==1 and result['cer']==0.5
    assert result['word_count']==2 and result['word_errors']==0 and result['wer']==0
