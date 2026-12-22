"""Live-session post-route polish for the usb_c_3v3_breakout validation board.

Runs against an already built + autorouted WishBoard EDA session (latest run
under --home, or WISHBOARD_HOME). It is intentionally a small, reviewable
live-session script rather than generic auto-layout: it records the real
manual fixes discovered while validating this board.

  1. VBUS_5V: replace the autorouted top-layer branch that entered the USB-C
     body / mechanical slot with a bottom-layer path around the connector.
  2. GND: reroute SW1-4's GND branch off the top-layer diagonal through the
     switch body; use a bottom-layer path around the switch to the C4 GND via.
  3. Move designators off pads/outlines (upright), hide D1's upside-down
     attribute on the rot-180 LED and draw an upright "D1" silkscreen string.
  4. Add human-facing silkscreen labels (header pins, LED polarity, key, title).

Usage:
    python examples/usb_c_3v3_breakout/postroute_polish.py <wishboard_home>

Then re-run `wishboard lceda autoroute --mode keep`, `wishboard lceda evidence`,
and `wishboard lceda export` to record the final pass and screenshots.
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from wishboard.driver import LcedaDriver  # noqa: E402


def latest_run(home: pathlib.Path) -> pathlib.Path:
    runs = sorted((home / "runs").iterdir(), key=lambda p: p.name)
    if not runs:
        raise SystemExit(f"no runs under {home}")
    return runs[-1]


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: postroute_polish.py <wishboard_home>")
    home = pathlib.Path(sys.argv[1]).resolve()
    run = latest_run(home)
    state = json.loads((run / "state.json").read_text(encoding="utf-8"))
    sid = state["session_id"]

    d = LcedaDriver()
    tree = d.project_tree(sid)
    pcbs = list(tree.get("pcbs") or [])
    for b in tree.get("boards") or []:
        if b.get("pcb"):
            pcbs.append(b["pcb"])
    if not pcbs:
        raise SystemExit("PCB document not found")
    d.activate_document(sid, pcbs[0]["uuid"])

    js = r"""
