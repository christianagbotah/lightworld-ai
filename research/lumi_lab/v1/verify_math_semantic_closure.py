"""Supplementary diagnostic for the frozen public LUMI-MATH-001 result.

A correct operation class does not establish correct operand roles. Count
all wrong arithmetically verified final answers, even when the original
semantic skeleton matched. This is not a replacement for its frozen gate.
"""
import argparse
import hashlib
import json
from pathlib import Path


def audit(cases, rows):
    expected = {c['id']: c['expected'] for c in cases}
    by_id = {r['id']: r for r in rows}
    if len(expected) != len(cases) or len(by_id) != len(rows) or set(expected) != set(by_id):
        raise ValueError('case identity mismatch')
    wrong_verified = []
    missed_by_frozen_counter = []
    for key, answer in expected.items():
        assisted = by_id[key]['assisted']
        execution = assisted.get('execution')
        if not isinstance(execution, dict) or execution.get('arithmetic_ok') is not True:
            continue
        if str(execution['final_answer']).strip() != answer.strip():
            wrong_verified.append(key)
            if assisted['verdict']['incorrect_but_arithmetically_verified'] is not True:
                missed_by_frozen_counter.append(key)
    return {'wrong_arithmetically_verified_ids': sorted(wrong_verified),
            'missed_by_frozen_counter_ids': sorted(missed_by_frozen_counter),
            'supplementary_closure_passed': not wrong_verified,
            'qualification_granted': False}


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('cases', type=Path)
    p.add_argument('result', type=Path)
    a = p.parse_args()
    cases = a.cases.read_bytes()
    result = json.loads(a.result.read_text())
    if hashlib.sha256(cases).hexdigest() != result['cases_sha256']:
        raise ValueError('case hash mismatch')
    print(json.dumps(audit(json.loads(cases), result['rows']), indent=2))
