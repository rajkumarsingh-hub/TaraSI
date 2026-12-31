// Real 3D stick set renderer (three.js, MIT). Generic story/world
// spec in, deterministic frame out: perspective camera with dolly/pan/
// zoom beats, fog depth-of-field cue, shadow-casting lights, place
// sets (village/market/farm/river/school/city/temple/house), bean-head
// character with articulated limbs and expression face texture, props.
// Used by the Tara webview preview and the headless render route
// (#/stick3d-render) which exposes window.taraStick3D.renderFrame.
import * as THREE from 'three'

export type Stick3DScene = {
  narration?: string
  action?: string
  expression?: string
  place?: string
  prop?: string
  weather?: string
  timeOfDay?: string
  direction?: number
  poseVariant?: number
  setVariant?: number
  outfit?: string
  captions?: boolean
}

const ACCENTS = [0xd6543e, 0x3e84d6, 0xf0b22c, 0x60b260]

function mat(color: number, rough = 0.85) {
  return new THREE.MeshStandardMaterial({ color, roughness: rough })
}

function box(w: number, h: number, d: number, color: number,
             x = 0, y = 0, z = 0) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat(color))
  mesh.position.set(x, y, z)
  mesh.castShadow = true
  mesh.receiveShadow = true
  return mesh
}

function cylinderBetween(a: THREE.Vector3, b: THREE.Vector3,
                         radius: number, color: number) {
  const dir = new THREE.Vector3().subVectors(b, a)
  const len = Math.max(0.001, dir.length())
  const mesh = new THREE.Mesh(
    new THREE.CylinderGeometry(radius, radius * 0.85, len, 10), mat(color))
  mesh.position.copy(a).addScaledVector(dir, 0.5)
  mesh.quaternion.setFromUnitVectors(
    new THREE.Vector3(0, 1, 0), dir.normalize())
  mesh.castShadow = true
  return mesh
}

function faceTexture(expression: string) {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 256
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, 256, 256)
  ctx.fillStyle = '#2b1a30'
  ctx.strokeStyle = '#2b1a30'
  ctx.lineWidth = 9
  ctx.lineCap = 'round'
  for (const side of [-1, 1]) {
    const ex = 128 + side * 42
    ctx.beginPath()
    ctx.ellipse(ex, 112, 13, 18, 0, 0, Math.PI * 2)
    ctx.fill()
    ctx.beginPath()
    const tilt = expression === 'angry' ? side * 12
      : expression === 'sad' ? -side * 10 : 0
    ctx.moveTo(ex - 22, 76 + tilt)
    ctx.lineTo(ex + 22, 76 - tilt)
    ctx.stroke()
  }
  ctx.beginPath()
  if (expression === 'sad') ctx.arc(128, 196, 34, Math.PI * 1.15, Math.PI * 1.85)
  else if (expression === 'surprised') {
    ctx.ellipse(128, 178, 16, 22, 0, 0, Math.PI * 2)
    ctx.fill()
  } else ctx.arc(128, 150, 38, Math.PI * 0.15, Math.PI * 0.85)
  ctx.stroke()
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  return texture
}

function house(x: number, z: number, scale: number, wall: number,
               roof: number) {
  const group = new THREE.Group()
  group.add(box(1.8 * scale, 1.3 * scale, 1.4 * scale, wall, 0, 0.65 * scale, 0))
  const roofMesh = new THREE.Mesh(
    new THREE.ConeGeometry(1.45 * scale, 0.8 * scale, 4), mat(roof))
  roofMesh.position.y = 1.7 * scale
  roofMesh.rotation.y = Math.PI / 4
  roofMesh.castShadow = true
  group.add(roofMesh)
  group.add(box(0.42 * scale, 0.8 * scale, 0.06, 0x6e482c, 0, 0.4 * scale, 0.73 * scale))
  for (const side of [-1, 1]) {
    group.add(box(0.36 * scale, 0.36 * scale, 0.06, 0xbee2f8,
                  side * 0.55 * scale, 0.85 * scale, 0.73 * scale))
  }
  group.position.set(x, 0, z)
  return group
}

