/*
 * Forestry Toolkit for GeoLibre, GPL-3.0-or-later. Tree biomass and carbon, tree volume and log volume, in the app.
 *
 * A GeoLibre plugin cannot run Python, so this is a copy of forestry_toolkit/core/biomass.py and core/volume.py and of
 * the input rules of the QGIS tools. tests/test_geolibre.py compares them; change both together. GeoLibre loads one
 * file, no imports.
 */

const { exp, log } = Math;
const CO2 = 44 / 12; // mass of CO2 per mass of carbon
const VOLUME = "volume"; // the choice beside the equations: biomass from stem volume, as the QGIS tool volumebiomass
const chave2005 = (a, b) => (d, h, rho) => rho * exp(a + b * log(d) + 0.207 * log(d) ** 2 - 0.0281 * log(d) ** 3);
const equation = (title, needs, dbh, height, agb) => ({ title, needs, dbh, height, agb });

// Sources and doi of every equation: core/biomass.py. needs: h height, r wood density, e environmental stress.
export const EQUATIONS = [
  equation("Chave et al. 2014 with height (tropics)", "hr", [5, 212], null,
    (d, h, rho) => 0.0673 * (rho * d ** 2 * h) ** 0.976),
  equation("Chave et al. 2014 without height (tropics, needs E)", "re", [5, 212], null,
    (d, h, rho, e) => exp(-1.803 - 0.976 * e + 0.976 * log(rho) + 2.673 * log(d) - 0.0299 * log(d) ** 2)),
  equation("Chave et al. 2005, dry forest", "r", [5, 63.4], null, chave2005(-0.667, 1.784)),
  equation("Chave et al. 2005, moist forest", "r", [5, 156], null, chave2005(-1.499, 2.148)),
  equation("Chave et al. 2005, wet forest", "r", [5, 133.2], null, chave2005(-1.239, 1.98)),
  equation("Chave et al. 2005, mangrove", "r", [5, 42], null, chave2005(-1.349, 1.98)),
  equation("Brown 1997, moist forest (DBH only)", "", [5, 148], null, (d) => exp(-2.134 + 2.53 * log(d))),
  equation("Manuri et al. 2016, dipterocarp forest in Kalimantan", "r", [13, 172], null,
    (d, h, rho) => 0.277 * (d ** 2 * rho) ** 1.238),
  equation("Basuki et al. 2009, dipterocarp forest in East Kalimantan (DBH only)", "", [6, 200], null,
    (d) => 0.318 * d ** 2.196),
  equation("Migolet et al. 2020, old oil palm (stem height)", "h", [48.8, 57.9], [6.65, 10.0],
    (d, h) => 1.0007 * exp(-2.335 + 0.832 * log(d ** 2 * h))),
];

export function inRange(q, d, h) {
  return [[d, q.dbh], [h, q.height]].every(([value, limits]) => !limits || (limits[0] <= value && value <= limits[1]));
}

const basalArea = (diameter) => Math.PI * (diameter / 200) ** 2; // m² from cm
const FORMULAS = { // m³ from a length in m and diameters in cm: the diameters each formula reads, and the formula
  smalian: [["d1", "d2"], (l, v) => ((basalArea(v.d1) + basalArea(v.d2)) / 2) * l],
  huber: [["dm"], (l, v) => basalArea(v.dm) * l],
  newton: [["d1", "dm", "d2"], (l, v) => ((basalArea(v.d1) + 4 * basalArea(v.dm) + basalArea(v.d2)) / 6) * l],
  brereton: [["d1", "d2"], (l, v) => basalArea((v.d1 + v.d2) / 2) * l],
};
const FORMULA_TITLES = [["smalian", "Smalian (both ends)"], ["huber", "Huber (middle)"],
  ["newton", "Newton (both ends and middle)"], ["brereton", "Brereton, metric (both ends)"]];

