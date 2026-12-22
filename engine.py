"""Nexus Scan Pro: local document engine. Original implementation."""
from __future__ import annotations
import io, math, os, re, subprocess, sys, tempfile, threading, uuid, zipfile
from contextlib import ExitStack
from pathlib import Path
from xml.sax.saxutils import escape
from PIL import Image, ImageOps, ImageFilter, ImageEnhance, ImageDraw
from pypdf import PdfReader, PdfWriter
import pypdfium2 as pdfium

ROOT=Path(__file__).resolve().parent
OCR_ROOT=Path(os.environ.get("NEXUS_OCR_DIR",ROOT/"ocr" if (ROOT/"ocr").exists() else ROOT/"portable"/"ocr"))
OCR_EXE=os.environ.get("NEXUS_TESSERACT",str(OCR_ROOT/"tesseract.exe") if os.name=="nt" else "tesseract")
TESSDATA=OCR_ROOT/"tessdata"
PDF_LOCK=threading.RLock()
MAX_PIXELS=32_000_000
Image.MAX_IMAGE_PIXELS=MAX_PIXELS
PROFILES={"light":(150,72),"standard":(200,86),"quality":(300,94)}
FILTERS={"original","color","gray","bw","clean"}
LANGUAGES={"spa","eng","spa+eng","eng+spa"}
MAX_PAGES=2000
def uid():return uuid.uuid4().hex
def clean_name(name):return re.sub(r'[\x00-\x1f<>:"/\\|?*]+','_',str(name))[:150] or "documento"
def run_ocr(args,timeout=180):
    env=os.environ.copy();env["OMP_THREAD_LIMIT"]="2";env["TESSDATA_PREFIX"]=str(TESSDATA)
    flags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0
    result=subprocess.run([str(OCR_EXE),*map(str,args)],capture_output=True,env=env,timeout=timeout,creationflags=flags)
    if result.returncode:raise RuntimeError("OCR: "+result.stderr.decode("utf-8","replace")[-400:])
    return result.stdout
def check_ocr():
    try:
        result=run_ocr(["--list-langs"],20).decode("utf-8","replace")
        return all(x in result.splitlines() for x in ("spa","eng"))
    except Exception:return False
def infer_kind(path):
    with open(path,"rb") as f:head=f.read(8)
    if head.startswith(b"%PDF"):return "pdf"
    try:
        with Image.open(path) as im:im.verify()
        return "image"
    except Exception as e:raise ValueError("Archivo no compatible o dañado. Usa PDF, JPG, PNG, TIFF, BMP o WebP.") from e
def default_page(source,index,name,kind):
    return {"id":uid(),"source":source,"index":index,"name":name,"kind":kind,"rotation":0,"filter":"original","crop":None,"deskew":0}
def inspect_source(path,source,name):
    kind=infer_kind(path)
    if kind=="pdf":
        with PDF_LOCK:
            doc=pdfium.PdfDocument(str(path))
            try:n=len(doc)
            finally:doc.close()
    else:
        with Image.open(path) as im:n=getattr(im,"n_frames",1)
    if n<1 or n>MAX_PAGES:raise ValueError("El archivo debe contener entre 1 y 2.000 páginas.")
    return [default_page(source,i,clean_name(name),kind) for i in range(n)]
def _number(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
def crop_valid(points):
    if points is None:return None
    if not isinstance(points,list) or len(points)!=4 or any(not isinstance(p,list) or len(p)!=2 or any(not _number(v) or not 0<=v<=1 for v in p) for p in points):
        raise ValueError("Coordenadas de recorte inválidas.")
    crosses=[]
    for i in range(4):
        a,b,c=points[i],points[(i+1)%4],points[(i+2)%4]
        crosses.append((b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0]))
    if min(crosses)<=0.0001:raise ValueError("El recorte debe formar un cuadrilátero convexo, sin cruces.")
    return points
def validate_page(p,sources):
    if not isinstance(p,dict) or p.get("source") not in sources:raise ValueError("Página desconocida.")
    src=sources[p["source"]]
    if not isinstance(p.get("index"),int) or not 0<=p["index"]<src["count"]:raise ValueError("Índice inválido.")
    if p.get("rotation",0) not in (0,90,180,270) or p.get("filter","original") not in FILTERS:raise ValueError("Edición inválida.")
    deskew=p.get("deskew",0)
    if not _number(deskew) or abs(deskew)>15:raise ValueError("Inclinación fuera de rango.")
    crop_valid(p.get("crop"))
    return p
def solve(a,b):
    n=len(b)
    mat=[list(map(float,row))+[float(rhs)] for row,rhs in zip(a,b)]
    for i in range(n):
        pivot=max(range(i,n), key=lambda j:abs(mat[j][i]))
        if abs(mat[pivot][i])<1e-10:raise ValueError("Recorte degenerado.")
        mat[i],mat[pivot]=mat[pivot],mat[i]
        v=mat[i][i];mat[i]=[x/v for x in mat[i]]
        for j in range(n):
            if j!=i:
                q=mat[j][i];mat[j]=[x-q*y for x,y in zip(mat[j],mat[i])]
    return [row[-1] for row in mat]
