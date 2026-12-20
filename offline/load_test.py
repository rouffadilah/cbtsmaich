#!/usr/bin/env python3
"""Concurrent smoke/load test for CBT SMAICH Offline LAN.
CSV columns: username,password. Use disposable test accounts, never production passwords.
"""
import argparse, csv, json, statistics, threading, time, urllib.request, urllib.error, http.cookiejar
from concurrent.futures import ThreadPoolExecutor, as_completed

def percentile(values, p):
    if not values: return 0
    values=sorted(values); return values[min(len(values)-1, int((len(values)-1)*p))]

def run_user(base, username, password):
    jar=http.cookiejar.CookieJar()
    opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    results=[]
    def request(path, payload=None):
        data=json.dumps(payload).encode() if payload is not None else None
        req=urllib.request.Request(base+path,data=data,headers={"Content-Type":"application/json"})
        started=time.perf_counter()
        try:
            with opener.open(req,timeout=45) as res:
                body=res.read()
                return res.status, time.perf_counter()-started, body
        except urllib.error.HTTPError as e:
            return e.code,time.perf_counter()-started,e.read()
    status,elapsed,body=request("/api/login",{"username":username,"password":password})
    results.append(("login",status,elapsed))
    if status==200:
        for path in ("/api/me","/api/exams"):
            st,dt,_=request(path); results.append((path,st,dt))
        request("/api/logout",{})
    return results

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--base-url",default="http://127.0.0.1:8080")
    ap.add_argument("--users-csv",required=True,help="CSV dengan kolom username,password")
    ap.add_argument("--concurrency",type=int,default=220)
    args=ap.parse_args()
    with open(args.users_csv,newline="",encoding="utf-8-sig") as f:
        users=list(csv.DictReader(f))
    if not users or not {"username","password"}.issubset(users[0]):
        raise SystemExit("CSV harus berisi kolom username,password dan minimal satu akun.")
    if len(users)<args.concurrency:
        print(f"PERINGATAN: hanya {len(users)} akun; concurrency efektif maksimal {len(users)}.")
    print(f"Target: {args.base_url} | akun: {len(users)} | worker: {args.concurrency}")
    started=time.perf_counter(); all_results=[]
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures=[pool.submit(run_user,args.base_url,u["username"],u["password"]) for u in users]
        for future in as_completed(futures):
            try: all_results.extend(future.result())
            except Exception as e: all_results.append(("client-error",0,0))
    total=time.perf_counter()-started
    print("\nHASIL UJI BEBAN")
    print(f"Durasi total: {total:.2f} detik | request: {len(all_results)} | throughput: {len(all_results)/total:.2f} req/detik")
    for label in sorted(set(x[0] for x in all_results)):
        group=[x for x in all_results if x[0]==label]
        ok=[x[2] for x in group if x[1]==200]
        errors=len(group)-len(ok)
        print(f"{label:12} sukses={len(ok):4} gagal={errors:4} p50={percentile(ok,.50):.3f}s p95={percentile(ok,.95):.3f}s max={max(ok,default=0):.3f}s")
    failed=sum(1 for x in all_results if x[1]!=200)
    print("\nStatus:", "LULUS SMOKE TEST" if failed==0 else f"PERLU INVESTIGASI ({failed} respons gagal)")
    print("Ini pengujian aplikasi dari mesin penguji; untuk kapasitas LAN nyata, jalankan dari beberapa client melalui switch/AP.")
if __name__=="__main__": main()
