"""Speaker score calibration from independent human-labelled validation clips."""
import json
import math
from . import store, studio


def curve(samples, recall=0.9):
    if not 0 < recall <= 1 or not samples or any(not math.isfinite(item['score']) for item in samples):
        raise ValueError('无效的召回率或声纹分数')
    positive = sum(item['target'] for item in samples)
    negative = len(samples) - positive
    if not positive or not negative: raise ValueError('标定需要正样本和负样本')
    thresholds = [max(item['score'] for item in samples) + 1e-6, *sorted({item['score'] for item in samples}, reverse=True)]
    roc = [dict(threshold=threshold,
                recall=sum(item['target'] and item['score'] >= threshold for item in samples) / positive,
                false_positive_rate=sum(not item['target'] and item['score'] >= threshold for item in samples) / negative)
           for threshold in thresholds]
    chosen = next(item for item in roc if item['recall'] >= recall)
    return dict(recommended_threshold=chosen['threshold'], recall=chosen['recall'],
                false_positive_rate=chosen['false_positive_rate'], positive_count=positive,
                negative_count=negative, roc=roc, samples=samples)


def calibrate(pid, penalty=0.5):
    if not math.isfinite(penalty) or not 0 <= penalty <= 1:
        raise ValueError('负样本影响必须在 0 到 1 之间')
    with store.project_db(pid) as db:
        clips = store.rows(db, 'SELECT * FROM candidates WHERE deleted=0')
    seeds = [item for item in clips if item['seed'] == 1 and item['status'] != 'rejected']
    positives = [item for item in clips if item['status'] == 'accepted' and item['seed'] != 1]
    negatives = [item for item in clips if item['status'] == 'rejected' and item['seed'] != 1]
    if not seeds: raise ValueError('请先选择独立的目标人物种子片段')
    if len(positives) < 50 or len(negatives) < 50:
        raise ValueError(f'需要至少 50 条非种子正样本与 50 条负样本；当前为 {len(positives)} 正、{len(negatives)} 负')
    vectors = {item['id']: json.loads(item['embedding']) for item in clips}
    used = [vectors[item['id']] for item in [*seeds, *positives, *negatives]]
    if any(not vector or any(not isinstance(value, (float, int)) or not math.isfinite(value) for value in vector) for vector in used) or len({len(vector) for vector in used}) != 1:
        raise ValueError('请先完成片段声纹分析')
    clusters = {item['speaker_cluster'] for item in seeds if item['speaker_cluster']}
    samples = []
    for item in [*positives, *negatives]:
        # Exclude the query from the negative bank to avoid a self-match advantage.
        negative_bank = [vectors[other['id']] for other in negatives if other['id'] != item['id']]
        score = studio.match_score(vectors[item['id']], [vectors[seed['id']] for seed in seeds], negative_bank,
                                   penalty=penalty, same_cluster=item['speaker_cluster'] in clusters)
        samples.append(dict(id=item['id'], score=score, target=item['status'] == 'accepted'))
    report = dict(curve(samples), model='CAM++', penalty=penalty, created_at=store.now(),
                  method='Independent seed centroid; labelled seed clips excluded; leave-one-out negative bank.')
    path = store.ROOT / 'projects' / pid / 'speaker-calibration.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report
