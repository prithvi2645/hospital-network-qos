import os
import pandas as pd
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from pptx import Presentation
from pptx.util import Inches as PI, Pt as PP
from pptx.dml.color import RGBColor as PC

H = os.path.dirname(os.path.abspath(__file__))
R, F = os.path.join(H, "results"), os.path.join(H, "figures")
sc = pd.read_csv(os.path.join(R, "scenario.csv"))
fl = pd.read_csv(os.path.join(R, "failure.csv"))
so = pd.read_csv(os.path.join(R, "socket_demo.csv"))
DISCS = ["FIFO", "PQ", "WFQ", "PQ+WRED"]
SCN = {"normal": "Normal traffic (100 Mbps bottleneck)", "high": "High traffic / overload (100 Mbps)",
       "limited": "Limited bandwidth (10 Mbps)"}
v = lambda s, d, c: float(sc[(sc.scenario == s) & (sc.disc == d)][c].iloc[0])

# annual availability model (assumption-based)
LAMBDA, MTTR = 4, 4 * 3600
YEAR = 365 * 86400
def annual(down): return 100 * (1 - LAMBDA * down / YEAR)
ann = {"single": annual(MTTR), "tuned": annual(0.25), "slow": annual(3.0)}

# ------------------------------------------------------------------------- DOCX
d = Document()
st = d.styles["Normal"]; st.font.name = "Calibri"; st.font.size = Pt(10.5)
for s in d.sections:
    s.left_margin = s.right_margin = Inches(0.9); s.top_margin = s.bottom_margin = Inches(0.8)

def tbl(rows, header, widths=None, size=9):
    t = d.add_table(rows=1, cols=len(header)); t.style = "Light Grid Accent 1"
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]; c.text = ""
        r = c.paragraphs[0].add_run(h); r.bold = True; r.font.size = Pt(size)
    for row in rows:
        cells = t.add_row().cells
        for i, x in enumerate(row):
            cells[i].text = ""
            cells[i].paragraphs[0].add_run(str(x)).font.size = Pt(size)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths): row.cells[i].width = Inches(w)
    d.add_paragraph()

def bullets(items):
    for x in items: d.add_paragraph(x, style="List Bullet")

def fig(name, w=6.4, cap=None):
    d.add_picture(os.path.join(F, name), width=Inches(w))
    d.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    if cap:
        p = d.add_paragraph(cap); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.runs[0].italic = True; p.runs[0].font.size = Pt(9)

t = d.add_heading("Priority-Aware Network for a Small Hospital", 0)
d.add_paragraph("Computer Networks: Course Activity, Solving of Real World Problems\n"
                "Problem 4: reliable inter-department communication with priority for critical data during congestion\n"
                "SDG 3 (Good Health and Well-being), SDG 9 (Industry, Innovation and Infrastructure)")
d.add_paragraph("Student name / USN: ____________________        Section: ______        Date: ____________")

d.add_heading("1. Problem Understanding and Requirement Identification", 1)
d.add_paragraph("A small hospital depends on its network for patient safety. A vitals alarm that arrives late, or an "
                "emergency record query that times out, is a clinical risk. At the same time the same network carries "
                "heavy, delay-tolerant traffic such as medical images (PACS), backups and CCTV video. When these bulk "
                "flows saturate a link, a plain first-in-first-out network treats an alarm exactly like a CT scan. "
                "The task is to design a network that keeps departments reliably connected and protects critical data "
                "when the network is congested.")
d.add_heading("1.1 Users, devices and applications", 2)
tbl([["Emergency (ER)", "6 vitals monitors, 4 workstations", "Alarm streams (UDP), emergency EHR queries", "Critical"],
     ["ICU", "8 vitals monitors, 4 workstations", "Alarm streams (UDP), EHR queries", "Critical"],
     ["Radiology", "3 modalities (CT/X-ray), 3 viewers", "PACS image upload/download (TCP)", "Bulk"],
     ["Laboratory", "5 analyzers / workstations", "LIS transactions", "Medium"],
     ["Pharmacy", "4 workstations", "Dispensing / stock transactions", "Medium"],
     ["Administration", "10 PCs, 2 CCTV cameras", "Billing, web, CCTV video, backup", "Best effort / bulk"],
     ["Server farm", "ALARM, EHR, LIS, PACS, BACKUP", "Hosts all hospital services", "n/a"]],
    ["Department", "Devices (about 49 end devices)", "Applications", "Traffic class"], [1.1, 2.0, 2.5, 1.0])