export const TEXTS = {
  tool: "Tool",
  treeVolume: "Tree volume and basal area",
  logVolume: "Log volume",
  method: "Volume from",
  byForm: "Basal area x height x form factor",
  byEquation: "Local equation a x DBH^b x height^c",
  form: "Form factor",
  a: "Local equation: a",
  b: "Local equation: b",
  c: "Local equation: c",
  formula: "Formula",
  smalian: FORMULA_TITLES[0][1],
  huber: FORMULA_TITLES[1][1],
  newton: FORMULA_TITLES[2][1],
  brereton: FORMULA_TITLES[3][1],
  length: "Length (m)",
  d1: "Diameter of the large end (cm)",
  dm: "Diameter in the middle (cm)",
  d2: "Diameter of the small end (cm)",
  treeOutput: "Trees with volume",
  logOutput: "Logs with volume",
  badForm: "The form factor must be from 0.1 to 1.",
  noA: "Enter the coefficient a of the local equation.",
  badCoefficient: "Enter a number for the coefficients b and c.",
  noTreeHeight: "Choose the height field. Only a local equation with c = 0 works without height.",
  noLength: "Choose the length field.",
  noDiameter: "This formula needs the field: {field}.",
  treeResult: "Trees: {count}. Without a result: {missing}. Volume: {volume} m³. Basal area: {area} m².",
  logResult: "Logs: {count}. Without a result: {missing}. Volume: {volume} m³.",
  title: "Tree biomass and carbon",
  trees: "Layer",
  equation: "Equation",
  dbh: "DBH (cm)",
  height: "Height (m)",
  volumeMethod: "From stem volume: volume × wood density × expansion factor",
  volume: "Volume (m³)",
  bef: "Biomass expansion factor (BEF)",
  noVolume: "Choose the volume field.",
  badBef: "The biomass expansion factor must be from 1 to 20.",
  resultVolume: "Trees: {count}. Without a result: {missing}. Above-ground biomass: {agb} t. Carbon: {carbon} t C = "
    + "{co2e} t CO2e.",
  densityField: "Wood density field (g/cm³)",
  density: "Wood density where the field is empty (g/cm³)",
  stress: "Environmental stress E (Chave et al. 2014 without height)",
  root: "Below-ground biomass per above-ground biomass",
  fraction: "Carbon fraction of dry biomass",
  run: "Calculate",
  refresh: "Read the layers again",
  none: "(none)",
  output: "Trees with biomass",
  noLayer: "Choose a layer with features.",
  noDbh: "Choose the DBH field.",
  noHeight: "This equation needs the tree height. Choose the height field or an equation without height.",
  noStress: "This equation needs the environmental stress E of your site, see "
    + "https://jeromechave.github.io/pantropical_allometry.htm",
  badNumber: "Check the wood density (0.05 to 2), the below-ground share (0 to 5) and the carbon fraction (0.1 to 1).",
  badDensity: "The wood density field has the value {value}. This tool needs g/cm³, so the value must be below 2: "
    + "divide kg/m³ by 1000.",
  result: "Trees: {count}. Without a result: {missing}. Outside the sizes of the equation: {outside}. Above-ground "
    + "biomass: {agb} t. Carbon: {carbon} t C = {co2e} t CO2e.",
  limits: "A screening estimate, not a carbon certification.",
};

