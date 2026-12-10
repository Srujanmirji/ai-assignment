import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import type { Position } from "geojson";
import atlas from "world-atlas/land-110m.json";

export const globeRadius = 1.37;
export const orbitRadius = 1.77;
export const orbitTilt = -0.38;
const radians = Math.PI / 180;

const topology = atlas as unknown as Topology<{ land: GeometryCollection }>;
const land = feature(topology, topology.objects.land).features.flatMap(({ geometry }) =>
  geometry.type === "MultiPolygon" ? geometry.coordinates : [],
).map(([ring]) => ({
  ring,
  west: Math.min(...ring.map(([x]) => x)),
  east: Math.max(...ring.map(([x]) => x)),
  south: Math.min(...ring.map(([, y]) => y)),
  north: Math.max(...ring.map(([, y]) => y)),
}));

function insideRing(lon: number, lat: number, ring: Position[]) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [x, y] = ring[i], [previousX, previousY] = ring[j];
    if ((y > lat) !== (previousY > lat) && lon < (previousX - x) * (lat - y) / (previousY - y) + x) {
      inside = !inside;
    }
  }
  return inside;
}

export function spherePoint(lon: number, lat: number, radius: number): [number, number, number] {
  const angle = (lon - 95) * radians;
  const height = lat * radians;
  return [radius * Math.sin(angle) * Math.cos(height), radius * Math.sin(height), radius * Math.cos(angle) * Math.cos(height)];
}

export function orbitPoint(angle: number): [number, number, number] {
  const x = Math.cos(angle) * orbitRadius;
  const y = Math.sin(angle) * orbitRadius * 0.43;
  return [x * Math.cos(orbitTilt) - y * Math.sin(orbitTilt), -x * Math.sin(orbitTilt) - y * Math.cos(orbitTilt), Math.sin(angle) * orbitRadius * 0.9];
}

export const landPoints: { x: number; y: number; z: number; glow: number }[] = [];
for (let lat = -82; lat <= 83; lat += 1.7) {
  const spacing = 1.7 / Math.cos(lat * radians);
  for (let lon = -180; lon < 180; lon += spacing) {
    if (!land.some(({ ring, west, east, south, north }) =>
      lon >= west && lon <= east && lat >= south && lat <= north && insideRing(lon, lat, ring))) continue;
    const glow = Math.exp(-((lon - 98) ** 2 / 1200 + (lat - 18) ** 2 / 560));
    const [x, y, z] = spherePoint(lon, lat, globeRadius + 0.008);
    landPoints.push({ x, y, z, glow });
  }
}