d.add_heading("1.2 Technical constraints", 2)
bullets(["Bandwidth: the shared server-farm link is the bottleneck (100 Mbps in the main tests, 10 Mbps in the limited-bandwidth test).",
         "Network size: 6 departments, about 49 end devices and 5 servers: one building, no WAN routing inside the hospital.",
         "Traffic load: critical traffic is small (about 0.7 Mbps of alarms) but bulk traffic can exceed link capacity.",
         "Reliability: no single link failure may isolate a department from the servers.",
         "Cost: commodity managed switches only; QoS and OSPF are standard features, so no extra licences or hardware."])
d.add_heading("1.3 Expected outcomes", 2)
bullets(["Critical-message delivery ratio above 99.9% and delay below 10 ms, even when bulk traffic overloads the link.",
         "Critical application response time of a few milliseconds under congestion.",
         "Recovery from a core-link failure in under one second.",
         "Bulk traffic still served with the capacity left over (no starvation of the medium class)."])

d.add_heading("2. Network Design and Architecture", 1)
d.add_paragraph("The design is a collapsed-core, two-tier hierarchy. Every department has an access switch with its own "
                "VLAN and subnet. Each access switch is dual-homed to two layer-3 core switches (C1 primary, C2 standby). "
                "The servers sit behind a server-farm switch that is also dual-homed. Because every device in the path is "
                "duplicated, any single link or core-switch failure still leaves a path.")
fig("topology.png", 6.6, "Figure 1. Proposed hospital network architecture")
d.add_heading("2.1 Components and media", 2)
bullets(["Cat6 UTP (1 Gbps) for access links; fibre or Cat6A for core-to-core and core-to-server-farm links.",
         "6 access switches (one per department), 2 core L3 switches, 1 server-farm switch, 1 firewall/edge router.",
         "Medical devices and workstations attach to access ports; wireless is outside the scope of this study."])
d.add_heading("2.2 IP addressing and subnet allocation (VLSM from 10.10.0.0/16)", 2)
tbl([["ER", "10", "10.10.10.0/27", "255.255.255.224", "30", "10.10.10.1"],
     ["ICU", "20", "10.10.20.0/27", "255.255.255.224", "30", "10.10.20.1"],
     ["Radiology", "30", "10.10.30.0/27", "255.255.255.224", "30", "10.10.30.1"],
     ["Laboratory", "40", "10.10.40.0/28", "255.255.255.240", "14", "10.10.40.1"],
     ["Pharmacy", "50", "10.10.50.0/28", "255.255.255.240", "14", "10.10.50.1"],
     ["Administration", "60", "10.10.60.0/26", "255.255.255.192", "62", "10.10.60.1"],
     ["Server farm", "100", "10.10.100.0/28", "255.255.255.240", "14", "10.10.100.1"],
     ["Router links", "-", "10.10.255.0/24 split into /30s", "255.255.255.252", "2 each", "-"]],
    ["Segment", "VLAN", "Network", "Mask", "Usable hosts", "Gateway (HSRP/VRRP virtual)"], [1.1, 0.5, 1.5, 1.3, 0.8, 1.3])
d.add_heading("2.3 Switching, routing and QoS mechanisms", 2)
bullets(["Switching: IEEE 802.1Q VLANs separate departments and medical devices; RSTP (802.1w) at the access layer as a loop-protection safety net.",
         "Routing: OSPF (single area) between the core switches, with link costs set so C1 is preferred and C2 is a hot standby (access-uplink cost + 5). A first-hop redundancy protocol (HSRP/VRRP) gives hosts a virtual gateway.",
         "Classification and marking: devices or access ports mark DSCP; alarms and emergency EHR traffic = EF (46), laboratory/pharmacy = AF31, everything else = best effort. 802.1p CoS carries the class inside the LAN.",
         "Queueing: every switch port has three queues (critical / medium / bulk) with the policy under test."])

