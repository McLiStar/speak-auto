# -*- coding: utf-8 -*-
import requests, json, sys, time, re, os
sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import speak_batch20 as sb
pid=int(sys.argv[1]); total_turns=int(sys.argv[2]) if len(sys.argv)>2 else 4
pdata=sb.api('GET','/sms/practice/getPracticeInfo', params={'practiceId':pid})['data']
ans=sb.api('POST','/ams/practice/createPracticeAnswer', params={'practiceId':pid})['data']
sid=ans.get('spokenAnswer')
mm=sb.api('GET','/cms/chat/listMessages', params={'sessionId':sid}).get('data') or []
mm.sort(key=lambda m:((m.get('orderId') if m.get('orderId') is not None else 10**9), m.get('id') or 0))
existing_users=sum(1 for m in mm if m.get('role')=='user')
missing=max(0, total_turns-existing_users)
print('pid',pid,'existing_msgs',len(mm),'existing_users',existing_users,'missing_turns',missing)
if missing>0:
    conv='\n'.join(('Assistant' if m.get('role')=='assistant' else 'Student')+': '+(m.get('content') or '') for m in mm)
    prompt=f'''You are continuing an English oral-practice dialogue for a Chinese student.
Practice: {pdata.get('practiceName')}
AI role: {pdata.get('spokenAiRole')}
Student role: {pdata.get('spokenStudentRole')}
Scenario: {pdata.get('spokenContent')}
Task: {pdata.get('spokenTask')}

Conversation so far:
{conv}

Continue with exactly {missing} more student turns and {missing} AI replies.
- Each student turn: 2 sentences of natural spoken English (about 18-30 words), directly responding to the last AI message and covering any remaining task points.
- Each AI reply: 1-2 sentences, natural reaction plus a follow-up question; the last AI reply can bring the conversation to a warm close.
- Return ONLY valid JSON (no markdown): {{"turns":[{{"student":"...","ai":"..."}}...]}}'''
    turns=None
    for attempt in range(3):
        txt=sb.llm_chat([{'role':'user','content':prompt}], temperature=0.7 if attempt==0 else 0.4, max_tokens=1200)
        s=re.sub(r'^```(?:json)?\s*','',txt.strip()); s=re.sub(r'\s*```$','',s)
        i=s.find('{'); j=s.rfind('}')
        try:
            d=json.loads(s[i:j+1])
            if isinstance(d.get('turns'),list) and len(d['turns'])>=missing:
                turns=d['turns'][:missing]; break
        except Exception as e:
            print('parse retry',e,txt[:200])
    if not turns: raise SystemExit('no turns')
    outdir=os.path.join(sb.WORK, f'p{pid}'); os.makedirs(outdir, exist_ok=True)
    json.dump(turns, open(os.path.join(outdir, 'chatfix_turns.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for k,t in enumerate(turns):
        print('TURN', k, 'STUDENT:', t['student'])
        print('AI:', t['ai'])
    for k,t in enumerate(turns):
        ti=existing_users+k
        wav=os.path.join(outdir, f'chatfix_{k}.wav')
        sb.tts_clone(t['student'], wav)
        pcm=sb.wav_to_pcm16k(wav)
        try:
            sc=sb.xfise_eval(t['student'], pcm)
        except Exception as e:
            ascii_text=''.join(ch if ord(ch)<128 else ' ' for ch in t['student'])
            print('xfise retry ascii:', repr(ascii_text))
            sc=sb.xfise_eval(ascii_text, pcm)
        url=sb.upload_wav(wav, f'chatfix{pid}_{k}.wav')
        user={'sessionId':sid,'role':'user','content':t['student'],'audioUrl':url,'orderId':ti,'messageType':0,'contentScore':0,'logicScore':0,'voiceScore':0,'totalScore':sc['total'],'accuracyScore':sc['accuracy'],'fluencyScore':sc['fluency'],'integrityScore':sc['integrity'],'standardScore':sc['standard'],'lowScoreWords':''}
        print('insert user',ti,sb.api('POST','/cms/chat/insertMessage', params={'lang':'en'}, data=user).get('code'))
        ai={'sessionId':sid,'role':'assistant','content':t['ai'],'audioUrl':'','orderId':ti+1,'messageType':0,'contentScore':0,'logicScore':0,'voiceScore':0,'totalScore':0,'accuracyScore':0,'fluencyScore':0,'integrityScore':0,'standardScore':0,'lowScoreWords':''}
        print('insert ai',ti+1,sb.api('POST','/cms/chat/insertMessage', params={'lang':'en'}, data=ai).get('code'))
print('completeChat',sb.api('POST','/cms/chat/completeChat', params={'sessionId':sid}))
for i in range(30):
    r=sb.api('GET','/cms/chat/listChats', params={'sessionIds':sid})
    d=(r.get('data') or [{}])[0]
    print('poll',i,'graded',d.get('graded'),'score',d.get('totalscore'))
    if d.get('graded'): break
    time.sleep(4)
a=sb.api('POST','/ams/practice/createPracticeAnswer', params={'practiceId':pid})['data']
print('FINAL',{k:a.get(k) for k in ['complete','grade','storysScore','wordsScore','spokenCnt','totalScore']})
