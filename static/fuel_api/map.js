import {
  LngLatBounds,
  Map as MapLibreMap,
  Marker,
  Popup,
  setWorkerUrl,
} from "/static/fuel_api/vendor/maplibre/maplibre-gl.mjs";
import {
  buildRouteProfile,
  createNavState,
  filterAlertsForVoice,
  updateNavState,
} from "./navigation.js";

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

const navStartBtn = document.getElementById("nav-start");
const navStopBtn = document.getElementById("nav-stop");
const voiceToggle = document.getElementById("voice-toggle");
const voiceTestBtn = document.getElementById("voice-test");
const voiceSelect = document.getElementById("voice-select");
const voiceRate = document.getElementById("voice-rate");
const voiceRateValue = document.getElementById("voice-rate-value");
const voiceVolume = document.getElementById("voice-volume");
const voiceVolumeValue = document.getElementById("voice-volume-value");
const nextStationEl = document.getElementById("next-station");
const remainingEl = document.getElementById("remaining-distance");
const gpsStatusEl = document.getElementById("gps-status");
const voiceLogEl = document.getElementById("voice-log");
const voiceErrorEl = document.getElementById("voice-error");

let loaded = false;
let pending = null;
let markers = [];
let currentData = null;
let navState = null;
let watchId = null;
let englishVoices = [];
let gpsMarker = null;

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
  currentData = data;
  stopNavigation();
  voiceLogEl.replaceChildren();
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

/* ---------- Voice + GPS navigation ---------- */

function voiceSupported() {
  return (
    typeof window.speechSynthesis !== "undefined" &&
    typeof window.SpeechSynthesisUtterance === "function"
  );
}

function geolocationSupported() {
  return Boolean(navigator.geolocation && navigator.geolocation.watchPosition);
}

function selectedVoice() {
  const index = Number(voiceSelect.value);
  return englishVoices[Number.isInteger(index) ? index : 0] || null;
}

function populateVoices() {
  if (!voiceSupported()) return;
  englishVoices = window.speechSynthesis
    .getVoices()
    .filter((voice) => (voice.lang || "").toLowerCase().startsWith("en"));
  voiceSelect.replaceChildren();
  englishVoices.forEach((voice, index) => {
    const option = make("option", null, `${voice.name} (${voice.lang})`);
    option.value = String(index);
    voiceSelect.appendChild(option);
  });
  if (!englishVoices.length) {
    voiceSelect.appendChild(make("option", null, "System English voice (default)"));
    voiceSelect.firstChild.value = "";
  }
}

function speak(text) {
  if (!voiceSupported() || !text) return;
  if (!voiceToggle.checked) return;
  try {
    const utterance = new SpeechSynthesisUtterance(text);
    const voice = selectedVoice();
    utterance.lang = voice ? voice.lang : "en-US";
    if (voice) utterance.voice = voice;
    utterance.rate = Number(voiceRate.value);
    utterance.volume = Number(voiceVolume.value);
    window.speechSynthesis.speak(utterance);
  } catch (error) {
    voiceErrorEl.textContent = `Speech failed: ${error.message}`;
  }
}

function logAlert(text) {
  voiceLogEl.prepend(make("div", null, text));
  while (voiceLogEl.children.length > 8) voiceLogEl.lastChild.remove();
}

function updateCompatibility() {
  const problems = [];
  if (!geolocationSupported()) {
    problems.push("Geolocation is not available in this browser; Start Navigation is disabled.");
  }
  if (!voiceSupported()) {
    problems.push("Speech synthesis is not available; visual alerts still work.");
  }
  voiceErrorEl.textContent = problems.join(" ");
  navStartBtn.disabled = !currentData || !geolocationSupported();
  voiceToggle.disabled = !voiceSupported();
  voiceTestBtn.disabled = !voiceSupported();
  voiceSelect.disabled = !voiceSupported();
  voiceRate.disabled = !voiceSupported();
  voiceVolume.disabled = !voiceSupported();
}

function prepareSession(statusText) {
  const profile = buildRouteProfile(
    currentData.route.geometry.coordinates,
    currentData.route.distance_miles,
  );
  navState = createNavState(profile, currentData.fuel_stops);
  navStartBtn.disabled = true;
  navStopBtn.disabled = false;
  gpsStatusEl.textContent = statusText;
  const first = navState.stops[0];
  nextStationEl.textContent = first ? first.name : "No fuel stops on this route";
  remainingEl.textContent = first
    ? `${first.alongMiles.toFixed(1)} mi`
    : `${profile.routeMiles.toFixed(1)} mi`;
  return profile;
}

