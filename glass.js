// Refraction maps are generated once per shape/size, never in the physics loop.
(() => {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", "0");
  svg.setAttribute("height", "0");
  svg.setAttribute("aria-hidden", "true");
  svg.style.position = "absolute";
  const defs = document.createElementNS(ns, "defs");
  svg.append(defs);
  document.body.prepend(svg);

  function makeLens(id, width, height, radius, strength) {
    // Rounded-rectangle SDF gradient gives the surface normal. The rim bends
    // the background inward; the flat centre transmits it without displacement.
    const scale = Math.min(1, 512 / Math.max(width, height));
    const w = Math.max(2, Math.round(width * scale));
    const h = Math.max(2, Math.round(height * scale));
    const r = radius * scale;
    const rim = Math.min(r * .42, 20 * scale);
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    const pixels = ctx.createImageData(w, h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const px = x + .5 - w / 2;
        const py = y + .5 - h / 2;
        const qx = Math.abs(px) - (w / 2 - r);
        const qy = Math.abs(py) - (h / 2 - r);
        const ox = Math.max(qx, 0), oy = Math.max(qy, 0);
        const length = Math.hypot(ox, oy);
        const distance = length + Math.min(Math.max(qx, qy), 0) - r;
        const depth = Math.max(0, -distance);
        const bend = distance <= 0 && depth < rim ? Math.sin(Math.PI * depth / rim) : 0;
        const nx = length ? ox / length : Number(qx > qy);
        const ny = length ? oy / length : Number(qy >= qx);
        const i = (y * w + x) * 4;
        pixels.data[i] = 128 - Math.sign(px) * nx * bend * 120;
        pixels.data[i + 1] = 128 - Math.sign(py) * ny * bend * 120;
        pixels.data[i + 2] = 128;
        pixels.data[i + 3] = 255;
      }
    }
    ctx.putImageData(pixels, 0, 0);
    let filter = document.getElementById(id);
    if (!filter) {
      filter = document.createElementNS(ns, "filter");
      filter.id = id;
      filter.setAttribute("x", "0%");
      filter.setAttribute("y", "0%");
      filter.setAttribute("width", "100%");
      filter.setAttribute("height", "100%");
      filter.setAttribute("color-interpolation-filters", "sRGB");
      const map = document.createElementNS(ns, "feImage");
      map.setAttribute("x", "0");
      map.setAttribute("y", "0");
      map.setAttribute("width", String(width));
      map.setAttribute("height", String(height));
      map.setAttribute("preserveAspectRatio", "none");
      map.setAttribute("result", "normals");
      const displacement = document.createElementNS(ns, "feDisplacementMap");
      displacement.setAttribute("in", "SourceGraphic");
      displacement.setAttribute("in2", "normals");
      displacement.setAttribute("xChannelSelector", "R");
      displacement.setAttribute("yChannelSelector", "G");
      displacement.setAttribute("scale", String(strength));
      filter.append(map, displacement);
      defs.append(filter);
    }
    filter.firstElementChild.setAttribute("href", canvas.toDataURL());
    filter.firstElementChild.setAttribute("width", String(width));
    filter.firstElementChild.setAttribute("height", String(height));
  }

  makeLens("bubble-lens", 200, 200, 100, 18);
  // Each bubble shares the encoded normal map, with its own lightweight size
  // attributes. Resizing does not regenerate pixels or run during dragging.
  let serial = 0;
  const filters = new Map();
  const bubbles = new ResizeObserver(entries => {
    for (const { target } of entries) {
      const filter = filters.get(target);
      if (!filter) continue;
      filter.firstElementChild.setAttribute("width", String(target.offsetWidth));
      filter.firstElementChild.setAttribute("height", String(target.offsetHeight));
    }
  });
  function attach(element) {
    if (!element.matches?.(".bubble") || filters.has(element)) return;
    const filter = document.getElementById("bubble-lens").cloneNode(true);
    filter.id = `bubble-instance-${++serial}`;
    defs.append(filter);
    filters.set(element, filter);
    element.style.setProperty("--bubble-refraction", `url(#${filter.id})`);
    bubbles.observe(element);
  }
  const layer = document.getElementById("bubble-layer");
  if (layer) {
    layer.querySelectorAll(".bubble").forEach(attach);
    new MutationObserver(records => {
      for (const record of records) {
        record.removedNodes.forEach(element => {
          if (!filters.has(element)) return;
          bubbles.unobserve(element);
          filters.get(element).remove();
          filters.delete(element);
        });
        record.addedNodes.forEach(attach);
      }
    }).observe(layer, { childList: true });
  }
  document.querySelectorAll(".topbar, .composer, .bubble-index").forEach((panel, i) => {
    const id = `panel-lens-${i}`;
    let previous = "";
    const observer = new ResizeObserver(() => {
      const w = panel.offsetWidth, h = panel.offsetHeight;
      if (!w || !h || previous === `${w}:${h}`) return;
      previous = `${w}:${h}`;
      makeLens(id, w, h, parseFloat(getComputedStyle(panel).borderRadius), 18);
      panel.style.setProperty("--glass-refraction", `url(#${id})`);
    });
    observer.observe(panel);
  });
})();
