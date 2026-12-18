// Reads a STEP file off the main thread so the window stays alive.
importScripts("occt-import-js.js");

let ready = null;

onmessage = async function (ev) {
  try {
    if (!ready) ready = occtimportjs({ locateFile: function (p) { return p; } });
    const occt = await ready;
    const r = occt.ReadStepFile(new Uint8Array(ev.data.buffer), ev.data.params);
    const meshes = [];
    const transfer = [];
    for (const m of r.meshes || []) {
      const pos = new Float32Array(m.attributes.position.array);
      const nor = m.attributes.normal ? new Float32Array(m.attributes.normal.array) : null;
      const idx = new Uint32Array(m.index.array);
      transfer.push(pos.buffer, idx.buffer);
      if (nor) transfer.push(nor.buffer);
      meshes.push({ name: m.name, color: m.color || null, position: pos, normal: nor, index: idx });
    }
    postMessage({ ok: !!r.success, meshes: meshes }, transfer);
  } catch (e) {
    postMessage({ ok: false, error: String(e && e.message || e) });
  }
};
