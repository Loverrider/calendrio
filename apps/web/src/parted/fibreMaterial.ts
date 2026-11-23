import * as THREE from 'three';
import { strandPoints, strandsPerRow } from './groom';

export const keyDirection = new THREE.Vector3(-.63, .66, .41).normalize();
const rimDirection = new THREE.Vector3(.50, .46, -.73).normalize();
const fillDirection = new THREE.Vector3(.67, .39, .62).normalize();

const vertexShader = /* glsl */ `
  uniform highp sampler2D knots;
  uniform float pixelHeight, diameterScale, segments, minRadius;
  varying vec3 center, axis;
  varying float across, coverage, fibre, strandT;

  vec4 knot(int index) {
    int x = (gl_InstanceID % ${strandsPerRow}) * ${strandPoints} + clamp(index, 0, ${strandPoints - 1});
    return texelFetch(knots, ivec2(x, gl_InstanceID / ${strandsPerRow}), 0);
  }

  void main() {
    float t = min(position.y / segments, 1.0) * float(${strandPoints - 1});
    int i = int(t);
    float f = fract(t);
    vec4 a = knot(i), b = knot(i + 1);
    vec3 before = i == 0 ? 2.0 * a.xyz - b.xyz : knot(i - 1).xyz;
    vec3 after = i + 2 >= ${strandPoints} ? 2.0 * b.xyz - a.xyz : knot(i + 2).xyz;
    vec3 m0 = .5 * (b.xyz - before), m1 = .5 * (after - a.xyz);
    vec3 c = 2.0 * (a.xyz - b.xyz) + m0 + m1;
    vec3 q = 3.0 * (b.xyz - a.xyz) - 2.0 * m0 - m1;
    vec3 p = ((c * f + q) * f + m0) * f + a.xyz;
    // At the last knot, use the incoming tangent.
    vec3 tangent = normalize(i == ${strandPoints - 1} ? a.xyz - before : (3.0 * c * f + 2.0 * q) * f + m0);
    vec3 viewPos = (modelViewMatrix * vec4(p, 1.0)).xyz;
    vec3 viewAxis = mat3(modelViewMatrix) * tangent;
    vec3 facing = isOrthographic ? vec3(0.0, 0.0, 1.0) : normalize(-viewPos);
    vec3 side = cross(viewAxis, facing);
    side = length(side) > .001 ? normalize(side) : vec3(1.0, 0.0, 0.0);
    float pixelScale = .5 * pixelHeight * projectionMatrix[1][1] / (isOrthographic ? 1.0 : -viewPos.z);
    float radius = mix(a.w, b.w, f) * diameterScale;
    float drawRadius = max(radius, minRadius / pixelScale);
    coverage = radius / drawRadius;
    center = (modelMatrix * vec4(p, 1.0)).xyz;
    axis = mat3(modelMatrix) * tangent;
    across = position.x;
    fibre = float(gl_InstanceID);
    strandT = t / float(${strandPoints - 1});
    gl_Position = projectionMatrix * vec4(viewPos + side * (drawRadius * across), 1.0);
  }
`;

const varyings = /* glsl */ `
  varying vec3 center, axis;
  varying float across, coverage, fibre, strandT;
`;