d.add_heading("3. Protocol Selection and Justification", 1)
tbl([["Data link", "Ethernet (IEEE 802.3), 802.1Q VLAN, 802.1p CoS, RSTP", "Switched full-duplex LAN, department isolation, class tagging, loop-free redundancy. CRC detects frame errors (error control)."],
     ["Network", "IPv4, OSPF, HSRP/VRRP, DSCP", "OSPF converges quickly and finds the next-best path when a link fails. DSCP gives per-hop priority without per-flow state."],
     ["Transport: alarms", "UDP", "Vitals samples arrive every 40 ms; a retransmitted old sample is useless, the next one replaces it. UDP avoids connection set-up and retransmission delay."],
     ["Transport: records, lab, imaging", "TCP", "Records and images must arrive complete and in order. TCP supplies ARQ error control, sliding-window flow control and AIMD congestion control."],
     ["Application", "HL7 / FHIR over HTTPS, DICOM (PACS), vendor alarm protocol, SNMP/syslog, DHCP, DNS", "Industry-standard healthcare protocols; SNMP/syslog support the availability monitoring."]],
    ["Layer", "Protocols", "Justification"], [1.2, 2.2, 3.4])
d.add_heading("3.1 Error, flow and congestion control", 2)
bullets(["Error control: CRC at layer 2, checksums at layers 3/4, TCP acknowledgements and retransmission. Alarms rely on the next periodic sample.",
         "Flow control: TCP receiver window (capped at 64 segments in the simulation).",
         "Congestion control at the end hosts: TCP slow start and AIMD, which is what reacts to the loss signals produced by the queues.",
         "Congestion control inside the network: per-class queues with a drop policy. Four queue disciplines were compared: FIFO (baseline), strict Priority (PQ), Weighted Fair Queueing by deficit round robin (WFQ, weights 50/30/20) and PQ with RED on the bulk class (PQ+WRED)."])

d.add_heading("4. Implementation and Simulation", 1)
d.add_paragraph("NS-2, NS-3 and Packet Tracer were not available in the environment, so I wrote a packet-level discrete-event "
                "simulator in Python (hospital_sim.py). The guidelines allow 'equivalent tools'. The simulator models "
                "every port as a transmitter with a queue, propagation delay and bandwidth; routing is Dijkstra over the "
                "links that are up, recomputed after a failure with a configurable OSPF convergence delay.")
d.add_heading("4.1 Simulation parameters", 2)
tbl([["Server-farm link rate", "100 Mbps (normal, high); 10 Mbps (limited)"],
     ["Access/core link rates", "10 x server-farm rate (1 Gbps / 100 Mbps); propagation delay 50 microseconds per link"],
     ["Queue size", "150 packets per port in total (FIFO: one queue; PQ/WFQ: 50 per class)"],
     ["Packet sizes", "Alarms 256 B at 25 packets/s per monitor (14 monitors); probes 64 B at 20/s per department; TCP segments 1500 B; CCTV UDP 1400 B"],
     ["Critical traffic", "14 alarm streams, 8 emergency EHR clients (2 queries/s, 400 B request, 6000 B response), availability probes"],
     ["Medium traffic", "Laboratory 5 clients x 5 transactions/s, pharmacy 4 clients x 3/s"],
     ["Bulk traffic", "PACS TCP transfers (1 MB files), backup TCP flow, 2 CCTV UDP streams, 10 admin web clients"],
     ["Run length", "12 s, first 2 s ignored (warm-up); failure runs 30 s; 3 random seeds per configuration, results averaged"]],
    ["Parameter", "Value"], [1.7, 5.1])
d.add_heading("4.2 Programs developed", 2)
bullets(["hospital_sim.py: the network simulator (queue disciplines, links, routing, UDP/TCP/request-response applications).",
         "run_experiments.py: runs all scenarios, the load sweep and the failure test in parallel and writes CSV/JSON results.",
         "hospital_server.py and socket_demo.py: socket programming. A TCP server that reads framed messages carrying a priority byte and serves them either first-come-first-served or highest priority first. The demo runs real clients on localhost against both modes.",
         "make_figures.py and make_docs.py: charts, the architecture diagram and this report."])