export const INDONESIAN = {
  "Tool": "Alat",
  "Tree volume and basal area": "Volume dan luas bidang dasar pohon",
  "Log volume": "Volume kayu bulat",
  "Volume from": "Volume dihitung dari",
  "Basal area x height x form factor": "Luas bidang dasar x tinggi x angka bentuk",
  "Local equation a x DBH^b x height^c": "Persamaan lokal a x DBH^b x tinggi^c",
  "Form factor": "Angka bentuk",
  "Local equation: a": "Persamaan lokal: a",
  "Local equation: b": "Persamaan lokal: b",
  "Local equation: c": "Persamaan lokal: c",
  "Formula": "Rumus",
  "Smalian (both ends)": "Smalian (kedua ujung)",
  "Huber (middle)": "Huber (tengah)",
  "Newton (both ends and middle)": "Newton (kedua ujung dan tengah)",
  "Brereton, metric (both ends)": "Brereton metrik (kedua ujung)",
  "Length (m)": "Panjang (m)",
  "Diameter of the large end (cm)": "Diameter pangkal (cm)",
  "Diameter in the middle (cm)": "Diameter tengah (cm)",
  "Diameter of the small end (cm)": "Diameter ujung (cm)",
  "Trees with volume": "Pohon dengan volume",
  "Logs with volume": "Kayu bulat dengan volume",
  "The form factor must be from 0.1 to 1.": "Angka bentuk harus 0,1 sampai 1.",
  "Enter the coefficient a of the local equation.": "Isi koefisien a persamaan lokal.",
  "Enter a number for the coefficients b and c.": "Isi angka untuk koefisien b dan c.",
  "Choose the height field. Only a local equation with c = 0 works without height.": "Pilih kolom tinggi. Hanya persamaan lokal dengan c = 0 yang bisa tanpa tinggi.",
  "Choose the length field.": "Pilih kolom panjang.",
  "This formula needs the field: {field}.": "Rumus ini perlu kolom: {field}.",
  "Trees: {count}. Without a result: {missing}. Volume: {volume} m³. Basal area: {area} m².": "Pohon: {count}. Tanpa hasil: {missing}. Volume: {volume} m³. Luas bidang dasar: {area} m².",
  "Logs: {count}. Without a result: {missing}. Volume: {volume} m³.": "Batang: {count}. Tanpa hasil: {missing}. Volume: {volume} m³.",
  "Tree biomass and carbon": "Biomassa dan karbon pohon",
  "From stem volume: volume × wood density × expansion factor":
    "Dari volume batang: volume × kerapatan kayu × faktor ekspansi",
  "Volume (m³)": "Volume (m³)",
  "Biomass expansion factor (BEF)": "Faktor ekspansi biomassa (BEF)",
  "Choose the volume field.": "Pilih kolom volume.",
  "The biomass expansion factor must be from 1 to 20.": "Faktor ekspansi biomassa harus 1 sampai 20.",
  "Trees: {count}. Without a result: {missing}. Above-ground biomass: {agb} t. Carbon: {carbon} t C = {co2e} t CO2e.":
    "Pohon: {count}. Tanpa hasil: {missing}. Biomassa atas tanah: {agb} t. Karbon: {carbon} t C = {co2e} t CO2e.",
  Layer: "Layer",
  Equation: "Persamaan",
  "DBH (cm)": "DBH (cm)",
  "Height (m)": "Tinggi (m)",
  "Wood density field (g/cm³)": "Kolom kerapatan kayu (g/cm³)",
  "Wood density where the field is empty (g/cm³)": "Kerapatan kayu bila kolomnya kosong (g/cm³)",
  "Environmental stress E (Chave et al. 2014 without height)": "Cekaman lingkungan E (Chave dkk. 2014 tanpa tinggi)",
  "Below-ground biomass per above-ground biomass": "Biomassa bawah tanah per biomassa atas tanah",
  "Carbon fraction of dry biomass": "Fraksi karbon dalam biomassa kering",
  Calculate: "Hitung",
  "Read the layers again": "Baca ulang daftar layer",
  "(none)": "(tidak ada)",
  "Trees with biomass": "Pohon dengan biomassa",
  "Choose a layer with features.": "Pilih layer yang berisi fitur.",
  "Choose the DBH field.": "Pilih kolom DBH.",
  "This equation needs the tree height. Choose the height field or an equation without height.":
    "Persamaan ini perlu tinggi pohon. Pilih kolom tinggi atau persamaan tanpa tinggi.",
  "This equation needs the environmental stress E of your site, see https://jeromechave.github.io/pantropical_allometry.htm":
    "Persamaan ini perlu cekaman lingkungan E di lokasi Anda, lihat https://jeromechave.github.io/pantropical_allometry.htm",
  "Check the wood density (0.05 to 2), the below-ground share (0 to 5) and the carbon fraction (0.1 to 1).":
    "Periksa kerapatan kayu (0,05 sampai 2), bagian bawah tanah (0 sampai 5), dan fraksi karbon (0,1 sampai 1).",
  "The wood density field has the value {value}. This tool needs g/cm³, so the value must be below 2: divide kg/m³ by 1000.":
    "Kolom kerapatan kayu berisi nilai {value}. Alat ini perlu g/cm³, jadi nilainya harus di bawah 2: bagi kg/m³ dengan 1000.",
  "Trees: {count}. Without a result: {missing}. Outside the sizes of the equation: {outside}. Above-ground biomass: {agb} t. Carbon: {carbon} t C = {co2e} t CO2e.":
    "Pohon: {count}. Tanpa hasil: {missing}. Di luar rentang ukuran persamaan: {outside}. Biomassa atas tanah: {agb} t. Karbon: {carbon} t C = {co2e} t CO2e.",
  "A screening estimate, not a carbon certification.": "Perkiraan awal, bukan sertifikasi karbon.",
  "Chave et al. 2014 with height (tropics)": "Chave dkk. 2014 dengan tinggi (tropis)",
  "Chave et al. 2014 without height (tropics, needs E)": "Chave dkk. 2014 tanpa tinggi (tropis, perlu E)",
  "Chave et al. 2005, dry forest": "Chave dkk. 2005, hutan kering",
  "Chave et al. 2005, moist forest": "Chave dkk. 2005, hutan lembap",
  "Chave et al. 2005, wet forest": "Chave dkk. 2005, hutan basah",
  "Chave et al. 2005, mangrove": "Chave dkk. 2005, mangrove",
  "Brown 1997, moist forest (DBH only)": "Brown 1997, hutan lembap (hanya DBH)",
  "Manuri et al. 2016, dipterocarp forest in Kalimantan": "Manuri dkk. 2016, hutan dipterokarpa di Kalimantan",
  "Basuki et al. 2009, dipterocarp forest in East Kalimantan (DBH only)":
    "Basuki dkk. 2009, hutan dipterokarpa di Kalimantan Timur (hanya DBH)",
  "Migolet et al. 2020, old oil palm (stem height)": "Migolet dkk. 2020, kelapa sawit tua (tinggi batang)",
};