def perspective(im,points):
    pts=crop_valid(points);w,h=im.size
    src=[(p[0]*(w-1),p[1]*(h-1)) for p in pts]
    dist=lambda a,b:math.hypot(a[0]-b[0],a[1]-b[1])
    outw=max(16,round(max(dist(src[0],src[1]),dist(src[3],src[2]))))
    outh=max(16,round(max(dist(src[1],src[2]),dist(src[0],src[3]))))
    dst=[(0,0),(outw-1,0),(outw-1,outh-1),(0,outh-1)]
    a=[];b=[]
    for (x,y),(u,v) in zip(dst,src):
        a.extend([[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]]);b.extend([u,v])
    return im.transform((outw,outh),Image.Transform.PERSPECTIVE,solve(a,b),Image.Resampling.BICUBIC,fillcolor="white")
def base_image(path,index,kind,dpi=200,preview=False):
    if kind=="pdf":
        with PDF_LOCK:
            doc=pdfium.PdfDocument(str(path))
            try:
                page=doc[index]
                try:
                    w,h=page.get_size()
                    scale=min(dpi/72,math.sqrt(MAX_PIXELS/(w*h)),(1100/max(w,h)) if preview else 10)
                    bmp=page.render(scale=scale)
                    try:im=bmp.to_pil().copy()
                    finally:bmp.close()
                finally:page.close()
            finally:doc.close()
    else:
        with Image.open(path) as raw:
            raw.seek(index);im=ImageOps.exif_transpose(raw).copy()
        if preview:im.thumbnail((1100,1100),Image.Resampling.LANCZOS)
        else:
            limit=min(3508 if dpi>=300 else 2500 if dpi>=200 else 1900, int(math.sqrt(MAX_PIXELS)))
            im.thumbnail((limit,limit),Image.Resampling.LANCZOS)
    if im.mode in ("RGBA","LA") or "transparency" in im.info:
        rgba=im.convert("RGBA");bg=Image.new("RGB",rgba.size,"white");bg.paste(rgba,mask=rgba.getchannel("A"));im=bg
    return im.convert("RGB")
def processed(src,p,dpi=200,preview=False,raw=False):
    im=base_image(src["path"],p["index"],src["kind"],dpi,preview)
    if p.get("rotation"):im=im.rotate(-p["rotation"],expand=True,fillcolor="white")
    if raw:return im
    if p.get("crop"):im=perspective(im,p["crop"])
    if p.get("deskew"):im=im.rotate(p["deskew"],resample=Image.Resampling.BICUBIC,expand=True,fillcolor="white")
    mode=p.get("filter","original")
    if mode=="color":im=ImageEnhance.Sharpness(ImageOps.autocontrast(im,cutoff=1)).enhance(1.4)
    if mode=="gray":im=ImageOps.grayscale(im)
    if mode=="clean":im=ImageOps.autocontrast(ImageOps.grayscale(im),cutoff=1).filter(ImageFilter.SHARPEN)
    if mode=="bw":im=ImageOps.autocontrast(ImageOps.grayscale(im)).point(lambda p: 255 if p>165 else 0,"1").convert("L")
    return im
def autocrop(im):
    # Estimate bright paper bounds against a darker background; manual four-corner correction remains available.
    g=ImageOps.grayscale(im);g.thumbnail((320,320));w,h=g.size
    corners=[g.getpixel((x,y)) for x,y in [(0,0),(w-1,0),(w-1,h-1),(0,h-1)]]
    if sum(corners)/4>190:return [[.01,.01],[.99,.01],[.99,.99],[.01,.99]]
    mask=g.point(lambda x:255 if x>max(140,sum(corners)/4+35) else 0)
    box=mask.getbbox()
    if not box:return [[0,0],[1,0],[1,1],[0,1]]
    x1,y1,x2,y2=box
    if (x2-x1)*(y2-y1)<.35*w*h:return [[0,0],[1,0],[1,1],[0,1]]
    return [[x1/w,y1/h],[x2/w,y1/h],[x2/w,y2/h],[x1/w,y2/h]]
def jpeg(im,quality=86):
    b=io.BytesIO();im.convert("RGB").save(b,"JPEG",quality=quality,optimize=True);return b.getvalue()
def unchanged(p):return not (p.get("rotation") or p.get("crop") or p.get("deskew") or p.get("filter","original")!="original")
def extract_native(path,index):
    reader=PdfReader(path)
    page=reader.pages[index]
    return page.extract_text() or ""
