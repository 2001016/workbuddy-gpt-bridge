import time, os, json, sys, secrets, hmac, socket, threading, re, logging, tempfile
from pathlib import Path
from logging.handlers import RotatingFileHandler
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
import requests
DIR=Path(__file__).resolve().parent
CFG=Path.home()/'.workbuddy/models.json'
PORT=18374
HOST=f'127.0.0.1:{PORT}'
UP='https://api.openai.com/v1/chat/completions'
END='/v1/chat/completions'
LOCAL='http://'+HOST+END
MODELS=('gpt-5.4-mini','gpt-5.4','gpt-6.2-sol','gpt-6.3-astra')
def models():return json.loads(CFG.read_bytes())
def source(rows):
    x,=[x for x in rows if x.get('url')==UP and x.get('id')=='gpt-4.1-mini']
    assert x['apiKey'].startswith('sk-')
    return x
def prepare(obj):
    keys='model messages tools tool_choice parallel_tool_calls response_format stream stream_options max_completion_tokens'.split()
    data={k:obj[k] for k in keys if k in obj and obj[k]!=None}
    if not isinstance(data.get('messages'),list) or not data['messages']:raise ValueError()
    limit=obj.get('max_completion_tokens') or obj.get('max_tokens')
    if limit is not None:data['max_completion_tokens']=min(32000,max(1,int(limit)))
    data['store']=False
    if not data.get('stream'):data.pop('stream_options',None)
    if not data.get('tools'):
        for k in ('tools','parallel_tool_calls','tool_choice'):data.pop(k,None)
    return data
def to_response(data):
    out=dict(model=data['model'],store=False,stream=True,input=[],reasoning={'effort':'low'})
    items=out['input']
    for m in data['messages']:
        role=m['role']; body=m.get('content') or ''
        if role=='tool':
            items.append(dict(type='function_call_output',call_id=m['tool_call_id'],output=body if isinstance(body,str) else json.dumps(body,ensure_ascii=False)))
            continue
        if isinstance(body,list):
            parts=[]
            for v in body:
                if v['type']=='text':parts.append(dict(type='output_text' if role=='assistant' else 'input_text',text=v['text']))
                elif v['type']=='image_url':
                    im=v['image_url'];parts.append(dict(type='input_image',image_url=im['url'],detail=im.get('detail','auto')))
                else:raise ValueError()
            body=parts
        if body:items.append(dict(role=role,content=body))
        for call in m.get('tool_calls') or []:
            fn=call['function']
            items.append(dict(type='function_call',call_id=call['id'],name=fn['name'],arguments=fn['arguments']))
    if 'max_completion_tokens' in data:out['max_output_tokens']=max(16,data['max_completion_tokens'])
    if data.get('tools'):
        out['tools']=[dict(type='function',strict=False,**{k:f[k] for k in ('name','description','parameters') if k in f}) for f in [x['function'] for x in data['tools']]]
        tc=data.get('tool_choice','auto')
        out['tool_choice']=dict(type='function',name=tc['function']['name']) if isinstance(tc,dict) else tc
        out['parallel_tool_calls']=data.get('parallel_tool_calls',True)
    fmt=data.get('response_format',{})
    if fmt.get('type')=='json_schema':out['text']={'format':dict(type='json_schema',**fmt['json_schema'])}
    elif fmt.get('type')=='json_object':out['text']={'format':fmt}
    return out
def translate(handler,r,data):
    stream=data.get('stream')
    base=dict(id='chatcmpl-'+secrets.token_hex(12),created=int(time.time()),model=data['model'])
    text=[];calls=[];finish='stop';usage=None;end=False
    def emit(delta,reason=None):
        if not stream:return
        chunk=dict(**base,object='chat.completion.chunk',choices=[dict(index=0,delta=delta,finish_reason=reason)])
        handler.wfile.write(b'data: '+json.dumps(chunk).encode()+b'\n\n');handler.wfile.flush()
    for line in r.iter_lines(chunk_size=128):
        if not line.startswith(b'data: '):continue
        evt=json.loads(line[6:]);typ=evt.get('type')
        if typ=='response.created':
            base['model']=evt['response']['model']
            if stream:
                handler.started=True
                handler.send_response(200);handler.send_header('Content-Type','text/event-stream');handler.send_header('Cache-Control','no-store');handler.end_headers()
                emit({'role':'assistant','content':''})
        elif typ in ('response.output_text.delta','response.refusal.delta'):
            text.append(evt['delta']);emit(dict(content=evt['delta']))
        elif typ=='response.output_item.done' and evt['item']['type']=='function_call':
            x=evt['item']
            c=dict(id=x['call_id'],type='function',function=dict(name=x['name'],arguments=x['arguments']))
            emit(dict(tool_calls=[dict(index=len(calls),**c)]));calls.append(c)
        elif typ in ('response.completed','response.incomplete'):
            res=evt['response']
            if calls:finish='tool_calls'
            elif typ=='response.incomplete':finish='length'
            u=res.get('usage') or {}
            usage=dict(prompt_tokens=u.get('input_tokens',0),completion_tokens=u.get('output_tokens',0),total_tokens=u.get('total_tokens',0))
            end=True
            break
        elif typ in ('response.failed','error'):break
    if not end:raise RuntimeError('incomplete')
    if stream:
        emit({},finish)
        if (data.get('stream_options') or {}).get('include_usage'):
            handler.wfile.write(b'data: '+json.dumps(dict(**base,object='chat.completion.chunk',choices=[],usage=usage)).encode()+b'\n\n')
        handler.wfile.write(b'data: [DONE]\n\n')
    else:
        message=dict(role='assistant',content=''.join(text))
        if calls:message['tool_calls']=calls
        handler.reply(200,dict(**base,object='chat.completion',choices=[dict(index=0,message=message,finish_reason=finish)],usage=usage))
    log.info('HTTP 200 %s returned=%s tools_called=%s',data['model'],base['model'] if re.fullmatch('gpt-[0-9a-z.-]+',base['model']) else 'unknown',bool(calls))
