"""
Small-hospital network simulator (packet-level, discrete-event).

Problem 4 (Computer Networks): design a network for a small hospital that gives
priority to critical data during congestion.

Models: dual-core topology with dual server-farm switches, per-port queue disciplines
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


class Adjacency:
    """OSPF/BFD-style neighbour liveness on one physical link.

    Each side sends a hello every `hello` s. A neighbour is declared dead when no hello has
    arrived for `dead` s; it is declared alive again on the first hello after a repair. Either
    change triggers an SPF run. Routing therefore only learns about a failure through missed
    hellos, so the outage length is an outcome of the timers, not a fixed input.
    Hellos are control-plane traffic (DSCP CS6) and are assumed never to be delayed by data queues.
    """

    def __init__(self, sim, net, a, b, prop):
        self.sim, self.net, self.a, self.b, self.prop = sim, net, a, b, prop
        self.up = True                  # what routing believes
        self.last = 0.0                 # arrival time of the newest hello
        sim.at(sim.rng.random() * net.hello, self.tick)

    def tick(self):
        s = self.sim
        if self.net.links[(self.a, self.b)].up:
            s.after(self.prop, self.hello_rx)
        s.after(self.net.hello, self.tick)

    def hello_rx(self):
        s = self.sim
        if not self.net.links[(self.a, self.b)].up:
            return
        self.last = s.now
        if not self.up:
            self.up = True
            self.net.schedule_spf()
        s.after(self.net.dead, self.dead_check, self.last)

    def dead_check(self, stamp):
        if self.up and self.last == stamp:
            self.up = False
            self.net.schedule_spf()


class Network:
    def __init__(self, sim, hello=0.05, dead=0.15, spf=0.05):
        self.sim = sim
        self.links = {}          # (a,b) -> Link
        self.adj = {}            # a -> {b: cost}
        self.routes = {}
        self.hello, self.dead, self.spf = hello, dead, spf
        self.adjs = {}           # (a,b) and (b,a) -> shared Adjacency
        self.spf_pending = False

    def add(self, a, b, bw, prop, qkind, cost):
        for x, y in ((a, b), (b, a)):
            self.links[(x, y)] = Link(self.sim, self, x, y, bw, prop, qkind)
            self.adj.setdefault(x, {})[y] = cost
        adj = Adjacency(self.sim, self, a, b, prop)
        self.adjs[(a, b)] = self.adjs[(b, a)] = adj

    def schedule_spf(self):
        """LSA flooding + SPF run; several changes at once (a switch dying) share one run."""
        if not self.spf_pending:
            self.spf_pending = True
            self.sim.after(self.spf, self._spf)

    def _spf(self):
        self.spf_pending = False
        self.compute_routes()

    def reachable(self, a, b):
        """True if the installed forwarding path from a to b exists and every hop is physically up."""
        node = a
        for _ in range(len(self.adj)):
            if node == b:
                return True
            nh = self.routes.get(node, {}).get(b)
            if nh is None or not self.links[(node, nh)].up:
                return False
            node = nh
        return False

    def compute_routes(self):
        """Dijkstra from every node over adjacencies that routing currently believes are up."""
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
                    if not self.adjs[(u, v)].up:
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

    def set_node(self, n, up):
        """Whole switch fails or comes back: every link attached to it goes down or up."""
        for b in list(self.adj.get(n, {})):
            self.set_link(n, b, up)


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
        self.txs = []              # measured request/response transactions (dicts)
        self.giveup = None         # seconds after which a client abandons a transaction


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
        # attempts at 0, t, 3t, ...; the client gives up when the last attempt times out
        stats.giveup = timeout * tries * (tries + 1) / 2
        sim.at(sim.rng.expovariate(rate), self.new_tx)

    def new_tx(self):
        s = self.sim
        if s.now >= s.stop_gen:
            return
        tx = {"t0": s.now, "got": set(), "done": False, "try": 0, "meas": s.measuring()}
        if tx["meas"]:
            self.st.tx_all += 1
            self.st.txs.append(tx)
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
                tx["rt"] = rt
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
        self.fid = 0
        sim.at(sim.rng.random() * 0.2, self.new_file)

    def new_file(self):
        s = self.sim
        if s.now >= s.stop_gen:
            return
        self.t_start = s.now
        self.meas = s.measuring()
        self.fid += 1
        self.rcvd = set()       # receiver side: segments of this file already delivered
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
        p = Packet(s, self.snd, self.rcv, self.MSS, BULK, self.on_data, (self.fid, seq))
        self.net.send(p)
        s.after(self.rto, self.timeout, self.fid, seq, tok)

    def on_data(self, p):
        fid, seq = p.info
        if fid != self.fid:
            return              # straggler from a finished file
        if p.meas and seq not in self.rcvd:
            self.st.bytes += p.size     # goodput: count each segment once
        self.rcvd.add(seq)
        a = Packet(self.sim, self.rcv, self.snd, 64, BULK, self.on_ack, (fid, seq))
        self.net.send(a)

    def on_ack(self, p):
        fid, seq = p.info
        if fid != self.fid:
            return              # late ACK for an earlier file must not ack this one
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

    def timeout(self, fid, seq, tok):
        if fid != self.fid:
            return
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


DETECT = {   # failure-detection timer presets: hello interval, dead interval, SPF/flooding delay (s)
    "bfd": dict(hello=0.05, dead=0.15, spf=0.05),     # BFD-style 50 ms x 3
    "ospf-fast": dict(hello=1.0, dead=4.0, spf=0.2),  # tuned OSPF timers (1 s / 4 s)
}
SERVERS = ["ALARM", "EHR", "LIS", "PACS", "BACKUP"]


def build(sim, qkind, B, redundant=True, detect="bfd", fail=None, fail_what="link", dual_srv=None):
    """Hospital topology. B = server-farm link rate (bps); uplinks/core are 10x B.

    redundant: dual core (C1 primary, C2 standby) with every access switch dual-homed.
    dual_srv:  second server-farm switch SRV2 (defaults to `redundant`). Every server is dual-homed
               (NIC teaming) to SRV and SRV2, and both cores link to both server-farm switches.
               All standby links carry a higher OSPF cost, so they stay idle until a failure.
    fail=(t_fail, t_repair); fail_what = "link" cuts C1-SRV, "core" takes switch C1 down,
    "srv" takes the primary server-farm switch SRV down."""
    if dual_srv is None:
        dual_srv = redundant
    net = Network(sim, **DETECT[detect])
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
    for srv in SERVERS:
        net.add("SRV", srv, U, prop, qkind, cu)
    if dual_srv:
        if redundant:
            net.add("C2", "SRV2", B, prop, qkind, cb + pen)
        net.add("C1", "SRV2", B, prop, qkind, cb + pen)
        net.add("SRV", "SRV2", U, prop, qkind, cu)          # inter-switch link in the server farm
        for srv in SERVERS:
            net.add("SRV2", srv, U, prop, qkind, cu + pen)  # standby server NIC
    net.compute_routes()
    if fail:
        t_f, t_r = fail
        if fail_what == "link":
            sim.at(t_f, net.set_link, "C1", "SRV", False)
            sim.at(t_r, net.set_link, "C1", "SRV", True)
        elif fail_what == "core":
            sim.at(t_f, net.set_node, "C1", False)
            sim.at(t_r, net.set_node, "C1", True)
        elif fail_what == "srv":
            sim.at(t_f, net.set_node, "SRV", False)
            sim.at(t_r, net.set_node, "SRV", True)
        else:
            raise ValueError(fail_what)
        # routing reacts only when the adjacencies notice missed / resumed hellos
    return net


class Reach:
    """Samples, every `dt` s of the measurement window, whether each department has a working
    forwarding path to and from each server. Availability = share of (sample, dept, server) that
    were reachable both ways. Congestion does not count as downtime; only missing paths do."""

    def __init__(self, sim, net, dt=0.01):
        self.sim, self.net, self.dt = sim, net, dt
        self.ok = self.total = 0
        sim.at(sim.warm, self.sample)

    def sample(self):
        s = self.sim
        if s.now >= s.stop_gen:
            return
        for d in DEPTS:
            for v in SERVERS:
                self.total += 1
                if self.net.reachable(d, v) and self.net.reachable(v, d):
                    self.ok += 1
        s.after(self.dt, self.sample)

    def pct(self):
        return 100 * self.ok / max(self.total, 1)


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
    if udp_frac is not None and name != "sweep":   # custom background video load (live console)
        p["udp_bps"] = udp_frac * B
    return p


def percentile(xs, q):
    if not xs:
        return float("nan")
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def response_stats(st):
    """Response times for a request/response app. Transactions the client abandoned count at the
    give-up time (the time the clinician actually waited). Transactions still pending when the
    run ends, before their give-up time, are excluded. Returns (all_mean, ok_mean, p95, success%)."""
    ok = list(st.rt)
    failed = [t for t in st.txs if "rt" not in t and t["t0"] + st.giveup <= st.end]
    every = ok + [st.giveup] * len(failed)
    n = len(every)
    return (statistics.mean(every) if every else float("nan"),
            statistics.mean(ok) if ok else float("nan"),
            percentile(every, 0.95),
            100 * len(ok) / n if n else float("nan"))


def run(qkind, scenario, seed=1, B=None, udp_frac=None, redundant=True, detect="bfd",
        fail=None, fail_what="link", dual_srv=None, T=None):
    if B is None:
        B = 10e6 if scenario == "limited" else 100e6
    if T is None:
        T = 30.0 if fail else 12.0
    sim = Sim(T, warmup=2.0, seed=seed)
    net = build(sim, qkind, B, redundant, detect, fail, fail_what, dual_srv)
    reach = Reach(sim, net)
    st = traffic(sim, net, B, profile(scenario, B, udp_frac))
    sim.run()
    for x in st.values():
        x.end = sim.T

    dur = sim.stop_gen - sim.warm
    inj, drp = sum(sim.injected), sum(sim.dropped)
    a, pr, e = st["alarm"], st["probe"], st["ehr"]
    resp, resp_ok, resp_p95, tx_ok = response_stats(e)
    lp = [st["lis"], st["pha"]]
    med_n = sum(len(x.rt) for x in lp)
    delivered_bytes = sum(s.bytes for s in st.values())
    ms = lambda v: v * 1000
    out = dict(
        disc=qkind, scenario=scenario, seed=seed,
        crit_delivery=100 * a.recv / max(a.sent, 1),
        crit_delay_ms=ms(statistics.mean(a.delays)) if a.delays else float("nan"),
        crit_p99_ms=ms(percentile(a.delays, 0.99)),
        crit_deadline=100 * sum(1 for d in a.delays if d <= 0.1) / max(a.sent, 1),
        # packet loss counts every packet on the wire: data, ACKs, retransmissions, retried requests
        loss_all=100 * drp / max(inj, 1),
        loss_crit=100 * sim.dropped[CRIT] / max(sim.injected[CRIT], 1),
        loss_med=100 * sim.dropped[MED] / max(sim.injected[MED], 1),
        loss_bulk=100 * sim.dropped[BULK] / max(sim.injected[BULK], 1),
        avail=reach.pct(),
        hb_delivery=100 * pr.recv / max(pr.sent, 1),
        crit_resp_ms=ms(resp),
        crit_resp_ok_ms=ms(resp_ok),
        crit_resp_p95_ms=ms(resp_p95),
        crit_tx_success=tx_ok,
        med_resp_ms=ms(sum(sum(x.rt) for x in lp) / med_n) if med_n else float("nan"),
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
