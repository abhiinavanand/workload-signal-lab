import datetime, json, subprocess, time, urllib.request
from pathlib import Path
out=Path('test-results/healthy-traffic.jsonl')
def stamp(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
with out.open('w') as f:
 def log(d):
  f.write(json.dumps({'timestamp':stamp(),**d})+'\n'); f.flush()
 log({'event':'start','rate_limit':'at most one request per second','max_seconds':360})
 start=time.monotonic(); next_check=0; count=0
 while time.monotonic()-start < 360:
  elapsed=time.monotonic()-start
  if elapsed >= next_check:
   try:
    raw=subprocess.check_output(['docker','exec','tracemesh-db-1','sh','-c','cat /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io'],timeout=8,text=True)
    lines=raw.splitlines()
    values=[float(line.split('avg10=')[1].split()[0]) for line in lines]
    log({'event':'pressure','cpu_some':values[0],'cpu_full':values[1],'memory_some':values[2],'memory_full':values[3],'io_some':values[4],'io_full':values[5]})
    if values[0]>75 or values[1]>20 or values[3]>5 or values[5]>10:
     log({'event':'stop','reason':'pressure threshold','requests':count}); break
   except Exception as e:
    log({'event':'stop','reason':'pressure check failed','error':str(e),'requests':count}); break
   next_check=elapsed+15
  try:
   with urllib.request.urlopen('http://127.0.0.1:18080/',timeout=5) as response:
    response.read()
    if response.status != 200: raise ValueError(response.status)
   count+=1
  except Exception as e:
   log({'event':'stop','reason':'request failed','error':str(e),'requests':count}); break
  time.sleep(1)
 else:
  log({'event':'complete','requests':count})
