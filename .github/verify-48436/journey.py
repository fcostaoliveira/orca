"""Public CLI and real Vibe app-server, with deterministic inference from a loopback endpoint."""
import http.server, json, os, platform, re, secrets, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

repo = Path(os.environ.get("TEST_ORCA_BUILD", os.getcwd())).resolve()
root = Path(tempfile.mkdtemp(prefix="orca-win11-vibe-")).resolve()
data, home, work, vibe = (root / s for s in ("profile", "home", "work", "vibe"))
for d in (data, home, work, vibe, data/"profiles/local-default"):
    d.mkdir(parents=True, exist_ok=True)
windows = os.name == "nt"
cli = [shutil.which("node"), str(repo/"out/cli/index.js")]
agent_bin = Path(os.environ.get("TEST_VIBE_BIN", str(Path(shutil.which("vibe")).parent)))
env = {k:v for k,v in os.environ.items() if not k.startswith(("ORCA_","GITHUB_","ACTIONS_","CODEX_","MISTRAL_"))}
env.update(HOME=str(home), USERPROFILE=str(home), ORCA_BACKGROUND_LAUNCH="1", ORCA_E2E_HEADLESS="1",
           ORCA_E2E_HEADLESS_SERVE_WITHOUT_BROWSER="1", ORCA_E2E_USER_DATA_DIR=str(data), ORCA_E2E_HOME_DIR=str(home),
           ORCA_USER_DATA_PATH=str(data), ORCA_DEV_USER_DATA_PATH=str(data), ORCA_DISABLE_MACOS_LOGIN_SHELL="1",
           PATH=str(agent_bin)+os.pathsep+str(Path(sys.executable).parent)+os.pathsep+env["PATH"], UV_TOOL_BIN_DIR=str(agent_bin),
           VIBE_HOME=str(vibe), VIBE_TOKEN_STORE="file", VIBE_TEST_DISABLE_KEYRING="1", MISTRAL_API_KEY="fixture",
           NO_PROXY="localhost,127.0.0.1", HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
           NODE_ENV="development", GIT_TERMINAL_PROMPT="0", PYTHONUTF8="1")
spec_marker = "VERIFY-BRIEF-48436"
question = "Which verification word should I return?"
word = "sablefish-" + secrets.token_hex(4)
steps = []
def reveal(message):
    print(message, flush=True)
def call(args, timeout=30):
    p = subprocess.run(cli+args+["--json"],env=env,cwd=work,capture_output=True,encoding="utf-8",errors="replace",timeout=timeout)
    if p.returncode: raise RuntimeError(f"{args[0:2]}: {(p.stderr+p.stdout)[-1200:]}")
    return json.loads(p.stdout)["result"]
def pick(obj, key, prefix=None):
    if isinstance(obj, dict):
        val=obj.get(key)
        if isinstance(val,str) and (not prefix or val.startswith(prefix)): return val
        for child in obj.values():
            match=pick(child,key,prefix)
            if match:return match
    if isinstance(obj,list):
        for child in obj:
            match=pick(child,key,prefix)
            if match:return match
def query_until(fn, timeout=90):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        result=fn()
        if result:return result
        time.sleep(1)
    raise RuntimeError("Timed out waiting for "+fn.__name__+"; model calls "+repr(steps))

# Only these two bounded commands can be emitted by the loopback model.
def shell_action(action, text, history):
    script=work/(action+".py")
    argv=(["ask","--question",question,"--wait","--timeout-ms","90000"] if action=="ask" else
          ["send","--type","worker_done","--subject","Windows Vibe verification","--body",text,"--outcome","succeeded"])
    if action=="done":
        tasks=set(re.findall(r"\btask_[0-9a-f]+\b",history))
        dispatches=set(re.findall(r"\bctx_[0-9a-f]+\b",history))
        assert len(tasks)==len(dispatches)==1,(tasks,dispatches)
        argv+=["--task-id",tasks.pop(),"--dispatch-id",dispatches.pop()]
    script.write_text("import subprocess,sys\nr=subprocess.run("+repr(cli+["orchestration"]+argv+["--json"])+",capture_output=True,encoding='utf-8',errors='replace')\nprint(r.stdout,r.stderr,flush=True)\nraise SystemExit(r.returncode)\n",encoding="utf-8")
    return "python "+script.name

