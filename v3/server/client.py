"""Duplex task transport. The host chooses all Docker options."""

import os, socket, sys, threading

s = socket.socket(socket.AF_UNIX)
s.connect("/ipc/launch.sock")
s.sendall(sys.argv[1].encode() + b"\n")


def pump():
    while block := os.read(0, 65536):
        s.sendall(block)
    s.shutdown(socket.SHUT_WR)


threading.Thread(target=pump, daemon=True).start()
while block := s.recv(65536):
    sys.stdout.buffer.write(block)
    sys.stdout.buffer.flush()
