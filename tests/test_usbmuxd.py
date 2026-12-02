import plistlib
import socket
import struct
import threading

import pytest

from idamctl import usbmuxd

HEADER = struct.Struct("<IIII")


def serve_once(path, reply: dict | None, accept=True):
    """A fake usbmuxd on a unix socket that answers one ListDevices."""
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(path))
    srv.listen(1)

    def run():
        if not accept:
            return
        conn, _ = srv.accept()
        with conn:
            length, *_ = HEADER.unpack(conn.recv(HEADER.size))
            body = b""
            while len(body) < length - HEADER.size:
                body += conn.recv(4096)
            assert plistlib.loads(body)["MessageType"] == "ListDevices"
            if reply is not None:
                data = plistlib.dumps(reply)
                conn.sendall(HEADER.pack(HEADER.size + len(data), 1, 8, 1) + data)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return srv


@pytest.fixture
def sock_path(tmp_path, monkeypatch):
    path = tmp_path / "usbmuxd"
    monkeypatch.setattr(usbmuxd, "SOCKET_PATH", str(path))
    return path


def test_lists_usb_devices(sock_path):
    serve_once(sock_path, {"DeviceList": [
        {"Properties": {"ConnectionType": "USB", "SerialNumber": "00008103-001E744E14D3001E"}},
        {"Properties": {"ConnectionType": "Network", "SerialNumber": "wifi-device"}},
    ]})
    assert usbmuxd.list_usb_udids() == ["00008103-001E744E14D3001E"]


def test_no_socket(sock_path):
    with pytest.raises(usbmuxd.Unresponsive):
        usbmuxd.list_usb_udids(timeout=0.2)
    assert not usbmuxd.is_responsive(timeout=0.2)


def test_hung_daemon_times_out(sock_path):
    # Accepts the connection (via the backlog) but never answers.
    srv = serve_once(sock_path, None, accept=False)
    with pytest.raises(usbmuxd.Unresponsive):
        usbmuxd.list_usb_udids(timeout=0.3)
    srv.close()


def test_closed_without_reply(sock_path):
    serve_once(sock_path, None)
    with pytest.raises(usbmuxd.Unresponsive):
        usbmuxd.list_usb_udids(timeout=1.0)
