"""
Live socket demonstration: FIFO server vs priority server under a bulk (PACS) flood.
Runs entirely on localhost; prints table and writes results/socket_demo.csv.

TCP does not lose messages, so after the clients stop the test waits for the server to work
through its backlog. "answered" is then the real delivery ratio, and "on_time_pct" is the share
answered within the class deadline (critical 100 ms, medium 500 ms, bulk 2 s).
"""
import csv, os, socket, statistics, struct, threading, time
from hospital_server import HospitalServer

DEADLINE_MS = {"critical": 100, "medium": 500, "bulk": 2000}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


def client(port, prio, rate, size, dur, log, tag, socks):
    s = socket.create_connection(("127.0.0.1", port))
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    socks.append(s)

    def rx():
        while True:
            b = b""
            while len(b) < 9:
                try:
                    d = s.recv(9 - len(b))
                except OSError:          # socket closed at the end of the test
                    return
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


def trial(mode, dur=6.0, drain_cap=20.0):
    srv = HospitalServer(mode=mode)
    log, socks = [], []
    # offered work for the single server worker, per second:
    #   critical 20 monitors x 10 msg/s x 2 ms  = 0.40 s
    #   medium    8 terminals x 10 msg/s x 4 ms = 0.32 s
    #   bulk      3 stations x 30 msg/s x 10 ms = 0.90 s   -> about 162% load: overload
    spec = [("critical", 0, 10, 256, 20), ("medium", 1, 10, 512, 8), ("bulk", 2, 30, 4096, 3)]
    th, res = [], {}
    for tag, prio, rate, size, n in spec:
        for i in range(n):
            def run(tag=tag, prio=prio, rate=rate, size=size):
                res.setdefault(tag, []).append(client(srv.port, prio, rate, size, dur, log, tag, socks))
            t = threading.Thread(target=run)
            t.start(); th.append(t)
    for t in th:
        t.join()
    total = sum(sum(v) for v in res.values())
    t_end = time.perf_counter() + drain_cap      # wait for the backlog to be served
    while len(log) < total and time.perf_counter() < t_end:
        time.sleep(0.05)
    srv.close()
    for s in socks:
        try:
            s.close()
        except OSError:
            pass
    rows = []
    for tag, *_ in spec:
        d = [x * 1000 for g, x in log if g == tag]
        sent = sum(res[tag])
        rows.append(dict(mode=mode, cls=tag, sent=sent, answered=len(d),
                         delivery_pct=round(100 * len(d) / sent, 1),
                         on_time_pct=round(100 * sum(1 for x in d if x <= DEADLINE_MS[tag]) / sent, 1),
                         mean_ms=round(statistics.mean(d), 1) if d else None,
                         p95_ms=round(sorted(d)[int(.95 * len(d))], 1) if d else None))
    return rows


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    allrows = []
    for mode in ("fifo", "priority"):
        allrows += trial(mode)
    print(f"{'mode':9}{'class':10}{'sent':>7}{'answered':>10}{'deliv%':>8}{'on-time%':>10}{'mean ms':>10}{'p95 ms':>9}")
    for r in allrows:
        print(f"{r['mode']:9}{r['cls']:10}{r['sent']:>7}{r['answered']:>10}{r['delivery_pct']:>8}{r['on_time_pct']:>10}{r['mean_ms']!s:>10}{r['p95_ms']!s:>9}")
    with open(os.path.join(OUT, "socket_demo.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(allrows[0].keys()))
        w.writeheader(); w.writerows(allrows)
