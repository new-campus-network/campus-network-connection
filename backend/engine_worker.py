"""Unprivileged engine supervisor: parent stdin EOF closes the exact child."""
import signal
import subprocess
import sys
import threading


def run(binary, directory, config):
    stop=threading.Event()
    def parent_eof():
        sys.stdin.buffer.read()
        stop.set()
    threading.Thread(target=parent_eof,daemon=True).start()
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    kwargs={'creationflags':0x08000000} if sys.platform=='win32' else {}
    process=subprocess.Popen([binary,'-d',directory,'-f',config],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**kwargs)
    try:
        while process.poll() is None and not stop.wait(.25):
            pass
    finally:
        if process.poll() is None:
            process.terminate()
            try:process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill();process.wait(timeout=2)

if __name__=='__main__':run(*sys.argv[1:])
