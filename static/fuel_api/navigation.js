/**
 * Browser-side navigation core for the Smart Fuel Route Optimizer.
 *
 * This module is intentionally free of DOM, Geolocation and Speech APIs so the
 * alert logic can be tested with simulated GPS positions in Node. Remaining
 * distance is always measured *along the OSRM route geometry*, never as a
 * straight line to a station.
 */

export const EARTH_RADIUS_MILES = 3958.7613;
export const ALERT_THRESHOLDS = Object.freeze([50, 10, 5, 2]);

export const DEFAULT_NAV_OPTIONS = Object.freeze({
  arrivalRadiusMiles: 0.5,
  arrivalRouteToleranceMiles: 0.2,
  arrivalAlongToleranceMiles: 0.35,
  passedStopToleranceMiles: 0.35,
  offRouteMiles: 0.6,
  smoothingAlpha: 0.45,
  maxBackwardJumpMiles: 1.0,
  maxSpeedMph: 100,
  speedToleranceMiles: 1.0,
});

const toRad = (value) => (Number(value) * Math.PI) / 180;

/** Great-circle miles between two GeoJSON ``[longitude, latitude]`` points. */
export function haversineMiles(a, b) {
  const lat1 = toRad(a[1]);
  const lon1 = toRad(a[0]);
  const lat2 = toRad(b[1]);
  const lon2 = toRad(b[0]);
  const dLat = lat2 - lat1;
  const dLon = lon2 - lon1;
  const value =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
  return (
    2 *
    EARTH_RADIUS_MILES *
    Math.asin(Math.sqrt(Math.min(1, Math.max(0, value))))
  );
}

/** Evenly sample dense OSRM geometry; endpoints are always preserved. */
export function simplifyGeometry(coordinates, maxPoints = 1500) {
  const points = Array.isArray(coordinates) ? coordinates : [];
  if (points.length <= maxPoints) return points.slice();
  const step = Math.ceil(points.length / maxPoints);
  const result = [];
  for (let index = 0; index < points.length; index += step) {
    result.push(points[index]);
  }
  if (result[result.length - 1] !== points[points.length - 1]) {
    result.push(points[points.length - 1]);
  }
  return result;
}

/**
 * Precompute cumulative route miles and the scale that makes the sampled
 * geometry match OSRM's authoritative ``route.distance_miles``.
 */
export function buildRouteProfile(coordinates, distanceMiles) {
  const points = simplifyGeometry(coordinates);
  const cumulative = [0];
  for (let index = 0; index < points.length - 1; index += 1) {
    cumulative.push(
      cumulative[index] + haversineMiles(points[index], points[index + 1]),
    );
  }
  const geometryMiles = cumulative[cumulative.length - 1] || 0;
  const routeMiles = Number(distanceMiles) > 0 ? Number(distanceMiles) : geometryMiles;
  return {
    points,
    cumulative,
    geometryMiles,
    routeMiles,
    scale: geometryMiles > 0 ? routeMiles / geometryMiles : 1,
  };
}

/**
 * Match a GPS ``[lon, lat]`` to the nearest route segment.
 * Returns miles travelled along the route and perpendicular miles off it.
 */
export function projectPosition(position, profile) {
  const { points, cumulative, scale } = profile;
  if (!Array.isArray(position) || points.length < 2) {
    return { alongMiles: 0, offRouteMiles: Number.POSITIVE_INFINITY };
  }
  const [lon, lat] = position;
  let bestOff = Number.POSITIVE_INFINITY;
  let bestAlong = 0;
  for (let index = 0; index < points.length - 1; index += 1) {
    const [lon1, lat1] = points[index];
    const [lon2, lat2] = points[index + 1];
    const dLon = lon2 - lon1;
    const dLat = lat2 - lat1;
    const denominator = dLon * dLon + dLat * dLat;
    let fraction = 0;
    if (denominator > 0) {
      fraction =
        ((lon - lon1) * dLon + (lat - lat1) * dLat) / denominator;
      fraction = Math.min(1, Math.max(0, fraction));
    }
    const off = haversineMiles(position, [
      lon1 + fraction * dLon,
      lat1 + fraction * dLat,
    ]);
    if (off < bestOff) {
      bestOff = off;
      const segmentMiles = cumulative[index + 1] - cumulative[index];
      bestAlong = (cumulative[index] + segmentMiles * fraction) * scale;
    }
  }
  return { alongMiles: bestAlong, offRouteMiles: bestOff };
}

/** Turn API fuel stops into ordered, route-relative positions. */
export function computeStopPositions(fuelStops, routeMiles) {
  let travelled = 0;
  return (Array.isArray(fuelStops) ? fuelStops : [])
    .map((stop) => {
      travelled += Number(stop.miles_from_previous_stop) || 0;
      const explicit = Number(stop.along_miles);
      const alongMiles = Number.isFinite(explicit) ? explicit : travelled;
      return {
        ...stop,
        alongMiles: Math.max(0, Math.min(routeMiles, alongMiles)),
        latitude: Number(stop.latitude),
        longitude: Number(stop.longitude),
      };
    })
    .sort((a, b) => a.alongMiles - b.alongMiles);
}

export function createNavState(profile, stops, options = {}) {
  return {
    profile,
    stops: computeStopPositions(stops, profile.routeMiles),
    stopIndex: 0,
    fired: new Map(),
    arrived: new Set(),
    lastTimestamp: null,
    smoothedAlong: null,
    options: { ...DEFAULT_NAV_OPTIONS, ...options },
  };
}

