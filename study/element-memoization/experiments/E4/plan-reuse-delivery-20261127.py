"""Replay the two inputs and delivery order cited in the v0.21 whitepaper."""
import runpy
from pathlib import Path

e2_script = Path(__file__).resolve().parent.parent / 'E2/e2-loop-branch-discovery-20261124.py'
e2 = runpy.run_path(str(e2_script))
body = e2['build_branch_body'](e2['build_g_15op'])
units = e2['UnitModel']()
plan = e2['static_discover_unfolded'](body, 'i', units)
compiled, rewrite = e2['rewrite_replace_sid'](body, plan['selected_sid'], plan['occ_sid'], 't', units)
print('search, rewrite, plan:', plan['W_search'], rewrite, units.local_op(1))

def value(expr, x, i, slots):
    return e2['eval_expr'](expr, {'x': x, 'i': i}, slots, units)[0]

for x, second_active, expected in [(3, True, 114225), (4, False, 47675)]:
    original = sum(value(body, x, i, {}) for i in range(50))
    slot = value(plan['selected_expr'], x, 0, {})
    produced = sum(value(compiled, x, i, {'t': slot}) for i in range(50))
    assert produced == original
    copies = {'A': produced}
    target = 'A'
    requests = {1: target}
    copies['B'] = copies['A']
    target = 'B'
    if second_active:
        requests[2] = target
    delivered = {}
    for consumer in sorted(list(requests), reverse=True):
        holder = requests.pop(consumer)
        delivered[consumer] = consumer * copies[holder]
    result = delivered[1] + (delivered[2] if second_active else 0)
    assert result == expected == original * (3 if second_active else 1)
    assert not requests
    del copies['A']
    print(x, list(delivered), result)
