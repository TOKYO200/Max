from __future__ import annotations
import os, io, re, json, uuid, zipfile, secrets, hashlib
from datetime import datetime, timezone
from typing import Any
import httpx
import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

APP_NAME = os.getenv('APP_NAME', 'MAX AI')
DATABASE_URL = os.getenv('DATABASE_URL', '').strip()
NVIDIA_API_KEY = os.getenv('NVIDIA_API_KEY', '').strip()
NVIDIA_BASE_URL = os.getenv('NVIDIA_BASE_URL', 'https://integrate.api.nvidia.com/v1').rstrip('/')
NVIDIA_MODEL = os.getenv('NVIDIA_MODEL', 'nvidia/nemotron-3.5-super-vl-120b-a12b')
SESSION_SECRET = os.getenv('SESSION_SECRET', '')
MAX_ACCESS_PASSWORD = os.getenv('MAX_ACCESS_PASSWORD', '').strip()
MAX_UPLOAD_BYTES = int(os.getenv('MAX_UPLOAD_BYTES', str(15 * 1024 * 1024)))
MAX_PROJECT_FILES = int(os.getenv('MAX_PROJECT_FILES', '150'))
MAX_FILE_BYTES = int(os.getenv('MAX_FILE_BYTES', str(2 * 1024 * 1024)))

app = FastAPI(title=APP_NAME, version='2.0.0')
app.mount('/static', StaticFiles(directory='static'), name='static')

@app.middleware('http')
async def require_app_password(request: Request, call_next):
    public_paths = {'/health', '/api/auth/login', '/'}
    path = request.url.path
    if MAX_ACCESS_PASSWORD and path not in public_paths and not path.startswith('/static/') and not request.session.get('authenticated'):
        return JSONResponse({'detail':'سجّل الدخول أولاً.'}, status_code=401)
    if MAX_ACCESS_PASSWORD and path == '/' and not request.session.get('authenticated'):
        token = csrf(request)
        page = open('static/login.html', encoding='utf-8').read().replace('__CSRF__', token).replace('__APP_NAME__', APP_NAME)
        return HTMLResponse(page)
    return await call_next(request)

app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET or 'dev-only-change-this-secret-before-deploy', same_site='lax', https_only=os.getenv('COOKIE_HTTPS_ONLY','true').lower() == 'true', max_age=60*60*24*30)

SCHEMA = '''
CREATE TABLE IF NOT EXISTS max_conversations (
 id BIGSERIAL PRIMARY KEY, session_id TEXT NOT NULL, title TEXT NOT NULL DEFAULT 'New chat',
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_max_conversations_session ON max_conversations(session_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS max_messages (
 id BIGSERIAL PRIMARY KEY, conversation_id BIGINT NOT NULL REFERENCES max_conversations(id) ON DELETE CASCADE,
 role TEXT NOT NULL CHECK(role IN ('user','assistant')), content TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_max_messages_conversation ON max_messages(conversation_id,id);
CREATE TABLE IF NOT EXISTS max_project_files (
 id BIGSERIAL PRIMARY KEY, session_id TEXT NOT NULL, path TEXT NOT NULL, content BYTEA NOT NULL,
 file_size BIGINT NOT NULL, sha256 TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(session_id,path)
);
CREATE INDEX IF NOT EXISTS idx_max_project_files_session ON max_project_files(session_id,path);
CREATE TABLE IF NOT EXISTS max_agent_runs (
 id BIGSERIAL PRIMARY KEY, session_id TEXT NOT NULL, task TEXT NOT NULL, planner TEXT NOT NULL,
 coder TEXT NOT NULL, reviewer TEXT NOT NULL, edits JSONB NOT NULL DEFAULT '[]'::jsonb,
 status TEXT NOT NULL DEFAULT 'reviewed', created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS max_file_versions (
 id BIGSERIAL PRIMARY KEY, session_id TEXT NOT NULL, file_id BIGINT NOT NULL REFERENCES max_project_files(id) ON DELETE CASCADE,
 old_content BYTEA NOT NULL, new_sha256 TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
'''

