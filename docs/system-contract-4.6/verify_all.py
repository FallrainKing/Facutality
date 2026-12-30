"""Offline system checks. No login, network or third-party packages needed."""
import json
from pathlib import Path
import subprocess
import sys

root=Path(__file__).resolve().parent
def run(*args, code=0):
    p=subprocess.run([sys.executable, "-I","-B", *args],cwd=root,capture_output=True,text=True)
    if p.returncode!=code:
        raise SystemExit(str(args)+"\n"+p.stdout+p.stderr)
    return p.stdout

model=json.loads(run('model/verify.py'))
if model != json.loads((root/'model/result.json').read_text(encoding='utf-8')):
    raise SystemExit("结果与参考状态图不一致")
print("通过 · 流程状态", model["result"]["states"],"转换",model["result"]["transitions"],
      "反例",len(model["negative_controls"]))
run("-m","unittest","discover","-s","conformance")
print("通过 · 工具调用和权限谓词检查")
for name,code in [("valid",0), ("invalid",1)]:
    run("bindings/check.py","bindings/examples/"+name+".json","--inputs","bindings/examples/inputs.json",code=code)
print("通过 · 可定位字段正例与反例")
