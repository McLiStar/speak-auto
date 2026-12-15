# -*- coding: utf-8 -*-
import requests, json, time, sys, os, re, wave, threading, subprocess, base64, shutil
import concurrent.futures as cf
import numpy as np
from scipy.signal import resample_poly
import websockets.sync.client as wsc

sys.stdout.reconfigure(encoding='utf-8')
for k in ['WS_PROXY','WSS_PROXY','ALL_PROXY','HTTP_PROXY','HTTPS_PROXY','ws_proxy','wss_proxy','all_proxy','http_proxy','https_proxy']:
    os.environ.pop(k, None)

ROOT = os.path.dirname(os.path.abspath(__file__))
TOKEN_PATH = os.path.join(ROOT, 'config', 'token.txt')
def _load_token():
    s = open(TOKEN_PATH, encoding='utf-8').read().strip()
    if s.startswith('{'):
        try:
            j = json.loads(s)
            s = j.get('token') or j.get('SOY_token') or s
        except Exception:
            pass
    return s.strip().strip('"').strip("'").strip()
TOK = _load_token()
B = 'https://speak.51learning.com.cn/speakApi'
H = {'Authorization':'Bearer '+TOK}
DASHSCOPE = 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
TTS_PORTS = ['http://127.0.0.1:8085','http://127.0.0.1:8086']
VOICE = 'ref_voice'
WORK = os.path.join(ROOT, 'work')
os.makedirs(WORK, exist_ok=True)
os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
LOG_FILE = os.path.join(ROOT, 'logs', 'batch.log')
log_lock = threading.Lock()
def log(*a):
    s = ' '.join(str(x) for x in a)
    with log_lock:
        print(s, flush=True)
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(s+'\n')

_req_count = 0
_req_lock = threading.Lock()
def api(method, path, params=None, data=None, files=None, timeout=60, retries=5, **kw):
    last = None
    for i in range(retries):
        try:
            r = requests.request(method, B+path, headers=H, params=params, json=data, files=files, timeout=timeout, **kw)
            if r.status_code >= 500:
                last = Exception('HTTP '+str(r.status_code)); time.sleep(1+i); continue
            return r.json()
        except Exception as e:
            last = e; time.sleep(1+i)
    raise RuntimeError(f'API {path} failed: {last}')

def upload_wav(path, name):
    last=None
    for i in range(4):
        try:
            with open(path,'rb') as f:
                r=requests.post(B+'/minio/upload', headers=H, data={'type':'1'}, files={'file':(name, f, 'audio/wav')}, timeout=120)
            j=r.json()
            if j.get('code')==200:
                d=j.get('data') or {}
                return d.get('url') or d.get('path')
            last=j
        except Exception as e:
            last=e
        time.sleep(1+i)
    raise RuntimeError('upload failed '+str(last)[:300])

def wav_to_pcm16k(path):
    with wave.open(path,'rb') as w:
        sr=w.getframerate(); ch=w.getnchannels(); sw=w.getsampwidth(); n=w.getnframes()
        raw=w.readframes(n)
    if sw != 2:
        raise RuntimeError(f'unsupported sample width {sw} in {path}')
    data=np.frombuffer(raw, dtype='<i2').astype(np.float64)
    if ch > 1:
        data=data.reshape(-1,ch).mean(axis=1)
    if sr != 16000:
        data=resample_poly(data, 16000, sr)
    return np.clip(data, -32768, 32767).astype('<i2').tobytes()

def parse_xfise(xml):
    import xml.etree.ElementTree as ET
    root=ET.fromstring(xml)
    rc=root.find('.//read_chapter')
    if rc is None: raise RuntimeError('no read_chapter')
    def f(k):
        try: return float(rc.get(k) or 0)
        except: return 0.0
    words=[]
    sent=rc.find('.//sentence')
    if sent is not None:
        for w in sent.findall('word'):
            try: ts=float(w.get('total_score') or 0)
            except: ts=0.0
            words.append({'content': w.get('content') or '', 'total_score': ts, 'score100': ts*20})
    return {'accuracy': f('accuracy_score'), 'standard': f('standard_score'), 'fluency': f('fluency_score'), 'integrity': f('integrity_score'), 'total': f('total_score'), 'words': words}

