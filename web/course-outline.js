import * as THREE from 'three';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { LineSegments2 } from 'three/addons/lines/LineSegments2.js';
import { LineSegmentsGeometry } from 'three/addons/lines/LineSegmentsGeometry.js';

const color = 0x171a1d;
const width = 1.55;

function outlineScale(zoom) {
  // Grow only slightly when zoomed in so strokes stay hairline-thin.
  return THREE.MathUtils.clamp(zoom ** 0.3, 0.8, 1.2);
}

export function courseStroke(options = {}) {
  const material = new LineMaterial({
    color, linewidth: width, alphaToCoverage: true,
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
    ...options,
  });
  const baseWidth = material.linewidth;
  material.onBeforeRender = (_renderer, _scene, camera) => {
    material.linewidth = baseWidth * outlineScale(camera.zoom);
  };
  return material;
}

export function outlineEdges(mesh, material, threshold = 22) {
  const edges = new THREE.EdgesGeometry(mesh.geometry, threshold);
  const geometry = new LineSegmentsGeometry().fromEdgesGeometry(edges);
  edges.dispose();
  mesh.add(new LineSegments2(geometry, material));
}

export function outlineSegments(group, positions, material) {
  group.add(new LineSegments2(new LineSegmentsGeometry().setPositions(positions), material));
}

export function courseSilhouette() {
  const material = new THREE.MeshBasicMaterial({ color, side: THREE.BackSide });
  const viewport = new THREE.Vector2();
  const outlinePixels = { value: width * 1.1 };
  material.onBeforeCompile = (shader) => {
    shader.uniforms.outlineViewport = { value: viewport };
    shader.uniforms.outlinePixels = outlinePixels;
    shader.vertexShader = 'uniform vec2 outlineViewport;\nuniform float outlinePixels;\n' + shader.vertexShader.replace(
      '#include <project_vertex>',
      `#include <project_vertex>
      vec3 viewNormal = normalize(normalMatrix * normal);
      vec2 direction = vec2(projectionMatrix[0][0], projectionMatrix[1][1]) * viewNormal.xy * outlineViewport;
      vec2 offset = direction / max(length(direction), 0.0001);
      gl_Position.xy += outlinePixels * offset / outlineViewport * gl_Position.w;`,
    );
  };
  material.onBeforeRender = (renderer, _scene, camera) => {
    renderer.getSize(viewport);
    outlinePixels.value = width * 1.1 * outlineScale(camera.zoom);
  };
  return material;
}
