import os,re,json,time,hmac,secrets,threading
from pathlib import Path
from flask import Flask,request,session,jsonify
from google import genai
from google.genai import types

TK=os.environ.get('ADMIN_USER','PX05')
MK=os.environ.get('ADMIN_PASSWORD','2805')
MODEL=os.environ.get('MODEL','gemini-3.8-flash')
GOC=Path(__file__).parent
KHO=Path(os.environ.get('DATA_DIR',GOC/'data'))/'tailieu.json'; KHO.parent.mkdir(parents=True,exist_ok=True)
QUYTAC=(GOC/'quytac.txt').read_text(encoding='utf-8')
app=Flask(__name__,static_folder='static')
app.config.update(SECRET_KEY=secrets.token_hex(32),MAX_CONTENT_LENGTH=1_000_000,
  SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Strict',
  SESSION_COOKIE_SECURE=os.environ.get('HTTPS')=='1',PERMANENT_SESSION_LIFETIME=3600)
if os.environ.get('TRUST_PROXY')=='1':
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app=ProxyFix(app.wsgi_app,x_for=1)
ai=genai.Client()  # đọc GEMINI_API_KEY
khoa=threading.Lock(); luot={}; sai=[]

def loi(msg,ma): return jsonify(loi=msg),ma
def qua_han(loai,toida,giay):
    k=(loai,request.remote_addr); now=time.time()
    with khoa:
        ds=[t for t in luot.get(k,[]) if now-t<giay]; ds.append(now); luot[k]=ds
    return len(ds)>toida
def doc(): return json.loads(KHO.read_text(encoding='utf-8')) if KHO.exists() else []
def ghi(ds):
    tam=KHO.with_suffix('.tmp'); tam.write_text(json.dumps(ds,ensure_ascii=False),encoding='utf-8'); tam.replace(KHO)

@app.get('/')
def trang(): return app.send_static_file('index.html')

@app.post('/api/login')
def login():
    if qua_han('login',5,900): return loi('Thử quá nhiều lần, chờ 15 phút.',429)
    j=request.get_json(silent=True) or {}
    now=time.time()
    with khoa: sai[:]=[t for t in sai if now-t<3600]
    if len(sai)>=20: return loi('Đăng nhập tạm khoá, thử lại sau.',429)
    dung_tk=hmac.compare_digest(str(j.get('u','')).encode(),TK.encode())
    dung_mk=hmac.compare_digest(str(j.get('mk','')).encode(),MK.encode())
    if not (dung_tk and dung_mk):
        sai.append(now); return loi('Sai tên đăng nhập hoặc mật khẩu.',401)
    session['admin']=True; session.permanent=True; return jsonify(ok=True)

@app.post('/api/logout')
def logout(): session.clear(); return jsonify(ok=True)

@app.get('/api/tailieu')
def xem():
    if not session.get('admin'): return loi('Cần đăng nhập.',401)
    return jsonify(doc())

@app.post('/api/tailieu')
def luu():
    if not session.get('admin'): return loi('Cần đăng nhập.',401)
    j=request.get_json(silent=True) or {}
    ten,nd=str(j.get('ten','')).strip(),str(j.get('nd','')).strip()
    if not ten or not nd: return loi('Thiếu tên hoặc nội dung.',400)
    with khoa:
        ds=doc(); ma=j.get('id') or secrets.token_hex(8)
        ds=[d for d in ds if d['id']!=ma]+[{'id':ma,'ten':ten,'nd':nd}]; ghi(ds)
    return jsonify(ok=True)

@app.delete('/api/tailieu/<ma>')
def xoa(ma):
    if not session.get('admin'): return loi('Cần đăng nhập.',401)
    with khoa: ghi([d for d in doc() if d['id']!=ma])
    return jsonify(ok=True)

def tim(q):
    tu=[w for w in re.split(r'\W+',q.lower()) if len(w)>1]
    cap=[a+' '+b for a,b in zip(tu,tu[1:])]; ds=[]
    for d in doc():
        for i in range(0,len(d['nd']),2500):
            s=d['nd'][i:i+3000]; l=(d['ten']+' '+s).lower()
            ds.append((sum(w in l for w in tu)+3*sum(c in l for c in cap),d['ten'],s))
    ds.sort(key=lambda x:-x[0])
    return '\n---\n'.join(f'[Văn bản: {t}]\n{s}' for _,t,s in ds[:8])

@app.post('/api/hoi')
def hoi():
    if qua_han('hoi',10,60): return loi('Bạn hỏi quá nhanh, vui lòng chờ một phút.',429)
    j=request.get_json(silent=True) or {}
    q=str(j.get('q','')).strip()[:1000]
    if not q: return loi('Chưa có câu hỏi.',400)
    if not doc(): return jsonify(tl='Kho chưa có tài liệu. Đề nghị quản trị viên cập nhật.')
    truoc=[h for h in (j.get('hist') or [])[-4:] if isinstance(h,dict)]
    lich='\n'.join(f"Hỏi: {str(h.get('q',''))[:500]}\nĐáp: {str(h.get('a',''))[:600]}" for h in truoc)
    cu=str(truoc[-1].get('q',''))[:500] if truoc else ''
    try:
        ds_mh=list(dict.fromkeys([MODEL.strip(),'gemini-3.8-flash','gemini-3.6-flash','gemini-3.5-flash-lite','gemini-3.1-flash-lite']))
        for n,mh in enumerate(ds_mh):
            try:
                r=ai.models.generate_content(model=mh,
                  contents=f'TRÍCH ĐOẠN:\n{tim(cu+" "+q)}\n\nHỘI THOẠI TRƯỚC:\n{lich}\n\nCÂU HỎI: {q}',
                  config=types.GenerateContentConfig(system_instruction=QUYTAC,max_output_tokens=4000))
                break
            except Exception as e:
                app.logger.warning('Mô hình %s lỗi: %s',mh,e)
                if n==len(ds_mh)-1 or getattr(e,'code',None) not in (404,429,500,503): raise
    except Exception as e:
        app.logger.exception('Lỗi API')
        ma=f"{getattr(e,'code','kết nối')} {getattr(e,'status','') or ''}".strip()
        return loi(f'Hệ thống đang bận, vui lòng thử lại. (mã lỗi: {ma})',502)
    return jsonify(tl=r.text or 'Chưa tạo được câu trả lời, vui lòng hỏi lại ngắn gọn hơn.')

if __name__=='__main__':
    from waitress import serve
    serve(app,host='0.0.0.0',port=int(os.environ.get('PORT','8000')))
