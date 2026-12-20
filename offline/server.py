#!/usr/bin/env python3
"""CBT SMAICH Offline LAN Server. Python 3.10+, standard library only."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse
from pathlib import Path
import sqlite3, json, os, secrets, hashlib, hmac, time, mimetypes, argparse

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "cbt_offline.db"
WEB = ROOT / "web"
SESSIONS = {}
DB.parent.mkdir(exist_ok=True)

def connect():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

def hash_pw(pw, salt=None):
    salt = salt or os.urandom(16)
    key = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex()+":"+key.hex()

def verify_pw(pw, stored):
    try:
        salt, expected = stored.split(":")
        actual = hash_pw(pw, bytes.fromhex(salt)).split(":")[1]
        return hmac.compare_digest(actual, expected)
    except Exception: return False

def init_db():
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, class_name TEXT DEFAULT '', password_hash TEXT NOT NULL, active INTEGER DEFAULT 1, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY, subject TEXT NOT NULL, grade TEXT DEFAULT '', type TEXT NOT NULL DEFAULT 'PG', prompt TEXT NOT NULL, options TEXT NOT NULL DEFAULT '[]', answer TEXT NOT NULL DEFAULT '', points REAL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS exams(id INTEGER PRIMARY KEY, title TEXT NOT NULL, subject TEXT NOT NULL, grade TEXT DEFAULT '', duration INTEGER NOT NULL DEFAULT 60, question_ids TEXT NOT NULL DEFAULT '[]', active INTEGER DEFAULT 1, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, exam_id INTEGER NOT NULL, user_id INTEGER NOT NULL, answers TEXT NOT NULL DEFAULT '{}', score REAL, submitted INTEGER DEFAULT 0, started_at TEXT DEFAULT CURRENT_TIMESTAMP, submitted_at TEXT, UNIQUE(exam_id,user_id), FOREIGN KEY(exam_id) REFERENCES exams(id), FOREIGN KEY(user_id) REFERENCES users(id));
        """)
        if not c.execute("SELECT 1 FROM users WHERE username='admin'").fetchone():
            c.execute("INSERT INTO users(username,name,role,password_hash) VALUES(?,?,?,?)",("admin","Administrator CBT","admin",hash_pw("admin123")))
        c.commit()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def send_json(self, code, obj, headers=None):
        raw=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type","application/json; charset=utf-8"); self.send_header("Content-Length",str(len(raw))); self.send_header("Cache-Control","no-store")
        for key, value in (headers or {}).items(): self.send_header(key, value)
        self.end_headers(); self.wfile.write(raw)
    def body(self):
        n=int(self.headers.get("Content-Length",0))
        if n>2_000_000: raise ValueError("Payload terlalu besar")
        return json.loads(self.rfile.read(n) or b"{}")
    def user(self):
        sid=self.headers.get("Cookie","").replace("cbt_session=","").split(";")[0]
        return SESSIONS.get(sid)
    def require(self, admin=False):
        u=self.user()
        if not u: self.send_json(401,{"error":"Silakan login kembali."}); return None
        if admin and u["role"]!="admin": self.send_json(403,{"error":"Akses khusus admin."}); return None
        return u
    def do_GET(self):
        path=urlparse(self.path).path
        if path=="/api/me":
            u=self.user(); return self.send_json(200,{"user":u})
        if path=="/api/users":
            if not self.require(True): return
            with connect() as c: rows=c.execute("SELECT id,username,name,role,class_name,active FROM users ORDER BY name").fetchall()
            return self.send_json(200,[dict(x) for x in rows])
        if path=="/api/questions":
            if not self.require(True): return
            with connect() as c: rows=c.execute("SELECT * FROM questions ORDER BY id DESC").fetchall()
            return self.send_json(200,[dict(x,options=json.loads(x["options"])) for x in rows])
        if path=="/api/exams":
            u=self.require()
            if not u:return
            with connect() as c:
                rows=c.execute("SELECT id,title,subject,grade,duration,active FROM exams WHERE active=1 ORDER BY id DESC").fetchall()
                if u["role"]!="admin": rows=[r for r in rows if not r["grade"] or r["grade"]==u["class_name"]]
            return self.send_json(200,[dict(x) for x in rows])
        if path.startswith("/api/exams/") and path.endswith("/questions"):
            u=self.require()
            if not u:return
            eid=path.split("/")[3]
            with connect() as c:
                ex=c.execute("SELECT * FROM exams WHERE id=? AND active=1",(eid,)).fetchone()
                if not ex:return self.send_json(404,{"error":"Ujian tidak ditemukan."})
                ids=json.loads(ex["question_ids"])
                qs=[]
                for qid in ids:
                    q=c.execute("SELECT id,subject,grade,type,prompt,options,points FROM questions WHERE id=?",(qid,)).fetchone()
                    if q: qs.append(dict(q,options=json.loads(q["options"])))
                return self.send_json(200,{"exam":dict(ex),"questions":qs})
        if path=="/api/results":
            if not self.require(True): return
            with connect() as c:
                rows=c.execute("SELECT a.id,e.title,u.username,u.name,u.class_name,a.score,a.submitted,a.submitted_at FROM attempts a JOIN exams e ON e.id=a.exam_id JOIN users u ON u.id=a.user_id ORDER BY a.id DESC").fetchall()
            return self.send_json(200,[dict(x) for x in rows])
        file=WEB / ("index.html" if path=="/" else path.lstrip("/"))
        if not file.resolve().is_relative_to(WEB.resolve()) or not file.is_file():
            self.send_error(404); return
        data=file.read_bytes(); typ=mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self.send_response(200); self.send_header("Content-Type",typ); self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)

    def do_POST(self):
        path=urlparse(self.path).path
        try: data=self.body()
        except Exception as e:return self.send_json(400,{"error":str(e)})
        if path=="/api/login":
            username=str(data.get("username","")).strip().lower(); pw=str(data.get("password",""))
            with connect() as c: row=c.execute("SELECT * FROM users WHERE username=? AND active=1",(username,)).fetchone()
            if not row or not verify_pw(pw,row["password_hash"]): return self.send_json(401,{"error":"Username atau password salah."})
            u={"id":row["id"],"username":row["username"],"name":row["name"],"role":row["role"],"class_name":row["class_name"]}
            sid=secrets.token_urlsafe(32); SESSIONS[sid]=u
            return self.send_json(200,{"user":u},headers={"Set-Cookie":f"cbt_session={sid}; HttpOnly; SameSite=Strict; Path=/"})
        if path=="/api/logout":
            u=self.user()
            sid=self.headers.get("Cookie","").replace("cbt_session=","").split(";")[0]; SESSIONS.pop(sid,None)
            return self.send_json(200,{"ok":True},headers={"Set-Cookie":"cbt_session=; Max-Age=0; Path=/; HttpOnly"})
        u=self.require()
        if not u:return
        if path=="/api/users":
            if u["role"]!="admin":return self.send_json(403,{"error":"Khusus admin."})
            username=str(data.get("username","")).strip().lower(); name=str(data.get("name","")).strip(); pw=str(data.get("password",""))
            if not username or not name or len(pw)<6:return self.send_json(400,{"error":"Username, nama, dan password minimal 6 karakter wajib diisi."})
            try:
                with connect() as c:c.execute("INSERT INTO users(username,name,role,class_name,password_hash) VALUES(?,?,?,?,?)",(username,name,data.get("role","siswa"),data.get("class_name",""),hash_pw(pw)))
                return self.send_json(201,{"ok":True})
            except sqlite3.IntegrityError:return self.send_json(409,{"error":"Username sudah digunakan."})
        if path=="/api/questions":
            if u["role"]!="admin":return self.send_json(403,{"error":"Khusus admin."})
            with connect() as c:
                c.execute("INSERT INTO questions(subject,grade,type,prompt,options,answer,points) VALUES(?,?,?,?,?,?,?)",(data["subject"],data.get("grade",""),data.get("type","PG"),data["prompt"],json.dumps(data.get("options",[]),ensure_ascii=False),json.dumps(data.get("answer",""),ensure_ascii=False),float(data.get("points",1))))
            return self.send_json(201,{"ok":True})
        if path=="/api/exams":
            if u["role"]!="admin":return self.send_json(403,{"error":"Khusus admin."})
            ids=data.get("question_ids",[])
            if not ids:return self.send_json(400,{"error":"Pilih minimal satu soal."})
            with connect() as c:
                c.execute("INSERT INTO exams(title,subject,grade,duration,question_ids,active) VALUES(?,?,?,?,?,?)",(data["title"],data["subject"],data.get("grade",""),int(data.get("duration",60)),json.dumps(ids),int(bool(data.get("active",True)))))
            return self.send_json(201,{"ok":True})
        if path=="/api/attempts/save":
            eid=int(data["exam_id"])
            with connect() as c:
                c.execute("INSERT INTO attempts(exam_id,user_id,answers) VALUES(?,?,?) ON CONFLICT(exam_id,user_id) DO UPDATE SET answers=CASE WHEN submitted=0 THEN excluded.answers ELSE answers END",(eid,u["id"],json.dumps(data.get("answers",{}),ensure_ascii=False)))
            return self.send_json(200,{"ok":True})
        if path=="/api/attempts/submit":
            eid=int(data["exam_id"])
            with connect() as c:
                ex=c.execute("SELECT * FROM exams WHERE id=?",(eid,)).fetchone()
                if not ex:return self.send_json(404,{"error":"Ujian tidak ditemukan."})
                ids=json.loads(ex["question_ids"]); answers=data.get("answers",{}); score=0; total=0
                for qid in ids:
                    q=c.execute("SELECT answer,points FROM questions WHERE id=?",(qid,)).fetchone()
                    if q:
                        pts=float(q["points"]); total+=pts
                        correct=json.loads(q["answer"])
                        if answers.get(str(qid))==correct: score+=pts
                value=round(score/total*100,2) if total else 0
                c.execute("INSERT INTO attempts(exam_id,user_id,answers,score,submitted,submitted_at) VALUES(?,?,?,?,1,CURRENT_TIMESTAMP) ON CONFLICT(exam_id,user_id) DO UPDATE SET answers=excluded.answers,score=excluded.score,submitted=1,submitted_at=CURRENT_TIMESTAMP",(eid,u["id"],json.dumps(answers,ensure_ascii=False),value))
            return self.send_json(200,{"ok":True,"score":value})
        return self.send_json(404,{"error":"Endpoint tidak ditemukan."})

    def do_PUT(self):
        path=urlparse(self.path).path; u=self.require(True)
        if not u:return
        try:data=self.body()
        except Exception as e:return self.send_json(400,{"error":str(e)})
        if path.startswith("/api/users/"):
            uid=int(path.rsplit("/",1)[1])
            with connect() as c:
                row=c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
                if not row:return self.send_json(404,{"error":"Pengguna tidak ditemukan."})
                username=str(data.get("username",row["username"])).strip().lower()
                if username!=row["username"] and c.execute("SELECT 1 FROM users WHERE username=?",(username,)).fetchone():return self.send_json(409,{"error":"Username sudah dipakai."})
                c.execute("UPDATE users SET username=?,name=?,role=?,class_name=?,active=? WHERE id=?",(username,data.get("name",row["name"]),data.get("role",row["role"]),data.get("class_name",row["class_name"]),int(data.get("active",row["active"])),uid))
                if data.get("password"):c.execute("UPDATE users SET password_hash=? WHERE id=?",(hash_pw(data["password"]),uid))
            return self.send_json(200,{"ok":True})
        return self.send_json(404,{"error":"Endpoint tidak ditemukan."})

    def do_DELETE(self):
        path=urlparse(self.path).path; u=self.require(True)
        if not u:return
        if path.startswith("/api/questions/"):
            with connect() as c:c.execute("DELETE FROM questions WHERE id=?",(int(path.rsplit("/",1)[1]),))
            return self.send_json(200,{"ok":True})
        return self.send_json(404,{"error":"Endpoint tidak ditemukan."})

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--host",default="0.0.0.0")
    parser.add_argument("--port",type=int,default=8080)
    args=parser.parse_args(); init_db()
    print("CBT SMAICH OFFLINE aktif")
    print(f"Komputer server: http://localhost:{args.port}")
    print("Perangkat LAN: gunakan IP komputer server, mis. http://192.168.1.10:8080")
    ThreadingHTTPServer((args.host,args.port),Handler).serve_forever()