def db():
    if not DATABASE_URL:
        raise HTTPException(503, 'أضف DATABASE_URL لقاعدة Neon PostgreSQL ضمن Environment في Render.')
    return psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=10)

def ensure_schema():
    with db() as conn:
        for statement in SCHEMA.split(';'):
            if statement.strip():
                conn.execute(statement)

def sid(request: Request) -> str:
    if 'max_sid' not in request.session:
        request.session['max_sid'] = secrets.token_urlsafe(32)
    return request.session['max_sid']

def csrf(request: Request) -> str:
    if 'csrf' not in request.session:
        request.session['csrf'] = secrets.token_urlsafe(32)
    return request.session['csrf']

def verify_csrf(request: Request):
    supplied = request.headers.get('x-csrf-token','')
    expected = request.session.get('csrf','')
    if not expected or not secrets.compare_digest(supplied, expected):
        raise HTTPException(403, 'انتهت صلاحية الجلسة. حدّث الصفحة وحاول مجدداً.')

def clean_text(value: Any, limit: int = 12000) -> str:
    return str(value or '').strip()[:limit]

def nvidia(messages: list[dict], max_tokens: int = 1600, temperature: float = 0.5, timeout_seconds: int = 70) -> str:
    if not NVIDIA_API_KEY:
        raise HTTPException(503, 'أضف NVIDIA_API_KEY في Render Environment أولاً.')
    payload = {'model': NVIDIA_MODEL, 'messages': messages, 'max_tokens': max_tokens, 'temperature': temperature, 'stream': False}
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout_seconds, connect=min(10, timeout_seconds))) as client:
            r = client.post(f'{NVIDIA_BASE_URL}/chat/completions', headers={'Authorization': f'Bearer {NVIDIA_API_KEY}', 'Content-Type':'application/json'}, json=payload)
        if r.status_code >= 400:
            detail = 'تحقق من NVIDIA_API_KEY واسم النموذج وحدود حسابك.'
            raise HTTPException(502, f'خدمة NVIDIA رفضت الطلب (HTTP {r.status_code}). {detail}')
        data = r.json()
        answer = data.get('choices',[{}])[0].get('message',{}).get('content','')
        if isinstance(answer, list):
            answer = '\n'.join(str(x.get('text','')) for x in answer if isinstance(x,dict))
        if not str(answer).strip():
            raise HTTPException(502, 'وصل رد فارغ من نموذج NVIDIA.')
        return str(answer).strip()
    except httpx.TimeoutException:
        raise HTTPException(504, 'انتهت مهلة الاتصال بنموذج NVIDIA. حاول مرة أخرى.')
    except httpx.HTTPError:
        raise HTTPException(502, 'تعذر الاتصال بخدمة NVIDIA حالياً.')

def parse_json_payload(text: str) -> dict:
    raw = text.strip()
    raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw, flags=re.I)
    try: return json.loads(raw)
    except Exception:
        m = re.search(r'\{.*\}', raw, flags=re.S)
        if m:
            try: return json.loads(m.group(0))
            except Exception: pass
    return {'summary': text[:12000], 'edits': []}

@app.on_event('startup')
def startup():
    if DATABASE_URL:
        ensure_schema()

@app.get('/', response_class=HTMLResponse)
def home(request: Request):
    csrf_token = csrf(request)
    html = open('static/index.html', encoding='utf-8').read()
    html = html.replace('__CSRF__', csrf_token).replace('__APP_NAME__', APP_NAME)
    return HTMLResponse(html)

@app.post('/api/auth/login')
def login(request: Request, body: dict):
    verify_csrf(request)
    supplied = str(body.get('password',''))
    if not MAX_ACCESS_PASSWORD:
        request.session['authenticated'] = True
        return {'ok':True}
    if not secrets.compare_digest(supplied, MAX_ACCESS_PASSWORD):
        raise HTTPException(401,'كلمة المرور غير صحيحة.')
    request.session['authenticated'] = True
    return {'ok':True}

