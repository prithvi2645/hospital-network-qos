"""
Small-hospital network simulator (packet-level, discrete-event).

Problem 4 (Computer Networks): design a network for a small hospital that gives
priority to critical data during congestion.

Models: dual-core redundant topology, per-port queue disciplines
(FIFO / strict Priority / WFQ-DRR / Priority+WRED), UDP alarm streams,
request/response apps with retransmission, simplified TCP (slow-start + AIMD)
bulk transfers, OSPF-like shortest-path routing with link-failure reconvergence.
"""
import heapq
import random
import statistics
from collections import deque

CRIT, MED, BULK = 0, 1, 2
CLASS_NAMES = ["critical", "medium", "bulk"]


# --------------------------------------------------------------------------- core
class Sim:
    def __init__(self, T, warmup, drain=1.0, seed=1):
        self.now = 0.0
        self.T = T
        self.warm = warmup
        self.stop_gen = T - drain          # sources stop creating packets here
        self.ev = []
        self.n = 0
        self.rng = random.Random(seed)
        self.pid = 0
        # stats (only packets created inside the measurement window)
        self.injected = [0, 0, 0]
        self.dropped = [0, 0, 0]
        self.drop_reason = {}
        self.link_busy = {}

    def at(self, t, fn, *a):
        self.n += 1
        heapq.heappush(self.ev, (t, self.n, fn, a))

    def after(self, dt, fn, *a):
        self.at(self.now + dt, fn, *a)

    def run(self):
        while self.ev:
            t, _, fn, a = heapq.heappop(self.ev)
            if t > self.T:
                break
            self.now = t
            fn(*a)

    def measuring(self):
        return self.warm <= self.now < self.stop_gen


class Packet:
    __slots__ = ("src", "dst", "size", "cls", "t0", "handler", "meas", "info")

    def __init__(self, sim, src, dst, size, cls, handler, info=None):
        self.src, self.dst, self.size, self.cls = src, dst, size, cls
        self.t0 = sim.now
        self.handler = handler
        self.meas = sim.measuring()
        self.info = info
        if self.meas:
            sim.injected[cls] += 1


# ------------------------------------------------------------------ queue disciplines
class FIFOQ:
    name = "FIFO"

    def __init__(self, limit=150):
        self.q = deque()
        self.limit = limit

    def enqueue(self, p, rng):
        if len(self.q) >= self.limit:
            return False
        self.q.append(p)
        return True

    def dequeue(self):
        return self.q.popleft() if self.q else None

    def clear(self):
        out = list(self.q)
        self.q.clear()
        return out


class PriorityQ:
    """Strict priority, 3 classes, optional RED on the bulk class (WRED-like)."""
    name = "PQ"

    def __init__(self, per_class=50, red_bulk=False):
        self.qs = [deque(), deque(), deque()]
        self.limit = per_class
        self.red = red_bulk
        self.avg = 0.0
        if red_bulk:
            self.name = "PQ+WRED"

    def enqueue(self, p, rng):
        q = self.qs[p.cls]
        if len(q) >= self.limit:
            return False
        if self.red and p.cls == BULK:
            self.avg = 0.98 * self.avg + 0.02 * len(q)
            minth, maxth, maxp = 10, 40, 0.1
            if self.avg >= maxth:
                return False
            if self.avg > minth and rng.random() < maxp * (self.avg - minth) / (maxth - minth):
                return False
        q.append(p)
        return True

    def dequeue(self):
        for q in self.qs:
            if q:
                return q.popleft()
        return None

    def clear(self):
        out = []
        for q in self.qs:
            out += list(q)
            q.clear()
        return out