function tree(x: number, z: number, scale: number) {
  const group = new THREE.Group()
  const trunk = new THREE.Mesh(
    new THREE.CylinderGeometry(0.09 * scale, 0.14 * scale, 1.1 * scale, 8),
    mat(0x6e4c2e))
  trunk.position.y = 0.55 * scale
  trunk.castShadow = true
  group.add(trunk)
  for (const [dx, dy, r] of [[0, 1.55, 0.62], [-0.42, 1.25, 0.45], [0.42, 1.25, 0.45]] as const) {
    const blob = new THREE.Mesh(
      new THREE.SphereGeometry(r * scale, 18, 14), mat(0x46a04c))
    blob.position.set(dx * scale, dy * scale, 0)
    blob.castShadow = true
    group.add(blob)
  }
  group.position.set(x, 0, z)
  return group
}

function setDressing(scene: Stick3DScene) {
  const group = new THREE.Group()
  const place = scene.place || 'village'
  const variant = Math.abs(scene.setVariant || 0) % 4
  const accent = ACCENTS[variant]
  if (place === 'market') {
    for (const side of [-1, 1]) {
      const stall = new THREE.Group()
      stall.add(box(1.7, 0.85, 0.9, 0x966842, 0, 0.43, 0))
      for (let k = 0; k < 5; k++) {
        const stripe = box(0.36, 0.06, 1.1, k % 2 ? 0xffffff : accent,
                           -0.72 + k * 0.36, 1.28, 0)
        stripe.rotation.x = -0.28
        stall.add(stripe)
      }
      for (let k = 0; k < 4; k++) {
        const fruit = new THREE.Mesh(
          new THREE.SphereGeometry(0.14, 12, 10), mat(ACCENTS[(variant + k) % 4]))
        fruit.position.set(-0.55 + k * 0.36, 0.98, 0.25)
        fruit.castShadow = true
        stall.add(fruit)
      }
      stall.position.set(side * 2.5, 0, -2.6)
      group.add(stall)
    }
  } else if (place === 'farm') {
    for (let row = 0; row < 4; row++) {
      for (let k = 0; k < 9; k++) {
        const crop = new THREE.Mesh(
          new THREE.ConeGeometry(0.11, 0.5 + row * 0.08, 7), mat(0x4ca046))
        crop.position.set(-3.4 + k * 0.85, 0.25, -1.2 - row * 0.85)
        crop.castShadow = true
        group.add(crop)
      }
    }
    for (let k = 0; k < 7; k++) {
      group.add(box(0.09, 0.65, 0.09, 0x7a5634, -3 + k, 0.33, -0.7))
    }
    group.add(box(6.4, 0.08, 0.08, 0x7a5634, 0, 0.52, -0.7))
  } else if (place === 'river') {
    const water = new THREE.Mesh(
      new THREE.PlaneGeometry(11, 2.4),
      new THREE.MeshStandardMaterial({ color: 0x56a8e0, roughness: 0.25 }))
    water.rotation.x = -Math.PI / 2
    water.position.set(0, 0.02, -2.4)
    water.receiveShadow = true
    group.add(water)
    const bridge = new THREE.Mesh(
      new THREE.TorusGeometry(2.2, 0.16, 10, 28, Math.PI), mat(0x966842))
    bridge.position.set(0, 0.05, -2.4)
    bridge.castShadow = true
    group.add(bridge)
  } else if (['school', 'city', 'temple', 'house'].includes(place)) {
    group.add(house(0, -3.4, place === 'house' ? 1.25 : 1.6, 0xf6e2be, accent))
    if (place === 'school') {
      const pole = new THREE.Mesh(
        new THREE.CylinderGeometry(0.03, 0.03, 1.2, 8), mat(0x2b1a30))
      pole.position.set(0, 3.6, -3.4)
      group.add(pole)
      group.add(box(0.62, 0.36, 0.03, accent, 0.33, 3.95, -3.4))
    }
    if (place === 'city') {
      for (const side of [-1, 1]) {
        group.add(house(side * 3.1, -3.0, 1.35, 0xd8dce8, 0x5a6478))
        const lamp = new THREE.Mesh(
          new THREE.SphereGeometry(0.16, 12, 10),
          new THREE.MeshStandardMaterial({ color: 0xffec96, emissive: 0xaa8822 }))
        lamp.position.set(side * 1.9, 1.9, -1.4)
        group.add(lamp)
        group.add(box(0.07, 1.9, 0.07, 0x2b1a30, side * 1.9, 0.95, -1.4))
      }
    }
    if (place === 'temple') {
      const bell = new THREE.Mesh(
        new THREE.SphereGeometry(0.24, 14, 12), mat(0xf0be3c, 0.35))
      bell.position.set(0, 3.15, -3.4)
      bell.castShadow = true
      group.add(bell)
    }
  } else {
    group.add(tree(variant % 2 ? 2.7 : -2.7, -2.8, 1.25))
    group.add(house(variant % 2 ? -2.9 : 2.9, -3.6, 1.15, 0xf0c496, accent))
    group.add(house(0.4, -5.2, 0.95, 0xf6e2be, 0xb45a3c))
  }
  return group
}

