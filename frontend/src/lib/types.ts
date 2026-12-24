export type Kind = 'zone' | 'rack' | 'section' | 'level' | 'cell' | 'wall' | 'obstacle' | 'route_node' | 'access_point'
export type XY = [number, number]

export type Geometry =
  | { type: 'point'; x: number; y: number }
  | { type: 'box'; x: number; y: number; width: number; depth: number; rotation: number }
  | { type: 'polygon'; points: XY[] }
  | { type: 'polyline'; points: XY[]; thickness: number }

export interface Entity {
  id: string
  kind: Kind
  code: string
  name: string
  parent_id: string | null
  geometry: Geometry | null
  props: Record<string, unknown>
}

export interface Relation {
  id: string
  type: 'CONNECTED_TO' | 'ACCESS_VIA'
  source_id: string
  target_id: string
  props: Record<string, unknown>
}

export interface Plan {
  media_id: string
  width_px: number
  height_px: number
  units_per_px: number
  origin: XY
  calibrated: boolean
}

export interface Clearance {
  title: string
  radius_m: number
  margin_m: number
  basis: 'measured' | 'assumed'
}

export interface Frame {
  unit: 'm' | 'px'
  scale_verified: boolean
  plan: Plan | null
  passability: Record<string, Clearance>
}

export interface MapVersion {
  id: string
  floor_id: string
  number: number
  state: 'draft' | 'published' | 'archived'
  revision: number
  frame: Frame
  note: string
  created_by: string
  created_at: string
  published_at: string | null
  archived_at: string | null
}

export interface Address {
  rack: string
  section: string
  level: string
  cell: string
  text: string
}

export interface MapDocument {
  version: MapVersion
  entities: Entity[]
  relations: Relation[]
  addresses: Record<string, Address>
}

export interface Floor {
  id: string
  code: string
  name: string
  active: MapVersion | null
  draft: MapVersion | null
}

export interface Space {
  id: string
  name: string
  description: string
  profile: string
  is_demo: boolean
  event_seq: number
  pending_observations: number
  role: 'viewer' | 'operator' | 'admin'
  floors: Floor[]
}

export interface Profile {
  title: string
  terms: Record<'rack' | 'section' | 'level' | 'cell' | 'item' | 'sku', string>
  attributes: { key: string; label: string }[]
}

export interface Instance {
  id: string
  product_id: string
  external_id: string | null
  label: string
}

export interface Placement {
  id: string
  cell_id: string
  floor_id: string | null
  instance: Instance | null
  address: Address | null
  quantity: number
  position: 'left' | 'center' | 'right' | null
  source: string
  valid_from: string
  last_verified_at: string
}

export interface Product {
  id: string
  sku: string
  name: string
  category: string
  description: string
  attributes: Record<string, string>
  image_id: string | null
  /** Другие виды того же предмета: по ним он узнаётся на снимке. */
  photo_ids: string[]
  barcodes: string[]
  revision: number
  placements: Placement[]
  instances: Instance[]
  total_quantity: number
  pending_observations: number
}

export interface Page<T> {
  items: T[]
  total: number
  next_offset: number | null
}

export interface Found extends Page<Product> {
  /** Точного совпадения не было: показано похожее на query. */
  corrected: { kind: 'layout' | 'typo'; query: string } | null
}

export interface Step {
  type: 'walk' | 'shelf' | 'transition'
  floor: string
  turn: 'left' | 'right' | 'back' | null
  distance_m: number | null
  text: string
}

/** Часть пути на одном этаже. */
export interface Leg {
  map_version_id: string
  floor_id: string
  floor: string
  polyline: XY[]
  distance_m: number | null
  full_polyline: XY[]
  total_distance_m: number | null
}

export interface Transition {
  type: 'stairs' | 'elevator'
  code: string
}

export interface Route {
  map_version_id: string
  map_number: number
  start_node_id: string
  start_snap_m: number
  access_point_id: string
  access_side: string
  edge_ids: string[]
  /** От первого узла карты. */
  polyline: XY[]
  distance_m: number | null
  /** От места, где стоит человек. */
  full_polyline: XY[]
  total_distance_m: number | null
  start_attachment: { type: 'node' | 'passage'; node_id: string | null; relation_id: string | null; point: XY } | null
  start_connector_polyline: XY[]
  clearance: { profile: string; required_m: number | null; basis: 'measured' | 'assumed' | null; narrowest_m: number | null }
  legs: (Leg & { transition: (Transition & { node_id: string; to_floor: string }) | null })[]
  steps: Step[]
  target_floor: string
  target_cell_id: string
  target_address: Address
  alternative: { polyline: XY[]; distance_m: number | null; full_polyline: XY[]; total_distance_m: number | null; legs: Leg[] } | null
  other_locations: { cell_id: string; address: string; distance_m: number | null; total_distance_m: number | null; placement_id: string | null }[]
  warnings: string[]
}

