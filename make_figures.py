import os, json
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import pandas as pd

R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
F = os.path.join(os.path.dirname(os.path.abspath(__file__)), "figures")
COL = {"FIFO": "#c0392b", "PQ": "#1f6fb2", "WFQ": "#2e9e6b", "PQ+WRED": "#8e5bb5"}
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})

# ---------------------------------------------------------------- topology
def topology():
    fig, ax = plt.subplots(figsize=(13, 8.6))
    ax.set_xlim(0, 13); ax.set_ylim(0, 8.6); ax.axis("off")

    def box(x, y, w, h, txt, fc, fs=9, bold=False):
        ax.add_patch(FancyBboxPatch((x - w/2, y - h/2), w, h, boxstyle="round,pad=0.02,rounding_size=0.1",
                                    fc=fc, ec="#333", lw=1.3, zorder=3))
        ax.text(x, y, txt, ha="center", va="center", fontsize=fs, weight="bold" if bold else "normal", zorder=4)

    def line(a, b, **k):
        ax.plot([a[0], b[0]], [a[1], b[1]], zorder=1, **k)

    ax.text(6.5, 8.4, "Proposed small-hospital network: dual core, dual server-farm switches, one VLAN per department, QoS on every port",
            ha="center", fontsize=12, weight="bold")
    # servers (top), each dual-homed (NIC teaming) to both server-farm switches
    servers = ["ALARM\n(monitor alerts)", "EHR\n(patient records)", "LIS\n(lab / pharmacy)", "PACS\n(imaging)", "BACKUP\n+ CCTV store"]
    s1, s2 = (4.9, 6.6), (8.1, 6.6)
    for i, s in enumerate(servers):
        x = 2.2 + i * 2.15
        box(x, 7.7, 1.8, 0.7, s, "#fff3d9", fs=8)
        line((x - 0.1, 7.35), (s1[0] + (x - 6.5) * 0.18, 6.9), color="#999", lw=1.2)
        line((x + 0.1, 7.35), (s2[0] + (x - 6.5) * 0.18, 6.9), color="#bbb", lw=1.0, ls="--")
    box(*s1, 2.5, 0.6, "SRV1 server-farm switch\nVLAN100  10.10.100.0/28", "#fdebc8", fs=8, bold=True)
    box(*s2, 2.5, 0.6, "SRV2 server-farm switch\nstandby, same VLAN", "#fdf3df", fs=8, bold=True)
    line((6.15, 6.6), (6.85, 6.6), color="#d35400", lw=2)
    # cores
    c1, c2 = (4.4, 4.9), (8.6, 4.9)
    box(*c1, 2.5, 0.75, "C1  core L3 switch\nOSPF area 0, primary", "#cfe3f7", bold=True)
    box(*c2, 2.5, 0.75, "C2  core L3 switch\nOSPF area 0, standby", "#e6f0fa", bold=True)
    line((5.65, 4.9), (7.35, 4.9), color="#1f6fb2", lw=3)
    ax.text(6.5, 5.02, "C1-C2  1 Gbps", ha="center", fontsize=8, color="#1f6fb2")
    line((c1[0], 5.28), (s1[0], 6.3), color="#d35400", lw=3.2)                    # primary
    line((c2[0], 5.28), (s2[0], 6.3), color="#d35400", lw=2.2, ls="--")           # standby
    line((c1[0] + 0.3, 5.28), (s2[0] - 0.5, 6.3), color="#e59866", lw=1.4, ls="--")
    line((c2[0] - 0.3, 5.28), (s1[0] + 0.5, 6.3), color="#e59866", lw=1.4, ls="--")
    ax.text(4.3, 5.85, "C1-SRV1 100 Mbps\n(bottleneck, primary)", fontsize=8, color="#d35400", ha="right")
    ax.text(8.75, 5.85, "core-to-server-farm\nstandby links 100 Mbps", fontsize=8, color="#d35400", ha="left")
    ax.text(6.5, 6.68, "1 Gbps", fontsize=7, color="#d35400", ha="center")
    ax.text(1.6, 5.75, "failure tests:\nC1-SRV1 link cut,\nC1 switch down,\nSRV1 switch down", fontsize=8, color="#c0392b", ha="center")
    # firewall
    box(11.8, 4.9, 1.7, 0.75, "Firewall /\nISP router\n(not simulated)", "#eeeeee", fs=8)
    line((9.85, 4.9), (10.95, 4.9), color="#555", lw=2)
    # departments
    depts = [("ER", "VLAN10", "10.10.10.0/27", "6 vitals monitors\n4 workstations", "#fadbd8"),
             ("ICU", "VLAN20", "10.10.20.0/27", "8 vitals monitors\n4 workstations", "#fadbd8"),
             ("RAD", "VLAN30", "10.10.30.0/27", "3 modalities (CT/X-ray)\n3 viewers", "#e8daef"),
             ("LAB", "VLAN40", "10.10.40.0/28", "5 analyzers /\nworkstations", "#d5f5e3"),
             ("PHA", "VLAN50", "10.10.50.0/28", "4 workstations", "#d5f5e3"),
             ("ADM", "VLAN60", "10.10.60.0/26", "10 PCs, 2 CCTV\ncameras", "#e5e8e8")]
    for i, (n, v, ip, dev, fc) in enumerate(depts):
        x = 1.25 + i * 2.1
        box(x, 2.3, 1.85, 0.95, f"{n} access switch\n{v}\n{ip}", fc, fs=8, bold=True)
        box(x, 0.8, 1.85, 0.75, dev, "white", fs=8)
        line((x, 1.83), (x, 1.18), color="#777", lw=1.5)
        line((x - 0.12, 2.78), (4.4 + (x - 6.5) * 0.1, 4.52), color="#1f6fb2", lw=1.4)
        line((x + 0.12, 2.78), (8.6 + (x - 6.5) * 0.1, 4.52), color="#1f6fb2", lw=1.1, ls="--")
    ax.text(6.5, 3.45, "access uplinks 1 Gbps:  solid = primary (low OSPF cost)   dashed = standby (cost +5)",
            ha="center", fontsize=8.5, color="#333", bbox=dict(fc="white", ec="none", pad=1.5), zorder=5)
    ax.text(6.5, 0.1, "Link rates shown are the 'normal / high-traffic' case; in the limited-bandwidth case every rate is 10x lower.",
            ha="center", fontsize=8, color="#555")
    fig.savefig(os.path.join(F, "topology.png"), dpi=170, bbox_inches="tight")
    plt.close(fig)