function startNavigation() {
  if (!currentData) {
    voiceErrorEl.textContent = "Plan a route before starting navigation.";
    return;
  }
  if (!geolocationSupported()) {
    voiceErrorEl.textContent = "Geolocation is not available in this browser.";
    return;
  }
  if (watchId !== null) return;
  voiceErrorEl.textContent = "";
  voiceLogEl.replaceChildren();
  prepareSession("Waiting for GPS...");
  watchId = navigator.geolocation.watchPosition(handleGps, handleGpsError, {
    enableHighAccuracy: true,
    maximumAge: 3000,
    timeout: 10000,
  });
}

function setGpsMarker(longitude, latitude) {
  if (!loaded) return;
  if (!gpsMarker) {
    gpsMarker = new Marker({ color: "#16a34a" })
      .setLngLat([longitude, latitude])
      .addTo(map);
    return;
  }
  gpsMarker.setLngLat([longitude, latitude]);
}

function stopNavigation() {
  if (watchId !== null && geolocationSupported()) {
    navigator.geolocation.clearWatch(watchId);
  }
  watchId = null;
  navState = null;
  if (gpsMarker) {
    gpsMarker.remove();
    gpsMarker = null;
  }
  navStartBtn.disabled = !currentData || !geolocationSupported();
  navStopBtn.disabled = true;
  gpsStatusEl.textContent = "Idle";
  nextStationEl.textContent = currentData ? "Not started" : "No route loaded";
  remainingEl.textContent = "—";
}

function handleGps(position) {
  if (!navState) return;
  const timestamp = Number.isFinite(position.timestamp) ? position.timestamp : null;
  const view = updateNavState(
    navState,
    [position.coords.longitude, position.coords.latitude],
    timestamp,
  );
  setGpsMarker(position.coords.longitude, position.coords.latitude);
  nextStationEl.textContent = view.nextStation
    ? view.nextStation.name
    : "Destination reached / no more stops";
  remainingEl.textContent = `${view.remainingMiles.toFixed(1)} mi`;
  gpsStatusEl.textContent = view.gpsStatus;
  for (const alert of view.alerts) logAlert(alert.text);
  for (const alert of filterAlertsForVoice(view.alerts, voiceToggle.checked)) {
    speak(alert.text);
  }
}

function handleGpsError(error) {
  const messages = {
    1: "GPS permission denied. Allow location access and try again.",
    2: "GPS position is unavailable.",
    3: "GPS timed out. Retrying.",
  };
  gpsStatusEl.textContent = "GPS error";
  voiceErrorEl.textContent = messages[error.code] || error.message || "GPS error.";
}

navStartBtn.addEventListener("click", startNavigation);
navStopBtn.addEventListener("click", () => {
  stopNavigation();
  voiceErrorEl.textContent = "";
});
voiceTestBtn.addEventListener("click", () => {
  speak("Voice navigation test. English voice is working.");
});
voiceRate.addEventListener("input", () => {
  voiceRateValue.textContent = Number(voiceRate.value).toFixed(1);
});
voiceVolume.addEventListener("input", () => {
  voiceVolumeValue.textContent = `${Math.round(Number(voiceVolume.value) * 100)}%`;
});
voiceSelect.addEventListener("change", () => selectedVoice());

if (voiceSupported()) {
  populateVoices();
  if (typeof window.speechSynthesis.addEventListener === "function") {
    window.speechSynthesis.addEventListener("voiceschanged", populateVoices);
  } else {
    window.speechSynthesis.onvoiceschanged = populateVoices;
  }
}
updateCompatibility();

// Simulation hook for browser-based testing only. It never starts geolocation
// and never sends a position anywhere.
window.fuelNavTest = {
  begin() {
    if (!currentData) return false;
    voiceLogEl.replaceChildren();
    prepareSession("Simulation");
    return true;
  },
  position(longitude, latitude) {
    if (!navState && !this.begin()) return null;
    handleGps({ coords: { longitude, latitude } });
    return this.snapshot();
  },
  positionAtMiles(miles) {
    if (!navState && !this.begin()) return null;
    const { points, cumulative, scale } = navState.profile;
    let index = 0;
    while (
      index < points.length - 1 &&
      cumulative[index + 1] * scale < miles
    ) {
      index += 1;
    }
    const segmentMiles = (cumulative[index + 1] - cumulative[index]) * scale;
    const fraction =
      segmentMiles > 0
        ? Math.min(1, Math.max(0, (miles - cumulative[index] * scale) / segmentMiles))
        : 0;
    const longitude =
      points[index][0] + fraction * (points[index + 1][0] - points[index][0]);
    const latitude =
      points[index][1] + fraction * (points[index + 1][1] - points[index][1]);
    return this.position(longitude, latitude);
  },
  snapshot() {
    return {
      nextStation: nextStationEl.textContent,
      remainingMiles: remainingEl.textContent,
      gpsStatus: gpsStatusEl.textContent,
      alerts: voiceLogEl.textContent,
    };
  },
};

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