function propMesh(prop: string, hand: THREE.Vector3) {
  const group = new THREE.Group()
  if (prop === 'umbrella') {
    const canopy = new THREE.Mesh(
      new THREE.ConeGeometry(0.78, 0.34, 18, 1, true),
      new THREE.MeshStandardMaterial({ color: 0xd63c2e, roughness: 0.6, side: THREE.DoubleSide }))
    canopy.position.set(hand.x, hand.y + 0.95, hand.z)
    canopy.castShadow = true
    group.add(canopy)
    group.add(cylinderBetween(hand, new THREE.Vector3(hand.x, hand.y + 1.05, hand.z), 0.025, 0x2b1a30))
  } else if (prop === 'basket' || prop === 'bag' || prop === 'box' || prop === 'pot') {
    group.add(box(0.44, 0.36, 0.34, prop === 'pot' ? 0xb45a3c : 0x966842,
                  hand.x, hand.y - 0.22, hand.z))
  } else if (prop === 'ball') {
    const ball = new THREE.Mesh(new THREE.SphereGeometry(0.24, 18, 14), mat(0xd63c2e, 0.45))
    ball.position.set(hand.x, hand.y - 0.1, hand.z)
    ball.castShadow = true
    group.add(ball)
  } else if (prop === 'lamp' || prop === 'lantern') {
    const lamp = new THREE.Mesh(
      new THREE.SphereGeometry(0.17, 14, 12),
      new THREE.MeshStandardMaterial({ color: 0xffec96, emissive: 0xcc9922 }))
    lamp.position.set(hand.x, hand.y - 0.28, hand.z)
    group.add(lamp)
    group.add(cylinderBetween(hand, lamp.position.clone(), 0.02, 0x2b1a30))
  } else if (prop) {
    group.add(box(0.34, 0.44, 0.08, 0x3e84d6, hand.x, hand.y - 0.18, hand.z))
  }
  return group
}

