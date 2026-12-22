"""Live-session post-route polish for the usb_c_3v3_breakout validation board.

Runs against an already built + autorouted WishBoard EDA session (latest run
under --home, or WISHBOARD_HOME). It is intentionally a small, reviewable
live-session script rather than generic auto-layout: it records the real
manual fixes discovered while validating this board.

  1. VBUS_5V: connect the isolated B4A9 USB-C VBUS pad via a short top stub
     + bottom-layer detour to a via on the C1 top-pad VBUS branch (new layout).
  2. GND: connect the right-side USB-C shield pins (pin3/pin4 + A1B12 GND) to
     the left shell pin1 via a bottom-layer perimeter detour; repair A1B12's
     slot-safe top path when R1/R2 are moved down for SMT/rework clearance;
     remove the autorouted top-layer GND trunk that crossed SW1's body and instead
     connect the right cluster on the bottom layer: via (870,-530) -> y=-530 ->
     x=1245 (right of the switch so the KEY label stays clear of copper) -> y=-950
     -> SW1-4, plus (870,-530) -> y=-30 -> x=1290 -> J2-2 from the north.
  3. Move designators off pads/outlines (upright); hide D1's upside-down attribute
     on the rot-180 LED and draw an upright "D1".
  4. Add human-facing silkscreen labels (header pins, LED polarity, key, title);
     the title block is centered in the lower-left open area, diagonally balancing SW1.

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
  const ensureVia = async (net, x, y, hole, dia) => {
    for (const v of await eda.pcb_PrimitiveVia.getAll()) {
      if (get(v, 'Net') === net && Math.abs(get(v, 'X') - x) < 2 && Math.abs(get(v, 'Y') - y) < 2) return 'exists';
    }
    const v = await eda.pcb_PrimitiveVia.create(net, x, y, hole, dia);
    return v && v.getState_PrimitiveId ? v.getState_PrimitiveId() : !!v;
  };
  const ensureSeg = async (net, layer, x1, y1, x2, y2, width) => {
    const lines = await eda.pcb_PrimitiveLine.getAll();
    const exists = (Array.isArray(lines) ? lines : [lines]).some(l => sameSeg(l, net, layer, x1, y1, x2, y2));
    if (exists) return 'exists';
    const l = await eda.pcb_PrimitiveLine.create(net, layer, x1, y1, x2, y2, width, false);
    return l && l.getState_PrimitiveId ? l.getState_PrimitiveId() : !!l;
  };

  // 1) VBUS_5V: isolated B4A9 USB-C pad (185.5,-262.4) -> via -> bottom -> via near C1 top pad.
  out.steps.push({vbusVia1: await ensureVia('VBUS_5V', 185.5, -300.0, 12, 24)});
  out.steps.push({vbusVia2: await ensureVia('VBUS_5V', 555.0, -450.6, 12, 24)});
  const vbusSegs = [
    [1, 185.5, -262.4, 185.5, -300.0, 24],
    [2, 185.5, -300.0, 185.5, -470.0, 24],
    [2, 185.5, -470.0, 555.0, -470.0, 24],
    [2, 555.0, -470.0, 555.0, -450.6, 24],
    [1, 515.0, -450.6, 555.0, -450.6, 24],
  ];
  for (const s of vbusSegs) out.steps.push({vbusSeg: await ensureSeg('VBUS_5V', s[0], s[1], s[2], s[3], s[4], s[5])});

  // 2) GND: remove the autorouted top-layer GND trunk that crossed SW1's body.
  const delGnd = [];
  for (const l of await eda.pcb_PrimitiveLine.getAll()) {
    if (get(l, 'Net') !== 'GND' || get(l, 'Layer') !== 1) continue;
    const x1 = get(l,'StartX'), y1 = get(l,'StartY'), x2 = get(l,'EndX'), y2 = get(l,'EndY');
    const pairs = [
      [1188.0, -888.6, 1187.5, -888.4],
      [1163.9, -299.8, 1138.3, -325.4],
      [1138.3, -325.4, 1138.3, -835.2],
      [1138.3, -835.2, 1136.3, -837.2],
      [1187.5, -888.4, 1136.3, -837.2],
      [1136.3, -837.2, 919.8, -620.7],
      [919.8, -620.7, 919.8, -530.1],
      // right shell GND branch that crossed the connector Slot Region (R1/R2 moved for SMT clearance)
      [451.3, -187.6, 431.6, -187.6],
      [431.6, -187.6, 408.0, -211.2],
      [408.0, -211.2, 408.0, -258.5],
      [408.0, -258.5, 406.0, -260.4],
    ];
    for (const p of pairs) {
      if ((near(x1,p[0]) && near(y1,p[1]) && near(x2,p[2]) && near(y2,p[3])) ||
          (near(x2,p[0]) && near(y2,p[1]) && near(x1,p[2]) && near(y1,p[3]))) {
        delGnd.push(get(l, 'PrimitiveId'));
        break;
      }
    }
  }
  if (delGnd.length) out.steps.push({deletedGnd: await eda.pcb_PrimitiveLine.delete(delGnd), count: delGnd.length});

  // Remove earlier bottom-layer approaches that crossed the J2-3 BTN trace, if present.
  const delGnd2 = [];
  for (const l of await eda.pcb_PrimitiveLine.getAll()) {
    if (get(l, 'Net') !== 'GND' || get(l, 'Layer') !== 2) continue;
    const x1 = get(l,'StartX'), y1 = get(l,'StartY'), x2 = get(l,'EndX'), y2 = get(l,'EndY');
    const oldBottom = [
      [1460.0, -955.0, 1460.0, -160.0],
      [1460.0, -160.0, 1290.0, -160.0],
      [1290.0, -160.0, 1290.0, -100.0],
      // home18 rectangular-outline trunk (outside the L-shaped board below y=-720)
      [1188.0, -955.0, 1460.0, -955.0],
      [1460.0, -955.0, 1460.0, -30.0],
      [1460.0, -30.0, 1290.0, -30.0],
      [1290.0, -30.0, 1290.0, -100.0],
    // previous L-shape trunk that ran through the KEY label in the key lobe
      [870.0, -530.0, 870.0, -950.0],
      [870.0, -950.0, 1188.0, -950.0],
    ];
    for (const p of oldBottom) {
      if ((near(x1,p[0]) && near(y1,p[1]) && near(x2,p[2]) && near(y2,p[3])) ||
          (near(x2,p[0]) && near(y2,p[1]) && near(x1,p[2]) && near(y1,p[3]))) {
        delGnd2.push(get(l, 'PrimitiveId'));
        break;
      }
    }
  }
  if (delGnd2.length) out.steps.push({deletedGndBottom: await eda.pcb_PrimitiveLine.delete(delGnd2), count: delGnd2.length});

  // Bottom-layer GND trunk for the L-shaped outline:
  //  - via on C3/C4 GND top trace (870,-530) -> right along the main strip -> down the
  //    right edge of the key lobe (x=1245) -> under SW1 -> SW1-4. Keeps the KEY label
  //    and the left side of the switch clear of copper.
  //  - up inside the main strip x=870 -> across the top y=-30 -> down into J2-2 (THT
  //    from north, above/left of the J2-3 BTN diagonal on the bottom layer).
  out.steps.push({gndVia: await ensureVia('GND', 870.0, -530.0, 12, 24)});
  const gndSegs = [
    [870.0, -530.0, 1245.0, -530.0, 16],
    [1245.0, -530.0, 1245.0, -950.0, 16],
    [1245.0, -950.0, 1188.0, -950.0, 16],
    [1188.0, -888.6, 1188.0, -950.0, 16],
    [870.0, -530.0, 870.0, -30.0, 16],
    [870.0, -30.0, 1290.0, -30.0, 16],
    [1290.0, -30.0, 1290.0, -100.0, 16],
  ];
  for (const s of gndSegs) out.steps.push({gndSeg: await ensureSeg('GND', 2, s[0], s[1], s[2], s[3], s[4])});

  // Connect A1B12 GND down around the connector outline to the right shell pin4
  // (same slot-safe path as the previous layout; avoids Slot Region clearance on x=408).
  const shellTopSegs = [
    [405.98, -262.4, 406.0, -266.3, 16],
    [406.0, -266.3, 417.8, -278.1, 16],
    [417.8, -278.1, 449.3, -278.1, 16],
    [449.3, -278.1, 451.3, -276.2, 16],
    [451.3, -276.2, 451.3, -232.9, 16],
  ];
  for (const s of shellTopSegs) out.steps.push({shellTopSeg: await ensureSeg('GND', 1, s[0], s[1], s[2], s[3], s[4])});

  // USB-C right-side shield cluster (shell pin3/pin4 + A1B12 GND) -> bottom detour
  // to left-side shell pin1 (TH), which is already tied into the GND trunk.
  const shellSegs = [
    [450.3, -232.2, 480.0, -232.2, 16],
    [480.0, -232.2, 480.0, -25.0, 16],
    [480.0, -25.0, 75.0, -25.0, 16],
    [75.0, -25.0, 75.0, -232.2, 16],
    [75.0, -232.2, 109.7, -232.2, 16],
  ];
  for (const s of shellSegs) out.steps.push({shellSeg: await ensureSeg('GND', 2, s[0], s[1], s[2], s[3], s[4])});

  // 3) Designator silkscreen: final off-pad coordinates.
  const refPlacement = {
    J1:[62,-165], R1:[231,-530], R2:[349,-530],
    C1:[515,-620], C2:[605,-620], U1:[710,-330],
    C3:[920,-620], C4:[830,-620], R3:[990,-255],
    D1:[1135,-368], R4:[1040,-568], SW1:[1110,-665], J2:[1290,-45],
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
    if (des === 'D1' || des === 'J1') {
      // Rot-180 parts' designators render upside down regardless of attr rotation in 4.1.128:
      // hide the attribute and draw an upright string instead.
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
    ['LED', 1135, -245, 34, 5],
    ['+',   1080, -250, 38, 6],
    ['KEY', 870,  -805, 34, 5],
    ['D1',  1135, -368, 45, 6],
    ['J1',  62,   -165, 38, 5],
    ['WishBoard v1.0', 300, -790, 58, 7],
    ['USB-C 5V -> 3V3', 300, -845, 34, 5],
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
             groups: (rep.groups || []).filter(g => g.count > 0), violations: (rep.violations || []).slice(0, 8)};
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