class Refused extends Error {
  constructor(text, values = {}) {
    super(fill(text, values));
    this.text = text;
    this.values = values;
  }
}

function fill(text, values) {
  return text.replace(/\{(\w+)\}/g, (all, key) => (key in values ? String(values[key]) : all));
}

/** A number above 0 or null, as the QGIS tool reads a field: text may use a decimal comma. */
function positive(value) {
  if (typeof value === "string") {
    let text = value.trim();
    if (text.split(",").length === 2 && !text.includes(".")) text = text.replace(",", ".");
    value = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/.test(text) ? Number(text) : null;
  }
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
}

const round3 = (value) => Math.round(value * 1000) / 1000;
const round6 = (value) => Math.round(value * 1e6) / 1e6;
const short = (value) => String(Number(value.toPrecision(6))); // as %g of Python

/** A copy of the layer with the properties that add(properties) returns. */
function extended(features, add) {
  if (!features?.length) throw new Refused(TEXTS.noLayer);
  return { type: "FeatureCollection", features: features.map((feature) => {
    const properties = feature.properties ?? {};
    return { ...feature, properties: { ...properties, ...add(properties) } };
  }) };
}

/** Basal area and standing volume of every tree, as the QGIS tool treevolume. */
export function treeVolume(features, { dbh, height, local, form, a, b, c }) {
  if (!dbh) throw new Refused(TEXTS.noDbh);
  if (local) {
    if (!Number.isFinite(a)) throw new Refused(TEXTS.noA);
    if (!Number.isFinite(b) || !Number.isFinite(c)) throw new Refused(TEXTS.badCoefficient);
  } else if (!(form >= 0.1 && form <= 1)) {
    throw new Refused(TEXTS.badForm);
  }
  const needsHeight = !local || c !== 0;
  if (needsHeight && !height) throw new Refused(TEXTS.noTreeHeight);
  const method = local ? `${short(a)} x D^${short(b)} x H^${short(c)}` : `form factor ${short(form)}`;
  let count = 0, missing = 0, volume = 0, area = 0;
  const collection = extended(features, (properties) => {
    const d = positive(properties[dbh]), h = height ? positive(properties[height]) : null;
    const ba = d === null ? null : basalArea(d);
    area += ba ?? 0;
    if (d === null || (needsHeight && h === null)) {
      missing += 1;
      return { ba_m2: ba === null ? null : round6(ba), vol_est_m3: null, vol_method: null };
    }
    const one = local ? a * d ** b * (c ? h ** c : 1) : ba * h * form;
    volume += one;
    count += 1;
    return { ba_m2: round6(ba), vol_est_m3: round6(one), vol_method: method };
  });
  return { collection, count, missing, volume, area };
}

