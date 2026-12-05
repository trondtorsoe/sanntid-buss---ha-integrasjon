const SVG = "http://www.w3.org/2000/svg";

function element(tag, text, parent) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}

function svgElement(tag, attrs, parent, text) {
  const node = document.createElementNS(SVG, tag);
  Object.entries(attrs).forEach(([name, value]) => node.setAttribute(name, String(value)));
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}

function delayEntities(hass) {
  return Object.values(hass.states ?? {})
    .filter(({ attributes }) => Array.isArray(attributes.historikk))
    .map(({ entity_id: id }) => id);
}

class EnturSanntidEditor extends HTMLElement {
  setConfig(config) {
    this.config = config;
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    this.render();
  }

  render() {
    if (!this._hass || !this.config) return;
    if (!this.picker) {
      this.picker = element("ha-entity-picker", undefined, this);
      this.picker.label = "Forsinkelsessensor";
      this.picker.addEventListener("value-changed", ({ detail }) => {
        if (detail.value === this.config.entity) return;
        this.dispatchEvent(new CustomEvent("config-changed", {
          detail: { config: { ...this.config, entity: detail.value } },
          bubbles: true, composed: true,
        }));
      });
    }
    this.picker.hass = this._hass;
    this.picker.includeEntities = delayEntities(this._hass);
    this.picker.value = this.config.entity ?? "";
  }
}

class EnturSanntidCard extends HTMLElement {
  static getConfigElement() { return document.createElement("entur-sanntid-editor"); }
  static getStubConfig(hass) { return { entity: delayEntities(hass)[0] }; }

  setConfig(config) {
    this.config = config;
    this.render();
  }

  set hass(hass) {
    const before = this._hass?.states[this.config?.entity];
    this._hass = hass;
    if (before !== hass.states[this.config?.entity] || !this.firstChild) this.render();
  }

  getCardSize() { return 4; }

  render() {
    if (!this.config || !this._hass) return;
    this.replaceChildren();
    const card = element("ha-card", undefined, this);
    card.style.padding = "16px";
    const state = this._hass.states[this.config.entity];
    if (!state) {
      element("div", "Velg forsinkelsessensoren for avgangen du vil følge.", card);
      return;
    }
    const attrs = state.attributes;
    const status = state.state === "unavailable"
      ? "Entur er utilgjengelig akkurat nå."
      : attrs.statusmelding;
    element("div", status ?? "Venter på en oppdatering fra Entur.", card).style.whiteSpace = "pre-line";
    if (state.state !== "unavailable") {
      if (attrs.kartlenke) {
        const link = element("a", "Vis kjøretøy på kart", card);
        link.href = attrs.kartlenke;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        if (attrs.posisjon_rapportert) {
          const time = new Intl.DateTimeFormat("nb-NO", {
            dateStyle: "short", timeStyle: "medium", timeZone: "Europe/Oslo",
          }).format(new Date(attrs.posisjon_rapportert));
          element("div", `Posisjon rapportert ${time}`, card);
        }
      }
      if (attrs.stopp_igjen != null) {
        const estimate = attrs.stopp_igjen_anslag ? " (anslag)" : "";
        const stop = attrs.kjoretoy_neste_stopp;
        const nextStop = stop ? `Neste stopp: ${stop} · ` : "";
        element("div", `${nextStop}${attrs.stopp_igjen} stopp igjen${estimate}`, card);
      }
      if (attrs.avganger?.length) {
        element("div", "Kommende avganger", card);
        const departures = element("ul", undefined, card);
        for (const trip of attrs.avganger) element("li", trip.melding, departures);
      }
    }
    this.draw(card, attrs, state.state === "unavailable");

    if (attrs.tidligere_stopp?.length && state.state !== "unavailable") {
      const details = element("details", undefined, card);
      element("summary", `Tidligere stopp (${attrs.tidligere_stopp.length})`, details);
      const items = element("ul", undefined, details);
      for (const stop of attrs.tidligere_stopp) {
        const delay = stop.delay == null ? "uten sanntid" : `${stop.delay > 0 ? "+" : ""}${stop.delay} min`;
        const when = this.clock(Date.parse(stop.time) / 1000);
        element("li", `${stop.name} · ${when} · ${delay}${stop.actual ? " (registrert)" : ""}`, items);
      }
    }
  }

  clock(seconds) {
    return new Intl.DateTimeFormat("nb-NO", {
      hour: "2-digit", minute: "2-digit", timeZone: "Europe/Oslo",
    }).format(seconds * 1000);
  }

  draw(card, attrs, unavailable) {
    const end = unavailable ? Math.floor(Date.now() / 1000) : attrs.sist_oppdatert;
    if (!end) return;
    const start = end - 3600;
    const all = attrs.historikk ?? [];
    const first = all.findIndex(p => p.at >= start);
    const points = first < 0 ? all.slice(-1) : all.slice(Math.max(first - 1, 0));
    const values = points.filter(p => Number.isFinite(p.delay));
    if (!values.length) {
      element("p", "Ingen sanntidsmålinger den siste timen.", card);
      return;
    }
    const low = Math.min(0, ...values.map(p => p.delay));
    const high = Math.max(low + 1, ...values.map(p => p.delay));
    const x = t => 47 + (Math.max(start, Math.min(end, t)) - start) / 3600 * 330;
    const y = v => 127 - (v - low) / (high - low) * 95;
    const svg = svgElement("svg", {
      viewBox: "0 0 390 156", role: "img", "aria-label": "Forsinkelse i minutter den siste timen",
      style: "display:block;width:100%;",
    }, card);
    const axis = { fill: "currentColor", "font-size": 11 };
    svgElement("line", { x1: 47, x2: 377, y1: y(0), y2: y(0), stroke: "currentColor", opacity: 0.25 }, svg);
    svgElement("text", { ...axis, x: 4, y: y(high) + 3 }, svg, `${high} min`);
    svgElement("text", { ...axis, x: 4, y: y(low) + 3 }, svg, `${low} min`);
    for (let i = 0; i <= 2; i++) {
      const t = start + i * 1800;
      svgElement("text", { ...axis, x: x(t), y: 148, "text-anchor": i === 2 ? "end" : "start" }, svg, this.clock(t));
    }
    points.forEach((p, index) => {
      if (!Number.isFinite(p.delay)) return;
      const next = points[index + 1];
      const later = next?.at ?? (unavailable ? p.at : end);
      const color = p.trip === attrs.avgang_id ? "var(--primary-color)" : "var(--secondary-text-color)";
      svgElement("line", {
        x1: x(p.at), y1: y(p.delay), x2: x(later), y2: y(p.delay), stroke: color, "stroke-width": 2,
      }, svg);
      if (next?.trip === p.trip && Number.isFinite(next.delay)) {
        svgElement("line", {
          x1: x(later), y1: y(p.delay), x2: x(later), y2: y(next.delay), stroke: color, "stroke-width": 2,
        }, svg);
      }
      const dot = svgElement("circle", { cx: x(p.at), cy: y(p.delay), r: 2.5, fill: color }, svg);
      svgElement("title", {}, dot, `${this.clock(p.at)}: ${p.delay} min`);
    });
  }
}

customElements.define("entur-sanntid-editor", EnturSanntidEditor);
customElements.define("entur-sanntid-card", EnturSanntidCard);
window.customCards ??= [];
window.customCards.push({
  type: "entur-sanntid-card", name: "Entur sanntid",
  description: "Ankomstmelding, forsinkelsesgraf og tidligere stopp.",
});
