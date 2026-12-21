# Rack — Design

Status: approved 2026-12-21

## Intent

Document the physical rack(s) of a homelab inside Homelab Operator: see at a glance where
each device sits and what each patch panel / switch port is plugged into, without walking to
the rack.

## Goals

- A **Rack** section on the dashboard, directly below the wiki block ("Welcome to …") and
  above ByteBuddies / Ingresses.
- A visual, read-only drawing of each rack on the dashboard.
- Devices: Server, Patch panel, Switch, Firewall, Router (plus Other). Each has a name, a
  color, a height in U and a slot.
- Server devices may link to an existing `Server` of the homelab, or stay unlinked
  ("dangling").
- Devices may have ports (patch panels and switches by default). Each port has a status, an
  optional connection target and a note.
- An edit page with drag & drop to move devices between slots.

## Non-goals

- Racks in the public wiki (later, maybe).
- Drawing cables between ports.
- Power / PDU modelling, rear-side mounting, half-width devices.

## Anti-goals

- No front-end framework or build step: plain Django templates + vanilla JS, like the rest of
  the app.
- Must not touch the user's in-progress work (Byte Buddies toggle, maintenance date drift)
  beyond additive edits.

## Approaches considered

1. **Real rack units (chosen).** Rack has a size in U; each device has height + bottom slot;
   empty slots stay visible; dragging snaps into free space. Mirrors the physical rack,
   including gaps and free space. Editor must prevent overlaps.
2. **Ordered stack.** Devices are a top-to-bottom list; dragging only reorders; gaps are
   "blank panel" items. Simpler, but no notion of rack size or free space.

Chosen: 1, because the point is a faithful model of the physical rack.

## Design

### Data

- **Rack** — `homelab` (FK, `related_name='racks'`), `user`, `name`, `height_u`
  (1–60, default 12), `note`. A homelab can have several racks; they render side by side.
- **RackItem** (device) — `rack` (FK, `related_name='items'`), `item_type`
  (SERVER / PATCHFIELD / SWITCH / FIREWALL / ROUTER / OTHER), `name` (optional when a server
  is linked), `color` (hex; per-type default), `height_u` (default 1), `position_u`
  (bottom-most occupied slot, U1 = bottom of the rack), `server` (FK `Server`, nullable,
  `SET_NULL` → becomes dangling when the server is deleted), `port_count` (0–96), `note`.
  - Must fit: `1 ≤ position_u` and `position_u + height_u − 1 ≤ rack.height_u`.
  - Must not overlap another device in the same rack.
- **RackPort** — `item` (FK, `related_name='ports'`), `number` (1…N, unique per item),
  `status` (UNCONNECTED / CONNECTED / RESERVED / FAULTY), and at most one target:
  `connected_port` (another port), `connected_item` (a device), `connected_server`
  (a `Server`) — all nullable, `SET_NULL`; plus `note`.
  - Ports are kept in sync with `port_count` (missing ones created, extra ones removed).
  - Port↔port links are symmetric: linking patch port 3 → switch port 5 also links 5 → 3;
    re-linking or clearing updates the old partner.
  - Choosing a target sets status to Connected; status Unconnected clears the target.

### Dashboard

- New section `dashboard-sections/rack.html`, shown when the new profile toggle
  `show_rack` is on.
- Each rack is a framed column of U rows with U numbers; devices span their rows, filled with
  their color (text color picked for contrast).
- Linked servers show the online dot (same mechanism as the wiki) and clicking scrolls to the
  server's card.
- Ports render as small squares colored by status; hovering shows the port number, what it
  connects to and the note.
- Header buttons: create rack; per rack an "Edit" button to the layout editor.

### Layout editor (per rack)

- Separate page. Same drawing, plus: drag a device onto free slots to move it; dropping onto
  a device of equal height swaps the two; ▲/▼ buttons move a device one slot (touch
  fallback); "+" on empty slots adds a device there; clicking a device or port opens its form.
- Every drop saves immediately: the page posts the full layout; the server validates fit and
  overlaps atomically and rejects invalid layouts.
- Rack settings (name, size, note, delete) via the usual form page.

### Forms

- Standard `html_components/form.html` pages for rack, device and port, scoped to the
  current user's homelab (server / device / port choices only from that homelab).
- New device without a slot is placed in the highest free space that fits; error if none.

## Constraints

- Django 5.2, server-rendered templates, FontAwesome, existing CSS variables (dark mode).
- Ownership: everything is reachable only through `homelab.user == request.user`.
- Migration `0041` contains only the rack models + `show_rack`; it is hand-trimmed so the
  user's uncommitted `show_byte_buddies` field and the existing maintenance date drift remain
  for the user's own migration.

## Calls made by the builder (not discussed explicitly)

- U1 is the bottom slot (physical convention); numbers shown on the left.
- Per-type default colors and default port counts (24 for patch panel / switch, 0 otherwise).
- Deleting a device clears links pointing at it but leaves the partner port's status as is.
- "Other" device type added for UPS, shelves, etc.