# ----------------------------------------------------------------- results
def scenarios():
    s = pd.read_csv(os.path.join(R, "scenario.csv"))
    names = ["normal", "high", "limited"]
    labels = {"normal": "Normal\n(100 Mbps, ~30% load)", "high": "High traffic\n(100 Mbps, overload)",
              "limited": "Limited bandwidth\n(10 Mbps, overload)"}
    panels = [("crit_delivery", "Critical-message delivery ratio (%)", False, (0, 105)),
              ("crit_delay_ms", "Critical-message delay (ms, log)", True, None),
              ("crit_resp_ms", "Critical-app response time (ms, log)", True, None),
              ("loss_crit", "Critical packet loss (%)", False, None)]
    fig, axs = plt.subplots(2, 2, figsize=(11, 7.2))
    for ax, (col, title, log, yl) in zip(axs.flat, panels):
        for j, d in enumerate(COL):
            vals = [s[(s.scenario == n) & (s.disc == d)][col].iloc[0] for n in names]
            ax.bar([i + j * 0.2 - 0.3 for i in range(3)], vals, 0.2, label=d, color=COL[d])
        ax.set_xticks(range(3)); ax.set_xticklabels([labels[n] for n in names], fontsize=8)
        ax.set_title(title, fontsize=10)
        if log: ax.set_yscale("log")
        if yl: ax.set_ylim(*yl)
    axs[0, 0].legend(fontsize=8, ncol=2, loc="lower left")
    fig.tight_layout(); fig.savefig(os.path.join(F, "fig_scenarios.png"), dpi=160); plt.close(fig)


