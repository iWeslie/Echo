import random
import pytest
from voicedock.voice_training_data import split_reviewed, overlaps, normalized_text, review_exclusions, review_confirmations, review_digest, check_current_review, require_training_ready


def row(i,**changes):
    result=dict(id=str(i),media_id='media_a',start_ms=i*1000,end_ms=i*1000+900,
                status='accepted',deleted=0,speaker_cluster='speaker_a',text=f'独立句子{i}')
    result.update(changes)
    return result


def test_only_reviewed_same_speaker_disjoint_reference_can_train():
    anchor=row(0)
    rows=[row(i) for i in range(8)]
    for r,k,v in [(row(8),'status','pending'),(row(9),'deleted',1),(row(10),'speaker_cluster','other')]:
        r[k]=v;rows.append(r)
    duplicate=row(11);duplicate.update(start_ms=100,end_ms=800);rows.append(duplicate)
    a,b,excluded=split_reviewed(rows,anchor)
    assert len(a)+len(b)==7
    assert set(excluded)=={'0','8','9','10','11'}
    assert all(x['speaker_cluster']=='speaker_a' and not overlaps(x,anchor) for x in a+b)


def test_overlapping_and_repeated_text_stay_on_one_side():
    rows=[row(i) for i in range(10)]
    rows[3]['text']='你好，世界！';rows[4]['text']='你好世界'
    rows[6].update(start_ms=5100,end_ms=5900)
    a,b,_=split_reviewed(rows,row(0))
    for group in [a,b]:
        ids={x['id'] for x in group}
        assert ('3' in ids)==('4' in ids)
        assert ('5' in ids)==('6' in ids)
    assert all(not overlaps(x,y) and normalized_text(x['text'])!=normalized_text(y['text']) for x in a for y in b)


def test_input_order_does_not_change_validation_membership():
    rows=[row(i) for i in range(10)]
    a,b,_=split_reviewed(rows,row(0));random.Random(42).shuffle(rows)
    c,d,_=split_reviewed(rows,row(0))
    assert {x['id'] for x in a}=={x['id'] for x in c}
    assert {x['id'] for x in b}=={x['id'] for x in d}


def test_repeated_audio_cannot_masquerade_as_independent_validation():
    rows=[row(i) for i in range(6)]
    for r in rows:r['text']='完全相同的话'
    with pytest.raises(ValueError):split_reviewed(rows,row(0))


def test_empty_validation_or_invalid_reference_is_rejected():
    rows=[row(i) for i in range(8)]
    with pytest.raises(ValueError):split_reviewed(rows,row(0),validation_groups=0)
    with pytest.raises(ValueError):split_reviewed(rows,row(0,status='pending'))
    with pytest.raises(ValueError):split_reviewed(rows,row(0,end_ms=0))


def test_human_mixed_speaker_rejection_excludes_overlapping_duplicates_too():
    rows=[row(i) for i in range(10)]
    bad=dict(rows[3],reason='mixed_speakers',reviewed_by='user')
    duplicate=row(11,start_ms=3100,end_ms=3800)
    rows.append(duplicate)
    train,val,excluded=split_reviewed(rows,row(0),excluded_sources=[bad])
    assert not {'3','11'} & {r['id'] for r in train+val}
    assert excluded['3']==excluded['11']=='human_reviewed_source_exclusion'
    assert all(r['status']=='accepted' for r in rows)


def test_stale_human_exclusion_cannot_silently_apply_to_edited_audio():
    rows=[row(i) for i in range(8)]
    bad=dict(rows[3],reason='mixed_speakers',reviewed_by='user')
    rows[3]['start_ms']+=10
    with pytest.raises(ValueError,match='重新核对'):
        split_reviewed(rows,row(0),excluded_sources=[bad])


def test_human_review_cannot_cross_voice_or_reference():
    review=dict(schema=1,voice_id='v',project_id='p',reference_sha256='digest',excluded_sources=[])
    assert review_exclusions(review,'v','p','digest')==[]
    for values in [('other','p','digest'),('v','other','digest'),('v','p','changed')]:
        with pytest.raises(ValueError):review_exclusions(review,*values)
    assert review_digest(review)==review_digest(dict(reversed(list(review.items()))))


def test_old_dataset_cannot_skip_a_later_user_role_correction():
    review=dict(schema=1,voice_id='v',excluded_sources=[{'id':'mixed'}])
    with pytest.raises(ValueError,match='重新提取'):
        check_current_review({},review)
    with pytest.raises(ValueError):
        check_current_review(dict(source_review_sha256=review_digest(review)),review)
    manifest=dict(source_review=review,source_review_sha256=review_digest(review))
    check_current_review(manifest,review)
    with pytest.raises(ValueError):
        check_current_review(manifest,dict(review,excluded_sources=[{'id':'additional'}]))
    with pytest.raises(ValueError):
        check_current_review(dict(manifest,source_review_sha256='stale'),None)


def confirmation(r):
    return dict(r, reviewed_by='user', target_role_confirmed=True, sha256='a'*64)


def test_explicit_role_positives_do_not_admit_unconfirmed_same_cluster():
    rows=[row(i) for i in range(10)]
    confirmed=[confirmation(r) for r in rows[1:6]]
    train,val,excluded=split_reviewed(rows,rows[0],confirmed_sources=confirmed)
    assert {r['id'] for r in train+val}=={'1','2','3','4','5'}
    assert all(excluded[str(i)]=='target_role_not_human_confirmed' for i in range(6,10))


