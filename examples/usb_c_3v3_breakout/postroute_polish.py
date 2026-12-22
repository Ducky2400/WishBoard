"""Live-session post-route polish for the usb_c_3v3_breakout validation board (v3).

Runs against an already built + autorouted WishBoard EDA session (latest run
under <home>).  The board now carries a bottom-layer GND copper pour and two
NPTH M2 mounting holes from the IR (see gen_board_ir.py).  The autorouter is
used only for the signal nets it is good at; the manual, reviewable fixes kept
here are:

  1. Strip every autorouted GND track/via and rely on the bottom GND plane.
     Top SMD GND pads get short stubs + vias into the plane; the two rear
     USB-C shell slots are tied on the bottom layer to their front shell pins
     (the pour connects the front pair but not the rear slot pads).
  2. Rebuild the USB-C VBUS_5V feed deterministically on the top layer:
     R1(CC1) and R2(CC2) sit under their real J1 CC pins (no crossed CC
     routes).  The right VBUS pad drops and turns 45 deg straight into C1
     pad1; the left VBUS pad goes down/around the outside of R2/R1 with two
     45 deg corners and joins the same trunk at C1 pad1.  Then C1/C2/U1.
  3. Set divergent thermal-relief (heatWelding) on GND through-hole pads so
     the connector/switch pins can be hand-soldered without sinking into the
     plane.
  4. Upright designators off pads/outlines and human silkscreen labels
     (header pins, LED polarity, KEY, title block, M2 hole marks).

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
  const arr = x => Array.isArray(x) ? x : (x ? [x] : []);
  const ensureVia = async (net, x, y, hole, dia) => {
    for (const v of arr(await eda.pcb_PrimitiveVia.getAll())) {
      if (get(v, 'Net') === net && Math.abs(get(v, 'X') - x) < 2 && Math.abs(get(v, 'Y') - y) < 2) return 'exists';
    }
    const v = await eda.pcb_PrimitiveVia.create(net, x, y, hole, dia);
    return v && v.getState_PrimitiveId ? v.getState_PrimitiveId() : !!v;
  };
  const ensureSeg = async (net, layer, x1, y1, x2, y2, width) => {
    const l = await eda.pcb_PrimitiveLine.create(net, layer, x1, y1, x2, y2, width, false);
    return l && l.getState_PrimitiveId ? l.getState_PrimitiveId() : !!l;
  };

  // 0) Remove all autorouted / previous GND + VBUS_5V copper; we rebuild them below.
  const delLines = [], delVias = [];
  for (const l of arr(await eda.pcb_PrimitiveLine.getAll())) {
    const net = get(l, 'Net');
    if (net === 'GND' || net === 'VBUS_5V') delLines.push(get(l, 'PrimitiveId'));
  }
  if (delLines.length) await eda.pcb_PrimitiveLine.delete(delLines);
  for (const v of arr(await eda.pcb_PrimitiveVia.getAll())) {
    const net = get(v, 'Net');
    if (net === 'GND' || net === 'VBUS_5V') delVias.push(get(v, 'PrimitiveId'));
  }
  if (delVias.length) await eda.pcb_PrimitiveVia.delete(delVias);
  out.steps.push({stage: 'strip', lines: delLines.length, vias: delVias.length});

  // 1) VBUS_5V: keep power entirely on top so the bottom GND plane stays unbroken.
  //    B4A9 (left pad): down outside R2 -> below R2/R1 -> 45 deg into (435,-420.63).
  //    A4B9 (right pad): down beside R1 -> 45 deg into the same node, then C1 pad1.
  //    Then C1 -> C2 -> U1 pin3 on top.
  const vbusSegs = [
    // Left VBUS (B4A9) -> down outside R2 -> around the bottom -> 45 deg into C1 pad1.
    [1, 185.50, -262.40, 185.50, -458.00, 24],
    [1, 185.50, -458.00, 205.00, -477.50, 24],
    [1, 205.00, -477.50, 378.13, -477.50, 24],
    [1, 378.13, -477.50, 435.00, -420.63, 24],
    // Right VBUS (A4B9) -> straight down beside R1/C1 -> 45 deg -> shared trunk.
    [1, 374.49, -262.40, 374.49, -360.12, 24],
    [1, 374.49, -360.12, 435.00, -420.63, 24],
    [1, 435.00, -420.63, 500.00, -420.63, 24],
    // C1 pad1 -> C2 pad1 -> U1 pin3 (verified top-layer feed).
    [1, 500.00, -420.63, 500.47, -419.88, 24],
    [1, 500.47, -419.88, 531.97, -419.88, 24],
    [1, 531.97, -419.88, 543.78, -431.69, 24],
    [1, 543.78, -431.69, 589.06, -431.69, 24],
    [1, 589.06, -431.69, 590.00, -432.44, 24],
    [1, 589.06, -431.69, 610.71, -453.34, 24],
    [1, 610.71, -453.34, 616.62, -453.34, 24],
    [1, 616.62, -453.34, 622.52, -459.24, 24],
    [1, 622.52, -459.24, 667.84, -459.24, 24],
    [1, 667.84, -459.24, 667.38, -460.00, 24],
  ];
  for (const s of vbusSegs) await ensureSeg('VBUS_5V', s[0], s[1], s[2], s[3], s[4], s[5]);

  // 2) GND stubs + vias from top-layer SMD GND pads into the bottom plane.
  const gndPads = [
    ['C1-2', 500.0, -499.37, 500.0, -550.0],
    ['C2-2', 590.0, -487.56, 590.0, -535.0],
    ['U1-1', 764.62, -497.4, 764.62, -555.0],
    ['C4-2', 840.0, -487.56, 840.0, -535.0],
    ['C3-2', 932.0, -499.37, 932.0, -550.0],
    ['D1-2', 1239.53, -460.0, 1239.53, -510.0],
    ['J1-B1A12', 154.01, -262.4, 154.01, -300.0],
  ];
  for (const [name, px, py, vx, vy] of gndPads) {
    await ensureVia('GND', vx, vy, 12, 24);
    await ensureSeg('GND', 1, px, py, vx, vy, 16);
  }
  // R2/R1 bottom GND pads sit on the same y; tie both to one central via.
  await ensureVia('GND', 278.0, -419.66, 12, 24);
  await ensureSeg('GND', 1, 236.0, -419.66, 278.0, -419.66, 16);
  await ensureSeg('GND', 1, 278.0, -419.66, 320.0, -419.66, 16);
  // A1B12 GND goes right-then-down to its own via (keeps clear of both VBUS pads/routes).
  await ensureVia('GND', 430.0, -300.0, 12, 24);
  await ensureSeg('GND', 1, 405.98, -262.4, 418.0, -262.4, 16);
  await ensureSeg('GND', 1, 418.0, -262.4, 430.0, -274.4, 16);
  await ensureSeg('GND', 1, 430.0, -274.4, 430.0, -300.0, 16);
  out.steps.push({stage: 'gnd_stubs', count: gndPads.length + 3});

  // Rear USB-C shell slots are not reached by the pour -> tie them on bottom to
  // the front shell pins (which the plane connects to).
  await ensureSeg('GND', 2, 109.72, -232.15, 109.72, -67.59, 16);
  await ensureSeg('GND', 2, 450.28, -232.16, 450.28, -67.6, 16);

  // 3) Divergent heat-relief on GND through-hole pads (solderability).
  //    Use the documented primitive-level async setter; a plain modify({heatWelding})
  //    is accepted but does not persist the fields in EDA 4.1.128.
  const hw = {connectionMethod: 'Divergent', divergenceSpacing: 10, divergenceLineWidth: 8, divergenceAngle: 45};
  let hwCount = 0;
  for (const p of arr(await eda.pcb_PrimitivePad.getAll())) {
    if (get(p, 'Net') !== 'GND' || !get(p, 'Hole') || !get(p, 'Metallization')) continue;
    try {
      const a = p.toAsync();
      a.setState_HeatWelding(hw);
      await a.done();
      const back = p.getState_HeatWelding();
      if (back && back.connectionMethod === 'Divergent') hwCount++;
      else out.steps.push({hwBad: {x: get(p, 'X'), y: get(p, 'Y'), got: back && back.connectionMethod}});
    } catch (e) { out.steps.push({hwErr: String(e).slice(0, 100)}); }
  }
  out.steps.push({stage: 'heatWelding', count: hwCount});

  // 4) Upright designators off pads/outlines.
  const refPlacement = {
    J1:[62,-165], R1:[320,-530], R2:[236,-530],
    C1:[500,-595], C2:[590,-595], U1:[690,-595], C4:[840,-595],
    C3:[932,-595], R3:[1080,-400], D1:[1320,-460],
    R4:[1150,-620], SW1:[1250,-805], J2:[1290,-42],
  };
  const comps = arr(await eda.pcb_PrimitiveComponent.get(await eda.pcb_PrimitiveComponent.getAllPrimitiveId()));
  for (const c of comps) {
    const des = c.getState_Designator();
    if (!(des in refPlacement)) continue;
    const attrs = arr(await eda.pcb_PrimitiveAttribute.getAll(c.getState_PrimitiveId()));
    const ref = attrs.find(a => a.getState_Key() === 'Designator');
    if (!ref) continue;
    const [x, y] = refPlacement[des];
    if (des === 'D1' || des === 'J1') {
      await eda.pcb_PrimitiveAttribute.modify(ref.getState_PrimitiveId(), {x, y, rotation: 0, keyVisible: false, valueVisible: false});
    } else {
      await eda.pcb_PrimitiveAttribute.modify(ref.getState_PrimitiveId(), {x, y, rotation: 0});
    }
    out.steps.push({ref: des, x, y});
  }

  // 5) Human-facing silkscreen labels (layer 3), idempotent by text.
  const labels = [
    ['3V3', 1190, -190, 34, 5],
    ['GND', 1290, -190, 34, 5],
    ['BTN', 1390, -190, 34, 5],
    ['LED', 1250, -392, 34, 5],
    ['+',   1170, -392, 38, 6],
    ['KEY', 870,  -805, 34, 5],
    ['D1',  1320, -460, 45, 6],
    ['J1',  62,   -165, 38, 5],
    ['M2',  185,  -890, 30, 4],
    ['M2',  1285, -890, 30, 4],
    ['WishBoard v1.0', 360, -790, 58, 7],
    ['USB-C 5V -> 3V3', 360, -845, 34, 5],
  ];
  const existing = new Map();
  for (const s of arr(await eda.pcb_PrimitiveString.getAll())) {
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

  // 6) Rebuild copper regions and report DRC.
  const poured = await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  out.poured = Array.isArray(poured) ? poured.length : 0;
  await new Promise(r => setTimeout(r, 1500));
  const rep = await eda.pcb_Drc.checkDetailed({includeGroups: true});
  out.drc = {state: rep.state, totalCount: rep.totalCount, failedItems: rep.failedItems,
             groups: (rep.groups || []).filter(g => g.count > 0),
             violations: (rep.violations || []).slice(0, 20).map(v => ({type:v.errorType, x:v.position&&v.position.x, y:v.position&&v.position.y, o1t:v.obj1Type, o2t:v.obj2Type, clearance:v.clearance, explanation:v.explanation}))};
} catch (e) {
  out.ok = false; out.error = String(e);
}
return out;
"""
    res = d._invoke(sid, js, timeout_ms=180000)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if not res.get("ok") or res.get("drc", {}).get("state") != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()