def clean_text(t):
    for _a,_b in zip('₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹','01234567890123456789'):
        t=t.replace(_a,_b)
    t=t.replace('\u2019',"'").replace('\u2018',"'").replace('\u201c',' ').replace('\u201d',' ')
    t=re.sub(r"[^\w\s'-]",' ',t).replace('_',' ')
    return re.sub(r'\s+',' ',t).strip()

def xfise_eval(text, pcm):
    last=None
    variants=[text, text.replace('-',' '), ''.join(ch if ord(ch)<128 else ' ' for ch in text).replace('-',' ')]
    for attempt in range(4):
        tv=variants[min(attempt, len(variants)-1)]
        try:
            j=api('POST','/xfei/getAuthUrl', retries=3)
            if j.get('code')!=200: raise RuntimeError('auth '+str(j)[:200])
            url=j['data']
            if isinstance(url,dict): url=url.get('url') or url.get('authUrl')
            with wsc.connect(url, open_timeout=20, max_size=None) as ws:
                tf={'common':{'app_id':'5cf7607f'},'business':{'sub':'ise','ent':'en_vip','category':'read_sentence','tte':'utf-8','rstcd':'utf8','ttp_skip':True,'cmd':'ssb','aue':'raw','auf':'audio/L16;rate=16000','text':'\ufeff'+clean_text(tv)},'data':{'status':0}}
                ws.send(json.dumps(tf, ensure_ascii=False))
                chunks=[pcm[i:i+18000] for i in range(0,len(pcm),18000)]
                first=True
                for idx,ch in enumerate(chunks):
                    is_last=idx==len(chunks)-1
                    b64=base64.b64encode(ch).decode()
                    status=2 if is_last else 1
                    aus=1 if first else (4 if is_last else 2)
                    first=False
                    ws.send(json.dumps({'common':{'app_id':'5cf7607f'},'business':{'aus':aus,'cmd':'auw','aue':'raw'},'data':{'status':status,'data':b64}}))
                    time.sleep(0.015)
                ws.send(json.dumps({'common':{'app_id':'5cf7607f'},'business':{'aus':4,'cmd':'auw','aue':'raw'},'data':{'status':2,'data':''}}))
                deadline=time.time()+45
                while time.time()<deadline:
                    try: msg=ws.recv(timeout=5)
                    except TimeoutError: continue
                    obj=json.loads(msg)
                    if obj.get('code')!=0: raise RuntimeError('xfise '+str(obj)[:200])
                    d=obj.get('data') or {}
                    if d.get('status')==2:
                        xml=base64.b64decode(d.get('data') or '').decode('utf-8','replace')
                        return parse_xfise(xml)
            raise RuntimeError('no result')
        except Exception as e:
            last=e; time.sleep(1+attempt)
    raise RuntimeError('xfise failed '+str(last)[:300])

# ===== story TTS: edge-tts with AliModalGeneration fallback =====
def tts_story_line(text, out_wav):
    env = os.environ.copy()
    for k in list(env):
        if k.upper() in ('WS_PROXY','WSS_PROXY','ALL_PROXY','HTTP_PROXY','HTTPS_PROXY'):
            env.pop(k, None)
    exe = shutil.which('edge-tts') or os.path.join(os.path.dirname(sys.executable), 'Scripts', 'edge-tts.exe')
    last = None
    mp3 = out_wav + '.mp3'
    for attempt in range(3):
        try:
            p = subprocess.run([exe, '--voice', 'en-US-GuyNeural', '--text', text, '--write-media', mp3],
                               capture_output=True, text=True, env=env, timeout=90)
            if os.path.exists(mp3) and os.path.getsize(mp3) > 1000:
                r = subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', mp3, '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', out_wav], capture_output=True)
                if r.returncode == 0 and os.path.getsize(out_wav) > 1000:
                    return
            last = 'edge-tts rc=%s %s' % (p.returncode, (p.stderr or '')[:200])
        except Exception as e:
            last = str(e)
        time.sleep(1 + attempt)
    for attempt in range(3):
        try:
            r = requests.post(B + '/sms/token/AliModalGeneration', params={'language_type': 'English', 'text': text, 'voiceType': 1}, headers=H, timeout=120)
            j = r.json()
            url = j.get('data')
            if isinstance(url, dict):
                url = url.get('url')
            if url:
                rr = requests.get(url, timeout=120)
                if rr.status_code == 200 and rr.content[:4] == b'RIFF':
                    tmp = out_wav + '.ali.wav'
                    with open(tmp, 'wb') as f:
                        f.write(rr.content)
                    r2 = subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', tmp, '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', out_wav], capture_output=True)
                    if r2.returncode == 0 and os.path.getsize(out_wav) > 1000:
                        return
            last = 'alimodal ' + str(j)[:200]
        except Exception as e:
            last = str(e)
        time.sleep(2 + attempt)
    raise RuntimeError('story tts failed: ' + str(last)[:300])

