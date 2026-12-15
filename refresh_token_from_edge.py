# -*- coding: utf-8 -*-
import os, sys, re, json, base64, glob, argparse
import requests

sys.stdout.reconfigure(encoding='utf-8')

ROOT = os.path.dirname(os.path.abspath(__file__))
TOKEN_PATH = os.path.join(ROOT, 'config', 'token.txt')
DEFAULT_DIR = os.path.expandvars(r'%LOCALAPPDATA%\Microsoft\Edge\User Data\Default\Local Storage\leveldb')
B = 'https://speak.51learning.com.cn/speakApi'
JWT_RE = re.compile(rb'eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}')


def b64d(seg):
    return base64.urlsafe_b64decode(seg + '=' * (-len(seg) % 4))


def decode_jwt(tok):
    try:
        h, p, _ = tok.split('.')
        header = json.loads(b64d(h))
        payload = json.loads(b64d(p))
        return header, payload
    except Exception:
        return None, None


def token_variants(raw):
    parts = raw.split('.')
    if len(parts) != 3:
        return [raw]
    out = {raw}
    sig = parts[2]
    # HS512 = 64-byte signature -> 86 base64url chars; HS256 -> 43 chars.
    # A raw localStorage scan can pick up trailing bytes; try the common truncations.
    for length in (86, 43):
        if len(sig) > length:
            out.add(parts[0] + '.' + parts[1] + '.' + sig[:length])
    return list(out)


def scan_tokens(leveldb_dir):
    cands = {}
    read_errors = []
    files = glob.glob(os.path.join(leveldb_dir, '*'))
    files.sort(key=os.path.getmtime, reverse=True)
    for path in files:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, 'rb') as f:
                data = f.read()
        except Exception as e:
            read_errors.append((os.path.basename(path), str(e)))
            continue
        for m in JWT_RE.finditer(data):
            raw = m.group().decode('ascii', 'ignore')
            for tok in token_variants(raw):
                header, payload = decode_jwt(tok)
                if not payload:
                    continue
                score = (int(payload.get('created') or 0), int(payload.get('exp') or 0), os.path.getmtime(path))
                prev = cands.get(tok)
                if prev is None or score > prev['score']:
                    cands[tok] = {'token': tok, 'payload': payload, 'header': header, 'score': score, 'file': os.path.basename(path)}
    return cands, read_errors


def looks_like_platform_token(item):
    header = item.get('header') or {}
    payload = item.get('payload') or {}
    return header.get('alg') == 'HS512' and 'created' in payload and 'sub' in payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--leveldb', default=DEFAULT_DIR)
    ap.add_argument('--limit', type=int, default=500)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    if not os.path.isdir(args.leveldb):
        print('leveldb directory not found:', args.leveldb)
        return 2

    cands, read_errors = scan_tokens(args.leveldb)
    items = sorted(cands.values(), key=lambda x: (1 if looks_like_platform_token(x) else 0, x['score']), reverse=True)

    session = requests.Session()
    tested = 0
    for item in items[:args.limit]:
        tested += 1
        try:
            r = session.get(B + '/user/info', headers={'Authorization': 'Bearer ' + item['token']}, timeout=15)
            j = r.json()
        except Exception:
            continue
        if j.get('code') == 200 and j.get('data'):
            d = j['data']
            print('VALID', 'nickName=' + str(d.get('nickName')), 'username=' + str(d.get('username')),
                  'class=' + str((d.get('classInfo') or {}).get('className')))
            if args.dry_run:
                print('dry-run: token not written')
                return 0
            os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
            with open(TOKEN_PATH, 'w', encoding='utf-8') as f:
                f.write(item['token'])
            print('WROTE', TOKEN_PATH)
            return 0

    print('NO VALID TOKEN FOUND. scanned=', len(items), 'tested=', tested)
    if read_errors:
        print('files that could not be read:', read_errors[:10])
    print('Ensure Edge is logged into https://speak.51learning.com.cn and the practice page has loaded.')
    print('Fallback: open DevTools console there, run localStorage.getItem("SOY_token"), and paste that plain token into config/token.txt.')
    return 1


if __name__ == '__main__':
    sys.exit(main())