class Model(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        if not self.path.endswith("/chat/completions"):
            self.send_error(404);return
        data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages=data["messages"]
        content=json.dumps(messages)
        tools={t["function"]["name"]:t for t in data.get("tools",[])}
        answer="Worker is waiting for its verification word."
        tool=None
        if spec_marker in content and "ask" not in steps:
            tool=("ask",shell_action("ask","",content))
        elif word in content and "done" not in steps:
            tool=("done",shell_action("done",word,content))
        elif word in content: answer="Verified "+word
        if tool:
            assert "bash" in tools,list(tools)
            steps.append(tool[0])
            reveal("Provider received "+("the dispatched brief" if tool[0]=="ask" else "the coordinator reply"))
            delta={"role":"assistant","tool_calls":[{"index":0,"id":"call_"+tool[0],"type":"function","function":{"name":"bash","arguments":json.dumps({"command":tool[1]})}}]}
        else:
            delta={"role":"assistant","content":answer}
            if len(steps)<3: reveal("Provider text turn; recent tool output: "+str([m.get("content") for m in messages if m.get("role")=="tool"])[-500:])
        usage={"prompt_tokens":50,"completion_tokens":12,"total_tokens":62}
        frame=lambda choices: {"id":"fixture","object":"chat.completion.chunk","created":1,"model":"fixture","choices":choices}
        frames=[frame([{"index":0,"delta":delta,"finish_reason":None}]),frame([{"index":0,"delta":{},"finish_reason":"tool_calls" if tool else "stop"}]),{**frame([]),"usage":usage}]
        self.send_response(200);self.send_header("Content-Type","text/event-stream");self.end_headers()
        for f in frames:self.wfile.write(("data: "+json.dumps(f)+"\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")

server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Model)
threading.Thread(target=server.serve_forever,daemon=True).start()
(vibe/"config.toml").write_text(f'active_model="fixture"\nenable_update_checks=false\n[[providers]]\nname="loopback"\napi_base="http://127.0.0.1:{server.server_port}/v1"\napi_key_env_var="MISTRAL_API_KEY"\nbackend="generic"\n[[models]]\nname="fixture"\nalias="fixture"\nprovider="loopback"\n')
(vibe/"auth_mechanism.json").write_text('{"version":1,"mechanism":"api_key"}')
settings={"agentDefaultSurface":"chat","defaultTuiAgent":"mistral-vibe","nativeChatProviders":{"mistral-vibe":True},"nativeChatPermissionMode":"full-access","workspaceDir":str(root/"trees"),"telemetry":{"optedIn":False}}
for p in (data,data/"profiles/local-default"):
    (p/"orca-data.json").write_text(json.dumps({"settings":settings,"onboarding":{"flowVersion":1,"closedAt":1,"outcome":"completed","lastCompletedStep":9}}))
for args in (["init","-b","main"],["-c","user.name=fixture","-c","user.email=fixture@example.invalid","commit","--allow-empty","-m","fixture"]):
    subprocess.run(["git",*args],cwd=work,env=env,capture_output=True,check=True)
electron=repo/"node_modules/electron/dist"/("electron.exe" if windows else "Electron.app/Contents/MacOS/Electron")
log=(root/"host.log").open("w",encoding="utf-8")
app=subprocess.Popen([str(electron),"--password-store=basic","--use-mock-keychain",str(repo),"--user-data-dir="+str(data),"--serve","--serve-json","--serve-port","0","--serve-pairing-address","127.0.0.1"],cwd=repo,env=env,stdout=log,stderr=log)
try:
    def booted():
        if app.poll() is not None: raise RuntimeError("Host exited "+str(app.returncode))
        if (data/"orca-runtime.json").exists():
            try:return call(["status"],4)
            except Exception:pass
    query_until(booted,90)
    configure = """const {RuntimeClient}=require('./src/cli/runtime/client.ts'); const c=new RuntimeClient(process.argv[1]); (async()=>{await c.call('settings.update',{agentDefaultSurface:'chat',nativeChatPermissionMode:'full-access'});const x=(await c.call('settings.get')).result.settings; if(x.agentDefaultSurface!=='chat' && x.nativeChatProviders?.['mistral-vibe']!==true)throw Error('Chat setting did not persist'); console.log('Confirmed Chat setting on the running host.')})().catch(e=>{console.error(e.message);process.exitCode=1})"""
    subprocess.run([cli[0],"--import","tsx","-e",configure,str(data)],cwd=repo,env=env,check=True)
    call(["repo","add","--path",str(work)])
    coord=call(["terminal","create","--worktree","path:"+str(work),"--title","Synthetic coordinator"])
    handle=pick(coord,"handle") or pick(coord,"terminalHandle")
    assert handle, list(coord)
    run=call(["orchestration","run-create","--objective","Test supervised Vibe worker","--from",handle])
    rid=pick(run,"runId") or pick(run,"id","run_")
    assert rid, run
    start=call(["orchestration","worker-start","--run",rid,"--from",handle,"--keep-open","--worktree","path:"+str(work),"--agent","mistral-vibe","--spec",spec_marker+" Ask me for the verification word and report it via worker_done."])
    did=pick(start,"dispatchId")
    assert did,start
    assert str(start.get("terminal","")).lower().startswith("structworker_"), ("Expected supervised Chat handle",start.get("terminal"))
    reveal("Confirmed structured Chat worker handle.")
    reveal("Supervised dispatch "+did)
    def question_id():
        mail=call(["orchestration","check","--terminal",handle,"--run",rid,"--all","--types","question"])
        if question not in json.dumps(mail):return None
        return pick(mail,"id","msg_") or pick(mail,"messageId","msg_")
    mid=query_until(question_id)
    call(["orchestration","reply","--id",mid,"--body",word,"--from",handle])
    def completed():
        mail=call(["orchestration","check","--terminal",handle,"--run",rid,"--all","--types","worker_done"])
        def is_completion(obj):
            if isinstance(obj,dict):
                if obj.get("type")=="worker_done" and obj.get("body")==word and did in json.dumps(obj):
                    return "succeeded" in json.dumps(obj)
                return any(is_completion(v) for v in obj.values())
            return isinstance(obj,list) and any(is_completion(v) for v in obj)
        return is_completion(mail)
    query_until(completed,120)
    assert steps==["ask","done"],steps
    reveal("Coordinator received worker_done with the verification word.")
    def released():
        try: receipt=call(["orchestration","worker-release","--dispatch",did])
        except RuntimeError as err:
            if "dispatch_inactive" in str(err):return False
            raise
        return any(s in json.dumps(receipt) for s in ['"released"','"already_released"'])
    query_until(released,90)
    out=call(["orchestration","worker-read","--dispatch",did,"--source","transcript"])
    assert out["source"]=="transcript" and out.get("archived") and word in json.dumps(out["transcript"]), list(out)
    reveal("PASS: verified released worker transcript, word, and archived source; "+platform.platform())
except Exception:
    log.flush()
    reveal("Failed stage: "+repr(steps)+"; isolated host exit: "+str(app.poll()))
    raise
finally:
    app.terminate()
    try:app.wait(timeout=8)
    except subprocess.TimeoutExpired:app.kill()
    server.shutdown()
