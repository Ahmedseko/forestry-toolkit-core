/*
 * Forestry Toolkit for GeoLibre, GPL-3.0-or-later. Tree biomass and carbon from DBH or stem volume, in the app.
 *
 * A GeoLibre plugin cannot run Python, so this is a copy of forestry_toolkit/core/biomass.py and of the input rules of
 * the QGIS tool. tests/test_geolibre.py compares the two; change both together. GeoLibre loads one file, no imports.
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

export const TEXTS = {
  title: "Tree biomass and carbon",
  trees: "Trees",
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
  "Tree biomass and carbon": "Biomassa dan karbon pohon",
  "From stem volume: volume × wood density × expansion factor":
    "Dari volume batang: volume × kerapatan kayu × faktor ekspansi",
  "Volume (m³)": "Volume (m³)",
  "Biomass expansion factor (BEF)": "Faktor ekspansi biomassa (BEF)",
  "Choose the volume field.": "Pilih kolom volume.",
  "The biomass expansion factor must be from 1 to 20.": "Faktor ekspansi biomassa harus 1 sampai 20.",
  "Trees: {count}. Without a result: {missing}. Above-ground biomass: {agb} t. Carbon: {carbon} t C = {co2e} t CO2e.":
    "Pohon: {count}. Tanpa hasil: {missing}. Biomassa atas tanah: {agb} t. Karbon: {carbon} t C = {co2e} t CO2e.",
  Trees: "Pohon",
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
  fillSelect(choice, [...EQUATIONS.map((q, i) => [String(i), tr(q.title)]), [VOLUME, tr(TEXTS.volumeMethod)]], "0");
  const show = () => { // only the fields the chosen method reads
    const byVolume = choice.value === VOLUME;
    for (const control of [dbh, height, stress]) control.parentElement.style.display = byVolume ? "none" : "flex";
    for (const control of [volume, bef]) control.parentElement.style.display = byVolume ? "flex" : "none";
  };
  show();
  choice.addEventListener("change", show);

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
    for (const [select, wanted] of [[dbh, "dbh_cm"], [height, "height_m"], [volume, "vol_est_m3"], [densityField, ""]]) {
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
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    try {
      const byVolume = choice.value === VOLUME;
      const out = calculate(layer.value ? app.getLayerFeatures?.(layer.value) : [], {
        equation: byVolume ? VOLUME : Number(choice.value), dbh: dbh.value, height: height.value, volume: volume.value,
        bef: bef.valueAsNumber, densityField: densityField.value,
        density: density.valueAsNumber, stress: stress.value === "" ? null : stress.valueAsNumber,
        root: root.valueAsNumber, fraction: fraction.valueAsNumber,
      });
      app.addGeoJsonLayer(tr(TEXTS.output), out.collection);
      const text = (value) => value.toFixed(3);
      message.textContent = `${tr(byVolume ? TEXTS.resultVolume : TEXTS.result, {
        count: out.count, missing: out.missing, outside: out.outside, agb: text(out.agb_t),
        carbon: text(out.carbon_t), co2e: text(out.co2e_t),
      })} ${tr(TEXTS.limits)}`;
    } catch (error) {
      message.textContent = error.text ? tr(error.text, error.values) : error.message;
    }
  });
  return () => form.remove();
}

const ID = "forestry-toolkit";
let unregister = null;

export default {
  id: ID,
  name: "Forestry Toolkit",
  version: "0.2.0",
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