const lightShader = /* glsl */ `
  ${varyings}
  uniform vec3 pigment, scalpCenter, keyDirection, rimDirection, fillDirection;
  uniform sampler2D deepShadow;
  uniform mat4 shadowMatrix;
  uniform float shadowEnabled, shadowDensity, shadowTexel, coverageMSAA, preview;

  float randomFibre(float seed) {
    return fract(sin(fibre * .31831 + seed * 17.27) * 43758.5453);
  }

  float visibility(vec3 p, vec3 normal) {
    vec3 uvz = (shadowMatrix * vec4(p + normal * .005, 1.0)).xyz * .5 + .5;
    if (shadowEnabled < .5 || uvz.z <= 0.0 || uvz.z >= 1.0 ||
        any(lessThan(uvz.xy, vec2(0.0))) || any(greaterThan(uvz.xy, vec2(1.0)))) return 1.0;
    vec2 delta = vec2(shadowTexel * 1.3, 0.0);
    // Each channel stores the optical depth of a successive slab of the groom.
    vec4 depth = texture2D(deepShadow, uvz.xy) * .50
      + (texture2D(deepShadow, uvz.xy + delta) + texture2D(deepShadow, uvz.xy - delta)
      + texture2D(deepShadow, uvz.xy + delta.yx) + texture2D(deepShadow, uvz.xy - delta.yx)) * .125;
    vec4 inFront = clamp(uvz.z * 4.0 - vec4(.37, 1.37, 2.37, 3.37), 0.0, 1.0);
    return exp(-shadowDensity * dot(inFront, depth));
  }

  float gaussian(float x, float width) { return exp(-.5 * (x / width) * (x / width)); }

  vec3 scatter(vec3 T, vec3 V, vec3 L, vec3 N, vec3 base, vec3 sigma, float rough, float sourceAngle) {
    float sinL = clamp(dot(T, L), -.999, .999);
    float sinV = clamp(dot(T, V), -.999, .999);
    float thetaL = asin(sinL), thetaV = asin(sinV);
    float thetaH = .5 * (thetaL + thetaV);
    float cosDiff = max(.36, cos(.5 * (thetaL - thetaV)));
    vec3 Lp = normalize(L - T * sinL);
    vec3 Vp = normalize(V - T * sinV);
    float phi = clamp(dot(Lp, Vp), -1.0, 1.0);
    float crossSection = sqrt(max(.04, 1.0 - sinL * sinL));
    float surface = max(0.0, dot(N, L));
    float grazing = 1.0 - max(dot(N, V), 0.0);
    float fresnel = .046 + .17 * (grazing * grazing * grazing);
    float width = length(vec2(rough, sourceAngle));
    float r = gaussian(thetaH + .096, width) * pow(.5 + .5 * phi, 1.8);
    float tt = gaussian(thetaH - .036, 1.38 * width) * pow(.5 - .5 * phi, 3.6);
    float trt = gaussian(thetaH - .155, 1.72 * width) * (.24 + .76 * (1.0 - phi * phi));
    float chord = sqrt(1.0 - .77 * across * across);
    vec3 through = exp(-sigma * (.70 + .43 * chord) / cosDiff);
    return crossSection * (base * (.068 + .21 * surface)
      + vec3(r * fresnel * 1.53 * (.47 + .53 * surface))
      + through * (tt * .35)
      + through * through * (trt * .63));
  }

  void main() {
    vec3 T = normalize(axis);
    vec3 V = normalize(cameraPosition - center);
    vec3 projectedV = V - T * dot(T, V);
    vec3 B = normalize(cross(T, V) + vec3(1e-7));
    float x = clamp(across, -1.0, 1.0);
    vec3 N = normalize(projectedV + vec3(1e-7)) * sqrt(1.0 - x * x) + B * x;
    vec3 radial = normalize(center - scalpCenter);
    float variation = .60 + randomFibre(1.0) * .80 + .15 * randomFibre(2.0);
    float weathering = .80 + .27 * smoothstep(.06, .92, strandT);
    vec3 base = clamp(pigment * variation * weathering, vec3(.0025), vec3(.80));
    vec3 sigma = -log(base);
    float rough = .084 + .13 * randomFibre(3.0) + .035 * (1.0 - strandT);
    float shadow = visibility(center, radial);
    float ambient = .23 + .29 * smoothstep(-.3, .85, radial.y) + .12 * shadow;
    vec3 diffuse = base * ambient;
    vec3 light = scatter(T, V, keyDirection, N, base, sigma, rough, .14) * (.19 + .81 * shadow) * vec3(1.96, 1.78, 1.55);
    light += scatter(T, V, rimDirection, N, base, sigma, rough, .10) * vec3(.59, .69, .83);
    light += scatter(T, V, fillDirection, N, base, sigma, rough, .21) * vec3(.39, .44, .51);
    float edge = 1.0 - smoothstep(.65, 1.0, abs(x));
    float alpha = mix(min(1.0, coverage * 1.9), min(1.0, coverage * 1.36) * edge, coverageMSAA);
    if (preview > .5) {
      // A stable strand mask prevents the same few MSAA samples staying clear through dense layers.
      if (randomFibre(5.0) > min(1.0, coverage * 1.5)) discard;
      alpha = 1.0;
    }
    if (coverageMSAA < .5 && alpha < .18) discard;
    gl_FragColor = vec4(diffuse + light, alpha);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

const depthShader = /* glsl */ `
  ${varyings}
  uniform float opacityPerPixel;
  void main() {
    float cell = gl_FragCoord.z * 4.0 - .5;
    vec4 band = max(1.0 - abs(clamp(cell, 0.0, 3.0) - vec4(0.0, 1.0, 2.0, 3.0)), 0.0);
    float chord = sqrt(max(0.0, 1.0 - across * across));
    gl_FragColor = band * (opacityPerPixel * coverage * chord);
  }
`;

export function fibreMaterials(knots: THREE.DataTexture, pigment: THREE.Color, scalpCenter: THREE.Vector3,
  segments: number, diameterScale: number, draft: boolean) {
  const vertexUniforms = () => ({
    knots: { value: knots }, segments: { value: segments }, diameterScale: { value: diameterScale },
    pixelHeight: { value: 1 }, minRadius: { value: .57 },
  });
  const visible = new THREE.ShaderMaterial({
    uniforms: {
      ...vertexUniforms(), pigment: { value: pigment }, scalpCenter: { value: scalpCenter },
      keyDirection: { value: keyDirection }, rimDirection: { value: rimDirection }, fillDirection: { value: fillDirection },
      deepShadow: { value: null }, shadowMatrix: { value: new THREE.Matrix4() },
      shadowEnabled: { value: 0 }, shadowDensity: { value: 4.2 }, shadowTexel: { value: 0 },
      coverageMSAA: { value: 1 }, preview: { value: Number(draft) },
    },
    vertexShader, fragmentShader: lightShader, side: THREE.DoubleSide,
    alphaToCoverage: true,
  });
  const shadow = new THREE.ShaderMaterial({
    uniforms: { ...vertexUniforms(), opacityPerPixel: { value: .095 } },
    vertexShader, fragmentShader: depthShader, side: THREE.DoubleSide, depthTest: false, depthWrite: false,
    transparent: true, forceSinglePass: true, blending: THREE.CustomBlending,
    blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor,
  });
  return { visible, shadow };
}