@pytest.mark.parametrize('changes',[
    dict(text='改过的台词'),dict(start_ms=1010),dict(end_ms=1800),
    dict(target_role_confirmed=False),dict(reviewed_by='automatic'),dict(sha256=''),
])
def test_stale_or_automatic_role_positives_cannot_train(changes):
    rows=[row(i) for i in range(8)]
    confirmed=[confirmation(r) for r in rows[1:6]]
    confirmed[0].update(changes)
    with pytest.raises(ValueError,match='重新核对'):
        split_reviewed(rows,rows[0],confirmed_sources=confirmed)


def test_missing_duplicate_or_contradictory_role_confirmation_is_rejected():
    rows=[row(i) for i in range(8)]
    confirmed=[confirmation(r) for r in rows[1:6]]
    for invalid in [confirmed+[confirmed[0]],confirmed+[confirmation(row(100))]]:
        with pytest.raises(ValueError):split_reviewed(rows,rows[0],confirmed_sources=invalid)
    bad=dict(rows[1],reviewed_by='user',reason='mixed_speakers')
    with pytest.raises(ValueError,match='冲突'):
        split_reviewed(rows,rows[0],confirmed_sources=confirmed,excluded_sources=[bad])


def test_insufficient_human_roles_never_fall_back_to_automatic_cluster():
    rows=[row(i) for i in range(20)]
    for confirmed in [[],[confirmation(r) for r in rows[1:4]]]:
        with pytest.raises(ValueError,match='目标角色人工确认'):
            split_reviewed(rows,rows[0],confirmed_sources=confirmed)


def test_confirmation_list_is_voice_bound_and_absence_differs_from_empty():
    review=dict(schema=1,voice_id='v',project_id='p',reference_sha256='digest',excluded_sources=[])
    assert review_confirmations(None,'v','p','digest') is None
    assert review_confirmations(review,'v','p','digest') is None
    assert review_confirmations(dict(review,confirmed_sources=[]),'v','p','digest')==[]
    with pytest.raises(ValueError):review_confirmations(dict(review,confirmed_sources={}), 'v','p','digest')
    with pytest.raises(ValueError):review_confirmations(dict(review,confirmed_sources=[]), 'other','p','digest')


def test_explicit_original_role_review_overrides_automatic_cluster_without_mutation():
    rows=[row(i) for i in range(8)]
    rows[1]['speaker_cluster']='automatic_different_group'
    confirmed=[confirmation(r) for r in rows[1:6]]
    train,val,_=split_reviewed(rows,rows[0],confirmed_sources=confirmed)
    assert '1' in {r['id'] for r in train+val}
    assert rows[1]['speaker_cluster']=='automatic_different_group'


def test_training_only_approval_preserves_native_pending_status():
    rows=[row(i) for i in range(8)]
    rows[1].update(status='pending',speaker_cluster='')
    confirmed=[confirmation(r) for r in rows[1:6]]
    confirmed[0].update(training_use_approved=True,approval_scope='voice_training_only',project_status_at_review='pending')
    train,val,_=split_reviewed(rows,rows[0],confirmed_sources=confirmed)
    assert '1' in {r['id'] for r in train+val}
    assert rows[1]['status']=='pending'


@pytest.mark.parametrize('changes',[
    {},dict(training_use_approved=True),
    dict(training_use_approved=True,approval_scope='automatic',project_status_at_review='pending'),
    dict(training_use_approved=True,approval_scope='voice_training_only',project_status_at_review='accepted'),
])
def test_pending_role_label_alone_cannot_approve_training(changes):
    rows=[row(i) for i in range(8)]
    rows[1]['status']='pending'
    confirmed=[confirmation(r) for r in rows[1:6]];confirmed[0].update(changes)
    with pytest.raises(ValueError,match='训练用途确认'):
        split_reviewed(rows,rows[0],confirmed_sources=confirmed)


def test_explicit_training_rejection_cannot_be_overridden_by_native_accepted_status():
    rows=[row(i) for i in range(8)]
    confirmed=[confirmation(r) for r in rows[1:6]]
    confirmed[0]['training_use_approved']=False
    with pytest.raises(ValueError,match='重新核对'):
        split_reviewed(rows,rows[0],confirmed_sources=confirmed)


def test_user_deleted_dirty_candidate_remains_excluded_without_blocking_other_data():
    rows=[row(i) for i in range(9)]
    rows[8].update(status='pending',deleted=1)
    bad=dict(rows[8],reason='user_deleted_dirty',reviewed_by='user')
    train,val,excluded=split_reviewed(rows,rows[0],excluded_sources=[bad])
    assert '8' not in {r['id'] for r in train+val} and excluded['8']=='not_accepted'


def test_deleted_pending_positive_cannot_override_native_delete():
    rows=[row(i) for i in range(8)];rows[1].update(status='pending',deleted=1)
    confirmed=[confirmation(r) for r in rows[1:6]]
    confirmed[0].update(training_use_approved=True,approval_scope='voice_training_only',project_status_at_review='pending')
    with pytest.raises(ValueError,match='已删除'):
        split_reviewed(rows,rows[0],confirmed_sources=confirmed)


def test_user_new_material_plan_prevents_old_data_retraining():
    require_training_ready(None)
    require_training_ready({})
    with pytest.raises(ValueError,match='新原声'):
        require_training_ready(dict(retraining_deferred_pending_new_material=True))
