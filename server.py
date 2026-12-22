from __future__ import annotations
import argparse, json, os, secrets, shutil, socket, subprocess, sys, tempfile, threading, time, traceback, urllib.parse, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import engine as E

HERE=Path(__file__).resolve().parent
MAX_UPLOAD=750*1024*1024
MAX_JSON=16*1024*1024
MIME={".pdf":"application/pdf",".txt":"text/plain; charset=utf-8",".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",".zip":"application/zip"}
class State:
    def __init__(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="NexusScan-");self.root=Path(self.tmp.name)
        self.sources={};self.jobs={};self.lock=threading.RLock();self.token=secrets.token_urlsafe(32);self.active=None
        self.ocr=E.check_ocr()
    def add(self,path,name):
        sid=E.uid();pages=E.inspect_source(path,sid,name)
        if sum(x["count"] for x in self.sources.values())+len(pages)>E.MAX_PAGES:raise ValueError("Límite de 2.000 páginas cargadas por sesión. Inicia otro proyecto.")
        self.sources[sid]={"path":path,"kind":pages[0]["kind"],"count":len(pages),"name":E.clean_name(name)}
        return pages
    def start(self,obj):
        with self.lock:
            if self.active and self.jobs[self.active]["status"]=="running":raise ValueError("Ya hay una exportación en curso.")
            # Retain only recent completed outputs; do not accumulate copies indefinitely.
            for k,old in list(self.jobs.items()):
                if old["status"]!="running" and len(self.jobs)>3:
                    Path(old["path"]).unlink(missing_ok=True);self.jobs.pop(k,None)
            pages=obj["pages"];opts=obj.get("options",{})
            if not isinstance(pages,list) or not 1<=len(pages)<=E.MAX_PAGES:raise ValueError("No hay páginas seleccionadas.")
            for p in pages:E.validate_page(p,self.sources)
            mode=opts.get("mode","searchable")
            if mode not in {"searchable","pdf","compressed","text","docx","images"}:raise ValueError("Formato inválido.")
            ext={"searchable":".pdf","pdf":".pdf","compressed":".pdf","text":".txt","docx":".docx","images":".zip"}[mode]
            jid=E.uid();name=E.clean_name(opts.get("title","Nexus-Scan"));name=Path(name).stem+ext
            path=self.root/(jid+ext)
            j={"id":jid,"status":"running","done":0,"total":len(pages),"message":"Preparando","file":name,"path":str(path),"cancel":False}
            self.jobs[jid]=j;self.active=jid;sources=dict(self.sources)
            def update(done,total,msg):
                with self.lock:j.update(done=done,total=total,message=msg)
            def task():
                try:
                    E.export_document(sources,pages,path,opts,update,lambda:j["cancel"])
                    with self.lock:j.update(status="done",ticket=secrets.token_urlsafe(24),done=len(pages),message="Archivo listo",size=path.stat().st_size)
                except InterruptedError:
                    with self.lock:j.update(status="cancelled",message="Exportación cancelada")
                except Exception as exc:
                    with self.lock:j.update(status="error",message=str(exc)[:600])
            threading.Thread(target=task,daemon=True).start();return jid
    def new_project(self):
        with self.lock:
            if self.active and self.jobs[self.active]["status"]=="running":raise ValueError("Cancela primero la exportación.")
            for s in self.sources.values():Path(s["path"]).unlink(missing_ok=True)
            for j in self.jobs.values():Path(j["path"]).unlink(missing_ok=True)
            self.sources.clear()
            self.jobs.clear()
            self.active=None
    def scan_wia(self):
        if os.name!="nt":raise ValueError("El escáner WIA solo está disponible en Windows.")
        path=self.root/(E.uid()+".jpg")
        script=HERE/"scan-wia.ps1"
        cmd=[str(Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"),"-NoProfile","-File",str(script),str(path)]
        result=subprocess.run(cmd,timeout=180,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode or not path.exists():raise ValueError("Escaneo cancelado o escáner WIA no disponible.")
        return self.add(path,"Escáner.jpg")
class Server(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,addr,state):
        super().__init__(addr,Handler);self.state=state
class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.0"
    def log_message(self,*args):pass
    @property
    def st(self):return self.server.state
    def send(self,code,body,mime="application/json; charset=utf-8",extra=None):
        self.send_response(code);self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(body)));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'")
        self.send_header("Permissions-Policy","camera=(self), microphone=()")
        for k,v in (extra or {}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(body)
    def json(self,obj,code=200):self.send(code,json.dumps(obj,ensure_ascii=False).encode())
    def valid_host(self):
        return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}
    def authorized(self,q):
        if not self.valid_host():return False
        origin=self.headers.get("Origin")
        if origin and origin not in {f"http://127.0.0.1:{self.server.server_port}",f"http://localhost:{self.server.server_port}"}:return False
        if self.parse()[0]=="/api/download" and self.command=="GET":
            with self.st.lock:
                j=self.st.jobs.get(q.get("id",[""])[0])
                supplied=q.get("ticket",[""])[0]
                if j and j["status"]=="done" and supplied.isascii() and secrets.compare_digest(supplied,j["ticket"]):
                    return True
        key=self.headers.get("X-Nexus-Token","")
        return key.isascii() and secrets.compare_digest(key,self.st.token)
    def parse(self):u=urllib.parse.urlsplit(self.path);return u.path,urllib.parse.parse_qs(u.query)
    def body_json(self):
        n=int(self.headers.get("Content-Length","0"))
        if n<0 or n>MAX_JSON:raise ValueError("Solicitud demasiado grande.")
        return json.loads(self.rfile.read(n).decode("utf-8"))
    def do_GET(self):
        path,q=self.parse()
        try:
            if not self.valid_host():self.json({"error":"Acceso no permitido"},403);return
            if path=="/":
                # Token is in a meta tag served only on loopback; other origins cannot read it.
                data=(HERE/"index.html").read_text("utf-8").replace("NEXUS_TOKEN_PLACEHOLDER",self.st.token)
                self.send(200,data.encode(),"text/html; charset=utf-8");return
            if path in ("/app.js","/style.css","/logo.svg"):
                file=HERE/path[1:]
                self.send(200,file.read_bytes(),{".js":"text/javascript; charset=utf-8",".css":"text/css; charset=utf-8",".svg":"image/svg+xml"}[file.suffix]);return
            if not self.authorized(q):self.json({"error":"Acceso no autorizado"},403);return
            if path=="/api/status":self.json({"ocr":self.st.ocr,"windows":os.name=="nt","version":"1.2.0-preview","limit":MAX_UPLOAD});return
            if path=="/api/job":
                j=self.st.jobs.get(q.get("id",[""])[0])
                if not j:raise ValueError("Exportación desconocida.")
                with self.st.lock:info={k:v for k,v in j.items() if k not in ("path","cancel")}
                self.json(info);return
            if path=="/api/download":
                j=self.st.jobs.get(q.get("id",[""])[0])
                if not j or j["status"]!="done":raise ValueError("Archivo aún no disponible.")
                f=Path(j["path"])
                self.send_response(200);self.send_header("Content-Type",MIME[f.suffix]);self.send_header("Content-Length",str(f.stat().st_size));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
                self.send_header("Content-Disposition","attachment; filename*=UTF-8''"+urllib.parse.quote(j["file"]));self.end_headers()
                with open(f,"rb") as src:shutil.copyfileobj(src,self.wfile,length=1024*1024)
                return
            self.json({"error":"No encontrado"},404)
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception as e:self.json({"error":str(e)[:600]},400)
    def do_POST(self):
        path,q=self.parse()
        if not self.authorized(q):self.json({"error":"Acceso no autorizado"},403);return
        try:
            if path=="/api/import":
                n=int(self.headers.get("Content-Length","0"))
                if n<1 or n>MAX_UPLOAD:raise ValueError("Archivo vacío o superior a 750 MB.")
                name=urllib.parse.unquote(self.headers.get("X-Nexus-Filename","documento"))
                suffix=Path(E.clean_name(name)).suffix.lower()
                dest=self.st.root/(E.uid()+suffix)
                try:
                    with open(dest,"wb") as f:
                        remaining=n
                        while remaining:
                            data=self.rfile.read(min(remaining,1024*1024))
                            if not data:raise ValueError("Carga incompleta.")
                            f.write(data);remaining-=len(data)
                    with self.st.lock:pages=self.st.add(dest,name)
                    self.json({"pages":pages});return
                except Exception:dest.unlink(missing_ok=True);raise
            obj=self.body_json()
            if path in ("/api/preview","/api/autocrop"):
                p=obj["page"];E.validate_page(p,self.st.sources)
                im=E.processed(self.st.sources[p["source"]],p,preview=True,raw=path=="/api/autocrop" or bool(obj.get("raw")))
                try:
                    if path=="/api/autocrop":self.json({"crop":E.autocrop(im)})
                    else:self.send(200,E.jpeg(im,85),"image/jpeg")
                finally:im.close()
                return
            if path=="/api/export":self.json({"id":self.st.start(obj)});return
            if path=="/api/cancel":
                with self.st.lock:
                    j=self.st.jobs.get(obj.get("id"))
                    if j and j["status"]=="running":j["cancel"]=True
                self.json({"ok":True});return
            if path=="/api/reset":self.st.new_project();self.json({"ok":True});return
            if path=="/api/wia":self.json({"pages":self.st.scan_wia()});return
            if path=="/api/close":
                if self.st.active and self.st.jobs[self.st.active]["status"]=="running":raise ValueError("Cancela primero la exportación.")
                self.json({"ok":True});threading.Thread(target=self.server.shutdown,daemon=True).start();return
            self.json({"error":"No encontrado"},404)
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception as e:self.json({"error":str(e)[:600]},400)
def main():
    p=argparse.ArgumentParser();p.add_argument("--no-browser",action="store_true");p.add_argument("--port",type=int,default=0);args=p.parse_args()
    state=State();server=Server(("127.0.0.1",args.port),state);url=f"http://127.0.0.1:{server.server_port}/"
    print("Nexus PDF & Scan Studio: "+url,flush=True)
    if not args.no_browser:webbrowser.open(url)
    try:server.serve_forever(poll_interval=.3)
    except KeyboardInterrupt:pass
    finally:server.server_close();state.tmp.cleanup()
if __name__=="__main__":main()