# ===== cloned TTS =====
_tts_rr = 0
_tts_rr_lock = threading.Lock()
def register_voice():
    b64=base64.b64encode(open(os.path.join(ROOT, 'voice_ref', 'ref16.wav'),'rb').read()).decode()
    ref=open(os.path.join(ROOT, 'voice_ref', 'ref16.txt'),encoding='utf-8').read()
    for port in TTS_PORTS:
        try:
            requests.post(port+'/v1/audio/voices', json={'name':VOICE,'ref_text':ref,'wav_b64':b64}, timeout=120)
        except Exception as e:
            log('register voice err',port,e)

def tts_clone(text, out_wav):
    global _tts_rr
    last=None
    for attempt in range(6):
        with _tts_rr_lock:
            port=TTS_PORTS[_tts_rr % len(TTS_PORTS)]; _tts_rr+=1
        try:
            r=requests.post(port+'/v1/audio/speech', json={'input':text,'response_format':'wav','voice':VOICE,'language':'English'}, timeout=300)
            if r.status_code==200 and r.content[:4]==b'RIFF':
                with open(out_wav,'wb') as f: f.write(r.content)
                return out_wav
            last='HTTP '+str(r.status_code)+' '+r.text[:200]
        except Exception as e:
            last=str(e)[:200]
        time.sleep(1+attempt)
    raise RuntimeError('tts failed '+str(last))

# ===== LLM =====
_ali_key = [None]
_key_lock = threading.Lock()
def get_ali_key(force=False):
    with _key_lock:
        if force or not _ali_key[0]:
            j=api('GET','/sms/token/queryAliToken', timeout=40)
            _ali_key[0]=j.get('data')
        return _ali_key[0]