const out = {ok:true, steps:[]};
try {
  const get = (x, m) => { try { return x['getState_' + m](); } catch (e) { return null; } };
  const near = (a, b, t = 2.6) => Math.abs(a - b) <= t;
  const sameSeg = (l, net, layer, x1, y1, x2, y2) => {
    if (get(l, 'Net') !== net || get(l, 'Layer') !== layer) return false;
    const ax = get(l, 'StartX'), ay = get(l, 'StartY'), bx = get(l, 'EndX'), by = get(l, 'EndY');
    return (near(ax, x1) && near(ay, y1) && near(bx, x2) && near(by, y2)) ||
           (near(ax, x2) && near(ay, y2) && near(bx, x1) && near(by, y1));
  };

  // 1) VBUS_5V: remove autorouted branch through J1 body/slot; route around on bottom.
  let lines = await eda.pcb_PrimitiveLine.getAll();
  const delVbus = [];
  for (const l of lines) {
    if (get(l, 'Net') !== 'VBUS_5V' || get(l, 'Layer') !== 1) continue;
    const x1 = get(l,'StartX'), y1 = get(l,'StartY'), x2 = get(l,'EndX'), y2 = get(l,'EndY');
    const verticalThroughSlot = Math.abs(x1 - 374.5) < 3 && Math.abs(x2 - 374.5) < 3 && Math.min(y1,y2) < -100 && Math.max(y1,y2) > -260;
    const diagFromBody = (Math.abs(x1 - 374.5) < 3 && Math.abs(y1 + 258.5) < 3) || (Math.abs(x2 - 374.5) < 3 && Math.abs(y2 + 258.5) < 3);
    if (verticalThroughSlot || diagFromBody) delVbus.push(get(l, 'PrimitiveId'));
  }
  if (delVbus.length) out.steps.push({deletedVbus: await eda.pcb_PrimitiveLine.delete(delVbus), count: delVbus.length});

  let hasVbusVia = false;
  for (const v of await eda.pcb_PrimitiveVia.getAll()) {
    if (Math.abs(get(v,'X') - 535.9) < 2 && Math.abs(get(v,'Y') + 420) < 2 && get(v,'Net') === 'VBUS_5V') hasVbusVia = true;
  }
  if (!hasVbusVia) {
    const v = await eda.pcb_PrimitiveVia.create('VBUS_5V', 535.9, -420.0, 12, 24);
    out.steps.push({vbusVia: v && v.getState_PrimitiveId ? v.getState_PrimitiveId() : !!v});
  }

  // 2) GND: remove top-layer diagonal through SW1 body + its dangling stub.
  lines = await eda.pcb_PrimitiveLine.getAll();
  const delGnd = [];
  for (const l of lines) {
    if (get(l, 'Net') !== 'GND' || get(l, 'Layer') !== 1) continue;
    const x1 = get(l,'StartX'), y1 = get(l,'StartY'), x2 = get(l,'EndX'), y2 = get(l,'EndY');
    const isDiag = (near(x1,1187.5) && near(y1,-888.5) && near(x2,963.1) && near(y2,-664.1)) ||
                   (near(x2,1187.5) && near(y2,-888.5) && near(x1,963.1) && near(y1,-664.1));
    const isStub = (near(x1,963.1) && near(y1,-664.1) && near(x2,963.1) && near(y2,-573.5)) ||
                   (near(x2,963.1) && near(y2,-664.1) && near(x1,963.1) && near(y1,-573.5));
    if (isDiag || isStub) delGnd.push(get(l, 'PrimitiveId'));
  }
  if (delGnd.length) out.steps.push({deletedGnd: await eda.pcb_PrimitiveLine.delete(delGnd), count: delGnd.length});

  // Add only missing replacement tracks (keeps the script safe to re-run).
  lines = await eda.pcb_PrimitiveLine.getAll();
  const ensureSeg = async (net, layer, x1, y1, x2, y2, width) => {
    const exists = (Array.isArray(lines) ? lines : [lines]).some(l => sameSeg(l, net, layer, x1, y1, x2, y2));
    if (exists) return 'exists';
    const l = await eda.pcb_PrimitiveLine.create(net, layer, x1, y1, x2, y2, width, false);
    return l && l.getState_PrimitiveId ? l.getState_PrimitiveId() : !!l;
  };
  const vbusSegs = [
    [374.486, -65.631, 374.486, -35],
    [374.486, -35, 520, -35],
    [520, -35, 520, -420.0],
    [520, -420.0, 535.9, -420.0],
  ];
  for (const s of vbusSegs) out.steps.push({vbusSeg: await ensureSeg('VBUS_5V', 2, s[0], s[1], s[2], s[3], 24)});

  const gndSegs = [
    [1188, -888.6, 1188, -945],
    [1188, -945, 870, -945],
    [870, -945, 870, -551.9],
    [870, -551.9, 884.3, -551.9],
  ];
  for (const s of gndSegs) out.steps.push({gndSeg: await ensureSeg('GND', 2, s[0], s[1], s[2], s[3], 16)});

  // 3) Designator silkscreen: final off-pad coordinates.
  const refPlacement = {
    J1:[55,-165], R1:[231,-560], R2:[349,-560],
    C1:[580,-620], C2:[670,-620], U1:[700,-335],
    C3:[828,-620], C4:[995,-490], R3:[1000,-255],
    D1:[1115,-365], R4:[980,-625], SW1:[1235,-800], J2:[1290,-45],
  };
  const compsRaw = await eda.pcb_PrimitiveComponent.get(await eda.pcb_PrimitiveComponent.getAllPrimitiveId());
  const comps = Array.isArray(compsRaw) ? compsRaw : [compsRaw];
  for (const c of comps) {
    const des = c.getState_Designator();
    if (!(des in refPlacement)) continue;
    const attrs = await eda.pcb_PrimitiveAttribute.getAll(c.getState_PrimitiveId());
    const ref = (Array.isArray(attrs) ? attrs : []).find(a => a.getState_Key() === 'Designator');
    if (!ref) continue;
    const [x, y] = refPlacement[des];
    if (des === 'D1') {
      // Rot-180 LED's designator renders upside down regardless of attr rotation in 4.1.128:
      // hide the attribute and draw an upright D1 below instead.
      await eda.pcb_PrimitiveAttribute.modify(ref.getState_PrimitiveId(), {x, y, rotation: 0, keyVisible: false, valueVisible: false});
    } else {
      await eda.pcb_PrimitiveAttribute.modify(ref.getState_PrimitiveId(), {x, y, rotation: 0});
    }
    out.steps.push({ref: des, x, y});
  }

  // 4) Human-facing silkscreen labels (layer 3), idempotent by text.
  const labels = [
    ['3V3', 1190, -180, 34, 5],
    ['GND', 1312, -180, 34, 5],
    ['BTN', 1425, -180, 34, 5],
    ['LED', 1115, -245, 34, 5],
    ['+',   1060, -250, 38, 6],
    ['KEY', 800,  -805, 34, 5],
    ['D1',  1115, -368, 45, 6],
    ['WishBoard v1.0', 250, -900, 58, 7],
    ['USB-C 5V -> 3V3', 250, -955, 34, 5],
  ];
  const stringsRaw = await eda.pcb_PrimitiveString.getAll();
  const existing = new Map();
  for (const s of (Array.isArray(stringsRaw) ? stringsRaw : [stringsRaw])) {
    const txt = get(s, 'Text') || get(s, 'Value');
    if (txt) existing.set(txt, s);
  }
  for (const [text, x, y, fs, lw] of labels) {
    if (existing.has(text)) {
      const s = existing.get(text);
      await eda.pcb_PrimitiveString.modify(get(s, 'PrimitiveId'), {x, y});
      out.steps.push({text, moved: true});
    } else {
      const s = await eda.pcb_PrimitiveString.create(3, x, y, text, 'default', fs, lw, 5, 0, false, 0, false, false);
      out.steps.push({text, id: s && s.getState_PrimitiveId ? s.getState_PrimitiveId() : !!s});
    }
  }
  await new Promise(r => setTimeout(r, 1200));
  const rep = await eda.pcb_Drc.checkDetailed({includeGroups: true});
  out.drc = {state: rep.state, totalCount: rep.totalCount, failedItems: rep.failedItems,
             groups: (rep.groups || []).filter(g => g.count > 0), violations: (rep.violations || []).slice(0, 5)};
} catch (e) {
  out.ok = false; out.error = String(e);
}
return out;
"""
    res = d._invoke(sid, js, timeout_ms=120000)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if not res.get("ok") or res.get("drc", {}).get("state") != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()