"""Summarize fixed complete run lists; never choose seeds by performance."""
import argparse
import json
from pathlib import Path
import numpy as np
from .regions import compare_to_a0
from .statistics import subject_inference, holm


def school_results(suite, loaded):
    """All statistics use subjects, after within-subject seed averaging."""
    rows = []
    for subject in suite['subjects']:
        values = []
        for seed in suite['seeds']:
            pairs = [loaded[subject, seed, group] for group in suite['groups']]
            if len({m['initial_weights_sha256'] for m, _ in pairs}) != 1:
                raise ValueError('Paired initialization differs')
            a0, mixed, exposure = [scores['test_random25'] for _, scores in pairs]
            contrast = compare_to_a0(mixed, a0)
            control = compare_to_a0(mixed, exposure)
            values.append([x['overall']['rmse_V'] for x in (a0,mixed,exposure)] +
                          [contrast['global']['delta_V'], control['global']['delta_V'],
                           contrast['inside8']['delta_V'], contrast['outside14']['delta_V']])
        means = np.mean(values, axis=0)*1e6
        rows.append(dict(subject=subject, **dict(zip(
            ['A0','A2','A2_exposure','delta','control','inside8','outside14'], means.tolist()))))
    differences = [r['delta'] for r in rows]
    return {'unit':'µV', 'subjects':rows, 'primary':subject_inference(differences,family_size=1),
            'worse':sum(x>0 for x in differences),
            'mean_control':float(np.mean([r['control'] for r in rows]))}


def summarize(manifest_path,out):
    suite=json.loads(Path(manifest_path).read_text()); runs=suite['runs']; loaded={}; missing=[]
    school = suite.get('suite_config',{}).get('status') == 'school_v1'
    if school and (suite['subjects'] != list(range(1,10)) or suite['seeds'] != [42,43]
                   or suite['groups'] != ['A0','A2','A2_exposure']):
        raise ValueError('School design changed')
    expected_keys = {(s,t,g) for s in suite['subjects'] for t in suite['seeds'] for g in suite['groups']}
    if len(runs)!=len(expected_keys) or {(r['subject'],r['seed'],r['group']) for r in runs}!=expected_keys:
        raise ValueError('Incomplete or duplicate run descriptors')
    subject_data, packages = {}, {}
    for r in runs:
        root=Path(r['output'])
        if not (root/'evaluation.json').exists() or not (root/'status.json').exists():
            missing.append(r['id']); continue
        if json.loads((root/'status.json').read_text())['state']!='complete':
            missing.append(r['id']); continue
        m=json.loads((root/'manifest.json').read_text())
        if m['group']!=r['group'] or m['config']['seed']!=r['seed'] or m['data_sha256']!=r['data_sha256'] or m['package_sha256']!=r['plans_sha256']:
            raise ValueError('Run manifest does not match preregistered run list')
        if school:
            if m['config'].get('data_path') != f"data/processed/S{r['subject']:02d}.npz":
                raise ValueError('Subject path differs from school plan')
            if m['data_sha256'] != subject_data.setdefault(r['subject'],m['data_sha256']):
                raise ValueError('Subject data changed between groups')
            if m['package_sha256'] != packages.setdefault((r['subject'],r['seed']),m['package_sha256']):
                raise ValueError('Paired package changed')
        expected_config=suite.get('suite_config',{}).get('template',{})
        if any(m['config'].get(k)!=v for k,v in expected_config.items()):
            raise ValueError('Run hyperparameters differ from locked suite')
        scores=json.loads((root/'evaluation.json').read_text())
        if not all('test_'+p in scores for p in ('random25','outside14')):
            missing.append(r['id']); continue
        hashes = suite['evaluation_hashes'][str(r['subject'])]
        for protocol in ('random25','outside14'):
            key = 'test_'+protocol
            if scores[key]['protocol'] != protocol or scores[key]['plan_sha256'] != hashes.get(key):
                raise ValueError('Evaluation mask changed')
        loaded[(r['subject'],r['seed'],r['group'])]=(m,scores)
    result=summarize_loaded(suite,loaded,missing)
    Path(out).write_text(json.dumps(result,indent=2,allow_nan=False))
    return result

def summarize_loaded(suite,loaded,missing):
    runs=suite["runs"]
    school = suite.get("suite_config",{}).get("status") == "school_v1"
    result={'expected_runs':len(runs),'available_test_runs':len(loaded),'missing_runs':missing,'complete':not missing,'statistics':None,'comparisons':[]}
    # No incomplete-case inferential results: avoid accidental seed/subject selection.
    if not missing and school:
        result['statistics'] = school_results(suite, loaded)
    elif not missing:
        effects={g:[] for g in ('A1','A2','A3')}; selection={g:[] for g in effects}
        for subject in suite['subjects']:
            per_group={g:[] for g in effects}
            for seed in suite['seeds']:
                baseline,ref=loaded[(subject,seed,'A0')]
                for g in suite['groups']:
                    m,scores=loaded[(subject,seed,g)]
                    if m['initial_weights_sha256']!=baseline['initial_weights_sha256']:
                        raise ValueError('Paired initialization differs')
                    contrast=compare_to_a0(scores['test_random25'],ref['test_random25'])
                    result['comparisons'].append({'subject':subject,'seed':seed,'group':g,'random25':contrast,'outside14':compare_to_a0(scores['test_outside14'],ref['test_outside14'])})
                    if g in per_group:
                        per_group[g].append(contrast)
            for g in effects:
                effects[g].append(float(np.mean([x['global']['delta_V'] for x in per_group[g]])))
                selection[g].append(float(np.mean([x['outside_minus_inside_relative_change'] for x in per_group[g]])))
        primary={g:subject_inference(d) for g,d in effects.items()}
        regional={g:subject_inference(d) for g,d in selection.items()}
        for family in (primary,regional):
            for g,adj in zip(family,holm([x['p_signflip_two_sided'] for x in family.values()])):
                family[g]['p_holm']=adj
        result['statistics']={'primary_3_comparisons':primary,'exploratory_region_selectivity_3_comparisons':regional,'subject_deltas_V':effects,'unit':'Subject means over all predeclared paired seeds. Windows/masks are not independent subjects.'}
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--manifest',required=True); p.add_argument('--out',required=True)
    a=p.parse_args(); summarize(a.manifest,a.out)