/** Volume of every log, as the QGIS tool logvolume. */
export function logVolume(features, options) {
  const [needs, calculate] = FORMULAS[options.formula];
  if (!options.length) throw new Refused(TEXTS.noLength);
  const without = needs.find((name) => !options[name]);
  if (without) throw new Refused(TEXTS.noDiameter, { field: TEXTS[without] });
  let count = 0, missing = 0, volume = 0;
  const collection = extended(features, (properties) => {
    const length = positive(properties[options.length]);
    const sizes = Object.fromEntries(needs.map((name) => [name, positive(properties[options[name]])]));
    if (length === null || Object.values(sizes).includes(null)) {
      missing += 1;
      return { log_vol_m3: null, log_method: null };
    }
    const one = calculate(length, sizes);
    volume += one;
    count += 1;
    return { log_vol_m3: round6(one), log_method: options.formula };
  });
  return { collection, count, missing, volume };
}

/** Above- and below-ground biomass, carbon and CO2 of every feature, in kg; the totals in tonnes. */
export function calculate(features, options) {
  const byVolume = options.equation === VOLUME;
  const q = byVolume ? null : EQUATIONS[options.equation];
  const { dbh, height, volume, bef, densityField, density, stress, root, fraction } = options;
  const between = (value, low, high) => Number.isFinite(value) && value >= low && value <= high;
  if (!features?.length) throw new Refused(TEXTS.noLayer);
  if (byVolume) {
    if (!volume) throw new Refused(TEXTS.noVolume);
    if (!between(bef, 1, 20)) throw new Refused(TEXTS.badBef);
  } else {
    if (!dbh) throw new Refused(TEXTS.noDbh);
    if (q.needs.includes("h") && !height) throw new Refused(TEXTS.noHeight);
    if (q.needs.includes("e") && !Number.isFinite(stress)) throw new Refused(TEXTS.noStress);
  }
  if (!between(density, 0.05, 2) || !between(root, 0, 5) || !between(fraction, 0.1, 1)) {
    throw new Refused(TEXTS.badNumber);
  }
  const totals = [0, 0, 0, 0];
  let count = 0, missing = 0, outside = 0;
  const rows = features.map((feature) => {
    const properties = feature.properties ?? {};
    const d = byVolume ? positive(properties[volume]) : positive(properties[dbh]); // the value that must be there
    const h = height && !byVolume ? positive(properties[height]) : null;
    let values = [null, null, null, null], method = null, origin = null, inside = null;
    if (d === null || (q?.needs.includes("h") && h === null)) {
      missing += 1;
    } else {
      const own = densityField ? positive(properties[densityField]) : null;
      if (own > 2) throw new Refused(TEXTS.badDensity, { value: own });
      const rho = own ?? density;
      const agb = byVolume ? d * rho * 1000 * bef : q.agb(d, h, rho, stress);
      const below = agb * root;
      const carbon = (agb + below) * fraction;
      values = [agb, below, carbon, carbon * CO2];
      values.forEach((value, i) => { totals[i] += value; });
      values = values.map(round3);
      method = byVolume ? `volume x density x BEF ${Number(bef.toPrecision(6))}` : q.title;
      origin = byVolume || q.needs.includes("r") ? (own === null ? "constant" : "field") : null;
      inside = byVolume ? null : inRange(q, d, h);
      outside += byVolume || inside ? 0 : 1;
      count += 1;
    }
    const [agb_kg, bgb_kg, carbon_kg, co2e_kg] = values;
    return {
      ...feature,
      properties: { ...properties, agb_kg, bgb_kg, carbon_kg, co2e_kg, bio_method: method, rho_source: origin,
        ...(byVolume ? {} : { in_range: inside }) },
    };
  });
  const [agb_t, bgb_t, carbon_t, co2e_t] = totals.map((value) => value / 1000);
  return { collection: { type: "FeatureCollection", features: rows }, count, missing, outside, agb_t, bgb_t,
    carbon_t, co2e_t };
}