@app.post('/api/auth/logout')
def logout(request: Request):
    verify_csrf(request)
    request.session.clear()
    return {'ok':True}

@app.get('/health')
def health():
    return {'ok': True, 'app': APP_NAME, 'version':'2.0.0', 'database_configured': bool(DATABASE_URL), 'nvidia_configured': bool(NVIDIA_API_KEY)}

@app.post('/api/chat')
def chat(request: Request, body: dict):
    verify_csrf(request); session = sid(request)
    message = clean_text(body.get('message'), 8000); conv_id = int(body.get('conversation_id') or 0)
    if not message: raise HTTPException(422, 'اكتب رسالتك أولاً.')
    with db() as conn:
        if conv_id:
            conv = conn.execute('SELECT id FROM max_conversations WHERE id=%s AND session_id=%s', (conv_id,session)).fetchone()
            if not conv: conv_id = 0
        if not conv_id:
            conv = conn.execute('INSERT INTO max_conversations(session_id,title) VALUES(%s,%s) RETURNING id', (session,message[:70])).fetchone(); conv_id = conv['id']
        conn.execute("INSERT INTO max_messages(conversation_id,role,content) VALUES(%s,'user',%s)", (conv_id,message))
        rows = conn.execute('SELECT role,content FROM max_messages WHERE conversation_id=%s ORDER BY id DESC LIMIT 18',(conv_id,)).fetchall()
        rows.reverse()
        system = '''You are MAX, a capable personal AI assistant and software engineering partner. Respond in the user's language and dialect. Be practical, clear, and honest. You can explain code, plan work, and guide users through the project workspace. Never claim a file was changed, code was run, or a task was completed unless a server tool confirms it. Do not invent access to the user's device, hosting, accounts, or private files. For actual project changes, use the MAX Project Workspace and Agent workflow. Browser actions are limited to the explicit UI action allowlist: wave, dance, happy, think, reset. Never request or expose API secrets.'''
        answer = nvidia([{'role':'system','content':system}] + [{'role':r['role'],'content':r['content']} for r in rows])
        conn.execute("INSERT INTO max_messages(conversation_id,role,content) VALUES(%s,'assistant',%s)",(conv_id,answer))
        conn.execute('UPDATE max_conversations SET updated_at=now() WHERE id=%s',(conv_id,))
    match = re.search(r'\[MAX_ACTION:(wave|dance|happy|think|reset)\]',answer,re.I)
    answer = re.sub(r'\[MAX_ACTION:(?:wave|dance|happy|think|reset)\]','',answer,flags=re.I).strip()
    return {'answer':answer,'action':match.group(1).lower() if match else None,'conversation_id':conv_id}

@app.get('/api/history')
def history(request: Request, id: int = 0):
    session=sid(request)
    with db() as conn:
        if id:
            c=conn.execute('SELECT id,title,created_at FROM max_conversations WHERE id=%s AND session_id=%s',(id,session)).fetchone()
            if not c: raise HTTPException(404,'المحادثة غير موجودة.')
            msgs=conn.execute('SELECT role,content,created_at FROM max_messages WHERE conversation_id=%s ORDER BY id',(id,)).fetchall()
            return {'conversation':c,'messages':msgs}
        items=conn.execute('SELECT id,title,updated_at FROM max_conversations WHERE session_id=%s ORDER BY updated_at DESC LIMIT 40',(session,)).fetchall()
        return {'conversations':items}