function character(scene: Stick3DScene, t: number) {
  const group = new THREE.Group()
  const action = scene.action || 'stand'
  const variant = Math.abs(scene.poseVariant || 0) % 4
  const phase = t + variant * 0.53
  const moving = ['walk', 'run', 'carry', 'hold'].includes(action)
  const gait = moving ? Math.sin(phase * Math.PI * 2 * (action === 'run' ? 2.2 : 1.45)) : 0
  const bob = moving ? Math.abs(Math.cos(phase * Math.PI * 2 * 1.45)) * 0.07 : Math.sin(phase * 2) * 0.015
  const hip = new THREE.Vector3(0, 1.02 + bob, 0)
  const shoulder = new THREE.Vector3(0, 1.62 + bob, 0)
  const outfit = new THREE.Color(scene.outfit || '#d63c2e').getHex()
  // Bean torso + head with expression face.
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.34, 0.52, 8, 18), mat(outfit, 0.7))
  torso.position.set(0, 1.34 + bob, 0)
  torso.scale.set(1, 1, 0.78)
  torso.castShadow = true
  group.add(torso)
  const head = new THREE.Mesh(
    new THREE.SphereGeometry(0.42, 28, 22),
    new THREE.MeshStandardMaterial({ map: faceTexture(scene.expression || 'neutral'), roughness: 0.55 }))
  head.position.set(0, 2.18 + bob, 0)
  head.rotation.y = (scene.direction || 1) * 0.22
  head.castShadow = true
  group.add(head)
  const tuft = new THREE.Mesh(new THREE.ConeGeometry(0.13, 0.3, 10), mat(0x2b1a30))
  tuft.position.set(0, 2.66 + bob, 0)
  tuft.rotation.z = Math.sin((phase - 0.14) * 6) * 0.18
  group.add(tuft)
  // Articulated limbs: stance/swing gait, opposite arm swing.
  const stride = action === 'run' ? 0.62 : 0.46
  const hands: THREE.Vector3[] = []
  for (const side of [-1, 1]) {
    const swing = moving ? gait * side : Math.sin(phase * 1.7 + side) * 0.12
    const foot = new THREE.Vector3(
      side * 0.16, Math.max(0.03, moving ? Math.max(0, -swing) * 0.22 : 0.03),
      moving ? swing * stride : side * 0.05)
    const knee = new THREE.Vector3(side * 0.17, 0.55 + bob * 0.5,
                                   foot.z * 0.45 + (moving ? Math.max(0, -swing) * 0.18 : 0.06))
    group.add(cylinderBetween(hip.clone().add(new THREE.Vector3(side * 0.13, 0, 0)), knee, 0.075, 0x5a1f1f))
    group.add(cylinderBetween(knee, foot, 0.06, 0x5a1f1f))
    const shoe = box(0.16, 0.09, 0.34, 0x2b1a30, foot.x, foot.y, foot.z + 0.08)
    group.add(shoe)
    let hand: THREE.Vector3
    if ((scene.prop || action === 'hold' || action === 'carry') && side === 1) {
      hand = new THREE.Vector3(0.52, 1.18 + bob, 0.28)
    } else if (action === 'wave' && side === 1) {
      hand = new THREE.Vector3(0.62, 2.25 + Math.sin(phase * 9) * 0.08, 0.1)
    } else if (action === 'point' && side === 1) {
      hand = new THREE.Vector3(0.58, 1.72 + bob, 0.42)
    } else {
      hand = new THREE.Vector3(side * 0.52, 1.02 + bob,
                               moving ? -swing * 0.34 : Math.sin(phase * 1.7 + side) * 0.08)
    }
    hands.push(hand)
    const elbow = new THREE.Vector3(side * 0.48, 1.34 + bob, hand.z * 0.4)
    group.add(cylinderBetween(shoulder.clone().add(new THREE.Vector3(side * 0.28, 0, 0)), elbow, 0.085, outfit))
    group.add(cylinderBetween(elbow, hand, 0.06, 0xffffff))
    const ball = new THREE.Mesh(new THREE.SphereGeometry(0.11, 14, 12), mat(0xffffff, 0.55))
    ball.position.copy(hand)
    ball.castShadow = true
    group.add(ball)
  }
  if (scene.prop) group.add(propMesh(scene.prop, hands[1]))
  group.position.x = (variant - 1.5) * 0.18
  group.rotation.y = (scene.direction || 1) < 0 ? -0.35 : 0.35
  return group
}