d.add_heading("4.3 Demonstration of communication between components", 2)
d.add_paragraph("In the simulation every flow crosses access switch, core switch, server-farm switch and server in both "
                "directions (requests, responses, TCP acknowledgements). In the socket demo, 31 clients connect to one server "
                "process (20 critical, 8 medium, 3 bulk clients) and each message is acknowledged back to its sender. "
                "Run python socket_demo.py to reproduce.")

d.add_heading("5. Performance Evaluation", 1)
d.add_heading("5.1 Metrics used", 2)
tbl([["Critical-message delivery ratio (%)", "Alarm datagrams received / sent"],
     ["Critical-message delivery delay (ms)", "Mean one-way delay of delivered alarm datagrams (99th percentile also recorded)"],
     ["Packet loss (%)", "All packets dropped in the network / all packets injected, inside the measurement window"],
     ["Network availability (%)", "Heartbeat probes (every department, 20/s) delivered / sent. In normal runs this measures path health; in the failure test it measures outage."],
     ["Average response time, critical applications (ms)", "Emergency EHR query: request sent until the last response packet arrives, including retries"]],
    ["Metric", "Definition"], [2.4, 4.4])
d.add_heading("5.2 Results under three operating conditions", 2)
rows = []
for s in ("normal", "high", "limited"):
    for dd in DISCS:
        rows.append([SCN[s] if dd == "FIFO" else "", dd,
                     f"{v(s,dd,'crit_delivery'):.2f}", f"{v(s,dd,'crit_delay_ms'):.2f}", f"{v(s,dd,'loss_all'):.2f}",
                     f"{v(s,dd,'avail'):.2f}", f"{v(s,dd,'crit_resp_ms'):.2f}"])
tbl(rows, ["Condition", "Queue policy", "Critical delivery (%)", "Critical delay (ms)", "Packet loss, all (%)",
           "Availability (%)", "Critical response (ms)"], [1.7, 0.8, 0.9, 0.9, 0.9, 0.9, 0.9], 8.5)
fig("fig_scenarios.png", 6.3, "Figure 2. Critical-traffic metrics for each queue policy and operating condition")
d.add_paragraph("Supporting metrics:")
rows = []
for s in ("normal", "high", "limited"):
    for dd in DISCS:
        rows.append([s, dd, f"{v(s,dd,'throughput_mbps'):.1f}", f"{v(s,dd,'util_pct'):.1f}",
                     f"{v(s,dd,'loss_crit'):.2f}", f"{v(s,dd,'loss_med'):.2f}", f"{v(s,dd,'loss_bulk'):.2f}",
                     f"{v(s,dd,'med_resp_ms'):.1f}", f"{v(s,dd,'crit_p99_ms'):.2f}"])
tbl(rows, ["Condition", "Policy", "Total tput (Mbps)*", "Bottleneck util (%)", "Loss critical (%)", "Loss medium (%)",
           "Loss bulk (%)", "Medium resp. (ms)", "Critical delay p99 (ms)"], None, 8)
d.add_paragraph("* Total throughput counts delivered payload in both directions across the whole network, so it can "
                "exceed the single-direction bottleneck rate. Utilization is the busier direction of the C1-SRV link.").runs[0].font.size = Pt(8.5)
d.add_heading("5.3 Effect of increasing load", 2)
d.add_paragraph("The background UDP video load was increased from 10% to 160% of the bottleneck capacity (TCP PACS "
                "transfers run throughout). FIFO holds up until about 90% load and then collapses; the three priority "
                "policies keep every critical message.")
fig("fig_sweep.png", 6.6, "Figure 3. Critical traffic versus offered background load")
d.add_heading("5.4 Reliability: core-link failure", 2)
d.add_paragraph("The C1-SRV link is cut at t = 8 s and repaired at t = 20 s, during congestion (PQ policy). Three designs are compared.")
pq = fl[fl.disc == "PQ"]
rows = [[r.topology, f"{r.avail:.2f}", f"{r.recovery_s:.2f}", f"{r.loss_crit:.2f}", f"{r.crit_tx_success:.1f}"] for r in pq.itertuples()]
tbl(rows, ["Design", "Availability in test window (%)", "Recovery time (s)", "Critical packet loss (%)", "Critical queries succeeded (%)"], [2.4, 1.2, 1.0, 1.1, 1.1], 8.5)
fig("fig_failure.png", 6.0, "Figure 4. Effect of redundancy and routing convergence time")
d.add_paragraph(f"Extrapolating to a year (assumption: {LAMBDA} core-link failures per year, 4-hour repair time for a "
                f"single-core network): single core {ann['single']:.3f}%, dual core with 0.25 s convergence {ann['tuned']:.6f}%, "
                f"dual core with 3 s convergence {ann['slow']:.5f}%. These annual figures come from this simple model, "
                "not from the simulation, and depend entirely on the assumed failure rate and repair time.")