ALLOWED_EXT = {'.txt','.md','.py','.js','.ts','.tsx','.jsx','.php','.css','.scss','.html','.htm','.json','.yaml','.yml','.toml','.ini','.sql','.xml','.sh','.bat','.go','.rs','.java','.kt','.c','.cpp','.h','.hpp','.vue','.svelte','.env.example'}
BLOCKED_PARTS = {'.git','node_modules','vendor','__pycache__','.venv','venv','dist','build','.idea','.vscode'}
BLOCKED_NAMES = {'.env','.env.local','.env.production','config.php','secrets.json','id_rsa','id_ed25519'}
def safe_project_path(path: str) -> str:
    path = path.replace('\\','/').strip().lstrip('/')
    parts = [p for p in path.split('/') if p not in ('','.')] 
    if not parts or any(p == '..' or p in BLOCKED_PARTS for p in parts): raise ValueError('مسار ملف غير مسموح.')
    if any(p.lower() in BLOCKED_NAMES or p.lower().startswith('.env.') for p in parts): raise ValueError('تم رفض ملف قد يحتوي أسراراً.')
    ext = os.path.splitext(parts[-1])[1].lower()
    if ext not in ALLOWED_EXT: raise ValueError('امتداد الملف غير مدعوم: '+(ext or '(بدون امتداد)'))
    return '/'.join(parts)

def save_file(conn, session: str, path: str, content: bytes):
    if len(content) > MAX_FILE_BYTES: raise ValueError(f'الملف أكبر من الحد ({MAX_FILE_BYTES//1024}KB): {path}')
    sha=hashlib.sha256(content).hexdigest()
    conn.execute('''INSERT INTO max_project_files(session_id,path,content,file_size,sha256) VALUES(%s,%s,%s,%s,%s)
      ON CONFLICT(session_id,path) DO UPDATE SET content=EXCLUDED.content,file_size=EXCLUDED.file_size,sha256=EXCLUDED.sha256,updated_at=now()''',(session,path,content,len(content),sha))

@app.post('/api/project/import')
def import_project(request: Request, file: UploadFile = File(...)):
    verify_csrf(request); session=sid(request)
    raw=file.file.read(MAX_UPLOAD_BYTES+1)
    if len(raw)>MAX_UPLOAD_BYTES: raise HTTPException(413,'حجم ZIP يتجاوز 15MB.')
    name=(file.filename or '').lower(); added=[]; skipped=[]
    try:
        if name.endswith('.zip'):
            z=zipfile.ZipFile(io.BytesIO(raw))
            if len(z.infolist())>MAX_PROJECT_FILES: raise HTTPException(413,f'الحد الأقصى {MAX_PROJECT_FILES} ملفاً للمشروع.')
            total_uncompressed=sum(i.file_size for i in z.infolist())
            if total_uncompressed>50*1024*1024: raise HTTPException(413,'الحجم الإجمالي بعد فك الضغط يتجاوز 50MB.')
            with db() as conn:
                count=conn.execute('SELECT count(*) AS n FROM max_project_files WHERE session_id=%s',(session,)).fetchone()['n']
                for info in z.infolist():
                    if info.is_dir(): continue
                    try: path=safe_project_path(info.filename)
                    except ValueError: skipped.append(info.filename); continue
                    if info.file_size>MAX_FILE_BYTES or info.file_size==0: skipped.append(path); continue
                    if count+len(added)>=MAX_PROJECT_FILES: skipped.append(path); continue
                    data=z.read(info)
                    if b'\x00' in data[:4096]: skipped.append(path); continue
                    save_file(conn,session,path,data); added.append(path)
        else:
            path=safe_project_path(file.filename or 'uploaded.txt')
            if len(raw)>MAX_FILE_BYTES: raise HTTPException(413,'الملف أكبر من الحد المسموح.')
            with db() as conn:
                save_file(conn,session,path,raw); added.append(path)
    except zipfile.BadZipFile: raise HTTPException(400,'ملف ZIP غير صالح.')
    except ValueError as e: raise HTTPException(422,str(e))
    return {'ok':True,'added':added,'skipped':skipped,'message':f'تم استيراد {len(added)} ملف.'}

@app.get('/api/project')
def project_list(request: Request):
    with db() as conn:
        rows=conn.execute('SELECT id,path,file_size,sha256,updated_at FROM max_project_files WHERE session_id=%s ORDER BY path LIMIT 200',(sid(request),)).fetchall()
        return {'files':rows}

