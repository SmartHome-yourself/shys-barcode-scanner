/*
 * SHYS Barcode Scanner – Seitenleisten-Panel für Home Assistant.
 * Eigenständige Web Component ohne Build-Schritt und ohne externe Abhängigkeiten.
 */
const DOMAIN = "shys_barcode_scanner";
const WATCHED = [
  `sensor.${DOMAIN}_last_scan`,
  `sensor.${DOMAIN}_known_products`,
  `sensor.${DOMAIN}_unknown_count`,
];
const SOURCE_LABELS = {
  openfoodfacts: "Open Food Facts",
  "ean-suche": "ean-suche.net",
  opengtindb: "OpengtinDB",
  manual: "Eigener Eintrag",
  notification: "Push-Antwort",
  import: "Import",
  offline_catalog: "Offline-Katalog",
};
const CATALOG_CATEGORIES = [
  ["food", "Lebensmittel & Getränke", "Open Food Facts"],
  ["beauty", "Drogerie & Kosmetik", "Open Beauty Facts"],
  ["products", "Haushalt & Alltag", "Open Products Facts"],
  ["petfood", "Tierfutter", "Open Pet Food Facts"],
];
const CATALOG_LABELS = Object.fromEntries(CATALOG_CATEGORIES.map(([k, l]) => [k, l]));
const STATUS_LABELS = {
  ok: "Auf der Liste",
  duplicate: "Stand schon auf der Liste",
  unknown: "Unbekannt – bitte anlernen",
  error: "Fehler",
};

const PANEL_VERSION = "1.5.0";
const PANEL_TITLE = "Barcode Scanner";
// Integrations-Icon (brand/icon.png, 256 px) über den statischen Pfad der Integration
const ICON_URL = `/${DOMAIN}_static/icon.png?v=${PANEL_VERSION}`;
const ICON_SEARCH = `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 4 4"/></svg>`;
const ICON_UNDO = `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" style="fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round"><path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg>`;
const ICON_DOWNLOAD = `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" style="fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round"><path d="M12 4v11M7 11l5 5 5-5M5 20h14"/></svg>`;

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtNum(value) {
  return Number(value || 0).toLocaleString("de-DE");
}

function fmtMB(bytes) {
  const mb = Number(bytes || 0) / 1048576;
  if (!mb) return "–";
  return `${mb < 0.1 ? "< 0,1" : mb.toLocaleString("de-DE", { maximumFractionDigits: 1 })} MB`;
}

function fmtDate(iso) {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "–";
  return d.toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
}

class ShysBarcodePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._narrow = false;
    this._data = { products: [], pending: [], last_result: null, last_undoable_scan: null, todo_entity: "" };
    this._tab = "pending";
    this._search = "";
    this._editing = null;
    this._message = null;
    this._loaded = false;
    this._loading = false;
    this._stamp = "";
    this._settings = null;
    this._catalog = null;
    this._catalogRemote = null;
    this._catalogSel = null;
    this._catalogQuery = "";
    this._catalogCat = "";
    this._catalogResults = null;
    this._catalogBusy = "";
    this._reloadPending = false;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this.toggleAttribute("dark", !!(hass.themes && hass.themes.darkMode));
    if (this._menuButton) this._menuButton.hass = hass;
    const stamp = WATCHED.map((id) => hass.states[id]?.last_updated || "").join("|");
    if (first) {
      this._render();
      this._load();
    } else if (stamp !== this._stamp && this._loaded) {
      this._load();
    }
    this._stamp = stamp;
  }

  get hass() {
    return this._hass;
  }

  set narrow(value) {
    this._narrow = value;
    if (this._menuButton) this._menuButton.narrow = value;
  }

  set panel(_value) {}

  get _todoLists() {
    if (!this._hass) return [];
    return Object.keys(this._hass.states)
      .filter((id) => id.startsWith("todo."))
      .map((id) => ({ id, name: this._hass.states[id].attributes.friendly_name || id }))
      .sort((a, b) => a.name.localeCompare(b.name, "de"));
  }

  async _ws(type, payload = {}) {
    return this._hass.callWS({ type: `${DOMAIN}/${type}`, ...payload });
  }

  async _load() {
    if (!this._hass) return;
    if (this._loading) {
      this._reloadPending = true;
      return;
    }
    this._loading = true;
    this._reloadPending = false;
    try {
      this._data = await this._ws("get_state");
      this._loaded = true;
    } catch (err) {
      this._flash(`Daten konnten nicht geladen werden: ${err.message || err}`, true);
    } finally {
      this._loading = false;
    }
    this._renderContent();
    if (this._reloadPending) {
      this._reloadPending = false;
      await this._load();
    }
  }

  _flash(text, error = false) {
    this._message = { text, error };
    this._renderContent();
    clearTimeout(this._flashTimer);
    this._flashTimer = setTimeout(() => {
      this._message = null;
      this._renderContent();
    }, 5000);
  }

  // ------------------------------------------------------------ Rendering
  _render() {
    this.shadowRoot.innerHTML = `
      <style>
        :host {
          /* Hell: Akzent leicht abgedunkelt, damit weiße Schrift und Akzent-Text gut lesbar bleiben (WCAG AA) */
          --shys-accent: color-mix(in srgb, var(--primary-color, #03a9f4) 70%, #000);
          --shys-on-accent: #fff;
          --shys-text: var(--primary-text-color, #212121);
          --shys-text2: var(--secondary-text-color, #727272);
          --shys-card: var(--card-background-color, var(--ha-card-background, #fff));
          --shys-bg: var(--primary-background-color, #fafafa);
          --shys-field: color-mix(in srgb, var(--shys-card) 90%, var(--shys-bg));
          --shys-line: var(--divider-color, rgba(0, 0, 0, .12));
          --shys-line-strong: color-mix(in srgb, var(--shys-text) 30%, transparent);
          --shys-ok: color-mix(in srgb, var(--success-color, #43a047) 72%, var(--shys-text));
          --shys-warn: color-mix(in srgb, var(--warning-color, #ffa600) 68%, var(--shys-text));
          --shys-err: color-mix(in srgb, var(--error-color, #db4437) 82%, var(--shys-text));
          --shys-r-card: 12px; --shys-r-ctl: 8px; --shys-r-chip: 6px;
          display: block; min-height: 100vh; background: var(--shys-bg); color: var(--shys-text);
          font-family: var(--ha-font-family-body, var(--paper-font-body1_-_font-family, Roboto, Inter, -apple-system, "Segoe UI", sans-serif));
          font-size: 14px; line-height: 1.45; -webkit-font-smoothing: antialiased;
        }
        :host([dark]) {
          --shys-accent: var(--primary-color, #03a9f4);
          --shys-on-accent: color-mix(in srgb, var(--primary-color, #03a9f4) 12%, #000);
        }
        * { box-sizing: border-box; }
        .header { position: sticky; top: 0; z-index: 4; background: var(--shys-card); border-bottom: 1px solid var(--shys-line); }
        .toolbar { display: flex; align-items: center; gap: 10px; height: var(--header-height, 56px); padding: 0 16px 0 12px; }
        .toolbar #menu:empty { display: none; }
        .toolbar img.logo { width: 24px; height: 24px; flex: none; display: block; }
        .title { font-size: 20px; font-weight: 500; line-height: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .tabs { display: flex; gap: 4px; padding: 0 8px; overflow-x: auto; scrollbar-width: none; }
        .tabs::-webkit-scrollbar { display: none; }
        .tab { font: inherit; font-size: 14px; font-weight: 500; height: 48px; padding: 0 14px; display: inline-flex; align-items: center; gap: 8px; flex: none;
          background: none; border: 0; border-bottom: 2px solid transparent; margin-bottom: -1px; color: var(--shys-text2); cursor: pointer; white-space: nowrap; }
        .tab:hover { color: var(--shys-text); }
        .tab.active { color: var(--shys-accent); border-bottom-color: var(--shys-accent); }
        .tab:focus-visible { outline: 2px solid var(--shys-accent); outline-offset: -4px; border-radius: 6px; }
        .badge { min-width: 20px; height: 20px; padding: 0 6px; border-radius: 10px; background: var(--shys-accent); color: var(--shys-on-accent); font-size: 12px; font-weight: 600; display: inline-grid; place-items: center; }
        .cnt { color: var(--shys-text2); font-weight: 400; }
        .wrap { max-width: 920px; margin: 0 auto; padding: 24px 24px 96px; }
        .card { background: var(--shys-card); border: 1px solid var(--shys-line); border-radius: var(--shys-r-card); margin-bottom: 16px; overflow: hidden; }
        .ch { padding: 16px 20px 12px; }
        .ch.split { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
        .cb { padding: 0 20px 20px; }
        .cb.top { padding-top: 16px; }
        h2 { font-size: 16px; margin: 0; font-weight: 500; line-height: 1.3; }
        .muted { color: var(--shys-text2); font-size: 13px; }
        .ch .muted { margin-top: 2px; }
        .row { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; }
        .grow { flex: 1 1 180px; min-width: 0; }
        .spacer { flex: 1 1 auto; }
        .fields { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
        .fields.four { grid-template-columns: 1fr 1.3fr 1fr 1.3fr; }
        .fl { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
        .fl > label, .fl > .lab { font-size: 12px; font-weight: 500; color: var(--shys-text2); }
        input, select, textarea { font: inherit; font-size: 14px; color: var(--shys-text); background: var(--shys-field); border: 1px solid var(--shys-line-strong);
          border-radius: var(--shys-r-ctl); padding: 0 12px; height: 40px; width: 100%; min-width: 0; }
        input::placeholder, textarea::placeholder { color: var(--shys-text2); opacity: 1; }
        select { appearance: none; -webkit-appearance: none; padding-right: 34px; cursor: pointer;
          background-image: linear-gradient(45deg, transparent 50%, var(--shys-text2) 50%), linear-gradient(135deg, var(--shys-text2) 50%, transparent 50%);
          background-position: calc(100% - 17px) 18px, calc(100% - 12px) 18px; background-size: 5px 5px; background-repeat: no-repeat; }
        select option { background: var(--shys-card); color: var(--shys-text); }
        input:focus, select:focus, textarea:focus { outline: none; border-color: var(--shys-accent); box-shadow: 0 0 0 1px var(--shys-accent); }
        input:disabled, select:disabled, textarea:disabled { opacity: .6; cursor: default; }
        textarea { height: auto; min-height: 110px; padding: 10px 12px; font-family: var(--code-font-family, "Roboto Mono", ui-monospace, monospace); font-size: 13px; resize: vertical; }
        input[type="file"] { height: auto; padding: 10px 12px; border-style: dashed; color: var(--shys-text2); cursor: pointer; }
        input[type="file"]::file-selector-button { font: inherit; font-weight: 500; font-size: 13px; margin-right: 12px; height: 30px; padding: 0 12px; border-radius: var(--shys-r-ctl);
          border: 1px solid var(--shys-line-strong); background: transparent; color: var(--shys-accent); cursor: pointer; }
        button.btn { font: inherit; font-size: 14px; font-weight: 500; height: 36px; padding: 0 16px; border-radius: var(--shys-r-ctl); border: 1px solid transparent;
          background: var(--shys-accent); color: var(--shys-on-accent); cursor: pointer; white-space: nowrap; display: inline-flex; align-items: center; gap: 8px; }
        button.btn:hover:not(:disabled) { filter: brightness(1.08); }
        button.btn.secondary { background: transparent; color: var(--shys-accent); border-color: var(--shys-line-strong); }
        button.btn.secondary:hover:not(:disabled), button.btn.text:hover:not(:disabled) { background: color-mix(in srgb, var(--shys-accent) 10%, transparent); filter: none; }
        button.btn.text { background: transparent; color: var(--shys-accent); padding: 0 10px; }
        button.btn.danger { background: transparent; color: var(--shys-err); padding: 0 10px; }
        button.btn.danger:hover:not(:disabled) { background: color-mix(in srgb, var(--error-color, #db4437) 10%, transparent); filter: none; }
        button.btn.sm { height: 32px; font-size: 13px; padding: 0 12px; }
        button.btn.sm.text, button.btn.sm.danger { padding: 0 8px; }
        button.btn.field-h { height: 40px; }
        button.btn:disabled { opacity: .45; cursor: default; }
        button.btn:focus-visible { outline: 2px solid var(--shys-accent); outline-offset: 2px; }
        .code { font-family: var(--code-font-family, "Roboto Mono", ui-monospace, monospace); font-size: 13px; letter-spacing: .2px; word-break: break-all; }
        .src { display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: var(--shys-r-chip); font-size: 12px; font-weight: 500; white-space: nowrap;
          background: color-mix(in srgb, var(--shys-text) 8%, transparent); color: var(--shys-text); }
        .src.ok, .pill.on { background: color-mix(in srgb, var(--success-color, #43a047) 16%, transparent); color: var(--shys-ok); }
        .src.hl, .pill.offline { background: color-mix(in srgb, var(--warning-color, #ffa600) 18%, transparent); color: var(--shys-warn); }
        .src.err { background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); color: var(--shys-err); }
        .src.acc { background: color-mix(in srgb, var(--shys-accent) 14%, transparent); color: var(--shys-accent); }
        .pill { display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: var(--shys-r-chip); font-size: 12px; font-weight: 500; white-space: nowrap; }
        .pill.off { background: color-mix(in srgb, var(--shys-text) 8%, transparent); color: var(--shys-text2); }
        .lastrow { flex-wrap: nowrap; padding: 16px 20px; }
        .lastrow .info { flex: 1 1 auto; min-width: 0; }
        .lastrow .pname { font-size: 16px; }
        .lastrow .code { color: var(--shys-text2); display: block; margin-top: 2px; }
        .item { padding: 16px 20px; border-top: 1px solid var(--shys-line); }
        .item .head { display: flex; justify-content: space-between; align-items: baseline; gap: 6px 16px; flex-wrap: wrap; margin-bottom: 12px; }
        .item .head .code { font-size: 15px; font-weight: 500; }
        .acts { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-top: 12px; }
        .product { display: flex; align-items: center; gap: 16px; padding: 12px 20px; border-top: 1px solid var(--shys-line); }
        .product .info { flex: 1 1 auto; min-width: 0; }
        .product.edit { background: color-mix(in srgb, var(--shys-text) 4%, var(--shys-card)); display: block; }
        .product.edit .code { display: block; margin-bottom: 10px; font-weight: 500; }
        .pname { font-weight: 500; font-size: 15px; line-height: 1.3; overflow-wrap: anywhere; }
        .meta { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; margin-top: 3px; color: var(--shys-text2); font-size: 12px; }
        .meta .code { font-size: 12px; }
        .dot { width: 3px; height: 3px; border-radius: 50%; background: currentColor; opacity: .7; flex: none; }
        .product .actions { display: flex; gap: 8px; flex: none; flex-wrap: wrap; justify-content: flex-end; }
        .listtools { padding: 16px 20px 12px; display: flex; gap: 12px; align-items: center; }
        .searchbox { position: relative; flex: 1 1 auto; min-width: 0; }
        .searchbox svg { position: absolute; left: 12px; top: 10px; width: 20px; height: 20px; fill: none; stroke: var(--shys-text2); stroke-width: 1.8; stroke-linecap: round; pointer-events: none; }
        .searchbox input { padding-left: 40px; }
        .empty { text-align: center; padding: 28px 20px; color: var(--shys-text2); }
        .card.empty { padding: 32px 20px; }
        .srow { display: grid; grid-template-columns: minmax(0, 1fr) minmax(220px, 300px); gap: 8px 24px; align-items: center; padding: 14px 20px; border-top: 1px solid var(--shys-line); }
        .srow.start { align-items: start; }
        .srow .l b { display: block; font-weight: 500; font-size: 14px; }
        .srow .l .muted { margin-top: 2px; }
        .srow .ctl { min-width: 0; }
        .srow.switchrow { grid-template-columns: minmax(0, 1fr) auto; cursor: pointer; }
        .switch { appearance: none; -webkit-appearance: none; position: relative; width: 44px; height: 24px; flex: none; margin: 0; padding: 0; border-radius: 12px;
          border: 2px solid var(--shys-line-strong); background: transparent; cursor: pointer; transition: background .15s, border-color .15s; box-shadow: none; }
        .switch::after { content: ""; position: absolute; top: 3px; left: 3px; width: 14px; height: 14px; border-radius: 50%; background: var(--shys-text2); transition: transform .15s, background .15s; }
        .switch:checked { background: var(--shys-accent); border-color: var(--shys-accent); }
        .switch:checked::after { transform: translateX(20px); background: var(--shys-on-accent); }
        .switch:focus-visible { outline: 2px solid var(--shys-accent); outline-offset: 2px; }
        label.check { display: flex; gap: 12px; align-items: flex-start; font-size: 14px; padding: 8px 0; cursor: pointer; }
        label.check input { width: 18px; height: 18px; margin: 2px 0 0; padding: 0; flex: none; accent-color: var(--shys-accent); }
        label.check .sub { display: block; font-size: 12px; color: var(--shys-text2); font-family: var(--code-font-family, "Roboto Mono", ui-monospace, monospace); overflow-wrap: anywhere; }
        .checklist { display: flex; flex-direction: column; }
        .grp { padding: 14px 20px 6px; border-top: 1px solid var(--shys-line); }
        .grp h3 { margin: 0; font-size: 13px; font-weight: 500; display: flex; gap: 8px; align-items: center; }
        .grp .muted { margin: 3px 0 2px; }
        .catrow { display: grid; grid-template-columns: 24px minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 12px 20px; border-top: 1px solid var(--shys-line); cursor: pointer; }
        .catrow input { width: 18px; height: 18px; margin: 0; padding: 0; accent-color: var(--shys-accent); }
        .catrow .num { text-align: right; font-size: 13px; color: var(--shys-text2); }
        .catrow .num b { color: var(--shys-text); font-weight: 500; }
        .stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px 16px; border-top: 1px solid var(--shys-line); padding-top: 14px; }
        .stat .v { font-size: 22px; font-weight: 500; line-height: 1.2; }
        .stat .l { font-size: 12px; color: var(--shys-text2); margin-top: 2px; }
        .bar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; padding: 16px 20px; border-top: 1px solid var(--shys-line); }
        .license { font-size: 12px; line-height: 1.55; color: var(--shys-text2); padding: 0 20px 16px; }
        .license a { color: var(--shys-accent); }
        .busy { display: flex; flex-direction: column; gap: 10px; padding: 14px 20px; margin-bottom: 16px; border: 1px solid var(--shys-line); border-radius: var(--shys-r-card); background: var(--shys-card); }
        .progress { height: 4px; border-radius: 2px; overflow: hidden; background: color-mix(in srgb, var(--shys-accent) 18%, transparent); position: relative; }
        .progress::after { content: ""; position: absolute; top: 0; bottom: 0; width: 35%; border-radius: 2px; background: var(--shys-accent); animation: shys-indet 1.4s ease-in-out infinite; }
        @keyframes shys-indet { 0% { left: -35%; } 100% { left: 100%; } }
        .note { margin-bottom: 16px; padding: 10px 14px; border-radius: var(--shys-r-ctl); background: color-mix(in srgb, var(--shys-text) 6%, transparent); font-size: 13px; color: var(--shys-text); }
        .savebar { position: sticky; bottom: 12px; z-index: 3; display: flex; justify-content: flex-end; align-items: center; gap: 8px 16px; flex-wrap: wrap;
          padding: 12px 16px 12px 20px; background: var(--shys-card); border: 1px solid var(--shys-line); border-radius: var(--shys-r-card);
          box-shadow: 0 -6px 16px -10px rgba(0, 0, 0, .35); }
        .msg { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); z-index: 10; max-width: min(640px, calc(100vw - 32px)); padding: 12px 16px; border-radius: 8px;
          background: #323232; color: #fff; font-size: 14px; box-shadow: 0 3px 10px rgba(0, 0, 0, .3); }
        .msg.error { background: var(--error-color, #b3261e); }
        .with-savebar .msg { bottom: 92px; }
        @media (max-width: 720px) {
          .wrap { padding: 16px 12px 96px; }
          .savebar { padding: 10px 12px; }
          .savebar .muted { display: none; }
          .savebar .btn { flex: 1 1 auto; justify-content: center; }
          .with-savebar .msg { bottom: 84px; }
          .fields, .fields.four { grid-template-columns: minmax(0, 1fr); }
          .product { flex-direction: column; align-items: stretch; gap: 10px; }
          .product .actions { justify-content: flex-start; }
          .srow { grid-template-columns: minmax(0, 1fr); }
          .srow.switchrow { grid-template-columns: minmax(0, 1fr) auto; }
          .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
          .catrow { grid-template-columns: 24px minmax(0, 1fr); }
          .catrow .num { grid-column: 2; text-align: left; }
          .lastrow { flex-wrap: wrap; }
          .ch, .cb, .item, .product, .srow, .grp, .catrow, .bar, .listtools, .lastrow { padding-left: 16px; padding-right: 16px; }
          .license { padding-left: 16px; padding-right: 16px; }
          .item .acts .spacer { display: none; }
        }
      </style>
      <div class="header">
        <div class="toolbar"><span id="menu"></span><img class="logo" src="${esc(ICON_URL)}" alt="" width="24" height="24" />
          <span class="title">${esc(PANEL_TITLE)}</span></div>
        <div class="tabs" id="tabs" role="tablist"></div>
      </div>
      <div class="wrap" id="content"></div>`;
    try {
      const btn = document.createElement("ha-menu-button");
      btn.hass = this._hass;
      btn.narrow = this._narrow;
      this.shadowRoot.getElementById("menu").appendChild(btn);
      this._menuButton = btn;
    } catch (_e) {
      /* außerhalb von HA egal */
    }
    const content = this.shadowRoot.getElementById("content");
    content.addEventListener("click", (ev) => this._onClick(ev));
    content.addEventListener("input", (ev) => this._onInput(ev));
    content.addEventListener("change", (ev) => this._onChange(ev));
    this.shadowRoot.getElementById("tabs").addEventListener("click", (ev) => this._onClick(ev));
    this._renderContent();
  }

  _todoOptions(selected, withDefault = true) {
    const opts = withDefault
      ? [`<option value="">Standard (${esc(this._data.todo_entity || "")})</option>`]
      : [];
    for (const t of this._todoLists) {
      opts.push(`<option value="${esc(t.id)}" ${t.id === selected ? "selected" : ""}>${esc(t.name)}</option>`);
    }
    return opts.join("");
  }

  _renderContent() {
    const content = this.shadowRoot && this.shadowRoot.getElementById("content");
    if (!content) return;
    // Fokus und Eingaben beim Neuzeichnen erhalten
    const active = this.shadowRoot.activeElement;
    const focusKey = active && active.dataset ? active.dataset.key : null;
    const saved = {};
    content.querySelectorAll("[data-key]").forEach((el) => {
      if ("value" in el && el.type !== "file") saved[el.dataset.key] = el.type === "checkbox" ? el.checked : el.value;
    });

    const pendingCount = (this._data.pending || []).length;
    const tabs = [
      ["pending", `Unbekannte Scans${pendingCount ? `<span class="badge">${pendingCount}</span>` : ""}`],
      ["products", `Produktdatenbank <span class="cnt">${fmtNum((this._data.products || []).length)}</span>`],
      ["tools", "Test &amp; Backup"],
      ["catalog", "Offline-Katalog"],
      ["settings", "Einstellungen"],
    ];
    const tabBar = this.shadowRoot.getElementById("tabs");
    if (tabBar) {
      tabBar.innerHTML = tabs
        .map(([id, label]) => `<button class="tab ${this._tab === id ? "active" : ""}" role="tab" aria-selected="${this._tab === id}" data-action="tab" data-tab="${id}">${label}</button>`)
        .join("");
    }
    let html = "";
    if (this._message) html += `<div class="msg ${this._message.error ? "error" : ""}" role="status">${esc(this._message.text)}</div>`;
    if (!this._loaded) html += `<div class="card empty">Lade …</div>`;
    else if (this._tab === "pending") html += this._renderPending();
    else if (this._tab === "products") html += this._renderProducts();
    else if (this._tab === "settings") html += this._renderSettings();
    else if (this._tab === "catalog") html += this._renderCatalog();
    else html += this._renderTools();
    content.classList.toggle("with-savebar", this._loaded && this._tab === "settings" && !!this._settings);
    content.innerHTML = html;

    content.querySelectorAll("[data-key]").forEach((el) => {
      const key = el.dataset.key;
      if (key in saved && el.type !== "file") {
        if (el.type === "checkbox") el.checked = saved[key];
        else if (el.tagName !== "SELECT" || saved[key] !== "") el.value = saved[key];
      }
    });
    if (focusKey) {
      const el = content.querySelector(`[data-key="${CSS.escape(focusKey)}"]`);
      if (el) {
        el.focus();
        if (typeof el.setSelectionRange === "function" && el.type === "text") {
          const len = el.value.length;
          el.setSelectionRange(len, len);
        }
      }
    }
  }

  _renderLast() {
    const r = this._data.last_result;
    if (!r) return "";
    const undo = this._data.last_undoable_scan;
    const canUndo = !!(
      undo && r && undo.ean === r.ean && (r.action === "added" || r.action === "incremented")
    );
    const statusLabel = r.action === "undone" ? "Rückgängig gemacht" : (STATUS_LABELS[r.status] || r.status);
    const tone = r.action === "undone" ? "" : (r.status === "ok" ? "ok" : (r.status === "error" ? "err" : "hl"));
    const undoBtn = canUndo
      ? `<button class="btn secondary" data-action="undo" data-undo-id="${esc(undo.undo_id)}">${ICON_UNDO}Rückgängig</button>`
      : "";
    const displayName = r.name && r.name !== r.ean ? r.name : "";
    return `<div class="card"><div class="row lastrow">
      <div class="info"><div class="muted">Letzter Scan · ${esc(fmtDate(r.timestamp))}</div>
        <div class="pname grow">${esc(displayName)}</div><span class="code">${esc(r.ean)}</span></div>
      <span class="src ${tone}">${esc(statusLabel)}</span>
      ${undoBtn}</div></div>`;
  }

  _renderPending() {
    const pending = this._data.pending || [];
    let html = this._renderLast();
    if (!pending.length) {
      return html + `<div class="card empty">Keine unbekannten Scans. Alles angelernt.</div>`;
    }
    html += `<div class="card"><div class="ch"><h2>Unbekannte Scans</h2><div class="muted">Einmal einen Namen vergeben – ab dem nächsten Scan kennt Home Assistant das Produkt.</div></div>`;
    for (const p of pending) {
      const k = esc(p.ean);
      html += `<div class="item">
        <div class="head"><span class="code">${k}</span>
          <span class="muted">${esc(p.scan_count)}× gescannt · zuletzt ${esc(fmtDate(p.last_seen))}${p.device ? ` · ${esc(p.device)}` : ""}</span></div>
        <div class="fields">
          <div class="fl"><label>Name</label><input type="text" data-key="pname-${k}" placeholder="z. B. Milch 1,5 %" /></div>
          <div class="fl"><label>Marke (optional)</label><input type="text" data-key="pbrand-${k}" placeholder="Marke" /></div>
          <div class="fl"><label>Einkaufsliste</label><select data-key="plist-${k}">${this._todoOptions("")}</select></div>
        </div>
        <div class="acts">
          <button class="btn" data-action="learn-pending" data-ean="${k}">Speichern &amp; auf Liste</button>
          <button class="btn secondary" data-action="learn-pending-only" data-ean="${k}">Nur speichern</button>
          <span class="spacer"></span>
          <button class="btn danger" data-action="dismiss" data-ean="${k}">Verwerfen</button>
        </div>
      </div>`;
    }
    return html + `</div>`;
  }

  _renderProducts() {
    const q = this._search.trim().toLowerCase();
    const all = this._data.products || [];
    const products = all.filter(
      (p) => !q || [p.ean, p.name, p.brand].some((v) => String(v || "").toLowerCase().includes(q)),
    );
    let html = `<div class="card"><div class="ch"><h2>Eigenen Code anlegen</h2>
      <div class="muted">Für lose Ware, selbst gedruckte QR-/EAN-Sticker oder Produkte ohne Treffer.</div></div>
      <div class="cb"><div class="fields four">
        <div class="fl"><label>Code</label><input type="text" data-key="new-ean" placeholder="EAN, QR-Inhalt …" /></div>
        <div class="fl"><label>Name</label><input type="text" data-key="new-name" placeholder="Name" /></div>
        <div class="fl"><label>Marke (optional)</label><input type="text" data-key="new-brand" placeholder="Marke" /></div>
        <div class="fl"><label>Einkaufsliste</label><select data-key="new-list">${this._todoOptions("")}</select></div>
      </div>
      <div class="acts"><button class="btn" data-action="create">Anlegen</button></div></div></div>`;
    html += `<div class="card"><div class="listtools">
      <div class="searchbox">${ICON_SEARCH}<input type="text" data-key="search" placeholder="Suchen (Name, Marke, Code)" value="${esc(this._search)}" /></div>
      <span class="muted">${q ? `${fmtNum(products.length)} von ${fmtNum(all.length)}` : `${fmtNum(all.length)} Produkte`}</span></div>`;
    if (!products.length) {
      html += `<div class="empty" style="border-top:1px solid var(--shys-line)">${q ? "Nichts gefunden." : "Noch keine Produkte gespeichert. Einfach scannen!"}</div>`;
    }
    for (const p of products) {
      const k = esc(p.ean);
      if (this._editing === p.ean) {
        html += `<div class="product edit"><span class="code">${k}</span>
          <div class="fields">
            <div class="fl"><label>Name</label><input type="text" data-key="ename-${k}" value="${esc(p.name)}" placeholder="Name" /></div>
            <div class="fl"><label>Marke</label><input type="text" data-key="ebrand-${k}" value="${esc(p.brand || "")}" placeholder="Marke" /></div>
            <div class="fl"><label>Einkaufsliste</label><select data-key="elist-${k}">${this._todoOptions(p.target_list || "")}</select></div>
          </div>
          <div class="acts">
            <button class="btn sm" data-action="save-edit" data-ean="${k}">Speichern</button>
            <button class="btn sm secondary" data-action="cancel-edit">Abbrechen</button>
          </div></div>`;
      } else {
        html += `<div class="product"><div class="info">
          <div class="pname">${esc(p.brand ? `${p.brand} · ${p.name}` : p.name)}</div>
          <div class="meta"><span class="code">${k}</span><span class="dot"></span><span>${esc(p.scan_count || 0)}× gescannt</span><span class="dot"></span><span class="src">${esc(SOURCE_LABELS[p.source] || p.source || "?")}</span>${p.target_list ? `<span class="dot"></span><span>→ ${esc(this._listName(p.target_list))}</span>` : ""}</div>
          </div>
          <div class="actions">
            <button class="btn sm secondary" data-action="add" data-ean="${k}">Auf Liste</button>
            <button class="btn sm text" data-action="edit" data-ean="${k}">Bearbeiten</button>
            <button class="btn sm danger" data-action="delete" data-ean="${k}">Löschen</button>
          </div></div>`;
      }
    }
    return html + `</div>`;
  }

  _listName(entityId) {
    const st = this._hass && this._hass.states && this._hass.states[entityId];
    return (st && st.attributes && st.attributes.friendly_name) || entityId;
  }

  get _isAdmin() {
    return !!(this._hass && this._hass.user && this._hass.user.is_admin);
  }

  async _loadSettings(force = false) {
    if (this._settings && !force) return;
    try {
      this._settings = await this._ws("get_settings");
    } catch (err) {
      this._flash(`Einstellungen konnten nicht geladen werden: ${err.message || err}`, true);
    }
  }

  _selectOptions(options, selected) {
    return options
      .map(([value, label]) => `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(label)}</option>`)
      .join("");
  }

  _notifyEntries() {
    const st = this._settings || {};
    if (Array.isArray(st.notify_service_entries) && st.notify_service_entries.length) return st.notify_service_entries;
    return (st.available_notify_services || []).map((svc) => {
      const name = String(svc || "").startsWith("notify.") ? svc.slice(7) : String(svc || "");
      const phone = name.startsWith("mobile_app_");
      const label = phone ? name.slice(11).replace(/_/g, " ") : name.replace(/_/g, " ");
      return { service: svc, type: phone ? "phone" : "service", name: label, label: `${phone ? "Handy" : "Dienst"} · ${label}` };
    });
  }

  _collectSettings() {
    const quick = [];
    const notify = [];
    this.shadowRoot.querySelectorAll("[data-quick]").forEach((el) => {
      if (el.checked) quick.push(el.dataset.quick);
    });
    this.shadowRoot.querySelectorAll("[data-notify]").forEach((el) => {
      if (el.checked) notify.push(el.dataset.notify);
    });
    const custom = this._val("notify-custom");
    if (custom) {
      for (const part of custom.split(/[\s,;]+/)) {
        if (part) notify.push(part);
      }
    }
    return {
      todo_entity: this._val("set-todo"),
      quick_lists: quick,
      duplicate_mode: this._val("set-duplicate"),
      unknown_mode: this._val("set-unknown"),
      name_format: this._val("set-format"),
      notify_services: notify,
      notify_only_home: !!this._val("set-only-home"),
      notify_on_success: !!this._val("set-on-success"),
      use_offline_catalog: !!this._val("set-offline"),
      catalog_base_url: this._val("set-catalog-url"),
      use_openfoodfacts: !!this._val("set-off"),
      use_eansuche: !!this._val("set-eansuche"),
      opengtindb_query_id: this._val("set-opengtindb"),
      user_agent: this._val("set-user-agent"),
      esphome_device_prefix: this._val("set-esphome"),
    };
  }

  _renderSettings() {
    if (!this._settings) return `<div class="card empty">Lade Einstellungen …</div>`;
    const s = this._settings.settings || {};
    const todos = this._settings.available_todo_lists || [];
    const notifies = this._notifyEntries();
    const disabled = this._isAdmin ? "" : "disabled";
    const todoOptions = todos.length
      ? todos.map((t) => `<option value="${esc(t.entity_id)}" ${t.entity_id === s.todo_entity ? "selected" : ""}>${esc(t.name)}</option>`).join("")
      : `<option value="${esc(s.todo_entity || "")}" selected>${esc(s.todo_entity || "")}</option>`;
    const selectedQuick = new Set(s.quick_lists || []);
    const selectedNotify = new Set(s.notify_services || []);
    const quickBoxes = todos.length
      ? todos.map((t) => {
          const checked = selectedQuick.has(t.entity_id) ? "checked" : "";
          return `<label class="check"><input type="checkbox" data-key="quick-${esc(t.entity_id)}" data-quick="${esc(t.entity_id)}" ${checked} ${disabled} /><span>${esc(t.name)}<span class="sub">${esc(t.entity_id)}</span></span></label>`;
        }).join("")
      : `<div class="muted">Keine To-do-Listen gefunden. Lege zuerst eine Einkaufsliste in Home Assistant an.</div>`;
    const notifyGroups = [
      ["phone", "Handys", "Home-Assistant-App", ""],
      ["watch", "Uhren", "Wear OS", "Bekommen dieselbe Nachricht wie Handys. Ob Antwort-Buttons und Textfeld auf der Uhr funktionieren, hängt von der Uhr-App ab."],
      ["service", "Sonstige Benachrichtigungsdienste", "", "Erhalten nur Titel und Text. Antwort-Buttons (Produkt benennen, Listen, Verwerfen, Rückgängig) gibt es nur in der Home-Assistant-App."],
    ];
    const notifyBoxes = notifies.length
      ? notifyGroups.map(([type, title, chip, hint]) => {
          const items = notifies.filter((e) => e.type === type);
          if (!items.length) return "";
          const boxes = items.map((e) => {
            const svc = e.service;
            const checked = selectedNotify.has(svc) ? "checked" : "";
            return `<label class="check"><input type="checkbox" data-key="nfy-${esc(svc)}" data-notify="${esc(svc)}" ${checked} ${disabled} /><span>${esc(e.label || svc)}<span class="sub">${esc(svc)}</span></span></label>`;
          }).join("");
          return `<div class="grp"><h3>${esc(title)}${chip ? ` <span class="src">${esc(chip)}</span>` : ""}</h3>${hint ? `<div class="muted">${esc(hint)}</div>` : ""}<div class="checklist">${boxes}</div></div>`;
        }).join("")
      : `<div class="grp"><div class="muted">Kein Notify-Dienst gefunden. Die Home-Assistant-App erscheint hier, sobald sie eingerichtet ist.</div></div>`;
    const row = (id, title, hint, control, start = false) => `<div class="srow ${start ? "start" : ""}"><div class="l"><label for="${id}"><b>${title}</b></label>${hint ? `<div class="muted">${hint}</div>` : ""}</div><div class="ctl">${control}</div></div>`;
    const sw = (key, title, hint, on) => `<label class="srow switchrow"><span class="l"><b>${title}</b>${hint ? `<span class="muted" style="display:block">${hint}</span>` : ""}</span><input type="checkbox" class="switch" role="switch" data-key="${key}" ${on ? "checked" : ""} ${disabled} /></label>`;
    const adminNote = this._isAdmin
      ? ""
      : `<div class="note">Einstellungen dürfen nur Administratoren ändern. Du siehst hier den aktuellen Stand.</div>`;
    return `${adminNote}
      <div class="card"><div class="ch"><h2>Einkaufsliste &amp; Verhalten</h2></div>
        ${row("set-todo", "Standard-Einkaufsliste", "Hierhin kommen gescannte Produkte.", `<select id="set-todo" data-key="set-todo" ${disabled}>${todoOptions}</select>`)}
        ${row("set-duplicate", "Schon auf der Liste", "Was passiert, wenn ein Produkt schon eingetragen ist.", `<select id="set-duplicate" data-key="set-duplicate" ${disabled}>${this._selectOptions([
          ["increment", "Menge hochzählen (2x, 3x …)"],
          ["skip", "Nicht nochmal eintragen"],
          ["allow", "Trotzdem nochmal eintragen"],
        ], s.duplicate_mode)}</select>`)}
        ${row("set-unknown", "Unbekannte Codes", "Umgang mit Codes ohne Treffer.", `<select id="set-unknown" data-key="set-unknown" ${disabled}>${this._selectOptions([
          ["pending_only", "Nur zum Anlernen merken"],
          ["add_ean_and_pending", "Code auf die Liste setzen und merken"],
        ], s.unknown_mode)}</select>`)}
        ${row("set-format", "Text auf der Liste", "So erscheint der Eintrag auf der Liste.", `<select id="set-format" data-key="set-format" ${disabled}>${this._selectOptions([
          ["brand_product", "Marke + Produkt"],
          ["product_only", "Nur Produkt"],
        ], s.name_format)}</select>`)}
        <div class="srow start"><div class="l"><b>Zusätzliche Schnell-Listen für Push-Antworten</b><div class="muted">Wenn mindestens eine weitere Liste gewählt ist, erscheinen in der Unbekannt-Nachricht zwei Antwort-Buttons.</div></div>
          <div class="ctl checklist">${quickBoxes}</div></div>
      </div>
      <div class="card"><div class="ch"><h2>Push-Benachrichtigungen</h2><div class="muted">Empfänger für Benachrichtigungen bei unbekannten Scans und Erfolgsmeldungen.</div></div>
        ${notifyBoxes}
        ${row("notify-custom", "Eigener Notify-Dienst (optional)", "Für eigene Notify-Gruppen. Mehrere Angaben mit Komma oder Leerzeichen trennen.", `<input id="notify-custom" type="text" data-key="notify-custom" placeholder="z. B. notify.familie" ${disabled} />`)}
        ${sw("set-only-home", "Nur an anwesende Personen senden", "", !!s.notify_only_home)}
        ${sw("set-on-success", "Kurze Erfolgs-Push mit Rückgängig-Button", "", !!s.notify_on_success)}
        <div class="bar"><button class="btn secondary" data-action="test-push" ${disabled}>Test-Push senden</button></div>
      </div>
      <div class="card"><div class="ch split"><div><h2>Produkt-Quellen &amp; Scanner</h2>
        <div class="muted">Reihenfolge beim Scan: eigene Produktdatenbank → lokaler Offline-Katalog → Online-APIs.</div></div>
        ${this._fullyOffline(s) ? '<span class="pill offline">100 % offline</span>' : ""}</div>
        ${sw("set-offline", "Lokalen Offline-Katalog nutzen", "Ohne Internet, in unter 1 ms. Herunterladen im Tab „Offline-Katalog“. Offline-Katalog an und Online-APIs aus = 100 % offline.", s.use_offline_catalog !== false)}
        ${sw("set-off", "Open Food Facts abfragen", "", !!s.use_openfoodfacts)}
        ${sw("set-eansuche", "ean-suche.net abfragen", "", !!s.use_eansuche)}
        ${row("set-opengtindb", "OpengtinDB-QueryID", "Optional. Leer = aus.", `<input id="set-opengtindb" type="text" data-key="set-opengtindb" value="${esc(s.opengtindb_query_id || "")}" placeholder="leer = aus" ${disabled} />`)}
        ${row("set-user-agent", "User-Agent", "Wird bei Online-Abfragen mitgesendet.", `<input id="set-user-agent" type="text" data-key="set-user-agent" value="${esc(s.user_agent || "")}" ${disabled} />`)}
        ${row("set-esphome", "ESPHome-Gerät für Rückmeldung", "Optional, z. B. barcode-scanner.", `<input id="set-esphome" type="text" data-key="set-esphome" value="${esc(s.esphome_device_prefix || "")}" placeholder="z. B. barcode-scanner" ${disabled} />`)}
        ${row("set-catalog-url", "Adresse des Offline-Katalogs", "Optional. Leer = Standard (GitHub-Release offline-catalog-de).", `<input id="set-catalog-url" type="text" data-key="set-catalog-url" value="${esc(s.catalog_base_url || "")}" placeholder="${esc(this._settings.default_catalog_base_url || "leer = Standard")}" ${disabled} />`)}
      </div>
      <div class="savebar"><span class="muted">Änderungen werden erst mit „Einstellungen speichern“ übernommen.</span>
        <button class="btn" data-action="save-settings" ${disabled}>Einstellungen speichern</button></div>`;
  }

  _fullyOffline(s) {
    return !!(s && s.use_offline_catalog !== false && !s.use_openfoodfacts && !s.use_eansuche && !s.opengtindb_query_id);
  }

  async _loadCatalog(force = false) {
    if (this._catalog && !force) return;
    try {
      this._catalog = await this._ws("catalog_status");
      if (!this._catalogSel) {
        const installed = this._catalog.installed_categories || [];
        this._catalogSel = new Set(installed.length ? installed : CATALOG_CATEGORIES.map(([k]) => k));
      }
    } catch (err) {
      this._flash(`Offline-Katalog: Status nicht abrufbar: ${err.message || err}`, true);
    }
  }

  _selectedCategories() {
    const boxes = this.shadowRoot.querySelectorAll("[data-catsel]");
    if (!boxes.length) return [...(this._catalogSel || [])];
    const result = [];
    boxes.forEach((el) => {
      if (el.checked) result.push(el.dataset.catsel);
    });
    return result;
  }

  _renderCatalog() {
    const st = this._catalog;
    if (!st) return `<div class="card empty">Lade Offline-Katalog …</div>`;
    const remote = this._catalogRemote;
    const remoteByKey = Object.fromEntries(((remote && remote.categories) || []).map((c) => [c.key, c]));
    const counts = st.counts || {};
    const sel = this._catalogSel || new Set();
    const disabled = this._isAdmin && !this._catalogBusy ? "" : "disabled";
    const busy = this._catalogBusy
      ? `<div class="busy" role="status"><span>${esc(this._catalogBusy)}</span><div class="progress"></div></div>`
      : "";
    const state = st.installed
      ? `<span class="pill on">Installiert</span>`
      : `<span class="pill off">Nicht installiert</span>`;
    const disabledHint = st.installed && st.enabled === false
      ? `<div class="note" style="margin:14px 0 0">Hinweis: Im Tab „Einstellungen“ ist „Lokalen Offline-Katalog nutzen“ ausgeschaltet – Scans nutzen den Katalog gerade nicht.</div>`
      : "";
    const update = remote
      ? (remote.update_available
        ? `<div class="row" style="margin-top:14px;gap:8px"><span class="pill offline">Update verfügbar</span><span class="muted">Online-Stand vom ${esc(fmtDate(remote.generated_at))}.</span></div>`
        : `<div class="muted" style="margin-top:14px">Online-Stand vom ${esc(fmtDate(remote.generated_at))}${st.installed ? " – du bist aktuell." : "."}</div>`)
      : "";
    let html = busy + `<div class="card"><div class="ch split"><div><h2>Deutscher Offline-Katalog</h2>
      <div class="muted">Komplett lokal in Home Assistant – ohne Internet, ohne API-Limits.</div></div>${state}</div>
      <div class="cb"><div class="stats">
        <div class="stat"><div class="v">${st.installed ? fmtNum(st.total_count) : "–"}</div><div class="l">Produkte</div></div>
        <div class="stat"><div class="v">${st.installed ? esc(fmtMB(st.size_bytes)) : "–"}</div><div class="l">Speicher auf der Platte</div></div>
        <div class="stat"><div class="v">${st.installed ? esc(fmtDate(st.generated_at)) : "–"}</div><div class="l">Datenstand</div></div>
        <div class="stat"><div class="v">${st.installed ? esc(fmtDate(st.downloaded_at)) : "–"}</div><div class="l">Heruntergeladen</div></div>
      </div>${update}${disabledHint}</div></div>`;

    const rows = CATALOG_CATEGORIES.map(([key, label, source]) => {
      const r = remoteByKey[key];
      const local = st.installed && (st.installed_categories || []).includes(key)
        ? `<b>${fmtNum(counts[key])} installiert</b>`
        : "nicht installiert";
      const online = r ? ` · online ${fmtNum(r.count)} · ${esc(fmtMB(r.size_bytes))}` : "";
      return `<label class="catrow"><input type="checkbox" data-key="catsel-${key}" data-catsel="${key}" ${sel.has(key) ? "checked" : ""} ${disabled} />
        <span><span class="pname" style="font-size:14px">${esc(label)}</span><span class="muted"> · ${esc(source)}</span></span>
        <span class="num">${local}${online}</span></label>`;
    }).join("");
    const adminNote = this._isAdmin ? "" : `<div class="muted" style="padding:0 20px 12px">Laden und Löschen dürfen nur Administratoren.</div>`;
    html += `<div class="card"><div class="ch"><h2>Kategorien wählen</h2>
      <div class="muted">Nur die angehakten Kategorien werden geladen. Abgewählte Kategorien verschwinden beim nächsten Laden aus dem Katalog.</div></div>
      ${rows}${adminNote}
      <div class="bar">
        <button class="btn" data-action="catalog-download" ${disabled}>${st.installed ? "Katalog aktualisieren" : "Katalog laden"}</button>
        <button class="btn secondary" data-action="catalog-check" ${this._catalogBusy ? "disabled" : ""}>Nach Updates prüfen</button>
        <span class="spacer"></span>
        <button class="btn danger" data-action="catalog-delete" ${disabled || (st.installed ? "" : "disabled")}>Offline-Katalog löschen</button>
      </div>
      <div class="license">Datenquellen: <a href="https://world.openfoodfacts.org" target="_blank" rel="noopener">Open Food Facts</a>,
        <a href="https://world.openbeautyfacts.org" target="_blank" rel="noopener">Open Beauty Facts</a>,
        <a href="https://world.openproductsfacts.org" target="_blank" rel="noopener">Open Products Facts</a>,
        <a href="https://world.openpetfoodfacts.org" target="_blank" rel="noopener">Open Pet Food Facts</a> –
        lizenziert unter der <a href="https://opendatacommons.org/licenses/odbl/1-0/" target="_blank" rel="noopener">Open Database License (ODbL) 1.0</a>.
        Gefiltert auf in Deutschland erhältliche Produkte mit gültiger EAN.</div></div>`;

    html += `<div class="card"><div class="ch"><h2>Offline-Suche</h2></div>`;
    if (!st.installed) {
      return html + `<div class="empty" style="border-top:1px solid var(--shys-line)">Lade zuerst den Offline-Katalog, um darin zu suchen.</div></div>`;
    }
    const catOpts = [["", "Alle Kategorien"], ...CATALOG_CATEGORIES.filter(([k]) => (st.installed_categories || []).includes(k)).map(([k, l]) => [k, l])];
    html += `<div class="cb"><div class="row">
        <div class="searchbox grow">${ICON_SEARCH}<input type="text" data-key="catalog-query" placeholder="Name, Marke oder EAN (z. B. Haribo, Zahnpasta, 4001686)" value="${esc(this._catalogQuery)}" /></div>
        <select data-key="catalog-cat" style="width:auto;flex:0 1 220px">${this._selectOptions(catOpts, this._catalogCat)}</select>
        <button class="btn field-h" data-action="catalog-search">Suchen</button>
      </div></div>`;
    const results = this._catalogResults;
    if (results && !results.length) html += `<div class="empty" style="border-top:1px solid var(--shys-line)">Nichts gefunden.</div>`;
    for (const item of results || []) {
      const k = esc(item.ean);
      const own = item.in_own_db
        ? `<span class="src acc">In eigener DB${item.own_name && item.own_name !== item.name ? `: ${esc(item.own_name)}` : ""}</span>`
        : "";
      html += `<div class="product"><div class="info">
          <div class="pname">${esc(item.brand ? `${item.brand} · ${item.name}` : item.name)}</div>
          <div class="meta"><span class="code">${k}</span><span class="dot"></span><span class="src">${esc(CATALOG_LABELS[item.category] || item.category)}</span>${own}</div>
        </div>
        <div class="actions">
          <button class="btn sm" data-action="catalog-add-list" data-ean="${k}">Auf Einkaufsliste</button>
          ${item.in_own_db ? "" : `<button class="btn sm secondary" data-action="catalog-add" data-ean="${k}">In eigene DB übernehmen</button>`}
        </div></div>`;
    }
    return html + `</div>`;
  }

  async _runCatalogSearch() {
    const query = (this._catalogQuery || "").trim();
    if (!query) {
      this._catalogResults = null;
      this._renderContent();
      return;
    }
    const seq = (this._catalogSeq = (this._catalogSeq || 0) + 1);
    try {
      const res = await this._ws("catalog_search", { query, category: this._catalogCat || null, limit: 30 });
      if (seq !== this._catalogSeq) return;
      this._catalogResults = res.results || [];
    } catch (err) {
      this._flash(`Suche fehlgeschlagen: ${err.message || err}`, true);
      return;
    }
    this._renderContent();
  }

  _renderTools() {
    return `${this._renderLast()}
      <div class="card"><div class="ch"><h2>Test-Scan</h2>
        <div class="muted">Verarbeitet einen Code genau wie ein echter Scan (eigene Datenbank, Offline-Katalog, APIs, Liste).</div></div>
        <div class="cb"><div class="row">
          <input type="text" class="grow" data-key="test-ean" placeholder="z. B. 4337256722261" />
          <button class="btn field-h" data-action="test-scan">Scannen</button>
        </div></div></div>
      <div class="card"><div class="ch"><h2>Backup exportieren</h2>
        <div class="muted">Die Datenbank liegt in Home Assistant unter .storage und ist im normalen HA-Backup enthalten. Hier zusätzlich als JSON-Datei.</div></div>
        <div class="cb"><button class="btn secondary" data-action="export">${ICON_DOWNLOAD}JSON herunterladen</button></div></div>
      <div class="card"><div class="ch"><h2>Importieren</h2><div class="muted">JSON-Datei wählen oder Inhalt einfügen.</div></div>
        <div class="cb">
          <input type="file" accept=".json,application/json" data-key="import-file" />
          <textarea data-key="import-text" style="margin-top:12px" placeholder='oder JSON hier einfügen: {"products": {...}}'></textarea>
          <div class="row" style="margin-top:12px">
            <label class="check"><input type="checkbox" data-key="import-merge" checked /><span>Zusammenführen<span class="sub" style="font-family:inherit">Aus = Datenbank ersetzen</span></span></label>
            <span class="spacer"></span>
            <button class="btn" data-action="import">Importieren</button>
          </div></div></div>`;
  }

  // -------------------------------------------------------------- Events
  _val(key) {
    const el = this.shadowRoot.querySelector(`[data-key="${CSS.escape(key)}"]`);
    if (!el) return "";
    return el.type === "checkbox" ? el.checked : (el.value || "").trim();
  }

  _onInput(ev) {
    if (ev.target.dataset.key === "search") {
      this._search = ev.target.value;
      this._renderContent();
    } else if (ev.target.dataset.key === "catalog-query") {
      this._catalogQuery = ev.target.value;
      clearTimeout(this._catalogTimer);
      this._catalogTimer = setTimeout(() => this._runCatalogSearch(), 350);
    }
  }

  async _onChange(ev) {
    if (ev.target.dataset.catsel) {
      this._catalogSel = new Set(this._selectedCategories());
      return;
    }
    if (ev.target.dataset.key === "catalog-cat") {
      this._catalogCat = ev.target.value;
      this._runCatalogSearch();
      return;
    }
    if (ev.target.dataset.key === "import-file" && ev.target.files && ev.target.files[0]) {
      const text = await ev.target.files[0].text();
      const area = this.shadowRoot.querySelector('[data-key="import-text"]');
      if (area) area.value = text;
    }
  }

  async _onClick(ev) {
    const btn = ev.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    const ean = btn.dataset.ean;
    try {
      switch (action) {
        case "tab":
          this._tab = btn.dataset.tab;
          this._editing = null;
          if (this._tab === "settings") await this._loadSettings();
          if (this._tab === "catalog") await this._loadCatalog(true);
          this._renderContent();
          return;
        case "catalog-check": {
          btn.disabled = true;
          try {
            this._catalogRemote = await this._ws("catalog_check_updates");
          } finally {
            btn.disabled = false;
          }
          await this._loadCatalog(true);
          this._flash(this._catalogRemote.update_available ? "Ein neuer Katalog-Stand ist verfügbar." : "Online-Stand abgerufen.");
          return;
        }
        case "catalog-download": {
          if (!this._isAdmin) return this._flash("Den Katalog dürfen nur Administratoren laden.", true);
          const categories = this._selectedCategories();
          if (!categories.length) return this._flash("Bitte mindestens eine Kategorie wählen.", true);
          this._catalogSel = new Set(categories);
          this._catalogBusy = "Offline-Katalog wird geladen und eingerichtet … das kann einen Moment dauern.";
          this._renderContent();
          try {
            this._catalog = await this._ws("catalog_download", { categories });
          } finally {
            this._catalogBusy = "";
          }
          if (this._catalogRemote) this._catalogRemote.update_available = false;
          this._catalogResults = null;
          this._flash(`Offline-Katalog bereit: ${fmtNum(this._catalog.total_count)} Produkte (${fmtMB(this._catalog.size_bytes)}).`);
          return;
        }
        case "catalog-delete": {
          if (!this._isAdmin) return this._flash("Den Katalog dürfen nur Administratoren löschen.", true);
          if (!confirm("Offline-Katalog wirklich löschen? Deine eigene Produktdatenbank bleibt erhalten.")) return;
          const res = await this._ws("catalog_delete");
          this._catalog = res.status;
          this._catalogResults = null;
          this._flash("Offline-Katalog gelöscht.");
          return;
        }
        case "catalog-search":
          this._catalogQuery = this._val("catalog-query");
          await this._runCatalogSearch();
          return;
        case "catalog-add":
        case "catalog-add-list": {
          btn.disabled = true;
          const res = await this._ws("catalog_add", { ean, add_to_list: action === "catalog-add-list" });
          const name = res.product ? res.product.name : ean;
          if (res.scan) {
            this._flash(`${res.scan.name || name}: ${STATUS_LABELS[res.scan.status] || res.scan.status}`, res.scan.status === "error");
          } else {
            this._flash(`„${name}“ in die eigene Produktdatenbank übernommen.`);
          }
          await this._load();
          await this._runCatalogSearch();
          return;
        }
        case "save-settings": {
          if (!this._isAdmin) return this._flash("Einstellungen dürfen nur Administratoren ändern.", true);
          btn.disabled = true;
          const saved = await this._ws("save_settings", { settings: this._collectSettings() });
          this._settings = saved;
          const custom = this.shadowRoot.querySelector('[data-key="notify-custom"]');
          if (custom) custom.value = "";
          this._flash("Einstellungen gespeichert.");
          break;
        }
        case "test-push": {
          if (!this._isAdmin) return this._flash("Den Test-Push dürfen nur Administratoren senden.", true);
          btn.disabled = true;
          const res = await this._ws("test_push", { notify_services: this._collectSettings().notify_services });
          if (res && res.ok) {
            const names = (res.sent || []).join(", ");
            this._flash(names ? `Test-Push gesendet an ${names}.` : "Test-Push gesendet.");
          } else if (res && res.reason === "no_services") {
            this._flash("Bitte zuerst mindestens ein Handy oder einen Notify-Dienst wählen.", true);
          } else {
            const details = (res && res.errors || []).map((e) => `${e.service}: ${e.error}`).join(" · ");
            const partial = res && res.sent && res.sent.length
              ? `Gesendet an ${res.sent.join(", ")}. Fehler: ${details}`
              : (details || "Test-Push fehlgeschlagen.");
            this._flash(partial, true);
          }
          break;
        }
        case "learn-pending":
        case "learn-pending-only": {
          const name = this._val(`pname-${ean}`);
          if (!name) return this._flash("Bitte einen Namen eingeben.", true);
          btn.disabled = true;
          await this._ws("learn", {
            ean,
            name,
            brand: this._val(`pbrand-${ean}`) || null,
            target_list: this._val(`plist-${ean}`) || null,
            add_to_list: action === "learn-pending",
          });
          this._flash(action === "learn-pending" ? `„${name}“ gespeichert und auf die Liste gesetzt.` : `„${name}“ gespeichert.`);
          break;
        }
        case "undo": {
          btn.disabled = true;
          const res = await this._ws("undo_scan", { undo_id: btn.dataset.undoId || null });
          if (res && res.already_undone) this._flash("Der Eintrag war bereits rückgängig gemacht.");
          else if (res && res.ok) this._flash("Von der Liste entfernt.");
          else this._flash((res && res.error) ? `Rückgängig fehlgeschlagen: ${res.error}` : "Rückgängig nicht möglich.", true);
          break;
        }
        case "dismiss":
          await this._ws("dismiss_pending", { ean });
          this._flash(`${ean} verworfen.`);
          break;
        case "create": {
          const code = this._val("new-ean");
          const name = this._val("new-name");
          if (!code || !name) return this._flash("Code und Name sind Pflicht.", true);
          await this._ws("learn", {
            ean: code,
            name,
            brand: this._val("new-brand") || null,
            target_list: this._val("new-list") || null,
            add_to_list: false,
          });
          ["new-ean", "new-name", "new-brand"].forEach((k) => {
            const el = this.shadowRoot.querySelector(`[data-key="${k}"]`);
            if (el) el.value = "";
          });
          this._flash(`„${name}“ angelegt.`);
          break;
        }
        case "edit":
          this._editing = ean;
          this._renderContent();
          return;
        case "cancel-edit":
          this._editing = null;
          this._renderContent();
          return;
        case "save-edit": {
          const name = this._val(`ename-${ean}`);
          if (!name) return this._flash("Name darf nicht leer sein.", true);
          await this._ws("learn", {
            ean,
            name,
            brand: this._val(`ebrand-${ean}`),
            target_list: this._val(`elist-${ean}`) || null,
            add_to_list: false,
          });
          this._editing = null;
          this._flash(`„${name}“ gespeichert.`);
          break;
        }
        case "delete":
          if (!confirm(`Produkt ${ean} wirklich löschen?`)) return;
          await this._ws("delete", { ean });
          this._flash(`${ean} gelöscht.`);
          break;
        case "add": {
          const res = await this._ws("scan", { ean });
          this._flash(`${res.name || ean}: ${STATUS_LABELS[res.status] || res.status}`, res.status === "error");
          break;
        }
        case "test-scan": {
          const code = this._val("test-ean");
          if (!code) return this._flash("Bitte einen Code eingeben.", true);
          const res = await this._ws("scan", { ean: code });
          this._flash(`${res.name || code}: ${STATUS_LABELS[res.status] || res.status}`, res.status === "error");
          break;
        }
        case "export": {
          const data = await this._ws("export");
          const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `barcode-scanner-backup-${new Date().toISOString().slice(0, 10)}.json`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
          this._flash(`${Object.keys(data.products || {}).length} Produkte exportiert.`);
          return;
        }
        case "import": {
          const text = this._val("import-text");
          if (!text) return this._flash("Bitte eine Datei wählen oder JSON einfügen.", true);
          let parsed;
          try {
            parsed = JSON.parse(text);
          } catch (e) {
            return this._flash(`Ungültiges JSON: ${e.message}`, true);
          }
          const merge = this._val("import-merge");
          if (!merge && !confirm("Die komplette Datenbank wird ersetzt. Fortfahren?")) return;
          const stats = await this._ws("import", { data: parsed, merge: !!merge });
          this._flash(`${stats.imported} Produkte importiert (${stats.skipped} übersprungen, gesamt ${stats.total}).`);
          break;
        }
        default:
          return;
      }
      await this._load();
    } catch (err) {
      btn.disabled = false;
      this._flash(`Fehler: ${err.message || err}`, true);
    }
  }
}

if (!customElements.get("shys-barcode-panel")) {
  customElements.define("shys-barcode-panel", ShysBarcodePanel);
}