d.add_heading("5.5 Socket-level measurement", 2)
rows = [[r.mode, r.cls, r.sent, r.answered, f"{r.delivery_pct}", r.mean_ms, r.p95_ms] for r in so.itertuples()]
tbl(rows, ["Server mode", "Class", "Sent", "Answered in test", "Answered (%)", "Mean ms", "p95 ms"], None, 8.5)
fig("fig_socket.png", 4.4, "Figure 5. Live socket server, FIFO versus priority service")
d.add_paragraph("The server was deliberately overloaded (offered work exceeded its service capacity). Under FIFO every class waits in "
                "the same backlog; with priority service critical messages are answered in about " + f"{so[(so['mode']=='priority')&(so.cls=='critical')].mean_ms.iloc[0]:.0f}" + " ms on average and none "
                "are lost, while the bulk class absorbs the delay. 'Answered' counts replies received before the test closed; "
                "unanswered messages were still queued, not lost, and on this host timer resolution adds several ms to each service time.")

d.add_heading("5.6 Observations and comparison of configurations", 2)
bullets([f"Under overload FIFO delivered only {v('high','FIFO','crit_delivery'):.1f}% of alarms with {v('high','FIFO','crit_delay_ms'):.1f} ms delay and {v('high','FIFO','loss_crit'):.1f}% critical loss. "
         f"All three priority policies delivered 100% at about {v('high','PQ','crit_delay_ms'):.2f} ms.",
         f"Emergency query response time fell from {v('high','FIFO','crit_resp_ms'):.0f} ms (FIFO) to {v('high','PQ','crit_resp_ms'):.2f} ms (PQ) under overload.",
         f"Under limited bandwidth FIFO still lost {v('limited','FIFO','loss_crit'):.2f}% of alarms and had a 99th-percentile delay of {v('limited','FIFO','crit_p99_ms'):.0f} ms; PQ kept it near {v('limited','PQ','crit_p99_ms'):.1f} ms.",
         "PQ and WFQ gave almost identical critical results. WFQ is slightly slower for critical traffic (the alarm queue waits for its turn in the round) but guarantees the other classes a minimum share. PQ risks starving lower classes if critical traffic ever floods, so critical traffic should be policed to a fixed rate in practice.",
         "Priority queueing is not free for bulk traffic. Bulk packet loss is a little higher than FIFO in the normal case (TCP probing into a smaller per-class buffer, about 2% loss) and bulk response time rises, because bulk now waits behind everything else. This is the intended trade.",
         "Adding RED on the bulk queue made TCP back off earlier and cut bulk queueing delay (admin web response 152 ms against 622 ms for PQ under overload) at the cost of some bulk throughput in the normal case.",
         "Redundancy matters more than the queue policy for availability: queueing cannot help when no path exists. A dual-core design restored service after 0.25 s; the single-core design was down until the repair."])
d.add_heading("5.7 Recommended configuration", 2)
d.add_paragraph("Dual-core topology, OSPF with tuned timers (or BFD) for sub-second failover, DSCP marking at the access edge, "
                "a strict-priority (low-latency) queue for critical traffic with a rate policer, weighted queues for medium "
                "and best-effort traffic, and RED on the best-effort queue.")

d.add_heading("6. Prior Art", 1)
d.add_paragraph("Existing building blocks: IEEE 802.1Q/802.1p, DiffServ (RFC 2474/2475), priority queueing, WFQ/CBWFQ/LLQ, "
                "RED/WRED, OSPF, HSRP/VRRP, standard three-tier hospital LAN designs with VLANs, and many published "
                "OPNET/NS-2 QoS studies for telemedicine and patient-monitoring traffic. What this work adds is a single "
                "reproducible study that combines the redundant topology, a four-way queue-policy comparison, load sweeps, "
                "a failure/availability test and a running socket-level priority server, scored on the five metrics set by the problem statement.")

