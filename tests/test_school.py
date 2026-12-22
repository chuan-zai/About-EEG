import json
import pytest
from eeg_transfer.summarize import summarize


def test_school_pairing_and_missing_secondary(tmp_path):
    cfg=json.loads(open('configs/school.json').read())
    suite=dict(suite_config=cfg,runs=[],evaluation_hashes={},
               **{k:cfg[k] for k in ('subjects','seeds','groups')})
    for subject in cfg['subjects']:
        masks={'test_random25':'p','test_outside14':'q'}
        suite['evaluation_hashes'][str(subject)]=masks
        for seed in cfg['seeds']:
            for group in cfg['groups']:
                folder=tmp_path/f'{subject}-{seed}-{group}'
                folder.mkdir()
                suite['runs'].append(dict(id=folder.name,output=str(folder),group=group,subject=subject,
                                          seed=seed,data_sha256='x',plans_sha256='y'))
                (folder/'status.json').write_text('{"state":"complete"}')
                (folder/'manifest.json').write_text(json.dumps(dict(group=group,config=dict(cfg['template'],seed=seed,data_path=f'data/processed/S{subject:02d}.npz'),
                     data_sha256='x',package_sha256='y',initial_weights_sha256=str(seed))))
                # Synthetic arithmetic fixture only.
                v={'A0':3,'A2':subject+seed-42+3,'A2_exposure':4}[group]*1e-6
                scores={k:dict(protocol=k[5:],plan_sha256=h,overall=dict(rmse_V=v,regions={
                    r:dict(target_elements=1,rmse_V=v) for r in ('inside8','outside14')})) for k,h in masks.items()}
                (folder/'evaluation.json').write_text(json.dumps(scores))
    path=tmp_path/'suite.json'
    path.write_text(json.dumps(suite))
    result=summarize(path,tmp_path/'out')['statistics']
    assert result['primary']['subjects']==9
    assert result['primary']['mean_delta']==pytest.approx(5.5)
    assert result['mean_control']==pytest.approx(4.5)
    scores['test_outside14']['plan_sha256']='changed'
    (folder/'evaluation.json').write_text(json.dumps(scores))
    with pytest.raises(ValueError,match='mask'):
        summarize(path,tmp_path/'out')
    del scores['test_outside14']
    (folder/'evaluation.json').write_text(json.dumps(scores))
    assert summarize(path,tmp_path/'out')['statistics'] is None