@app.get('/api/project/{file_id:int}')
def project_read(request: Request,file_id:int):
    with db() as conn:
        row=conn.execute('SELECT id,path,content,file_size,sha256 FROM max_project_files WHERE id=%s AND session_id=%s',(file_id,sid(request))).fetchone()
        if not row: raise HTTPException(404,'الملف غير موجود.')
        try: content=bytes(row['content']).decode('utf-8')
        except UnicodeDecodeError: content='[تعذر عرض الملف كنص UTF-8]'
        return {'file':{'id':row['id'],'path':row['path'],'content':content,'file_size':row['file_size'],'sha256':row['sha256']}}

@app.post('/api/agents/run')
def run_agents(request: Request, body: dict):
    verify_csrf(request); session=sid(request)
    task=clean_text(body.get('task'),5000); ids=[int(x) for x in body.get('file_ids',[])][:15]
    if not task: raise HTTPException(422,'اكتب المهمة المطلوبة.')
    with db() as conn:
        all_paths={r['path'] for r in conn.execute('SELECT path FROM max_project_files WHERE session_id=%s',(session,)).fetchall()}
        files=conn.execute('SELECT id,path,content FROM max_project_files WHERE session_id=%s AND id=ANY(%s) ORDER BY path',(session,ids)).fetchall() if ids else []
        project_context=[]
        selected_paths={f['path'] for f in files}
        for f in files:
            raw=bytes(f['content'])
            if len(raw)<=70000:
                try: project_context.append({'path':f['path'],'content':raw.decode('utf-8')})
                except UnicodeDecodeError: pass
        context=json.dumps(project_context,ensure_ascii=False)[:500000]
    planner=nvidia([{'role':'system','content':'You are MAX Planner, a senior software architect. Analyze the task and supplied project files. Produce a concise actionable plan, identify relevant files, dependencies and risks. Do not claim changes were made.'},{'role':'user','content':f'TASK:\n{task}\nPROJECT FILES:\n{context}'}],900,.25,24)
    coder_raw=nvidia([{'role':'system','content':'''You are MAX Coder, an expert coding agent. Return ONLY valid JSON, no markdown, with this schema: {"summary":"...","edits":[{"path":"relative/path.ext","content":"FULL replacement file content","reason":"..."}],"new_files":[{"path":"...","content":"...","reason":"..."}]}. Only include files that genuinely need modification. Prefer complete file content over patches. Never include secrets, credentials, binaries, or arbitrary shell commands. Never invent a file's unseen content. If not enough context, return empty edits and explain in summary. Use only safe source/config text extensions.''','role':'system'},{'role':'user','content':f'TASK:\n{task}\nPLAN:\n{planner}\nPROJECT FILES:\n{context}'}],3000,.2,28)
    parsed=parse_json_payload(coder_raw); summary=clean_text(parsed.get('summary') or coder_raw,12000); edits=[]
    for item in (parsed.get('edits') or [])+(parsed.get('new_files') or []):
        if not isinstance(item,dict): continue
        try: path=safe_project_path(str(item.get('path','')))
        except ValueError: continue
        if path in all_paths and path not in selected_paths: continue
        content=str(item.get('content',''))
        if len(content.encode('utf-8'))>MAX_FILE_BYTES: continue
        if any(x['path']==path for x in edits): continue
        edits.append({'path':path,'content':content,'reason':clean_text(item.get('reason'),500),'is_new':path not in all_paths})
    reviewer=nvidia([{'role':'system','content':'You are MAX Reviewer, an independent code reviewer. Review the proposed changes for correctness, security, compatibility, missing context and tests. Explicitly state whether the patch is ready for user approval. You did not run tests.'},{'role':'user','content':f'TASK:\n{task}\nPLAN:\n{planner}\nPROPOSED CHANGES:\n{json.dumps(edits,ensure_ascii=False)[:350000]}'}],900,.25,24)
    with db() as conn:
        row=conn.execute('INSERT INTO max_agent_runs(session_id,task,planner,coder,reviewer,edits) VALUES(%s,%s,%s,%s,%s,%s::jsonb) RETURNING id',(session,task,planner,summary,reviewer,json.dumps(edits,ensure_ascii=False))).fetchone()
    return {'ok':True,'run_id':row['id'],'planner':planner,'coder':summary,'reviewer':reviewer,'edits':[{'path':e['path'],'reason':e['reason'],'is_new':e['is_new']} for e in edits],'message':'تم إعداد التعديلات المقترحة. لم تُطبق على الملفات بعد.'}

