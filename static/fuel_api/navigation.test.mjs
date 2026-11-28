/**
 * Simulated-GPS tests for the browser navigation core.
 * Run with: node --test static/fuel_api/navigation.test.mjs
 */

import test from "node:test";
import assert from "node:assert/strict";
import {
  buildRouteProfile,
  createNavState,
  filterAlertsForVoice,
  haversineMiles,
  updateNavState,
} from "./navigation.js";

const GEOMETRY = [
  [0, 0],
  [10, 0],
];
const MILES_PER_DEGREE = haversineMiles([0, 0], [1, 0]);
const DISTANCE = haversineMiles(GEOMETRY[0], GEOMETRY[1]);
const PROFILE = buildRouteProfile(GEOMETRY, DISTANCE);

const atMiles = (miles) => [miles / MILES_PER_DEGREE, 0];

function stopsAt(positions) {
  let previous = 0;
  return positions.map(({ miles, name, id }) => {
    const stop = {
      station_id: id,
      name,
      latitude: 0,
      longitude: miles / MILES_PER_DEGREE,
      miles_from_previous_stop: miles - previous,
    };
    previous = miles;
    return stop;
  });
}

function session(positions, options = {}) {
  return createNavState(PROFILE, stopsAt(positions), options);
}

const types = (result) => result.alerts.map((alert) => alert.type);
const texts = (result) => result.alerts.map((alert) => alert.text);

test("50-mile alert fires once with the exact wording", () => {
  const state = session([{ miles: 200, name: "Alpha Travel Center", id: 1 }]);
  const result = updateNavState(state, atMiles(151));
  assert.deepEqual(types(result), ["mile_50"]);
  assert.equal(
    texts(result)[0],
    "Your next fuel station, Alpha Travel Center, is 50 miles ahead.",
  );
  assert.equal(result.nextStation.name, "Alpha Travel Center");
});

test("10-mile alert fires with the exact wording", () => {
  const state = session([{ miles: 200, name: "Beta Fuels", id: 2 }]);
  const result = updateNavState(state, atMiles(190.1));
  assert.ok(types(result).includes("mile_10"));
  assert.ok(texts(result).includes("Beta Fuels fuel station is 10 miles ahead."));
});

test("5-mile alert fires with the exact wording", () => {
  const state = session([{ miles: 200, name: "Gamma Stop", id: 3 }]);
  const result = updateNavState(state, atMiles(195.1));
  assert.ok(types(result).includes("mile_5"));
  assert.ok(texts(result).includes("Your next fuel stop is 5 miles ahead."));
});

test("2-mile alert fires with the exact wording", () => {
  const state = session([{ miles: 200, name: "Delta Rack", id: 4 }]);
  const result = updateNavState(state, atMiles(198.1));
  assert.ok(types(result).includes("mile_2"));
  assert.ok(texts(result).includes("Warning! Delta Rack is 2 miles ahead."));
});

test("arrival alert fires at the station", () => {
  const state = session([{ miles: 200, name: "Epsilon Station", id: 5 }]);
  const result = updateNavState(state, atMiles(200));
  assert.deepEqual(types(result), ["arrival"]);
  assert.equal(
    texts(result)[0],
    "You have arrived at Epsilon Station fuel station.",
  );
  assert.equal(result.nextStation, null);
});

test("duplicate alerts are prevented on repeated positions", () => {
  const state = session([{ miles: 200, name: "Zeta Stop", id: 6 }]);
  const first = updateNavState(state, atMiles(151));
  const second = updateNavState(state, atMiles(151));
  const third = updateNavState(state, atMiles(150.5));
  assert.deepEqual(types(first), ["mile_50"]);
  assert.deepEqual(types(second), []);
  assert.deepEqual(types(third), []);
});

test("multiple stations advance after arrival and keep separate alerts", () => {
  const state = session(
    [
      { miles: 100, name: "First Stop", id: 7 },
      { miles: 300, name: "Second Stop", id: 8 },
    ],
    { smoothingAlpha: 1 },
  );
  const arrival = updateNavState(state, atMiles(100));
  assert.equal(resultStation(arrival), "Second Stop");
  const approaching = updateNavState(state, atMiles(251));
  assert.deepEqual(types(approaching), ["mile_50"]);
  assert.equal(approaching.alerts[0].stationId, 8);
  assert.ok(texts(approaching)[0].includes("Second Stop"));
});

