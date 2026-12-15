# -*- coding: utf-8 -*-
import os, sys, json, requests, concurrent.futures as cf

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.abspath(__file__))
TOKEN_PATH = os.path.join(ROOT, 'config', 'token.txt')
B = 'https://speak.51learning.com.cn/speakApi'


def load_token():
    s = open(TOKEN_PATH, encoding='utf-8').read().strip()
    if s.startswith('{'):
        try:
            j = json.loads(s)
            s = j.get('token') or j.get('SOY_token') or s
        except Exception:
            pass
    return s.strip().strip('"').strip("'").strip()


def main():
    tok = load_token()
    H = {'Authorization': 'Bearer ' + tok}
    try:
        ui = requests.get(B + '/user/info', headers=H, timeout=20).json().get('data') or {}
        print('account:', ui.get('nickName'), ui.get('username'), '|', (ui.get('classInfo') or {}).get('className'))
    except Exception as e:
        print('user/info error:', e)
        return 1

    types = requests.get(B + '/sms/practice/queryAllTypes', headers=H, timeout=30).json().get('data') or []
    leaves = [t for t in types if t.get('level') == 3]

    def list_leaf(t):
        try:
            return requests.get(B + '/sms/practice/queryAllPracticeIds', params={'parentId': t['id']}, headers=H, timeout=30).json().get('data') or []
        except Exception:
            return []

    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        lists = list(ex.map(list_leaf, leaves))
    total = completed = graded = scored = 0
    completed_ids = []
    for items in lists:
        for p in items:
            total += 1
            a = p.get('amsPracticeAnswer') or {}
            if a.get('complete') == 1:
                completed += 1
                completed_ids.append(p.get('id'))
                if a.get('grade') == 1:
                    graded += 1
                if a.get('totalScore') is not None:
                    scored += 1
    print('completed:', completed, '/', total, '  totalScore:', scored, '  grade=1:', graded)
    print('completedPercent:', round(completed / total * 100, 2) if total else None, '%')
    try:
        st = requests.get(B + '/home/studentStatics', headers=H, timeout=20).json().get('data') or {}
        print('studentStatics.averageScore:', st.get('averageScore'), ' completedPercent:', st.get('completedPercent'))
    except Exception as e:
        print('studentStatics error:', e)
    try:
        tp = requests.get(B + '/ams/dailyPractice/todayPractice', headers=H, timeout=20).json().get('data') or []
        print('todayPractice:', [((x.get('practice') or {}).get('id'), (x.get('practice') or {}).get('practiceName')) for x in tp])
    except Exception as e:
        print('todayPractice error:', e)

    state_path = os.path.join(ROOT, 'state', 'driver_state.json')
    if os.path.exists(state_path):
        try:
            st = json.load(open(state_path, encoding='utf-8'))
            print('driver_state: completed_state=%s failed_state=%s batches=%s updated=%s' % (
                len(st.get('completed', [])), len(st.get('failed', [])), st.get('batches'), st.get('updated')))
        except Exception as e:
            print('driver_state read error:', e)
    else:
        print('driver_state: (none)')
    print('completed_ids:', ','.join(str(x) for x in sorted(completed_ids)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
