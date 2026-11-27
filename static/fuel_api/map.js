(function () {
  "use strict";

  const map = L.map("map").setView([39.5, -98.35], 4);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  }).addTo(map);
  const layer = L.layerGroup().addTo(map);
  const form = document.getElementById("route-form");
  const statusEl = document.getElementById("status");
  const summaryEl = document.getElementById("summary");

  function popupFor(stop) {
    const box = document.createElement("div");
    box.className = "stop-popup";
    [
      stop.name,
      `${stop.address}, ${stop.city}, ${stop.state}`,
      `Price: $${stop.price_per_gallon}/gal | Buy: ${stop.gallons_required} gal`,
      `Leg: ${stop.miles_from_previous_stop} mi in, ${stop.miles_to_next_stop} mi out`,
      `Stop cost: $${stop.cost_usd}`
    ].forEach((line) => {
      const row = document.createElement("div");
      row.textContent = line;
      box.appendChild(row);
    });
    return box;
  }

  function render(data) {
    layer.clearLayers();
    const coords = data.route.geometry.coordinates.map((point) => [point[1], point[0]]);
    L.polyline(coords, { color: "#1d4ed8", weight: 4, opacity: 0.85 }).addTo(layer);
    L.marker(coords[0]).addTo(layer).bindPopup("Start: " + data.start.display_name);
    L.marker(coords[coords.length - 1]).addTo(layer)
      .bindPopup("Destination: " + data.destination.display_name);
    data.fuel_stops.forEach((stop) => {
      L.circleMarker([stop.latitude, stop.longitude], {
        radius: 8, color: "#b54708", fillColor: "#f79009", fillOpacity: 0.9
      }).addTo(layer).bindPopup(popupFor(stop));
    });
    summaryEl.textContent =
      `${data.route.distance_miles} miles | ${data.route.duration_minutes} min | ` +
      `${data.fuel_stops.length} fuel stop(s) | ${data.total_gallons} gal | ` +
      `$${data.total_fuel_cost} total fuel (${data.currency})`;
    map.fitBounds(L.latLngBounds(coords), { padding: [25, 25] });
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    statusEl.textContent = "";
    summaryEl.textContent = "";
    const button = form.querySelector("button");
    button.disabled = true;
    statusEl.textContent = "Planning route...";
    try {
      const response = await fetch("/api/route/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          start_location: document.getElementById("start_location").value,
          destination: document.getElementById("destination").value
        })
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
})();
