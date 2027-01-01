"""Single-address Bluetooth byte pipe on Linux and Windows. TLS runs in the host bridge."""

import os
import socket
import sys
import threading


def connect(address):
    if sys.platform == "win32":
        # Windows supplies RFCOMM through Winsock. CPython may lack the
        # address parser for AF_BTH, so pass the packed SOCKADDR_BTH directly.
        import ctypes
        import struct

        sock = socket.socket(32, socket.SOCK_STREAM, 3)
        endpoint = struct.pack(
            "<HQ16sI", 32, int(address.replace(":", ""), 16), bytes(16), 23
        )
        library = ctypes.WinDLL("Ws2_32")
        if library.connect(ctypes.c_size_t(sock.fileno()), endpoint, len(endpoint)):
            raise OSError("Bluetooth connection unavailable")
    else:
        sock = socket.socket(
            socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
        )
        sock.connect((address, 23))
    return sock


def transmit(sock):
    try:
        while chunk := os.read(0, 4096):
            sock.sendall(chunk)
    finally:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def main():
    with connect(os.environ["BLOOD_THING_RADIO_ADDRESS"]) as sock:
        threading.Thread(target=transmit, args=(sock,), daemon=True).start()
        while chunk := sock.recv(4096):
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        main()
    except (OSError, AttributeError, KeyError):
        sys.exit(1)