def llm_chat(messages, temperature=0.7, max_tokens=1200):
    last=None
    for attempt in range(3):
        try:
            key=get_ali_key(force=(attempt>0))
            r=requests.post(DASHSCOPE, headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'}, json={'model':'qwen-plus','messages':messages,'temperature':temperature,'max_tokens':max_tokens,'stream':False}, timeout=120)
            if r.status_code==200:
                return r.json()['choices'][0]['message']['content']
            last='HTTP '+str(r.status_code)+' '+r.text[:200]
            if r.status_code in (401,403): get_ali_key(force=True)
        except Exception as e:
            last=str(e)[:200]
        time.sleep(2)
    raise RuntimeError('llm failed '+str(last))

def gen_dialogue(pdata, turns=4):
    prompt=f'''You are generating a natural English oral-practice dialogue for a Chinese student.
Practice: {pdata.get('practiceName')}
AI role: {pdata.get('spokenAiRole')}
Student role: {pdata.get('spokenStudentRole')}
Scenario: {pdata.get('spokenContent')}
Task: {pdata.get('spokenTask')}

Write a natural conversation in English:
- Start with the AI speaking first: a short greeting and an opening question that fits the scenario.
- Then produce exactly {turns} student turns and {turns} AI replies.
- Each student turn should be 2 sentences of natural spoken English (about 18-30 words), directly responding to the AI and covering the task points across the turns.
- Each AI reply should react naturally and ask a relevant follow-up question.
- Use clear, conversational English appropriate for an oral practice.
Return ONLY valid JSON (no markdown): {{"opening":"...", "turns":[{{"student":"...","ai":"..."}}]}}'''
    for attempt in range(3):
        txt=llm_chat([{'role':'user','content':prompt}], temperature=0.7 if attempt==0 else 0.4)
        s=txt.strip()
        s=re.sub(r'^```(?:json)?\s*','',s); s=re.sub(r'\s*```$','',s)
        i=s.find('{'); j=s.rfind('}')
        if i>=0 and j>i:
            try:
                d=json.loads(s[i:j+1])
                if d.get('opening') and isinstance(d.get('turns'),list) and len(d['turns'])>=turns:
                    d['turns']=d['turns'][:turns]
                    return d
            except Exception as e:
                log('dialogue parse err', str(e)[:100])
        log('dialogue retry', pdata.get('id'), attempt, txt[:150])
    raise RuntimeError('dialogue generation failed')

# ===== data prep =====
def story_lines(pdata):
    sq=pdata.get('storyQuestion') or {}
    qb=sq.get('quBody')
    if isinstance(qb,str):
        try: qb=json.loads(qb)
        except: qb=[qb]
    out=[]
    for s in qb or []:
        if not isinstance(s,str): continue
        i=s.find(':')
        out.append(s[i+1:].strip() if i>=0 else s.strip())
    return out

def prepare_one(pid):
    pdata=api('GET','/sms/practice/getPracticeInfo', params={'practiceId':pid})['data']
    ans=api('POST','/ams/practice/createPracticeAnswer', params={'practiceId':pid})['data']
    sid=ans.get('spokenAnswer')
    if not sid:
        r=api('POST','/cms/chat/createChat', params={'chatName':pdata.get('practiceName') or '','talkId':0,'sessionId':''})
        sid=(r.get('data') or {}).get('sessionId')
        if not sid: raise RuntimeError('no session id '+str(r)[:200])
        ans['spokenAnswer']=sid
        api('POST','/ams/practice/updatePracticeAnswer', data=ans)
    lines=story_lines(pdata)
    dlg=gen_dialogue(pdata, 4)
    outdir=os.path.join(WORK, f'p{pid}'); os.makedirs(outdir, exist_ok=True)
    return {'pid':pid,'pdata':pdata,'ans':ans,'session':sid,'lines':lines,'dlg':dlg,'dir':outdir}

# ===== pipeline =====
def run_batch(pids):
    register_voice()
    t0=time.time()
    # Stage A prepare (LLM + metadata)
    prepared={}
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        futs={ex.submit(prepare_one,pid):pid for pid in pids}
        for f in cf.as_completed(futs):
            pid=futs[f]
            try:
                prepared[pid]=f.result(); log(f'PREPOK {pid} {prepared[pid]["pdata"].get("practiceName")} lines={len(prepared[pid]["lines"])}')
            except Exception as e:
                log(f'PREPERR {pid} {e!r}')
    log('prepare done', len(prepared), round(time.time()-t0,1))

    # Stage B1 story TTS (edge-tts with AliModal fallback; subprocess-based, crash-safe)
    story_jobs = []
    for pid, item in prepared.items():
        for i, text in enumerate(item['lines']):
            story_jobs.append((pid, i, text, os.path.join(item['dir'], f'story_{i}.wav')))
    def story_tts_job(job):
        pid, i, text, out = job
        tts_story_line(text, out)
        return pid, i
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        list(ex.map(story_tts_job, story_jobs))
    log('story tts done', round(time.time()-t0,1))

    # Stage B2 cloned TTS for words + chat student turns
    jobs=[]
    for pid,item in prepared.items():
        for q in item['pdata'].get('wordsQuestions') or []:
            qid=str(q['id']); text=q.get('standardAnswer') or q.get('quTitle') or ''
            jobs.append({'kind':'word','pid':pid,'qid':qid,'q':q,'text':text,'out':os.path.join(item['dir'], f'word_{qid}.wav')})
        for ti,t in enumerate(item['dlg']['turns']):
            jobs.append({'kind':'chat','pid':pid,'turn':ti,'text':t['student'],'out':os.path.join(item['dir'], f'chat_{ti}.wav')})
    def tts_job(job):
        tts_clone(job['text'], job['out']); return job
    done_tts=[]
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        futs={ex.submit(tts_job,j):j for j in jobs}
        for f in cf.as_completed(futs):
            j=futs[f]
            try:
                f.result(); done_tts.append(j)
                if len(done_tts)%20==0: log('tts cloned', len(done_tts),'/',len(jobs), round(time.time()-t0,1))
            except Exception as e:
                log('TTSCLONE ERR', j['pid'], j['kind'], e)
    log('cloned tts done', len(done_tts), '/', len(jobs), round(time.time()-t0,1))

    # Stage C XFISE + uploads
    # build eval tasks
    eval_tasks=[]
    for pid,item in prepared.items():
        for i,text in enumerate(item['lines']):
            eval_tasks.append({'kind':'story','pid':pid,'idx':i,'text':text,'wav':os.path.join(item['dir'], f'story_{i}.wav')})
    word_map={(j['pid'],j['qid']):j for j in done_tts if j['kind']=='word'}
    chat_map={(j['pid'],j['turn']):j for j in done_tts if j['kind']=='chat'}
    for pid,item in prepared.items():
        for q in item['pdata'].get('wordsQuestions') or []:
            qid=str(q['id'])
            j=word_map.get((pid,qid))
            if not j: continue
            if int(q.get('quType') or 0)==6:
                eval_tasks.append({'kind':'word','pid':pid,'qid':qid,'q':q,'text':j['text'],'wav':j['out']})
            else:
                # upload only
                eval_tasks.append({'kind':'blank','pid':pid,'qid':qid,'q':q,'text':j['text'],'wav':j['out']})
        for ti,t in enumerate(item['dlg']['turns']):
            j=chat_map.get((pid,ti))
            if j:
                eval_tasks.append({'kind':'chat','pid':pid,'turn':ti,'text':j['text'],'wav':j['out']})

    def do_eval(task):
        kind=task['kind']
        if kind in ('story','word','chat'):
            pcm=wav_to_pcm16k(task['wav'])
            sc=xfise_eval(task['text'], pcm)
            task['scores']=sc
        if kind in ('word','blank','chat'):
            name=f'{kind}_{task.get("qid",task.get("turn",""))}_{task["pid"]}.wav'
            task['url']=upload_wav(task['wav'], name)
        return task

    results=[]
    with cf.ThreadPoolExecutor(max_workers=24) as ex:
        futs={ex.submit(do_eval,t):t for t in eval_tasks}
        for f in cf.as_completed(futs):
            t=futs[f]
            try:
                results.append(f.result())
                if len(results)%50==0: log('eval/upload', len(results),'/',len(eval_tasks), round(time.time()-t0,1))
            except Exception as e:
                log('EVAL ERR', t['pid'], t['kind'], e)
    log('eval/upload done', len(results), '/', len(eval_tasks), round(time.time()-t0,1))

    # index results
    story_scores={}; word_results={}; chat_results={}
    for t in results:
        if t['kind']=='story': story_scores[(t['pid'],t['idx'])]=t['scores']
        elif t['kind'] in ('word','blank'): word_results[(t['pid'],t['qid'])]=t
        elif t['kind']=='chat': chat_results[(t['pid'],t['turn'])]=t

    # Stage D submit
    def submit_practice(item):
        pid=item['pid']; pdata=item['pdata']; outdir=item['dir']
        # story
        storys={}
        for i,text in enumerate(item['lines']):
            sc=story_scores.get((pid,i))
            if not sc: raise RuntimeError(f'missing story score {pid} {i}')
            storys[text]=sc
        ans=api('POST','/ams/practice/createPracticeAnswer', params={'practiceId':pid})['data']
        ans['storysAnswer']=json.dumps(storys, ensure_ascii=False)
        api('POST','/ams/practice/updatePracticeAnswer', data=ans)
        r1=api('POST','/ams/practice/completePracticePart1', params={'answerId':ans['id']})
        # words
        words={}
        for q in pdata.get('wordsQuestions') or []:
            qid=str(q['id']); t=word_results.get((pid,qid))
            if not t: raise RuntimeError(f'missing word {pid} {qid}')
            if t['kind']=='word':
                sc=t['scores']; entry={'accuracy':sc['accuracy'],'standard':sc['standard'],'fluency':sc['fluency'],'integrity':sc['integrity'],'total':sc['total'],'url':t['url'],'answerText':''}
            else:
                qt=re.sub(r'_{3,}', t['text'], q.get('quBody') or '')
                entry={'answerText':t['text'],'questionKey':qid,'questionText':qt,'url':t['url'],'recordedAudioUrl':t['url'],'accuracy':0,'standard':0,'fluency':0,'integrity':0,'total':5}
            words[qid]=entry
        ans2=api('POST','/ams/practice/createPracticeAnswer', params={'practiceId':pid})['data']
        ans2['wordsAnswer']=json.dumps(words, ensure_ascii=False)
        api('POST','/ams/practice/updatePracticeAnswer', data=ans2)
        r2=api('POST','/ams/practice/completePracticePart2', params={'answerId':ans2['id']})
        # chat messages
        sid=item['session']
        existing=api('GET','/cms/chat/listMessages', params={'sessionId':sid}).get('data') or []
        if existing:
            start=max([m.get('orderId') or 0 for m in existing])+1
        else:
            start=0
        dlg=item['dlg']
        # opening
        base={'sessionId':sid,'messageType':0,'contentScore':0,'logicScore':0,'voiceScore':0,'totalScore':0.0,'accuracyScore':0.0,'fluencyScore':0.0,'integrityScore':0.0,'standardScore':0.0,'lowScoreWords':''}
        msg=dict(base, role='assistant', content=dlg['opening'], audioUrl='', orderId=start)
        api('POST','/cms/chat/insertMessage', params={'lang':'en'}, data=msg)
        for ti,t in enumerate(dlg['turns']):
            cr=chat_results.get((pid,ti))
            if not cr: raise RuntimeError(f'missing chat {pid} {ti}')
            sc=cr.get('scores') or {}
            user={'sessionId':sid,'role':'user','content':t['student'],'audioUrl':cr['url'],'orderId':start+ti,'messageType':0,'contentScore':0,'logicScore':0,'voiceScore':0,'totalScore':sc.get('total',0),'accuracyScore':sc.get('accuracy',0),'fluencyScore':sc.get('fluency',0),'integrityScore':sc.get('integrity',0),'standardScore':sc.get('standard',0),'lowScoreWords':''}
            api('POST','/cms/chat/insertMessage', params={'lang':'en'}, data=user)
            ai={'sessionId':sid,'role':'assistant','content':t['ai'],'audioUrl':'','orderId':start+ti+1,'messageType':0,'contentScore':0,'logicScore':0,'voiceScore':0,'totalScore':0,'accuracyScore':0,'fluencyScore':0,'integrityScore':0,'standardScore':0,'lowScoreWords':''}
            api('POST','/cms/chat/insertMessage', params={'lang':'en'}, data=ai)
        rc=api('POST','/cms/chat/completeChat', params={'sessionId':sid})
        return pid, r1, r2, rc

    submitted=[]
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        futs={ex.submit(submit_practice,item):item['pid'] for item in prepared.values()}
        for f in cf.as_completed(futs):
            pid=futs[f]
            try:
                r=f.result(); submitted.append(pid); log('SUBMITTED', pid, str(r)[:200])
            except Exception as e:
                log('SUBMIT ERR', pid, repr(e))
    log('submit done', len(submitted), '/', len(prepared), round(time.time()-t0,1))

    # Stage E poll grading
    sessions={item['pid']:item['session'] for item in prepared.values()}
    pending=dict(sessions)
    graded={}
    for i in range(60):
        if not pending: break
        for pid,sid in list(pending.items()):
            try:
                r=api('GET','/cms/chat/listChats', params={'sessionIds':sid}, timeout=40)
                d=(r.get('data') or [])
                d=d[0] if isinstance(d,list) and d else {}
                if d.get('graded'):
                    graded[pid]=d; pending.pop(pid); log('GRADED', pid, 'score', d.get('totalscore') or d.get('totalScore'))
            except Exception as e:
                pass
        if pending:
            time.sleep(4)
    log('grading done', len(graded), '/', len(sessions), 'pending', list(pending.keys()), round(time.time()-t0,1))

    # verify
    summary=[]
    for pid,item in prepared.items():
        try:
            a=api('POST','/ams/practice/createPracticeAnswer', params={'practiceId':pid})['data']
            summary.append({'pid':pid,'name':item['pdata'].get('practiceName'),'complete':a.get('complete'),'grade':a.get('grade'),'story':a.get('storysScore'),'words':a.get('wordsScore'),'spoken':a.get('spokenCnt'),'total':a.get('totalScore'),'chat_graded': graded.get(pid,{}).get('graded')})
        except Exception as e:
            summary.append({'pid':pid,'error':str(e)})
    log('SUMMARY', json.dumps(summary, ensure_ascii=False))
    return summary

if __name__=='__main__':
    ids=[int(x) for x in sys.argv[1:]]
    if not ids:
        ids=json.load(open(os.path.join(ROOT, 'config', 'ids.json')))
    log('START BATCH', ids)
    run_batch(ids)


