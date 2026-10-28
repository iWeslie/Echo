import pytest
from voicedock.calibration import curve


def test_recall_threshold_and_roc_use_actual_positive_negative_counts():
    samples=[dict(target=True,score=0.50+i*0.01) for i in range(50)]
    samples += [dict(target=False,score=0.01+i*0.01) for i in range(50)]
    result=curve(samples)
    assert result['recommended_threshold']==pytest.approx(0.55)
    assert result['recall']==pytest.approx(0.9) and result['false_positive_rate']==0
    assert result['positive_count']==50 and result['negative_count']==50
    assert result['roc'][0]['recall']==0 and result['roc'][-1]['recall']==1


def test_calibration_refuses_missing_class_or_nonfinite_score():
    for samples in [[dict(target=True,score=1)], [dict(target=True,score=float('nan')),dict(target=False,score=0)]]:
        with pytest.raises(ValueError): curve(samples)
def test_calibration_rejects_invalid_penalty():
    from voicedock.calibration import calibrate
    import pytest
    for value in [-1, 2, float('nan')]:
        with pytest.raises(ValueError, match='负样本'): calibrate('unused', value)


def test_negative_bank_cannot_increase_a_score():
    from voicedock.studio import match_score
    assert match_score([1.,0.], [[1.,0.]], [[-1.,0.]]) == match_score([1.,0.], [[1.,0.]])


def test_independent_calibration_persists_report_with_synthetic_vectors():
    import json
    from voicedock import store
    from voicedock.calibration import calibrate
    project = store.create_project('synthetic calibration math fixture')
    with store.project_db(project['id']) as db:
        for index in range(101):
            seed = int(index == 0)
            positive = index <= 50
            vector = [1., index / 500.] if positive else [0.1, 1.]
            db.execute('INSERT INTO candidates(id,media_id,start_ms,end_ms,dur_s,status,seed,embedding) VALUES(?,?,?,?,?,?,?,?)',
                       (f'cal-{index}', 'media', 0, 4000, 4, 'accepted' if positive else 'rejected', seed, json.dumps(vector)))
    report = calibrate(project['id'])
    assert report['positive_count'] == 50 and report['negative_count'] == 50
    assert report['recall'] >= .9 and len(report['samples']) == 100
    assert all(sample['id'] != 'cal-0' for sample in report['samples'])
    saved = json.loads((store.ROOT / 'projects' / project['id'] / 'speaker-calibration.json').read_text())
    assert saved['recommended_threshold'] == report['recommended_threshold']
