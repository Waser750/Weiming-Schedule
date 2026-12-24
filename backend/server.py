"""Loopback-only HTTP interface. Only explicitly named assets are served."""
import json
import re
import sqlite3
import threading
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import articles, files, importer
from .store import pack, check, meta, mutate, snapshot

ROOT = Path(__file__).resolve().parents[1] / 'frontend'

ASSETS={'/':'index.html','/style.css':'style.css','/ui.js':'ui.js','/icons.js':'icons.js','/lake.svg':'lake.svg','/mark.svg':'mark.svg'}
ASSETS.update({'/theme.js':'theme.js','/lake-night.svg':'lake-night.svg'})
ASSETS['/files.js']='files.js'
ASSETS['/articles.js']='articles.js'
def external_summary(home):
    """Only counters are visible to the personal board. Never expose paths or message text."""
    cfg=home/'external-settings.json'
    report=home/'external'/'status.json'
    try:
        if cfg.resolve()!=cfg or not cfg.is_file() or cfg.stat().st_size>65536:
            return None
        data=json.loads(cfg.read_text('utf-8-sig'))
        if data.get('enabled') is not True:
            return None
        if report.resolve()!=report or not report.is_file() or report.stat().st_size>512*1024:
            return {'waiting':True}
        record=json.loads(report.read_text('utf8'))
        items=record['sources']
        if list(items)!=data['sources']:
            return {'waiting':True}
        totals={key:sum(int(item[key]) for item in items.values()) for key in ('pending','ready','warnings')}
        return dict(totals,at=str(record['at'])[:19],partial=bool(record['partial']),count=len(items))
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError,OverflowError):
        return {'waiting':True}


class Handler(BaseHTTPRequestHandler):
    def board(self,db):
        data=snapshot(db)
        if not self.server.demo:
            data['external']=external_summary(self.server.database.parents[1])
        return data

    def log_message(self,*args):pass
    def send(self,code,body,mime='application/json',disposition=None):
        payload=body if isinstance(body,bytes) else pack(body).encode()
        self.send_response(code)
        if disposition:self.send_header('Content-Disposition',disposition)
        for key,val in {'Content-Type':mime+(';charset=utf-8' if mime.startswith(('text/','application/json')) else ''),'Content-Length':str(len(payload)),'Cache-Control':'no-store',
                        'Cross-Origin-Resource-Policy':'same-origin',
                        'Content-Security-Policy':"default-src 'self'; object-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'",
                        'Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff'}.items():self.send_header(key,val)
        self.end_headers()
        try:self.wfile.write(payload)
        except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError):pass
    def allowed(self):
        return self.headers.get('Host')==self.server.authority and self.headers.get('Sec-Fetch-Site','none') in ['none','same-origin']
    def do_GET(self):
        if not self.allowed() and not (self.path=='/' and self.headers.get('Host')==self.server.authority):return self.send(403,{})
        if self.path in ASSETS:
            f=ROOT/ASSETS[self.path]
            return self.send(200,f.read_bytes(),{'.css':'text/css','.js':'text/javascript','.html':'text/html','.svg':'image/svg+xml'}[f.suffix])
        match=re.fullmatch(r'/api/file/([0-9a-f]{64})/(open|download|preview|[1-9][0-9]{0,4})',self.path)
        if match:
            with closing(sqlite3.connect(self.server.database)) as db:links=meta(db,'attachments',{})
            return files.serve(self,self.server.database.parent/'attachments',links,*match.groups())
        if self.path=='/api/articles':
            try:
                with closing(sqlite3.connect(self.server.database)) as db:events=snapshot(db)['events']
                home=None if self.server.demo else self.server.database.parents[1]
                return self.send(200,articles.library(events,home))
            except (OSError,ValueError,TypeError,AttributeError):
                return self.send(503,{'error':'推文索引暂不可读'})
        if self.path=='/api/data':
            with closing(sqlite3.connect(self.server.database)) as db:
                db.execute('begin')
                return self.send(200,self.board(db))
        if self.path=='/api/version':
            with closing(sqlite3.connect(self.server.database)) as db:return self.send(200,dict(version=meta(db,'version',0)))
        if self.path=='/api/health':return self.send(200,dict(app='weiming-public-1',demo=self.server.demo))
        self.send(404,{})
    def do_POST(self):
        if not self.allowed() or self.headers.get('Origin')!='http://'+self.server.authority or self.headers.get('X-Board')!='1':
            return self.send(403,{})
        if self.path!='/api/action':return self.send(404,{})
        try:
            n=int(self.headers.get('Content-Length',0))
            check(0<n<4000000,'请求内容过大')
            d=json.loads(self.rfile.read(n))
            with closing(sqlite3.connect(self.server.database)) as db,db:
                if d.get('op')=='import':
                    check(not self.server.demo, "演示模式不接受导入")
                    check(isinstance(d.get("version"), int), "导入需要当前版本")
                    importer.ingest(db, [(d['records'], None)], self.server.database.parent/'attachments',
                                    version=d['version'])
                    eid=None
                else:
                    eid=mutate(db,d)
                data=self.board(db)
            self.send(200,dict(data,id=eid))
        except ValueError as ex:self.send(400,dict(error=str(ex)))
        except Exception as ex:self.send(400,dict(error='操作未生效，已保留原数据 · '+type(ex).__name__))

def serve(database, port, demo, launch):
    with ThreadingHTTPServer(('127.0.0.1', port), Handler) as server:
        server.database = database
        server.demo = demo
        server.authority = '127.0.0.1:' + str(server.server_port)
        url = 'http://' + server.authority + '/'
        print(('演示库' if demo else '个人库')+'  '+url+'  ·  Ctrl+C 停止', flush=True)
        if launch:
            threading.Timer(0.25, webbrowser.open, args=(url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