class DRRQ:
    """Weighted fair queueing approximated with Deficit Round Robin."""
    name = "WFQ"

    def __init__(self, per_class=50, weights=(0.5, 0.3, 0.2)):
        self.qs = [deque(), deque(), deque()]
        self.limit = per_class
        self.quant = [w * 7500 for w in weights]
        self.deficit = [0.0] * 3
        self.fresh = [False] * 3
        self.ptr = 0

    def enqueue(self, p, rng):
        q = self.qs[p.cls]
        if len(q) >= self.limit:
            return False
        q.append(p)
        return True

    def dequeue(self):
        if not any(self.qs):
            return None
        while True:
            i = self.ptr
            q = self.qs[i]
            if q:
                if not self.fresh[i]:
                    self.deficit[i] += self.quant[i]
                    self.fresh[i] = True
                if q[0].size <= self.deficit[i]:
                    p = q.popleft()
                    self.deficit[i] -= p.size
                    if not q:
                        self.deficit[i] = 0.0
                        self.fresh[i] = False
                        self.ptr = (i + 1) % 3
                    return p
                self.fresh[i] = False
            else:
                self.deficit[i] = 0.0
                self.fresh[i] = False
            self.ptr = (i + 1) % 3

    def clear(self):
        out = []
        for q in self.qs:
            out += list(q)
            q.clear()
        return out


def make_qdisc(kind):
    if kind == "FIFO":
        return FIFOQ(150)
    if kind == "PQ":
        return PriorityQ(50)
    if kind == "WFQ":
        return DRRQ(50)
    if kind == "PQ+WRED":
        return PriorityQ(50, red_bulk=True)
    raise ValueError(kind)


# ------------------------------------------------------------------------ links / nodes
class Link:
    def __init__(self, sim, net, a, b, bw, prop, qkind):
        self.sim, self.net, self.a, self.b = sim, net, a, b
        self.bw, self.prop = bw, prop
        self.qd = make_qdisc(qkind)
        self.up = True
        self.busy = False
        self.epoch = 0
        self.busy_time = 0.0

    def _drop(self, p, why):
        if p.meas:
            self.sim.dropped[p.cls] += 1
            self.sim.drop_reason[why] = self.sim.drop_reason.get(why, 0) + 1

    def send(self, p):
        if not self.up:
            self._drop(p, "link-down")
            return
        if not self.qd.enqueue(p, self.sim.rng):
            self._drop(p, "queue-overflow")
            return
        if not self.busy:
            self._start()

    def _start(self):
        p = self.qd.dequeue()
        if p is None:
            self.busy = False
            return
        self.busy = True
        tx = p.size * 8 / self.bw
        if self.sim.warm <= self.sim.now < self.sim.stop_gen:
            self.busy_time += tx
        self.sim.after(tx, self._done, p, self.epoch)

    def _done(self, p, ep):
        if ep == self.epoch and self.up:
            self.sim.after(self.prop, self._arrive, p, ep)
        else:
            self._drop(p, "link-down")
        if ep == self.epoch and self.up:
            self._start()

    def _arrive(self, p, ep):
        if ep != self.epoch:
            self._drop(p, "link-down")
            return
        self.net.forward(self.b, p)

    def fail(self):
        self.up = False
        self.epoch += 1
        for p in self.qd.clear():
            self._drop(p, "link-down")
        self.busy = False

    def repair(self):
        self.up = True
        self.busy = False