d.add_heading("7. Limitations", 1)
bullets(["The simulator is custom Python, not NS-2/NS-3 or Packet Tracer, so numbers are not directly comparable with those tools.",
         "TCP is simplified (slow start and AIMD with per-packet retransmission timers, no fast retransmit or SACK details). Emergency EHR queries use application-level retries rather than a full TCP model.",
         "Department LANs and wireless are abstracted: end devices attach at the access-switch node. Host-to-switch links are not modelled.",
         "Rates are scaled (100 Mbps bottleneck, 10x faster uplinks) to keep the run time practical. Relative behaviour, not absolute rates, is what the study shows.",
         "Availability numbers are over a short test window; the yearly figures are an assumption-based model.",
         "Results are means over 2-3 random seeds; no confidence intervals were computed."])
d.add_heading("8. Mapping to Outcomes", 1)
d.add_paragraph("SDG 3: protects timely delivery of patient alarms and emergency records. SDG 9: resilient network "
                "infrastructure built from standard, affordable protocols. The work uses design, simulation, protocol "
                "analysis and experimentation (PO1, PO2, PO3, PO5, PO7, PSO1, PSO2).")
d.save(os.path.join(H, "Hospital_Network_Report.docx"))

# ------------------------------------------------------------------------- PPTX
prs = Presentation(); prs.slide_width = PI(13.333); prs.slide_height = PI(7.5)
NAVY, RED, BLUE = PC(0x1B, 0x2A, 0x41), PC(0xC0, 0x39, 0x2B), PC(0x1F, 0x6F, 0xB2)

def slide(title, sub=None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bar = s.shapes.add_shape(1, 0, 0, prs.slide_width, PI(0.9)); bar.fill.solid(); bar.fill.fore_color.rgb = NAVY; bar.line.fill.background()
    tb = s.shapes.add_textbox(PI(0.5), PI(0.12), PI(12.3), PI(0.7)).text_frame
    tb.text = title; tb.paragraphs[0].font.size = PP(28); tb.paragraphs[0].font.bold = True; tb.paragraphs[0].font.color.rgb = PC(255, 255, 255)
    return s

def text(s, x, y, w, h, items, size=18):
    tf = s.shapes.add_textbox(PI(x), PI(y), PI(w), PI(h)).text_frame; tf.word_wrap = True
    for i, it in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = it; p.font.size = PP(size); p.space_after = PP(8)

def pic(s, name, x, y, w=None, h=None):
    kw = {}
    if w: kw["width"] = PI(w)
    if h: kw["height"] = PI(h)
    s.shapes.add_picture(os.path.join(F, name), PI(x), PI(y), **kw)

s = prs.slides.add_slide(prs.slide_layouts[6])
bg = s.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height); bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
tf = s.shapes.add_textbox(PI(0.8), PI(2.3), PI(11.7), PI(3)).text_frame; tf.word_wrap = True
tf.text = "Priority-Aware Network for a Small Hospital"; tf.paragraphs[0].font.size = PP(44); tf.paragraphs[0].font.bold = True; tf.paragraphs[0].font.color.rgb = PC(255, 255, 255)
p = tf.add_paragraph(); p.text = "Computer Networks: Real World Problem 4  |  SDG 3, SDG 9"; p.font.size = PP(22); p.font.color.rgb = PC(0xCF, 0xE3, 0xF7)
p = tf.add_paragraph(); p.text = "Name / USN: ______________________"; p.font.size = PP(18); p.font.color.rgb = PC(0xCF, 0xE3, 0xF7)

s = slide("The problem")
text(s, 0.6, 1.3, 12, 5.5, ["A hospital network carries life-critical traffic (vitals alarms, emergency records) and heavy bulk traffic (CT images, backups, CCTV) on the same links.",
     "With plain FIFO queues, a CT upload delays an alarm. Under overload alarms are dropped.",
     "Goal: reliable communication between departments, with priority for critical data during congestion.",
     "Measured by: critical-message delivery ratio and delay, packet loss, network availability, critical-app response time."], 22)

