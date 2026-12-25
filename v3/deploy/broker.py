"""User service on the execution host. No container receives the Docker socket."""

import asyncio as a, os, re, contextlib
from pathlib import Path

ROOT = Path.cwd() / "data"
gate = a.Semaphore(2)


async def pipe(r, w):
    while data := await r.read(65536):
        w.write(data)
        await w.drain()


async def serve(r, w):
    try:
        key = (await a.wait_for(r.readline(), 4)).strip().decode()
        if not re.fullmatch("[a-f0-9]{32}", key):
            return
        folder = ROOT / "tasks" / key
        if folder.resolve() != folder or not folder.is_dir():
            return
        async with gate:
            name = "fac3-" + key
            p = await a.create_subprocess_exec(
                "docker",
                "run",
                "--rm",
                "--pull=never",
                "--name",
                name,
                "--network=none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges:true",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "--pids-limit=128",
                "--cpus=2",
                "--memory=4g",
                "--memory-swap=4g",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
                "--tmpfs",
                "/work/output:rw,nosuid,nodev,noexec,size=128m,mode=1777",
                "--mount",
                f"type=bind,source={folder},target=/work,readonly",
                "--ulimit",
                "nofile=1024:1024",
                "-i",
                "fac3-task:1",
                stdin=-1,
                stdout=-1,
                stderr=a.subprocess.DEVNULL,
            )
            left = a.create_task(pipe(r, p.stdin))
            right = a.create_task(pipe(p.stdout, w))
            try:
                done, _ = await a.wait(
                    (left, right), timeout=7350, return_when=a.FIRST_COMPLETED
                )
                if right in done:
                    await a.wait_for(p.wait(), 4)
            finally:
                left.cancel()
                right.cancel()
                await a.gather(left, right, return_exceptions=True)
                if p.returncode is None:
                    kill = await a.create_subprocess_exec(
                        "docker", "rm", "-f", name, stdout=-3, stderr=-3
                    )
                    await kill.wait()
                    await p.wait()
    finally:
        w.close()


async def main():
    os.umask(0o077)
    path = ROOT / "sockets/launch.sock"
    if path.is_socket():
        path.unlink()
    async with await a.start_unix_server(serve, path, limit=128) as server:
        await server.serve_forever()


a.run(main())