export interface Block {
  relation_id: string
  reason: string
  actor: string
  blocked_at: string
}

export interface Issue {
  code: string
  severity: 'structural' | 'error' | 'warning'
  message: string
  entity_ids: string[]
}

export interface RackCell extends Entity {
  address: string
  contents: (Placement & { sku: string; name: string; product_id: string })[]
}
export interface RackDetail {
  rack: Entity
  map_number: number
  contents_source: 'current' | 'journal'
  contents_as_of: string
  sections: (Entity & { levels: (Entity & { cells: RackCell[] })[] })[]
}

export interface ScanMatch {
  kind: 'cell' | 'product' | 'instance' | 'unknown' | 'conflict'
  cell_id?: string
  address?: string
  product?: { id: string; sku: string; name: string }
  instance?: Instance
  candidates?: ScanMatch[]
}
export interface ScanLabel {
  text: string
  format: string
  corners: XY[]
  match: ScanMatch
}
export interface ScanResult {
  status: 'nothing' | 'unknown' | 'only_cell' | 'matched' | 'choose'
  labels: ScanLabel[]
  unreadable: number
  decoder: string
  image: { width: number; height: number }
}

export interface LookCandidate {
  product_id: string
  /** Сколько деталей совпало. Это не вероятность. */
  agreeing: number
  outline: XY[]
  product: Product
}
export interface Recognition {
  labels: ScanResult | null
  look: { status: 'recognised' | 'choose' | 'nothing' | 'no_photos' | 'unavailable'; matcher: string; candidates: LookCandidate[]; products_with_photo: number }
}

export interface Answer {
  intent: 'find' | 'route' | 'count' | 'contents' | 'free' | 'stale' | 'unplaced' | 'pending' | 'changes' | 'collect'
  profile: string
  subjects: string[]
  text: string
  products: Product[]
  cells: { cell_id: string; address: Address; spoken: string }[]
  missing: string[]
  corrected: Found['corrected']
}

type FloorLeg = Leg & { transition: (Transition & { node_id: string; to_floor: string }) | null }
interface TourLeg {
  distance_m: number | null
  total_distance_m: number | null
  steps: Step[]
  legs: FloorLeg[]
  warnings: string[]
}
export interface TourStop extends TourLeg {
  product: { id: string; sku: string; name: string; image_id: string | null }
  quantity: number
  placement_id: string
  cell_id: string
  address: Address
  /** Каким по счёту предмет стоял в списке человека. */
  listed: number
}
export interface Tour {
  map_version_id: string
  stops: TourStop[]
  back: TourLeg | null
  skipped: { product: TourStop['product']; reason: 'NO_ROUTE' | 'LOCATION_UNCONFIRMED' }[]
  total_distance_m: number | null
  listed_distance_m: number | null
  exact: boolean
  warnings: string[]
}

export interface QuickPlan {
  capacity: number
  entities: Entity[]
  relations: Relation[]
}

export interface Observation {
  id: string
  product: { id: string; sku: string; name: string; revision: number }
  instance: Instance | null
  kind: 'seen' | 'not_seen'
  cell_id: string | null
  address: Address | null
  source: string
  external_id: string | null
  note: string
  media_id: string | null
  algorithm: string | null
  decoded:
    | { method?: undefined; text: string; format: string; decoder: string; match: ScanMatch['kind']; cells: string[]; place: 'unknown' | 'cell_label' | 'manual' | 'manual_against_label' }
    | { method: 'look'; matcher: string; agreeing: number }
    | null
  address_resolution: { status: string; candidates: { cell_id: string; address: string }[] } | null
  association: { status: string; candidates: { instance_id: string; score: number | null }[] } | null
  observed_at: string
  recorded_at: string
  actor: string
  status: 'pending' | 'confirmed' | 'rejected'
  reviewed_by: string | null
  review_reason: string | null
}

export interface PlacementFact {
  id: string
  product_id: string
  cell_id: string
  address: string | null
  quantity: number
}
export interface ChangeEvent {
  id: string
  seq: number
  kind: string
  product: { id: string; sku: string; name: string } | null
  before: PlacementFact[]
  after: PlacementFact[]
  evidence_id: string | null
  reason: string
  actor: string
  occurred_at: string
  recorded_at: string
}

export interface PhoneState {
  active: boolean
  url: string
  addresses: string[]
  moved: boolean
  devices: { id: string; name: string; role: 'viewer' | 'operator' | 'admin'; created_at: string; last_seen_at: string | null }[]
}

export interface Capability {
  id: string
  title: string
  status: 'available' | 'partial' | 'not_implemented'
  note: string
}

export interface PathProposal {
  ops: Op[]
  warnings: Issue[]
  stats: { nodes: number; access_points: number; passages: number; length_m: number; reached: number; targets: number }
}

export type Op =
  | { op: 'upsert_entity'; entity: Entity }
  | { op: 'upsert_relation'; relation: Relation }
  | { op: 'delete_entity' | 'delete_relation'; id: string }