def sweep():
    w = pd.read_csv(os.path.join(R, "sweep.csv"))
    fig, axs = plt.subplots(1, 3, figsize=(14, 4.2))
    for d in COL:
        x = w[w.disc == d].sort_values("udp_frac")
        axs[0].plot(x.udp_frac * 100, x.crit_delivery, "o-", color=COL[d], label=d)
        axs[1].plot(x.udp_frac * 100, x.crit_delay_ms, "o-", color=COL[d], label=d)
        axs[2].plot(x.udp_frac * 100, x.crit_resp_ms, "o-", color=COL[d], label=d)
    axs[0].set_ylabel("Critical-message delivery ratio (%)"); axs[1].set_ylabel("Critical-message delay (ms)")
    axs[2].set_ylabel("Critical-app response time (ms)"); axs[2].set_yscale("log")
    for a in axs:
        a.set_xlabel("Background UDP video load (% of bottleneck capacity)"); a.grid(alpha=.3)
    axs[0].legend(fontsize=8)
    fig.suptitle("Effect of increasing congestion (plus TCP PACS transfers) on critical traffic", fontsize=11)
    fig.tight_layout(); fig.savefig(os.path.join(F, "fig_sweep.png"), dpi=160); plt.close(fig)


def failure():
    f = pd.read_csv(os.path.join(R, "failure.csv"))
    f = f[f.disc == "PQ"]
    names = list(f.topology)
    label = {"single-core": "Single core\n(core link cut)",
             "dual-core, BFD detection (50 ms x 3)": "Dual core, BFD\n(core link cut)",
             "dual-core, OSPF timers (1 s / 4 s)": "Dual core, OSPF\n1 s / 4 s timers\n(core link cut)",
             "dual-core, core switch C1 fails (BFD)": "Dual core, BFD\n(C1 switch fails)",
             "one server-farm switch, it fails": "One server-farm\nswitch\n(it fails)",
             "two server-farm switches, SRV1 fails (BFD)": "Two server-farm\nswitches\n(SRV1 fails)"}
    short = [label.get(n, n.replace(", ", "\n")) for n in names]
    # red = a single point of failure was hit, green = redundancy with fast detection, amber = slow timers
    cols = ["#c0392b" if ("single" in n or n.startswith("one")) else "#e6a23c" if "OSPF" in n else "#2e9e6b"
            for n in names]
    fig, axs = plt.subplots(1, 2, figsize=(14, 4.8))
    axs[0].bar(short, f.avail, color=cols)
    axs[0].set_ylabel("Measured availability in 27 s test window (%)"); axs[0].set_ylim(0, 105)
    for i, v in enumerate(f.avail): axs[0].text(i, v + 1, f"{v:.1f}%", ha="center")
    axs[1].bar(short, f.recovery_s, color=cols)
    axs[1].set_ylabel("Network recovery time (s)")
    for i, v in enumerate(f.recovery_s): axs[1].text(i, v + .1, f"{v:.2f} s", ha="center")
    for a in axs: a.tick_params(axis="x", labelsize=7.5)
    fig.suptitle("Failure at t=8 s, repaired at t=20 s (PQ policy, congested)", fontsize=11)
    fig.tight_layout(); fig.savefig(os.path.join(F, "fig_failure.png"), dpi=160); plt.close(fig)


def sockets():
    s = pd.read_csv(os.path.join(R, "socket_demo.csv"))
    fig, ax = plt.subplots(figsize=(6.5, 4))
    cl = ["critical", "medium", "bulk"]
    for j, m in enumerate(["fifo", "priority"]):
        v = [s[(s["mode"] == m) & (s.cls == c)].mean_ms.iloc[0] for c in cl]
        ax.bar([i + j * 0.38 - 0.19 for i in range(3)], v, 0.38, label=m.upper() if m == "fifo" else "Priority",
               color="#c0392b" if m == "fifo" else "#1f6fb2")
    ax.set_xticks(range(3)); ax.set_xticklabels(cl); ax.set_yscale("log"); ax.legend()
    ax.set_ylabel("Mean response time (ms, log)"); ax.set_title("Live socket server under bulk flood")
    fig.tight_layout(); fig.savefig(os.path.join(F, "fig_socket.png"), dpi=160); plt.close(fig)


if __name__ == "__main__":
    topology(); scenarios(); sweep(); failure(); sockets(); print("ok")
