"""
Live socket demonstration: FIFO server vs priority server under a bulk (PACS) flood.
Runs entirely on localhost; prints table and writes results/socket_demo.csv.
"""
import csv, os, socket, statistics, struct, threading, time
from hospital_server import HospitalServer

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


def client(port, prio, rate, size, dur, log, tag):
    s = socket.create_connection(("127.0.0.1", port))
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sent = {}

    def rx():
        while True:
            b = b""
            while len(b) < 9:
                d = s.recv(9 - len(b))
                if not d:
                    return
                b += d
            t = struct.unpack("!d", b[1:])[0]
            log.append((tag, time.perf_counter() - t))
    threading.Thread(target=rx, daemon=True).start()
    t_end = time.perf_counter() + dur
    n = 0
    while time.perf_counter() < t_end:
        t = time.perf_counter()
        payload = struct.pack("!d", t) + b"x" * (size - 8)
        s.sendall(struct.pack("!BI", prio, len(payload)) + payload)
        n += 1
        time.sleep(max(0, 1.0 / rate - (time.perf_counter() - t)))
    return n


def trial(mode, dur=6.0):
    srv = HospitalServer(mode=mode)
    log, counts = [], {}
    # critical: 20 monitors x 10 msg/s (200 msg/s * 2 ms = 40% of one worker)
    # bulk:     PACS/backup chunks  60 msg/s * 10 ms = 60% -> total ~100%+ with medium => overload
    spec = [("critical", 0, 10, 256, 20), ("medium", 1, 10, 512, 8), ("bulk", 2, 30, 4096, 3)]
    th, res = [], {}
    for tag, prio, rate, size, n in spec:
        counts[tag] = 0
        for i in range(n):
            def run(tag=tag, prio=prio, rate=rate, size=size):
                res.setdefault(tag, []).append(client(srv.port, prio, rate, size, dur, log, tag))
            t = threading.Thread(target=run)
            t.start(); th.append(t)
    for t in th:
        t.join()
    time.sleep(1.0)                 # let the backlog drain a bit
    srv.close()
    rows = []
    for tag, *_ in spec:
        d = [x * 1000 for g, x in log if g == tag]
        sent = sum(res[tag])
        rows.append(dict(mode=mode, cls=tag, sent=sent, answered=len(d),
                         delivery_pct=round(100 * len(d) / sent, 1),
                         mean_ms=round(statistics.mean(d), 1) if d else None,
                         p95_ms=round(sorted(d)[int(.95 * len(d))], 1) if d else None))
    return rows


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    allrows = []
    for mode in ("fifo", "priority"):
        allrows += trial(mode)
    print(f"{'mode':9}{'class':10}{'sent':>7}{'answered':>10}{'deliv%':>8}{'mean ms':>10}{'p95 ms':>9}")
    for r in allrows:
        print(f"{r['mode']:9}{r['cls']:10}{r['sent']:>7}{r['answered']:>10}{r['delivery_pct']:>8}{r['mean_ms']!s:>10}{r['p95_ms']!s:>9}")
    with open(os.path.join(OUT, "socket_demo.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(allrows[0].keys()))
        w.writeheader(); w.writerows(allrows)