def docx_write(path,pages):
    # Word-compatible plain-text DOCX, one page-break per source page.
    ct='<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
    rel='<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    b=['<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>']
    for i,t in enumerate(pages):
        if i:b.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        for line in t.splitlines():
            line=re.sub(r'[\x00-\x08\x0B\x0C\x0E-\x1f]','',line)
            b.append('<w:p><w:r><w:t xml:space="preserve">'+escape(line)+'</w:t></w:r></w:p>')
    b.append('<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr></w:body></w:document>')
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",ct);z.writestr("_rels/.rels",rel);z.writestr("word/document.xml","".join(b))
def export_document(sources,pages,out,opts,progress=lambda *args:None,cancel=lambda:False):
    """Serial, bounded image processing. Never modifies sources."""
    if not pages or len(pages)>MAX_PAGES:raise ValueError("Selecciona entre 1 y 2.000 páginas.")
    for p in pages:validate_page(p,sources)
    mode=opts.get("mode","searchable");profile=opts.get("profile","standard");lang=opts.get("lang","spa+eng")
    if mode not in {"searchable","pdf","compressed","text","docx","images"} or profile not in PROFILES or lang not in LANGUAGES:raise ValueError("Configuración inválida.")
    psm=opts.get("psm",3)
    if psm not in (3,4,6,11):raise ValueError("Modo OCR inválido.")
    force=bool(opts.get("force",False));dpi,quality=PROFILES[profile];texts=[];writer=PdfWriter() if mode in ("searchable","pdf","compressed") else None
    readers={};pagefiles=[];output_zip=None
    out=Path(out)
    try:
        if mode=="images":output_zip=zipfile.ZipFile(out,"w",zipfile.ZIP_STORED)
        with tempfile.TemporaryDirectory(prefix="nexus-export-") as td, ExitStack() as streams:
            tmp=Path(td)
            for i,p in enumerate(pages):
                if cancel():raise InterruptedError("Exportación cancelada.")
                progress(i,len(pages),"Procesando página "+str(i+1))
                src=sources[p["source"]];native=""
                if src["kind"]=="pdf" and unchanged(p) and not force and mode!="images":
                    if p["source"] not in readers:readers[p["source"]]=PdfReader(streams.enter_context(open(src["path"],"rb")))
                    reader=readers[p["source"]];original=reader.pages[p["index"]]
                    if mode in ("pdf","compressed"):
                        writer.add_page(original);continue
                    try:native=original.extract_text() or ""
                    except Exception:native=""
                    if len(re.sub(r"\s","",native))>=25:
                        if mode=="searchable":writer.add_page(original)
                        else:texts.append(native)
                        continue
                im=processed(src,p,dpi)
                pic=tmp/f"page-{i+1:05}.jpg"
                try:
                    if im.mode=="RGB":im.save(pic,"JPEG",quality=quality,optimize=True,dpi=(dpi,dpi))
                    else:
                        with im.convert("RGB") as converted:converted.save(pic,"JPEG",quality=quality,optimize=True,dpi=(dpi,dpi))
                finally:im.close()
                if mode=="images":
                    output_zip.write(pic,f"pagina-{i+1:04}.jpg");pic.unlink();continue
                base=tmp/f"out-{i+1:05}"
                if mode in ("pdf","compressed"):
                    with Image.open(pic) as image:image.convert("RGB").save(base.with_suffix(".pdf"),"PDF",resolution=dpi)
                    pagefiles.append(PdfReader(base.with_suffix(".pdf")));writer.add_page(pagefiles[-1].pages[0])
                else:
                    args=[pic,base,"--tessdata-dir",TESSDATA,"-l",lang,"--psm",str(psm),"--dpi",str(dpi),"-c","tessedit_create_txt=1"]
                    if mode=="searchable":args+=["-c","tessedit_create_pdf=1"]
                    run_ocr(args)
                    txt=base.with_suffix(".txt").read_text("utf-8",errors="replace")
                    if mode=="searchable":
                        pagefiles.append(PdfReader(base.with_suffix(".pdf")));writer.add_page(pagefiles[-1].pages[0])
                    else:texts.append(txt)
                pic.unlink(missing_ok=True)
            if cancel():raise InterruptedError("Exportación cancelada.")
            progress(len(pages),len(pages),"Guardando archivo")
            if writer:
                if mode=="compressed":
                    for page in writer.pages:page.compress_content_streams()
                writer.add_metadata({"/Producer":"Nexus Scan Pro / pypdf / Tesseract","/Title":opts.get("title","Nexus Scan")[:200]})
                with open(out,"wb") as file:writer.write(file)
            elif mode=="text":out.write_text("\n\n".join(f"--- Página {i+1} ---\n{t}" for i,t in enumerate(texts)),encoding="utf-8")
            elif mode=="docx":docx_write(out,texts)
        if output_zip:output_zip.close()
        return out
    except BaseException:
        if output_zip:output_zip.close()
        out.unlink(missing_ok=True);raise
