# -*- coding: utf-8 -*-
import sys, os, time, json, subprocess, requests, traceback, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.environ['PYTHONIOENCODING'] = 'utf-8'
import speak_batch20 as sb

STATE_DIR = os.path.join(ROOT, 'state')
LOG_DIR = os.path.join(ROOT, 'logs')
os.makedirs(STATE_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)
STATE_PATH = os.path.join(STATE_DIR, 'driver_state.json')
LOG_PATH = os.path.join(LOG_DIR, 'driver.log')
BIN = os.environ.get('VOICESTUDIO_BIN') or os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'VoiceStudio', 'resources', 'bin')
MODEL = os.path.join(ROOT, 'models', 'omnivoice-base-Q4_K_M.gguf')
CODEC = os.path.join(ROOT, 'models', 'omnivoice-tokenizer-Q4_K_M.gguf')
PORTS = [8085, 8086]
BATCH_SIZE = 18


def dlog(*a):
    s = '[' + datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S') + '] ' + ' '.join(str(x) for x in a)
    try:
        print(s, flush=True)
    except Exception:
        pass


def load_state():
    if os.path.exists(STATE_PATH):
        try:
            return json.load(open(STATE_PATH, encoding='utf-8'))
        except Exception:
            pass
    return {'completed': [], 'failed': [], 'attempted': [], 'batches': 0, 'last': None}


def save_state(st):
    st['updated'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    tmp = STATE_PATH + '.tmp'
    json.dump(st, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


def port_up(port):
    try:
        requests.get(f'http://127.0.0.1:{port}/v1/audio/voices', timeout=3)
        return True
    except Exception:
        return False


def ensure_tts():
    for port in PORTS:
        if port_up(port):
            continue
        dlog('starting tts server', port)
        args = [os.path.join(BIN, 'tts-server-windows-x86_64.exe'), '--model', MODEL, '--codec', CODEC, '--port', str(port), '--lang', 'English']
        out = open(os.path.join(LOG_DIR, f'tts_server{port}.out.log'), 'ab')
        err = open(os.path.join(LOG_DIR, f'tts_server{port}.err.log'), 'ab')
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        subprocess.Popen(args, cwd=BIN, stdout=out, stderr=err, stdin=subprocess.DEVNULL, creationflags=flags)
    for _ in range(40):
        if all(port_up(p) for p in PORTS):
            break
        time.sleep(1)
    try:
        sb.register_voice()
    except Exception as e:
        dlog('register voice err', e)
    return all(port_up(p) for p in PORTS)


def candidates(st):
    attempted = set(st.get('attempted', [])) | set(st.get('completed', [])) | set(st.get('failed', []))
    out = []
    try:
        tp = sb.api('GET', '/ams/dailyPractice/todayPractice').get('data') or []
        for x in tp:
            p = x.get('practice') or {}
            a = x.get('practiceAnswer') or {}
            if p.get('id') and a.get('complete') != 1 and p['id'] not in attempted:
                out.append(p['id'])
                attempted.add(p['id'])
    except Exception as e:
        dlog('todayPractice err', e)
    types = sb.api('GET', '/sms/practice/queryAllTypes').get('data') or []
    leaves = [t for t in types if t.get('level') == 3]
    lists = []
    for t in leaves:
        try:
            items = sb.api('GET', '/sms/practice/queryAllPracticeIds', params={'parentId': t['id']}).get('data') or []
        except Exception as e:
            dlog('list err', t.get('id'), e)
            continue
        good = []
        for p in items:
            a = p.get('amsPracticeAnswer') or {}
            if p.get('id') and a.get('complete') != 1 and p['id'] not in attempted:
                good.append(p['id'])
        lists.append(good)
    idx = 0
    while len(out) < BATCH_SIZE and any(lists):
        moved = False
        for lst in lists:
            if idx < len(lst):
                pid = lst[idx]
                if pid not in attempted:
                    out.append(pid)
                    attempted.add(pid)
                moved = True
                if len(out) >= BATCH_SIZE:
                    break
        if not moved:
            break
        idx += 1
        if idx > 300:
            break
    return out[:BATCH_SIZE]


def main():
    st = load_state()
    dlog('DRIVER START completed_known', len(st.get('completed', [])), 'failed_known', len(st.get('failed', [])))
    failures_in_row = 0
    while True:
        if not ensure_tts():
            dlog('TTS not available, sleep 30s')
            time.sleep(30)
            continue
        ids = candidates(st)
        if not ids:
            dlog('no candidates left, DRIVER DONE')
            break
        dlog('BATCH START', ids, 'completed_known', len(st.get('completed', [])))
        st['attempted'] = sorted(set(st.get('attempted', [])) | set(ids))
        save_state(st)
        try:
            summary = sb.run_batch(ids)
        except Exception:
            dlog('run_batch exception', traceback.format_exc()[:1500])
            st['failed'] = sorted(set(st.get('failed', [])) | set(ids))
            st['batches'] = st.get('batches', 0) + 1
            save_state(st)
            failures_in_row += 1
            if failures_in_row >= 3:
                dlog('too many consecutive batch failures, stop')
                break
            time.sleep(20)
            continue
        ok = []
        for row in summary:
            pid = row.get('pid')
            if row.get('complete') == 1 and row.get('total') is not None:
                ok.append(pid)
            else:
                st['failed'] = sorted(set(st.get('failed', [])) | {pid})
        st['completed'] = sorted(set(st.get('completed', [])) | set(ok))
        st['batches'] = st.get('batches', 0) + 1
        st['last'] = {'ids': ids, 'ok': ok, 'summary': summary}
        save_state(st)
        dlog('BATCH END ok', len(ok), 'of', len(ids), 'completed_total', len(st['completed']))
        if ok:
            failures_in_row = 0
        else:
            failures_in_row += 1
            if failures_in_row >= 3:
                dlog('no progress in 3 batches, stop')
                break
        time.sleep(5)
    dlog('DRIVER STOP completed', len(st.get('completed', [])), 'failed', len(st.get('failed', [])))


if __name__ == '__main__':
    main()