s = slide("Prior art: what exists, what we add")
text(s, 0.6, 1.2, 6.0, 5.8, ["Already exists", "802.1Q VLAN, 802.1p CoS, DiffServ DSCP", "Priority queueing, WFQ/LLQ, RED/WRED", "OSPF, HSRP/VRRP, three-tier hospital LANs", "Many OPNET/NS-2 QoS papers on telemedicine traffic"], 19)
text(s, 6.9, 1.2, 6.0, 5.8, ["What this project adds", "One study: redundant topology + 4 queue policies + load sweep + failure test", "All 5 required metrics, measured", "Live socket-level priority server", "Reproducible code, open results"], 19)

s = slide("Architecture")
pic(s, "topology.png", 1.6, 1.0, h=6.3)

s = slide("Design and protocol choices")
text(s, 0.6, 1.2, 12.2, 5.8, ["Topology: 6 department VLANs, dual-homed to two L3 cores (C1 primary, C2 standby), server farm behind them.",
     "IP plan: VLSM from 10.10.0.0/16 (e.g. ER 10.10.10.0/27, ICU 10.10.20.0/27, Admin 10.10.60.0/26).",
     "L2: Ethernet, 802.1Q, 802.1p, RSTP.   L3: IPv4, OSPF, HSRP/VRRP, DSCP.",
     "L4: UDP for alarms (the next sample replaces a lost one), TCP for records and images (ARQ, window flow control, AIMD).",
     "Queue policy per port: critical / medium / bulk. Compared FIFO, PQ, WFQ, PQ+WRED."], 20)

s = slide("Simulation setup")
text(s, 0.6, 1.2, 12.2, 5.8, ["Custom Python packet-level discrete-event simulator (NS-3 equivalent); socket demo in real TCP.",
     "49 end devices: 14 alarm streams (UDP), 8 emergency EHR clients, lab and pharmacy, PACS TCP, CCTV UDP, backup.",
     "Three conditions: normal (about 30% load), high traffic overload (100 Mbps), limited bandwidth (10 Mbps).",
     "Plus a load sweep (10 to 160%) and a core-link failure test. 2 to 3 random seeds per point."], 20)

s = slide("Results: three operating conditions")
pic(s, "fig_scenarios.png", 2.2, 1.0, h=6.3)

s = slide("Results: increasing load")
pic(s, "fig_sweep.png", 0.5, 1.5, w=12.3)
text(s, 0.6, 5.9, 12, 1.4, [f"FIFO alarm delivery drops to {v('high','FIFO','crit_delivery'):.0f}% under overload; priority policies stay at 100% with delay near {v('high','PQ','crit_delay_ms'):.2f} ms."], 18)

s = slide("Results: link failure and redundancy")
pic(s, "fig_failure.png", 0.8, 1.2, w=11.7)

s = slide("Live socket demo: FIFO vs priority server")
pic(s, "fig_socket.png", 0.6, 1.3, w=6.4)
text(s, 7.3, 1.5, 5.6, 5, ["31 clients, server overloaded on purpose.", f"FIFO: critical mean {so[(so['mode']=='fifo')&(so.cls=='critical')].mean_ms.iloc[0]:.0f} ms, only {so[(so['mode']=='fifo')&(so.cls=='critical')].delivery_pct.iloc[0]:.0f}% answered in the window.", f"Priority: critical mean {so[(so['mode']=='priority')&(so.cls=='critical')].mean_ms.iloc[0]:.0f} ms, 100% answered.", "Bulk absorbs the delay, as intended."], 19)

s = slide("Conclusions")
text(s, 0.6, 1.2, 12.2, 5.8, [f"Priority queueing keeps critical alarms at 100% delivery and under 1 ms extra delay when FIFO drops to {v('high','FIFO','crit_delivery'):.0f}% under overload.",
     "WFQ matches PQ for critical traffic and protects other classes from starvation; RED helps bulk TCP.",
     "Redundant dual-core cut outage to 0.25 s; queue policy cannot help when no path exists.",
     "Recommended: dual core, DSCP marking, policed priority queue for critical, weighted queues for the rest, RED on best effort.",
     "Limits: custom simulator, simplified TCP, scaled rates, short windows."], 20)
prs.save(os.path.join(H, "Hospital_Network_Presentation.pptx"))
print("docs ok")
