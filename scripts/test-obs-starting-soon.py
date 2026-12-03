import base64, hashlib, json, os, sys, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import urlencode, urlsplit
from websockets.sync.client import connect
from PIL import Image, ImageChops

root=Path(os.environ["OBS_SMOKE_OUTPUT"]).resolve()
root.mkdir(parents=True, exist_ok=True)
cfg=json.loads((Path(os.environ["XDG_CONFIG_HOME"])/'obs-studio/plugin_config/obs-websocket/config.json').read_text())
for i in range(11):
    try:
        ws=connect(f'ws://127.0.0.1:{cfg["server_port"]}',open_timeout=2,proxy=None,max_size=12*1024*1024)
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError('OBS websocket not running')
with ws:
    hello=json.loads(ws.recv(timeout=5))
    a=hello['d']['authentication']
    hashb=lambda x:base64.b64encode(hashlib.sha256(x.encode()).digest()).decode()
    auth=hashb(hashb(cfg['server_password']+a['salt'])+a['challenge'])
    ws.send(json.dumps({'op':1,'d':{'rpcVersion':1,'authentication':auth}}))
    assert json.loads(ws.recv(timeout=8))['op']==2
    def req(name, **data):
        i=uuid.uuid4().hex
        ws.send(json.dumps({'op':6,'d':{'requestType':name,'requestId':i,'requestData':data}}))
        while True:
            r=json.loads(ws.recv(timeout=12))
            if r['op']==7 and r['d']['requestId']==i:
                assert r['d']['requestStatus']['result'],(name,r['d']['requestStatus'])
                return r['d'].get('responseData',{})
    version=req('GetVersion')
    print('Native OBS',version['obsVersion'],'WebSocket',version['obsWebSocketVersion'],flush=True)
    assert 'browser_source' in req('GetInputKindList',unversioned=True)['inputKinds']
    scene='Dot browser source smoke'
    req('CreateScene',sceneName=scene)
    req('SetCurrentProgramScene',sceneName=scene)
    asset=Path(sys.argv[1]).resolve()
    page_bytes = asset.read_bytes()
    page_requested = Event()

    class FixtureHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if urlsplit(self.path).path != "/starting-soon.html":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page_bytes)))
            self.end_headers()
            self.wfile.write(page_bytes)
            page_requested.set()

    fixture = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    Thread(target=fixture.serve_forever, daemon=True).start()
    base_url = f"http://127.0.0.1:{fixture.server_port}/starting-soon.html"
    act=req('CreateInput',sceneName=scene,inputName='Starting Soon smoke',inputKind='browser_source',inputSettings={
        'is_local_file':False,'url':base_url+'?'+urlencode({'title':'OBS Native Test','headline':'Scene Source','timer':'10','items':'First|Second'}),
        'width':1920,'height':1080,'shutdown':False,'restart_when_active':False,'fps_custom':True,'fps':30,
    },sceneItemEnabled=True)['sceneItemId']
    show = req('GetSourceActive', sourceName='Starting Soon smoke')
    print('OBS source visibility:', show, flush=True)
    def screenshot(name):
        data=req('GetSourceScreenshot',sourceName='Starting Soon smoke',imageFormat='png',imageWidth=1920,imageHeight=1080)['imageData']
        path=root/(name+'.png')
        path.write_bytes(base64.b64decode(data.split(',',1)[1]))
        image=Image.open(path).convert('RGB')
        assert image.size==(1920,1080)
        return image
    assert page_requested.wait(18), "CEF did not request the local fixture URL"
    start=time.monotonic()
    for _ in range(25):
        time.sleep(.25)
        first=screenshot('native-start')
        if first.getpixel((1700,900))!=(0,0,0) and max(first.getextrema()[0])>200:
            break
    else:
        raise RuntimeError('OBS Browser Source produced no visible pixels')
    time.sleep(.6)
    second=screenshot('native-motion')
    assert ImageChops.difference(first.crop((1050,270,1770,820)),second.crop((1050,270,1770,820))).getbbox()
    req('SetSceneItemEnabled',sceneName=scene,sceneItemId=act,sceneItemEnabled=False)
    time.sleep(max(1,10.5-(time.monotonic()-start)))
    req('SetSceneItemEnabled',sceneName=scene,sceneItemId=act,sceneItemEnabled=True)
    time.sleep(.8)
    finished=screenshot('native-ready')
    assert ImageChops.difference(first.crop((110,550,780,840)),finished.crop((110,550,780,840))).getbbox()
    print('Native 1920x1080 frame, moving radar and hide/show expiry screenshots captured.',flush=True)
    req('RemoveInput',inputName='Starting Soon smoke')
    req('RemoveScene',sceneName=scene)
    fixture.shutdown()
