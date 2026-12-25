"""
Priority-aware hospital message server (socket programming part).

Wire format (TCP):  [1 byte priority][4 bytes payload length][payload]
priority 0 = CRITICAL (alarms, emergency EHR), 1 = MEDIUM (lab), 2 = BULK (PACS chunk / backup)
Server replies with [1 byte priority][8 bytes echo of client timestamp] as the acknowledgement.

mode "priority": one shared work queue ordered by priority (critical served first)
mode "fifo"    : plain first-come-first-served (baseline)
Service time per message emulates DB / disk work so the server can be congested.
"""
import heapq, itertools, socket, struct, threading, time

SERVICE = {0: 0.002, 1: 0.004, 2: 0.010}     # seconds of work per message


class HospitalServer:
    def __init__(self, host="127.0.0.1", port=0, mode="priority", workers=1):
        self.mode, self.cnt = mode, itertools.count()
        self.q, self.cv = [], threading.Condition()
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.sock.listen(128)
        self.port = self.sock.getsockname()[1]
        self.running = True
        threading.Thread(target=self._accept, daemon=True).start()
        for _ in range(workers):
            threading.Thread(target=self._worker, daemon=True).start()

    def _accept(self):
        while self.running:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            threading.Thread(target=self._reader, args=(c,), daemon=True).start()

    def _recvn(self, c, n):
        buf = b""
        while len(buf) < n:
            try:
                d = c.recv(n - len(buf))
            except OSError:              # client closed or reset the connection
                return None
            if not d:
                return None
            buf += d
        return buf

    def _reader(self, c):
        lock = threading.Lock()
        while self.running:
            h = self._recvn(c, 5)
            if not h:
                break
            prio, ln = struct.unpack("!BI", h)
            body = self._recvn(c, ln)
            if body is None:
                break
            key = prio if self.mode == "priority" else 0
            with self.cv:
                heapq.heappush(self.q, (key, next(self.cnt), prio, body[:8], c, lock))
                self.cv.notify()
        c.close()

    def _worker(self):
        while self.running:
            with self.cv:
                while not self.q:
                    self.cv.wait()
                _, _, prio, stamp, c, lock = heapq.heappop(self.q)
            time.sleep(SERVICE[prio])
            try:
                with lock:
                    c.sendall(struct.pack("!B", prio) + stamp)
            except OSError:
                pass

    def close(self):
        self.running = False
        self.sock.close()