class Network:
    def __init__(self, sim):
        self.sim = sim
        self.links = {}          # (a,b) -> Link
        self.adj = {}            # a -> {b: cost}
        self.routes = {}

    def add(self, a, b, bw, prop, qkind, cost):
        for x, y in ((a, b), (b, a)):
            self.links[(x, y)] = Link(self.sim, self, x, y, bw, prop, qkind)
            self.adj.setdefault(x, {})[y] = cost

    def compute_routes(self):
        """Dijkstra from every node over links that are currently up."""
        routes = {}
        for s in self.adj:
            dist = {s: 0}
            first = {}
            pq = [(0, s)]
            while pq:
                d, u = heapq.heappop(pq)
                if d > dist.get(u, 1e18):
                    continue
                for v, c in self.adj[u].items():
                    if not self.links[(u, v)].up:
                        continue
                    nd = d + c
                    if nd < dist.get(v, 1e18):
                        dist[v] = nd
                        first[v] = v if u == s else first[u]
                        heapq.heappush(pq, (nd, v))
            routes[s] = first
        self.routes = routes

    def forward(self, node, p):
        if node == p.dst:
            p.handler(p)
            return
        nh = self.routes.get(node, {}).get(p.dst)
        if nh is None:
            if p.meas:
                self.sim.dropped[p.cls] += 1
                self.sim.drop_reason["no-route"] = self.sim.drop_reason.get("no-route", 0) + 1
            return
        self.links[(node, nh)].send(p)

    def send(self, p):
        self.forward(p.src, p)

    def set_link(self, a, b, up):
        for k in ((a, b), (b, a)):
            if k in self.links:
                (self.links[k].repair if up else self.links[k].fail)()


# ------------------------------------------------------------------------- applications
class Stats:
    def __init__(self):
        self.sent = 0
        self.recv = 0
        self.delays = []
        self.recv_times = []       # (send_time, delay)
        self.rt = []               # response times
        self.tx_ok = 0
        self.tx_all = 0
        self.bytes = 0
        self.files = []


class UDPStream:
    """Periodic UDP datagrams (alarms, probes, CCTV video)."""

    def __init__(self, sim, net, src, dst, size, interval, cls, stats):
        self.sim, self.net, self.src, self.dst = sim, net, src, dst
        self.size, self.interval, self.cls, self.st = size, interval, cls, stats
        sim.at(sim.rng.random() * interval, self.tick)

    def tick(self):
        s = self.sim
        if s.now >= s.stop_gen:
            return
        p = Packet(s, self.src, self.dst, self.size, self.cls, self.recv)
        if p.meas:
            self.st.sent += 1
        self.net.send(p)
        s.after(self.interval * (0.9 + 0.2 * s.rng.random()), self.tick)

    def recv(self, p):
        if p.meas:
            self.st.recv += 1
            d = self.sim.now - p.t0
            self.st.delays.append(d)
            self.st.recv_times.append((p.t0, d))
            self.st.bytes += p.size


