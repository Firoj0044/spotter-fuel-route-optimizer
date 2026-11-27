import {
  LngLatBounds,
  Map as MapLibreMap,
  Marker,
  Popup,
  setWorkerUrl,
} from "/static/fuel_api/vendor/maplibre/maplibre-gl.mjs";

setWorkerUrl("/static/fuel_api/vendor/maplibre/maplibre-gl-worker.mjs");

const map = new MapLibreMap({
  container: "map",
  style: "https://tiles.openfreemap.org/styles/liberty",
  center: [-98.35, 39.5],
  zoom: 3.6,
  attributionControl: true,
});

const form = document.getElementById("route-form");
const statusEl = document.getElementById("status");
const summaryEl = document.getElementById("summary");
const cardsEl = document.getElementById("stop-cards");

let loaded = false;
let pending = null;
let markers = [];

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function emptyFeatureCollection() {
  return { type: "FeatureCollection", features: [] };
}

map.on("load", () => {
  map.addSource("route-source", { type: "geojson", data: emptyFeatureCollection() });
  map.addLayer({
    id: "route-line",
    type: "line",
    source: "route-source",
    paint: { "line-color": "#1d4ed8", "line-width": 4, "line-opacity": 0.85 },
  });
  map.addSource("stops-source", { type: "geojson", data: emptyFeatureCollection() });
  map.addLayer({
    id: "stops-circle",
    type: "circle",
    source: "stops-source",
    paint: {
      "circle-radius": 7,
      "circle-color": "#f79009",
      "circle-stroke-color": "#b54708",
      "circle-stroke-width": 2,
    },
  });
  map.on("click", "stops-circle", (event) => {
    const props = event.features[0].properties;
    new Popup({ maxWidth: "280px" })
      .setLngLat(event.features[0].geometry.coordinates)
      .setDOMContent(popupContent(props))
      .addTo(map);
  });
  loaded = true;
  if (pending) {
    const data = pending;
    pending = null;
    render(data);
  }
});

map.on("error", (event) => {
  if (event && event.error && !statusEl.textContent) {
    statusEl.textContent = "Map tiles could not load: " + event.error.message;
  }
});

function popupContent(props) {
  const box = make("div", "stop-popup");
  box.appendChild(make("div", null, props.name));
  box.appendChild(make("div", null, `${props.address}, ${props.city}, ${props.state}`));
  box.appendChild(make("div", null, `Price: $${props.price}/gal | Buy: ${props.gallons} gal`));
  box.appendChild(make("div", null, `Leg: ${props.leg_in} mi in, ${props.leg_out} mi out`));
  box.appendChild(make("div", null, `Stop cost: $${props.cost}`));
  return box;
}

function renderSummary(data) {
  summaryEl.replaceChildren();
  const items = [
    ["Distance", `${data.route.distance_miles} mi`],
    ["Duration", `${data.route.duration_minutes} min`],
    ["Fuel stops", data.fuel_stops.length],
    ["Fuel used", `${data.total_gallons} gal`],
    ["Total fuel cost", `$${data.total_fuel_cost} ${data.currency}`],
  ];
  items.forEach(([label, value]) => {
    const card = make("div", "metric");
    card.appendChild(make("span", null, label));
    card.appendChild(make("strong", null, value));
    summaryEl.appendChild(card);
  });
}

function renderCards(stops) {
  cardsEl.replaceChildren();
  if (!stops.length) {
    cardsEl.appendChild(make("p", "empty-stops", "No fuel stop needed for this route."));
    return;
  }
  stops.forEach((stop) => {
    const card = make("article", "stop-card");
    card.appendChild(make("h3", null, stop.name));
    card.appendChild(make("p", null, `${stop.address}, ${stop.city}, ${stop.state}`));
    card.appendChild(make("p", null, `Station ID ${stop.station_id}`));
    card.appendChild(make("p", null, `Leg: ${stop.miles_from_previous_stop} mi in / ${stop.miles_to_next_stop} mi out`));
    card.appendChild(make("p", "price", `$${stop.price_per_gallon}/gal - buy ${stop.gallons_required} gal - $${stop.cost_usd}`));
    cardsEl.appendChild(card);
  });
}

function render(data) {
  if (!loaded) {
    pending = data;
    return;
  }
  markers.forEach((marker) => marker.remove());
  markers = [];

  const coordinates = data.route.geometry.coordinates;
  map.getSource("route-source").setData({
    type: "Feature",
    geometry: data.route.geometry,
    properties: {},
  });
  map.getSource("stops-source").setData({
    type: "FeatureCollection",
    features: data.fuel_stops.map((stop) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [stop.longitude, stop.latitude] },
      properties: {
        name: stop.name,
        address: stop.address,
        city: stop.city,
        state: stop.state,
        price: stop.price_per_gallon,
        gallons: stop.gallons_required,
        leg_in: stop.miles_from_previous_stop,
        leg_out: stop.miles_to_next_stop,
        cost: stop.cost_usd,
      },
    })),
  });

  const start = coordinates[0];
  const end = coordinates[coordinates.length - 1];
  markers.push(
    new Marker({ color: "#1d4ed8" })
      .setLngLat(start)
      .setPopup(new Popup({ maxWidth: "280px" }).setText(`Start: ${data.start.display_name}`))
      .addTo(map),
    new Marker({ color: "#166534" })
      .setLngLat(end)
      .setPopup(new Popup({ maxWidth: "280px" }).setText(`Destination: ${data.destination.display_name}`))
      .addTo(map),
  );

  renderSummary(data);
  renderCards(data.fuel_stops);

  const bounds = coordinates.reduce(
    (acc, point) => acc.extend(point),
    new LngLatBounds(start, start),
  );
  map.fitBounds(bounds, { padding: 45, maxZoom: 11, duration: 800 });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  statusEl.textContent = "";
  const button = form.querySelector("button");
  button.disabled = true;
  statusEl.textContent = "Planning route...";
  try {
    const response = await fetch("/api/route/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        start_location: document.getElementById("start_location").value,
        destination: document.getElementById("destination").value,
      }),
    });
    const data = await response.json();
    if (!response.ok || !data.success) throw new Error(data.error || "Request failed");
    render(data);
    statusEl.textContent = "";
  } catch (error) {
    statusEl.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