log=logging.getLogger('bridge')
slots=threading.BoundedSemaphore(6)
class Server(ThreadingHTTPServer):
    allow_reuse_address=False
    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()
    def handle_error(self,*args):log.warning('connection interrupted')
class Handler(BaseHTTPRequestHandler):
    timeout=30
    def log_message(self,*args):pass
    def reply(self,code,obj):
        b=json.dumps(obj).encode()
        self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def fail(self,code,reason):self.reply(code,dict(error=dict(message='WorkBuddy GPT: '+reason,type='api_error',code=reason)))
    def valid(self):return self.headers.get('Host')==HOST and 'Origin' not in self.headers and not self.headers.get('Sec-Fetch-Site')
    def do_GET(self):
        if self.valid() and self.path=='/health':return self.reply(200,{'ready':True,'version':1,'pid':os.getpid()})
        self.fail(404,'not_found')
    def do_POST(self):
        if not self.valid():return self.fail(403,'forbidden')
        if self.path!=END:return self.fail(404,'not_found')
        if not slots.acquire(False):return self.fail(429,'busy')
        self.started=False
        try:self.forward()
        except (BrokenPipeError,ConnectionResetError):log.info('disconnected')
        except Exception as e:
            log.warning('request failed %s',type(e).__name__)
            if not self.started:self.fail(502,'upstream_or_config_error')
        finally:slots.release()
    def forward(self):
        rows=models()
        auth=self.headers.get('Authorization','')
        allowed=[x['id'] for x in rows if x.get('url')==LOCAL and x.get('id') in MODELS and x.get('apiKey','').startswith('wb-local-') and hmac.compare_digest('Bearer '+x['apiKey'],auth)]
        if len(allowed)!=1:
            log.warning('local authorization rejected')
            return self.fail(401,'unauthorized')
        n=int(self.headers.get('Content-Length','0'))
        if not 0<n<=33554432 or self.headers.get('Transfer-Encoding'):return self.fail(413,'invalid_length')
        try:
            raw=json.loads(self.rfile.read(n))
            if raw.get('model')!=allowed[0]:return self.fail(403,'model_mismatch')
            data=prepare(raw)
        except (TypeError,ValueError,AttributeError):return self.fail(400,'bad_request')
        name=data['model']
        log.info('request %s stream=%s tools=%d legacy=%s',name,bool(data.get('stream')),len(data.get('tools',[])),'max_tokens' in raw)
        with requests.Session() as s:
            s.trust_env=False
            is6=name.startswith('gpt-6')
            payload=to_response(data) if is6 else data
            with s.post('https://api.openai.com/v1/responses' if is6 else UP,headers={'Authorization':'Bearer '+source(rows)['apiKey']},json=payload,timeout=(12,240),stream=True,allow_redirects=False) as r:
                if r.status_code!=200:
                    try:err=r.json()['error']
                    except Exception:err={}
                    safe=lambda v:v if isinstance(v,str) and re.fullmatch('[a-z_]{2,45}',v) else 'unknown'
                    reason=safe(err.get('code'))+'_'+safe(err.get('param'))
                    log.warning('%s HTTP %d %s',name,r.status_code,reason)
                    return self.fail(r.status_code if 400<=r.status_code<600 else 502,reason)
                if is6:return translate(self,r,data)
                actual='unknown';calls=False
                def record(j):
                    nonlocal actual,calls
                    a=j.get('model','')
                    if re.fullmatch(r'gpt-[a-z0-9.-]{1,48}',a):actual=a
                    for ch in j.get('choices',[]):
                        if (ch.get('delta') or ch.get('message') or {}).get('tool_calls'):calls=True
                if data.get('stream'):
                    if 'text/event-stream' not in r.headers.get('Content-Type',''):return self.fail(502,'invalid_stream')
                    self.started=True
                    self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Cache-Control','no-store');self.end_headers()
                    for line in r.iter_lines(chunk_size=128):
                        if line.startswith(b'data:') and not line.endswith(b'[DONE]'):
                            try:record(json.loads(line[5:]))
                            except ValueError:pass
                        self.wfile.write(line+b'\n')
                        if not line:self.wfile.flush()
                else:
                    j=r.json();record(j);self.reply(200,j)
                log.info('HTTP 200 %s returned=%s tools_called=%s',name,actual,calls)