test("GPS jitter around a threshold does not repeat announcements", () => {
  const state = session([{ miles: 200, name: "Eta Fuels", id: 9 }]);
  updateNavState(state, atMiles(190.2));
  const second = updateNavState(state, atMiles(190.05));
  const third = updateNavState(state, atMiles(189.95));
  const fourth = updateNavState(state, atMiles(190.1));
  assert.deepEqual(types(second), []);
  assert.deepEqual(types(third), []);
  assert.deepEqual(types(fourth), []);
});

test("route deviation suppresses alerts and reports off-route GPS", () => {
  const state = session([{ miles: 200, name: "Theta Stop", id: 10 }]);
  const position = [atMiles(151)[0], 2]; // ~138 miles north of the route
  const result = updateNavState(state, position);
  assert.match(result.gpsStatus, /Off route/i);
  assert.deepEqual(result.alerts, []);
  assert.equal(result.remainingMiles > 0, true);
});

test("stations are ordered by route position, not array order", () => {
  const stops = [
    {
      station_id: 12,
      name: "Far Stop",
      along_miles: 300,
      latitude: 0,
      longitude: 3,
      miles_from_previous_stop: 300,
    },
    {
      station_id: 11,
      name: "Near Stop",
      along_miles: 100,
      latitude: 0,
      longitude: 1,
      miles_from_previous_stop: 100,
    },
  ];
  const state = createNavState(PROFILE, stops);
  assert.equal(state.stops[0].station_id, 11);
  const result = updateNavState(state, atMiles(0));
  assert.equal(resultStation(result), "Near Stop");
});

test("voice disabled filters every alert without changing navigation state", () => {
  const state = session([{ miles: 200, name: "Iota Stop", id: 13 }]);
  const result = updateNavState(state, atMiles(198.1));
  assert.ok(result.alerts.length > 0);
  assert.deepEqual(filterAlertsForVoice(result.alerts, false), []);
  assert.equal(filterAlertsForVoice(result.alerts, true).length, result.alerts.length);
});

test("a station already behind the vehicle is never announced", () => {
  const state = session([
    { miles: 100, name: "First Stop", id: 14 },
    { miles: 300, name: "Later Stop", id: 15 },
  ]);
  updateNavState(state, atMiles(100));
  const backwards = updateNavState(state, atMiles(60));
  assert.deepEqual(backwards.alerts, []);
  assert.equal(resultStation(backwards), "Later Stop");
});

test("a parallel road near a station does not create a false arrival", () => {
  const state = session([{ miles: 200, name: "Kappa Stop", id: 16 }]);
  const nearbyButNotAtStation = [atMiles(200)[0], 0.01];
  const result = updateNavState(state, nearbyButNotAtStation);
  assert.ok(!types(result).includes("arrival"));
  assert.match(result.gpsStatus, /Off route/i);
});

test("an off-road station coordinate still announces arrival on the route", () => {
  const state = createNavState(PROFILE, [
    {
      station_id: 18,
      name: "Mu Stop",
      along_miles: 200,
      latitude: 0.5,
      longitude: atMiles(200)[0],
      miles_from_previous_stop: 200,
    },
  ]);
  const result = updateNavState(state, atMiles(200));
  assert.deepEqual(types(result), ["arrival"]);
  assert.equal(result.nextStation, null);
});

test("a timestamped GPS teleport cannot create a false arrival", () => {
  const state = session([{ miles: 200, name: "Lambda Stop", id: 17 }]);
  const start = Date.parse("2026-01-01T00:00:00Z");
  updateNavState(state, atMiles(0), start);
  const teleport = updateNavState(state, atMiles(200), start + 1000);
  assert.ok(!types(teleport).includes("arrival"));
  assert.ok(teleport.remainingMiles > 190);
});

function resultStation(result) {
  return result.nextStation ? result.nextStation.name : "destination";
}
