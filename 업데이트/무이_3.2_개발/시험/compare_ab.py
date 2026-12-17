"""routes_ab.py 결과 두 개를 비교한다. 사용: python compare_ab.py <3.0.2 결과.json> <3.1 결과.json> [바뀌어도 되는 주소 ...]"""
import json, sys
from collections import Counter
a = json.load(open(sys.argv[1], encoding='utf-8')); b = json.load(open(sys.argv[2], encoding='utf-8'))
allowed = set(sys.argv[3:])
diff = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
print('주소', len(a), '개 · 응답 상태', dict(Counter(str(v['status']) for v in a.values())))
print('3.0.2와 응답이 같은 주소', len(a) - len(diff), '개 · 다른 주소', len(diff), '개')
for k in diff:
    print(' 다름', k, a.get(k, {}).get('status'), '→', b.get(k, {}).get('status'), '(예상한 변경)' if k in allowed else '(확인 필요)')
sys.exit(1 if [k for k in diff if k not in allowed] else 0)
