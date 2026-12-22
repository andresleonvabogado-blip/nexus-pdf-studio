import os,sys,tempfile,unittest,zipfile,subprocess,urllib.request,json,re,time
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from pypdf import PdfReader
from reportlab.pdfgen import canvas
sys.path.insert(0,str(Path(__file__).resolve().parent))
import engine as E
class ScanTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name)
  cls.pic=cls.root/"documento.png"
  im=Image.new("RGB",(1200,1600),"white")
  draw=ImageDraw.Draw(im);font=ImageFont.truetype("DejaVuSans.ttf",42)
  for i,line in enumerate(["DOCUMENTO DE PRUEBA","Derecho laboral colombiano","La obligación contractual es válida.","Identificación: artículo 123.","The document is ready."]):
   draw.text((90,120+85*i),line,font=font,fill="black")
  im.save(cls.pic,dpi=(200,200))
  cls.pdf=cls.root/"digital.pdf";c=canvas.Canvas(str(cls.pdf));c.drawString(70,700,"Documento digital de prueba con texto nativo conservado.");c.showPage();c.save()
  cls.tiff=cls.root/"multi.tiff";im.save(cls.tiff,save_all=True,append_images=[im.copy()])
  cls.sources={};cls.pages={}
  for id,path in [("img",cls.pic),("pdf",cls.pdf),("tif",cls.tiff)]:
   p=E.inspect_source(path,id,path.name);cls.pages[id]=p;cls.sources[id]={"path":path,"kind":p[0]["kind"],"count":len(p)}
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def export(self,mode,pages=None,**opts):
  out=self.root/("test-"+mode+{"pdf":".pdf","searchable":".pdf","text":".txt","docx":".docx","images":".zip"}[mode])
  return E.export_document(self.sources,pages or self.pages["img"],out,{"mode":mode,"psm":6,**opts})
 def test_ocr_languages(self):self.assertTrue(E.check_ocr())
 def test_searchable_pdf(self):
  out=self.export("searchable");r=PdfReader(out);s=r.pages[0].extract_text();print("OCR:",s);self.assertIn("Derecho laboral colombiano",s);self.assertIn("Identificación",s)
 def test_text(self):self.assertIn("Derecho laboral colombiano",self.export("text").read_text())
 def test_docx(self):
  with zipfile.ZipFile(self.export("docx")) as z:self.assertIn("Derecho laboral colombiano",z.read("word/document.xml").decode())
 def test_pdf(self):self.assertEqual(len(PdfReader(self.export("pdf")).pages),1)
 def test_zip(self):
  with zipfile.ZipFile(self.export("images",self.pages["tif"])) as z:self.assertEqual(len(z.namelist()),2)
 def test_native(self):
  self.assertIn("texto nativo conservado",PdfReader(self.export("searchable",self.pages["pdf"])).pages[0].extract_text())
 def test_reorder(self):
  out=self.export("searchable",self.pages["pdf"]+self.pages["img"]+self.pages["pdf"])
  r=PdfReader(out);self.assertEqual(len(r.pages),3);self.assertIn("nativo",r.pages[0].extract_text());self.assertIn("laboral",r.pages[1].extract_text())
 def test_crop_filters(self):
  for f in E.FILTERS:
   p={**self.pages["img"][0],"crop":[[.05,.05],[.95,.04],[.98,.95],[.06,.96]],"rotation":90,"deskew":1,"filter":f}
   im=E.processed(self.sources["img"],p,preview=True);self.assertGreater(im.width,300);im.close()
 def test_invalid_crop(self):
  with self.assertRaises(ValueError):E.crop_valid([[0,0],[1,1],[1,0],[0,1]])
 def test_cancel(self):
  out=self.root/"cancel.pdf"
  with self.assertRaises(InterruptedError):E.export_document(self.sources,self.pages["img"],out,{"mode":"pdf"},cancel=lambda:True)
  self.assertFalse(out.exists())
 def test_invalid_file(self):
  p=self.root/"invalid.pdf";p.write_text("invalid")
  with self.assertRaises(ValueError):E.inspect_source(p,"x",p.name)
 def test_native_pdf_render(self):
  im=E.processed(self.sources["pdf"],self.pages["pdf"][0],preview=True);self.assertGreater(im.width,100);im.close()
if __name__=="__main__":unittest.main(verbosity=2)
