"""Exercise the GUI on a disposable synthetic Xref fixture over loopback."""
import json
import os
import re
import secrets
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from http.client import HTTPConnection
from pathlib import Path


def exercise(exe, source, out, rounds, inspect=False):
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        for name in ("floor.dwg", "normal.dwg"):
            shutil.copyfile(source / name, root / name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        token = secrets.token_hex(32)
        env = dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root / "cfg"),
                   OCS_API_TOKEN=token, PERF="1", OCS_GPU_SENTINEL_DIR=str(root))
        if os.name == "nt":
            env.update(USERPROFILE=str(root), APPDATA=str(root / "Roaming"),
                       LOCALAPPDATA=str(root / "Local"))
        if sys.platform == "darwin":
            env["CFFIXED_USER_HOME"] = str(root)
        doc = None
        log = root / "stderr"
        rows = []

        def checkpoint(step):
            if inspect:
                input(f"Inspect {step} in the editor. Press Return here to continue. ")

        def trace(offset=0):
            with log.open("rb") as f:
                f.seek(offset)
                return f.read().decode(errors="replace")

        def call(op, **kwargs):
            conn = HTTPConnection("127.0.0.1", port, timeout=120)
            request = json.dumps(dict(kwargs, document_id=doc)) if doc is not None else None
            try:
                conn.request("POST" if request else "GET", "/api/v1/" + op, body=request,
                             headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
                reply = conn.getresponse()
                result = json.load(reply)
                if reply.status != 200 or result.get("ok") is False:
                    raise RuntimeError(f"{op} failed, HTTP {reply.status}, {str(result)[:260]}")
                return result
            finally:
                conn.close()

        def measure(label, op, expected, **kwargs):
            offset = log.stat().st_size
            t0 = time.monotonic()
            result = call(op, **kwargs)
            ms = round((time.monotonic() - t0) * 1000, 2)
            command = (result.get("state", {}).get("command") or {}).get("name")
            if command != expected:
                raise RuntimeError(f"{label} expected {expected}, saw {command}")
            row = dict(step=label, trial=i, drag=drag, ms=ms, offset=offset)
            rows.append(row)
            print(i, drag, label, ms, flush=True)
            checkpoint(label)
            return result

        def inserts():
            data = call("query", type="Insert", limit=64)
            return {e["handle"]: e["position"] for e in data["entities"]
                    if e.get("block", "").lower() == "floor"}

        with log.open("wb") as stream:
            process = subprocess.Popen([str(exe), "--new-instance", "--http", str(port),
                                        str(root / "normal.dwg")], env=env, stderr=stream,
                                       stdout=subprocess.DEVNULL, start_new_session=os.name != "nt")
            try:
                since = time.monotonic()
                while "open-ui-thread=" not in trace():
                    if process.poll() is not None or time.monotonic() - since > 150:
                        raise RuntimeError("Editor did not open the fixture")
                    time.sleep(.2)
                time.sleep(3)
                state = call("state")
                doc = state.get("state", state).get("document_id")
                if doc is None or not re.search(r'open-ui-thread=\d+ms entities=384012\b', trace()):
                    raise RuntimeError("Reference did not load in the desktop editor")
                for cmd in ("COMMANDLINEFADETIME 0", "ZOOM W 35,35 55,55", "OSMODE 1"):
                    call("run", cmd=cmd)
                initial = inserts()
                if len(initial) != 12:
                    raise RuntimeError("Expected twelve references")
                handle = next(h for h,p in initial.items() if p[:2] == [0,0])
                time.sleep(1)
                checkpoint("loaded Xrefs")
                for i in range(rounds):
                    for drag in ((2, 0) if i % 2 == 0 else (0, 2)):
                        call("run", cmd=f"DRAGMODE {drag}")
                        call("select", clear=True)
                        time.sleep(.8)
                        measure("pline_start", "start", "PLINE", cmd="PLINE")
                        for j,(x,y) in enumerate([(39,39),(45,45),(46,44)]):
                            measure(f"vertex{j+1}", "input", "PLINE", kind="point",
                                    point=[x, y + (i * 2 + drag / 2) * .25, 0])
                        measure("pline_end", "input", None, kind="enter")
                        measure("next_move", "start", "MOVE", cmd="MOVE")
                        call("cancel")
                        for cmd in ("MOVE", "COPY"):
                            prefix = cmd.lower()
                            select = measure(prefix+"_select", "select", None, handles=[handle])
                            if select["state"]["selection"] != [handle]:
                                raise RuntimeError("Xref selection failed")
                            measure(prefix+"_start", "start", cmd, cmd=cmd)
                            measure(prefix+"_base", "input", cmd, kind="point", point=[40,40,0])
                            measure(prefix+"_drag", "pointer", cmd, events=[{"move_world":[41+i*.25,42,0]}])
                            measure(prefix+"_place", "input", "COPY" if cmd=="COPY" else None,
                                    kind="point", point=[42,43,0])
                            if cmd == "COPY":
                                measure("copy_end", "input", None, kind="enter")
                            measure(prefix+"_to_pline", "start", "PLINE", cmd="PLINE")
                            call("cancel")
                            positions = inserts()
                            if cmd == "MOVE":
                                ok = len(positions)==12 and positions[handle][:2] == [2,3]
                            else:
                                new = positions.keys() - initial.keys()
                                ok = (len(positions)==13 and len(new)==1
                                      and positions[next(iter(new))][:2]==[2,3]
                                      and all(positions.get(h)==p for h,p in initial.items()))
                            if not ok:
                                raise RuntimeError(f"{cmd} did not place the reference correctly")
                            call("undo")
                            call("select", clear=True)
                            if inserts() != initial:
                                raise RuntimeError("Undo did not restore reference positions")
                            checkpoint(cmd + " Undo")
                        print("Placement and undo verified", i, drag, flush=True)
                for label in dict.fromkeys(r["step"] for r in rows):
                    for mode in [2,0]:
                        values = [r["ms"] for r in rows if r["drag"]==mode and r["trial"]>0 and r["step"]==label]
                        if values:
                            print(f"DRAGMODE {mode} {label} median {statistics.median(values):.2f} ms, worst {max(values):.2f} ms")
            finally:
                if process.poll() is None:
                    if os.name == "nt":
                        process.terminate()
                    else:
                        os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        if os.name == "nt":
                            process.kill()
                        else:
                            os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                name = "inspection.json" if inspect else "timings.json"
                (out / name).write_text(json.dumps(rows, indent=2))
                lines = trace().splitlines()
                (out / "perf.log").write_text("\n".join(x for x in lines if x.startswith(("[perf]", "[gpu]"))))
                if not rows:
                    print("Startup diagnostics", [s[:260] for s in lines if s.startswith(("[gpu]", "[perf] open-", "thread 'main'"))][-10:])


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        sys.exit("Usage: benchmark.py EXECUTABLE SAMPLE_FOLDER NEW_OUTPUT_FOLDER [ROUNDS|--inspect]")
    inspect = sys.argv[4:] == ["--inspect"]
    rounds = 1 if inspect else int(sys.argv[4]) if len(sys.argv)>4 else 4
    if rounds < 1:
        sys.exit("Choose at least one round.")
    exercise(*(Path(p).resolve() for p in sys.argv[1:4]), rounds, inspect)
