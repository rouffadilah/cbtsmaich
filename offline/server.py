#!/usr/bin/env python3
"""CBT SMAICH Offline LAN Server. Python 3.10+, standard library only."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from urllib.parse import urlparse
from pathlib import Path
import sqlite3, json, os, secrets, hashlib, hmac, time, mimetypes, argparse, threading, collections

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "cbt_offline.db"
WEB = ROOT / "web"
SESSIONS = {}
SESSION_TTL = 8 * 60 * 60
LOGIN_FAILURES = collections.defaultdict(collections.deque)
LOGIN_LOCK = threading.Lock()
DB.parent.mkdir(exist_ok=True)

def connect():
    c = sqlite3.connect(DB, timeout=30, check_same_thread=True)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=30000")
    c.execute("PRAGMA synchronous=NORMAL")
    c.execute("PRAGMA cache_size=-20000")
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
        CREATE TABLE IF NOT EXISTS security_events(id INTEGER PRIMARY KEY, exam_id INTEGER NOT NULL, user_id INTEGER NOT NULL, event_type TEXT NOT NULL, details TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(exam_id) REFERENCES exams(id), FOREIGN KEY(user_id) REFERENCES users(id));
        """)
        c.executescript("""
        CREATE INDEX IF NOT EXISTS idx_exams_active_grade ON exams(active, grade);
        CREATE INDEX IF NOT EXISTS idx_attempts_exam_submitted ON attempts(exam_id, submitted);
        CREATE INDEX IF NOT EXISTS idx_attempts_user ON attempts(user_id);
        CREATE INDEX IF NOT EXISTS idx_questions_subject_grade ON questions(subject, grade);
        CREATE INDEX IF NOT EXISTS idx_security_events_exam_user ON security_events(exam_id,user_id,created_at);
        """)
        if not c.execute("SELECT 1 FROM users WHERE username='admin'").fetchone():
            c.execute("INSERT INTO users(username,name,role,password_hash) VALUES(?,?,?,?)",("admin","Administrator CBT","admin",hash_pw("admin123")))
        c.commit()
    with connect() as c: c.execute("PRAGMA journal_mode=WAL")

def login_blocked(key, limit, window):
    now=time.time()
    with LOGIN_LOCK:
        q=LOGIN_FAILURES[key]
        while q and now-q[0]>window: q.popleft()
        return len(q)>=limit

def record_login_failure(key, limit, window):
    now=time.time()
    with LOGIN_LOCK:
        q=LOGIN_FAILURES[key]
        while q and now-q[0]>window: q.popleft()
        q.append(now)