function panel(app, container) {
  const tr = (text, values = {}) => fill(
    (app.getLocale?.() ?? "en").startsWith("id") ? INDONESIAN[text] ?? text : text, values);
  const form = document.createElement("form");
  form.style.cssText = "display:flex;flex-direction:column;gap:8px;padding:12px;font-size:13px;overflow:auto";

  const add = (tag, text, properties = {}) => {
    const label = document.createElement("label");
    label.style.cssText = "display:flex;flex-direction:column;gap:3px";
    label.append(tr(text));
    const control = Object.assign(document.createElement(tag), properties);
    control.style.cssText = "padding:4px;border:1px solid #8888;border-radius:4px;background:Canvas;color:CanvasText";
    label.append(control);
    form.append(label);
    return control;
  };
  const fillSelect = (select, pairs, wanted) => {
    const before = select.value || wanted;
    select.replaceChildren(...pairs.map(([value, text]) => new Option(text, value)));
    if (pairs.some(([value]) => value === before)) select.value = before;
  };

  const tool = add("select", TEXTS.tool);
  const layer = add("select", TEXTS.trees);
  const choice = add("select", TEXTS.equation);
  const dbh = add("select", TEXTS.dbh);
  const height = add("select", TEXTS.height);
  const volume = add("select", TEXTS.volume);
  const densityField = add("select", TEXTS.densityField);
  const number = { type: "number", step: "any" };
  const density = add("input", TEXTS.density, { ...number, value: 0.6 });
  const stress = add("input", TEXTS.stress, number);
  const bef = add("input", TEXTS.bef, { ...number, value: 1.74 });
  const root = add("input", TEXTS.root, { ...number, value: 0.21 });
  const fraction = add("input", TEXTS.fraction, { ...number, value: 0.47 });
  const method = add("select", TEXTS.method);
  const formFactor = add("input", TEXTS.form, { ...number, value: 0.7 });
  const a = add("input", TEXTS.a, number);
  const b = add("input", TEXTS.b, { ...number, value: 2 });
  const c = add("input", TEXTS.c, { ...number, value: 1 });
  const formula = add("select", TEXTS.formula);
  const length = add("select", TEXTS.length);
  const d1 = add("select", TEXTS.d1);
  const dm = add("select", TEXTS.dm);
  const d2 = add("select", TEXTS.d2);
  fillSelect(tool, [["biomass", tr(TEXTS.title)], ["tree", tr(TEXTS.treeVolume)], ["log", tr(TEXTS.logVolume)]],
    "biomass");
  fillSelect(method, [["form", tr(TEXTS.byForm)], ["local", tr(TEXTS.byEquation)]], "form");
  fillSelect(formula, FORMULA_TITLES.map(([value, title]) => [value, tr(title)]), "smalian");
  fillSelect(choice, [...EQUATIONS.map((q, i) => [String(i), tr(q.title)]), [VOLUME, tr(TEXTS.volumeMethod)]], "0");
  const show = () => { // only the fields the chosen tool and method read
    const biomass = tool.value === "biomass", tree = tool.value === "tree", log = tool.value === "log";
    const byVolume = biomass && choice.value === VOLUME;
    const visible = [[choice, biomass], [dbh, tree || (biomass && !byVolume)], [height, tree || (biomass && !byVolume)],
      [stress, biomass && !byVolume], [volume, byVolume], [bef, byVolume],
      ...[densityField, density, root, fraction].map((control) => [control, biomass]),
      [method, tree], [formFactor, tree && method.value === "form"],
      ...[a, b, c].map((control) => [control, tree && method.value === "local"]),
      ...[formula, length, d1, dm, d2].map((control) => [control, log])];
    for (const [control, wanted] of visible) control.parentElement.style.display = wanted ? "flex" : "none";
  };
  show();
  for (const control of [tool, choice, method]) control.addEventListener("change", show);

  const button = (text, type) => {
    const control = Object.assign(document.createElement("button"), { type, textContent: tr(text) });
    control.style.cssText = "padding:6px;border:1px solid #8888;border-radius:4px;cursor:pointer";
    form.append(control);
    return control;
  };
  button(TEXTS.run, "submit");
  const again = button(TEXTS.refresh, "button");
  const message = document.createElement("p");
  message.setAttribute("role", "status");
  form.append(message);
  container.append(form);

  const fields = () => {
    const features = layer.value ? app.getLayerFeatures?.(layer.value) ?? [] : [];
    const names = [...new Set(features.slice(0, 200).flatMap((f) => Object.keys(f.properties ?? {})))];
    const pairs = [["", tr(TEXTS.none)], ...names.map((name) => [name, name])];
    for (const [select, wanted] of [[dbh, "dbh_cm"], [height, "height_m"], [volume, "vol_est_m3"], [densityField, ""],
      [length, "length_m"], [d1, "d1_cm"], [dm, "dm_cm"], [d2, "d2_cm"]]) {
      fillSelect(select, pairs, wanted);
    }
  };
  const layers = () => {
    fillSelect(layer, (app.listLayers?.() ?? []).map((l) => [l.id, l.name]), "");
    fields();
  };
  layers();
  layer.addEventListener("change", fields);
  again.addEventListener("click", layers);
  const amount = (value) => value.toFixed(3);
  const run = {
    biomass(features) {
      const byVolume = choice.value === VOLUME;
      const out = calculate(features, {
        equation: byVolume ? VOLUME : Number(choice.value), dbh: dbh.value, height: height.value, volume: volume.value,
        bef: bef.valueAsNumber, densityField: densityField.value,
        density: density.valueAsNumber, stress: stress.value === "" ? null : stress.valueAsNumber,
        root: root.valueAsNumber, fraction: fraction.valueAsNumber,
      });
      return [TEXTS.output, out, `${tr(byVolume ? TEXTS.resultVolume : TEXTS.result, {
        count: out.count, missing: out.missing, outside: out.outside, agb: amount(out.agb_t),
        carbon: amount(out.carbon_t), co2e: amount(out.co2e_t),
      })} ${tr(TEXTS.limits)}`];
    },
    tree(features) {
      const out = treeVolume(features, {
        dbh: dbh.value, height: height.value, local: method.value === "local", form: formFactor.valueAsNumber,
        a: a.valueAsNumber, b: b.valueAsNumber, c: c.valueAsNumber,
      });
      return [TEXTS.treeOutput, out, tr(TEXTS.treeResult, {
        count: out.count, missing: out.missing, volume: amount(out.volume), area: amount(out.area),
      })];
    },
    log(features) {
      const out = logVolume(features, {
        formula: formula.value, length: length.value, d1: d1.value, dm: dm.value, d2: d2.value,
      });
      return [TEXTS.logOutput, out, tr(TEXTS.logResult, {
        count: out.count, missing: out.missing, volume: amount(out.volume),
      })];
    },
  };
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    try {
      const [name, out, text] = run[tool.value](layer.value ? app.getLayerFeatures?.(layer.value) : []);
      app.addGeoJsonLayer(tr(name), out.collection);
      message.textContent = text;
    } catch (error) {
      message.textContent = error.text
        ? tr(error.text, error.values.field ? { field: tr(error.values.field) } : error.values) : error.message;
    }
  });
  return () => form.remove();
}

const ID = "forestry-toolkit";
let unregister = null;

export default {
  id: ID,
  name: "Forestry Toolkit",
  version: "0.3.0",
  pluginApiVersion: "^1.0.0",
  activate(app) {
    if (!app.registerRightPanel) return false;
    unregister = app.registerRightPanel({
      id: ID,
      title: () => ((app.getLocale?.() ?? "en").startsWith("id") ? INDONESIAN[TEXTS.title] : TEXTS.title),
      defaultWidth: 340,
      render: (container) => panel(app, container),
    });
    app.openRightPanel?.(ID);
    return true;
  },
  deactivate(app) {
    app.closeRightPanel?.(ID);
    unregister?.();
    unregister = null;
  },
};