/** Exact wording required by the assessment brief. */
export function alertText(threshold, stationName) {
  switch (threshold) {
    case 50:
      return `Your next fuel station, ${stationName}, is 50 miles ahead.`;
    case 10:
      return `${stationName} fuel station is 10 miles ahead.`;
    case 5:
      return "Your next fuel stop is 5 miles ahead.";
    case 2:
      return `Warning! ${stationName} is 2 miles ahead.`;
    default:
      return "";
  }
}

const stationKey = (stop) =>
  stop.station_id ?? `${stop.name}:${stop.alongMiles}`;

function isFired(state, stop, threshold) {
  const key = stationKey(stop);
  return Boolean(state.fired.get(key)?.has(threshold));
}

function markFired(state, stop, threshold) {
  const key = stationKey(stop);
  if (!state.fired.has(key)) state.fired.set(key, new Set());
  state.fired.get(key).add(threshold);
}

function announce(alerts, state, stop, type, text) {
  alerts.push({
    type,
    stationId: stop.station_id ?? null,
    stationName: stop.name,
    text,
  });
}

function result(state, stop, remainingMiles, gpsStatus, alerts) {
  return {
    state,
    nextStation: stop
      ? { name: stop.name, stationId: stop.station_id ?? null }
      : null,
    remainingMiles: Math.max(0, remainingMiles),
    gpsStatus,
    alerts,
  };
}

/**
 * Consume one GPS fix and return the current navigation view plus any alerts.
 * The state object is mutated deliberately: one session owns one vehicle.
 */
export function updateNavState(state, position, timestamp = null) {
  const alerts = [];
  const point = Array.isArray(position) ? position : position?.coordinates;
  const projection = projectPosition(point, state.profile);
  const offRoute = projection.offRouteMiles > state.options.offRouteMiles;

  if (!offRoute) {
    let candidate = projection.alongMiles;

    // Real browser fixes carry a timestamp. A sudden forward jump that would
    // imply impossible speed is clamped so a GPS glitch cannot create a false
    // arrival or a burst of stale alerts. Simulated fixes without a timestamp
    // are accepted as-is, which keeps rule tests deterministic.
    if (
      Number.isFinite(timestamp) &&
      state.lastTimestamp !== null &&
      state.smoothedAlong !== null
    ) {
      const elapsedHours = Math.max(0, (timestamp - state.lastTimestamp) / 3600000);
      const plausibleForward =
        state.options.maxSpeedMph * elapsedHours + state.options.speedToleranceMiles;
      candidate = Math.min(candidate, state.smoothedAlong + plausibleForward);
    }

    const lowerBound = state.smoothedAlong === null
      ? 0
      : state.smoothedAlong - state.options.maxBackwardJumpMiles;
    const bounded = Math.min(
      Math.max(candidate, lowerBound),
      state.profile.routeMiles,
    );

    if (state.smoothedAlong === null) {
      state.smoothedAlong = bounded;
    } else {
      state.smoothedAlong +=
        state.options.smoothingAlpha * (bounded - state.smoothedAlong);
    }
  }

  if (Number.isFinite(timestamp)) state.lastTimestamp = timestamp;

  const along = state.smoothedAlong ?? 0;
  const gpsStatus = offRoute ? "Off route - check GPS" : "GPS locked";

  if (!state.stops.length || state.stopIndex >= state.stops.length) {
    return result(
      state,
      null,
      state.profile.routeMiles - along,
      gpsStatus,
      alerts,
    );
  }

  const stop = state.stops[state.stopIndex];
  let remaining = stop.alongMiles - along;

  // A geocoded station coordinate can sit off the road, so arrival accepts
  // either a real-world radius around it or a tight on-route match. Both paths
  // require route proximity, which blocks parallel-road and teleport arrivals.
  const straight = haversineMiles(point, [stop.longitude, stop.latitude]);
  const alongMatch = Math.abs(remaining) <= state.options.arrivalAlongToleranceMiles;
  const nearStation =
    alongMatch &&
    (straight <= state.options.arrivalRadiusMiles ||
      projection.offRouteMiles <= state.options.arrivalRouteToleranceMiles);

  if (!offRoute && nearStation) {
    if (!state.arrived.has(stationKey(stop))) {
      state.arrived.add(stationKey(stop));
      announce(
        alerts,
        state,
        stop,
        "arrival",
        `You have arrived at ${stop.name} fuel station.`,
      );
    }
    state.stopIndex += 1;
    const next = state.stops[state.stopIndex] || null;
    return result(
      state,
      next,
      next ? next.alongMiles - along : state.profile.routeMiles - along,
      gpsStatus,
      alerts,
    );
  }

  // A stop we have driven past without getting close is skipped silently.
  // No threshold and no arrival is announced behind the vehicle.
  if (!offRoute && remaining < -state.options.passedStopToleranceMiles) {
    for (const threshold of ALERT_THRESHOLDS) markFired(state, stop, threshold);
    state.stopIndex += 1;
    const next = state.stops[state.stopIndex] || null;
    return result(
      state,
      next,
      next ? next.alongMiles - along : state.profile.routeMiles - along,
      gpsStatus,
      alerts,
    );
  }

  if (!offRoute && remaining > 0) {
    for (const threshold of ALERT_THRESHOLDS) {
      if (remaining <= threshold && !isFired(state, stop, threshold)) {
        markFired(state, stop, threshold);
        announce(alerts, state, stop, `mile_${threshold}`, alertText(threshold, stop.name));
      }
    }
  }

  return result(state, stop, remaining, gpsStatus, alerts);
}

/** The UI gates speech on its toggle; the core still records the events. */
export function filterAlertsForVoice(alerts, voiceEnabled) {
  return voiceEnabled && Array.isArray(alerts) ? alerts : [];
}