class ReqResp:
    """Poisson transactions: request -> multi-packet response, app-level retries."""

    def __init__(self, sim, net, client, server, rate, req_b, resp_b, cls, stats,
                 timeout=0.3, tries=3):
        self.sim, self.net, self.c, self.s = sim, net, client, server
        self.rate, self.req_b, self.resp_b, self.cls, self.st = rate, req_b, resp_b, cls, stats
        self.timeout, self.tries = timeout, tries
        self.npk = max(1, -(-resp_b // 1500))
        sim.at(sim.rng.expovariate(rate), self.new_tx)

    def new_tx(self):
        s = self.sim
        if s.now >= s.stop_gen:
            return
        tx = {"t0": s.now, "got": set(), "done": False, "try": 0, "meas": s.measuring()}
        if tx["meas"]:
            self.st.tx_all += 1
        self.attempt(tx)
        s.after(s.rng.expovariate(self.rate), self.new_tx)

    def attempt(self, tx):
        if tx["done"]:
            return
        tx["try"] += 1
        if tx["try"] > self.tries:
            return
        p = Packet(self.sim, self.c, self.s, self.req_b, self.cls, self.on_req, tx)
        self.net.send(p)
        self.sim.after(self.timeout * tx["try"], self.attempt, tx)

    def on_req(self, p):
        tx = p.info
        per = 1500
        left = self.resp_b
        for i in range(self.npk):
            sz = min(per, left)
            left -= sz
            r = Packet(self.sim, self.s, self.c, sz, self.cls, self.on_resp, (tx, i))
            self.net.send(r)

    def on_resp(self, p):
        tx, i = p.info
        if tx["done"]:
            return
        tx["got"].add(i)
        if len(tx["got"]) == self.npk:
            tx["done"] = True
            if tx["meas"]:
                self.st.tx_ok += 1
                rt = self.sim.now - tx["t0"]
                self.st.rt.append(rt)
                self.st.recv_times.append((tx["t0"], rt))


class TCPBulk:
    """Simplified TCP (slow start + AIMD, per-packet RTO) file transfers sender->receiver."""
    MSS = 1500

    def __init__(self, sim, net, sender, receiver, file_bytes, think, stats, cap=64):
        self.sim, self.net, self.snd, self.rcv = sim, net, sender, receiver
        self.file_pk = max(1, file_bytes // self.MSS)
        self.think, self.st, self.cap = think, stats, cap
        self.srtt = None
        self.rttvar = 0.0
        self.rto = 0.2
        sim.at(sim.rng.random() * 0.2, self.new_file)

    def new_file(self):
        s = self.sim
        if s.now >= s.stop_gen:
            return
        self.t_start = s.now
        self.meas = s.measuring()
        self.cwnd, self.ssth = 4.0, 64.0
        self.next = 0
        self.retx = deque()
        self.infl = {}          # seq -> [sent_time, token, retransmitted]
        self.acked = set()
        self.recover_until = 0.0
        self.pump()

    def pump(self):
        while len(self.infl) < int(self.cwnd) and (self.retx or self.next < self.file_pk):
            if self.retx:
                seq = self.retx.popleft()
                if seq in self.acked:
                    continue
                self.xmit(seq, True)
            else:
                self.xmit(self.next, False)
                self.next += 1

    def xmit(self, seq, is_retx):
        s = self.sim
        tok = (self.infl[seq][1] + 1) if seq in self.infl else 0
        self.infl[seq] = [s.now, tok, is_retx]
        p = Packet(s, self.snd, self.rcv, self.MSS, BULK, self.on_data, seq)
        self.net.send(p)
        s.after(self.rto, self.timeout, seq, tok)

    def on_data(self, p):
        seq = p.info
        if p.meas:
            self.st.bytes += p.size
        a = Packet(self.sim, self.rcv, self.snd, 64, BULK, self.on_ack, seq)
        self.net.send(a)

    def on_ack(self, p):
        seq = p.info
        ent = self.infl.pop(seq, None)
        if ent is None or seq in self.acked:
            return
        self.acked.add(seq)
        s = self.sim
        if not ent[2]:
            r = s.now - ent[0]
            if self.srtt is None:
                self.srtt, self.rttvar = r, r / 2
            else:
                self.rttvar = 0.75 * self.rttvar + 0.25 * abs(self.srtt - r)
                self.srtt = 0.875 * self.srtt + 0.125 * r
            self.rto = min(max(self.srtt + 4 * self.rttvar, 0.05), 1.0)
        self.cwnd = min(self.cap, self.cwnd + (1.0 if self.cwnd < self.ssth else 1.0 / self.cwnd))
        if len(self.acked) >= self.file_pk:
            if self.meas:
                self.st.files.append(s.now - self.t_start)
            self.st.tx_all += 1 if self.meas else 0
            self.st.tx_ok += 1 if self.meas else 0
            s.after(self.think, self.new_file)
            self.infl.clear()
            return
        self.pump()

    def timeout(self, seq, tok):
        ent = self.infl.get(seq)
        if ent is None or ent[1] != tok or seq in self.acked:
            return
        s = self.sim
        if s.now > self.recover_until:
            self.ssth = max(self.cwnd / 2, 2.0)
            self.cwnd = self.ssth
            self.recover_until = s.now + (self.srtt or 0.05)
        self.rto = min(self.rto * 1.5, 1.0)
        del self.infl[seq]
        self.retx.append(seq)
        self.pump()


# ------------------------------------------------------------------------- scenarios
DEPTS = ["ER", "ICU", "RAD", "LAB", "PHA", "ADM"]


def build(sim, qkind, B, redundant=True, conv=0.25, fail=None):
    """Hospital topology. B = server-farm link rate (bps); uplinks/core are 10x B."""
    net = Network(sim)
    U = 10 * B
    prop = 50e-6
    pen = 5
    ref = 1e10
    cu, cb = int(ref / U), int(ref / B)
    for d in DEPTS:
        net.add(d, "C1", U, prop, qkind, cu)
        if redundant:
            net.add(d, "C2", U, prop, qkind, cu + pen)   # backup uplink (higher cost)
    net.add("C1", "SRV", B, prop, qkind, cb)
    if redundant:
        net.add("C1", "C2", U, prop, qkind, cu)
        net.add("C2", "SRV", B, prop, qkind, cb + pen)
    for srv in ("ALARM", "EHR", "LIS", "PACS", "BACKUP"):
        net.add("SRV", srv, U, prop, qkind, cu)
    net.compute_routes()
    if fail:
        t_f, t_r = fail
        sim.at(t_f, net.set_link, "C1", "SRV", False)
        sim.at(t_f + conv, net.compute_routes)           # OSPF detection + SPF
        sim.at(t_r, net.set_link, "C1", "SRV", True)
        sim.at(t_r + conv, net.compute_routes)
    return net


def traffic(sim, net, B, prof):
    """Create applications. prof gives the traffic mix; returns dict of Stats."""
    st = {k: Stats() for k in ("alarm", "probe", "ehr", "lis", "pha", "pacs", "video", "web", "backup")}
    # --- critical: patient-monitor alarm streams (UDP, EF)
    for dept, n in (("ER", 6), ("ICU", 8)):
        for _ in range(n):
            UDPStream(sim, net, dept, "ALARM", 256, 0.04, CRIT, st["alarm"])
    # --- critical: availability probes (heartbeat from every department)
    for d in DEPTS:
        UDPStream(sim, net, d, "ALARM", 64, 0.05, CRIT, st["probe"])
    # --- critical: emergency EHR queries (request/response)
    for dept in ("ER", "ICU"):
        for _ in range(4):
            ReqResp(sim, net, dept, "EHR", 2.0, 400, 6000, CRIT, st["ehr"], timeout=0.25)
    # --- medium: lab and pharmacy transactions
    for _ in range(5):
        ReqResp(sim, net, "LAB", "LIS", 5.0, 500, 4500, MED, st["lis"], timeout=0.4)
    for _ in range(4):
        ReqResp(sim, net, "PHA", "LIS", 3.0, 400, 3000, MED, st["pha"], timeout=0.4)
    # --- bulk: PACS image downloads / uploads (TCP)
    fb, think = prof["file_bytes"], prof["think"]
    for dept in prof["pacs_dl"]:
        TCPBulk(sim, net, "PACS", dept, fb, think, st["pacs"])
    for dept in prof["pacs_ul"]:
        TCPBulk(sim, net, dept, "PACS", fb, think, st["pacs"])
    for _ in range(prof["backup_flows"]):
        TCPBulk(sim, net, "ADM", "BACKUP", 5_000_000, 0.0, st["backup"])
    # --- bulk: CCTV / telemedicine video, open-loop UDP, best effort
    if prof["udp_bps"] > 0:
        per = prof["udp_bps"] / 2
        for _ in range(2):
            UDPStream(sim, net, "ADM", "BACKUP", 1400, 1400 * 8 / per, BULK, st["video"])
    # --- bulk: admin web browsing
    if prof["web_rate"] > 0:
        for _ in range(10):
            ReqResp(sim, net, "ADM", "EHR", prof["web_rate"] / 10, 400, 30000, BULK, st["web"],
                    timeout=1.0)
    return st


def profile(name, B, udp_frac=None):
    p = dict(file_bytes=1_000_000, think=1.0, pacs_dl=["ER", "ICU", "RAD"], pacs_ul=["RAD"],
             backup_flows=0, web_rate=10, udp_bps=0.05 * B)
    if name == "normal":
        pass
    elif name == "high":
        p.update(think=0.0, pacs_ul=["RAD", "RAD"], pacs_dl=["ER", "ICU", "RAD", "RAD"],
                 backup_flows=1, web_rate=20, udp_bps=1.1 * B)
    elif name == "limited":
        p.update(think=0.3, backup_flows=0, web_rate=4, udp_bps=0.6 * B,
                 file_bytes=500_000)
    elif name == "sweep":                 # moderate TCP mix, UDP load set by udp_frac
        p.update(think=0.5, udp_bps=udp_frac * B)
    else:
        raise ValueError(name)
    return p


def percentile(xs, q):
    if not xs:
        return float("nan")
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def run(qkind, scenario, seed=1, B=None, udp_frac=None, redundant=True, conv=0.25,
        fail=None, T=None):
    if B is None:
        B = 10e6 if scenario == "limited" else 100e6
    if T is None:
        T = 30.0 if fail else 12.0
    sim = Sim(T, warmup=2.0, seed=seed)
    net = build(sim, qkind, B, redundant, conv, fail)
    st = traffic(sim, net, B, profile(scenario, B, udp_frac))
    sim.run()

    dur = sim.stop_gen - sim.warm
    inj, drp = sum(sim.injected), sum(sim.dropped)
    a, pr, e = st["alarm"], st["probe"], st["ehr"]
    crit_tx = e.tx_all
    delivered_bytes = sum(s.bytes for s in st.values())
    ms = lambda v: v * 1000
    out = dict(
        disc=qkind, scenario=scenario, seed=seed,
        crit_delivery=100 * a.recv / max(a.sent, 1),
        crit_delay_ms=ms(statistics.mean(a.delays)) if a.delays else float("nan"),
        crit_p99_ms=ms(percentile(a.delays, 0.99)),
        crit_deadline=100 * sum(1 for d in a.delays if d <= 0.1) / max(a.sent, 1),
        loss_all=100 * drp / max(inj, 1),
        loss_crit=100 * sim.dropped[CRIT] / max(sim.injected[CRIT], 1),
        loss_med=100 * sim.dropped[MED] / max(sim.injected[MED], 1),
        loss_bulk=100 * sim.dropped[BULK] / max(sim.injected[BULK], 1),
        avail=100 * pr.recv / max(pr.sent, 1),
        crit_resp_ms=ms(statistics.mean(e.rt)) if e.rt else float("nan"),
        crit_resp_p95_ms=ms(percentile(e.rt, 0.95)),
        crit_tx_success=100 * e.tx_ok / max(crit_tx, 1),
        med_resp_ms=ms(statistics.mean(st["lis"].rt + st["pha"].rt)) if (st["lis"].rt or st["pha"].rt) else float("nan"),
        bulk_resp_ms=ms(statistics.mean(st["web"].rt)) if st["web"].rt else float("nan"),
        throughput_mbps=delivered_bytes * 8 / dur / 1e6,
        bulk_tput_mbps=(st["pacs"].bytes + st["backup"].bytes + st["video"].bytes) * 8 / dur / 1e6,
        util_pct=100 * max(net.links[("C1", "SRV")].busy_time, net.links[("SRV", "C1")].busy_time) / dur,
        file_time_s=statistics.mean(st["pacs"].files) if st["pacs"].files else float("nan"),
        injected=inj, dropped=drp,
    )
    if fail:
        t_f = fail[0]
        after = [t0 for (t0, d) in pr.recv_times if t0 > t_f]
        out["recovery_s"] = (min(after) - t_f) if after else float("nan")
    return out


if __name__ == "__main__":
    import json
    import sys
    sc = sys.argv[1] if len(sys.argv) > 1 else "high"
    for d in ("FIFO", "PQ", "WFQ", "PQ+WRED"):
        r = run(d, sc)
        print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}))