class BoundedThreadingHTTPServer(ThreadingMixIn, ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    request_queue_size=512
    def __init__(self, address, handler, max_workers=256):
        self._slots=threading.BoundedSemaphore(max_workers)
        super().__init__(address,handler)
    def process_request(self, request, client_address):
        self._slots.acquire()
        try: super().process_request(request,client_address)
        except Exception:
            self._slots.release(); raise
    def process_request_thread(self, request, client_address):
        try: super().process_request_thread(request,client_address)
        finally: self._slots.release()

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
        session=SESSIONS.get(sid)
        if session and session.get("_expires",0)>time.time():
            session["_expires"]=time.time()+SESSION_TTL
            return {k:v for k,v in session.items() if not k.startswith("_")}
        if session: SESSIONS.pop(sid,None)
        return None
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
        if path=="/api/monitor":
            if not self.require(True): return
            with connect() as c:
                rows=c.execute("""
                    SELECT a.id,a.exam_id,a.user_id,a.started_at,a.submitted,a.submitted_at,
                           e.title AS exam_title,e.grade AS exam_grade,
                           u.username,u.name,u.class_name,
                           (SELECT COUNT(*) FROM security_events se WHERE se.exam_id=a.exam_id AND se.user_id=a.user_id) AS security_count,
                           (SELECT MAX(se.created_at) FROM security_events se WHERE se.exam_id=a.exam_id AND se.user_id=a.user_id) AS last_security_event
                    FROM attempts a
                    JOIN exams e ON e.id=a.exam_id
                    JOIN users u ON u.id=a.user_id
                    WHERE a.submitted=0 AND e.active=1
                    ORDER BY a.started_at DESC
                """).fetchall()
                summary=c.execute("""
                    SELECT COUNT(*) AS total,
                           SUM(CASE WHEN submitted=1 THEN 1 ELSE 0 END) AS submitted
                    FROM attempts
                """).fetchone()
            return self.send_json(200,{"active": [dict(x) for x in rows],
                                       "active_count": len(rows),
                                       "total_attempts": summary["total"] or 0,
                                       "submitted_count": summary["submitted"] or 0})
        if path=="/api/security-events":
            if not self.require(True): return
            with connect() as c:
                rows=c.execute("SELECT s.id,e.title,u.username,u.name,u.class_name,s.event_type,s.details,s.created_at FROM security_events s JOIN exams e ON e.id=s.exam_id JOIN users u ON u.id=s.user_id ORDER BY s.id DESC LIMIT 1000").fetchall()
            return self.send_json(200,[dict(x) for x in rows])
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
            client_ip=self.client_address[0]
            if login_blocked("ip:"+client_ip,300,300) or login_blocked("user:"+username,8,300): return self.send_json(429,{"error":"Terlalu banyak percobaan login. Coba lagi beberapa menit."})
            with connect() as c: row=c.execute("SELECT * FROM users WHERE username=? AND active=1",(username,)).fetchone()
            if not row or not verify_pw(pw,row["password_hash"]):
                record_login_failure("ip:"+client_ip,300,300); record_login_failure("user:"+username,8,300)
                return self.send_json(401,{"error":"Username atau password salah."})
            with LOGIN_LOCK: LOGIN_FAILURES.pop("user:"+username,None)
            u={"id":row["id"],"username":row["username"],"name":row["name"],"role":row["role"],"class_name":row["class_name"]}
            sid=secrets.token_urlsafe(32); SESSIONS[sid]={**u,"_expires":time.time()+SESSION_TTL}
            return self.send_json(200,{"user":u},headers={"Set-Cookie":f"cbt_session={sid}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_TTL}"})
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
        if path=="/api/attempts/start":
            if u["role"]!="siswa": return self.send_json(403,{"error":"Hanya akun siswa yang dapat memulai ujian."})
            try: eid=int(data["exam_id"])
            except Exception: return self.send_json(400,{"error":"ID ujian tidak valid."})
            with connect() as c:
                ex=c.execute("SELECT id,grade FROM exams WHERE id=? AND active=1",(eid,)).fetchone()
                if not ex:return self.send_json(404,{"error":"Ujian tidak tersedia."})
                if ex["grade"] and ex["grade"]!=u["class_name"]:
                    return self.send_json(403,{"error":"Ujian ini bukan untuk kelas Anda."})
                c.execute("INSERT OR IGNORE INTO attempts(exam_id,user_id,answers) VALUES(?,?, '{}')",(eid,u["id"]))
                row=c.execute("SELECT id,submitted FROM attempts WHERE exam_id=? AND user_id=?",(eid,u["id"])).fetchone()
            if row["submitted"]:return self.send_json(409,{"error":"Ujian ini sudah dikumpulkan."})
            return self.send_json(200,{"ok":True,"attempt_id":row["id"]})
        if path=="/api/security-events":
            if u["role"]!="siswa": return self.send_json(403,{"error":"Pencatatan pelanggaran hanya untuk sesi siswa."})
            try: eid=int(data["exam_id"])
            except Exception: return self.send_json(400,{"error":"ID ujian tidak valid."})
            event_type=str(data.get("event_type","")).strip()[:40]
            if event_type not in ("tab_hidden","window_blur","fullscreen_exit"): return self.send_json(400,{"error":"Jenis kejadian tidak valid."})
            details=str(data.get("details",""))[:250]
            with connect() as c:
                valid=c.execute("SELECT grade FROM exams WHERE id=? AND active=1",(eid,)).fetchone()
                if not valid:return self.send_json(404,{"error":"Ujian tidak ditemukan."})
                if valid["grade"] and valid["grade"]!=u["class_name"]:
                    return self.send_json(403,{"error":"Ujian bukan untuk kelas Anda."})
                attempt=c.execute("SELECT submitted FROM attempts WHERE exam_id=? AND user_id=?",(eid,u["id"])).fetchone()
                if not attempt:return self.send_json(403,{"error":"Sesi ujian belum dimulai."})
                if attempt["submitted"]:return self.send_json(409,{"error":"Ujian sudah dikumpulkan."})
                c.execute("INSERT INTO security_events(exam_id,user_id,event_type,details) VALUES(?,?,?,?)",(eid,u["id"],event_type,details))
            return self.send_json(201,{"ok":True})
        if path in ("/api/attempts/save","/api/attempts/submit") and u["role"]!="siswa":
            return self.send_json(403,{"error":"Akun guru/admin tidak dapat membuat hasil ujian siswa. Gunakan Preview Ujian."})
        if path in ("/api/attempts/save","/api/attempts/submit") and u["role"]!="siswa":
            return self.send_json(403,{"error":"Hanya akun siswa yang dapat menyimpan atau mengumpulkan ujian."})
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
    parser.add_argument("--workers",type=int,default=256)
    args=parser.parse_args(); init_db()
    print("CBT SMAICH OFFLINE aktif")
    print(f"Komputer server: http://localhost:{args.port}")
    print("Perangkat LAN: gunakan IP komputer server, mis. http://192.168.1.10:8080")
    print(f"Kapasitas thread maksimum: {args.workers}")
    BoundedThreadingHTTPServer((args.host,args.port),Handler,max_workers=args.workers).serve_forever()