export function buildStick3DScene(spec: Stick3DScene, t: number,
                                  progress: number, aspect = 9 / 16) {
  const scene = new THREE.Scene()
  const night = spec.timeOfDay === 'night'
  const sunset = spec.timeOfDay === 'sunset' || spec.timeOfDay === 'evening'
  const rain = spec.weather === 'rain'
  scene.background = new THREE.Color(night ? 0x1c2448 : sunset ? 0xf6b47c : rain ? 0x8aa2b4 : 0x7ec3f2)
  // Fog = depth-of-field cue: distant set softens, character stays sharp.
  scene.fog = new THREE.Fog(scene.background, 9, 24)
  const camera = new THREE.PerspectiveCamera(42, aspect, 0.1, 80)
  const beat = Math.floor(t / 2.1)
  const beatK = Math.min(1, (t % 2.1) / 0.45)
  const eased = beatK * beatK * (3 - 2 * beatK)
  const dolly = 7.4 - progress * 1.15 - eased * 0.35 - (t < 3 ? (t / 3) * 0.55 : 0.55)
  camera.position.set(Math.sin(beat * 1.7) * 0.55 + (progress - 0.5) * 1.1,
                      2.05 + Math.sin(t * 0.7) * 0.08, dolly)
  camera.lookAt(0, 1.35, -0.6)
  camera.rotation.z += Math.sin(t * 0.9) * 0.006
  scene.add(new THREE.HemisphereLight(0xffffff, 0x4a6a4a, night ? 0.55 : 1.05))
  const sun = new THREE.DirectionalLight(night ? 0xbdd0ff : 0xfff2cc, night ? 1.1 : 2.4)
  sun.position.set(4.5, 7, 3.5)
  sun.castShadow = true
  sun.shadow.mapSize.set(1024, 1024)
  scene.add(sun)
  // Ground + centre path + distant hills.
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(30, 30),
                                mat(night ? 0x2c4638 : rain ? 0x5c7a5c : 0x62b45e, 1))
  ground.rotation.x = -Math.PI / 2
  ground.position.z = -6
  ground.receiveShadow = true
  scene.add(ground)
  const path = new THREE.Mesh(new THREE.PlaneGeometry(1.7, 18), mat(0xe8d6aa, 1))
  path.rotation.x = -Math.PI / 2
  path.position.set(0, 0.015, -4)
  path.receiveShadow = true
  scene.add(path)
  for (let i = 0; i < 5; i++) {
    const hill = new THREE.Mesh(new THREE.SphereGeometry(3.4 - i * 0.25, 18, 12),
                                mat(night ? 0x2c3a5c : 0x7ab87a, 1))
    hill.scale.y = 0.42
    hill.position.set(-8 + i * 4, -0.25, -13 - (i % 2) * 2.5)
    scene.add(hill)
  }
  scene.add(setDressing(spec))
  scene.add(character(spec, t))
  if (rain) {
    const rainGeo = new THREE.BufferGeometry()
    const points: number[] = []
    for (let i = 0; i < 420; i++) {
      const x = ((i * 37) % 100) / 10 - 5
      const y = ((i * 53 + Math.floor(t * 260)) % 520) / 100
      const z = -((i * 29) % 70) / 10
      points.push(x, y, z, x - 0.05, y - 0.32, z)
    }
    rainGeo.setAttribute('position', new THREE.Float32BufferAttribute(points, 3))
    scene.add(new THREE.LineSegments(rainGeo,
      new THREE.LineBasicMaterial({ color: 0xdcecf8, transparent: true, opacity: 0.65 })))
  }
  // Foreground occluders for parallax depth.
  for (let i = 0; i < 5; i++) {
    const bush = new THREE.Mesh(new THREE.SphereGeometry(0.42, 14, 10), mat(0x1e4a2c, 1))
    bush.position.set(-2.6 + i * 1.35 - progress * 0.7, -0.18, 2.7)
    bush.scale.y = 0.72
    scene.add(bush)
  }
  return { scene, camera }
}

export function renderStick3DFrame(canvas: HTMLCanvasElement,
                                   spec: Stick3DScene, t: number,
                                   progress: number) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true })
  renderer.setSize(canvas.width, canvas.height, false)
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = THREE.PCFSoftShadowMap
  renderer.outputColorSpace = THREE.SRGBColorSpace
  const { scene, camera } = buildStick3DScene(
    spec, t, progress, canvas.width / canvas.height)
  renderer.render(scene, camera)
  const url = canvas.toDataURL('image/png')
  renderer.dispose()
  return url
}
