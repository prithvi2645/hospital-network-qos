# Priority-Aware Network for a Small Hospital

Computer Networks course activity, **Problem 4**: design a network for a small hospital that provides reliable
communication between departments and gives priority to critical data during congestion (SDG 3, SDG 9).

![Architecture](figures/topology.png)

## What is in this repository

| Path | Purpose |
|---|---|
| `local_server.py`, `public/index.html`, `api/*.py` | Web console: live network view, KPI readouts, policy comparison, load sweep, socket test |
| `hospital_sim.py` | Packet-level discrete-event simulator (FIFO, strict priority, WFQ, priority + RED, OSPF-style failover, UDP/TCP/request-response apps) |
| `run_experiments.py` | Runs all scenarios, the load sweep and the link-failure test; writes `results/` |
| `hospital_server.py`, `socket_demo.py` | Socket programming: priority-aware TCP server and 31-client load test |
| `make_figures.py`, `make_docs.py` | Charts, architecture diagram, Word report and slide deck |
| `Hospital_Network_Report.docx` | Report following the five guideline sections, plus prior art and limitations |
| `Hospital_Network_Presentation.pptx` | Slide deck |
| `results/`, `figures/` | Measured results (CSV/JSON) and charts |

## Quick start

Requires Python 3.10+.

```bash
pip install matplotlib pandas python-docx python-pptx
python local_server.py                # console at http://localhost:8000
```

Other commands:

```bash
python hospital_sim.py high  # quick simulation, all four queue policies
python socket_demo.py        # live socket test, FIFO vs priority server
python run_experiments.py    # full experiment set (about 3 minutes)
python make_figures.py       # redraw charts and diagram
python make_docs.py          # rebuild report and slides from results/
```

## Design in brief

- Six department VLANs, dual-homed to two core switches (primary and standby), a server farm behind them, OSPF routing.
- Three traffic classes: critical (vitals alarms, emergency records), medium (lab, pharmacy), bulk (imaging, backup, video).
- Four queue policies compared on the five required metrics: critical-message delivery ratio and delay, packet loss, network availability, critical-application response time.

## Headline results (average of 3 runs)

| Condition | Policy | Critical delivery | Critical delay | Critical response |
|---|---|---|---|---|
| Overload, 100 Mbps | FIFO | 67.7% | 16.0 ms | 135 ms |
| Overload, 100 Mbps | Strict priority | 100% | 0.23 ms | 0.90 ms |
| Limited bandwidth, 10 Mbps | FIFO | 99.7% | 22.7 ms | 64 ms |
| Limited bandwidth, 10 Mbps | Strict priority | 100% | 0.90 ms | 6.9 ms |

A core-link failure is recovered in 0.25 s with the dual-core design; a single-core network stays down until repair.

## Limitations

- The simulator is custom Python, not NS-2/NS-3 or Packet Tracer, so numbers are not directly comparable with those tools.
- TCP is simplified; department LANs and wireless are abstracted; link rates are scaled for run time.
- Availability over a year is an assumption-based model, not a simulation output.
- Packet motion in the console is illustrative; its speed and drops are scaled from the measured results.