def configure():
    if CFG.is_symlink() or CFG.parent.is_symlink():raise ValueError('配置路径是链接，请人工检查。')
    if not CFG.is_file():raise ValueError('请先按说明在 WorkBuddy 添加 gpt-4.1-mini 直连模型。')
    old=CFG.read_bytes()
    rows=json.loads(old)
    if not isinstance(rows,list) or not all(isinstance(x,dict) for x in rows):raise ValueError('不支持的配置格式，未修改。')
    try:original=source(rows)
    except Exception:raise ValueError('请在 WorkBuddy 添加或修复 gpt-4.1-mini，接口地址和密钥要求见使用说明。')
    added=[]
    for name in MODELS:
        matches=[x for x in rows if x.get('id')==name]
        if matches:
            if len(matches)!=1 or matches[0].get('url')!=LOCAL or not str(matches[0].get('apiKey','')).startswith('wb-local-'):
                raise ValueError('检测到同名模型 '+name+'，请先在 WorkBuddy 里确认并处理冲突。未覆盖现有配置。')
            continue
        added.append(dict(id=name,name=name,vendor=original.get('vendor','custom'),url=LOCAL,apiKey='wb-local-'+secrets.token_urlsafe(32),supportsToolCall=True,supportsImages=True,supportsReasoning=False,useCustomProtocol=True))
    if not added:return
    print('将在本机 WorkBuddy 添加以下模型，保留原配置。请先从托盘退出 WorkBuddy。')
    print(', '.join(x['id'] for x in added))
    print('只复用本机已保存的 OpenAI 直连密钥。实际会话发送至 OpenAI，按 API 计费。')
    if not testing and input('确认修改本机模型配置？输入 Y 后回车，其他输入取消。 ').strip().lower()!='y':raise SystemExit
    with tempfile.NamedTemporaryFile(dir=CFG.parent,delete=False) as t:
        t.write(json.dumps(rows+added,ensure_ascii=False,indent=2).encode('utf8'))
    try:
        if CFG.read_bytes()!=old:raise ValueError('配置刚刚发生变化，请重试。')
        os.replace(t.name,CFG)
    finally:
        Path(t.name).unlink(missing_ok=True)
    print('模型已添加。')
def run():
    global CFG,DIR,testing
    testing='--self-test' in sys.argv
    if testing:
        with tempfile.TemporaryDirectory() as folder:
            CFG=Path(folder)/'models.json'
            CFG.write_text(json.dumps([dict(id='gpt-4.1-mini',url=UP,apiKey='sk-'+'dummy')]))
            configure();prev=CFG.read_bytes();configure()
            assert len(models())==5 and CFG.read_bytes()==prev
            assert to_response(prepare(dict(model=MODELS[2],messages=[dict(role='user',content='test')],max_tokens=64)))['max_output_tokens']==64
            with Server(('127.0.0.1',0),Handler) as s:assert s.server_port>0
            print('SELF TEST OK')
        return
    DIR=Path(os.environ['LOCALAPPDATA'])/'WorkBuddyGPT-Portable'
    DIR.mkdir(exist_ok=True)
    try:server=Server(('127.0.0.1',PORT),Handler)
    except OSError:raise ValueError('本机端口 18374 已占用。若服务已经运行，请直接在 WorkBuddy 中使用。')
    with server:
        configure()
        handler=RotatingFileHandler(DIR/'status.log',maxBytes=131072,backupCount=1)
        handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
        log.addHandler(handler);log.setLevel(logging.INFO)
        print('服务已启动。现在请打开 WorkBuddy，在新任务中选择 GPT 模型。')
        print('http://'+HOST+'/health')
        print('使用期间请保留或最小化窗口。关闭此窗口将停止服务。')
        log.info('ready pid=%s',os.getpid());server.serve_forever()
if __name__=='__main__':
    try:run()
    except KeyboardInterrupt:pass
    except Exception as e:
        if '--self-test' in sys.argv:print('SELF TEST ERROR',type(e).__name__);sys.exit(1)
        print(str(e) if type(e)==ValueError and not str(e).isascii() else '服务初始化失败，请检查文件权限和 WorkBuddy 模型配置。')
        input('按回车关闭。')
        sys.exit(1)