@app.post('/api/agents/{run_id}/apply')
def apply_edits(request: Request,run_id:int,body:dict):
    verify_csrf(request); session=sid(request); selected=set(int(x) for x in body.get('indices',[]))
    with db() as conn:
        run=conn.execute('SELECT edits FROM max_agent_runs WHERE id=%s AND session_id=%s',(run_id,session)).fetchone()
        if not run: raise HTTPException(404,'نتيجة الوكيل غير موجودة.')
        edits=run['edits'] if isinstance(run['edits'],list) else json.loads(run['edits'])
        if not selected or any(i<0 or i>=len(edits) for i in selected): raise HTTPException(422,'اختر تعديلاً واحداً على الأقل.')
        applied=[]
        for i in sorted(selected):
            edit=edits[i]; path=safe_project_path(edit['path']); data=edit['content'].encode('utf-8')
            old=conn.execute('SELECT id,content FROM max_project_files WHERE session_id=%s AND path=%s',(session,path)).fetchone()
            if old:
                conn.execute('INSERT INTO max_file_versions(session_id,file_id,old_content,new_sha256) VALUES(%s,%s,%s,%s)',(session,old['id'],old['content'],hashlib.sha256(data).hexdigest()))
            save_file(conn,session,path,data); applied.append(path)
    return {'ok':True,'applied':applied,'message':'تم تطبيق التعديلات المختارة داخل مساحة المشروع.'}

@app.post('/api/project/{file_id:int}/undo')
def undo_file(request: Request,file_id:int):
    verify_csrf(request); session=sid(request)
    with db() as conn:
        current=conn.execute('SELECT id FROM max_project_files WHERE id=%s AND session_id=%s',(file_id,session)).fetchone()
        if not current: raise HTTPException(404,'الملف غير موجود.')
        version=conn.execute('SELECT id,old_content FROM max_file_versions WHERE file_id=%s AND session_id=%s ORDER BY id DESC LIMIT 1',(file_id,session)).fetchone()
        if not version: raise HTTPException(404,'لا توجد نسخة سابقة لاستعادتها.')
        old=bytes(version['old_content'])
        conn.execute('UPDATE max_project_files SET content=%s,file_size=%s,sha256=%s,updated_at=now() WHERE id=%s',(old,len(old),hashlib.sha256(old).hexdigest(),file_id))
        conn.execute('DELETE FROM max_file_versions WHERE id=%s',(version['id'],))
    return {'ok':True,'message':'تم استرجاع النسخة السابقة من الملف.'}

@app.get('/api/project/export')
def export_project(request: Request):
    session=sid(request); mem=io.BytesIO()
    with db() as conn:
        rows=conn.execute('SELECT path,content FROM max_project_files WHERE session_id=%s ORDER BY path',(session,)).fetchall()
    if not rows: raise HTTPException(404,'لا توجد ملفات لتصديرها.')
    with zipfile.ZipFile(mem,'w',zipfile.ZIP_DEFLATED) as z:
        for row in rows: z.writestr(row['path'],bytes(row['content']))
    mem.seek(0)
    return StreamingResponse(mem,media_type='application/zip',headers={'Content-Disposition':'attachment; filename="max-project-updated.zip"'})

@app.post('/api/action')
def action(request: Request,body:dict):
    verify_csrf(request); action=body.get('action')
    if action not in {'wave','dance','happy','think','reset'}: raise HTTPException(422,'الأمر غير مسموح.')
    return {'ok':True,'action':action}
