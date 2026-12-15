# -*- coding: utf-8 -*-
import sys, os, json, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import run_more
import speak_batch20 as sb


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    run_more.BATCH_SIZE = n

    ui = sb.api('GET', '/user/info').get('data') or {}
    print('ACCOUNT', ui.get('nickName'), ui.get('username'), '|', (ui.get('classInfo') or {}).get('className'), flush=True)

    if not run_more.ensure_tts():
        print('TTS not ready', flush=True)
        return 2

    st = {'completed': [], 'failed': [], 'attempted': []}
    ids = run_more.candidates(st)
    print('SELECT', ids, flush=True)
    if not ids:
        print('NO CANDIDATES', flush=True)
        return 3

    summary = sb.run_batch(ids)
    print('SUMMARY', json.dumps(summary, ensure_ascii=False), flush=True)

    ok, pending = [], []
    for pid in ids:
        try:
            a = sb.api('POST', '/ams/practice/createPracticeAnswer', params={'practiceId': pid}).get('data') or {}
        except Exception as e:
            pending.append([pid, 'query_error', str(e)[:120]])
            continue
        if a.get('complete') == 1 and a.get('totalScore') is not None:
            ok.append(pid)
        else:
            pending.append([pid, a.get('complete'), a.get('grade'), a.get('totalScore')])
    print('VERIFY_OK', len(ok), 'of', len(ids), 'OK_IDS', ok, flush=True)
    print('VERIFY_PENDING', pending, flush=True)
    out = {'time': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'requested': n, 'ids': ids,
           'summary': summary, 'ok': ok, 'pending': pending}
    os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
    json.dump(out, open(os.path.join(ROOT, 'logs', 'last_run.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
