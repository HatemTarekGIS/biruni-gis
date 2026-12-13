"""Phone page module: barcode and room code scanner."""

CSS = ""

HTML = ""

JS = r"""async function openScan(){$('lPick').textContent=T.pickRoom;$('roomFind').placeholder=T.findRoom;$('roomFind').value='';
 roomList();$('scanSheet').classList.remove('hide');const can='BarcodeDetector' in window&&navigator.mediaDevices;
 $('scanBox').classList.toggle('hide',!can);if(!can){toast(T.noCamera);return}
 try{const det=new BarcodeDetector({formats:['qr_code']});
  scanStream=await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'}});
  const v=$('scanVideo');v.srcObject=scanStream;await v.play();
  scanTimer=setInterval(async()=>{try{const c=await det.detect(v);if(c.length&&roomFromText(c[0].rawValue))closeScan()}
   catch(e){}},350)}catch(e){$('scanBox').classList.add('hide');toast(T.noCamera)}}
function closeScan(){clearInterval(scanTimer);scanTimer=null;if(scanStream){scanStream.getTracks().forEach(t=>t.stop());
 scanStream=null}$('scanSheet').classList.add('hide')}"""


def texts(tr):
    return {}
